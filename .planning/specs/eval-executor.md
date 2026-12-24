# Spec: Run executor, outbox dispatcher, cancel, resume

**Created**: 2026-12-24
**Status**: done
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-retrieval-e2e`, feature 7
**Source**: epic brief #7, Decisions 6, 7, 15, 18, 19, 20; PRD rev 3.1 section 8 (run flow, "Resume"), S19, section 6.6 (`one_active_run`, `one_queued_per_recipe`); section 10 rows "Analytics dies after XADD, before readiness", "Analytics dies during `COLLECTING`", "Recipe goes down during `COLLECTING`", "Analytics dies after scoring, before `COMPLETE`", "Two triggers race", "Analytics dies with runs `QUEUED`", "Recipe config changes (new fingerprint)"; #4 spec D4, #5 spec A1, #6 spec A5 (stages return outcomes, #7 owns every status edge)
**Size**: M (1–2 days)

---

## Problem

The three run stages exist (#4 `ReadinessLoop.prepare`, #5 `Collector.collect`, #6 `Scorer.score`), but nothing chains them. Nothing promotes a `QUEUED` run, applies the status edge for `Ready`, `Failed`, `Collected` or `Scored`, publishes `COMPLETE` or `INCOMPLETE`, or resumes a run after a restart. #8 cannot accept a trigger until something consumes the queue.

## Goal

A run executor in `services/analytics/src/analytics/executor.py`. Done when:
- One worker thread resumes the active run (if any), then promotes and runs `QUEUED` runs FIFO, one at a time, through `PREPARING → COLLECTING → SCORING → COMPLETE | INCOMPLETE`, with `FAILED` from any active stage.
- It wakes on `wake()`, on run end, on start, and every `[run].dispatch_poll_s`.
- `stop()` leaves the current run in its stage and the thread ends; the next start resumes it.
- Every status change is a conditional `Store` update on the expected current status.
- The approved test list passes, and the existing 1045 tests stay green under `-W error`.

## User stories

1. **As the builder of #8**, I want an executor with `start()`, `wake()` and `stop()`, so `POST /runs` only enqueues and calls `wake()`, and the FastAPI lifespan starts the executor after re-scoring (Decision 20) and stops it on shutdown.
2. **As the eval operator**, when analytics restarts mid-run, I want the run to continue where it stopped or fail with a clear reason, and the queue to continue FIFO without manual cleanup.
3. **As the owner**, I want every status edge applied in one place, each as a conditional update, so a stale executor cannot overwrite a newer state.

## Owner decisions (Q&A 2026-12-24)

- **D1 — Scope as drafted.** The problem, the user stories and the out-of-scope list are as drafted by the agent: one worker thread does dispatch and execution; `Stopped` leaves the status and ends the thread; the resume fingerprint check is the one #4 (every poll) and #5 (probe at start) already do, and #7 adds none.
- **D2 — New edge `SCORING → FAILED`.** Added to `LEGAL_EDGES` (code only; the `CHECK` constraints already allow `FAILED` with a reason, so no migration). Used when the golden set changed before or during SCORING (D4) and for unexpected exceptions in SCORING (D3). Without it a run stuck in SCORING blocks the queue through `one_active_run`. This departs from PRD section 8, which lists `FAILED` only from `PREPARING` or `COLLECTING`; the PRD is not edited here (owner's document).
- **D3 — Unexpected exception: fail the run, keep the queue going.** Any exception a stage (or the executor's own stage-entry work) raises that is not a stage outcome is caught, logged with its traceback, and the run moves to `FAILED` with `"analytics error: <Type>: <message>"`, clipped to 500 characters (`clip_reason`). The executor then dispatches the next run. If that `FAILED` write itself raises (unusable database), the executor logs CRITICAL, waits one `dispatch_poll_s` (or until stop), and restarts its loop from the top, which resumes the run again; it heals when the database recovers. The thread never dies on an exception.
- **D4 — Golden and corpus checked at every stage entry, including resume (Decision 7).** Before each stage the executor reads the files from disk:
  - entering PREPARING: `load_golden` and the corpus manifest; both versions are compared with the run's;
  - entering COLLECTING or SCORING: the golden set only (the corpus is not read after PREPARING).

  A mismatch ends the run `FAILED` with `"golden set changed since enqueue: <run> -> <disk>"` or `"corpus changed since enqueue: <run> -> <disk>"`. A golden file that now fails `load_golden`, or a manifest that fails `load_manifest`, ends it with `"golden set invalid: <first error>"` or `"corpus manifest invalid: <first error>"`. The drafts check of Decision 17 stays at the trigger (#8); the executor does not look at the drafts file.
- **D5 — Recipe looked up by name in the current config.** At promote and at resume the executor takes the run's recipe from `Config.recipe(run.recipe_name)`. Missing → the run (already `PREPARING` after promote, since `QUEUED → FAILED` is not an edge) ends `FAILED` with `"recipe not configured: <name>"`. If the configured endpoint differs from `run.endpoint` (host loop `localhost:50051` vs compose `rag-server:50051`), the configured endpoint is used and a WARNING is logged; recipe identity stays guarded by the fingerprint check in #4 and #5. (Amended 2026-12-24, plan PD1, owner accepted: the lookup applies only to runs in PREPARING or COLLECTING. A run resumed in SCORING reads only stored records and is scored even when its recipe has left the config.)

**Agent defaults (approved by the owner 2026-12-24):**
- **A1 — One loop.** Each pass of the worker loop:
  1. `stop` set → exit.
  2. `store.runs_in_status(PREPARING, COLLECTING, SCORING)`: at most one row (`one_active_run`). If present, drive it from its current stage.
  3. Else `store.promote_oldest()`. A run → drive it from PREPARING. `None` → wait on the wake event for `dispatch_poll_s`, clear it, next pass.
  After a run ends (terminal, `Abandoned`) the loop goes straight to the next pass with no wait, which is the "on run end" wake. "On start" is the first pass.
- **A2 — Driving a run.** A run is driven stage by stage from its stored status, re-reading the row before each stage, so resume and a fresh promotion share one code path:

  | Status | Stage call | Outcome → edge |
  |---|---|---|
  | PREPARING | `prepare(run, manifest.documents, stop)` | `Ready` → `COLLECTING`; `Failed(r)` → `FAILED` r |
  | COLLECTING | `collect(run, golden.items, stop)` | `Collected` → `SCORING`; `Failed(r)` → `FAILED` r |
  | SCORING | `score(run, golden.items)` | `Scored` → publish (A3) |

  `Stopped` (any stage) → return without a write; the loop sees `stop` and exits. `Abandoned` (any stage), or a transition that returns `False` → log INFO "run N left <status> under another writer" and return to the loop. The executor never writes to a run it did not just read in the expected status.
- **A3 — Publish.** After `Scored`, the executor counts records with an error among the run's golden items (from `store.records`, not from `Collected`, so a run resumed in SCORING publishes the same way). 0 → `SCORING → COMPLETE`. M > 0 → `SCORING → INCOMPLETE` with `"M/N queries errored"`, N = number of golden items (unanswerable included, since all are collected, Decision 21).
- **A4 — Per-run resources.** For each driven run the executor builds a `RecipeClient` from the configured recipe (D5) and an `IngestDriver` (MinIO and Redis clients built once per executor from config and reused), and closes the recipe client when the run leaves the executor. Construction goes through an injected factory so tests pass fakes; the production factory uses `Config`, `MinioCredentials` from the environment and the resolved corpus paths.
- **A5 — Public API.**
  ```python
  class RunExecutor:
      def __init__(self, store: Store, config: Config, paths: EvalPaths, stages: StageFactory, *, clock=utc_now) -> None
      def start(self) -> None          # starts the daemon worker thread; second call raises
      def wake(self) -> None           # sets the wake event; safe from any thread, before start too
      def stop(self, timeout: float | None = None) -> bool  # sets stop + wake, joins; True if the thread ended
      def run_once(self) -> bool       # one loop pass on the caller's thread; True if it drove a run (tests, CLI)
  ```
  `EvalPaths` is a new frozen dataclass in `executor.py` holding the golden file, manifest file and corpus directory, built with the `analytics.paths` helpers. The stop signal passed to stages is the executor's `threading.Event`, which satisfies `StopSignal`.
- **A6 — New config key.** `[run].dispatch_poll_s = 5` (minimum 1), in `RunConfig`, `analytics.toml` and the config tests. The poll is a safety net for a `QUEUED` row inserted without `wake()` (another process, a test); `wake()` is the normal path.
- **A7 — Cancel.** No new code: `Store.cancel` already deletes only `WHERE status = 'QUEUED'` in one transaction. #7 adds tests that a cancel racing a promotion loses cleanly: the promoted run returns `NOT_QUEUED` (→ `409` in #8) and keeps running; a cancelled run is never promoted.
- **A8 — Logging.** INFO per edge applied (`run N PREPARING -> COLLECTING`), INFO on promote and on resume (`resuming run N in COLLECTING`), WARNING for D5's endpoint mismatch, ERROR with traceback for D3, CRITICAL for the failed `FAILED` write.
- **A9 — Reasons.** All new reasons go through `readiness.clip_reason` (500 chars) and are module-level functions in `executor.py`, like #4's reason builders, so tests can assert exact text.

## Requirements

### Must have
- `RunExecutor` (A5) with the loop of A1 and the stage table of A2.
- `SCORING → FAILED` in `LEGAL_EDGES` (D2), with the store test that it is accepted and needs a reason.
- Publish rule A3.
- Stage-entry checks D4 and recipe lookup D5.
- Exception policy D3, including the database-down backoff.
- `[run].dispatch_poll_s` (A6).
- Tests for every row in the test list below.

### Nice to have
- `analytics executor --once` CLI command that runs `run_once()` against the configured store, for manual debugging before #8 exists.

### Out of scope
- HTTP endpoints, including the cancel endpoint (#8 maps `CancelResult` to `409`/`404`).
- FastAPI lifespan wiring and the start order migrate → re-score → executor → serve (#8).
- Compose wiring and the live acceptance run (#9).
- Cancelling an active run, a `CANCELLED` status (v2).
- More than one executor process (one writer, Decision 2).
- The fingerprint worker (slice 5).
- Retrying `FAILED` or `INCOMPLETE` runs automatically.

## Data Model

No migration. One code change in `store/models.py`: `(RunStatus.SCORING, RunStatus.FAILED)` joins `LEGAL_EDGES` (D2). `transition()` already demands a `failure_reason` for `FAILED` and sets `finished_at` for terminal statuses; the table `CHECK`s already allow it.

## API Changes

None (Python API only, A5). HTTP is #8.

## UI Changes

None.

## Edge Cases

1. **Restart with a run active and runs queued** → the active run is resumed first; queued runs follow FIFO (PRD row "dies with runs QUEUED").
2. **Restart with a run in PREPARING and a new recipe fingerprint** → #4 returns `Failed("recipe config changed: …")` on its first poll; the executor applies `PREPARING → FAILED`. Same for COLLECTING through #5's probe. A run in SCORING is not checked (PRD "Resume").
3. **Restart after scoring, before `COMPLETE`** → resumed in SCORING, re-scored (idempotent upsert), published.
4. **Golden file edited while the run is COLLECTING and analytics is down** → resume fails it at COLLECTING entry with "golden set changed since enqueue" (D4).
5. **Golden file edited after COLLECTING finished** → SCORING entry fails it via `SCORING → FAILED` (D2, D4).
6. **Corpus manifest edited between enqueue and promote** → PREPARING entry fails it with "corpus changed since enqueue".
7. **Recipe removed from config while its run is queued** → promoted, then `FAILED "recipe not configured: <name>"`; the next queued run follows (D5).
8. **Cancel races promotion** → exactly one wins: the row is deleted and never promoted, or it is promoted and cancel returns `NOT_QUEUED` (A7).
9. **Trigger arrives while idle** → `wake()` starts it without waiting for the poll.
10. **Row inserted without `wake()`** → picked up within `dispatch_poll_s`.
11. **Stop during PREPARING / COLLECTING** → stage returns `Stopped`, no status write, thread ends; resume continues it.
12. **Stage raises a bug (`ValueError`, `ScoreDataError`)** → run `FAILED "analytics error: …"`, queue continues (D3).
13. **Database locked while writing `FAILED`** → CRITICAL, back off one poll, retry from the top; nothing stays half-written.
14. **Another writer moved the run (stale executor)** → transition returns `False` or the stage returns `Abandoned`; the executor writes nothing more to that run.
15. **All records error-free except unanswerable errors** → still `INCOMPLETE`; N counts all golden items (A3).

## Testing Criteria

Unit tests use a real `Store` on a temporary SQLite file, scripted fake stages (outcome sequences, optional side effects such as writing records or raising), temporary golden and manifest files, and a fake clock. One wiring test runs the real stages against the gRPC `FakeRecipe` (`tests/recipe_fake.py`) and the ingest fakes. No test sleeps for real beyond a short bounded join; the loop is driven with `run_once()` where possible.

### Dispatch (A1, A5, A6)
- **D1** Idle store: `run_once()` returns `False` and writes nothing.
- **D2** Two queued runs: passes drive the older first, then the newer; each ends terminal before the next is promoted.
- **D3** Active run present plus queued runs: the active one is driven first (resume before promote).
- **D4** `wake()` from another thread while the worker waits: the queued run is promoted well before `dispatch_poll_s` (poll set high in the test).
- **D5** Row inserted without `wake()`: picked up after the poll interval (poll set to 1 s, bounded wait).
- **D6** `start()` twice raises; `wake()` before `start()` is harmless; `stop()` returns `True` and the thread is gone.

### Stage edges and publish (A2, A3)
- **X1** Happy path: `Ready`, `Collected(errored=0)`, `Scored` → `COMPLETE`, `failure_reason` null, `finished_at` set.
- **X2** `Failed(r)` from PREPARING → `FAILED` with exactly r; COLLECTING and SCORING never called.
- **X3** `Failed(r)` from COLLECTING → `FAILED` r; scorer never called.
- **X4** Records with 2 errors out of 25 items → `INCOMPLETE "2/25 queries errored"`.
- **X5** Only an unanswerable item errored → `INCOMPLETE "1/25 queries errored"`.
- **X6** `Abandoned` from any stage, and a transition that returns `False` (status moved behind the executor's back): no further write to that run; the loop continues to the next queued run.

### Resume (PRD "Resume", section 10 rows)
- **R1** Run stored in PREPARING: driven from `prepare`, not re-promoted; `preparing_started_at` unchanged.
- **R2** Run stored in COLLECTING: `prepare` never called; `collect` called.
- **R3** Run stored in SCORING with score rows already written: re-scored and published `COMPLETE`; `prepare`/`collect` never called.
- **R4** Stage returns `Stopped`: status unchanged, `run_once` returns, worker thread exits after `stop()`; a new executor on the same store resumes the run from that stage.
- **R5** Resume with a fingerprint mismatch reported by the stage (`Failed("recipe config changed: …")`) → `FAILED` with that reason; a run in SCORING is driven without any recipe call (fake client asserts zero calls).

### Golden and corpus checks (D4)
- **V1** Golden version on disk differs at PREPARING entry → `FAILED "golden set changed since enqueue: <a> -> <b>"`, no stage called.
- **V2** Corpus hash on disk differs at PREPARING entry → `FAILED "corpus changed since enqueue: <a> -> <b>"`.
- **V3** Golden changes between PREPARING and COLLECTING (fake prepare edits the file, then returns `Ready`) → `FAILED` at COLLECTING entry.
- **V4** Golden changes before SCORING (resumed run in SCORING) → `SCORING → FAILED` with the changed reason.
- **V5** Golden file unparseable at entry → `FAILED "golden set invalid: <first error>"`; manifest unparseable → `"corpus manifest invalid: <first error>"`.
- **V6** A drafts file present does not fail a run (Decision 17 is #8's gate).

### Recipe config (D5)
- **C1** Recipe missing from config: promoted run ends `FAILED "recipe not configured: <name>"`; the next queued run is then driven.
- **C2** Configured endpoint differs from `run.endpoint`: the stage factory receives the configured endpoint and a WARNING naming both is logged (captured at WARNING, asserted present).

### Exceptions (D3)
- **E1** Each stage raising `ValueError`: run `FAILED "analytics error: ValueError: …"` (including SCORING via D2); the next queued run is driven.
- **E2** Reason longer than 500 chars is clipped to 500.
- **E3** `FAILED` write raises `sqlite3.OperationalError`: CRITICAL logged, loop waits one poll then retries; once the store works again the run is resumed and finished. The thread is alive throughout.
- **E4** An exception never escapes `run_once()` or kills the worker thread.

### Store edge and cancel (D2, A7)
- **S1** `transition(SCORING, FAILED, failure_reason=...)` succeeds; without a reason raises `ValueError`; `LEGAL_EDGES` test updated.
- **S2** Cancel of a queued run before the pass: never promoted, the next one is.
- **S3** Cancel after promotion returns `NOT_QUEUED`; the run completes normally.

### Wiring
- **W1** Real `ReadinessLoop`, `Collector` and `Scorer` against the gRPC `FakeRecipe` and the ingest fakes, a 3-document manifest and a small golden set: one run goes `QUEUED → … → COMPLETE` with records and score rows written.
- **W2** Same, with one scripted Retrieve `INVALID_ARGUMENT` → `INCOMPLETE "1/N queries errored"`.

## Dependencies

- #1 store (`promote_oldest`, `transition`, `cancel`, `runs_in_status`, `records`) — done.
- #2 recipe client and config — done.
- #3 ingest driver — done.
- #4 readiness loop, #5 collector, #6 scorer — done.
- Golden-set epic: `load_golden`, `golden_version`, `load_manifest`, `corpus_hash`, `analytics.paths`.
- Branch `feature/eval-executor` from `rag_eval` (trunk rule).
