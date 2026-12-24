# Plan: Collect stage (COLLECTING)

**Spec**: .planning/specs/eval-collect.md
**Epic**: `rag-eval-retrieval-e2e`, feature 5
**Created**: 2026-12-24
**Status**: done
**Branch**: `feature/eval-collect` from `rag_eval` (`618fb61`), worktree `.worktrees/eval-collect`. On the owner's go, it is merged locally into `rag_eval` with `--no-ff`.

---

## Stack

Python 3.13 uv package `services/analytics`. There is no Kotlin and no Next.js, so the spartan Controller/Manager/Repository layering does not apply. The collector is a stage component in the middle layer, like #4's readiness loop:
- It calls the store (#1) and the recipe client (#2).
- #7's executor calls it.
- It never calls `Store.transition` (spec A1).

Run tests with `cd services/analytics && uv run pytest -W error`. Baseline: 959 tests, all green on `rag_eval` (`618fb61`).

## Facts checked while planning (2026-12-24)

- **`Store.upsert_record(run_id, question_id, *, contexts_json=None, error=None, latency_ms)`** writes only while the run is `COLLECTING` and returns `False` otherwise: this is the `Abandoned` signal (spec A1). It raises `ValueError` unless exactly one of `contexts_json` and `error` is given. The upsert replaces `contexts_json`, `latency_ms`, `error` and `updated_at`, and keeps `created_at` (R3).
- **`Store.ok_question_ids(run_id) -> set[str]`** returns the ids whose record has `error IS NULL` (A7). `Store.records(run_id)` returns records in `question_id` order.
- **`Store(path, now=...)` takes an injectable clock**; `tests/store/store_helpers.py` has `FakeClock` (`__call__`, `advance`), `identity()` and `run_in(store, status)`. `run_in` drives a run to `COLLECTING` through `transition` but never records a fingerprint. `collect()` refuses a null fingerprint (spec G1), so the tests need their own helper (PD3).
- **`RecipeClient.retrieve(query, k) -> tuple[Hit, ...]`** sends `namespace = NAMESPACE_EVAL` and `min_score = 0.0`. It raises `RecipeProtocolError` for more than `k` hits or ranks other than `1..n`. `probe()` is `index_status([]).fingerprint` and raises `RecipeProtocolError` on an empty fingerprint.
- **Error mapping:** `UNAVAILABLE` and `DEADLINE_EXCEEDED` → `RecipeUnreachable`; any other status → `RecipeCallError`; `str()` is a ready failure reason.
- **`tests/recipe_fake.py`** (#2): `FakeServicer.behaviour[method]` holds one response, an `Abort(code, details)`, an exception or a `Sleep`, for every call of that method. It records `requests[method]`. There is no per-call script yet, and the collect tests need one (PD2).
- **`readiness.py` exports** `Failed`, `Stopped`, `Abandoned`, `StopSignal`, `fingerprint_reason`, `unreachable_reason(error, *, during_preparing: bool)` and `_clip` with `REASON_LIMIT = 500`. `unreachable_reason` has two call sites (`readiness.py:301`, `:305`) and three test uses (`tests/test_readiness.py:105`, `:108`, `:117`).
- **`readiness_fakes.FakeStop(clock, set_after)`** counts `wait()` calls. `collect()` only calls `is_set()` (spec A8), so it needs a stop that trips after N `is_set()` checks (PD4).
- **G3 containment** is `tests/test_generated.py::test_g3_runtime_modules_never_import_rag_service`, parametrized over `["config.py", "recipe_client.py", "ingest_driver.py", "readiness.py"]`.
- **`GoldenItem(id, question, golden_answer, type, evidence, tags, provenance)`** is a frozen dataclass; tests build it directly, as `tests/test_golden_version.py` does.
- **Proto `Hit.score` is a `float` (32-bit).** Python receives a double holding the float32 value; `json.dumps` writes its shortest round-trip `repr`, so equal hits give equal bytes (spec A4, H4).

## Plan decisions

- **PD1 — Real client against the in-process gRPC fake.** The collect tests build a real `RecipeClient` against `FakeRecipe` (as the spec's Testing Criteria say), not a Python stub as in #4. Then the error mapping, the request fields (H1) and the protocol checks (E2) are the real ones. `UNAVAILABLE` aborts return in milliseconds, so the U tests stay fast.
- **PD2 — Per-call script in `recipe_fake.py` (additive).** `FakeServicer.behaviour[method]` may also be:
  - a `Script(steps)`: each call takes the next step, and the last one repeats;
  - a callable `request -> step`, for answers that depend on the query.

  A step is any behaviour the servicer already accepts. The existing #2 tests are not changed, and they pin the old single-behaviour form.
- **PD3 — Test helpers in `tests/collect_fakes.py`, a plain module** (the #1 gotcha: not a conftest):
  - `collecting_run(store, fingerprint="fp-a") -> Run`: enqueue, `promote_oldest`, `record_fingerprint`, `transition(PREPARING → COLLECTING)`, `get_run`.
  - `item(id, question=None, type=ItemType.SINGLE_FACT) -> GoldenItem` and `items(*ids)`.
  - `hits(*specs) -> rag_pb2.RetrieveResponse`, from `(text, doc_hash, score)` tuples, ranked 1..n.
  - `unavailable()` → `Abort(UNAVAILABLE, "down")`, and `invalid()` → `Abort(INVALID_ARGUMENT, "bad")`.
  - `FakeTimer(step_s)`: each call returns the previous value plus `step_s`. The collector reads the timer once before and once after each `Retrieve`, so each latency is exactly `step_s * 1000` ms (H2).
  - `CountingStop(trip_after)`: `is_set()` returns `True` from its `trip_after`-th call on, and `wait()` is unused.
- **PD4 — Module shape (`src/analytics/collect.py`):**
  - `Collected(total: int, errored: int)`, and `CollectOutcome = Collected | Failed | Stopped | Abandoned`, with the last three imported from `readiness`.
  - `Collector(store, client, run_config, timer=time.perf_counter)` and `collect(run, items, stop)`.
  - Private `_Fail(reason)` and `_Abandon`, raised inside and caught in `collect`, as in `readiness.py`.
  - Private `_ask(run, item, state) -> RecipeError | None`: it does one `Retrieve`, writes one record, updates the streak and raises `_Fail` at the streak limit.
  - `_CallState`: `streak: int` and `unreachable_ids: list[str]` (the retry-pass candidates, D3).
- **PD5 — Order inside `collect`:**
  1. Entry checks (G1): run status, fingerprint, empty items, duplicate ids.
  2. Sort items by id (A6).
  3. Probe (D2): `RecipeUnreachable` → `Failed(unreachable_reason(error, stage="COLLECTING"))`; `RecipeCallError` → `Failed(str(error))`; a different fingerprint → `Failed(fingerprint_reason(old, new))`.
  4. `skip = store.ok_question_ids(run.id)` (A7).
  5. Main pass over the items not in `skip`. Before each: `stop.is_set()` → `Stopped`.
  6. Retry pass over `unreachable_ids` in id order. The list is snapshotted and cleared first, so a question that is unreachable again in the retry pass is not added a second time. Before each: `stop.is_set()` → `Stopped`.
  7. `errored` = the count of `records(run.id)` for the given ids with `error` set → `Collected(len(items), errored)`.
- **PD6 — Streak arithmetic (A2):** on `RecipeUnreachable`, `streak += 1` *after* the error record is written (A3); if `streak >= unreachable_streak`, raise `_Fail(unreachable_reason(last, stage="COLLECTING"))`. On a success or on a `RecipeCallError`, `streak = 0`. The probe does not touch the streak (F4).
- **PD7 — `unreachable_reason(error, *, stage: str | None)`.** `None` gives `recipe unreachable: …` and a stage name gives `recipe unreachable during <stage>: …`. #4's two call sites become `stage=None` and `stage="PREPARING"`. The three #4 test uses are updated and keep asserting the same text (spec G5).
- **PD8 — Error text and clipping.** The record's `error` is `readiness._clip(str(error))`. `_clip` is private, so it is renamed `clip_reason` and exported (its six uses in `readiness.py` change with it) instead of importing an underscore name across modules.
- **PD9 — Logging** uses `logging.getLogger(__name__)`, per spec A9. There is no question text in logs; one `caplog` check in H1 asserts that the start line names the counts and no question text.
- **PD10 — L1 is not in this build's acceptance.** As #4 PD11, it is folded into #9's acceptance run.

## Components

| Component | Type | Purpose |
|---|---|---|
| `Collected`, `CollectOutcome` | Frozen dataclass / union | A1 |
| `Collector.collect` | Stage component | D2, D3, A2–A8 |
| `unreachable_reason(stage=)`, `clip_reason` | Shared reason helpers (changed) | PD7, PD8 |
| `Script`, callable behaviour | Fake extension | PD2 |
| `collecting_run`, `item(s)`, `hits`, `unavailable`, `invalid`, `FakeTimer`, `CountingStop` | Test helpers | PD3 |

## File locations (new)

| File | Location | Purpose |
|---|---|---|
| `collect.py` | `services/analytics/src/analytics/` | `Collected`, `Collector` |
| `collect_fakes.py` | `services/analytics/tests/` | PD3 helpers |
| `test_collect.py` | `services/analytics/tests/` | H, R, U, E, F, G1–G4 |

## Files to change

| File | What changes | Why |
|---|---|---|
| `services/analytics/src/analytics/readiness.py` | `unreachable_reason` takes `stage`; `_clip` → `clip_reason` | PD7, PD8 |
| `services/analytics/tests/test_readiness.py` | Three `unreachable_reason` calls use `stage=` | G5 |
| `services/analytics/tests/recipe_fake.py` | `Script` and callable behaviours | PD2 |
| `services/analytics/tests/test_generated.py` | G3 parametrize gains `collect.py` | Containment |
| `services/analytics/README.md` | COLLECTING paragraph after the `ReadinessLoop.prepare` one | Spec Docs |

## Tasks

### Phase 0: Setup

| # | Task | Files |
|---|------|-------|
| 0 | Create worktree `.worktrees/eval-collect` on a new branch `feature/eval-collect` from `rag_eval`. `.planning` is tracked, so planning edits stay in the main checkout. Run `uv sync` and the baseline (959). No commit. | — |

### Phase 1: Shared pieces

| # | Task | Files |
|---|------|-------|
| 1 | Reason helpers (PD7, PD8). Update the three G5 test calls first and watch them fail on the old keyword; then change `unreachable_reason` to `stage=`, rename `_clip` to `clip_reason`, update both call sites. The #4 suite stays green with unchanged text. | `readiness.py`, `tests/test_readiness.py` |
| 2 | Fake script (PD2) and helpers (PD3). Tests first, in `test_collect.py`: a `Script` of answer, `Abort`, answer gives those three results in order and then repeats the last; a callable sees the request. Then the code. The #2 suite stays green. | `tests/recipe_fake.py`, `tests/collect_fakes.py`, `tests/test_collect.py` |

### Phase 2: Collector (depends on Phase 1)

| # | Task | Files |
|---|------|-------|
| 3 | `collect` skeleton: entry checks, sort, probe (PD5 steps 1–4), the main pass with contexts and error records, latency, JSON (A4), `Collected`. Tests first: H1–H5, R1–R3, E1–E3, F1–F3, G1, G4. | `collect.py`, `tests/test_collect.py` |
| 4 | Streak and retry pass (PD5 step 6, PD6). Tests first: U1–U6, F4. | `collect.py`, `tests/test_collect.py` |
| 5 | Stop and stale writer (A8, A1). Tests first: G2 (a callable Retrieve behaviour that calls `store.transition(COLLECTING → FAILED)` on the 2nd question, then answers; assert `Abandoned` and that the 3rd question is never asked) and G3 (`CountingStop` before the 3rd question, and before the retry pass). Add `collect.py` to the G3 containment parametrize. | `collect.py`, `tests/test_collect.py`, `tests/test_generated.py` |

### Phase 3: Docs and acceptance (depends on Phase 2)

| # | Task | Files |
|---|------|-------|
| 6 | README paragraph. Acceptance: `uv run pytest -W error` green (959 + new), `ruff check` clean on the changed files, and `git status` clean apart from the intended files. Build notes go into this plan. L1 is deferred to #9 (PD10). | `README.md` |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---|---|---|
| A | 1, 2 | Different files, no shared code |

| Sequential | Depends on | Why |
|---|---|---|
| 1, 2 | 0 | Worktree |
| 3 | 1, 2 | Uses `unreachable_reason(stage=)`, `clip_reason`, the script and the helpers |
| 4 | 3 | Extends `_ask` and the pass loop |
| 5 | 4 | The stop check guards both passes, which exist only now |
| 6 | 5 | Acceptance over everything |

One builder runs them in order. Group A is small enough that parallel work saves nothing.

## Testing plan (spec IDs → tasks)

| Spec tests | Task | Layer |
|---|---|---|
| G5 | 1 | Business logic (#4 regression) |
| Fake script self-tests | 2 | Test infrastructure |
| H1–H5, R1–R3, E1–E3, F1–F3, G1, G4 | 3 | Business logic, real store and real gRPC client |
| U1–U6, F4 | 4 | Business logic |
| G2, G3, containment | 5 | Business logic |
| L1 | #9 | Live, deferred (PD10) |

Spec edge cases → tests:

| Edge case | Tests |
|---|---|
| 1 dies mid-pass | R1 |
| 2 recipe down mid-pass | U1 |
| 3 short blip | U2, U3 |
| 4 blip at end of main pass | U4 |
| 5 `INVALID_ARGUMENT` | E1, U6 |
| 6 protocol error | E2 |
| 7 fingerprint changed | F1 |
| 8 unreachable probe | F2 |
| 9 all records present | R2 |
| 10 stale writer | G2 |
| 11 stop | G3 |
| 12 zero hits | H5 |
| 13 unanswerable | G4, H1 |

## Gate 2

**Architecture**
- [x] Matches existing patterns: an injected client, store and timer, as in #4; outcomes and private `_Fail`/`_Abandon` as in `readiness.py`; fakes in plain test modules.
- [x] Layering: the collector calls the store and the client; only #7 calls it. No transition inside #5 (A1).
- [x] Files sit in `src/analytics/` and `tests/`, as their neighbours do.

**Task breakdown**
- [x] Every file to change is listed. Every new file is listed with its location.
- [x] Tasks are small; each touches at most 3 files.
- [x] Dependencies and sequencing are marked, including why group A is not split.

**Testing**
- [x] Data layer: no schema change; the store's record methods have #1 tests. R3 checks the upsert's replace behaviour from this side.
- [x] Business logic: H, R, U, E, F, G.
- [x] API/integration: no HTTP API in scope. The gRPC path is exercised for real against the in-process fake (PD1). Live L1 is deferred to #9 (PD10).
- [x] UI: not applicable.
- [x] Every spec edge case maps to a test (table above).

Gate 2: **passed** (2026-12-24).

## Build notes (2026-12-24)

- Branch `feature/eval-collect`, worktree `.worktrees/eval-collect`. Commits `42946ac` (reason helpers), `ab5fca6` (collector, fake script, tests), `42366f3` (README), `923ce4b` (review round 1). Not merged; waiting for the owner's go.
- 995 tests green under `-W error` (959 baseline + 36). Ruff check is clean on the changed files; the new files are `ruff format`ted.
- **Plan deviation:** tasks 3–5 were written as one test batch (red), then one implementation, not task by task. Each risky behaviour was mutation-checked instead: removing the streak reset, the retry pass, the skip set, the `wanted` filter, or adding question text to a DEBUG line each fails at least one test.
- Review: round 1 PASS with 2 MEDIUM test gaps (the H1 log assertion was vacuous at INFO; `Collected.errored` filtering was untested), fixed with `test_h1_no_question_text_in_any_log_line` and R4 (records of ids not in `items` are ignored and left as is). Also fixed: A1 status assertions in H1/U1, G1 asserts no probe, retry candidates filled only in the main pass (`retry_pass`), dead `BaseException` guard in `recipe_fake`. Round 2 PASS.
- **Follow-up candidate (LOW, kept):** `collect.py` repeats `readiness.py`'s private `_Fail` / `_Abandon` (and adds `_Stop`); share them in one module when either is next touched.
- **Gotcha:** a log test must capture at the level of the line it guards (DEBUG here) and assert the guarded lines were captured, or it passes vacuously.
- L1 is deferred to #9's acceptance run (PD10).
