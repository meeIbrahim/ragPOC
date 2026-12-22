# Spec: Registry on `(hash, namespace)`, failure record, `pdf-fixed.db` migration

**Created**: 2026-12-16
**Status**: done
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-recipe-contracts`, feature 5
**Source**: `docs/rag-eval-prd.md` rev 3.1: S7, S21, S24, C3, section 6.5 (registry, failure record), section 10 rows "Same bytes ingested as `user` and `eval`" and "Late failure for an older attempt"; epic decision 8, amended by D1 below
**Size**: M (2 days)

---

## Problem

The Python registry identifies a document by `hash` alone, so the same bytes cannot be indexed separately for `user` and `eval`: the second ingest is skipped, yet reports `INDEXED`. It records only successes, so nobody can tell a failed document from a slow one (S24). Its file is named after the collection (`<db_dir>/pdf-fixed.db`), so a recipe with a new index config keeps the old rows and skips documents its new index does not contain.

## Goal

- One hash can be registered in `user`, in `eval`, in both or in neither, and each answer is independent.
- The last ingest failure per `(hash, namespace)` is stored durably, and an older attempt never replaces a newer one.
- Each index fingerprint has its own registry file.
- Every row in today's `pdf-fixed.db` is present as `user` after one `make run_migrations`. No later run can copy those rows again or into another index.
- User ingestion behaves as it does today.

Measured by: `make test` and `make e2e` green, with T1–T23 below, each seen failing before the code that makes it pass.

## User stories

- As a **user who uploads a file that is also in the golden set**, I want it indexed for my searches even if an eval run indexed it first, so that I can find it.
- As the **developer of feature 8**, I want to read a document's success row and last failure by namespace, so that `IndexStatus` can answer `INDEXED`, `FAILED` or `NOT_INDEXED`.
- As someone **running an evaluation**, I want a failed document's reason and attempt number to survive a recipe restart, so that the run can retry it or stop with a cause.
- As an **operator upgrading the service**, I want existing documents to stay registered, so that nothing is re-indexed.
- As an **operator changing `chunk_size`**, I want an empty registry for the new index, so that documents are re-ingested and not silently skipped.

---

## Decisions

- **D1 (Ibrahim, 2026-12-16; amends epic decision 8). The legacy copy is pinned and runs once.** Decision 8 copied rows whenever `pdf-fixed.db` was present. `run_migrations` runs repeatedly, so that would refill the registry of a *new* fingerprint, or of one just emptied with `reset_index`. Every user document would then be skipped as already indexed while its collection is empty. Rows are copied only when the live fingerprint is `c988179ffe06`, and only once per registry file.

---

## Requirements

### Must have

**File layout**

1. The registry file is `<db_dir>/<prefix>-<fingerprint>.db`. `prefix` is today's `[rag].collection`; feature 6 renames the key. `fingerprint` is `config_fingerprint(config.rag)`. For the default recipe: `pdf-fixed-c988179ffe06.db`.
2. The name is built in one place, used by both the migration and `wiring.registry`.

**Registry (`IndexRegistry` port and `SqliteIndexRegistry`)**

3. `exists`, `count` and `clear` take a `Namespace`. `IndexedDocument` gains a `namespace` field. None of them has a default, so a caller that forgets it fails at once instead of silently meaning `user`.
4. `register` keeps the first row for a `(hash, namespace)`, as it does today per hash.
5. `record_failure(failure)` inserts or replaces the row for `(hash, namespace)`. It leaves the row unchanged when the new `attempts` is **lower** than the stored one. Equal attempts replace: a redelivered attempt reports its latest result.
6. `failure(hash, namespace)` returns the stored failure or `None`. It does not look at `indexed_documents`; "`INDEXED` wins" is applied by the reader (feature 8).
7. `register` does not touch the failure row (PRD 6.5).
8. `clear(namespace)` deletes that namespace's document rows **and** failure rows in one transaction. A failure left behind would report `FAILED` after a reset, and would reject the next attempt, which starts again from 0.
9. `indexed_at` and `failed_at` must be timezone-aware and are stored as UTC ISO 8601 text. A naive value raises `ValueError`.

**Migration (replaces `sqlite_create_table_v1`'s work)**

10. It reads the file's `PRAGMA user_version`: `0` means run the steps below, `1` means do nothing, any other value is an error that names the file.
11. In **one** explicit `BEGIN IMMEDIATE` transaction it creates both tables, copies legacy rows when D1 allows, checks the copy, and sets `user_version = 1`.
12. The legacy file is `<db_dir>/<prefix>.db`. It is opened read-only and is never changed, renamed or created.
13. Copied rows keep `filename`, `object_path`, `chunk_count` and `indexed_at` exactly, with `namespace = 'user'`.
14. Before commit, every legacy hash must be present as `user`. Otherwise the transaction rolls back and the migration fails.
15. The legacy fingerprint `c988179ffe06` is a named constant in the migration, with a comment saying it describes the existing index and must never be updated to follow the config.
16. One `INFO` line reports the result: copied N rows, no legacy file, or legacy file skipped because the fingerprint differs.

**Callers: behaviour unchanged**

17. `IngestService`, `reset_index` and `evals/run_eval.py` pass `Namespace.USER` explicitly. `IngestService` must **not** use `event.namespace` yet: until features 6 and 7, every point goes to the one user collection, so an `eval` row would claim an index that does not exist.
18. Nothing writes failure records yet. Feature 7 does.

**Startup**

19. The real-mode consumer refuses to start when the registry is not at `user_version = 1`. It exits with code 2 and says to run `make run_migrations`. It must not create the file. Without this check, an upgrade that skips the migration makes every job fail as a retryable `INTERNAL`, until center marks user documents `FAILED`.

**Documentation**

20. The rag-service README names the new file, tells the operator to stop the consumer before migrating, and describes rollback (below).

**Tools** (added while planning, 2026-12-16)

21. `reset_index` and `evals/run_eval.py` make the same check as requirement 19 and exit with code 2. After an index input changes, the new fingerprint has no registry yet, so today's documented order (`reset_index`, then `run_migrations`) would crash with `no such table`. The README and the `check_embedding_dim` message are corrected to run `make run_migrations` first.

### Nice to have

- None.

### Out of scope

- Collection names, the Qdrant alias, the `collection_prefix` rename, and the check for `user` rows without a collection (feature 6).
- Routing by event namespace and writing failures before publishing (feature 7).
- `IndexStatus`, and the server's use of the registry (feature 8).
- `reset_index --namespace` and moving the old eval to `eval` (feature 9).
- Deleting the legacy file, or registry files of old fingerprints.
- Failure history. Only the last failure is kept.
- Storing the failure `detail`. PRD 6.5 does not list it, and it is already in the logs and the status event.

---

## Data model

SQLite, in `<db_dir>/<prefix>-<fingerprint>.db`, `user_version = 1`:

```sql
CREATE TABLE indexed_documents (
    hash        TEXT    NOT NULL,
    namespace   TEXT    NOT NULL CHECK (namespace IN ('user', 'eval')),
    filename    TEXT    NOT NULL,
    object_path TEXT    NOT NULL,
    chunk_count INTEGER NOT NULL,
    indexed_at  TEXT    NOT NULL,
    PRIMARY KEY (hash, namespace)
);

CREATE TABLE ingest_failures (
    hash      TEXT    NOT NULL,
    namespace TEXT    NOT NULL CHECK (namespace IN ('user', 'eval')),
    attempts  INTEGER NOT NULL CHECK (attempts >= 0),
    reason    TEXT    NOT NULL,
    retryable INTEGER NOT NULL CHECK (retryable IN (0, 1)),
    failed_at TEXT    NOT NULL,
    PRIMARY KEY (hash, namespace)
);
```

- `reason` holds a `Reason` value from the status event. It has no `CHECK`, because a new reason would then need a table rebuild; the Python type enforces it.
- There is no surrogate id and no soft delete. This is a rebuildable local index record in SQLite, and the existing table has neither. A soft-deleted row would also have to be excluded from every `exists` check.
- Because the file is new, no existing table is rebuilt. The epic's "registry rebuild loses rows" risk is reduced to a copy from a file that stays intact.

The attempt rule is one atomic statement, so two processes cannot interleave a read and a write:

```sql
INSERT INTO ingest_failures (hash, namespace, attempts, reason, retryable, failed_at)
VALUES (?, ?, ?, ?, ?, ?)
ON CONFLICT (hash, namespace) DO UPDATE SET
    attempts = excluded.attempts, reason = excluded.reason,
    retryable = excluded.retryable, failed_at = excluded.failed_at
WHERE excluded.attempts >= ingest_failures.attempts;
```

## API changes

No RPC, event or HTTP change. Python port:

```python
@dataclass(frozen=True)
class IndexedDocument:
    hash: str
    namespace: Namespace
    filename: str
    object_path: str
    chunk_count: int
    indexed_at: datetime

@dataclass(frozen=True)
class IngestFailure:
    hash: str
    namespace: Namespace
    attempts: int
    reason: Reason
    retryable: bool
    failed_at: datetime

class IndexRegistry(Protocol):
    def exists(self, hash: str, namespace: Namespace) -> bool: ...
    def register(self, document: IndexedDocument) -> None: ...
    def record_failure(self, failure: IngestFailure) -> None: ...
    def failure(self, hash: str, namespace: Namespace) -> IngestFailure | None: ...
    def count(self, namespace: Namespace) -> int: ...
    def clear(self, namespace: Namespace) -> None: ...
```

## UI changes

None.

---

## Crash windows (PRD section 0, item 5)

| Process dies | State left | Repair |
|---|---|---|
| During the migration, before commit | New file exists, `user_version = 0`, no tables. Legacy file intact | Run the migration again; it starts over |
| After the migration commits | Complete, `user_version = 1` | None; a rerun does nothing |
| In ingest, after the Qdrant upsert, before `register` | Points without a row. Same as today | The entry is redelivered and re-ingested, replacing the points |
| During `record_failure` | Old row or new row, never a mix | Feature 7: nothing was published, the entry stays pending and is reclaimed |
| During `clear` | Both tables cleared for the namespace, or neither | Run it again |

**Rollback:** check out the old code. It reads `pdf-fixed.db`, which is unchanged. Documents indexed after the upgrade are missing from it; their points are still searchable, and a re-ingest replaces them safely. Upgrading again does **not** copy rows added to `pdf-fixed.db` during the rollback, because the copy runs once. Those documents also stay searchable, and are re-ingested if an event for them arrives.

## Edge cases

1. **Same bytes in both namespaces.** Two rows. Clearing one leaves the other.
2. **Late failure for an older attempt.** Stored 2, incoming 1: the row keeps 2.
3. **Failure, then success.** Both rows exist. The reader reports `INDEXED`.
4. **Success, then a late failure.** Same two rows, same answer.
5. **Changed `chunk_size`, then `run_migrations`.** A new file with no rows. The legacy rows are not copied (D1).
6. **`reset_index`, then `run_migrations`.** `user_version` is already 1, so the cleared rows do not come back.
7. **Fresh install.** No legacy file. Tables are created empty, and no `pdf-fixed.db` appears.
8. **Legacy file without the table** (created by a process that never migrated). Treated as zero rows.
9. **Legacy table with unexpected columns** (Phase 0 prototype). The migration fails with today's message and nothing is committed.
10. **Two migrations at the same time.** `BEGIN IMMEDIATE` serializes them. The second must read `user_version` inside its transaction, and then does nothing.
11. **The old consumer is still running during the migration.** A row it writes after the copy is missed. The document stays searchable but is not registered. The README therefore says to stop the consumer first.
12. **Index inputs change between this feature and feature 6.** The registry would be new while points still go to the one `pdf-fixed` collection, mixing two chunkings. Do not change index inputs until feature 6 has landed.
13. **`reset_index` or the old eval runs before the migration.** It exits with code 2, names `make run_migrations`, and creates no file.

---

## Testing criteria (Gate T list: needs owner approval before test code)

Every test is seen failing before the code that makes it pass (PRD section 0, item 4). All use a real SQLite file.

### Registry (`tests/test_sqlite_index_registry.py`)

- **T1.** Register a hash as `user`: `exists` is true for `user` and false for `eval`.
- **T2.** Register the same hash in both namespaces: two rows, each with its own values (section 10 row "Same bytes", this feature's part).
- **T3.** A second `register` for the same `(hash, namespace)` keeps the first row.
- **T4.** `count` and `clear` act on one namespace only.
- **T5.** `clear` also removes that namespace's failure rows, and a failure with `attempts = 0` is then accepted.
- **T6.** `failure` returns `None` when nothing is recorded, else every field with its type (`Reason`, `bool`, aware UTC time).
- **T7.** Attempts 2 then 1: keeps 2, with all its fields unchanged (section 10 row "Late failure for an older attempt").
- **T8.** Attempts 1 then 2 replaces. Attempts 2 then 2 with another reason also replaces.
- **T9.** A failure in `eval` is not visible in `user`.
- **T10.** `register` after a failure leaves the failure row; `exists` is true.
- **T11.** A naive `indexed_at` or `failed_at` raises `ValueError`.

### Migration (`tests/test_sqlite_migration.py`)

- **T12.** A populated legacy file and the pinned fingerprint: every row is copied as `user` with identical values, and the legacy rows are unchanged.
- **T13.** Run twice: same rows. Clear `user`, then run again: still empty.
- **T14.** Another fingerprint with the legacy file present: zero rows copied.
- **T15.** A failure injected after the copy and before commit: no tables and `user_version = 0`. The next run completes.
- **T16.** Fresh install: empty tables at version 1, and no legacy file is created.
- **T17.** A legacy file without the table copies nothing. One with unexpected columns fails and commits nothing.
- **T18.** An unknown `user_version` fails and names the file.
- **T19.** Two concurrent runs both succeed, and the rows are copied once.

### Wiring, callers and startup

- **T20.** `wiring.registry` and the migration use the same path, `pdf-fixed-c988179ffe06.db` for the default config. A different `chunk_size` gives a different path.
- **T21.** `IngestService` given an `eval` event still checks and registers `user`. This pins requirement 17; feature 7 replaces the test.
- **T22.** The real-mode consumer with an unmigrated registry exits with code 2, names `make run_migrations`, and creates no file. Stub mode starts without a registry.
- **T23.** `reset_index` and `run_eval` with an unmigrated registry exit with code 2, name `make run_migrations`, and create no file. The `check_embedding_dim` message gives the corrected order.

### Build

- `make test` and `make e2e` green. The existing registry, ingest, reset and eval tests change only to pass the namespace.

## Dependencies

- Feature 2 (`Namespace`, done in f75c52b) and feature 4 (`config_fingerprint`, done in 74167aa).
- Blocks features 6, 7 and 8.

## Agent defaults (open for veto)

- **A1.** The failure table is named `ingest_failures`.
- **A2.** `user_version` is the migration marker, because SQLite commits it with the transaction and no extra table is needed.
- **A3.** The startup check (requirement 19) belongs here and not in feature 6, because this feature creates the upgrade risk.
- **A4.** `Namespace` and `Reason` stay in `rag.transport.status_event`. `ports.py` imports them from there, as `rag.ingest.errors` already does.
- **A5.** `failure()` reads one hash. Feature 8 may add a batch read if 100 lookups prove slow.

## To verify at build time

- The row count and schema of the live `pdf-fixed.db`. They were not inspected for this spec. Run the migration on a copy first.

## Note for slice 1b (no change here)

A failure row outlives the run that caused it. If a run ends with a document at the retry cap (3), the next run sees `FAILED` with `attempts = 3` immediately, and "recorded attempts + 1, up to the cap" leaves it no retry. The PREPARING spec in `rag-eval-retrieval-e2e` must decide how a new run counts its attempts.

---

## Gate 1 checklist

**Completeness**
- [x] Problem is clearly stated
- [x] Goal is specific and measurable
- [x] At least one user story (5)
- [x] Requirements split into must-have, nice-to-have (none) and out of scope
- [x] Out of scope section exists

**Data model**
- [x] Columns and types are defined. The standard id and timestamp columns are deliberately not used; the reason is stated
- [x] Column types are correct for SQLite
- [x] Delete strategy is defined (hard delete through `clear`; the reason is stated)

**API design**: no endpoints; the Python port is included in full.

**Quality**
- [x] Edge cases listed (13)
- [x] Testing criteria for the happy path (T1, T2, T6, T12, T20)
- [x] Testing criteria for edge cases (T5, T7, T13–T19, T22, T23)
- [x] Dependencies listed
