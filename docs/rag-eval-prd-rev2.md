# PRD: Multi-service RAG and Analytics

| | |
|---|---|
| Status | Draft rev 2, for spec writing |
| Date | 2026-12-16 |
| Owner | Ibrahim |
| Suggested repo path | `docs/rag-eval-prd.md`; analytics code in `services/analytics/`; registry and indexing changes in `services/center/` |
| Related | `docs/rag-poc-prd.md` (system PRD), project design doc (Key decisions, crash windows) |
| Changes from rev 1 | Evaluation moves from a standalone harness into the app as an **analytics service**. Adds a **service registry** with heartbeats, **per-service indexing** (`document_index`), an **`eval` namespace**, per-service ingest streams with **holding**, and a new minimal **UI**. Delivered as thin slices; the judge, significance tests and CI gate move to the last slice |

## 0. Instructions for the spec-writing agent

1. Produce a technical spec from this PRD: per slice, the module layout, schemas and migrations, APIs and event contracts, configuration, and an implementation plan. **Spec slice 1 in full first**; later slices can be outlines until slice 1 is approved.
2. Treat section 3 (locked decisions) as fixed. If you think one is wrong, write it up under "Challenges to locked decisions" with the failure scenario. Do not silently change it.
3. Resolve or narrow the open questions in section 12. Give a recommendation and its reasoning for each, marked **pending Ibrahim's approval**.
4. **TDD agreement:** propose a **test-case list** per slice; Ibrahim approves it before any test code is written. Tests are written first and seen failing, and are never weakened to get green. The crash-window table in section 10 is a spec: each row becomes at least one test.
5. **Design discipline:** for every new write path, state where a process can die, what state it leaves and what repairs it. Keep at-least-once delivery with idempotent consumers. Every write after a claim stays fenced by `claimed_by`. Prefer the cheaper failure.
6. Center work (registry, `document_index`, outbox, streams) is in **delivery mode**: the design here is decided. Analytics metrics work follows the evaluation decisions (E-decisions).
7. Guardrail: the golden corpus is public or synthetic data only. No client data, device configs, hostnames or credentials.

## 1. Problem

The RAG pipeline is a black box with one hard-wired RAG service. We can't say "this change moved retrieval recall from X to Y", can't run two RAG recipes side by side, and can't see results without running scripts by hand.

## 2. Goals and non-goals

### Goals

- **G1. Plug-and-play RAG services.** A service registers itself with center at startup; center tracks its health through heartbeats; documents are indexed per service.
- **G2. Evaluation inside the app.** An analytics service runs the golden set against a chosen service in the background and publishes metrics for the UI.
- **G3. Separate failure sources:** retrieval, groundedness and correctness (groundedness and correctness arrive in slice 6).
- **G4. Reproducible numbers:** every metric traces to a golden set version, corpus manifest, service identity (name + config fingerprint) and analytics version.
- **G5. A working slice first.** Each slice ends in something that runs end to end.

### Non-goals (this PRD)

- Auth (still out of scope by decision; registration is unauthenticated and lab-only).
- Several instances of one service behind one key (one instance per key for now).
- Streaming query UI (depends on the deferred query proxy, milestone 8).
- Tracing UI, multi-turn evaluation, production monitoring, hosted eval platforms.

## 3. Locked decisions

### 3.1 System decisions (S)

| # | Decision | Reasoning |
|---|---|---|
| S1 | A RAG service registers with center at startup, giving a **stable key = service name + config fingerprint** that the service computes and supplies. Center **upserts** on that key and returns the same `service_id` every time | A random id per registration would make every restart look like a new service, re-index everything and orphan its old index |
| S2 | A changed config fingerprint means a **new `service_id` and a new index** | Evaluating a new recipe (chunk size, embedding model) needs a fresh index; old and new can be compared side by side. Resolves rev 1's Q1 |
| S3 | Services send **heartbeats** to center at a fixed interval. `last_heartbeat_at` is **persisted**. A health sweeper marks a service `UNHEALTHY` after **3 missed intervals**; the next heartbeat makes it `HEALTHY` again. After a center restart, the sweeper waits one timeout before judging | One late heartbeat must not flip health; a center restart must not mark every service dead |
| S4 | `document_store` keeps document identity only (hash, object path, name, size). Ingestion state moves to a new **`document_index`** table keyed on **`(hash, service_id, namespace)`**, with its own `status` and `retries` | Each service indexes each document independently. Replaces the Key decision that `document_store` is the single source of ingestion state |
| S5 | The idempotency and CAS key becomes **`(hash, service_id, namespace, attempts)`**; `attempts` echoes `document_index.retries` | Same mechanism as before, extended to the new key |
| S6 | Every upload carries a **namespace**: `user` (default) or `eval` (golden set and other non-user documents). The namespace travels in the ingest event and the query call, and the service keeps namespaces apart (for example, one Qdrant collection per namespace) | User searches must not return golden-set documents, and user uploads must not become distractors that change eval scores |
| S7 | Dedupe stays by content hash in `document_store`. The **same bytes in both namespaces** get separate `document_index` rows | A user who uploads a golden-set file must still find it in `user` searches |
| S8 | One **outbox row per `(hash, service_id, namespace)`**. A **backfill sweep** inserts any missing `document_index` + outbox rows for registered services (`ON CONFLICT DO NOTHING`) | A newly registered service needs every existing document. Doing it as a sweep makes a crash after registration harmless: the next pass finishes it. Adds a second watcher next to the outbox (changes a Key decision) |
| S9 | **One ingest stream per service**, its name derived from `service_id` and returned at registration. The service creates and owns its consumer group at `0`. Cap **sized in hours**: starting point 1 h × peak 50 docs/min × 1.5 ≈ 4,500 entries ≈ 2 MB per service | A shared stream would deliver every event to every service and tie a dead service's lag to everyone's trimming risk. Holding (S10) keeps long backlogs in SQLite, so the stream only absorbs short delays. Replaces the 324000 cap |
| S10 | **Holding:** the outbox claim skips rows whose service is `UNHEALTHY` **or** whose consumer-group lag is over a threshold. Held rows stay `PENDING` and **spend no retries** | The backlog waits in SQLite, which doesn't trim, instead of a Redis stream that does. Lag-based holding is backpressure for a service that heartbeats but falls behind |
| S11 | The **status stream stays shared**. Events carry `service_id`, `namespace`, `hash`, `status`, `attempts`; center is its only consumer | Status volume is small and has one consumer, so a shared stream has none of the fan-out costs |
| S12 | **Analytics is a separate service** that owns its own store (run manifests, records, scores). The **UI reads results through center**, which proxies to analytics and returns 503 if analytics is down | Analytics data has its own lifecycle; center stays the single entry point for the UI |
| S13 | Analytics **queries RAG services directly** at the query endpoint from the service's registry entry, with `namespace = eval` | Eval doesn't need to wait for the center query proxy (milestone 8) |
| S14 | **External RAG services** join through an **adapter sidecar** that implements registration, heartbeats, the ingest consumer and the query contract on their behalf | Third-party services won't call our center themselves |
| S15 | The **UI is new**, minimal, served by center | No UI exists today |

### 3.2 Evaluation decisions (E), carried from rev 1

| # | Decision | Reasoning |
|---|---|---|
| E1 | Labels never reference a service's chunk ids | Chunk ids change with chunking and differ between services |
| E2 | A golden item = `question`, `golden_answer`, `evidence: [{doc_hash, text}]`; **any one** evidence passage counts | Finer than document labels; works for every service; handles facts repeated across documents |
| E3 | Retrieval matching is **deterministic**: normalize text, then token coverage of the evidence over the **union** of the top-k chunks; hit at coverage ≥ τ | Free and reproducible; handles formatting differences and split evidence. Cosine similarity and per-chunk LLM judging rejected |
| E4 | Analytics computes retrieval metrics itself; **ranx is a test reference** (on fixtures where evidence sits in one chunk) and provides paired significance tests | ranx metrics are verified against TREC Eval |
| E5 | Judged metrics (correctness, groundedness, abstention) use **DeepEval** with a **local Ollama judge** (slice 6) | No per-run cost; data stays local |
| E6 | The judge must agree with **≥ 30 hand grades** (TPR/TNR) before its scores are shown as trusted; until then they are labelled `UNVALIDATED` | A local judge is weaker and must be checked |
| E7 | Ragas only for optional synthetic question drafts (pinned version, every draft reviewed) | Its LLM-judged context metrics aren't needed |
| E8 | Comparisons use per-question diffs plus a paired significance test (slice 6). Before slice 6, the UI shows raw metrics and per-question results without claiming significance | Small differences on ~100 questions are noise |
| E9 | **Collect and score are separate stages**; raw service outputs are stored and scores recomputed from them | A metric or judge change re-scores old runs without querying services again |
| E10 | Golden corpus = public documentation (FRR, SR Linux; check licenses) | Project guardrail |
| E11 | Analytics is written in **Python** | Matches the RAG side and the eval tooling |

## 4. Users and use cases

- **U1:** "A new RAG recipe came up. Show it in the list, index the documents for it, and tell me when its metrics are ready."
- **U2:** "Compare recall@5 and MRR for recipe A and recipe B, and show which questions each one missed."
- **U3:** "Is service X healthy, and how far behind is its indexing?"
- **U4 (slice 6):** "Is the difference between A and B real?" and "Fail CI if this change makes things significantly worse."

## 5. System overview

```mermaid
flowchart LR
    UI["UI (new, served by center)"]
    subgraph Center["Go center service"]
        API["REST API"]
        REG["Service registry<br/>+ health sweeper"]
        BF["Backfill sweep"]
        OW["Outbox workers<br/>(skip held services)"]
        SC["Status consumer"]
        DB[("SQLite<br/>rag_service, document_store,<br/>document_index, outbox, upload_intent")]
    end
    subgraph Redis
        IS1[["ingest stream: service A"]]
        IS2[["ingest stream: service B"]]
        SS[["status stream (shared)"]]
    end
    RA["RAG service A"]
    RB["RAG service B (or adapter sidecar)"]
    AN["Analytics service<br/>+ own store"]

    UI --> API
    API --> DB
    RA -- "register, heartbeat" --> API
    RB -- "register, heartbeat" --> API
    REG --> DB
    BF --> DB
    OW --> DB
    OW --> IS1 --> RA
    OW --> IS2 --> RB
    RA --> SS
    RB --> SS
    SS --> SC --> DB
    API -- "proxy results" --> AN
    AN -- "upload eval corpus, read registry, index status" --> API
    AN -- "query (namespace = eval)" --> RA
    AN -- "query (namespace = eval)" --> RB
```

## 6. Data model and contracts

The spec finalizes names and types, and writes **versioned migrations** with `CHECK` constraints for every status column.

### 6.1 New and changed tables (center)

`rag_service`
- `id` (uuid, PK), `name`, `config_fingerprint`, **UNIQUE (`name`, `config_fingerprint`)**
- `query_endpoint`, `ingest_stream`
- `status`: `HEALTHY | UNHEALTHY | RETIRED`
- `last_heartbeat_at`, `registered_at`, `updated_at`

`document_index`
- PK (`hash`, `service_id`, `namespace`); FKs to `document_store.hash` and `rag_service.id`
- `status`: `PROCESSING | INDEXED | FAILED`
- `retries` (ingestion attempt number, the CAS key), `created_at`, `updated_at`

Changed:
- `outbox`: adds `service_id`, `namespace`.
- `upload_intent`: adds `namespace` (default `user`).
- `document_store`: `status` and `retries` move to `document_index`. The spec includes a **data migration** that creates `document_index` rows for the existing service from today's `document_store` state.

### 6.2 Registry API (center)

- `POST /services/register` `{name, config_fingerprint, query_endpoint, schema_version}` → `{service_id, ingest_stream, status_stream, heartbeat_interval_s}`. Upsert on the stable key; idempotent.
- `POST /services/{id}/heartbeat` (optionally carrying the service's own lag reading) → `204`; unknown id → `404`, and the service registers again.
- `GET /services` → list with status, last heartbeat, indexing counts per namespace (for the UI and analytics).
- `GET /services/{id}/documents?namespace=` → index status per document.
- Optional, see Q3: `POST /services/{id}/retire`.

### 6.3 Events

- **Ingest event** (per-service stream): existing fields plus `service_id`, `namespace`. `attempts` = `document_index.retries`.
- **Status event** (shared stream): `{schema_version, service_id, namespace, hash, status, attempts}`. Zero rows matched by the CAS = stale or duplicate: log, then `XACK`.

### 6.4 Query contract (RAG service, used by analytics)

```
Query(question, k, namespace) -> {
  answer,
  contexts: [ {rank, text, doc_hash} ],   // ranked chunk text is required; doc_hash required for our services
  latency_ms,
  error
}
```

Transport: see Q5 (recommendation: a unary RPC on the existing `RagEngineService` proto, following the transport rule). This changes `rag.proto` and needs design review.

### 6.5 Analytics store

- **Golden set item** (versioned JSONL):

```yaml
id: q-0042
question: "What is the default BGP hold time in FRR?"
golden_answer: "180 seconds."
type: single_fact | multi_sentence | multi_doc | unanswerable
evidence:
  - doc_hash: "ab12…"
    text: "verbatim passage from the extracted document text"
tags: [bgp, timers]
provenance: human | synthetic_reviewed
```

- **Corpus manifest:** `{path, doc_hash, source_url, license, title}` per document.
- **Run:** `manifest` (run id, service id, name, config fingerprint, golden set version, corpus manifest hash, analytics git sha, k, timestamp, status `RUNNING | COMPLETE | INCOMPLETE | FAILED`), `records` (one per question, appended as each finishes), `scores` (per scorer version).
- **Analytics API** (proxied by center): `POST /runs {service_id}`, `GET /runs?service_id=`, `GET /runs/{id}`, `GET /runs/{id}/questions`.

## 7. Metrics

### 7.1 Retrieval (slices 1 onward)

- **Normalization:** lowercase, Unicode NFKC, collapse whitespace, strip punctuation (exact rules in the spec, covered by tests).
- **Coverage(e, k):** the share of evidence passage `e`'s normalized tokens found in the union of the top-k chunks' tokens.
- **Hit@k:** 1 if any evidence passage reaches coverage ≥ τ (start 0.8).
- **Recall@k** for k ∈ {1, 3, 5, 10}; **MRR** = 1 / (smallest k at which Hit@k = 1), else 0; **mean coverage@k**.
- `unanswerable` items are left out of retrieval metrics.
- On fixtures where every evidence passage sits in one chunk, Recall@k and MRR must equal ranx's output.

### 7.2 Operational (slice 1 onward)

Query latency p50/p95, errors and timeouts per run; time to index the eval corpus per service.

### 7.3 Judged (slice 6)

Correctness (pass/fail against the golden answer), groundedness (faithfulness over retrieved contexts), abstention. Temperature 0, fixed seed, structured output, 3 repeats with majority vote; judge model name and **digest** recorded.

## 8. Analytics run flow

1. **Corpus:** upload every eval corpus document through center with `namespace = eval`. Upload is idempotent (content-hash dedupe).
2. **Readiness:** wait until every corpus document's `document_index` row for the target service and `eval` namespace is `INDEXED`. Any `FAILED` row or a timeout means the run is not started (no runs against a partial index).
3. **Collect:** for each golden question, call the service's `query_endpoint` with `namespace = eval`; append a record per question.
4. **Score:** compute metrics from the stored records.
5. **Publish:** mark the run `COMPLETE`. The UI shows only `COMPLETE` runs as results.

Triggers: manual from the UI (slice 4); automatic when a service becomes `HEALTHY` with the eval corpus indexed (slice 5, policy in Q8).

## 9. UI (new, minimal)

- Service list: name, config fingerprint (short), health, last heartbeat, indexing progress per namespace.
- Service detail: latest `COMPLETE` run's metrics, per-question results (hit or miss, coverage, rank of first hit), a "Run evaluation" button, run history.
- Side-by-side view of two services' latest runs (slice 5).
- Querying from the UI is out of scope until milestone 8 (see Q6).

## 10. Failure modes (each row becomes a test)

| Where it dies or breaks | State left | What repairs it |
|---|---|---|
| Center commits a registration, dies before replying | Row exists; service saw an error | Service retries; upsert on the stable key returns the same id |
| Service restarts | Same name + fingerprint | Re-registers and gets the same id; its index is still valid |
| Center DB reset or unknown id on heartbeat | Service holds a stale id | Heartbeat returns `404`; service registers again |
| Center restarts | `last_heartbeat_at` values are old | Sweeper waits one timeout after start; heartbeats refresh the values |
| Registration committed, backfill not yet run | New service has no index or outbox rows | Backfill sweep inserts them (`ON CONFLICT DO NOTHING`) |
| Backfill dies partway through | Some pairs inserted | Next pass inserts the rest; existing pairs are untouched |
| Service stops heartbeating | Marked `UNHEALTHY` after 3 intervals | Its outbox rows are held (no retries spent); publishing resumes on the next heartbeat |
| Service heartbeats but falls behind | Group lag over threshold | Rows are held until lag drops (backpressure) |
| Service never comes back | Held rows forever | Manual retire (Q3) |
| Outbox worker dies after `XADD`, before marking published | Event in stream, row `CLAIMED` | Sweeper demotes; duplicate absorbed by `(hash, service_id, namespace, attempts)` |
| Status event arrives for a stale attempt | CAS matches 0 rows | Log, `XACK` |
| User uploads bytes identical to a golden-set file | Same hash, different namespace | Separate `document_index` rows per namespace (S7) |
| Analytics dies partway through a run | Records written so far | Resume the run id; records already present are skipped |
| Service goes `UNHEALTHY` during a run | Query errors | Errors count as failures; run marked `INCOMPLETE`; not shown as results |
| Eval corpus not fully indexed for the service | Some rows `PROCESSING` or `FAILED` | Run does not start |
| Analytics service down | Center can't proxy | Center returns `503` for result endpoints; rest of the app unaffected |
| Golden set or corpus edited between runs | Versions differ | Comparison view refuses or flags the mismatch |

## 11. Slices and acceptance criteria

**Slice 1: Analytics, retrieval only, against the existing single service**
- Namespace in upload, ingest event and query call; the Python service keeps a separate collection per namespace.
- Query contract (Q5) with ranked context text and `doc_hash`.
- Analytics service: corpus manifest, golden set + `lint` (evidence must reach coverage 1.0 in its own document), run flow (section 8) with the service endpoint from config, retrieval and operational metrics, analytics API.
- Center: proxy endpoints for analytics results.
- Known limitation until slice 3: the same bytes can't be indexed in both namespaces.
- *Accept:* 20–30 reviewed golden items; a run produces recall@k, MRR and coverage; running it twice on an unchanged service gives identical retrieval metrics; metrics match ranx on single-chunk fixtures.

**Slice 2: Registry and heartbeats**
- `rag_service` table, register / heartbeat / list APIs, health sweeper; the Python service registers on startup and heartbeats.
- *Accept:* restart keeps the same id; a stopped service turns `UNHEALTHY` after 3 intervals and `HEALTHY` on return; center restart doesn't mark live services unhealthy.

**Slice 3: Per-service indexing**
- `document_index` + data migration, outbox per `(hash, service_id, namespace)`, backfill sweep, per-service streams with an hours-sized cap, holding (unhealthy or lag over threshold), status consumer keyed on `(hash, service_id, namespace, attempts)`.
- *Accept:* a second service registering gets every existing document indexed; stopping one service holds only its rows while the other keeps indexing; the crash-window rows above pass; mutation check: removing the `claimed_by` fence or the hold condition turns a test red.

**Slice 4: Minimal UI**
- Service list and detail, run trigger, results view (section 9).
- *Accept:* a full loop from the UI: pick a service, run evaluation, see metrics when the run is `COMPLETE`.

**Slice 5: Analytics across services**
- Endpoints from the registry; automatic trigger (Q8); side-by-side comparison of two services.
- *Accept:* registering a service with a new config fingerprint leads to a `COMPLETE` run with no manual steps; the comparison view shows per-question flips.

**Slice 6: Judge, significance and CI gate**
- DeepEval + Ollama judge with calibration (E5, E6), paired significance tests (E8), pytest CI gate, golden set grown to 80–120 items.
- *Accept:* as in rev 1: calibration report; a deliberately broken retriever is flagged as significantly worse and turns the gate red; a no-op change stays green.

## 12. Open questions (spec recommends, Ibrahim decides)

- **Q1.** Heartbeat interval and timeout (suggested start: 10 s interval, 30 s timeout).
- **Q2.** Lag threshold for holding, and where lag is read (center via `XINFO GROUPS`, or reported in the heartbeat).
- **Q3.** Retiring a service: a manual `RETIRED` status that stops backfill and releases or blocks its held rows; cleanup of its index rows and its Qdrant collections.
- **Q4.** What goes into the config fingerprint (chunking, embedding model, retrieval parameters, reranker) and how it is canonicalized. The service computes it; the spec recommends a rule.
- **Q5.** Query transport for analytics: a unary RPC on the `RagEngineService` proto (fits the transport rule: a live caller waits) vs. plain REST. Proto change needs design review.
- **Q6.** Querying from the UI before milestone 8: a simple non-streaming proxy, or wait.
- **Q7.** UI technology. Suggestion: Go `html/template` + htmx served by center (small, keeps Go primary) vs. a separate SPA.
- **Q8.** Automatic run policy: on becoming `HEALTHY` with the eval corpus indexed, on fingerprint change, on golden-set change, and how to avoid repeated runs (the judge on local Ollama is slow).
- **Q9.** Carried from rev 1: Ollama judge model and hardware; coverage threshold τ and tokenization; CI gate parameters; Python packaging (uv vs. poetry).

## 13. Out of scope

Auth, several instances per service key, streaming query UI, production monitoring, tracing UI, multi-turn evaluation, fine-tuning, evaluation on client or proprietary data.
