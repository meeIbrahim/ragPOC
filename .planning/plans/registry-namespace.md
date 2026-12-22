# Plan: Registry on `(hash, namespace)`, failure record, `pdf-fixed.db` migration

**Spec**: .planning/specs/registry-namespace.md
**Epic**: rag-eval-recipe-contracts (feature 5)
**Created**: 2026-12-16
**Status**: done
**Size**: M

---

## Setup and conventions

- **Stack:** Python only (`services/rag-service`, plus `evals/run_eval.py`). No Go, proto, event, config or UI change.
- **Branch:** `feature/eval-registry-namespace` in worktree `.worktrees/eval-registry-namespace`, from `rag_eval` `cf7229b`. Merge back into `rag_eval`.
- **`.planning`:** edit specs and plans through the main checkout only. Never `git add .planning` from the worktree.
- **Gate T comes first.** No test code until Ibrahim approves the spec's T1–T23 and A1–A5 and this plan's P1–P6 (task 0).
- **Red first.** See each new test fail for the expected reason. A missing import is not a valid red.
- **Every commit is green** on the Python suite. Chain test and commit with `&&`.
- **Mutation hygiene:** copy a file to `/tmp` before mutating it and restore from the copy. Run Python with `PYTHONDONTWRITEBYTECODE=1`.
- **Live data:** tests use `tmp_path` only. No task opens the real `pdf-fixed.db`, except the owner's step 8.

## Architecture

### Components

| Component | Type | Purpose |
|-----------|------|---------|
| `fingerprint.index_name(rag)` | Pure function | `<prefix>-<fingerprint>`, the one place the name is built (req. 1, 2). Feature 6 appends `-<namespace>` to it |
| `migration.sqlite_registry_v2` | Migration | Creates both tables and does the pinned, one-time legacy copy (req. 10–16) |
| `IndexedDocument`, `IngestFailure`, `IndexRegistry` | Port | Namespace on every call; failure record (req. 3–9) |
| `SqliteIndexRegistry` | Repository | SQL for the port, plus `is_migrated()` (req. 3–9, 19) |
| `startup.check_registry` | Startup check | `StartupError` naming `make run_migrations` (req. 19, 21) |

**Layering:** unchanged. Entry points and tools call `wiring` and `startup`; the ingest service sees only the port; the adapter alone holds SQL. `SCHEMA_VERSION = 1` lives in the adapter, and the migration imports it.

### New files

| File | Location | Purpose |
|------|----------|---------|
| `sqlite_registry_v2.py` | `services/rag-service/src/migration/` | The migration |
| `test_sqlite_migration.py` | `services/rag-service/tests/` | T12–T19 |

### Files to change

| File | What changes | Why |
|------|--------------|-----|
| `src/rag/core/fingerprint.py` | `index_name` | req. 1, 2 |
| `src/rag/ports.py` | Port and record types | req. 3–9 |
| `src/rag/adapters/sqlite_index_registry.py` | Namespace, failures, `is_migrated` | req. 3–9, 19 |
| `src/rag/core/wiring.py` | `registry` uses `index_name` | req. 2 |
| `src/rag/ingest/service.py` | Passes `Namespace.USER` | req. 17 |
| `src/rag/core/startup.py` | `check_registry`; corrected steps in the `check_embedding_dim` message | req. 19, 21 |
| `src/rag/consumer.py` | Calls `check_registry` in `_real_processor`, before the Qdrant and Ollama checks | req. 19 |
| `src/rag/tools/reset_index.py` | `Namespace.USER`; `check_registry` | req. 17, 21 |
| `evals/run_eval.py` | `Namespace.USER`; `check_registry` | req. 17, 21 |
| `src/migration/main.py` | v2 replaces v1 in `MIGRATIONS` | req. 10 |
| `src/migration/sqlite_create_table_v1.py` | Deleted | It would create `pdf-fixed.db` on a fresh install (req. 12) |
| `src/rag/db/sqlite_manager.py` | Docstring and parameter name only: the file is `<name>.db` | Accuracy |
| `tests/fakes.py`, `test_sqlite_index_registry.py`, `test_sqlite_manager.py`, `test_ingest_service.py`, `test_reset_index.py`, `test_eval_run.py`, `test_fingerprint.py`, `test_startup.py`, `test_consumer_entrypoint.py` | Namespace, new tests | T1–T11, T20–T23 |
| `README.md` (rag-service), `docs/architecture.md` | File name, upgrade, rollback, re-index order, new table | req. 20, 21 |

Paths without a root are under `services/rag-service/`.

### Migration flow

```python
def migrate_registry(rag: RagConfig, db_dir) -> None:
    with SQLiteManager(index_name(rag), db_dir) as conn:
        conn.execute("BEGIN IMMEDIATE")          # then read the version, so a second run waits
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version == SCHEMA_VERSION: return
        if version != 0: raise RuntimeError(...)  # names the file
        create_tables(conn)
        rows = legacy_rows(...) if config_fingerprint(rag) == LEGACY_FINGERPRINT else []
        insert_as_user(conn, rows)
        verify_copy(conn, rows)
        conn.execute("PRAGMA user_version = 1")
```

- The explicit `BEGIN IMMEDIATE` is required: Python's `sqlite3` does not open a transaction for `CREATE TABLE`, so without it each table would commit on its own.
- `legacy_rows` opens `file:<path>?mode=ro`. A missing file or a missing table means no rows; unexpected columns raise.
- It takes `rag` and `db_dir` as arguments, so the owner's dry run can point it at a copy. The migration class passes `get_config()`.

**Probed on SQLite 3.50.4 (2026-12-16, temp directory):**

| Question | Result |
|---|---|
| Does `mode=ro` see rows a killed writer left only in the WAL? | Yes, and the main file's bytes do not change |
| Does `mode=ro` create a missing file? | No; it raises `OperationalError` |
| Do `CREATE TABLE` and `user_version` roll back together? | Yes |
| Two concurrent first runs, 300 times | No errors; the steps ran once each time |

`mode=ro` can leave empty `-shm` and `-wal` files beside the legacy file. They are harmless.

---

## Tasks

One commit per task unless marked otherwise.

### Phase 0: Gate and baseline

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 0 | **Stop: Gate T.** Ibrahim approves spec T1–T23, A1–A5 and plan P1–P6. | none | Approval recorded in the build notes |
| 0a | Create the worktree and branch. Run `make test`. No commit. | none | Green; record the Python test count |

### Phase 1: Database (depends on Phase 0)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 1 | `index_name(rag)`. T20, first part: `pdf-fixed-c988179ffe06` for the default config; another `chunk_size` gives another name. Red: a stub that returns the prefix. | `fingerprint.py`, `test_fingerprint.py` | Green |
| 2 | The migration, not yet in `MIGRATIONS`. Write T12–T19, then implement. Red: a stub that does nothing. | `sqlite_registry_v2.py`, `sqlite_index_registry.py` (only `SCHEMA_VERSION`), `test_sqlite_migration.py` | T12–T19 green |
| 2a | Mutations, no commit: (a) remove the fingerprint condition; (b) remove the version check; (c) remove `BEGIN IMMEDIATE`; (d) skip `verify_copy` while the copy drops a row. | none | (a) fails T14, (b) T13, (c) T15, (d) T12 or T15 |

Notes for task 2:
- The shared test config has another embedding model, so its fingerprint is **not** the pinned one. T12, T13 and T15 build the default recipe's `RagConfig` from literals, as `test_fingerprint.py` does. They do not patch `LEGACY_FINGERPRINT`, so the real constant is tested.
- Legacy files are built from today's DDL, copied into the test as a literal. The test must not depend on v1, which task 6 deletes.
- T12 includes a row whose `indexed_at` has the old `CURRENT_TIMESTAMP` format, and one row that exists only in the WAL.
- T15 makes `verify_copy` raise.

### Phase 2: Registry and callers (depends on Phase 1)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 3 | **Switch to the namespace registry.** Port, adapter, fake, wiring, migration list and the three callers change together. Write T1–T4, T11 (`indexed_at`), the rest of T20, and T21. | `ports.py`, `sqlite_index_registry.py`, `wiring.py`, `service.py`, `reset_index.py`, `run_eval.py`, `migration/main.py`; tests: `fakes.py`, registry, ingest, reset | T1–T4, T11, T20, T21 green. Over the 3-file limit, see P3 |
| 3a | Mutations, no commit: (a) `IngestService` uses `event.namespace`; (b) `exists` drops the namespace condition; (c) `clear` drops it. | none | (a) fails T21, (b) T1, (c) T4 |
| 4 | Failure record: `IngestFailure`, `record_failure`, `failure`; `clear` covers both tables. Write T5–T10 and T11 (`failed_at`). | `ports.py`, `sqlite_index_registry.py`, `fakes.py`, registry tests | T5–T11 green. Mutate `>=` to `>` and to always: T8 and T7 fail |

T21 cannot be red against a missing feature, because it pins that behaviour does **not** change. Mutation 3a(a) is its proof.

### Phase 3: Startup and tools (depends on Phase 2)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 5 | `is_migrated()` (read-only, creates nothing) and `check_registry`; call it in the consumer. Write T22. | `sqlite_index_registry.py`, `startup.py`, `consumer.py`; tests: startup, consumer entry point | T22 green. The `real` fixture needs a migrated registry |
| 5a | Call it in `reset_index` and `run_eval`, as exit code 2. Correct the `check_embedding_dim` steps. Write T23. | `reset_index.py`, `run_eval.py`, `startup.py`; tests: reset, eval, startup | T23 green. `test_a_dimension_mismatch_names_both_sizes_and_the_fix` asserts the old order, so it changes with the message |
| 6 | Delete v1 and its tests. Move what still applies (no `transformers` import) to the new test file. | `sqlite_create_table_v1.py`, `test_sqlite_manager.py`, `test_sqlite_migration.py` | Suite green; no reference to `CreateSqLiteTables` |
| 7 | Documentation: new file name, stop the consumer before upgrading (compose: `docker compose stop rag-consumer`), rollback, and the corrected re-index order. Update `docs/architecture.md`. | `README.md`, `docs/architecture.md`, `sqlite_manager.py` (docstring) | Follow the README's re-index steps against a temp directory |

### Phase 4: Acceptance, review, delivery (depends on Phase 3)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 8 | **Owner step: dry run on a copy of the live registry.** Stop the consumer and copy `pdf-fixed.db` with any `-wal` file into an empty directory. Run `migrate_registry` there. The plan's author could not read the live file. | none | Row count in the new file equals the old one; the log says copied N rows |
| 9 | `make test`, then `make e2e`. | none | Both green |
| 10 | Review: one `phase-reviewer` round on the branch diff. Fix findings test-first. | fixes only | Review PASS |
| 11 | Delivery: local `--no-ff` merge into `rag_eval` after the owner confirms. Update the epic row, build notes and memory. | `.planning` (main checkout) | Owner's choice recorded |

The live migration itself is not a task. It runs when the owner next runs `make run_migrations` or `make stack` on the merged code.

### Parallel vs sequential

| Parallel group | Tasks | Why |
|----------------|-------|-----|
| A | 6, 7 | No shared files |

| Sequential | Depends on | Why |
|------------|------------|-----|
| 2 | 1 | Uses `index_name` |
| 3 | 2 | The adapter needs the new tables |
| 4, 5 | 3 | Same adapter file |
| 5a | 5 | Uses `check_registry` |
| 6 | 3 | v1 must be out of `MIGRATIONS` |
| 8–11 | 5a, 6, 7 | Acceptance on the finished change |

**Epic-level parallelism:** none. Features 6, 7 and 8 all wait for this one.

---

## Testing plan (traced to the spec)

| Layer | Tests | Spec item / edge case |
|-------|-------|------------------------|
| Data: registry | T1–T4, T11 | req. 3, 4, 8, 9; edge case 1 |
| Data: failures | T5–T10 | req. 5–8; edge cases 2–4 |
| Data: migration | T12–T19 | req. 10–16; edge cases 5–10 |
| Logic: ingest service | T21, plus the existing suite | req. 17 |
| Entry points and tools | T20, T22, T23 | req. 1, 2, 19, 21; edge case 13 |
| System | `make e2e` (compose runs the real migration, then the stub consumer) | Goal: user ingestion unchanged |
| Not tested | Edge case 11 (old consumer still running) and 12 (config change before feature 6) | Both are documented operator rules |
| UI | Not applicable | — |

`make e2e` runs the stub consumer, so it does not exercise the registry during ingest. The ingest service tests and T22 cover that path.

---

## Defaults (open for veto)

| # | Default | Why |
|---|---------|-----|
| P1 | Branch from `rag_eval`; local `--no-ff` merge | Same as features 1–4 |
| P2 | A new `sqlite_registry_v2` module; v1 is deleted | v1 creates the legacy file, which a fresh install must not have |
| P3 | Task 3 is one commit with 7 source files | The port change breaks every caller at once; splitting it would leave red commits or need temporary default namespaces, which the spec forbids |
| P4 | `index_name` lives in `fingerprint.py` | The migration can import it without loading `wiring` and every client library |
| P5 | `docs/architecture.d2` and its PDF are not updated | They are untracked files in your checkout. They will still show the old table until you want them changed |
| P6 | `docs/rag-poc-prd.md` keeps the old schema | It records the first version; the eval PRD supersedes it |

## Risks

- **The live file differs from the expected schema.** The migration then fails and changes nothing. Task 8 finds this before the merge.
- **`make stack` migrates while the old consumer container still runs.** A document indexed in that window is searchable but not registered. The README's stop step prevents it.

## Gate 2 checklist

**Architecture**
- [x] Follows existing patterns: port, adapter, fake, `startup.py` checks, migration classes
- [x] Each layer calls only the layer below it
- [x] Files sit in existing directories

**Task breakdown**
- [x] All files to change are listed
- [x] All new files are listed with locations (2)
- [x] Tasks are small; the over-limit task is flagged (P3)
- [x] Dependencies are clear
- [x] Parallel vs sequential is marked

**Testing**
- [x] Data layer tests planned (T1–T19)
- [x] Logic tests planned (T21)
- [x] Integration: entry points and tools (T20, T22, T23), `make e2e`
- [x] UI: not applicable
- [x] Spec edge cases 1–13 are mapped; the two not tested have a reason

---

## Build notes

- 2026-12-16: Gate T approved (T1-T23, A1-A5, P1-P6 unchanged). Branch `feature/eval-registry-namespace` from rag_eval cf7229b, commits 1662d19 to 77d20ef. Baseline 830 py tests, final 854.
- Red-first and mutations (2a, 3a, task 4) all caught by the planned tests. Task 5 and 5a were one commit.
- Task 8 dry run done by the agent on a snapshot of the live volume `ragpoc_rag_db` (2 rows, no WAL, fingerprint c988179ffe06): copied 2 rows, user_version 1, rerun no-op.
- `make test` and `make e2e` (13/13) green. Review round 1: PASS, LOW only; fixed verify_copy (count check), sidecar note, README exit-code row. Left: ports.py imports Namespace/Reason from transport (move when features 6-7 land), two import-order nits.
- Merged --no-ff into rag_eval as d4afef3 (not pushed); make test green there. Worktree kept.
- Live registry still at the old file until `make run_migrations` runs on the new code. The compose consumer was crash-looping on the old image before the merge (not investigated).
