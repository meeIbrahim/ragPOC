# Spec: Analytics store and migrations

**Created**: 2026-12-22
**Status**: planned
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-retrieval-e2e`, feature 1
**Source**: epic brief #1, Decisions 2, 3, 6, 13, 15, 18; PRD rev 3.1 sections 6.6 (tables, indexes), 8 (run flow, resume), 10 (row "Two triggers race", "Analytics dies after scoring, before COMPLETE")
**Size**: M (1–2 days)

---

## Problem

Features #4–#8 need durable, crash-safe run state. Without a store, a restart loses which run is active, what is queued, which questions were already retrieved and which scores exist. Without the partial unique indexes, two triggers or two dispatchers can start two runs at once, and two runs on the shared host Ollama skew each other's latency. The store makes those races impossible in the database instead of in application code, so every later write is one conditional statement that is safe to retry.

## Goal

A `analytics.store` package with versioned SQL migrations and a repository whose every state change is a single guarded statement or a single transaction that reports whether it won. Done when:
- The three tables, `CHECK` constraints and the indexes `one_active_run` and `one_queued_per_recipe` are created by the migration runner on an empty file, and re-running it is a no-op.
- A test proves each partial unique index rejects a second row in the SQLite the tests run on.
- Every transition #4–#8 needs exists in the repository, returns won / lost instead of raising on a lost race, and refuses illegal edges.
- The full test list below passes, and the existing 604 analytics tests stay green.

## User stories

1. **As the eval operator**, when I trigger a run while another is active, I want it queued and not started in parallel, so a second recipe never shares Ollama with a run in progress and latency numbers stay clean.
2. **As the eval operator**, I want a crash or restart of analytics to lose nothing: queued runs stay queued, and an active run resumes from its stored records and timers, so a 7-minute indexing wait and 25 retrievals are not redone or double-counted.
3. **As the builder of #4–#8 (owner or coding agent)**, I want a repository with named, guarded transitions (enqueue, promote, cancel, transition, timers, record upsert, score upsert) that each report whether they won, so later features never hand-write state-changing SQL and a stale writer cannot overwrite a newer state.

## Owner decisions (Q&A 2026-12-22)

- **D1 — Generic transitions live in #1.** The store provides `transition(run_id, expected, new, ...)`, the progress and timer updates (Decision 18) and the fenced record and score upserts. #7 calls them; it writes no status SQL of its own.
- **D2 — `run.id` is `INTEGER PRIMARY KEY AUTOINCREMENT`.** FIFO is `ORDER BY id`; no timestamp ties; ids of cancelled (deleted) runs are never reused. Lab-only API, so guessable ids are acceptable. Overrides the global "UUID primary keys" rule for this service.
- **D3 — No soft delete.** Decision 6: cancel deletes the `QUEUED` row. No other row is ever deleted. Overrides the global soft-delete rule.
- **D4 — Schema as proposed** (Data Model below), including two progress counters instead of one string, `first_xadd_at` NULL meaning "already indexed" (Decision 13), and no foreign keys.
- **D5 — Out of scope** as listed below.

**Agent defaults (approved by the owner 2026-12-22):**
- **A1** — The store takes a database path as an argument. Adding a `[store]` table to `analytics.toml` (the loader rejects unknown tables) is left to the feature that first starts the service (#7 or #8), so #1 does not change config.
- **A2** — Timestamps are TEXT, ISO 8601 UTC, fixed width `YYYY-MM-DDTHH:MM:SS.ffffffZ`, so text order equals time order. They come from an injectable `now: Callable[[], datetime]` (the Phase 2 `now` seam); a non-UTC or naive datetime raises.
- **A3** — Three migration files (`0001_create_run.sql`, `0002_create_record.sql`, `0003_create_score.sql`) instead of one, so the runner's multi-file and partial-apply paths are exercised by real files.
- **A4** — The enqueue sub-race retry is bounded to 3 attempts, then raises `StoreError` (it cannot loop forever under a promote storm).

## Requirements

### Must have

**Layout** (`services/analytics/src/analytics/store/`):

| File | Contents |
|---|---|
| `__init__.py` | Public names: `Store`, `RunStatus`, `RunIdentity`, `Run`, `Record`, `ScoreRow`, `EnqueueResult`, `CancelResult`, `StoreError`, `IllegalTransition`, `SchemaTooNew` |
| `models.py` | `RunStatus` (`StrEnum`, 7 values), frozen dataclasses, `TERMINAL`, `ACTIVE` sets, the legal edge table |
| `db.py` | `connect(path)`: WAL, `busy_timeout=5000`, `isolation_level=None` (explicit transactions), row factory; one connection per operation, closed after it (the `rag.db.sqlite_manager` pattern) |
| `migrate.py` | The runner |
| `repository.py` | `Store` |
| `migrations/0001_create_run.sql`, `0002_create_record.sql`, `0003_create_score.sql` | Forward-only SQL, read with `importlib.resources` so they ship in the wheel |

No new runtime dependency: stdlib `sqlite3` only.

**Migration runner** (`migrate(path) -> int`, returns the version now applied):
- Creates `schema_version(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)` if missing.
- Discovers `NNNN_*.sql` files, sorted by number; numbers must be contiguous from 1 (a gap or duplicate raises at load, before any SQL runs).
- Applies each pending file inside `BEGIN IMMEDIATE … COMMIT` together with its `schema_version` row; on error, `ROLLBACK` and raise with the file name. Never uses `executescript` (it commits any open transaction first); statements are split and run with `execute` inside the transaction.
- If the database's highest version is greater than the highest file, raises `SchemaTooNew` and changes nothing (no downgrade).
- Running it twice is a no-op.

**Repository** (`Store(path, now=utc_now)`; `Store.migrate()` calls the runner). Every write is one statement or one `BEGIN IMMEDIATE` transaction. Lost races return a value; programming errors raise.

| Method | SQL shape | Returns |
|---|---|---|
| `enqueue(identity: RunIdentity)` | `INSERT … status='QUEUED' RETURNING *`. On `UNIQUE constraint failed: run.recipe_name` → `SELECT` the recipe's `QUEUED` row; if none (promoted in between), retry the INSERT, up to 3 attempts (A4). Any other `IntegrityError` re-raises. | `EnqueueResult(run, created: bool)` |
| `promote_oldest()` | `UPDATE run SET status='PREPARING', preparing_started_at=:now, progress_changed_at=:now WHERE id=(SELECT id FROM run WHERE status='QUEUED' ORDER BY id LIMIT 1) AND status='QUEUED' RETURNING *`. `UNIQUE constraint failed` from `one_active_run` → `None`. | `Run \| None` |
| `cancel(run_id)` | One transaction: `DELETE … WHERE id=? AND status='QUEUED'`; if 0 rows, `SELECT` to tell apart. | `CancelResult.REMOVED \| NOT_QUEUED \| NOT_FOUND` |
| `transition(run_id, expected, new, *, failure_reason=None)` | Checks the edge table first (raises `IllegalTransition`, no SQL). `UPDATE … SET status=:new, … WHERE id=? AND status=:expected`. Side columns: `→ COLLECTING` sets `all_indexed_at`; any terminal status sets `finished_at`; `FAILED` and `INCOMPLETE` require `failure_reason` (else `ValueError`), other targets forbid it. | `bool` (won) |
| `record_fingerprint(run_id, fingerprint)` | `UPDATE … WHERE id=? AND status='PREPARING'` | `bool` |
| `set_progress(run_id, indexed, total)` | `UPDATE … WHERE id=? AND status='PREPARING'`; `progress_changed_at=:now` only when `indexed` is greater than the stored value (Decision 18: the window measures progress, not polls). `0 ≤ indexed ≤ total` else `ValueError`. | `bool` |
| `mark_first_xadd(run_id)` | `UPDATE … SET first_xadd_at=COALESCE(first_xadd_at, :now) WHERE id=? AND status='PREPARING'` (the first XADD wins; re-XADDs do not move it) | `bool` |
| `upsert_record(run_id, question_id, *, contexts_json=None, error=None, latency_ms)` | `INSERT … SELECT … WHERE EXISTS (SELECT 1 FROM run WHERE id=? AND status='COLLECTING') ON CONFLICT(run_id, question_id) DO UPDATE SET …` — fenced by run status. Exactly one of `contexts_json`, `error` (else `ValueError`). | `bool` (written) |
| `upsert_scores(run_id, scorer_version, rows)` | One transaction: check the run is `SCORING` or `COMPLETE` (re-score, Decision 8), then upsert each row on `(run_id, scorer_version, question_id)`. | `bool` (written) |

Legal edges (`transition` only; `QUEUED → PREPARING` is reachable only through `promote_oldest`):
`PREPARING → COLLECTING | FAILED`, `COLLECTING → SCORING | FAILED`, `SCORING → COMPLETE | INCOMPLETE`.

Reads (no guards; a missing run returns `None` or an empty list):
`get_run(id)`, `list_runs(recipe=None)` (id descending), `runs_in_status(*statuses)` (id ascending), `queued_runs()` (id ascending), `records(run_id)` (question id ascending), `ok_question_ids(run_id)` (records without error), `scores(run_id, scorer_version)`, `complete_runs_missing_scores(scorer_version)` (Decision 8), `latest_complete_by_recipe()` (`dict[str, Run]`), `recipe_names_in_history()`.

### Nice to have

- A `python -m analytics.store check <path>` that prints the schema version and row counts per status. Only if trivial.

### Out of scope

- Recipe calls (gRPC, MinIO, Redis), the dispatcher, executor, resume logic and HTTP (#2–#8).
- Computing metrics or queue position (#6, #8). The store keeps `metrics_json` and offers the reads.
- `analytics.toml` changes (A1).
- v2 items from the epic: `CANCELLED` status or audit row, golden set snapshot, pagination, cancel of an active run.
- Down-migrations and rollback tooling.
- Soft delete (D3).

---

## Data Model

SQLite, WAL, one writer process (Decision 2). No foreign keys (cancel deletes only `QUEUED` rows, which have no records or scores). All timestamps TEXT per A2.

```sql
-- 0001_create_run.sql
CREATE TABLE run (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    recipe_name          TEXT    NOT NULL,
    endpoint             TEXT    NOT NULL,
    golden_version       TEXT    NOT NULL,
    corpus_hash          TEXT    NOT NULL,
    analytics_sha        TEXT    NOT NULL,
    k                    INTEGER NOT NULL CHECK (k > 0),
    fingerprint          TEXT,
    status               TEXT    NOT NULL CHECK (status IN (
        'QUEUED', 'PREPARING', 'COLLECTING', 'SCORING', 'COMPLETE', 'INCOMPLETE', 'FAILED'
    )),
    failure_reason       TEXT,
    progress_indexed     INTEGER CHECK (progress_indexed >= 0),
    progress_total       INTEGER CHECK (progress_total >= 0),
    created_at           TEXT    NOT NULL,
    preparing_started_at TEXT,
    progress_changed_at  TEXT,
    first_xadd_at        TEXT,
    all_indexed_at       TEXT,
    finished_at          TEXT,
    CHECK ((failure_reason IS NOT NULL) = (status IN ('FAILED', 'INCOMPLETE'))),
    CHECK ((finished_at IS NOT NULL) = (status IN ('COMPLETE', 'INCOMPLETE', 'FAILED'))),
    CHECK ((preparing_started_at IS NULL) = (status = 'QUEUED')),
    CHECK (progress_indexed IS NULL OR progress_total IS NULL OR progress_indexed <= progress_total)
);

-- S19: at most one active run
CREATE UNIQUE INDEX one_active_run ON run((1))
    WHERE status IN ('PREPARING', 'COLLECTING', 'SCORING');
-- at most one queued run per recipe; a second trigger gets the existing run
CREATE UNIQUE INDEX one_queued_per_recipe ON run(recipe_name) WHERE status = 'QUEUED';
-- history reads and latest COMPLETE per recipe
CREATE INDEX idx_run_recipe_name_status ON run(recipe_name, status);
```

```sql
-- 0002_create_record.sql
CREATE TABLE record (
    run_id        INTEGER NOT NULL,
    question_id   TEXT    NOT NULL,
    contexts_json TEXT,
    latency_ms    REAL    NOT NULL CHECK (latency_ms >= 0),
    error         TEXT,
    created_at    TEXT    NOT NULL,
    updated_at    TEXT    NOT NULL,
    PRIMARY KEY (run_id, question_id),
    CHECK ((contexts_json IS NULL) != (error IS NULL))
);
```

```sql
-- 0003_create_score.sql
CREATE TABLE score (
    run_id         INTEGER NOT NULL,
    scorer_version TEXT    NOT NULL,
    question_id    TEXT    NOT NULL,
    metrics_json   TEXT    NOT NULL,
    created_at     TEXT    NOT NULL,
    UNIQUE (run_id, scorer_version, question_id)
);
```

`contexts_json` holds `[{rank, text, doc_hash, score}]` from #5; `metrics_json` holds #6's per-question metrics. The store treats both as opaque text. Time to index (#6) = `all_indexed_at − first_xadd_at`, null when `first_xadd_at` is null (Decision 13).

## API Changes

None. Python API only (table above). HTTP is #8.

## UI Changes

None.

---

## Edge Cases

Each names where it dies or races, the state left, and what handles it (PRD 0.5).

1. **Two enqueues for one recipe race.** `one_queued_per_recipe` rejects the second INSERT; the loser returns the existing queued run with `created = false`. Sub-race: that row is promoted between the failed INSERT and the SELECT → the loser retries the INSERT and succeeds (bounded, A4).
2. **Existing queued run has a different identity** (golden version changed after it was enqueued). Enqueue still returns the existing run (PRD 6.6); Decision 7 fails it at PREPARING if the files changed.
3. **Two dispatchers promote at once.** `one_active_run` lets one UPDATE succeed; the other gets `IntegrityError` → `None`; its row stays `QUEUED`.
4. **Promote while a run is active.** Same index rejects it → `None`, nothing changes.
5. **Cancel races a promote.** `DELETE … WHERE status='QUEUED'` removes 0 rows; the follow-up read in the same transaction returns `NOT_QUEUED` (→ `409` in #8) or `NOT_FOUND` (→ `404`).
6. **Stale writer calls `transition`, `set_progress`, `record_fingerprint`, `upsert_record` or `upsert_scores`.** 0 rows match the expected status → `False`; the newer state is kept.
7. **Illegal edge** (`COMPLETE → PREPARING`, `QUEUED → COLLECTING`, …). Raises `IllegalTransition` before any SQL: a programming error, not a race.
8. **Process dies mid-write.** Each write is one statement or one transaction, so the old or the new row survives, never half.
9. **Process dies mid-migration.** The file and its `schema_version` row share one transaction; restart re-applies that file from scratch. Gotcha: `executescript` commits first, so the runner never uses it.
10. **Database newer than the code.** `SchemaTooNew`, nothing changed.
11. **Record upserted twice** (resume retry). Later write wins; an error record can be replaced by a success, and `latency_ms`, `updated_at` are overwritten; `created_at` is kept.
12. **Score upserted twice.** Overwrites, no duplicate (PRD row "Analytics dies after scoring, before COMPLETE").
13. **`SQLITE_BUSY`** from a concurrent thread. WAL + 5 s `busy_timeout`; one connection per operation.
14. **Image SQLite rejects the `((1))` partial index.** The index test runs on whatever SQLite runs the tests; #9 runs the store tests in the image. Fallback: a generated constant column (Decision 2).
15. **`progress_changed_at` on a poll without progress.** Not moved, so the progress window still expires (Decision 18).

---

## Testing Criteria

Unit tests in `services/analytics/tests/store/`, each against a fresh SQLite file in `tmp_path` with a fake clock. Run with `cd services/analytics && uv run pytest tests/store`. **Test list approved by the owner 2026-12-22 (PRD 0.4).**

### Happy path

- **M1** `migrate` on an empty file creates `run`, `record`, `score`, `schema_version` and the three indexes; returns 3.
- **M2** `migrate` twice: second call returns 3 and changes nothing (schema and `schema_version` rows identical).
- **E1** `enqueue` on an empty store returns `created = true`, status `QUEUED`, `created_at` from the clock, timers null.
- **P1** `promote_oldest` with two queued runs (recipes A, B) promotes the lower id; sets `preparing_started_at` and `progress_changed_at` to now.
- **T1** Full path `PREPARING → COLLECTING → SCORING → COMPLETE`: each `transition` returns `True`; `all_indexed_at` set at COLLECTING, `finished_at` at COMPLETE, `failure_reason` null.
- **R1** `set_progress(2, 4)` then `(3, 4)`: counters stored, `progress_changed_at` moves each time.
- **R2** `mark_first_xadd` twice with the clock advanced: the first time is kept.
- **D1** `upsert_record` with contexts on a `COLLECTING` run writes; `ok_question_ids` returns it.
- **S1** `upsert_scores` on a `SCORING` run writes all rows in one transaction; `scores(run_id, v)` returns them.
- **Q1** Reads: `list_runs(recipe)` id descending, `queued_runs` id ascending, `latest_complete_by_recipe` picks the highest-id `COMPLETE` per recipe, `recipe_names_in_history` includes a recipe with only `FAILED` runs, `complete_runs_missing_scores(v2)` returns a `COMPLETE` run scored only under `v1` and not an `INCOMPLETE` one.

### Edge cases

Indexes and constraints (raw SQL, proving the database enforces them):
- **I1** Second active row (any of `PREPARING`, `COLLECTING`, `SCORING`) → `UNIQUE constraint failed`; a `QUEUED` row and a terminal row alongside an active one are accepted.
- **I2** Second `QUEUED` row for the same recipe → `UNIQUE constraint failed`; a `QUEUED` row for another recipe, and a second `QUEUED` row for A after the first leaves `QUEUED`, are accepted.
- **I3** `CHECK` rejects: unknown status, `FAILED` without `failure_reason`, `COMPLETE` with one, terminal without `finished_at`, `PREPARING` without `preparing_started_at`, `k = 0`, `progress_indexed > progress_total`, a record with both or neither of `contexts_json` and `error`.

Migrations:
- **M3** Crash mid-migration: a broken `0003` (fixture directory) → `0001`, `0002` applied, `0003` not, no `score` table, `schema_version` max 2; fix the file and re-run → 3.
- **M4** Database at version 4 with code at 3 → `SchemaTooNew`, schema unchanged.
- **M5** File numbering gap (`0001`, `0003`) or duplicate number → error before any SQL runs.
- **M6** Migrations load through `importlib.resources` (the `.sql` files are package data).

Enqueue:
- **E2** Second enqueue for a recipe with a queued run → `created = false`, same run id, one row.
- **E3** Second enqueue with a different identity (golden version) → the existing run unchanged.
- **E4** Sub-race: the queued row is promoted between the failed INSERT and the SELECT (injected hook) → the retry inserts a new `QUEUED` row, `created = true`.
- **E5** The sub-race on every attempt → `StoreError` after 3 attempts.
- **E6** A non-index `IntegrityError` (e.g. `k = 0`) re-raises, not treated as a duplicate.

Promote and cancel:
- **P2** `promote_oldest` with an active run → `None`; queued rows unchanged.
- **P3** `promote_oldest` with nothing queued → `None`.
- **P4** Two threads, own connections, `Barrier`, both call `promote_oldest` over two queued runs, 50 iterations → exactly one wins each time, one active row, the other stays `QUEUED`.
- **C1** `cancel` of a `QUEUED` run → `REMOVED`, row gone; its id is not reused by the next enqueue.
- **C2** `cancel` of an active or terminal run → `NOT_QUEUED`, row unchanged.
- **C3** `cancel` of an unknown or already cancelled id → `NOT_FOUND`.
- **C4** Cancel after a promote won (sequential race) → `NOT_QUEUED`.

Transitions, timers, fences:
- **T2** Stale `transition` (expected `PREPARING`, actual `COLLECTING`) → `False`, row unchanged.
- **T3** Every illegal edge in the 7×7 matrix (including any `→ QUEUED`, `QUEUED → PREPARING` via `transition`, and out of terminal) → `IllegalTransition`, no SQL run (row unchanged).
- **T4** `→ FAILED` and `→ INCOMPLETE` without `failure_reason` → `ValueError`; `→ COLLECTING` with one → `ValueError`.
- **T5** `PREPARING → FAILED` sets `finished_at` and `failure_reason`; `all_indexed_at` stays null.
- **R3** `set_progress` with the same `indexed` → `progress_changed_at` unchanged (Decision 18, edge 15).
- **R4** `set_progress`, `record_fingerprint`, `mark_first_xadd` on a non-`PREPARING` run → `False`, unchanged; `set_progress(5, 4)` or a negative → `ValueError`.
- **R5** Restart survival: timers, progress and fingerprint read back from a new `Store` on the same file equal the stored values.
- **D2** `upsert_record` twice: an error record replaced by contexts; `created_at` kept, `updated_at` and `latency_ms` overwritten, one row.
- **D3** `upsert_record` on a non-`COLLECTING` run → `False`, no row.
- **D4** `upsert_record` with both or neither of `contexts_json` and `error` → `ValueError`.
- **S2** `upsert_scores` twice for the same version → overwrites, no duplicate rows.
- **S3** `upsert_scores` on a `COMPLETE` run (re-score) writes; on `COLLECTING` or `FAILED` → `False`, nothing written.
- **S4** `upsert_scores` where one row fails mid-batch (bad input) → nothing from that call is written.

Clock:
- **K1** A naive or non-UTC `now` raises; stored timestamps match `YYYY-MM-DDTHH:MM:SS.ffffffZ`.

---

## Dependencies

- `services/analytics` uv package (golden-set epic). Stdlib `sqlite3` only; Python ≥ 3.13 (`RETURNING` needs SQLite ≥ 3.35; the venv has 3.50.4).
- Consumers: #4 (timers, progress, fingerprint), #5 (record upsert, `ok_question_ids`), #6 (score upsert, `complete_runs_missing_scores`), #7 (promote, transition, `runs_in_status`), #8 (enqueue, cancel, reads).
- #9 must run `tests/store` inside the analytics image, to re-check the `((1))` partial index on the image's SQLite (Decision 2).
