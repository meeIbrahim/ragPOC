# Plan: Consumer namespace routing and failure-record writes

**Spec**: .planning/specs/consumer-namespace.md
**Epic**: rag-eval-recipe-contracts (feature 7)
**Created**: 2026-12-17
**Status**: done (b99e9d4)
**Size**: M

---

## Setup and conventions

- **Stack:** Python only (`services/rag-service`). No change to Go, the proto, the event schemas, SQLite or the UI.
- **Branch:** `feature/eval-consumer-namespace` in the worktree `.worktrees/eval-consumer-namespace`, from `rag_eval` `c55290d`. Merge back into `rag_eval`.
- **`.planning`:** edit specs and plans only through the main checkout. Never `git add .planning` from the worktree.
- **Gate T comes first.** No test code until Ibrahim approves the spec's T1–T16 and A1–A5, and this plan's P1–P5 (task 0).
- **Red first.** See each new test fail for the expected reason. A missing import or a `TypeError` from a new argument does not count as red.
- **Every commit is green** on the suites it touches. Chain the test run and the commit with `&&`.
- **Mutation hygiene:** copy a file to `/tmp` before mutating it, and restore it from the copy. Run Python with `PYTHONDONTWRITEBYTECODE=1`.
- **Live data:** the integration tests use a throwaway Qdrant container and a temporary `sqlite.dir` (P4). Do not run the stack against the dev data from the branch.

## Architecture

### Components

| Component | Type | Purpose |
|-----------|------|---------|
| `ports.FailureRecorder` | Protocol | `record_failure(IngestFailure)`. `SqliteIndexRegistry` already satisfies it (req. 7) |
| `IngestService(indexes=...)` | Service | One `VectorIndex` per namespace. `process` routes the check, delete, upsert and register by `event.namespace` (req. 1, 2, 4) |
| `StreamConsumer(failures=..., now=...)` | Transport | Records before it publishes any `FAILED`. A failed record holds the entry (req. 7–13) |
| `StreamConsumer._held` | State | `(entry_id, status, record_pending: bool)`, replacing the 2-tuple (req. 12, 13) |
| `stub.NoFailureRecorder` | Stub | Does nothing. Used in stub mode (D2, A5) |
| `wiring.ingest_service` | Wiring | Builds both indexes on one Qdrant client (req. 3) |

**Layering:** unchanged. The consumer depends on the port, not on `SqliteIndexRegistry`. Only `consumer.py` and `wiring` know that the registry is the recorder.

### Flow of `_finish(entry_id, status, started)`

```
if status is FAILED:
    try failures.record_failure(IngestFailure from status, failed_at=now())
    except Exception: log(entry id, hash, type); hold(entry_id, status, record_pending=True); return False
publish as today -> ack, or hold(entry_id, status, record_pending=False)

_retry_held:
    renew(entry_id)
    if record_pending: try record, except Exception: count + rate-limited log; return False
                       record_pending = False   # never written twice in one hold
    try publish, except RedisError: count + log; return False
    clear hold; ack
```

Building the `IngestFailure` from the `StatusEvent`, not from the `Outcome`, gives job failures and poison reports one code path (req. 9).

### New files

None. Tests go into the existing modules (P3).

### Files to change

| File | What changes | Why |
|------|--------------|-----|
| `src/rag/ports.py` | `FailureRecorder` protocol | req. 7 |
| `src/rag/ingest/service.py` | `indexes` mapping, validated, routing by `event.namespace`. The pin-to-user comment is removed | req. 1, 2, 4 |
| `src/rag/core/wiring.py` | Both indexes on one client. The feature 7 comment is removed | req. 3 |
| `src/rag/core/qdrant_manager.py` or `wiring.py` | Only if `wiring.index` cannot take a shared client yet: add an optional `client` argument | req. 3 |
| `src/rag/transport/stream_consumer.py` | Namespace echo, `failures`, `now`, the record step, the 3-field hold | req. 5–13 |
| `src/rag/ingest/stub.py` | `NoFailureRecorder` | D2 |
| `src/rag/consumer.py` | Passes the registry in real mode and `NoFailureRecorder()` in stub mode | req. 14 |
| `tests/fakes.py` | `FakeFailureRecorder` that writes into a shared call log and can be told to raise | T8–T13 |
| `tests/test_ingest_service.py` | `Harness` gets two `FakeIndex`es. Old `test_t21_...` replaced by T1 | T1–T4 |
| `tests/test_startup.py` | `test_t20_...` and the `_index` assertions replaced by T5 | T5 |
| `tests/test_stream_consumer.py` | `build()` passes a recorder and a clock. T7–T13, T16 | T7–T13, T16 |
| `tests/test_redis_integration.py` | `make()` passes a recorder. T6 and T14 | T6, T14 |
| `tests/test_consumer_entrypoint.py` | Recorder wiring for both modes | T15 |
| `services/rag-service/README.md` | One paragraph: namespace routing, the failure record, and the hold on a failed record | Operator docs |

## Tasks

One commit per task unless marked otherwise.

### Phase 0: Gate and baseline

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 0 | **Stop: Gate T.** Ibrahim approves spec T1–T16 and A1–A5, and plan P1–P5. | none | Approval recorded in the build notes |
| 0a | Create the worktree and branch. Run `make test`. No commit. | none | Green. Record the Python test count |

### Phase 1: Routing (depends on Phase 0)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 1 | **`IngestService` takes `indexes`.** First a mechanical change: the `Harness` passes both fakes, and `process` uses `indexes[Namespace.USER]` as today. Then write T1–T4, see T1 and T3 red, and route by `event.namespace`. | `service.py`, `test_ingest_service.py`, `fakes.py` if needed | T1–T4 green, existing suite green |
| 2 | **Wiring.** Write T5, then build both indexes on one client in `wiring.ingest_service`. | `wiring.py`, `test_startup.py` (and `qdrant_manager.py` only if needed) | T5 green |
| 2a | Mutations, no commit: (a) `exists` always checks `user`; (b) register as `user`; (c) upsert into `indexes[USER]`; (d) drop the constructor check. | none | (a) fails T3, (b) and (c) fail T1, (d) fails T4 |

Task 1 and task 2 must land together or in this order. After task 1 alone, `wiring` would still pass `index=`, so do task 2 straight after it, before any other commit.

### Phase 2: Consumer (depends on Phase 1)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 3 | **Namespace echo.** Write T7 for both namespaces, then pass `event.namespace` in `_status_for` and `_report_poison`. | `stream_consumer.py`, `test_stream_consumer.py` | T7 green |
| 4 | **Recorder seam and record-before-publish.** Add `FailureRecorder` and `FakeFailureRecorder`. Add `failures` with no default and `now` to `StreamConsumer`. Update `build()`, `make()` and `consumer.py` (registry, or `NoFailureRecorder` in stub mode). Write T8, T9, T10, T15, T16, see them red, then implement the record step in `_finish`. | `ports.py`, `stream_consumer.py`, `stub.py`, `consumer.py`; tests and `fakes.py` | Green. Over the 3-file limit, see P2 |
| 5 | **Hold on a failed record.** Write T11, T12 and T13, see them red, then add `record_pending` to the hold and the record step to `_retry_held`. | `stream_consumer.py`, `test_stream_consumer.py` | T11–T13 green |
| 5a | Mutations, no commit: (a) publish before record; (b) on a record error, publish anyway; (c) on a record error, leave the entry pending and read on (the rejected D1 option); (d) write the record again on every held retry; (e) skip the record for poison; (f) also record on `INDEXED`. | none | (a) fails T8, (b) T11, (c) T11, (d) T12, (e) T9, (f) T10 |

### Phase 3: Integration (depends on Phase 2)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 6 | **T6 (I):** real Redis, real Qdrant (throwaway), real `SqliteIndexRegistry` in a temp dir, and the real `IngestService` with `FakeBlobStore` and `FakeEmbedder` (P5). Send one file as `user` and as `eval`. | `test_redis_integration.py` | Two rows, points in both collections, two `INDEXED` events with the matching namespace |
| 7 | **T14 (I):** real registry as the recorder, with failures for attempts 2 and then 1, then a success. | `test_redis_integration.py` | Record keeps 2. Failure row still present after the success |

### Phase 4: Docs, acceptance, review, delivery (depends on Phase 3)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 8 | README: namespace routing, the failure record, and the hold on a failed record write (disk full: the consumer stops taking work until the write goes through). | `services/rag-service/README.md` | Read-through |
| 9 | `make test`, `make test-integration`, `make e2e`, `make e2e-faults`. | none | All green. e2e 13/13 |
| 10 | Review: one `phase-reviewer` round on the branch diff. Fix findings test-first. | fixes only | Review PASS |
| 11 | Delivery: local `--no-ff` merge into `rag_eval` after the owner confirms. Update the epic row, build notes and memory. | `.planning` (main checkout) | Owner's choice recorded |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|----------------|-------|-----|
| A | 3, and 1+2 | Different files. Kept sequential anyway with one developer, so commits stay green |
| B | 6, 7 | Same test file, independent tests |

| Sequential | Depends on | Why |
|------------|------------|-----|
| 2 | 1 | `wiring` must pass the new `indexes` argument |
| 4 | 3 | Same file, and T8 checks the namespace on the record |
| 5 | 4 | Extends the record step |
| 6, 7 | 5 | Need routing and the recorder |
| 8–11 | 6, 7 | Acceptance on the finished change |

**Epic-level parallelism:** feature 8 (`Retrieve`, `IndexStatus`) touches `server.py`, `grpc_server.py`, `query/service.py` and `wiring.query_service`. The only shared file is `wiring.py`, in a different function. It can run in its own worktree alongside this feature.

---

## Testing plan (traced to the spec)

| Layer | Tests | Spec item / edge case |
|-------|-------|------------------------|
| Data: registry as recorder (real SQLite) | T14 | req. 16; edge cases 3, 4 |
| Logic: ingest routing | T1–T4 | req. 1, 2, 4; edge cases 1, 2 |
| Wiring | T5, T15 | req. 3, 14; D2 |
| Transport: status echo | T7 | req. 5 |
| Transport: record order and hold | T8–T13, T16 | req. 7–13, 15; D1; edge cases 5, 6, 7 |
| Integration: real Redis, Qdrant, SQLite | T6, T14 | Section 10 row "Same bytes" |
| System | `make e2e`, `make e2e-faults` (stub consumer, D2) | Goal: user behaviour unchanged; edge case 10 |
| Not tested | Edge case 8 (DB locked by `reset_index`): the same path as T11, with a real busy timeout. Edge case 9: a fresh row is the correct result, and no code handles it specially | — |
| API / UI | Not applicable: no endpoint or screen changes | — |

---

## Defaults (open for veto)

| # | Default | Why |
|---|---------|-----|
| P1 | Branch from `rag_eval` `c55290d`; local `--no-ff` merge | Same as features 1–6 |
| P2 | Task 4 is one commit across `ports.py`, `stream_consumer.py`, `stub.py` and `consumer.py` | `failures` has no default (req. 7), so every constructor call breaks at once |
| P3 | No new test module. Tests go next to the code they cover | Matches the existing layout |
| P4 | The integration tests run against a throwaway Qdrant container with `QDRANT_URL` set, plus a temp `sqlite.dir` | They create and delete collections and rows |
| P5 | T6 uses `FakeBlobStore` and `FakeEmbedder`, not MinIO and Ollama | Routing is the subject. Ollama makes the test slow and machine-dependent |

## Risks

- **A stuck hold hides a real outage.** A disk that stays full keeps the consumer idle with only a warning every 30 tries. Mitigation: the log line names the entry and the exception type, and the README says what the hold means.
- **The 3-field hold breaks a publish-only path.** T12 and the existing held-publish tests cover both kinds of hold.
- **Two Qdrant clients by accident.** T5 asserts that both indexes share one client, if a shared client is part of the change.

## Gate 2 checklist

**Architecture**
- [x] Follows the existing patterns: ports and protocols, wiring as the only place that picks adapters, transport kept apart from ingest
- [x] Each layer calls only the layer below it. The consumer sees the port, not the adapter
- [x] Components are in the right directories

**Task breakdown**
- [x] All files to change are listed
- [x] No new files (stated)
- [x] Tasks are small. The exception, task 4, is explained (P2)
- [x] Dependencies between tasks are clear
- [x] Parallel and sequential tasks are marked

**Testing**
- [x] Data layer: T14 (real SQLite)
- [x] Logic: T1–T4, T7–T13
- [x] Integration: T6, T14, e2e
- [x] UI: not applicable
- [x] Spec edge cases covered or marked as not tested, with a reason

## Build notes

- 2026-12-17: Gate T approved by Ibrahim (T1–T16, A1–A5, P1–P5). Baseline 900 Python tests.
- Built sequentially (Agent Teams off). Tasks 4 and 5 landed in one commit. Merged `--no-ff` into `rag_eval` as b99e9d4.
- Final: `make test` 927 Python, 240 web; `make test-integration` 30 pass (throwaway Redis and Qdrant); `make e2e` and `make e2e-faults` exit 0.
- Mutations 2a and 5a all caught by the intended tests.
- Review round 1: PASS. Fixed README stale line, held-failure counter reset after record recovery, traceback on failed record, `assert` in `_record`, `is not None` in wiring, two extra tests.
- Not done (optional): one shared Qdrant client and registry across startup checks; a `run()`-level T13.
