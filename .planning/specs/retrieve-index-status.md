# Spec: `Retrieve` and `IndexStatus` handlers, `max_k`, `namespace` on `Ask*`

**Created**: 2026-12-17
**Status**: done (merge 071528c)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-recipe-contracts`, feature 8
**Source**: `docs/rag-eval-prd.md` rev 3.1: S18 (recipe side), S22, S23, S24, section 6.4, section 10 rows "`Retrieve` with `k > max_k`" and "Non-retryable failure" (recipe side); epic decisions 1–4 (Gate P)
**Size**: M (2–3 days)

---

## Problem

Feature 1 added `Retrieve` and `IndexStatus` to `rag.v1.RagEngineService`, but both return `UNIMPLEMENTED`, and `namespace` on `AskRequest` / `AskStreamRequest` is ignored. Analytics (slice 1b) cannot measure Recall@10, because `Ask` always uses `top_k = 5` and `min_score = 0.38` and always calls Groq when a hit passes. It also cannot tell whether an eval document is indexed, failed or still in flight, because only the consumer reads the registry: in compose, `rag-server` does not even mount the registry volume.

## Goal

- `Retrieve(query, k, namespace, min_score)` returns up to `k` hits, best first, from the namespace's collection, with exactly the given `k` and `min_score` and no LLM call.
- `IndexStatus(namespace, hashes)` returns the recipe's fingerprint and one `INDEXED`, `FAILED` or `NOT_INDEXED` entry per hash, read from the registry and the failure record in one snapshot.
- `Ask` and `AskStream` search the collection named by `namespace`; unspecified means `user`, so center's behaviour is unchanged.
- Every invalid request gets `INVALID_ARGUMENT` before any embedder, Qdrant or SQLite call.

## User stories

1. As the analytics service, I call `Retrieve(q, k=10, namespace=eval, min_score=0)` for every golden question and get the top 10 chunks with their scores, so I can compute Recall@10 without Groq costs or a hidden threshold.
2. As the analytics service, I call `IndexStatus(eval, hashes)` while waiting for the eval corpus, so I stop waiting as soon as every hash is `INDEXED`, and fail the run at once on a non-retryable `FAILED`.
3. As the analytics service, I call `IndexStatus(eval, [])` at the start of a run and on resume, and compare the fingerprint with the one stored in the run, so I never mix scores from two different indexes.
4. As center, I keep sending `AskStream` with `namespace=user` (feature 3), and users get the same answers as before.
5. As an operator, I see the server refuse to start when the registry is not migrated, instead of answering `NOT_INDEXED` for every document.

## Decisions

- **D1 (Ibrahim, 2026-12-17). The server reads the registry through a read-only connection.** Compose mounts `rag_db:/data` into `rag-server`, as for the consumer. The volume stays read-write, because a WAL reader needs the `-shm` file. The server opens the registry only with a `mode=ro` SQLite URI, so it can never create the file or write a row. This amends the feature 6 statement "the server cannot read the registry": the server still never creates collections (feature 6 D1 stands), it only reads rows.
- **D2 (Ibrahim, 2026-12-17). `[rag].max_k = 50`** in every committed config. Validation requires `>= 10` (PRD 6.4). It leaves room for Recall@k sweeps above 10 and still bounds the Qdrant result and response size.

## Requirements

### Must have

**Config**

1. New required key `[rag].max_k`, an integer `>= 10`; missing, smaller or boolean values fail config validation with a message naming `rag.max_k`. Set to 50 in `config.toml` and the four files in `deploy/`.
2. The Go config struct declares `max_k` so the shared file has no unknown key; Go does not validate or use it.
3. `max_k` is not a fingerprint input (S22): the default fingerprint stays `c988179ffe06`.

**Query service**

4. `QueryService` takes one `VectorIndex` per namespace (`Mapping[Namespace, VectorIndex]`). Wiring builds both from `collection_name(config.rag, namespace)`.
5. `QueryService.retrieve(query, *, k, namespace, min_score)` has no defaults. It validates the query (empty, longer than `max_query_chars`), `1 <= k <= max_k`, and `min_score` finite and `>= 0`; it searches the namespace's index with that `k` and `min_score` and no hash filter, and returns hits best first. It never calls the LLM.
6. `ask` and `ask_stream` take a `namespace` argument with no default, and keep `top_k`, `[rag].min_score`, `document_ids` and the Groq call exactly as today.
7. `evals/run_eval.py` passes `k=top_k`, `namespace=user` and `min_score=0`, so its behaviour is unchanged. Feature 9 moves it to `eval`.

**Index status**

8. A new read port `RegistryReader` with one method, `states(namespace, hashes) -> list[DocumentState]`, in request order, duplicates included. For each hash: a success row gives `INDEXED`; else a failure row gives `FAILED` with its `attempts`, `reason` and `retryable`; else `NOT_INDEXED`.
9. The SQLite adapter reads both tables for the whole request in one read transaction on one `mode=ro` connection, so "`INDEXED` wins" is decided on a single snapshot. It never creates the database file. Any `sqlite3.Error`, including a missing file, raises `DependencyUnavailable("registry", ...)`, and the message carries no hash values.
10. A new `IndexStatusService(reader, fingerprint, max_hashes)` in `rag/query/`: more than `max_document_ids` hashes raises `InvalidQuery`; an empty list returns the fingerprint and an empty list without calling the reader; `DependencyUnavailable` becomes `QueryUnavailable`.
11. The fingerprint is computed once at startup with `config_fingerprint(config.rag)`, the same value `log_fingerprint` logs.

**Transport**

12. `RagEngineServicer` gets the query service and the index status service. One helper maps the proto `Namespace` to the domain enum: `UNSPECIFIED` and `USER` give `user`, `EVAL` gives `eval`, any other number (proto3 enums are open) is `INVALID_ARGUMENT` naming the number.
13. `Retrieve` returns `RetrieveHit` with `rank` from 1, `text`, `doc_hash` and `score`. `IndexStatus` returns `fingerprint` and one `DocumentState` per hash; `attempts`, `reason` and `retryable` are set only for `FAILED`, and `reason` is the status-event string value (decision 2).
14. Status codes follow today's `_abort`: `InvalidQuery` → `INVALID_ARGUMENT`, `QueryUnavailable` → `UNAVAILABLE`, anything else → `INTERNAL` with a generic message.
15. The feature 1 test that asserts `UNIMPLEMENTED` for the two RPCs is deleted: this feature replaces the behaviour it pinned.

**Server startup and compose**

16. `rag.server` runs `check_registry` on the read-only registry after the collection check: not migrated exits 2 and names `make run_migrations`. The check does not create the file.
17. `docker-compose.yml` mounts `rag_db:/data` into `rag-server`; the e2e override keeps it (named volume per project).

### Nice to have

- None.

### Out of scope

- Writing failure records and routing ingest by namespace (feature 7).
- `ingest_file --namespace`, `reset_index --namespace`, moving `run_eval` to `eval`, slice 1a e2e (feature 9).
- A `document_ids` filter on `Retrieve`; the PRD contract has none.
- Latency in the response (PRD 6.4: analytics measures it).
- Hash format validation in `IndexStatus` (see A2).
- Center changes: feature 3 already sends `namespace=user`.

## Data model

No new tables or columns. The server reads `indexed_documents` and `ingest_failures` from feature 5's `<db_dir>/<prefix>-<fingerprint>.db`, read-only.

## API changes

No `.proto` change: feature 1 committed the contract (49af546). This feature implements it. Config change:

```toml
[rag]
# Upper bound for Retrieve's k (PRD 6.4). Must be >= 10. Not part of the fingerprint.
max_k=50
```

Example, against the dev stack:

```
grpcurl -plaintext -d '{"namespace":"NAMESPACE_EVAL"}' localhost:50051 rag.v1.RagEngineService/IndexStatus
{ "fingerprint": "c988179ffe06" }

grpcurl -plaintext -d '{"query":"…","k":10,"namespace":"NAMESPACE_EVAL"}' localhost:50051 rag.v1.RagEngineService/Retrieve
{ "hits": [ { "rank": 1, "text": "…", "docHash": "9f2c…", "score": 0.71 }, … ] }
```

## UI changes

None.

## Crash windows (PRD section 0, item 5)

This feature adds no write path. The server's only new state is a read-only SQLite connection per `IndexStatus` call.

| Event | State left | Repair |
|---|---|---|
| Server dies during `IndexStatus` | Nothing; the `ro` connection writes nothing | Caller retries on `UNAVAILABLE` |
| `make run_migrations` rebuilds the registry while the server reads | A read can wait on the busy timeout, then fail `UNAVAILABLE` | Caller retries; the migration is unaffected because WAL readers do not block writers |
| Registry file deleted while the server runs | Calls with hashes fail `UNAVAILABLE`; the probe still answers | Restore or re-migrate; restart fails at `check_registry` until then |

## Edge cases

1. **`k = 0`, negative `k`, `k = max_k + 1`.** `INVALID_ARGUMENT`. `k = max_k` succeeds (section 10 row).
2. **`min_score` negative, `NaN` or infinite.** `INVALID_ARGUMENT`. `min_score` above 1 is valid and returns no hits.
3. **Fewer than `k` points, or an empty eval collection.** Fewer hits, or none; not an error.
4. **Unknown namespace number (for example 7) from a newer client.** `INVALID_ARGUMENT` on all four RPCs; it is never treated as `user`.
5. **Hash indexed in `user`, asked in `eval`.** `NOT_INDEXED`: the registry key is `(hash, namespace)`.
6. **Success row and an older failure row for the same hash.** `INDEXED` (feature 5 keeps the failure row).
7. **Non-retryable failure (`CORRUPT_FILE`, `POISON_MESSAGE`).** `FAILED` with `retryable=false` (section 10 row, recipe side).
8. **Success written between the two table reads.** Not possible: one read transaction.
9. **Duplicate hashes, empty-string hash.** One entry each, in order; an empty or unknown hash is `NOT_INDEXED`.
10. **101 hashes.** `INVALID_ARGUMENT`, and the registry is not read. 100 succeeds.
11. **Registry not migrated at startup.** Exit 2. Locked beyond the busy timeout at runtime: `UNAVAILABLE`.
12. **Ollama or Qdrant down during `Retrieve`.** `UNAVAILABLE`, naming the service, no document text.
13. **Calls beyond `max_workers`.** `RESOURCE_EXHAUSTED` as today; analytics retries.

## Testing criteria (Gate T list: needs owner approval before test code)

Every test is seen failing before the code that makes it pass (PRD section 0, item 4). Tests marked **(I)** run against a real Qdrant in `make test-integration`, with a unique prefix per run, and delete what they create.

### Config

- **T1.** Python: `max_k = 10` and `50` load; missing, `9`, `0` and `true` are rejected with a message naming `rag.max_k`.
- **T2.** Every committed config loads in both readers with no unknown-key warning, and the default fingerprint is still `c988179ffe06`.

### Query service

- **T3.** `retrieve` passes the given `k` and `min_score` to the namespace's index, not `top_k` or `[rag].min_score`, and no hash filter.
- **T4.** `k = 0` and `k = max_k + 1` raise `InvalidQuery` with no embedder call; `k = max_k` succeeds (section 10 row).
- **T5.** `min_score` `-0.01`, `NaN` and `inf` raise `InvalidQuery`; `0` succeeds.
- **T6.** `retrieve` with hits makes zero LLM calls.
- **T7.** `ask` and `ask_stream` with `user` search only the user index, with `eval` only the eval index, and keep `top_k` and `[rag].min_score`.
- **T8.** An embedder or index outage in `retrieve` raises `QueryUnavailable`.

### Index status

- **T9.** Success row only → `INDEXED`; success and failure rows → `INDEXED`; failure only → `FAILED` with its `attempts`, `reason`, `retryable`; neither → `NOT_INDEXED`.
- **T10.** Order and duplicates are kept; a hash indexed only in `user` is `NOT_INDEXED` in `eval`.
- **T11.** 101 hashes → `InvalidQuery` with no reader call; 100 succeed.
- **T12.** Empty list → the fingerprint and no reader call.
- **T13.** Reader raises `DependencyUnavailable` → `QueryUnavailable`.

### SQLite reader (real temporary file)

- **T14.** Reads rows written by `SqliteIndexRegistry`, including a `POISON_MESSAGE` record with `retryable=false`.
- **T15.** Missing file → `DependencyUnavailable`, and no file is created.
- **T16.** One connection per `states` call, whatever the number of hashes.

### Transport (in-process gRPC)

- **T17.** `Retrieve` maps hits to `rank` 1..n, `text`, `doc_hash`, `score`, best first.
- **T18.** `IndexStatus` sets `attempts`, `reason`, `retryable` only for `FAILED`; `reason` is the string value.
- **T19.** Namespace number 7 → `INVALID_ARGUMENT` on `Ask`, `AskStream`, `Retrieve` and `IndexStatus`; `UNSPECIFIED` searches the user index.
- **T20.** Invalid → `INVALID_ARGUMENT`, unavailable → `UNAVAILABLE`, unexpected → `INTERNAL` with a generic message, for both new RPCs.
- **T21.** The existing `Ask` / `AskStream` tests pass with no namespace set and assert the user index was searched.

### Startup and callers

- **T22.** Server: registry not migrated → exit 2, names `make run_migrations`, no file created.
- **T23.** `run_eval` calls `retrieve` with `top_k`, `user` and `0`; `test_eval_run` passes unchanged.

### Integration

- **T24 (I).** Real Qdrant, fake embedder, in-process server: points in `eval` only; `Retrieve(k=10, eval, 0)` returns them ranked best first, and `Retrieve(…, user, …)` returns none of them.

### Build

- `make test`, `make test-integration`, `make e2e` and `make e2e-faults` green.
- By hand on the dev stack: the `IndexStatus` probe returns `c988179ffe06`, and an `Ask` from the web UI returns the same sources as before.

## Dependencies

- Feature 1 (proto and codegen, 49af546), feature 5 (registry and failure record, d4afef3), feature 6 (collections per namespace, c55290d).
- Not feature 7: the reader tests write failure rows directly. Until feature 7 lands, nothing in the running system writes them.
- Blocks feature 9.

## Agent defaults (open for veto)

- **A1.** The empty-hashes probe does not read the registry or Qdrant. Startup already checked both; the probe answers "reachable, and this is my index".
- **A2.** `IndexStatus` does not check the hash format. An unknown or malformed hash is `NOT_INDEXED`, which is the truth for it.
- **A3.** `InvalidQuery` and `QueryUnavailable` are reused for `IndexStatus` instead of new exception types, so `_abort` stays one mapping.
- **A4.** `retrieve`, `ask` and `ask_stream` take `namespace` with no default, following the registry's rule that a forgotten namespace must fail, not mean `user`.
- **A5.** Go declares `max_k` but does not validate it; Python is the only reader that uses it.

## To verify at build time

- A `mode=ro` connection reads a WAL database written by another process while the `-wal` file is non-empty, on the Docker volume.
- What `QdrantIndex.search` raises when the collection disappears at runtime; it must become `DependencyUnavailable` (`UNAVAILABLE`), not `INTERNAL`.
- The registry file appears in `rag-server` at `/data/rag/` (`[sqlite].dir` in `config.compose.toml` and `config.e2e.toml`), the same path the consumer uses.

---

## Gate 1 checklist

**Completeness**
- [x] Problem is clearly stated
- [x] Goal is specific and measurable
- [x] At least one user story (5)
- [x] Requirements split into must-have, nice-to-have (none) and out of scope
- [x] Out of scope section exists

**Data model**
- [x] No new tables; the read-only access to feature 5's tables is defined
- [x] Delete strategy: not applicable (no writes)

**API design**
- [x] RPCs follow the committed `rag.v1` contract (Gate P); request and response examples included
- [x] Field naming matches the proto convention (snake_case fields, JSON camelCase in grpcurl)

**Quality**
- [x] Edge cases listed (13)
- [x] Testing criteria for the happy path (T3, T9, T14, T17, T24)
- [x] Testing criteria for edge cases (T1, T4–T5, T10–T13, T15, T19–T22)
- [x] Dependencies listed
