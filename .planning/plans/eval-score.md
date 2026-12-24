# Plan: Retrieval scoring, ranx parity, re-scoring (SCORING)

**Spec**: .planning/specs/eval-score.md
**Epic**: `rag-eval-retrieval-e2e`, feature 6
**Created**: 2026-12-24
**Status**: done
**Branch**: `feature/eval-score` from `rag_eval` (`0aac939`), worktree `.worktrees/eval-score`. On the owner's go, it is merged locally into `rag_eval` with `--no-ff`.

---

## Stack

Python 3.13 uv package `services/analytics`. There is no Kotlin and no Next.js, so the spartan Controller/Manager/Repository layering does not apply. The scorer is a stage component in the middle layer, like #4's readiness loop and #5's collector:
- It calls the store (#1) and the matcher (golden-set epic).
- #7's executor and #8's startup call it.
- It never calls `Store.transition` (spec A5).

`summarize` is a pure function with no store and no clock.

Run tests with `cd services/analytics && uv run pytest -W error`. Baseline: 995 tests, all green on `rag_eval` (`0aac939`).

## Facts checked while planning (2026-12-24)

- **`Store.upsert_scores(run_id, scorer_version, rows) -> bool`** runs one transaction. It is fenced to a run in `SCORING` or `COMPLETE` (`_fence_scores`) and returns `False` otherwise, which is the `Abandoned` signal (A5). Rows conflict on `(run_id, scorer_version, question_id)` and replace `metrics_json` (W1). It builds the row list inside the transaction, so an exception while the rows are built rolls back (W4). An empty `rows` succeeds (W5).
- **`Store.records(run_id)`** returns records in `question_id` order. **`Store.scores(run_id, scorer_version)`** returns `ScoreRow(question_id, metrics_json)` in `question_id` order. **`Store.complete_runs_missing_scores(scorer_version)`** returns the `COMPLETE` runs with no row under that version, oldest first (R1, R3).
- **`Store.upsert_record` is fenced to `COLLECTING`.** Test runs must therefore get their records while `COLLECTING` and only then move to `SCORING` or `COMPLETE` (PD3).
- **`tests/store/store_helpers.py`** has `FakeClock`, `identity(recipe_name="A", **overrides)` (default `golden_version="v1"`, `k=10`) and `run_in(store, status)`. `run_in` cannot write records in between, so the score tests need their own helper (PD3).
- **The matcher** (`MATCHER_VERSION = "1"`):
  - `prepare_passage(text)` raises on fewer than 3 tokens.
  - `prepare_chunk(text)`.
  - `best_coverage_at_k(passages, chunks, k)` raises on no passages.
  - `hit_at_k(passages, chunks, k, tau)`.
  - `first_hit_rank(passages, chunks, tau)` loops `k = 1..len(chunks)`, so it returns `None` for zero chunks.
  - Slicing `chunks[:k]` is safe when there are fewer than `k` chunks (spec edge 6).
- **`golden_version(items)`** sorts by id, raises `ValueError` on a duplicate id, and hashes canonical JSON. `GoldenSet(items, golden_version)`. `ItemType.UNANSWERABLE = "unanswerable"`.
- **`str(RecipeError)`** is `recipe {name} {verb}: {code}: {details}`. `RecipeUnreachable` has the verb `unreachable`. A `DEADLINE_EXCEEDED` error therefore always contains `": DEADLINE_EXCEEDED:"` (A8). #5 stores `clip_reason(str(error))`, and the code sits within the first 500 characters.
- **ranx on Python 3.13:**
  - `ranx 0.3.21` with `numba 0.68.1` installs and works (checked with `uv run --no-project --python 3.13 --with ranx`).
  - `import ranx` is clean under `-W error`.
  - `evaluate()` emits `NumbaTypeSafetyWarning: unsafe cast from uint64 to int64`, which fails under `-W error` (PD6).
  - The first install also printed a `SyntaxWarning` for an invalid escape (`\e`) in ranx's source while compiling bytecode. It may come back in a fresh venv (PD6).
  - Checked results: `hit_rate@k`, `recall@k` and `mrr@10` match hand values. A question whose run has no relevant document scores 0, and `mrr` averages over every qrels question.
- **G3 containment** is `tests/test_generated.py::test_g3_runtime_modules_never_import_rag_service`, parametrized over `["config.py", "recipe_client.py", "ingest_driver.py", "readiness.py", "collect.py"]`.
- **`statistics.quantiles(data, n=100, method="inclusive")`** gives linear interpolation between the closest ranks. `q[49]` is p50 and `q[94]` is p95. The function is handled with one data point as an explicit branch (A8), whatever the Python version does.
- **`readiness.Abandoned`** is a frozen dataclass with no fields. `#5` imports it the same way.

## Plan decisions

- **PD1 — Module shape (`src/analytics/score.py`, new):**
  - **Version:** `SCORER_VERSION = "1"`, `KS = (1, 3, 5, 10)`, and `scorer_version(tau) -> str` (D3).
  - **Errors and outcomes:** `ScoreDataError(ValueError)`. `Scored(scored, errored, excluded)` and `ScoreOutcome = Scored | Abandoned`.
  - **Per question:** `question_metrics(passages, chunks, ks, tau) -> dict` builds one question's metrics (A2). It is private-ish but importable, because V2's pin snapshots it.
  - **Parsing:** `parse_chunks(run_id, question_id, contexts_json) -> list[Chunk]` is the A4 parse, sort and rank check.
  - **Scorer:** `Scorer(store, tau)` with `score(run, items)`.
  - **Summary:** `RunMetrics` (frozen) and `summarize(run, score_rows, records)`.
  - **Re-score:** `RescoreReport(rescored, skipped, failed)` and `rescore_complete_runs(store, golden, tau)`.
- **PD2 — Order inside `score()`:**
  1. A6 guards: status, empty items, duplicate ids (through `golden_version`), version match, at least one answerable item.
  2. `ks = tuple(k for k in KS if k <= run.k)`.
  3. `records = {r.question_id: r for r in store.records(run.id)}`.
  4. For each answerable item, sorted by id: no record → `ValueError`; `error` set → `errored += 1`; otherwise parse the chunks and build a row.
  5. `excluded` = the unanswerable items that have an error-free record. An unanswerable item with an error record counts in `errored`, which matches `summarize`.
  6. One `upsert_scores`. `False` → `Abandoned`, `True` → `Scored`.
- **PD3 — Test helpers in `tests/score_fakes.py`, a plain module** (the #1 gotcha: not a conftest):
  - **Items:** `answerable(id, *evidence_texts)` and `unanswerable(id)` give `GoldenItem`s.
  - **Contexts:** `ctx(*texts)` gives the #5-format `contexts_json`, ranked 1..n, using `collect.contexts_json` with built `Hit`s so the format cannot drift.
  - **Runs:** `run_with_records(store, items, records: dict[str, str | Exception], *, status=SCORING, k=10) -> Run`:
    1. Enqueue with `identity(golden_version=golden_version(items), k=k)`, promote, `record_fingerprint`.
    2. Move to `COLLECTING` and write each record: a string is `contexts_json`, an exception becomes `error=str(exc)`.
    3. Move to `status` (`SCORING`, `COMPLETE` or `INCOMPLETE`), then `get_run`.
  - **Texts:** filler texts long enough for `prepare_passage` (at least 3 tokens).
- **PD4 — The timeout test builds its text from the real class.** M3 uses `str(RecipeUnreachable("A", "DEADLINE_EXCEEDED", "x"))` and `str(RecipeUnreachable("A", "UNAVAILABLE", "x"))`. A change to `RecipeError.__str__` then fails M3 instead of silently zeroing `timeouts`.
- **PD5 — The V2 pin.** `tests/test_scorer_version.py` holds `PINNED = {"1": "<sha256>"}`, a hash of `json.dumps` of `question_metrics` over about 6 fixed `(passages, chunks)` cases: a hit at rank 1, a hit at 3, a split hit, zero chunks, fewer than k chunks, and no hit. τ is 0.8 and ks are `KS`. It fails when the output changes without a new `SCORER_VERSION` key, the same as `test_matcher_version.py`.
- **PD6 — ranx warnings, scoped to the parity tests.**
  - `tests/test_score_parity.py` carries `pytestmark = pytest.mark.filterwarnings("ignore:unsafe cast from uint64 to int64")`, matched on the message, so the test does not import numba's warning class.
  - If a fresh venv raises ranx's `SyntaxWarning` at import under `-W error`, add `"ignore::SyntaxWarning:ranx"` to `[tool.pytest.ini_options].filterwarnings`, scoped to the ranx module, and note it in the build notes.

  Global warning filters are not otherwise loosened.
- **PD7 — Parity fixture mapping (P1, P2).** Each chunk gets a unique doc id `"{qid}-r{rank}"`. The qrels are `{qid: {id of the chunk that holds the evidence: 1}}`. For a no-hit question, the qrels point at an id that is not in the run. The ranx run is `{qid: {chunk id: 1.0 - rank / 100}}`, so scores strictly decrease with rank and there are no ties.

  Our side runs the real `Scorer` over the same chunks and then `summarize`. The assertions are, to 1e-12:
  - `recall[k] == ranx hit_rate@k == ranx recall@k`;
  - `mrr == ranx mrr@{run.k}`.

  The evidence texts are distinct sentences, so no chunk matches another question's evidence.
- **PD8 — P3 import guard is AST-based.** `tests/test_score_imports.py` walks `src/analytics/**/*.py` (excluding `generated/`), parses each with `ast`, and fails on any `Import`/`ImportFrom` whose root module is `ranx`. `score.py` is also added to the G3 parametrize, so it cannot import `rag`.
- **PD9 — Logging.** `logging.getLogger(__name__)`.
  - One INFO line per `score()` (spec A12).
  - INFO, WARNING and ERROR lines per run in the re-score (A9).
  - R2 and R4 capture at the guarded level and assert that the line was captured (the #5 gotcha: no vacuous log tests).
  - One test checks that no evidence text or question text appears in any captured line.
- **PD10 — Re-score errors.** The loop catches `ValueError` (which covers `ScoreDataError`) per run. Any other exception, for example `sqlite3.OperationalError`, propagates and stops start, because it means the store is broken, not that one run's data is bad.

## Components

| Component | Type | Purpose |
|---|---|---|
| `SCORER_VERSION`, `KS`, `scorer_version` | Constants / function | D3, A1 |
| `question_metrics`, `parse_chunks`, `ScoreDataError` | Pure helpers | A2, A4 |
| `Scorer.score`, `Scored`, `ScoreOutcome` | Stage component | D4, A5–A7 |
| `summarize`, `RunMetrics` | Pure function | D5, A3, A8 |
| `rescore_complete_runs`, `RescoreReport` | Startup routine | D2, A9 |
| `parity` dependency group (ranx) | Tooling | A10 |

## File locations (new)

| File | Location | Purpose |
|---|---|---|
| `score.py` | `services/analytics/src/analytics/` | Everything in Components except the dependency group |
| `score_fakes.py` | `services/analytics/tests/` | PD3 helpers |
| `test_score.py` | `services/analytics/tests/` | S, W, G, V1 |
| `test_scorer_version.py` | `services/analytics/tests/` | V2 (PD5) |
| `test_score_summary.py` | `services/analytics/tests/` | M |
| `test_score_parity.py` | `services/analytics/tests/` | P1, P2 |
| `test_score_imports.py` | `services/analytics/tests/` | P3 (PD8) |
| `test_rescore.py` | `services/analytics/tests/` | R |

## Files to change

| File | What changes | Why |
|---|---|---|
| `services/analytics/pyproject.toml` | `parity = ["ranx>=0.3.21"]` group, added to `default-groups` | A10 |
| `services/analytics/uv.lock` | `uv lock` after the group is added | A10 |
| `services/analytics/tests/test_generated.py` | G3 parametrize gains `score.py` | Containment (PD8) |
| `services/analytics/README.md` | SCORING paragraph after the COLLECTING one in "Service config (epic 3)" | Spec Docs |

## Tasks

### Phase 0: Setup

| # | Task | Files |
|---|------|-------|
| 0 | Create worktree `.worktrees/eval-score` on a new branch `feature/eval-score` from `rag_eval`. `.planning` is tracked, so planning edits stay in the main checkout. Run `uv sync` and the baseline (995). No commit. | — |

### Phase 1: Tooling

| # | Task | Files |
|---|------|-------|
| 1 | ranx group and import guard (A10, PD8). Write `test_score_imports.py` first. It passes now, so check that it fails on a planted `import ranx` in a scratch copy, then remove the plant. Add the `parity` group and run `uv lock` and `uv sync`. Check that `uv run python -I -W error -c "import ranx"` is clean; apply PD6's SyntaxWarning fallback only if it is not. | `pyproject.toml`, `uv.lock`, `tests/test_score_imports.py` |

### Phase 2: Scorer (depends on Phase 0)

| # | Task | Files |
|---|------|-------|
| 2 | `score.py` core: version, `parse_chunks`, `question_metrics`, `Scorer.score` with guards and the single write (PD1, PD2), and the PD3 helpers. Tests first, seen red: S1–S9, W1–W5, G1–G6, V1, and the INFO-line and no-question-text log checks (PD9). Add `score.py` to the G3 parametrize. | `score.py`, `tests/score_fakes.py`, `tests/test_score.py` (+ one line in `tests/test_generated.py`) |
| 3 | V2 pin (PD5). Write the test with a placeholder hash and see it fail, then pin the real hash. Check that the test fails when `rr` is changed to `1/(r+1)` in a scratch edit, then revert. | `tests/test_scorer_version.py` |

### Phase 3: Summary and parity (depends on Phase 2; task 5 also needs task 1)

| # | Task | Files |
|---|------|-------|
| 4 | `summarize` and `RunMetrics` (A3, A8). Tests first: M1–M6. Runs for M5 are built with `dataclasses.replace` on the timestamps; no store is needed. | `score.py`, `tests/test_score_summary.py` |
| 5 | ranx parity (PD6, PD7). Tests first: P1 and P2. They should pass at once against tasks 2 and 4. If they do, prove they are not vacuous: a scratch edit that makes MRR use `1/(r-1+1)` with an off-by-one rank, or that counts hits at `k+1`, must fail P1. Revert it. | `tests/test_score_parity.py` |

### Phase 4: Re-scoring (depends on Phase 2)

| # | Task | Files |
|---|------|-------|
| 6 | `rescore_complete_runs` and `RescoreReport` (D2, A9, PD10). Tests first: R1–R6, with log assertions at the guarded level (PD9). | `score.py`, `tests/test_rescore.py` |

### Phase 5: Docs and acceptance (depends on all)

| # | Task | Files |
|---|------|-------|
| 7 | README paragraph. Acceptance: `uv run pytest -W error` green (995 + new), `ruff check` clean on the changed files, the new files run through `ruff format`, and `git status` clean apart from the intended files. Build notes go into this plan. | `README.md` |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---|---|---|
| A | 1, 2 | Different files. Task 2 needs no ranx |
| B | 3, 4, 6 | All need only task 2. 4 and 6 both append to `score.py`, so run them one after the other in one session |

| Sequential | Depends on | Why |
|---|---|---|
| 1, 2 | 0 | Worktree |
| 3 | 2 | Pins `question_metrics` |
| 4 | 2 | `summarize` reads the rows `score()` writes |
| 5 | 1, 2, 4 | Needs ranx, `Scorer` and `summarize` |
| 6 | 2 | Calls `Scorer.score` |
| 7 | 1–6 | Acceptance over everything |

One builder runs them in order 0 to 7. The groups are small enough that parallel work saves nothing.

## Testing plan (spec IDs → tasks)

| Spec tests | Task | Layer |
|---|---|---|
| P3 | 1 | Tooling guard |
| S1–S9, W1–W5, G1–G6, V1 | 2 | Business logic, real store, matcher |
| V2 | 3 | Regression pin |
| M1–M6 | 4 | Pure business logic |
| P1, P2 | 5 | Parity with the reference (ranx) |
| R1–R6 | 6 | Business logic, real store |

Spec edge cases → tests:

| Edge case | Tests |
|---|---|
| 1 dies after scoring | W1 |
| 2 dies during `score()` | W4 |
| 3 errored record | S7, M3 |
| 4 unanswerable | S7, M4 |
| 5 zero hits | S4 |
| 6 fewer than k hits | S5, P2 |
| 7 all answerable errored | W5, M2 |
| 8 golden moved on | R2 |
| 9 τ edited | V1, R5 |
| 10 corrupt `contexts_json` | G5, R4 |
| 11 stale scorer | W3 |
| 12 nothing indexed | M5 |
| 13 identical records | S8 |

## Gate 2

**Architecture**
- [x] Matches existing patterns:
  - An injected store, as in #4 and #5.
  - `readiness.Abandoned` reused.
  - Fakes in plain test modules.
  - A version pin like `test_matcher_version.py`.
  - The containment test extended.
- [x] Layering: the scorer calls the store and the matcher. Only #7 and #8 call it. There is no transition inside #6 (A5). `summarize` has no I/O.
- [x] Files sit in `src/analytics/` and `tests/`, as their neighbours do.

**Task breakdown**
- [x] Every file to change is listed. Every new file is listed with its location.
- [x] Tasks are small; each touches at most 3 files. Task 2 also adds one line to `test_generated.py`.
- [x] Dependencies and sequencing are marked.

**Testing**
- [x] Data layer: no schema change. The store's score methods have #1 tests. W1, W3 and W4 check the upsert, the fence and atomicity from this side.
- [x] Business logic: S, W, G, V, M, R.
- [x] API/integration: no HTTP API in scope. The integration is with the ranx reference (P) and the real SQLite store.
- [x] UI: not applicable.
- [x] Every spec edge case maps to a test (table above).

Gate 2: **passed** (2026-12-24).

## Build notes (2026-12-24)

- Branch `feature/eval-score`, worktree `.worktrees/eval-score`. Commits:
  - `be02965`: ranx `parity` group and the import guard.
  - `a443bdf`: scorer, `summarize`, re-score, tests and README.
  - `28e024e`: review round 1.

  Merged locally into `rag_eval` with `--no-ff` as `2a37544` (not pushed); 1045 tests green on the merge under `-W error`.
- 1045 tests green under `-W error` (995 baseline + 50). Ruff check is clean on the changed files, and the new files have been run through `ruff format`.
- **Plan deviation (PD6):** ranx 0.3.21's `SyntaxWarning` comes from an invalid escape in `ranx/data_structures/report.py`. Under `-W error` it becomes a `SyntaxError` on every import in a fresh venv, because the `.pyc` is never written. A `pyproject` filter cannot help, since pytest's command-line `-W error` wins. `test_score_parity.py` therefore imports ranx inside `warnings.catch_warnings()` with `SyntaxWarning` ignored. I checked this with the `.pyc` deleted. The numba `unsafe cast` warning is filtered per module with `pytestmark`.
- **Spec deviation (A8, amended in the spec):** `RunMetrics` has no `scorer_version` field. `ScoreRow` carries no version, and the caller picks the rows by version.
- **Mutation checks (each failed and was reverted):**
  - `rr = 1/(r+1)` fails V2 and S.
  - Hits counted at `k+1` fails P1 and P2.
  - `first_hit_rank` over `chunks[1:]` fails P1 and P2.
  - `upsert_scores` without its transaction fails W4.
- Review: round 1 NEEDS CHANGES.
  - 1 MEDIUM, fixed: W4 was vacuous, because the generator raised before any INSERT. It now forces a NOT NULL `IntegrityError` mid-`executemany`.
  - LOW, fixed: the `RunMetrics` docstring.
  - LOW, declined with the reviewer's agreement: `importorskip` for ranx, because a silent skip would hide the parity check.

  Round 2 PASS.
- **Gotcha:** a rollback test must fail *after* the first row reaches SQLite. Failing while the rows are built proves nothing about the transaction.
