# Design change, 2026-12-16: service registry, per-service indexing, eval namespace

Decided by Ibrahim in chat on 2026-12-16. Fold into the live design doc (`03 Design and learning summary`); until then, this record wins where they differ. Full detail is in PRD rev 3 (`docs/rag-eval-prd.md`); rev 2 is kept at `docs/rag-eval-prd-rev2.md`.

**Amended later on 2026-12-16 (PRD rev 3).** A review of rev 2 against the code changed several rows below. Where this record and the amendment section at the end differ, the amendment wins.

## Key decisions replaced

| Old decision | New decision | Why |
|---|---|---|
| `document_store` is the single source of ingestion state | `document_store` keeps identity only; ingestion state lives in `document_index (hash, service_id, namespace)` | Each RAG service indexes each document independently |
| Dedupe / CAS key `(hash, attempts)` | `(hash, service_id, namespace, attempts)` | Same mechanism on the new key |
| Nothing polls `document_store`; the outbox is the only watcher | A backfill sweep inserts missing `document_index` + outbox rows (`ON CONFLICT DO NOTHING`) | A newly registered service needs every existing document; a sweep makes a crash after registration harmless |
| One ingest stream, `MAXLEN` 324000 sized for a 72 h outage | One ingest stream per service, cap sized in hours (~4,500 entries, ~2 MB at peak) | Holding keeps long backlogs in SQLite, so streams only absorb short delays |

## New decisions

| Decision | Why |
|---|---|
| Services register with a stable key (name + config fingerprint, supplied by the service); center upserts and returns the same `service_id` | Restarts must not look like new services. A new fingerprint = a new id and a new index, which also handles evaluating a new recipe |
| Heartbeats from service to center; `last_heartbeat_at` persisted; `UNHEALTHY` after 3 missed intervals; one-timeout grace after a center restart | Avoids flipping on one late heartbeat or on center restart (DDIA ch. 8) |
| Outbox rows are held (stay `PENDING`, no retry spent) when the service is `UNHEALTHY` or its consumer-group lag is over a threshold | The cheaper failure: backlog waits in SQLite, not in a trimming stream. Lag-based holding is backpressure (DDIA ch. 11) |
| Namespaces: `user` (default) and `eval` (golden set, non-user docs), carried in upload, ingest event and query | Eval docs must not reach user searches; user uploads must not change eval scores |
| Same bytes in both namespaces get separate `document_index` rows | A user who uploads a golden-set file must still find it |
| Status stream stays shared, events carry `service_id` and `namespace` | Low volume, one consumer |
| Analytics is a separate service with its own store; the UI reads results through center (503 if analytics is down) | Own lifecycle; center stays the UI's single entry point |
| Analytics queries services directly at the registry's `query_endpoint` | Doesn't wait for the query proxy (milestone 8) |
| External services join through an adapter sidecar | They won't call center themselves |
| UI is new work, minimal, served by center | No UI exists |

## New crash windows

| Where it dies | State left | Repair |
|---|---|---|
| Center commits registration, dies before replying | Row exists | Service retries; upsert returns same id |
| Registration committed, backfill not run | New service has no rows | Backfill sweep |
| Service stops heartbeating | `UNHEALTHY` | Rows held; resume on next heartbeat |
| Service heartbeats but falls behind | Lag over threshold | Rows held until lag drops |
| Service never returns | Rows held forever | Manual retire (open question) |
| Heartbeat with unknown id | Stale id | `404`; service registers again |

## Open

Heartbeat interval and timeout, lag threshold, retiring a service, fingerprint contents, query transport (proto change), UI technology, auto-run policy. Registration is unauthenticated (auth stays out of scope): lab only.

## Amendment, 2026-12-16 (PRD rev 3)

Decided by Ibrahim after a review of PRD rev 2 against the code. Detail and failure scenarios are in PRD rev 3, section 3.3.

| Changed | New decision | Why |
|---|---|---|
| Namespace carried in upload; same bytes in both namespaces get separate `document_index` rows; backfill covers `eval` | **Analytics ingests the eval corpus itself**: MinIO put + XADD to the recipe's ingest stream with `namespace=eval`, readiness from a new `IndexStatus` RPC. Center never stores eval documents; `upload_intent` gets no namespace; `document_index` covers `user` only | Avoids a same-bytes conflict in `document_store` that would silently measure an incomplete index, an unreachable presigned URL from the analytics container, and eval waiting for per-service indexing |
| Status stream shared, events carry `namespace` | Unchanged, plus: **center skips `namespace=eval` status events** (XACK, no DB write) | Center's CAS is `(hash, retries)`; an eval event for a hash matching a `PROCESSING` user document would mark it `INDEXED` or queue a phantom retry |
| "UI is new work" | **The React SPA (`services/web`) exists and is extended** with Ask / Evaluation tabs | A UI was already built in phase 4 |
| Analytics queries directly because the query proxy is deferred | Analytics still queries directly; the `/ask` proxy already exists. **User `/ask` goes to a default recipe** set in center config | The rationale was stale; multiple recipes need a routing rule |
| Config fingerprint contents open | **Fingerprint covers the index only** (chunking, embedding, chunker and parser version). `k` and `min_score` go in the run manifest. Qdrant collection per namespace named from the fingerprint; the existing `pdf-fixed` is kept through an alias | A config-fixed collection name plus deterministic point ids meant two recipes would overwrite each other |
| Query transport open | New unary **`Retrieve(query, k, namespace, min_score)`** RPC with no LLM call, plus `IndexStatus` | `Ask` always calls Groq and `top_k` is fixed at 5 |
| — | Run states `QUEUED → PREPARING → COLLECTING → SCORING → COMPLETE / INCOMPLETE / FAILED`; **one active run globally**, further triggers queued FIFO in a run outbox; local judge is `gpt-oss-20b`; results persist after a recipe stops | Recipes share one Ollama; results must outlive recipes |
| — | Exact McNemar paired test moves forward to slice 1c (judge and CI gate stay in slice 6) | A 20–30 item comparison without a paired test is noise |
| Slice order | 1a recipe contracts, golden set, 1b analytics core, 1c recipe B + compare, 1d UI; then registry (2), per-service user indexing (3), automatic runs (5), judge (6) | The comparison job is met at 1c without the registry |

Q13 resolved: the recipe records the last ingest failure per `(hash, namespace)` and `IndexStatus` returns it (PRD S24). Also resolved: Q1, Q2, Q8 (slice 5 run outbox), Q10, Q12, and parts of Q9 and Q11 (PRD section 12). Still open: Q3, the rest of Q9 (judge model, τ, CI gate) and Q11 (timeouts).
