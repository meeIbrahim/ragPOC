# Spec: Consumer namespace routing and failure-record writes

**Created**: 2026-12-17
**Status**: done (b99e9d4)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-recipe-contracts`, feature 7
**Source**: `docs/rag-eval-prd.md` rev 3.1: S16 (recipe side), S21, S24, section 6.5 (failure record), section 10 rows "Same bytes ingested as `user` and `eval`", "Recipe records a failure, dies before publishing the status event", "Non-retryable failure (`CORRUPT_FILE`, `POISON_MESSAGE`)"
**Size**: M (2 days)

---

## Problem

Features 5 and 6 built a registry keyed on `(hash, namespace)`, a failure table, and one Qdrant collection per namespace. The consumer still ignores the event's `namespace`. Every document is checked, indexed and registered as `user`. An eval document would land in the user collection, and the same bytes sent as `eval` would be skipped as "already indexed". Nothing writes the failure table, so `IndexStatus` (feature 8) could never report `FAILED`, and analytics could not tell a failed document from a slow one (S24).

## Goal

- An ingest event is checked, indexed and registered in the namespace it names. A missing `namespace` still means `user`.
- Before the consumer publishes a `FAILED` status, the failure is in the registry. This covers job failures and `POISON_MESSAGE`.
- Every status event echoes the ingest event's `namespace`.
- User ingestion behaves as it does today.

Measured by: `make test`, `make test-integration`, `make e2e` and `make e2e-faults` green, with T1 to T16 below. Each test is seen failing before the code that makes it pass.

## User stories

- As **analytics (slice 1b)**, I want an eval document indexed in the eval collection, even when a user has uploaded the same bytes, so that eval runs never read or change user points.
- As **analytics**, I want a failed eval document recorded with its `attempts`, `reason` and `retryable` before its status event goes out, so that `IndexStatus` reports it even when the event is lost or the consumer dies.
- As a **user**, I want my uploads indexed exactly as today, so that the eval work changes nothing for me.
- As an **operator whose disk is full**, I want the consumer to stop taking work and retry, so that blameless documents are not run again and again until they turn into poison.

---

## Decisions

- **D1 (Ibrahim, 2026-12-17). A failed failure-record write holds the entry, as a failed publish does today.** The consumer publishes nothing, stops reading and claiming, renews the entry's idle time, and retries record-then-publish until both go through. The job is not run again. This refines the epic's "the entry stays pending for reclaim": the entry stays pending, but this consumer keeps it. It is reclaimed only if the process dies. A SQLite failure (disk full, read-only file, lock held past the busy timeout) is almost always global, so reading on would add deliveries to blameless entries until they became poison, whose record write would then fail too.
- **D2 (Ibrahim, 2026-12-17). Stub mode records nothing.** The stub consumer gets a recorder that does nothing. `make e2e` keeps running without a registry file or a migration step. Real-mode unit and integration tests cover the record.

---

## Requirements

### Must have

**Routing (`IngestService`)**

1. `IngestService` takes one `VectorIndex` per namespace: `indexes: Mapping[Namespace, VectorIndex]`. The constructor raises `ValueError` unless every `Namespace` member has an index.
2. `process(event)` uses `event.namespace` for the `exists` check, the delete and upsert, and the registered `IndexedDocument`. The comment that pins everything to `user` is removed.
3. `wiring.ingest_service(config)` builds both indexes with `wiring.index(config, namespace)`. Both share one Qdrant client.
4. The same hash in two namespaces is indexed twice. A row in one namespace never short-circuits the other.

**Status events (`StreamConsumer`)**

5. `_status_for` and `_report_poison` pass `namespace=event.namespace` to `StatusEvent.indexed` and `StatusEvent.failed`.
6. Entries that fail to parse are acknowledged with no status, as today. Their namespace is unknown.

**Failure record (`StreamConsumer`)**

7. `StreamConsumer` takes a `failures: FailureRecorder` argument with no default. `FailureRecorder` is a new protocol in `rag/ports.py` with one method, `record_failure(failure: IngestFailure) -> None`. `SqliteIndexRegistry` already satisfies it.
8. It also takes `now: Callable[[], datetime]`, which defaults to `datetime.now(UTC)` and gives `failed_at`.
9. For every `FAILED` status, `_finish` first records `IngestFailure(hash, namespace, attempts, reason, retryable, now())`, all taken from the status event. Only then does it publish. A job failure and a poison report take the same path.
10. `INDEXED` statuses write no failure row. An existing failure row stays, and readers apply "`INDEXED` wins" (feature 8).
11. If `record_failure` raises any `Exception`, nothing is published and the entry is held (D1). The log line names the entry id, the hash and the exception type.
12. The held state remembers whether the record is still missing. `_retry_held` retries the record first, then the publish. Once the record succeeds it is not written again for that hold. The existing renew, back-off and log-rate rules apply to both steps.
13. A publish failure after a successful record holds the entry as today, with the record marked done.
14. The real consumer passes `wiring.registry(config)` as the recorder. Stub mode passes a no-op recorder (D2).

**Unchanged**

15. Ack order: an entry is acknowledged only after its status was published.
16. A late failure for an older attempt is ignored by the registry (feature 5). The consumer does not compare attempts itself.

### Nice to have

- One `INFO` line at consumer start that names the two collections in use.

### Out of scope

- `Retrieve`, `IndexStatus`, `max_k`, and `namespace` on `Ask*` (feature 8).
- `ingest_file --namespace`, `reset_index --namespace`, `run_eval`, and the slice 1a e2e (feature 9).
- Any change to center, the event schemas or the proto.
- Cleaning up failure rows after a success, or a retention policy for them.
- Re-publishing a failure that was recorded but never published. Reclaim already re-runs the job.

---

## Data model

No change. Feature 5 created `indexed_documents (hash, namespace, ...)` and `ingest_failures (hash, namespace, attempts, reason, retryable, failed_at)`.

## API changes

None. Status events already carry `namespace` (feature 2). Only the value changes: it now follows the ingest event instead of always being `user`.

## UI changes

None.

---

## Crash windows (PRD section 0, item 5)

| Process dies... | State left | What repairs it |
|---|---|---|
| During the job | No record, no status, entry pending | Reclaim after `min_idle` re-runs the job (as today) |
| After the failure record, before the publish | Record present, no status, entry pending | `IndexStatus` already reports `FAILED`. Reclaim re-runs the job. The new result replaces the record (equal attempts replace) or adds an `INDEXED` row |
| After the publish, before the ack | Record and status present, entry pending | Reclaim re-runs the job and publishes again. Center's CAS ignores the duplicate (as today) |
| While holding on a failed record write | No record, no status, entry pending | Reclaim after `min_idle` re-runs the job |
| After `upsert`, before `register` (success path) | Points in the right collection, no row | Reclaim re-runs the job. Delete-then-upsert by hash makes this safe (as today) |

---

## Edge cases

1. **Same bytes as `user`, then as `eval`.** The second event finds no `eval` row and indexes again into the `eval` collection. Both rows exist. The `user` points are not touched.
2. **Old producer, no `namespace` key.** The parser gives `user`. Behaviour and the status event are as today, apart from the explicit `"namespace":"user"` the codec has written since feature 2.
3. **Eval document fails and is retried.** Attempts 0 and 1 fail retryably, attempt 2 succeeds. The failure row keeps attempts 1, and the `INDEXED` row wins.
4. **Late failure for an older attempt.** A reclaimed attempt 1 fails after attempt 2 already failed. The registry keeps attempts 2. The status is still published, and center's CAS ignores it.
5. **Poison entry.** Recorded as `POISON_MESSAGE`, `retryable=false`, with the attempts number from the event, then published, then acked.
6. **Disk full during a record write.** Held. No reading, no claiming. The entry's idle time is renewed. Once space is free the record and the status go through, and the consumer resumes.
7. **Record write works, Redis refuses XADD.** Held with the record done. The retries only publish.
8. **Registry DB locked by `reset_index`.** The write waits up to the 5 s busy timeout, then holds and retries. This is far inside the 3-minute margin between `job_timeout + watchdog_grace` and `min_idle`.
9. **`reset_index` clears the namespace while an entry is held.** The retried record writes a fresh row. That is correct, because the attempt really failed.
10. **Stub `failed-permanent` in e2e.** The status is published as today. Nothing is recorded (D2).

---

## Testing criteria (Gate T list: needs owner approval before test code)

Every test is seen failing before the code that makes it pass (PRD section 0, item 4). Tests marked **(I)** run against real Qdrant and Redis in `make test-integration`, with a unique prefix per run, and delete what they create.

### Routing

- **T1.** An `eval` event checks `exists(hash, eval)`, deletes and upserts only in the `eval` index, and registers the row as `eval`. The `user` index fake gets no call. Replaces `test_t21_an_eval_event_still_checks_and_registers_the_user_namespace` and feature 6's T20.
- **T2.** A `user` event behaves as today, against the `user` index only.
- **T3.** A `user` row for the hash does not short-circuit an `eval` event, and the other way round (section 10 row "Same bytes").
- **T4.** `IngestService` without an index for one namespace raises `ValueError`.
- **T5.** `wiring.ingest_service` maps `user` and `eval` to `collection_name(rag, user)` and `collection_name(rag, eval)`. Replaces the `_index._collection` assertions in `test_startup.py`.
- **T6 (I).** The same file through the real consumer as `user` and as `eval`: two registry rows, points in both collections, and two `INDEXED` status events with the matching namespace.

### Status events

- **T7.** `INDEXED`, retryable `FAILED`, permanent `FAILED` and poison statuses each echo the event's namespace, for both namespaces.

### Failure record

- **T8.** Job failure: the recorder is called with hash, namespace, attempts, reason, retryable and `failed_at` from the injected clock, **before** the publisher. Checked with one shared call log.
- **T9.** Poison: a record with `POISON_MESSAGE` and `retryable=false`, before the publish (section 10 row "Non-retryable failure").
- **T10.** `INDEXED`: the recorder is never called.
- **T11.** The recorder raises: nothing is published, the entry is not acked, the consumer reads and claims nothing, and the idle time is renewed. After the recorder recovers, one retry records, publishes and acks, and reading resumes.
- **T12.** The recorder works and the publisher fails: held. The retries call only the publisher. The record is written once.
- **T13.** Record written, then the process "dies" (the publisher raises a non-Redis error that ends the test): the registry has the failure row and the entry is unacked (section 10 row "Recipe records a failure, dies before publishing").
- **T14 (I).** A real `SqliteIndexRegistry` as recorder: attempts 2 then 1 for the same hash leaves 2. A later `INDEXED` leaves the failure row in place.

### Entry points

- **T15.** The real-mode consumer is wired with the registry as its recorder. Stub mode gets the no-op recorder and touches no SQLite file.
- **T16.** `StreamConsumer` without `failures` is a `TypeError` (no default).

### Build

- `make test`, `make test-integration`, `make e2e` (13/13) and `make e2e-faults` green.

---

## Dependencies

- Feature 2 (`IngestEvent.namespace`, `StatusEvent` namespace field): merged, f75c52b.
- Feature 5 (`exists`/`register` per namespace, `record_failure` with the attempts guard): merged, d4afef3.
- Feature 6 (`collection_name`, `wiring.index(config, namespace)`, both collections checked at startup): merged, c55290d.
- Blocks feature 9 (`ingest_file --namespace eval` needs real routing) and slice 1b.

## Agent defaults (open for veto)

- **A1.** The recorder is a constructor argument of `StreamConsumer`, not of `IngestService`. Only the consumer sees poison entries and unclassified failures (`run_job`), so one place covers every `FAILED`.
- **A2.** `indexes` is a mapping filled for every namespace, not a factory. A missing namespace then fails at construction, not on the first eval event.
- **A3.** Any `Exception` from `record_failure` counts as a failed write. The adapter is a port, so the consumer does not depend on `sqlite3` error types.
- **A4.** `failed_at` comes from an injectable wall clock on the consumer, kept apart from the monotonic clock used for timing.
- **A5.** The no-op recorder lives in `rag/ingest/stub.py`, next to the stub processor.

## To verify at build time

- That `_guarded` still catches an unexpected error from the record step, so it cannot end the loop.
- The exact names of the tests to replace (T1, T5) in the worktree.

---

## Gate 1 checklist

- [x] Problem is clearly stated
- [x] Goal is specific and measurable (tests T1 to T16, four make targets green)
- [x] At least one user story (four)
- [x] Requirements split into must-have, nice-to-have, out of scope
- [x] Data model: no change, tables from feature 5 named
- [x] API design: no change; status-event `namespace` value change stated
- [x] Edge cases (ten)
- [x] Testing criteria for the happy path (T2, T6, T7, T8) and edge cases (T3, T11 to T14)
- [x] Dependencies listed
- [x] Write path covered: crash windows table (PRD section 0, item 5)
