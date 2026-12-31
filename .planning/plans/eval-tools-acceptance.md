# Plan: Tools `--namespace`, `run_eval` on `eval`, slice 1a acceptance

**Spec**: .planning/specs/eval-tools-acceptance.md
**Epic**: rag-eval-recipe-contracts (feature 9, last)
**Created**: 2026-12-17
**Status**: done (merge 368700f)
**Size**: M

---

## Setup and conventions

- **Stack:** Python (`services/rag-service` tools and tests, `evals/run_eval.py`), the Go compose e2e (`services/center/e2e`, `scripts/e2e.sh`), `Makefile`, README. No `.proto`, event schema, SQLite schema, center production code or UI change.
- **Branch:** `feature/eval-tools-acceptance` in worktree `.worktrees/eval-tools-acceptance`, from `rag_eval` `071528c`. Merge back into `rag_eval` with `--no-ff`.
- **`.planning`:** edit specs and plans through the main checkout only. Never `git add .planning` from the worktree.
- **Gate T comes first** (task 0): Ibrahim approves the test list below and P1–P6 before any test code.
- **Red first.** See each new test fail for the expected reason. A missing import is not a valid red.
- **Every commit is green** on the suites it touches. Chain test and commit with `&&`.
- **Python edits:** BSD `sed -i` needs `''`; use the Edit tool or python for multi-line edits. Run Python with `PYTHONDONTWRITEBYTECODE=1`.
- **zsh:** do not rely on `$DC` word-splitting; use a shell function or the array form already in `scripts/e2e.sh`.
- **Live data:** integration tests run against a throwaway `qdrant/qdrant:v1.19.0` and a throwaway Redis (or the dev ones with unique names, never touching existing keys/collections) and the throwaway MinIO from `scripts/with-throwaway-minio.sh`. Do not run the dev stack from the branch.

## Plan decisions

- **P1. The integration test builds its world through the migration code**, not by hand: `migration.qdrant_collection_v1.ensure_collections` for both collections and the `hash` payload index, and the SQLite registry migration (`sqlite_registry_v2`) on a temp `[sqlite].dir`. That way the test sees exactly what `make run_migrations` produces (spec req. 17).
- **P2. Test config comes from `rag_config` plus `dataclasses.replace`:** unique `collection_prefix` (`it-<uuid8>`), unique `redis.stream` / `redis.status_stream`, `sqlite.dir = tmp_path`, `embedding_dim = FakeEmbedder`'s dim, Redis/MinIO/Qdrant URLs from the env. The fingerprint changes because of the dim override; that is fine, the test reads it from `config_fingerprint`.
- **P3. The consumer runs in-process:** `StreamConsumer` built as in `rag.consumer.main` (real `StatusPublisher`, `Watchdog`, `failures=registry`) with `IngestService(registry, MinioBlobStore, FakeEmbedder, indexes per namespace)`, started on a daemon thread and `stop()`ped in teardown. No Ollama.
- **P4. gRPC side reuses the feature 8 pattern** from `test_retrieve_integration.py`: in-process `serve(...)` with `QueryService(FakeEmbedder, indexes, FakeLLM)` and `IndexStatusService(SqliteRegistryReader, fingerprint, max_document_ids)` on port 0.
- **P5. The Go scenario lives in a new file `services/center/e2e/eval_test.go`** and is registered as `t.Run("eval_namespace", testEvalNamespace)` in `TestPhase0`. It writes eval ingest events straight to `ingestStream` with a new helper `addIngestEntry`; it does not call the Python tool (the e2e image is Go only).
- **P6. `--wait` matching is one pure function** `_matches(payload, digest, namespace) -> bool` in `ingest_file.py`: `hash == digest` and `payload.get("namespace", "user") == namespace.value`. Unit-tested directly and through `_wait`.

## Architecture

No new layers. The tools stay thin CLIs over the existing ports and wiring.

```
ingest_file.run(path, config, minio, redis, wait, namespace)
   └─ event {"…", "namespace": ns}  ──XADD──►  ingest stream ──► StreamConsumer ──► IngestService[ns]
   └─ _wait: XREAD status stream, _matches(hash, ns)  ◄────────── status event {"namespace": ns}

reset_index.run(index[ns], registry, collection(ns), ns, yes)
   └─ registry.clear(ns)   (indexed_documents + ingest_failures)
   └─ index.clear()        (only ns's collection)

run_eval: check top_k <= max_k → check_registry → check_collection(eval) → ingest_file.run(ns=eval) → retrieve(ns=eval)
```

### Components

| Component | Type | Purpose |
|-----------|------|---------|
| `ingest_file.run(..., namespace)` | Tool function | Writes `namespace` into the event; no default (spec req. 1–2) |
| `ingest_file._matches` | Pure function | Hash + namespace match, missing namespace = `user` (req. 3, P6) |
| `ingest_file.main --namespace` | CLI | `{user,eval}`, default `user` (req. 1) |
| `reset_index.run(..., namespace)` | Tool function | Clears one namespace's rows, failures and collection (req. 7, 10) |
| `reset_index.main --namespace` | CLI | Required `{user,eval}` (req. 6) |
| `run_eval.check_k` (name for plan) | Harness guard | `top_k <= max_k` else exit 2 (req. 13, D2) |
| `run_eval.ingest_corpus` / `evaluate` | Harness | Use `Namespace.EVAL` (req. 11–12) |
| `test_eval_namespace_integration.py` | Integration test | Recipe-side acceptance (req. 16–18) |
| `testEvalNamespace` + `addIngestEntry` | Go e2e | Center-side acceptance (req. 19–21) |

### New files

| File | Location | Purpose |
|------|----------|---------|
| `test_eval_namespace_integration.py` | `services/rag-service/tests/` | Recipe-side acceptance (T-I1..I6) |
| `eval_test.go` | `services/center/e2e/` | `eval_namespace` scenario (T-E1..E3) |

### Files to change

| File | What changes | Why |
|------|-------------|-----|
| `services/rag-service/src/rag/tools/ingest_file.py` | `namespace` arg + flag, event field, `_matches`, timeout message names namespace | req. 1–5 |
| `services/rag-service/tests/test_ingest_file.py` | New tests; `run()` helper passes `namespace` | req. 1–5, edges 1, 2, 9 |
| `services/rag-service/src/rag/tools/reset_index.py` | Required `--namespace`, `run()` takes it, messages, docstring | req. 6–10 |
| `services/rag-service/tests/test_reset_index.py` | New tests; existing `t21` test reworked to both namespaces | req. 6–10, edges 3, 4, 9 |
| `evals/run_eval.py` | `EVAL` namespace, `top_k <= max_k` guard, docstring | req. 11–15, D2 |
| `services/rag-service/tests/test_eval_run.py` | `t22` / `t23` tests move to `eval`; new guard test | req. 11–13, edges 5, 8 |
| `services/center/e2e/helpers_test.go` | `statusEvent.Namespace`, `addIngestEntry`, `docExists` helper | req. 21, P5 |
| `services/center/e2e/e2e_test.go` | Register `eval_namespace` in `TestPhase0` | req. 19 |
| `scripts/e2e.sh` | `"indexed eval_namespace"` in `SCENARIOS` | req. 19 |
| `Makefile` | `reset_index` / `eval` comments show `--namespace` and `eval` | req. 9 |
| `services/rag-service/README.md` | `--namespace` on both tools; D3 note | req. 22 |
| `.planning/epics/rag-eval-recipe-contracts.md` | Feature 9 done, next step = slice 1b (main checkout, after merge) | req. 23 |

## Test list (Gate T)

| Id | Test | File | Spec |
|----|------|------|------|
| T1 | Event carries `namespace` for `user` and `eval` and passes `IngestEvent.parse` | `test_ingest_file.py` | req. 1–2 |
| T2 | CLI: no flag → `user`; `--namespace eval` → `eval`; `--namespace all` → exit 2, no upload, no XADD | `test_ingest_file.py` | req. 1, edge 9 |
| T3 | `_matches`: same hash other namespace → False; missing namespace matches only `user` | `test_ingest_file.py` | req. 3, edge 2 |
| T4 | `--wait eval`: a `user` status for the same hash arrives first, is skipped (not printed), the `eval` one returns 0 | `test_ingest_file.py` | edge 1 |
| T5 | Timeout message names the namespace; exit 3 | `test_ingest_file.py` | nice-to-have |
| T6 | `reset_index` with no `--namespace` and with `--namespace Eval`: exit 2, zero registry/index calls | `test_reset_index.py` | req. 6, edges 3, 9 |
| T7 | `--namespace eval --yes`: `clear(EVAL)` only, eval index cleared, user index and user rows untouched | `test_reset_index.py` | req. 7, edge 4 |
| T8 | Messages name the namespace and the collection, dry run and `--yes` | `test_reset_index.py` | req. 8 |
| T9 | Real `SqliteIndexRegistry`: after reset of `eval`, `eval` success and failure rows gone, `user` rows and failure kept | `test_reset_index.py` | req. 10 |
| T10 | `ingest_corpus` checks the `eval` collection, calls `exists(…, EVAL)` and `ingest_file.run(…, namespace=EVAL)` | `test_eval_run.py` | req. 11 |
| T11 | `evaluate` retrieves with `k=top_k`, `namespace=EVAL`, `min_score=0` | `test_eval_run.py` | req. 12 |
| T12 | Missing `eval` collection → exit 2, nothing published | `test_eval_run.py` | edge 5 |
| T13 | `top_k > max_k` → exit 2 naming both keys, before any registry or MinIO call | `test_eval_run.py` | req. 13, edge 8 |
| T-I1 | Ingest as `eval` with `--wait` → 0, status event `namespace=eval` | integration | 18.1 |
| T-I2 | `IndexStatus(eval)` `INDEXED`, `IndexStatus(user)` `NOT_INDEXED` | integration | 18.2 |
| T-I3 | `Retrieve(k=10, eval, min_score=0)` returns the hash; `Retrieve(user)` does not | integration | 18.3 |
| T-I4 | Same file as `user` → 0, not short-circuited | integration | 18.4, edge 6 |
| T-I5 | Both `INDEXED`, both collections hold points for the hash, two registry rows | integration | 18.5 |
| T-I6 | `reset_index.run` for `eval` → eval empty, `NOT_INDEXED`; `user` row, points, `Retrieve(user)` hit unchanged | integration | 18.6, edge 4 |
| T-E1 | User upload `INDEXED`; eval ingest of the same hash → stub publishes eval `INDEXED`; doc, outbox=1, `updated_at` unchanged | `eval_test.go` | 20.1–20.5 |
| T-E2 | Eval ingest for an unknown hash → no `document_store` / `upload_intent` row | `eval_test.go` | 20.3, edge 7 |
| T-E3 | Full `make e2e` green (existing scenarios unchanged) | — | goal, PRD accept |

Mutation checks (one each, restore from `/tmp` copy): drop the namespace check in `_matches` → T3/T4 red; `reset_index` clears `Namespace.USER` hard-coded → T7/T9 red; `run_eval` back to `USER` → T10/T11 red.

## Tasks

### Phase 0: Gate T

| # | Task | Files |
|---|------|-------|
| 0 | Ibrahim approves the test list, P1–P6, D2, D3 (approved 2026-12-17) | — |

### Phase 1: Tools (parallel, after 0)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 1 | `ingest_file`: `namespace` arg (no default) + `--namespace` flag + event field. Update the test `run()` helper | `ingest_file.py`, `test_ingest_file.py` | T1, T2 |
| 2 | `ingest_file`: `_matches` and `_wait` filter by namespace; timeout message | `ingest_file.py`, `test_ingest_file.py` | T3, T4, T5 |
| 3 | `reset_index`: required `--namespace`, `run()` takes it, messages, docstring; `Makefile` comment | `reset_index.py`, `test_reset_index.py`, `Makefile` | T6–T9 |

### Phase 2: Harness (after 1)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 4 | `run_eval` on `eval`, `top_k <= max_k` guard, docstring; `Makefile` `eval` comment | `evals/run_eval.py`, `test_eval_run.py`, `Makefile` | T10–T13 |

### Phase 3: Acceptance (6 after 1–3; 5a/5b independent of Python)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 5a | Go helpers (`statusEvent.Namespace`, `addIngestEntry`, `docExists`) + `testEvalNamespace` | `helpers_test.go`, `eval_test.go` | T-E1, T-E2 (compile with `go vet -tags e2e`) |
| 5b | Register `eval_namespace` in `TestPhase0` and `SCENARIOS`; run `scripts/e2e.sh eval_namespace` | `e2e_test.go`, `scripts/e2e.sh` | T-E1, T-E2 |
| 6 | Recipe-side integration test | `test_eval_namespace_integration.py` | T-I1..I6 |

### Phase 4: Docs and verification (after all)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 7 | README: `--namespace` on both tools, D3 note | `services/rag-service/README.md` | — |
| 8 | Full run: `make test`, `make test-integration` (throwaway Qdrant/MinIO), `make e2e`; mutation checks | — | T-E3 |
| 9 | Merge into `rag_eval`; mark feature 9 done in the epic (main checkout); update memory | epic file | — |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---------------|-------|-----|
| A | 1, 3, 5a | Different files; 5a is Go-only |
| B | 2 after 1; 5b after 5a | Same files / needs the scenario |

| Sequential | Depends on | Why |
|-----------|-----------|-----|
| 4 | 1 | Calls `ingest_file.run(…, namespace=…)` |
| 6 | 1, 2, 3 | Uses both tools end to end |
| 7 | 1, 3 | Documents the final flags |
| 8 | 1–7 | Whole-suite verification |
| 9 | 8 | Merge only when green |

## Risks

- **`make e2e` runtime grows** by one scenario (~1 consumer re-create). Acceptable; it runs in stub `indexed` mode, which the stack may already be in, so the re-create is cheap.
- **Integration flake on `--wait`:** the consumer thread must be reading before the XADD. Mitigation: `ensure_group()` before starting the thread, and a generous `wait` (job timeout from `config.e2e`-like short timings).
- **Existing callers of `reset_index` without `--namespace` break** (intended, decision 15). Only the `Makefile` and README call it; both updated in tasks 3 and 7.
- **Stale eval corpus in `user`** (D3): documented, not fixed.
