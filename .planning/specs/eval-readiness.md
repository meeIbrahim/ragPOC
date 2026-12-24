# Spec: Readiness loop (PREPARING)

**Created**: 2026-12-24
**Status**: done
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-retrieval-e2e`, feature 4
**Source**: epic brief #4, Decisions 1, 12, 13, 18, 19; PRD rev 3.1 section 8 step 2 and section 10 rows "Analytics dies after XADD, before readiness", "Retryable `FAILED` during `PREPARING`", "Recipe records a failure, dies before publishing the status event", "Late failure for an older attempt arrives after a newer one", "Non-retryable failure", "Recipe consumer dead, server up", "Recipe unreachable at trigger"; `docs/spikes/eval-e2e-spike.md` (timings); #3 spec D1 (an `IngestError` fails the run)
**Size**: M (1–2 days)

---

## Problem

A run that has been promoted to `PREPARING` cannot yet get the eval corpus indexed in its recipe, and it cannot tell when the corpus is ready. #2 can ask the recipe (`IndexStatus`), and #3 can send a document (`IngestDriver.publish`). Nothing decides what to send, when to resend, when to give up, or what to record while it waits. Without this stage, COLLECTING (#5) would query a partial index, and the metrics would measure missing documents instead of retrieval quality.

## Goal

A readiness loop in `services/analytics` that takes a `PREPARING` run and its manifest documents. It returns one outcome and never moves the run out of `PREPARING` itself (D4). Done when:
- `ReadinessLoop.prepare(run, documents)` returns `Ready` only when `IndexStatus` reports every manifest hash `INDEXED`. Otherwise it returns `Failed(reason)` with a reason an operator can act on, or `Stopped` / `Abandoned` (A9, A10).
- While it waits, the run's fingerprint, progress and `first_xadd_at` are written. The timers come from the stored `preparing_started_at` and `progress_changed_at` (Decision 18), so a restart neither resets the timeout nor resends early.
- Every PRD section 10 row listed under Source has a passing test.
- The approved test list passes, and the existing 916 tests stay green.

## User stories

1. **As the builder of #7 (owner or coding agent)**, I want one call, `prepare(run, documents)`, that returns `Ready` or `Failed(reason)`. #7's state machine then applies `PREPARING → COLLECTING` or `PREPARING → FAILED` with its conditional update, and every status edge stays in one place.
2. **As the eval operator**, I want a run whose corpus cannot be indexed to end `FAILED` with the cause. A corrupt file, a dead consumer, an unreachable recipe and a spent retry cap each get their own reason, for example "corpus not indexed: 1 FAILED (CORRUPT_FILE)" or "readiness timeout after 7 min (3/4 indexed)". No question is sent against a partial index.
3. **As the eval operator**, if analytics restarts mid-PREPARING, I want the run to continue where it was. It must not start a fresh 7-minute timeout, and it must not flood the recipe with resends.

## Owner decisions (Q&A 2026-12-24)

- **D1 — Stall resends use an in-memory last-sent count.** On a stall (A4), every `NOT_INDEXED` document is resent with `attempts = last_sent + 1`, and that send counts against the cap. `last_sent` lives in the loop's memory, keyed by hash, as PRD section 8 says ("analytics' last sent attempt + 1 when nothing is recorded"). After a restart the memory is empty: `last_sent` falls back to the recipe's recorded attempts for a `FAILED` document, or to 0. The readiness timeout, measured from the stored `preparing_started_at`, still bounds the run. No migration.
- **D2 — `[run].max_attempts = 3` means 3 retries after the first send.** Sends carry `attempts` 0, 1, 2 and 3, which is 4 sends in total. A resend whose `attempts` would exceed 3 is not sent; the run fails ("retry cap reached"). Note: center's `[ingestion].max_attempts = 3` counts total sends, so the same number means one send fewer there. The shipped `analytics.toml` comment says so.
- **D3 — An unreachable recipe during polling uses the Decision 19 streak.** After the first `IndexStatus` call has answered, a poll that raises `RecipeUnreachable` adds 1 to a consecutive count. Any answered poll resets it to 0. At `[run].unreachable_streak` (3), the outcome is `Failed("recipe unreachable during PREPARING: <last error>")`. An unreachable *first* call fails at once ("recipe unreachable", the PRD row).
- **D4 — #4 returns an outcome; #7 owns the transition.** `prepare` writes only through the store's PREPARING-guarded methods (`record_fingerprint`, `set_progress`, `mark_first_xadd`) and never calls `transition`. If analytics dies between the return and #7's transition, resume calls `prepare` again. That is idempotent: an all-`INDEXED` corpus returns `Ready` after one call and sends nothing.

**Agent defaults (approved by the owner 2026-12-24):**
- **A1 — Poll interval.** New key `[run].readiness_poll_s`: int ≥ 1, required, and less than `progress_window_s`. The shipped value is `5`: the corpus takes about 4 min, and one `IndexStatus` call on 4 hashes is cheap.
- **A2 — Fingerprint check.** On the first answered call: if `run.fingerprint` is null, record it. If it is set and differs (a resume after a recipe config change), return `Failed("recipe config changed: fingerprint <old> -> <new>")` and send nothing. The epic lists this check under #7's resume; #4 does it because it makes the first call, so #7 only has to test it through `prepare`.
- **A3 — Initial send.** First, any non-retryable `FAILED` fails the run (A7). Otherwise, if `run.first_xadd_at` is null, the loop publishes every document that is not `INDEXED`. A `NOT_INDEXED` document goes with `attempts = 0`; a retryable `FAILED` one goes with `recorded + 1`, subject to the cap. After the first successful publish, it calls `mark_first_xadd`. If `first_xadd_at` is already set (a resume), there is no initial send: the loop polls and lets the window decide (Decision 18). If nothing needed sending, `first_xadd_at` stays null, and #6 reports time to index as "already indexed" (Decision 13).
- **A4 — Stall rule.** A stall is when `now − max(progress_changed_at, last_stall_resend_at) ≥ progress_window_s`. *Amended in build (review round 1, 2026-12-24):* the initial send also sets this in-memory time (`last_wave_at`), so a run whose first send comes late (analytics down after the promote) does not stall-resend seconds after it; on a fresh run the difference is seconds, so F3 and R4 are unchanged. `last_stall_resend_at` is in memory, so after a resend the window restarts instead of firing on every poll. `progress_changed_at` moves only when the indexed count rises (the high-water mark from #1). On a stall, every `NOT_INDEXED` document is resent under D1 and the cap.
- **A5 — Retryable `FAILED` while polling.** It is resent at once with `recorded + 1`, without waiting for the window. Stale-failure guard (row "Late failure for an older attempt"): if `recorded < last_sent[hash]`, a newer attempt is still in flight, so the document is treated as pending and not resent.
- **A6 — Check order on each answered poll:**
  1. Fingerprint (A2).
  2. `set_progress(indexed, total)`.
  3. All `INDEXED` → `Ready`.
  4. Any non-retryable `FAILED` → `Failed`.
  5. Readiness timeout (`now − preparing_started_at ≥ readiness_timeout_s`) → `Failed`.
  6. Retryable `FAILED` resends (A5).
  7. Stall resends (A4).
  8. Sleep `readiness_poll_s`.

  All `INDEXED` is checked before the timeout, so a corpus that completes on the last poll is `Ready`. The cap is checked per resend: a resend over the cap returns `Failed` and stops.
- **A7 — Failure reasons** (plain text, used as `run.failure_reason` as is):
  - Non-retryable: `corpus not indexed: <n> FAILED (<REASON>[, <REASON>...])`, with each distinct reason in sorted order, then `: <path>[, <path>]`.
  - Cap: `corpus not indexed: retry cap reached for <path> (attempts <n>, last <REASON or "no progress">)`.
  - Timeout: `readiness timeout after <m> min (<indexed>/<total> indexed)`, with whole minutes rounded up.
  - Unreachable at the first call: `recipe unreachable: ` + `str(RecipeUnreachable)`.
  - Unreachable streak: D3.
  - Other recipe call error, including a protocol error: `str(RecipeCallError)`, at once, with no streak.
  - Ingest: `str(IngestError)` (#3 D1).

  Each reason is clipped to 500 characters.
- **A8 — Batching.** `IndexStatus` takes at most 100 hashes (proto cap). The loop asks in batches of 100 and joins them in manifest order. The corpus has 4 documents today. All batches of one poll count as one poll for the streak.
- **A9 — Shutdown.** `prepare` takes a `stop: threading.Event`. The sleep is `stop.wait(readiness_poll_s)`, and a set event returns `Stopped`, with no failure and no transition. Resume continues the run later. `clock` is injectable (`Callable[[], datetime]`), so tests drive time without sleeping.
- **A10 — Stale writer.** If any PREPARING-guarded store write returns `False`, the run is no longer in `PREPARING`, so another writer moved it. `prepare` returns `Abandoned` at once and sends nothing more.
- **A11 — Manifest input.** #7 passes the manifest documents (corpus hash checked by #7, Decision 7). `prepare` refuses an empty list or duplicate hashes with `ValueError`, because that is a caller bug. `total` is the number of documents.
- **A12 — Logging.** One INFO line per send (hash, path, attempts, entry id, cause: initial, retry or stall) and one per outcome. DEBUG per poll.

## Requirements

### Must have

**Config** (`src/analytics/config.py`, `analytics.toml`, `tests/conftest.py` fixtures):
- `[run].readiness_poll_s` (A1). Existing rules apply: no `bool`, unknown keys rejected, every problem reported in one `SetupError`.
- Update the `max_attempts` comment in `analytics.toml` to say "retries after the first send" (D2).

**Loop** (`src/analytics/readiness.py`):

```python
@dataclass(frozen=True)
class Ready: pass

@dataclass(frozen=True)
class Failed:
    reason: str

@dataclass(frozen=True)
class Stopped: pass

@dataclass(frozen=True)
class Abandoned: pass

PrepareOutcome = Ready | Failed | Stopped | Abandoned

class ReadinessLoop:
    def __init__(self, store: Store, client: RecipeClient, driver: IngestDriver,
                 run_config: RunConfig, clock: Callable[[], datetime] = utc_now) -> None: ...
    def prepare(self, run: Run, documents: Sequence[manifest.Document],
                stop: threading.Event) -> PrepareOutcome
```

- `prepare` refuses a `run` whose `status` is not `PREPARING` with `ValueError`. It re-reads the run from the store to get the timers, so a stale `Run` object is harmless.
- `last_sent` and `last_stall_resend_at` are local to one `prepare` call. Nothing is kept between calls (D1).
- `IngestError` → `Failed(str(error))`. `ValueError` from the driver (bad `attempts`) propagates, because it is a bug.
- `RecipeUnreachable` on the first call → `Failed`. On later polls it counts toward the streak (D3). `RecipeCallError` → `Failed` at once.
- Containment: `readiness.py` imports neither `rag` nor the top-level `generated` (the G3 scan is extended).

### Nice to have

- `Failed.reason` also exposed as `str(outcome)` for logging.

### Out of scope

- Status transitions, the dispatcher, resume orchestration, and the Decision 7 golden/corpus check (#7).
- Persisting per-document attempts (D1 rejected that).
- Following the status stream (Q13: `IndexStatus` is the only source).
- Recipe B config (#10), compose wiring (#9), HTTP progress display (#8).
- Tuning the window and timeout. They stay configurable at 300 s and 420 s (Decision 1, as updated).

## Data Model

No migration. It uses the existing `run` columns from #1: `fingerprint`, `progress_indexed`, `progress_total`, `preparing_started_at`, `progress_changed_at` and `first_xadd_at`. `all_indexed_at` is set by #7's `PREPARING → COLLECTING` transition (already in `Store.transition`). The config gains `[run].readiness_poll_s`.

## API Changes

No HTTP or gRPC changes. Internal Python API only (above). It uses `IndexStatus` from #2 and `IngestDriver.publish` from #3 as they are.

## UI Changes

None. `run.progress` becomes visible through #8.

## Edge Cases

1. **Dies after XADD, before readiness** (PRD row). `first_xadd_at` is set and the events are in the stream. On resume there is no initial send (A3); polling sees the recipe's state. If the window elapsed during the downtime, a stall resend may follow at once. A duplicate for an already indexed document is cheap: the recipe's `registry.exists` returns early.
2. **Dies between two initial publishes.** `first_xadd_at` is set but document 2 was never sent. Resume waits out the window, then stall-resends document 2 with `attempts = 1`. This costs up to one progress window. Accepted, because the gap is milliseconds wide.
3. **Retryable `FAILED`** (PRD row). The document is resent with `recorded + 1` at once. When `recorded + 1 > 3` the run fails with the cap reason (D2).
4. **Recipe recorded a failure, died before the status event** (PRD row). `IndexStatus` shows `FAILED` from the record, and the loop acts on it the same way. It never reads the status stream.
5. **Late failure for an older attempt** (PRD row). The recipe keeps the highest attempts. On the analytics side, `recorded < last_sent` means a newer attempt is pending, so no resend happens (A5).
6. **Non-retryable failure** (PRD row): `CORRUPT_FILE`, `POISON_MESSAGE`, `EMPTY_TEXT`, `UNSUPPORTED_TYPE`. There is no resend, and the outcome is `Failed("corpus not indexed: 1 FAILED (CORRUPT_FILE): <path>")`, even if other documents are still pending.
7. **Recipe consumer dead, server up** (PRD row). `IndexStatus` answers and nothing progresses. A stall resend happens at about 5 min, then the timeout fires at 7 min: `Failed("readiness timeout after 7 min (0/4 indexed)")`.
8. **Recipe unreachable at trigger** (PRD row). The first call raises `RecipeUnreachable`, so the outcome is `Failed("recipe unreachable: ...")`, with no send and no fingerprint.
9. **rag-server restarts mid-wait.** One or two unreachable polls, then an answer resets the streak (D3). The run continues.
10. **Everything already `INDEXED`** (second run on an unchanged recipe). One call, progress 4/4, `Ready`. There is no send, and `first_xadd_at` stays null (Decision 13).
11. **Fingerprint changed on resume** (A2). The outcome is `Failed("recipe config changed: ...")` before any send.
12. **Cancel or stale executor.** An active run cannot be cancelled (Decision 6). If another writer moved the run anyway, the next guarded write returns `False` and the outcome is `Abandoned` (A10).
13. **A progress dip.** `indexed` drops, for example after a recipe registry reset. `set_progress` keeps the high-water mark, so the window does not reset. A stall resend covers the lost documents.
14. **Timeout already past on resume.** Analytics was down longer than 7 min. The first answered poll returns `Failed` with the timeout reason, unless the corpus is fully indexed, in which case it returns `Ready` (A6 order).
15. **MinIO or Redis down during a resend.** `IngestError` → `Failed` (#3 D1).

## Testing Criteria

Unit tests live in `tests/test_readiness.py`. They use a real `Store` on a temp SQLite file (migrated, with a promoted run), a fake `RecipeClient` that returns a scripted sequence of `IndexStatusResult`s or raises `RecipeUnreachable` / `RecipeCallError`, a fake `IngestDriver` that records `(hash, attempts)` and can raise `IngestError`, a fake clock advanced by the fake `stop.wait`, and real `threading.Event` semantics. Config tests extend `tests/test_config.py`. **Approved by the owner 2026-12-24 (PRD 0.4).**

### Happy path

- **H1** — Fresh run, all 4 `NOT_INDEXED`, then indexed one by one over polls. Four publishes go out with `attempts = 0` in manifest order. `first_xadd_at` is set once. `fingerprint` is recorded. `progress` ends 4/4 and `progress_changed_at` rises with each step. The outcome is `Ready`, and the run is still `PREPARING` (D4).
- **H2** — Everything already `INDEXED`. One `IndexStatus` call and no publish, `first_xadd_at` stays null, progress is 4/4, outcome `Ready`.
- **H3** — Mixed start (2 `INDEXED`, 2 `NOT_INDEXED`). Only the 2 are published.
- **H4** — Idempotent re-call: `prepare` again after `Ready` gives `Ready`, with no publish.

### Retries and cap (D1, D2, A4, A5)

- **R1** — Retryable `FAILED` with `attempts = 0` → resent at once with `attempts = 1`, then `INDEXED` → `Ready`.
- **R2** — Retryable `FAILED` recorded at 3 → no send, `Failed` with the cap reason naming the path, `attempts 3` and the recipe reason.
- **R3** — Retryable `FAILED` at 0, 1, 2 across polls → sends 1, 2, 3. Then `FAILED` at 3 → `Failed` (cap). 4 sends in total including the initial one.
- **R4** — Stall: no rise for `progress_window_s` → every `NOT_INDEXED` document is resent with `last_sent + 1`. The next poll inside the new window resends nothing (A4).
- **R5** — Stall resends count toward the cap: repeated stalls eventually give the cap reason, if the timeout is set long enough in the test config to let them happen.
- **R6** — Late failure: `last_sent = 2` while the recipe shows `FAILED` at `attempts = 1` (retryable) → no resend (A5).
- **R7** — Restart memory loss: a new `prepare` call on a run with `first_xadd_at` set → no initial send. A stall then resends `NOT_INDEXED` documents with `attempts = 1`, and a retryable `FAILED` at 2 with `attempts = 3`.

### Failures (A7)

- **F1** — Non-retryable `FAILED` (`CORRUPT_FILE`) on one document while others are pending → `Failed("corpus not indexed: 1 FAILED (CORRUPT_FILE): <path>")`, with no resend.
- **F2** — Two non-retryable documents with different reasons → the reasons are distinct and sorted, the count is 2, and both paths are named.
- **F3** — Consumer dead: always `NOT_INDEXED` → exactly one stall resend, then `Failed("readiness timeout after 7 min (0/4 indexed)")` at `preparing_started_at + 420 s`.
- **F4** — Unreachable first call → `Failed("recipe unreachable: ...")`, with no publish and no fingerprint written.
- **F5** — Unreachable streak: 2 unreachable polls, then an answer, then 2 more → no failure. 3 in a row → `Failed("recipe unreachable during PREPARING: ...")`.
- **F6** — `RecipeCallError` / `RecipeProtocolError` on a poll → `Failed(str(error))` at once.
- **F7** — `IngestError` from the driver on the initial send or a resend → `Failed(str(error))`.
- **F8** — Every reason is at most 500 characters.

### Timers and resume (Decision 18)

- **T1** — Timeout measured from the stored `preparing_started_at`: a run whose `preparing_started_at` is 400 s old fails 20 s later, not 420 s later.
- **T2** — Stall window measured from the stored `progress_changed_at` on a new `prepare` call.
- **T3** — Timeout passed on resume, corpus now fully `INDEXED` → `Ready`. Not fully indexed → `Failed` (timeout).
- **T4** — A progress dip does not move `progress_changed_at` (high-water mark), and the stall fires on schedule.

### Guards and plumbing

- **G1** — Fingerprint mismatch on resume → `Failed("recipe config changed: ...")`, with no send. Null → recorded.
- **G2** — Stale writer: the run moved to `FAILED` by another writer mid-loop → `Abandoned`, with no further publish.
- **G3** — `stop` set during the sleep → `Stopped`, the run is unchanged and still `PREPARING`.
- **G4** — `prepare` on a non-`PREPARING` run, an empty document list or duplicate hashes → `ValueError`.
- **G5** — Batching: 150 fake documents → `IndexStatus` is called with 100 and then 50 hashes, and the results are joined in order.
- **G6** — Containment: `analytics.readiness` imports neither `rag` nor the top-level `generated`.
- **C1** — `[run].readiness_poll_s` missing, `0`, a `bool`, a string or `≥ progress_window_s` is reported with the other problems in one `SetupError`. The shipped `analytics.toml` loads with `5`.

### Live (manual or `-m ollama`, not in `make test`)

- **L1** — Against compose recipe A with host Ollama, after `reset_index` of the `eval` namespace via `docker compose exec rag-consumer` (spike gotcha): `prepare` on a promoted run returns `Ready` in under 7 min, and the stored progress is 4/4. A second `prepare` returns `Ready` with no publish. Run by the owner; it may be folded into #9's acceptance run.

## Dependencies

- **#1 analytics store (done):** `Store.record_fingerprint`, `set_progress` (high-water mark), `mark_first_xadd`, `get_run`, the `run` timer columns, and `promote_oldest` (sets `preparing_started_at` and `progress_changed_at`).
- **#2 recipe client (done):** `RecipeClient.index_status`, `IndexStatusResult`, `DocumentState`, `RecipeUnreachable`, `RecipeCallError`, and `RunConfig` (`max_attempts`, `progress_window_s`, `readiness_timeout_s`, `unreachable_streak`, `index_status_deadline_s`).
- **#3 ingest driver (done):** `IngestDriver.publish`, `IngestError`.
- **golden-set epic (done):** `manifest.Document`.
- **recipe-contracts epic (done):** `IndexStatus` failure records (S24), `eval` namespace routing, and the recipe's `registry.exists` early return for duplicates.
- **Consumers:** #7 (calls `prepare`, applies transitions, runs resume), #8 (shows progress), #9 (live acceptance).
