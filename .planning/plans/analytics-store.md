# Plan: Analytics store and migrations

**Spec**: .planning/specs/analytics-store.md
**Epic**: `rag-eval-retrieval-e2e`, feature 1
**Created**: 2026-12-22
**Status**: done
**Branch**: `feature/eval-analytics-store` from `rag_eval`, worktree `.worktrees/eval-analytics-store`; local `--no-ff` merge into `rag_eval` on the owner's go

---

## Stack

Python 3.13 uv package `services/analytics` (no Kotlin, no Next.js: the spartan backend layering does not apply). Stdlib `sqlite3` only; pytest from the existing `dev` group. Run tests with `cd services/analytics && uv run pytest tests/store` (full suite: `uv run pytest`).

## Facts checked while planning (2026-12-22)

Run against the analytics venv (SQLite 3.50.4):
- `CREATE UNIQUE INDEX one_active_run ON run((1)) WHERE …` works. A second active row raises `IntegrityError("UNIQUE constraint failed: index 'one_active_run'")`, `sqlite_errorname == "SQLITE_CONSTRAINT_UNIQUE"`.
- A second `QUEUED` row for a recipe raises `UNIQUE constraint failed: run.recipe_name` (the column name, not the index name).
- `UPDATE … RETURNING *` with the promote subquery raises the `one_active_run` error. With `RETURNING`, the error can surface on fetch, not on `execute`.
- `sqlite3.complete_statement` is available for splitting migration files.
- `rag.db.sqlite_manager.SQLiteManager` is the pattern for WAL + `busy_timeout=5000` + one connection per block; analytics does not import it (the `golden` group is optional and pulls rag-service).

## Plan decisions

- **PD1 — Tell the two unique violations apart by message.** `enqueue` treats only `"UNIQUE constraint failed: run.recipe_name"` as "already queued"; `promote_oldest` treats only `"index 'one_active_run'"` as "lost". Anything else re-raises (E6). Messages are pinned by tests I1, I2, so a SQLite change that rewords them fails loudly.
- **PD2 — Always `fetchall()` inside the `try`.** Every `… RETURNING` call fetches in the same `try` block as `execute` (fact 3).
- **PD3 — Migration splitting.** Accumulate lines until `sqlite3.complete_statement` is true, then `execute`. Migration files carry no semicolons inside comments or string literals (documented in the migrations folder's first file header and checked by M5's loader: a leftover non-blank remainder raises).
- **PD4 — Runner takes its source.** `migrate(conn_path, source: Traversable = files("analytics.store.migrations"))`, so M3–M5 use fixture directories under `tmp_path` and production uses package data.
- **PD5 — Enqueue race seam.** `Store` has a private `_on_enqueue_conflict: Callable[[sqlite3.Connection], None] | None = None`, called between the failed INSERT and the SELECT. Tests E4, E5 set it to promote or re-queue the row; production leaves it `None`. No other test hooks.
- **PD6 — Datetimes.** `models.format_ts(dt)` requires an aware UTC datetime (raises on naive or non-UTC, K1) and returns `%Y-%m-%dT%H:%M:%S.%fZ`; `parse_ts` reverses it. Dataclasses hold `datetime | None`, not strings.
- **PD7 — Transactions.** `connect()` sets `isolation_level=None`; multi-statement writes (`cancel`, `upsert_scores`, the migration step) use `BEGIN IMMEDIATE` and `COMMIT`, `ROLLBACK` on any exception. Single-statement writes run in autocommit.
- **PD8 — Thread race test.** P4 uses a file database (not `:memory:`), two threads, a `threading.Barrier(2)`, each calling `promote_oldest` on its own `Store` instance; 50 iterations with fresh rows each time.

## Components

| Component | Type | Purpose |
|---|---|---|
| `RunStatus`, `TERMINAL`, `ACTIVE`, `LEGAL_EDGES` | Model | Status values and the edge table `transition` checks |
| `RunIdentity`, `Run`, `Record`, `ScoreRow`, `EnqueueResult`, `CancelResult` | Model | Frozen dataclasses and enums returned by the store |
| `StoreError`, `IllegalTransition`, `SchemaTooNew` | Errors | Raised for programming errors and setup problems, never for lost races |
| `format_ts`, `parse_ts`, `utc_now` | Helpers | The clock seam and fixed-width UTC text (A2) |
| `connect(path)` | DB access | WAL, busy timeout, autocommit, `sqlite3.Row` |
| `migrate(path, source)` | Migration runner | Forward-only, one transaction per file, `SchemaTooNew` |
| `Store` | Repository | Guarded writes and reads from the spec table |

## File locations

| File | Location | Purpose |
|---|---|---|
| `__init__.py` | `services/analytics/src/analytics/store/` | Public names |
| `models.py` | same | Enums, dataclasses, edge table, timestamp helpers, errors |
| `db.py` | same | `connect` |
| `migrate.py` | same | Runner |
| `repository.py` | same | `Store` |
| `migrations/__init__.py` | `…/store/migrations/` | Makes the folder a package for `importlib.resources` |
| `0001_create_run.sql`, `0002_create_record.sql`, `0003_create_score.sql` | same | Schema from the spec |
| `conftest.py` | `services/analytics/tests/store/` | `FakeClock`, `store` fixture (migrated file DB in `tmp_path`), `identity()` factory, `force_status()` raw-SQL helper |
| `test_models.py`, `test_db.py`, `test_migrate.py`, `test_schema.py`, `test_enqueue.py`, `test_promote_cancel.py`, `test_transitions.py`, `test_records_scores.py`, `test_reads.py` | same | Tests by area |

## Files to change

| File | What changes | Why |
|---|---|---|
| `.planning/epics/rag-eval-retrieval-e2e.md` | Row 1 → planned, then done at merge | Epic tracking |
| `.planning/specs/analytics-store.md` | Status → planned | Tracking |

No change to `pyproject.toml` (hatch ships non-Python files inside `src/analytics`; task 10 verifies the wheel), `analytics.toml` (A1) or existing modules.

## Tasks

TDD per task: write the task's tests, run them and see them fail for the right reason, then the code, then green. One commit per task.

### Phase 1: Foundations (tasks 1 and 2 in parallel)

| # | Task | Files | Tests |
|---|---|---|---|
| 1 | Models: `RunStatus`, sets, `LEGAL_EDGES`, dataclasses, `CancelResult`, errors, `format_ts`/`parse_ts`/`utc_now` | `store/__init__.py` (empty for now), `store/models.py`, `tests/store/test_models.py` | K1; edge table matches the spec's 7 legal edges exactly (feeds T3) |
| 2 | `connect(path)`: creates the parent directory, WAL, `busy_timeout=5000`, `isolation_level=None`, `Row` factory; closes the handle if a PRAGMA fails | `store/db.py`, `tests/store/test_db.py` | journal mode is `wal`, busy timeout is 5000, autocommit on |

### Phase 2: Migrations (depends on Phase 1)

| # | Task | Files | Tests |
|---|---|---|---|
| 3 | Runner per spec and PD3, PD4, PD7 | `store/migrate.py`, `tests/store/test_migrate.py` | M3, M4, M5 on fixture directories; M2 on a fixture set |
| 4 | `0001_create_run.sql` + migrations package; schema tests for `run` | `store/migrations/__init__.py`, `store/migrations/0001_create_run.sql`, `tests/store/test_schema.py` | I1, I2, I3 (run part), M6 |
| 5 | `0002_create_record.sql`, `0003_create_score.sql`; extend schema tests | `store/migrations/0002_create_record.sql`, `store/migrations/0003_create_score.sql`, `tests/store/test_schema.py` | M1, M2 on the real files, I3 (record part) |

### Phase 3: Repository (depends on Phase 2; sequential, all touch `repository.py`)

| # | Task | Files | Tests |
|---|---|---|---|
| 6 | `Store.__init__`, `migrate`, `enqueue` with PD1, PD5, A4; test conftest | `store/repository.py`, `tests/store/conftest.py`, `tests/store/test_enqueue.py` | E1–E6 |
| 7 | `promote_oldest`, `cancel` | `store/repository.py`, `tests/store/test_promote_cancel.py` | P1–P4, C1–C4 |
| 8 | `transition`, `record_fingerprint`, `set_progress`, `mark_first_xadd` | `store/repository.py`, `tests/store/test_transitions.py` | T1–T5, R1–R5 |
| 9 | `upsert_record`, `upsert_scores` | `store/repository.py`, `tests/store/test_records_scores.py` | D1–D4, S1–S4 |
| 10 | Reads; public exports in `__init__.py`; wheel check | `store/repository.py`, `store/__init__.py`, `tests/store/test_reads.py` | Q1; `uv build --wheel -o /tmp/analytics-store-wheel` then `unzip -l` lists the three `.sql` files (recorded in build notes, not a test) |

### Phase 4: Close (depends on Phase 3)

| # | Task | Files | Tests |
|---|---|---|---|
| 11 | Full analytics suite green (604 existing + store); review; epic row 1 → done and spec status after the owner's merge | `.planning/epics/rag-eval-retrieval-e2e.md`, `.planning/specs/analytics-store.md` | `uv run pytest` |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---|---|---|
| A | 1, 2 | Independent files |

| Sequential | Depends on | Why |
|---|---|---|
| 3 | 1, 2 | Uses `connect` and `SchemaTooNew` |
| 4 | 3 | Schema tests apply files through the runner |
| 5 | 4 | Same test file; contiguous numbering |
| 6 | 5 | Store migrates the real schema |
| 7, 8, 9, 10 | previous | Same `repository.py`; avoids merge conflicts in one file |
| 11 | 10 | Whole suite |

## Testing plan

Every spec test ID maps to exactly one task. Data layer only: there is no business logic or API in #1 (they arrive in #4–#8, which reuse this store).

| Spec tests | Task | Spec item covered |
|---|---|---|
| K1 | 1 | A2 timestamps |
| — (edge table) | 1 | Legal edges list |
| M2–M5 | 3 | Runner, edge cases 9, 10 |
| I1, I2, I3, M6 | 4 | Indexes (story 1), CHECKs, edge case 14 |
| M1, M2 | 5 | Goal bullet 1 |
| E1–E6 | 6 | Edge cases 1, 2; A4 |
| P1–P4, C1–C4 | 7 | Edge cases 3, 4, 5; PRD row "Two triggers race" |
| T1–T5, R1–R5 | 8 | Edge cases 6, 7, 15; Decision 18; story 2 |
| D1–D4, S1–S4 | 9 | Edge cases 6, 8, 11, 12 |
| Q1 | 10 | Reads for #6–#8 |

Mutation spot-check at review (not a test): drop `one_active_run` → I1, P2, P4 fail; drop the `status = 'COLLECTING'` fence → D3 fails; let `set_progress` always move the timer → R3 fails. Restore from a copy, never `git checkout <file>`.

## Gate 2

Architecture: matches the analytics package's flat module style and rag-service's SQLite pattern; store is the bottom layer and calls only `sqlite3`; files under `src/analytics/store/`. ✅
Task breakdown: all new and changed files listed; each task ≤ 3 files, one commit; dependencies and parallel group marked. ✅
Testing: data-layer tests cover every spec ID; business-logic and API tests are N/A for #1 (stated); every spec edge case maps to a test. ✅

**Gate 2: PASSED.**

## Build notes

Built 2026-12-22 in `.worktrees/eval-analytics-store`, branch `feature/eval-analytics-store`. Commits: `3728745` (models, connect, runner, schema), `756a08a` (repository), `dee386c` (review round 1), `9a44271` (review round 2). Commits are batched per layer (the build workflow's rule), not one per task.

- **Baseline:** 604 analytics tests green before the build. After the build: 188 store tests, 792 in total, clean under `-W error`.
- **Order deviation:** the three SQL files were written before `test_schema.py`. To prove the tests can fail, three mutations were run (`one_active_run` made non-unique, `k >= 0`, `one_queued_per_recipe` without its `WHERE`); each failed at least one test.
- **PD5 deviation (the reviewer accepted it):** there is no production hook. E4 and E5 monkeypatch the private `Store._select_queued`, and a rename fails those tests loudly.
- **Test layout:** `tests/store/` is a package (`__init__.py`). Without it, `tests/store/conftest.py` shadowed the top-level `conftest` that existing tests import with `from conftest import ...`. Helpers are imported with `from store.store_helpers import ...`.
- **Wheel:** `uv build --wheel` ships `analytics/store/migrations/0001-0003*.sql` (checked with `unzip -l`).
- **Mutation spot-check at review time:** every mutation listed was caught. The mutations: `one_active_run` made non-unique, the COLLECTING fence removed, the progress timer always moving, cancel ignoring status, `first_xadd` overwriting, the scores fence removed, a bare ROLLBACK, and no high-water mark.
- **Review round 1 (NEEDS CHANGES, 2 MEDIUM):**
  - The loader rejects a misnamed `*.sql` file instead of skipping it.
  - `_transaction` rolls back only when `conn.in_transaction`, so that SQLITE_FULL or IOERR is not masked.
  - LOW fixes:
    - Unique violations require `sqlite_errorname == SQLITE_CONSTRAINT_UNIQUE` as well as the message.
    - `progress_indexed` is a high-water mark, so a dip and recovery does not reset the Decision 18 window. This is a small semantic change from the spec's "store counters".
    - The docstring documents the synchronous API and the raw `database is locked` error after 5 s.
    - A Store-level test for a naive clock.
- **Review round 2: PASS.** The reviewer found one LOW regression from round 1: a `total` below the stored high-water mark tripped the CHECK as a raw `IntegrityError`. It is now a `ValueError`, with a test (`9a44271`).
- **Notes for later features:**
  - #6: `complete_runs_missing_scores` counts a run as scored when it has any score row, so a COMPLETE run scored with zero rows is listed again on every start. This is harmless.
  - #7 and #8: the store is synchronous; use `asyncio.to_thread` on an event loop. A stuck active run blocks the queue by design.
  - #8: there is no record count read. `records()` loads every context, which is fine at 25 questions.
