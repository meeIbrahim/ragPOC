# Spec: Collect stage (COLLECTING)

**Created**: 2026-12-24
**Status**: done
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-retrieval-e2e`, feature 5
**Source**: epic brief #5, Decisions 12, 19, 21; PRD rev 3.1 section 8 step 3 and "Resume", section 10 rows "Analytics dies during `COLLECTING`", "Recipe goes down during `COLLECTING`", "Recipe config changes (new fingerprint)"; `docs/spikes/eval-e2e-spike.md` (Retrieve is bit-identical across passes, so no tie-break, Decision 14); #4 spec D4 and A2 (outcome pattern, fingerprint check)
**Size**: S (up to 1 day)

---

## Problem

A run that reaches `COLLECTING` has no code to query the recipe. #2 can call `Retrieve`, and #1 can store a record (`Store.upsert_record`). Nothing retrieves for each golden question, times the call, stores the contexts, or stops when the recipe dies. Without this stage, #6 has nothing to score and #7 cannot chain PREPARING to SCORING.

## Goal

A collect stage in `services/analytics` that takes a `COLLECTING` run and its golden items. It returns one outcome and never moves the run out of `COLLECTING` itself (same rule as #4 D4). Done when:
- `Collector.collect(run, items, stop)` leaves every golden item, `unanswerable` included (Decision 21), with one record: the retrieved contexts, or the error. It then returns `Collected`. It returns `Failed(reason)` when the recipe is unreachable or its config changed, and `Stopped` or `Abandoned` as in #4.
- A second call on the same run (resume) calls `Retrieve` only for questions that lack an error-free record.
- Every PRD section 10 row listed under Source has a passing test.
- The approved test list passes, and the existing 959 tests stay green.

## User stories

1. **As the builder of #7 (owner or coding agent)**, I want one call, `collect(run, items, stop)`, that returns `Collected` or `Failed(reason)`. #7 then applies `COLLECTING → SCORING` or `COLLECTING → FAILED` with its conditional update, and every status edge stays in one place.
2. **As the eval operator**, when the recipe dies during COLLECTING, I want the run to end `FAILED` with "recipe unreachable during COLLECTING: …". I do not want an `INCOMPLETE` run with 25 errored records. A short blip that the recipe recovers from should still give a `COMPLETE` run.
3. **As the eval operator**, if analytics restarts mid-COLLECTING, I want the run to continue. Questions that already have an error-free record are not asked again. Errored ones are asked again.

## Owner decisions (Q&A 2026-12-24)

- **D1 — Scope as drafted.** The problem, user stories and out-of-scope list above and below are as drafted by the agent.
- **D2 — `collect()` probes the fingerprint first.** Before the first `Retrieve`, `collect()` calls `RecipeClient.probe()` once and compares the result with `run.fingerprint`:
  - The fingerprints differ: return `Failed("recipe config changed: fingerprint <old> -> <new>")` and send no `Retrieve`. This is the PRD "Resume" rule for runs in `COLLECTING`.
  - `RecipeUnreachable`: return `Failed("recipe unreachable during COLLECTING: <error>")` at once, with no streak.
  - Any other `RecipeCallError`, including a protocol error: return `Failed(str(error))`.

  The probe runs on every call, including the fresh handoff from PREPARING, so there is one code path and #7 tests the check through `collect()`. `Retrieve` returns no fingerprint, so a config change in the middle of a collect is not detected. The window is the length of one collect, about 25 calls.
- **D3 — One retry pass at the end for unreachable errors.** After the main pass, `collect()` retries once every question of this call whose `Retrieve` raised `RecipeUnreachable`. The Decision 19 streak carries over into the retry pass and still applies there. Questions that failed with any other `RecipeCallError` (for example `INVALID_ARGUMENT`) are not retried in the same call, because they would fail the same way again. A blip of 1 or 2 errors that the recipe recovers from therefore still ends with every record error-free.

**Agent defaults (approved by the owner 2026-12-24):**
- **A1 — Outcomes.** `CollectOutcome = Collected | Failed | Stopped | Abandoned`, as frozen dataclasses in `src/analytics/collect.py`.
  - `Collected(total: int, errored: int)`: every item has a record; `errored` counts the records with an error. #6 and #7 read the records from the store; the counts are for logging and tests.
  - `Failed(reason)`: the same shape as `readiness.Failed`. #4's `Failed` is reused: import it, do not define a second one.
  - `Stopped`: shutdown was asked for between two questions. The run stays `COLLECTING`, and resume continues it.
  - `Abandoned`: an `upsert_record` returned `False`, so the run left `COLLECTING` under another writer. Stop at once and send nothing more.

  `Stopped` and `Abandoned` are #4's classes, reused.
- **A2 — Streak (Decision 19).** A `Retrieve` that raises `RecipeUnreachable` adds 1 to a consecutive count. Any answered `Retrieve` resets it to 0, including one that raises another `RecipeCallError` (the recipe answered). At `[run].unreachable_streak` (3), `collect()` returns `Failed("recipe unreachable during COLLECTING: <last error>")`. The probe (D2) does not count towards the streak.
- **A3 — Records for errors.** Every failed `Retrieve` writes an error record before the streak is checked, including the call that reaches the streak. A `FAILED` run then shows in `GET /runs/{id}/questions` (#8) which questions failed and why. The error text is `str(RecipeError)`, clipped to 500 characters.
- **A4 — Record JSON.** `contexts_json` is a JSON array in rank order: `[{"rank": 1, "text": "…", "doc_hash": "…", "score": 0.83}, …]`. It is written with `json.dumps(…, ensure_ascii=False, separators=(",", ":"))`. Python's float `repr` round-trips the proto's float32 score exactly, so two runs that get the same hits write the same bytes (the 1b "identical metrics" criterion). Fewer than `k` hits, including 0, is a valid error-free record (`"[]"` for none). An empty index is not an error at this stage: PREPARING has already checked that every document is indexed.
- **A5 — Latency.** Measure `time.perf_counter()` around the `Retrieve` call only, in milliseconds, as a float. Record it for errors too, because the column is `NOT NULL`, and a timeout's latency is close to the deadline, which is useful to see. The timer is injectable (`Callable[[], float]`), so tests check exact values.
- **A6 — Order and input.** Items are asked in ascending `id` order, which is the order `Store.records()` returns, so logs and the store line up. #7 passes the golden items of the version fixed at enqueue (Decision 7 is #7's check). `collect()` refuses an empty item list or duplicate ids with `ValueError`, because that is a caller bug. `k` is `run.k`, not `[run].k`, because the run fixed it at enqueue.
- **A7 — Skip set.** At the start of the call, read `Store.ok_question_ids(run.id)` once. Items in that set are skipped. Items with an error record, or with no record, are asked. A record whose `question_id` is not in `items` is left as is; #6 scores only the given items.
- **A8 — Shutdown.** `collect()` takes `stop: StopSignal` (#4's protocol). It checks `stop.is_set()` before each `Retrieve`, including in the retry pass. A call already in progress is not interrupted; it is bounded by `retrieve_deadline_s` (75 s).
- **A9 — Logging.** One INFO line at the start (run, items to ask, items skipped), one per retried question, and one per outcome. One DEBUG line per `Retrieve` (question id, hit count, latency). Question text is not logged.
- **A10 — Config.** No new keys. It uses `[run].unreachable_streak` and `[run].retrieve_deadline_s` (through the client).

## Requirements

### Must have

**Collector** (`src/analytics/collect.py`):
- `Collector(store, client, run_config, timer=time.perf_counter)` with `collect(run: Run, items: Sequence[GoldenItem], stop: StopSignal) -> CollectOutcome`.
- `collect()` raises `ValueError` if `run.status` is not `COLLECTING`, if `run.fingerprint` is null (a run cannot leave PREPARING without one), if `items` is empty, or if item ids repeat.
- Fingerprint probe first (D2).
- Main pass over items not in the skip set (A6, A7): `Retrieve(item.question, run.k)` through `RecipeClient.retrieve`, which already sends `namespace = eval` and `min_score = 0`; then one `upsert_record` with contexts (A4) or the error (A3), and latency (A5).
- Streak (A2) applied across the main pass and the retry pass.
- Retry pass (D3) over the questions of this call whose last error was `RecipeUnreachable`, in id order.
- Outcomes (A1). `Collected` is returned only when every item in `items` has a record (written now or found in the skip set).
- Reuse `readiness.Failed`, `Stopped`, `Abandoned`, `StopSignal`, `fingerprint_reason` and the 500-character clip. A shared `unreachable_reason` gains a COLLECTING variant: change the `during_preparing: bool` keyword to a stage name, and update #4's call sites and tests.

**Docs:**
- `services/analytics/README.md`: a short COLLECTING paragraph after the `ReadinessLoop.prepare` paragraph in "Service config (epic 3)" (what is asked, skip rule, streak, retry pass, outcomes).

### Nice to have
- None.

### Out of scope
- Status transitions: #7 applies `COLLECTING → SCORING` and `COLLECTING → FAILED` (A1, as #4 D4).
- Scoring, Hit@k, latency p50/p95, and error and timeout counts: #6.
- Golden version and corpus hash checks against the run: #7 (Decision 7).
- Parallel or concurrent `Retrieve` calls: the recipe shares one host Ollama (S19).
- Backoff or sleeps between retries: the retry pass runs straight after the main pass.
- Detecting a recipe config change during a collect (D2).
- A tie-break on hit order: the #0 spike showed `Retrieve` is bit-identical across passes (Decision 14).

## Data Model

No change. It uses `record` from #1 (`0002_create_record.sql`) through `Store.upsert_record`, which writes only while the run is `COLLECTING`, and `Store.ok_question_ids`.

## API Changes

None. There is no HTTP API yet (#8). The internal Python API is `Collector.collect` above.

## UI Changes

None.

## Edge Cases

1. **Analytics dies mid-pass** (PRD row). The records written so far stay. Resume reads the skip set and asks only the rest and the errored ones.
2. **The recipe goes down mid-pass** (PRD row, Decision 19). Three unreachable calls in a row write 3 error records, then return `Failed("recipe unreachable during COLLECTING: …")`.
3. **A short blip.** One unreachable call, then the recipe answers. The question gets an error record in the main pass, is retried in the retry pass, and its record is replaced with contexts. Result: `Collected(errored = 0)`.
4. **A blip at the end of the main pass.** The last 2 questions are unreachable (streak 2). The retry pass starts with streak 2. One more unreachable call fails the run; an answer resets the streak.
5. **`INVALID_ARGUMENT` on one question.** The error is recorded, not retried in this call, and the streak resets. Result: `Collected(errored = 1)`; #7 ends the run `INCOMPLETE`.
6. **A protocol error** (for example ranks out of order). Recorded as a call error, like 5.
7. **Fingerprint changed on resume** (PRD row "Recipe config changes"). `Failed("recipe config changed: …")`, with no `Retrieve` sent and no record written.
8. **Recipe unreachable at the probe.** `Failed` at once, with no streak and no record.
9. **Every item already has an error-free record** (a resume after the last record, before #7's transition). Only the probe is sent; the result is `Collected`. The call is idempotent.
10. **Another writer moved the run** (a stale collector). `upsert_record` returns `False`, so the result is `Abandoned` and nothing more is sent.
11. **Stop between questions.** `Stopped`, with the records so far kept.
12. **Zero hits** for a question. An error-free record with `"[]"` (A4).
13. **Unanswerable items.** Asked and recorded like any other item (Decision 21).

## Testing Criteria

Unit tests use the in-process fake `RagEngineService` from #2 (`tests/recipe_fake.py`) and a real temporary SQLite store (Decision 12). Time comes from an injected timer, with no sleeps. Test list approved by the owner 2026-12-24 (PRD 0.4).

### Happy path
- **H1** A fresh run with 4 items (one `unanswerable`) → `Collected(total = 4, errored = 0)`; 4 records, each with the fake's hits as JSON in rank order (A4); the fake saw `namespace = eval`, `min_score = 0` and `k = run.k`.
- **H2** Latency is the injected timer's difference in ms, for a success and for an error (A5).
- **H3** Items are asked in ascending id order, whatever order they are passed in (A6).
- **H4** Same hits on two runs → byte-identical `contexts_json` (A4, the 1b criterion).
- **H5** Zero hits → record `"[]"`, no error (edge 12).

### Resume and skip (A7)
- **R1** Two items already have error-free records, and one has an error record → only 2 `Retrieve` calls (the errored one and the missing one) (edge 1).
- **R2** All items have error-free records → one probe, no `Retrieve`, `Collected` (edge 9).
- **R3** An errored record that now succeeds is replaced: contexts set, error null, `updated_at` moved.

### Unreachable and retry (D3, A2, A3)
- **U1** 3 unreachable in a row → `Failed("recipe unreachable during COLLECTING: …")`, 3 error records, no 4th call (edge 2).
- **U2** Unreachable, answer, unreachable, answer … never 3 in a row → no failure; the unreachable ones are retried (edge 3).
- **U3** One blip, recovered in the retry pass → `Collected(errored = 0)`, record replaced (edge 3).
- **U4** Streak 2 at the end of the main pass, then 1 more unreachable in the retry pass → `Failed` (edge 4).
- **U5** A question that is unreachable in both passes, with the streak under 3 → `Collected(errored = 1)`, the error kept, no third try in this call.
- **U6** A call error (`INVALID_ARGUMENT`) resets the streak: unreachable, unreachable, `INVALID_ARGUMENT`, unreachable → no failure.

### Call errors (A3)
- **E1** `INVALID_ARGUMENT` → error record with `str(RecipeCallError)`, not retried, `Collected(errored = 1)` (edge 5).
- **E2** A protocol error (bad ranks from the fake) → recorded as a call error (edge 6).
- **E3** An error text longer than 500 characters is clipped.

### Fingerprint probe (D2)
- **F1** Different fingerprint → `Failed("recipe config changed: fingerprint <old> -> <new>")`, no `Retrieve`, no record (edge 7).
- **F2** Probe unreachable → `Failed("recipe unreachable during COLLECTING: …")` at once, no record (edge 8).
- **F3** Probe call error → `Failed(str(error))`.
- **F4** The probe does not count towards the streak: probe answers, then 2 unreachable, then an answer → no failure.

### Guards and plumbing
- **G1** `ValueError` on: run not `COLLECTING`, null fingerprint, empty items, duplicate ids.
- **G2** The run is moved to `FAILED` by another writer after the first record → `Abandoned`, no further call (edge 10).
- **G3** Stop set after 2 questions → `Stopped`, 2 records, no third call; stop set before the retry pass → `Stopped` (edge 11, A8).
- **G4** An `unanswerable` item is asked and recorded (edge 13, Decision 21).
- **G5** #4's tests still pass after the `unreachable_reason` signature change, and the PREPARING reason text is unchanged.

### Live (manual or `-m ollama`, not in `make test`)
- **L1** Deferred to #9's acceptance run, as #4 PD11: two runs on recipe A give byte-identical records.

## Dependencies

- #1 analytics store (`upsert_record`, `ok_question_ids`, `Run`): done (`fd1629e`).
- #2 recipe client (`retrieve`, `probe`, error types) and its fake: done (`da9caba`).
- #4 readiness (`Failed`, `Stopped`, `Abandoned`, `StopSignal`, reason helpers): done (`ef0358f`).
- Golden-set epic: `GoldenItem` and `ItemType` from `analytics.golden`.
- Used by: #6 (reads the records), #7 (calls `collect` and applies the transition).
