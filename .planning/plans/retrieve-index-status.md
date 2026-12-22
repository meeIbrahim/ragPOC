# Plan: `Retrieve` and `IndexStatus` handlers, `max_k`, `namespace` on `Ask*`

**Spec**: .planning/specs/retrieve-index-status.md
**Epic**: rag-eval-recipe-contracts (feature 8)
**Created**: 2026-12-17
**Status**: done (merged 071528c)
**Size**: M

---

## Setup and conventions

- **Stack:** Python (`services/rag-service`, `evals/run_eval.py`), the Go config struct in `services/center`, and `docker-compose.yml`. No `.proto`, event schema, SQLite schema or UI change.
- **Branch:** `feature/eval-retrieve-index-status` in worktree `.worktrees/eval-retrieve-index-status`, from `rag_eval` `c55290d`. Merge back into `rag_eval`.
- **Feature 7 is not a prerequisite.** Tests write failure rows directly through `SqliteIndexRegistry.record_failure` or the fake.
- **`.planning`:** edit specs and plans through the main checkout only. Never `git add .planning` from the worktree.
- **Gate T comes first.** No test code until Ibrahim approves the spec's T1–T24 and A1–A5 and this plan's P1–P7 (task 0).
- **Red first.** See each new test fail for the expected reason. A missing import is not a valid red.
- **Every commit is green** on the suites it touches. Chain test and commit with `&&`.
- **Mutation hygiene:** copy a file to `/tmp` before mutating it and restore from the copy. Run Python with `PYTHONDONTWRITEBYTECODE=1`.
- **Live data:** run the integration tests against a throwaway `qdrant/qdrant:v1.19.0` container with `QDRANT_URL` set (P6). Do not run the dev stack from the branch.

## Architecture

Layering stays as today: transport (proto ↔ domain) → services (`QueryService`, new `IndexStatusService`, no gRPC types) → ports → adapters.

```
RagEngineServicer ──► QueryService ──► Embedder, VectorIndex[user], VectorIndex[eval], LLM
        │
        └──────────► IndexStatusService(fingerprint, max_hashes) ──► RegistryReader
                                                                       └─ SqliteRegistryReader (mode=ro)
```

### Components

| Component | Type | Purpose |
|-----------|------|---------|
| `RagConfig.max_k` | Config | Required int `>= 10`; not a fingerprint input (req. 1–3) |
| `QueryService(embedder, indexes, llm, settings)` | Service | One `VectorIndex` per `Namespace` (req. 4) |
| `QueryService.retrieve(query, *, k, namespace, min_score)` | Service method | Explicit `k` and `min_score`, validation, no LLM (req. 5) |
| `QueryService.ask / ask_stream(query, document_ids, namespace)` | Service method | Namespace with no default; otherwise unchanged (req. 6) |
| `DocumentStatus`, `DocumentState` | Domain types in `ports.py` | `INDEXED`, `FAILED`, `NOT_INDEXED`; failure fields optional (req. 8) |
| `RegistryReader` | Port | `states(namespace, hashes) -> list[DocumentState]` (req. 8) |
| `SqliteRegistryReader` | Adapter | One `mode=ro` connection and one read transaction per call; also `path` and `is_migrated` for `check_registry` (req. 9, 16) |
| `IndexStatusService` | Service | Cap, probe, error mapping (req. 10, 11) |
| `_namespace(value, context)` | Transport helper | Proto enum → `Namespace`; unknown number → `INVALID_ARGUMENT` (req. 12) |
| `RagEngineServicer.Retrieve / IndexStatus` | Transport | Proto mapping only (req. 13, 14) |
| `wiring.registry_reader`, `wiring.index_status_service` | Wiring | Built once at startup with `config_fingerprint` (req. 11) |

### New files

| File | Location | Purpose |
|------|----------|---------|
| `index_status.py` | `services/rag-service/src/rag/query/` | `IndexStatusService` |
| `test_index_status.py` | `services/rag-service/tests/` | T9–T13 (service) and T14–T16 (SQLite reader) |
| `test_retrieve_integration.py` | `services/rag-service/tests/` | T24 (I) |

### Files to change

| File | What changes | Why |
|------|--------------|-----|
| `config.toml`, `deploy/config.{compose,e2e,faults,faults-blackhole}.toml` | `max_k=50` with a comment | req. 1, D2 |
| `src/rag/core/config_reader.py` | `max_k` field, known key, `integer(..., 10)` | req. 1 |
| `services/center/internal/config/config.go` | `MaxK int \`toml:"max_k"\``, not validated | req. 2, A5 |
| `src/rag/query/service.py` | Per-namespace indexes, new `retrieve`, `namespace` on `ask*`, `max_k` in `QuerySettings` | req. 4–6 |
| `src/rag/ports.py` | `DocumentStatus`, `DocumentState`, `RegistryReader` | req. 8 |
| `src/rag/adapters/sqlite_index_registry.py` | `SqliteRegistryReader` (separate class, P5) | req. 9 |
| `src/rag/transport/grpc_server.py` | `_namespace`, `Retrieve`, `IndexStatus`, servicer and `serve` take both services | req. 12–14 |
| `src/rag/core/wiring.py` | Both indexes for the query service; reader and index status service | req. 4, 11 |
| `src/rag/server.py` | `check_registry` on the reader; passes the index status service to `serve` | req. 16 |
| `evals/run_eval.py` | `retrieve(q, k=top_k, namespace=USER, min_score=0.0)` | req. 7 |
| `docker-compose.yml` | `rag_db:/data` on `rag-server` | req. 17, D1 |
| `tests/fakes.py` | `FakeRegistryReader` (recording, optional failure) | T9–T13 |
| `tests/test_query_service.py`, `test_grpc_server.py`, `test_startup.py`, `test_server_entrypoint.py`, `test_config_reader.py`, `test_eval_run.py`, Go `config_test.go` | New constructor and signatures; feature 1's `UNIMPLEMENTED` test removed | T1–T8, T17–T23; req. 15 |
| `services/rag-service/README.md` | `grpcurl` for both RPCs, their status codes, `max_k`, `namespace` | Docs |
| `docs/architecture.md` | `rag-server` reads the registry read-only (D1) | Docs |

### Resolved at plan time

- **Spec "to verify" 2:** `QdrantIndex._guard` maps every `ApiException`, including the 404 for a missing collection, to `DependencyUnavailable`, so `Retrieve` on a vanished collection is `UNAVAILABLE`. T8 covers the mapping through the fake; no adapter change.
- `FakeIndex.search` already honours `top_k` and `min_score`, so T3–T5 need no fake change.

---

## Tasks

### Phase 0: Gate and baseline

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 0 | **Stop: Gate T.** Ibrahim approves spec T1–T24, A1–A5 and plan P1–P7. | none | Approval recorded in the build notes |
| 0a | Create the worktree and branch. Run `make test`. No commit. | none | Green; record the Python test count (900 expected) |

### Phase 1: Config (depends on Phase 0)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 1 | **`max_k` everywhere.** Write T1 and the T2 cases, then add the key to both readers and the five config files. | `config_reader.py`, `config.go`, five `.toml`; config tests | T1, T2 green; fingerprint still `c988179ffe06`. Over the 3-file limit, see P3 |

### Phase 2: Query service (depends on Phase 1)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 2 | **Per-namespace indexes.** `QueryService` takes `indexes`; `ask` and `ask_stream` take `namespace`; wiring builds both; the servicer passes `Namespace.USER` for now. Write T7. Red: the eval case searches the user index. | `service.py`, `wiring.py`, `grpc_server.py`; `test_query_service.py`, `test_grpc_server.py`, `test_startup.py` | T7 green; existing suite green. Over the limit, see P2 |
| 3 | **`retrieve` with explicit `k`.** New signature and validation, `max_k` in `QuerySettings`, `run_eval` call site. Write T3–T6, T8, T23. | `service.py`, `wiring.py`, `run_eval.py`; their tests | Green |
| 3a | Mutations, no commit: (a) `k > max_k` → `k >= max_k`; (b) `min_score` falls back to `[rag].min_score`; (c) drop the `NaN` check; (d) `retrieve` passes `top_k`; (e) `ask` ignores `namespace`. | none | (a) T4, (b) T3, (c) T5, (d) T3, (e) T7 |

### Phase 3: Index status (parallel with Phase 2 after Phase 1)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 4 | **Types, port and service.** `DocumentStatus`, `DocumentState`, `RegistryReader`, `IndexStatusService`, `FakeRegistryReader`. Write T9–T13 against the fake. | `ports.py`, `index_status.py`, `fakes.py`; `test_index_status.py` | Green |
| 5 | **Probe first, no commit:** a script in `/tmp` writes a WAL database with one connection held open (non-empty `-wal`), then reads it through `mode=ro` from a second process. Records the result in the build notes. | none | Reads the uncheckpointed row. If not, stop and bring options to the owner |
| 5a | **`SqliteRegistryReader`.** Two `SELECT … WHERE namespace = ? AND hash IN (…)` inside one `BEGIN` on one `mode=ro` connection, `busy_timeout` set, no `journal_mode` pragma; `sqlite3.Error` → `DependencyUnavailable("registry", type name)`. Write T14–T16. | `sqlite_index_registry.py`; `test_index_status.py` | Green; T15 sees no file created |
| 5b | Mutations, no commit: (a) failure checked before success; (b) one connection per hash; (c) the probe calls the reader; (d) the cap check after the read; (e) the default `SQLiteManager` connection instead of `mode=ro`. | none | (a) T9, (b) T16, (c) T12, (d) T11, (e) T15 |

### Phase 4: Transport (depends on Phases 2 and 3)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 6 | **`_namespace` and `Retrieve`.** `Ask` and `AskStream` use `_namespace`. Write T17, T19 (three RPCs), T20 (`Retrieve`), T21. Remove the `Retrieve` case of feature 1's `UNIMPLEMENTED` test. | `grpc_server.py`; `test_grpc_server.py` | Green |
| 7 | **`IndexStatus`.** Servicer and `serve` take the index status service. Write T18 and the `IndexStatus` parts of T19, T20. Delete the rest of the `UNIMPLEMENTED` test (req. 15). | `grpc_server.py`, `server.py`, `wiring.py`; `test_grpc_server.py` | Green |
| 7a | Mutations, no commit: (a) unknown namespace → `USER`; (b) `rank` from 0; (c) failure fields set for `INDEXED`; (d) `reason` as the enum name of a different type. | none | (a) T19, (b) T17, (c), (d) T18 |

### Phase 5: Server startup, compose, integration (depends on Phase 4)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 8 | **Server registry check.** `check_registry(wiring.registry_reader(config))` after `check_collections`; fingerprint from `config_fingerprint`. Write T22 and "probe fingerprint equals the logged one". | `server.py`, `wiring.py`; `test_server_entrypoint.py` | Green; no file created on the failing path |
| 9 | **Compose mount.** `rag_db:/data` on `rag-server`. Check `docker compose -f docker-compose.yml -f docker-compose.e2e.yml config` and the faults file show the mount. | `docker-compose.yml` | Mount present in all three renders |
| 10 | **T24 (I).** Real Qdrant on a unique prefix, fake embedder, in-process server; deletes what it creates. | `test_retrieve_integration.py` | Green against the throwaway container |

### Phase 6: Documentation (depends on Phase 5)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 11 | README: `grpcurl` for `Retrieve` and `IndexStatus`, their status codes, `max_k`, `namespace` on `Ask*`. Architecture: the server reads the registry read-only and still never creates collections. | `services/rag-service/README.md`, `docs/architecture.md` | Every `grpcurl` line run against the e2e stack in task 12 |

### Phase 7: Acceptance, review, delivery (depends on Phase 6)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 12 | `make test`, `make test-integration` (P6), `make e2e`, `make e2e-faults`. During `make e2e`, run the README's `IndexStatus` probe against `rag-server`. | none | All green; probe returns the e2e config's fingerprint |
| 13 | Review: one `phase-reviewer` round on the branch diff. Fix findings test-first. | fixes only | Review PASS |
| 14 | Delivery: local `--no-ff` merge into `rag_eval` after the owner confirms. Update the epic row, build notes and memory. | `.planning` (main checkout) | Owner's choice recorded |

The dev-stack check from the spec (probe returns `c988179ffe06`, web UI `Ask` unchanged) is an owner step after the merge, because the dev `rag-server` container must be recreated with the new mount.

### Parallel vs sequential

| Parallel group | Tasks | Why |
|----------------|-------|-----|
| A | 2–3a and 4–5b | Phase 2 touches `service.py`, Phase 3 touches `ports.py`, `index_status.py`, the SQLite adapter; no shared files |

| Sequential | Depends on | Why |
|------------|------------|-----|
| 2 | 1 | `QuerySettings` gets `max_k` from config in task 3; task 2 needs the config suite green first |
| 3 | 2 | Same file and constructor |
| 5a | 5 | The probe decides whether `mode=ro` is viable |
| 6 | 3 | Calls the new `retrieve` |
| 7 | 4, 5a, 6 | Needs the service, the reader and the same servicer file |
| 8 | 7 | `serve` signature |
| 9, 10 | 8 | Stack and server wiring finished |
| 11 | 10 | Describes the finished behaviour |
| 12–14 | 11 | Acceptance on the finished change |

**Epic-level parallelism:** feature 7 touches the consumer, ingest service and `wiring.ingest_service`. Only `wiring.py` overlaps (different functions). If both run at once, merge whichever finishes second onto the first.

---

## Testing plan (traced to the spec)

| Layer | Tests | Spec item / edge case |
|-------|-------|------------------------|
| Config | T1, T2 | req. 1–3 |
| Data: SQLite reader, real file | T14–T16 | req. 9; edge cases 6–8, 11 |
| Logic: query service | T3–T8 | req. 4–6; edge cases 1–3, 12; section 10 row "`k > max_k`" |
| Logic: index status service | T9–T13 | req. 8, 10; edge cases 5, 6, 9, 10; section 10 row "Non-retryable failure" via T14 |
| API: in-process gRPC | T17–T21 | req. 12–15; edge case 4 |
| Entry point and callers | T22, T23 | req. 7, 16; edge case 11 |
| Integration: real Qdrant | T24 | Goal 1; namespace isolation |
| System | `make e2e`, `make e2e-faults`, task 12 probe | req. 17; goal "center behaviour unchanged" |
| Not tested | Edge case 13 (`RESOURCE_EXHAUSTED`) | Unchanged; covered by the existing `test_calls_beyond_max_workers_are_rejected_not_queued` |
| UI | Not applicable | — |

T7 (unspecified namespace still searches `user`) and T23 (`run_eval` unchanged) pin behaviour that must not move, so their red comes from mutations 3a(e) and a changed call site, not from new code.

---

## Defaults (open for veto)

| # | Default | Why |
|---|---------|-----|
| P1 | Branch from `rag_eval`; local `--no-ff` merge | Same as features 1–6 |
| P2 | Task 2 is one commit over six files | `QueryService`'s constructor and `ask*` signature change break every caller at once |
| P3 | Task 1 is one commit across Go, Python and five config files | A key added to one reader only makes the other warn on every committed config |
| P4 | `DocumentStatus` and `DocumentState` are domain types in `ports.py`; only the transport touches `rag_pb2` | `QueryService` "knows nothing about gRPC"; the new service follows it |
| P5 | `SqliteRegistryReader` is a separate class, not a flag on `SqliteIndexRegistry` | The server's object then has no write method at all, which backs D1 in the type, not only in the URI |
| P6 | Integration tests run against a throwaway container with `QDRANT_URL` set | Same as feature 6 |
| P7 | `docs/architecture.d2` and its PDF are not updated | They are untracked files in your checkout (same as features 5 and 6) |

## Risks

- **`mode=ro` cannot read a live WAL database on the Docker volume.** Task 5 probes it before any adapter code. Fallback (owner decides): a normal connection with `PRAGMA query_only=ON`, which still blocks writes but can create the `-shm` file.
- **Registry read latency.** `IndexStatus` opens one connection per call; analytics polls it while waiting. At 100 hashes, two indexed `IN` queries stay well under the gRPC deadline; task 12 confirms on the e2e stack.
- **Server and consumer disagree on the registry path.** Both use `wiring` and `[sqlite].dir` (`/data/rag` in compose). Task 9 checks the mount; task 12's probe with a hash proves the server sees the consumer's rows.
- **Feature 7 merge conflict in `wiring.py`.** Small, different functions; see epic-level parallelism.

## Gate 2 checklist

**Architecture**
- [x] Follows existing patterns: ports and adapters, services without gRPC types, `_abort` mapping, `wiring`, `startup` checks
- [x] Each layer calls only the layer below it
- [x] Files sit in existing directories

**Task breakdown**
- [x] All files to change are listed
- [x] All new files are listed with locations (3)
- [x] Tasks are small; the two over-limit tasks are flagged (P2, P3)
- [x] Dependencies are clear
- [x] Parallel vs sequential is marked

**Testing**
- [x] Data layer tests planned (T14–T16)
- [x] Logic tests planned (T3–T13)
- [x] API and integration tests planned (T17–T24, `make e2e`)
- [x] UI: not applicable
- [x] Spec edge cases 1–13 are mapped; the one not newly tested has a reason

## Build notes

- 2026-12-17: Gate T approved by Ibrahim (spec T1–T24, A1–A5, plan P1–P7), unchanged. Worktree `.worktrees/eval-retrieve-index-status` from `rag_eval` b99e9d4.
- 2026-12-17 task 5 probe: a `mode=ro` connection in a second process reads rows that sit only in a non-empty `-wal` while the writer connection is open (`/tmp/ragpoc_p5_probe/probe.py`). On a cleanly closed database it also works, and it creates `-shm` and `-wal` beside it, which is why the volume stays read-write (D1). No fallback needed.
- Built in worktree `.worktrees/eval-retrieve-index-status`, branch `feature/eval-retrieve-index-status` from `rag_eval` b99e9d4. Commits: 6b9c8c7 max_k; a75176d per-namespace query service and retrieve; 7d7f703 IndexStatusService and SqliteRegistryReader; 5b797a4 handlers and startup check; 676dcb5 compose mount; the T24 test commit; the docs commit.
- Baseline `make test` had 929 Python tests (plan said about 900). After: 992 Python (+4 integration, deselected), Go and web suites green, `make test` exit 0.
- Mutations 3a (a-e), 5b (a, c, d, e) and 7a (a, b, c) were all killed. 5b(b) is not a separate mutation: T16 counts connections. 7a(d) is an equivalent mutant (`Reason` names equal values). 7a(c) was a survivor until a test sent a leaky INDEXED state.
- Deviation from the plan: `run_eval` passes `k=config.rag.top_k` (the plan text said `top_k`, which is not in scope there). Spec "to verify" 2 resolved by T24: a vanished collection gives `UNAVAILABLE`.
- Acceptance: `make e2e` 13/13, `make e2e-faults` 5/5, Qdrant integration tests 13 passed against a throwaway `qdrant/qdrant:v1.19.0` (Redis and MinIO integration tests skipped: not touched by this feature).
- Live probe on the e2e stack (dummy `GROQ_API_KEY`, no Groq call): `IndexStatus(eval, [])` returned `c988179ffe06`; rows written by the consumer container (an INDEXED row and a non-retryable POISON_MESSAGE record) were read back correctly by the server; `user` namespace gave NOT_INDEXED; `k=51` gave INVALID_ARGUMENT; `Retrieve` on both empty collections returned 0 hits. Stack removed with `down -v`.
- 2026-12-17: review round 1 PASS (0 HIGH); LOW fixes in a60ecaa (blank line, import order, unknown `reason` in the file maps to UNAVAILABLE). Not fixed: nothing enforces `top_k <= max_k`, so `run_eval` would fail with `InvalidQuery` if top_k > max_k. Merged locally `--no-ff` into `rag_eval` as 071528c on the owner's go. Worktree and branch kept. Owner step left: recreate the dev `rag-server` container for the new mount, then check the IndexStatus probe and web UI Ask.
