# Plan: Run executor, outbox dispatcher, cancel, resume

**Spec**: .planning/specs/eval-executor.md
**Epic**: `rag-eval-retrieval-e2e`, feature 7
**Created**: 2026-12-24
**Status**: done
**Branch**: `feature/eval-executor` from `rag_eval` (`3e8826f`), worktree `.worktrees/eval-executor`. On the owner's go, it is merged locally into `rag_eval` with `--no-ff`.

---

## Stack

Python 3.13 uv package `services/analytics`. There is no Kotlin and no Next.js, so the spartan Controller/Manager/Repository layering does not apply. The executor is the top of the run flow:
- It calls the store (#1) for every status edge.
- It calls the three stages (#4 `ReadinessLoop.prepare`, #5 `Collector.collect`, #6 `Scorer.score`), which never change status.
- It reads the golden set and the corpus manifest (golden-set epic).
- #8 will call it (`start`, `wake`, `stop`); nothing below calls it.

Run tests with `cd services/analytics && uv run pytest -W error`. Baseline: 1045 tests, all green on `rag_eval` (`3e8826f`).

## Facts checked while planning (2026-12-24)

- **Store.** `promote_oldest() -> Run | None` (None when nothing is queued or a run is active). `transition(run_id, expected, new, *, failure_reason) -> bool` raises `IllegalTransition` for an edge outside `LEGAL_EDGES` before any SQL, raises `ValueError` when `FAILED`/`INCOMPLETE` lacks a reason, returns `False` on a stale status. `runs_in_status(*statuses)`, `get_run(id)`, `records(id)` (question_id order), `cancel(id) -> CancelResult`. `upsert_record` is fenced to `COLLECTING`.
- **No migration for D2.** `0001_create_run.sql` constrains status values and `(failure_reason IS NOT NULL) = (status IN ('FAILED','INCOMPLETE'))`, `(finished_at IS NOT NULL) = terminal`. No `CHECK` encodes edges. `tests/store/test_models.py:29` pins `LEGAL_EDGES` exactly; `tests/store/test_transitions.py:57` derives the illegal set from it, so it follows automatically.
- **Stages.** `ReadinessLoop(store, client, driver, run_config, clock).prepare(run, documents, stop) -> Ready | Failed | Stopped | Abandoned`; it waits with `stop.wait(readiness_poll_s)` between polls. `Collector(store, client, run_config, timer).collect(run, items, stop) -> Collected | Failed | Stopped | Abandoned`. `Scorer(store, tau).score(run, items) -> Scored | Abandoned`, raising `ValueError` on a golden version mismatch or a missing answerable record. All three raise `ValueError` when called in the wrong status.
- **Clients.** `RecipeClient(recipe: RecipeConfig, run: RunConfig)` opens one gRPC channel and has `close()`. `IngestDriver(recipe, minio, bucket_client, redis_client, corpus_dir)`; `build_minio_client(minio, credentials, run)` and `build_redis_client(redis, run)` exist; `load_minio_credentials(os.environ)`.
- **Golden and manifest.** `load_golden(path) -> GoldenSet(items, golden_version)` raises `GoldenError` (one problem per line) or `SetupError` (missing, BOM, not UTF-8). `load_manifest(path)` raises `ManifestError` (one problem per line). `corpus_hash(manifest)` lives in `manifest.py`. Both error types subclass `SetupError`, so "first error" is the first line of `str(error)`.
- **Paths.** `analytics.paths` has `GOLDEN_NAME`, `MANIFEST_NAME`, `find_eval_root`, `resolve_corpus_paths(corpus, manifest, cwd) -> CorpusPaths(corpus, manifest)`. There is no golden path helper; the golden file is `<eval root>/evals/golden.jsonl`.
- **Config.** `_load_run` reads the keys in `_RUN_INTS` with minimum 1. `tests/conftest.py` holds `SERVICE_TOML` and `service_config()`, which every fixture config uses: a new required key must be added there in the same commit or the strict loader fails every config test. `readiness_poll_s` is only in `analytics.toml` among non-test files.
- **Fakes.** `tests/store/store_helpers.py`: `FakeClock`, `identity(...)`, `run_in(store, status)`, `row(store, id)`. `tests/recipe_fake.py`: `FakeRecipe` gRPC server with per-method behaviour (`Script`, callables, `Abort`). `tests/ingest_fakes.py`: `FakeBucket`, `FakeRedis`. `tests/score_fakes.py`: `answerable`, `unanswerable`, `ctx`, `make_store`. `tests/golden_helpers.py`: `item`, `line`.
- **Import guard.** `tests/test_generated.py:42` parametrizes runtime modules that must not import `rag`/`generated`; `executor.py` joins it. `executor.py` must import `manifest.py` (not `corpus.py`, which reaches the extractor).

## Plan decisions

- **PD1 — SCORING needs no recipe (clarifies D5).** The recipe lookup and the per-run recipe client are built only for runs in PREPARING or COLLECTING. A run resumed in SCORING is scored with the executor's own `Scorer(store, tau)` and is not failed when its recipe has since left the config: scoring reads only stored records (PRD "Resume" skips the fingerprint check for the same reason). The spec's D5 says "at promote and at resume"; this narrows it to the stages that call the recipe. **Accepted by the owner 2026-12-24; spec D5 amended.**
- **PD2 — Stage factory.** `RecipeStages` is a small protocol: `prepare(run, documents, stop)`, `collect(run, items, stop)`, `close()`. `StageFactory = Callable[[RecipeConfig], RecipeStages]`. The executor opens one per run when it first needs a recipe stage and closes it in `finally` when the run leaves `_drive`. The production factory `ProductionStages(store, config, credentials, corpus_dir)` builds the MinIO and Redis clients once and, per call, a `RecipeClient` + `IngestDriver` + `ReadinessLoop` + `Collector`. `Scorer` is passed to the executor separately (`scorer=Scorer(store, config.matcher.tau)` by default).
- **PD3 — `run_once()` is the unit; the thread is a thin loop.**
  ```
  run_once():
      if stop set: return False
      try:
          run = active run (runs_in_status ACTIVE)  or  promote_oldest()
          if run is None: return False
          _drive(run); return True
      except Exception: log CRITICAL; return False     # store unusable (D3 second half)
  worker():
      while not stop: if not run_once(): wake.wait(dispatch_poll_s); wake.clear()
  ```
  A `False` after a store failure therefore backs off one poll for free, and `run_once()` never raises (E4). `stop()` sets `stop` and `wake`, then joins. The wake event is cleared after the wait and before the next `promote_oldest`, so a `wake()` landing in between is still seen by the promote.
- **PD4 — `_drive(run)`.** Loops until the run leaves the executor:
  1. Re-read the row with `get_run`; gone or not active → return (log INFO if it changed under us).
  2. Entry check (D4): load the golden set (and on PREPARING the manifest), compare versions. A mismatch or load error → `_fail(run, reason)`, return.
  3. On PREPARING/COLLECTING: look up the recipe (D5), opening the `RecipeStages` once. Missing → `_fail`.
  4. Call the stage and map the outcome by the spec's A2 table. `Stopped` → return. `Abandoned` or a `transition` that returns `False` → log INFO, return.
  5. SCORING `Scored` → publish (A3) → return.

  The whole body sits in `try/except Exception`: on an exception, log ERROR with the traceback and `_fail(current run, analytics_error_reason(exc))`, where the current status is re-read from the store. A `_fail` that raises propagates to `run_once`, which logs CRITICAL (PD3).
- **PD5 — `_fail(run, reason)`.** `transition(run.id, run.status, FAILED, failure_reason=clip_reason(reason))`. Every active status has a `FAILED` edge after D2, so it never raises `IllegalTransition`. `False` → log INFO (another writer).
- **PD6 — Reason builders** (module level, A9): `golden_changed_reason(run_v, disk_v)`, `corpus_changed_reason(run_h, disk_h)`, `golden_invalid_reason(error)` and `manifest_invalid_reason(error)` (first line of `str(error)`), `recipe_missing_reason(name)`, `analytics_error_reason(exc)` → `"analytics error: <Type>: <message>"`, `incomplete_reason(m, n)` → `"M/N queries errored"`. All clipped with `readiness.clip_reason`.
- **PD7 — `EvalPaths(golden: Path, manifest: Path, corpus: Path)`**, a frozen dataclass in `executor.py` with `EvalPaths.discover(cwd)` built on `find_eval_root` + `resolve_corpus_paths(None, None, cwd)`; tests construct it directly with `tmp_path` files.
- **PD8 — Test fakes** in a new `tests/executor_fakes.py`:
  - `FakeStages(prepare=[...], collect=[...])`: each list holds outcomes or callables `(run) -> outcome` (for side effects: writing records, editing the golden file, raising). Records every call and `close()`. `FakeScorer(outcomes)` the same for `score`.
  - `write_golden(path, items)` and `write_manifest(path, n)` returning the version/hash, and `make_executor(tmp_path, **overrides)` that builds store, files, config (from `conftest.service_config()`), `EvalPaths`, and enqueues with matching `golden_version` and `corpus_hash`.
  - `ok_records(store, run, ids)` / `error_record(...)` helpers that write records while the run is COLLECTING (fenced).
  Fake-stage tests use small golden sets (3–5 items); the spec's "2/25" examples become "2/5" with the same rule.
- **PD9 — Thread tests are bounded.** Thread tests set `dispatch_poll_s` explicitly (30 for D4 so only `wake()` can explain a fast pickup; 1 for D5), wait on a `threading.Event` the fake stage sets, with a 5 s cap, and always `stop(timeout=5)` in a fixture finalizer. Everything else uses `run_once()` with no thread.
- **PD10 — Wiring tests use real time sparingly.** W1/W2 use `readiness_poll_s = 1` (the config minimum) and a `FakeRecipe` `IndexStatus` callable that answers `NOT_INDEXED` on the first call and `INDEXED` after, so W1 costs about one second. The corpus is 3 small text files in `tmp_path` whose `doc_hash` is their real SHA-256 (the driver re-hashes, #3 D3). W2 starts already indexed (no wait).
- **PD11 — Log tests** capture at the guarded level and assert the line was captured (gotcha from #5).
- **PD12 — The CLI nice-to-have (`analytics executor --once`) is not planned.** #8 gives the real entry point; add it only if the owner asks.

## Components

| Component | Type | Purpose |
|-----------|------|---------|
| `RunExecutor` | Stage orchestrator (top layer) | Loop, dispatch, resume, edges, publish, thread lifecycle |
| `RecipeStages` / `StageFactory` | Protocol | Per-run recipe stages, injectable for tests |
| `ProductionStages` | Factory | Builds real client, driver, readiness loop, collector from `Config` |
| `EvalPaths` | Value object | Golden, manifest and corpus locations |
| Reason builders | Pure functions | Exact `failure_reason` texts |
| `LEGAL_EDGES` | Store model (changed) | Adds `SCORING → FAILED` |

## File locations (new)

| File | Location | Purpose |
|------|----------|---------|
| `executor.py` | `services/analytics/src/analytics/` | Everything above except the store change |
| `executor_fakes.py` | `services/analytics/tests/` | PD8 fakes and builders |
| `test_executor.py` | `services/analytics/tests/` | D1–D3, X1–X6, R1–R5, S2–S3 |
| `test_executor_checks.py` | `services/analytics/tests/` | V1–V6, C1–C2 |
| `test_executor_errors.py` | `services/analytics/tests/` | E1–E4 |
| `test_executor_thread.py` | `services/analytics/tests/` | D4–D6, R4 thread half |
| `test_executor_wiring.py` | `services/analytics/tests/` | W1–W2 |

## Files to change

| File | What changes | Why |
|------|-------------|-----|
| `src/analytics/store/models.py` | `(SCORING, FAILED)` in `LEGAL_EDGES`; comment updated | D2 |
| `tests/store/test_models.py` | Pinned edge set; S1 | D2 |
| `src/analytics/config.py` | `dispatch_poll_s` in `RunConfig` and `_RUN_INTS` | A6 |
| `analytics.toml` | `dispatch_poll_s = 5` with a comment | A6 |
| `tests/conftest.py` | `SERVICE_TOML` and `service_config()` gain the key | Strict loader |
| `tests/test_config.py` | Missing / 0 / non-integer cases for the key | A6 |
| `tests/test_generated.py` | `executor.py` in the G3 parametrize | Import guard |
| `README.md` | Executor paragraph next to the readiness text (line ~115) | Docs |

## Tasks

### Phase 0: Setup

| # | Task | Files |
|---|------|-------|
| 0 | Worktree `.worktrees/eval-executor` on a new branch `feature/eval-executor` from `rag_eval`. `.planning` is tracked, so planning edits stay in the main checkout. `uv sync`, baseline 1045 green. Raise PD1 with the owner. No commit. | — |

### Phase 1: Foundations (depends on Phase 0; tasks 1 and 2 parallel)

| # | Task | Files |
|---|------|-------|
| 1 | D2 edge. S1 first, seen red (`IllegalTransition`), then add the edge. Confirm `test_transitions.py` still passes with the derived illegal set. | `store/models.py`, `tests/store/test_models.py` |
| 2 | A6 config key. Config tests first (missing, `0`, `true`, `"5"`), seen red; then `RunConfig`, `_RUN_INTS`, `analytics.toml`, and the conftest fixture in the same commit (4 files: the strict loader forces it). | `config.py`, `analytics.toml`, `tests/conftest.py`, `tests/test_config.py` |

### Phase 2: Executor core (depends on Phase 1)

| # | Task | Files |
|---|------|-------|
| 3 | `executor.py` skeleton: reason builders (PD6), `EvalPaths` (PD7), `RecipeStages`/`StageFactory` (PD2), `RunExecutor.__init__`, `run_once` (PD3) and `_drive` (PD4) with the A2 table, `_fail` (PD5) and publish (A3), but no D3 handler yet beyond PD3's store-failure catch. Fakes (PD8). Tests first, seen red: D1–D3, X1–X6, R1–R3, R5, S2, S3, plus the INFO edge-log check (PD11). Add `executor.py` to the G3 parametrize. | `executor.py`, `tests/executor_fakes.py`, `tests/test_executor.py` (+ one line in `tests/test_generated.py`) |
| 4 | Entry checks D4 and recipe lookup D5 (with PD1). Tests first: V1–V6, C1–C2 (WARNING captured and asserted). | `executor.py`, `tests/test_executor_checks.py` |
| 5 | D3 handler in `_drive` and the CRITICAL path. Tests first: E1 (each stage, including SCORING via D2), E2, E3 (store patched to raise on the `FAILED` write, then restored: the next `run_once` resumes and finishes), E4. Prove E1 is not vacuous: removing the handler must make it fail. | `executor.py`, `tests/test_executor_errors.py` |

### Phase 3: Thread and production wiring (depends on Phase 2; tasks 6 and 7 parallel)

| # | Task | Files |
|---|------|-------|
| 6 | `start`, `wake`, `stop`, worker loop (PD3, PD9). Tests first: D4, D5, D6, R4 (stop during a fake PREPARING that blocks on the stop event; a second executor on the same store resumes it). | `executor.py`, `tests/test_executor_thread.py` |
| 7 | `ProductionStages` (PD2). Tests first: W1, W2 (PD10) with real stages against `FakeRecipe` and the ingest fakes; check the recipe client is closed after the run. | `executor.py`, `tests/test_executor_wiring.py` |

### Phase 4: Docs and acceptance (depends on all)

| # | Task | Files |
|---|------|-------|
| 8 | README paragraph (loop, edges, D2–D5 reasons, `wake()` contract for #8). Acceptance: `uv run pytest -W error` green (1045 + new), `ruff check` clean on changed files, new files through `ruff format`, `git status` clean apart from the intended files. Build notes go into this plan. | `README.md` |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---------------|-------|-----|
| A | 1, 2 | Independent files |
| B | 6, 7 | Different methods and test files on top of task 5 |

| Sequential | Depends on | Why |
|-----------|-----------|-----|
| 3 | 1, 2 | Uses the SCORING edge (publish path tests) and `dispatch_poll_s` |
| 4 | 3 | Extends `_drive` |
| 5 | 4 | Handler wraps the entry checks too |
| 6, 7 | 5 | Thread and wiring rely on the final `_drive` |
| 8 | 1–7 | Acceptance over everything |

## Testing plan (spec IDs → tasks)

| Spec IDs | Task | Layer |
|---|---|---|
| S1 | 1 | Data (store edge) |
| config cases (A6) | 2 | Config |
| D1–D3, X1–X6, R1–R3, R5, S2, S3 | 3 | Business logic (fake stages, real store) |
| V1–V6, C1–C2 | 4 | Business logic |
| E1–E4 | 5 | Business logic, failure paths |
| D4–D6, R4 | 6 | Concurrency (real thread, bounded) |
| W1, W2 | 7 | Integration (real stages, gRPC fake, ingest fakes) |

No HTTP or UI tests: there is no API in this feature (#8).

**Spec edge cases → tests:**

| Edge case | Tests |
|---|---|
| 1 restart with active + queued | D3 |
| 2 new fingerprint on resume | R5 |
| 3 restart after scoring | R3 |
| 4 golden edited while COLLECTING | V3 (and V1 shape at COLLECTING entry) |
| 5 golden edited after COLLECTING | V4 |
| 6 manifest edited before promote | V2 |
| 7 recipe removed while queued | C1 |
| 8 cancel races promotion | S2, S3 |
| 9 trigger while idle | D4 |
| 10 row without `wake()` | D5 |
| 11 stop mid-stage | R4 |
| 12 stage bug | E1 |
| 13 DB locked on `FAILED` | E3 |
| 14 stale executor | X6 |
| 15 only an unanswerable errored | X5 |

## Gate 2

**Architecture**
- [x] Follows existing patterns: stages stay outcome-returning (#4 D4, #5 A1, #6 A5); the executor is the only caller of `transition` besides tests; store stays the only SQL.
- [x] Each layer calls only the layer below: executor → stages/store/golden/manifest; stages unchanged.
- [x] Files in the right directories (`src/analytics/`, `tests/`).

**Task breakdown**
- [x] All files to change listed (8).
- [x] All new files listed with locations (7).
- [x] Tasks small: each one method group plus its tests; task 2 is 4 files by necessity (noted).
- [x] Dependencies clear (table above).
- [x] Parallel vs sequential marked.

**Testing**
- [x] Data layer: S1 (edge), S2/S3 (cancel races on the real store).
- [x] Business logic: tasks 3–5.
- [x] Integration: W1/W2; HTTP is #8.
- [x] UI: not applicable.
- [x] Every spec edge case mapped.

PD1 accepted by the owner 2026-12-24.

## Build notes (2026-12-24)

- Branch `feature/eval-executor`, worktree `.worktrees/eval-executor`. Commits `46177ed` (edge + config), `8b6ca16` (core, checks, failure policy), `525ea3e` (thread, production stages), `10a80bc` (README), `47de4a7` (review round 1). Merged locally --no-ff into `rag_eval` as `6b2f313` (not pushed); 1103 tests green on the merge.
- Tests: 1103 green under `-W error` (1045 baseline + 58 new; the illegal-edge parametrize lost one case when `SCORING -> FAILED` became legal). Thread tests ran 15x with no flake (reviewer) plus 3x after round 1.
- Tasks 3-5 were written code-first, so red was never seen. Compensated with mutation checks (publish, resume, golden/corpus checks, recipe lookup, D3 handler, `wake()`, client `close()`); every mutant fails at least one test. One equivalent mutant (ignoring a lost `_move`) is now pinned by a log assertion in X6.
- Wiring gotcha: `ReadinessLoop` reads `utc_now`, so a store with `FakeClock` makes `preparing_started_at` look days old and the readiness timeout fires. W1 uses the real clock for the store.
- Thread-test gotcha: `time.sleep` cannot prove the worker is idle. `signal_idle()` wraps `run_once` and sets an event when a pass finds nothing.
- E3 via the worker: after a failed `FAILED` write the next pass resumes and calls the stage again, so the fake script needs the failure twice.
- Review round 1 PASS (2 MEDIUM, 8 LOW). Fixed: D4 idle signal, thread-level E3/E4 test, `_step` as `match` with `_end_on -> NoReturn`, `_OpenedStages` instead of a list out-param, `EvalPaths.discover` simplified (+ test), import order, recipe client closed when stage construction fails (+ test). Not changed: line width (ruff default, no repo config); spin on a stage that keeps returning `Abandoned` with an unchanged status (cannot happen with the real stages).
- **For #8 (reviewer item 8):** `failure_reason` for D3 holds `str(error)` as the spec says. If #8 exposes it over HTTP, a client-library message could in theory carry a connection string; nothing logs or stores secrets today. Decide in #8's spec whether to show it as is.
