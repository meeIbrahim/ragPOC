# PRD: Multi-service RAG and Analytics

| | |
|---|---|
| Status | Rev 3.1. Slices 1a to 1d and the golden set v1 delivered on `rag_eval` (2026-12-31); slices 2, 3, 5 and 6 open |
| Date | 2026-12-16 |
| Owner | Ibrahim |
| Suggested repo path | `docs/rag-eval-prd.md`; analytics code in `services/analytics/`; recipe contract changes in `protos/`, `contracts/events/` and `services/rag-service/`; registry and indexing changes in `services/center/`; UI in `services/web/` |
| Related | `docs/architecture.md`, `docs/design-decisions.md`, `docs/rag-poc-prd.md` (system PRD), project design doc (Key decisions, crash windows; fold these decisions in as they are built). Rev 2 of this PRD and the 2026-12-16 design-change record are in git history (commit `eb4afff`); every decision they held is carried here. Epics: `.planning/epics/rag-eval-recipe-contracts.md`, `rag-eval-golden-set.md`, `rag-eval-retrieval-e2e.md` |
| Changes from rev 1 | Evaluation moves from a standalone harness into the app as an **analytics service**. Adds a **service registry** with heartbeats, **per-service indexing** (`document_index`), an **`eval` namespace**, per-service ingest streams with **holding**, and a UI. Delivered as thin slices; the judge and CI gate move to the last slice |
| Changes from rev 2 | Decided by Ibrahim on 2026-12-16 after a code review of rev 2. (1) **Analytics ingests the eval corpus itself** (MinIO put + XADD to the recipe's ingest stream + new `IndexStatus` RPC); center never stores eval documents (challenges S6, S7, S8). (2) **Center skips `namespace=eval` status events.** (3) The **React SPA exists and is kept** (S15 and Q7 were wrong). (4) The **center `/ask` proxy exists**; user questions go to a **default recipe**. (5) New **`Retrieve`** RPC (no LLM call, explicit `k` and `min_score`) and **`IndexStatus`** RPC; `namespace` on `Ask*` requests. (6) Python keeps **`(hash, namespace)`** in its registry and **one Qdrant collection per namespace and fingerprint**; `pdf-fixed` is kept through a **Qdrant alias**. (7) **Config fingerprint** rule fixed (resolves Q4). (8) Run states `QUEUED → PREPARING → COLLECTING → SCORING → COMPLETE / INCOMPLETE / FAILED` with `failure_reason`; runs resume. (9) **One active run globally**; further triggers are queued in a run outbox. (10) **Results outlive recipes.** (11) **Exact McNemar test pulled forward to slice 1c** (challenges E8). (12) **New slice order 1a, 1b, 1c, 1d**, then 2, 3, 5, 6; the JTBD is met at 1c. (13) Analytics API and store tables defined. (14) The recipe **records the last ingest failure per `(hash, namespace)`** and `IndexStatus` returns it (resolves Q13). Smaller fixes to §6.1, §10 and §12 |
| Changes in rev 3.1 | Decided by Ibrahim on 2026-12-16 in a review pass over the three slice 1 epics. (1) Coverage is counted through **matched word 3-grams** (refines E3, §7.1). (2) `lint` also requires each evidence passage to occur **contiguously** in its document (§11). (3) **Proto design approved** (Gate P): namespace and document status as enums, plain `min_score`, `hashes` capped at 100 (§6.4). (4) Matcher, golden schema, manifest and `lint` live in **`services/analytics`** (uv, Python 3.13), built with the golden set ahead of slice 1b (§11). (5) **Retiring a service is deferred** (Q3). (6) Q8 (a) and (b) resolved. (7) τ starts at 0.8 and is tuned in slice 1b (Q9). Second pass: (8) collections created **at startup** (amended by D1 in §6.5: only the migration creates them), `[rag].collection` renamed to **`collection_prefix`** (§6.5). (9) One **parser version string** shared by the fingerprint and the corpus manifest (§6.5). (10) The reference parser reaches analytics only through a **`golden` dependency group** (§11). (11) Cancel **deletes** the queued row (S19). (12) C7 and the `document_index.namespace` column approved. (13) Readiness timings set (Q11). (14) Retire stopgap: a `make` script deletes all registered services (Q3). (15) `/compare` takes run ids (§6.6) |

## 0. Instructions for the spec-writing agent

1. Produce a technical spec from this PRD: per slice, the module layout, schemas and migrations, APIs and event contracts, configuration, and an implementation plan. **Spec slice 1a in full first.** Slices 1b, 1c and 1d are outlines until 1a is approved; later slices stay outlines until slice 1d is approved.
2. Treat section 3 (locked decisions) as fixed. If you think one is wrong, write it up under section 3.3 ("Challenges to locked decisions") with the failure scenario. Do not silently change it.
3. Resolve or narrow the open questions in section 12. Give a recommendation and its reasoning for each, marked **pending Ibrahim's approval**. (As of rev 3.1 every question in section 12 is resolved or deferred; this applies to new questions a spec raises.)
4. **TDD agreement:** propose a **test-case list** per slice; Ibrahim approves it before any test code is written. Tests are written first and seen failing, and are never weakened to get green. The failure-mode table in section 10 is a spec: each row becomes at least one test.
5. **Design discipline:** for every new write path, state where a process can die, what state it leaves and what repairs it. Keep at-least-once delivery with idempotent consumers. Every write after a claim stays fenced by `claimed_by`. Prefer the cheaper failure.
6. Center work (registry, `document_index`, outbox, streams) is in **delivery mode**: the design here is decided. Recipe contract work (section 6.4, 6.5) and analytics metrics work follow the S- and E-decisions.
7. Guardrail: the golden corpus is public or synthetic data only. No client data, device configs, hostnames or credentials.

## 1. Problem

The RAG pipeline is a black box with one hard-wired RAG service. We can't say "this change moved retrieval recall from X to Y", can't run two RAG recipes side by side, and can't see results without running scripts by hand.

**Job to be done:** when I change a RAG recipe (chunking, embedding, retrieval), I want to see its retrieval quality next to the baseline on a fixed golden set, so I can keep or drop the change based on numbers.

A **recipe** in this PRD is one RAG service configuration: a `rag-consumer` and a `rag-server` process sharing one config, identified by name and config fingerprint. "Service" and "recipe" mean the same thing.

## 2. Goals and non-goals

### Goals

- **G1. Plug-and-play RAG services.** A service registers itself with center at startup; center tracks its health through heartbeats; user documents are indexed per service. **Delivered from slice 2** (registry) and slice 3 (per-service indexing). In slice 1, recipes are listed in analytics config.
- **G2. Evaluation inside the app.** An analytics service runs the golden set against a chosen recipe in the background and publishes metrics for the UI.
- **G3. Separate failure sources:** retrieval, groundedness and correctness (groundedness and correctness arrive in slice 6).
- **G4. Reproducible numbers:** every metric traces to a golden set version, corpus manifest, recipe identity (name + config fingerprint), retrieval `k` and analytics version.
- **G5. A working slice first.** Each slice ends in something that runs end to end. **The JTBD (compare two recipes fairly) is met at slice 1c**, headless; slice 1d adds the UI.

### Non-goals (this PRD)

- Auth (still out of scope by decision; registration and the analytics API are unauthenticated and lab-only).
- Several instances of one service behind one key (one instance per key for now).
- A streaming query UI per recipe. User questions go to the default recipe only (S18); eval recipes are never asked user questions in v1.
- Tracing UI, multi-turn evaluation, production monitoring, hosted eval platforms.

## 3. Locked decisions

Rows changed in rev 3 are marked **(rev 3)**; the reason and the old wording are in section 3.3.

### 3.1 System decisions (S)

| # | Decision | Reasoning |
|---|---|---|
| S1 | A RAG service registers with center at startup, giving a **stable key = service name + config fingerprint** that the service computes and supplies. Center **upserts** on that key and returns the same `service_id` every time (slice 2) | A random id per registration would make every restart look like a new service, re-index everything and orphan its old index |
| S2 | A changed config fingerprint means a **new `service_id` and a new index**. **(rev 3)** "New index" means a new Qdrant collection (S21): today's code would not meet this, see C3 | Evaluating a new recipe (chunk size, embedding model) needs a fresh index; old and new can be compared side by side |
| S3 | Services send **heartbeats** to center at a fixed interval. `last_heartbeat_at` is **persisted**. A health sweeper marks a service `UNHEALTHY` after **3 missed intervals**; the next heartbeat makes it `HEALTHY` again. After a center restart, the sweeper waits one timeout before judging | One late heartbeat must not flip health; a center restart must not mark every service dead |
| S4 | `document_store` keeps document identity only (hash, object path, name, size). Ingestion state moves to a new **`document_index`** table keyed on **`(hash, service_id, namespace)`**, with its own `status`, `retries` and `failure_reason`. **(rev 3)** `document_index` holds the **`user` namespace only** (slice 3) | Each service indexes each user document independently. Replaces the Key decision that `document_store` is the single source of ingestion state |
| S5 | The idempotency and CAS key becomes **`(hash, service_id, namespace, attempts)`**; `attempts` echoes `document_index.retries` | Same mechanism as before, extended to the new key |
| S6 | **(rev 3)** The namespace is **`user` or `eval`**. It travels in the **ingest event, the status event and the query call**; a missing namespace means `user`. Center uploads are always `user`: **`upload_intent` gets no namespace**. The Python service keeps namespaces apart with one Qdrant collection per namespace (S21) | User searches must not return golden-set documents, and user uploads must not become distractors that change eval scores |
| S7 | **(rev 3)** Center dedupes user documents by content hash in `document_store`. Eval documents **never enter center**. The Python registry keys on `(hash, namespace)`, so the **same bytes in both namespaces are indexed separately** | A user who uploads a golden-set file must still find it in `user` searches, and the eval index must not depend on what users uploaded |
| S8 | **(rev 3)** One **outbox row per `(hash, service_id, namespace)`**, `user` namespace only. A **backfill sweep** inserts any missing `document_index` + outbox rows for registered services (`ON CONFLICT DO NOTHING`) (slice 3) | A newly registered service needs every existing user document. Doing it as a sweep makes a crash after registration harmless: the next pass finishes it. Replaces the earlier rule that nothing polls `document_store` and the outbox is the only watcher. Eval documents reach recipes through analytics (S16) |
| S9 | **One ingest stream per service**, its name derived from `service_id` and returned at registration. The service creates and owns its consumer group at `0`. Cap **sized in hours**: starting point 1 h × peak 50 docs/min × 1.5 ≈ 4,500 entries ≈ 2 MB per service (slice 3). Before slice 3, each recipe's stream is set in its own config | A shared stream would deliver every event to every service and tie a dead service's lag to everyone's trimming risk. Holding (S10) keeps long backlogs in SQLite, so the stream only absorbs short delays. Replaces the 324000 cap (sized for a 72 h outage) |
| S10 | **Holding:** the outbox claim skips rows whose service is `UNHEALTHY` **or** whose consumer-group lag is over a threshold. Held rows stay `PENDING` and **spend no retries** (slice 3) | The backlog waits in SQLite, which doesn't trim, instead of a Redis stream that does. Lag-based holding is backpressure for a service that heartbeats but falls behind |
| S11 | The **status stream stays shared**. Events carry `namespace` (slice 1a) and `service_id` (slice 2 onward) next to `hash`, `status`, `attempts`. Center is its only consumer | Status volume is small and has one consumer, so a shared stream has none of the fan-out costs |
| S12 | **Analytics is a separate service** that owns its own store (runs, records, scores). The **UI reads results through center**, which proxies `/eval/*` to analytics and returns 503 if analytics is down | Analytics data has its own lifecycle; center stays the single entry point for the UI |
| S13 | **(rev 3)** Analytics **queries recipes directly** with `Retrieve` (S23) and `namespace = eval`. Endpoints come from analytics config in slice 1 and from the registry from slice 2 | Center's `/ask` proxy serves user questions to one default recipe and calls the LLM; eval needs every recipe, explicit `k` and `min_score`, and no LLM call |
| S14 | **External RAG services** join through an **adapter sidecar** that implements registration, heartbeats, the ingest consumer and the recipe contract on their behalf | Third-party services won't call our center themselves |
| S15 | **(rev 3)** The UI is the **existing React SPA** in `services/web`, served by center from `[go.ui].static_dir`. Eval work adds **Ask / Evaluation tabs**; the Ask view is unchanged | The SPA already exists; rev 2's "no UI exists" was wrong |
| S16 | **(rev 3, new)** **Analytics drives eval-corpus ingestion directly.** Per run it puts each manifest document into the MinIO ingestion bucket at `aa/bb/<hash>`, XADDs an ingest event with `namespace=eval` to the recipe's ingest stream, polls readiness with `IndexStatus`, and re-XADDs with `attempts+1` on a retryable failure or no progress, up to a cap | See C1. Center never stores eval documents, so eval doesn't depend on slice 3 and can't collide with user documents |
| S17 | **(rev 3, new)** **Center skips `namespace=eval` status events**: it XACKs them without touching the DB. A missing namespace means `user` | Center's CAS is `(hash, retries)` on `document_store`. An eval `INDEXED` event for a hash that matches a `PROCESSING` user document at the same attempt would mark the user document `INDEXED`; an eval retryable `FAILED` would insert a phantom user outbox row |
| S18 | **(rev 3, new)** User `/ask` goes to a **default recipe** set in center config, with `namespace=user`. Eval recipes are never asked user questions in v1 | One answer path for users; recipes under evaluation can be broken without users noticing |
| S19 | **(rev 3, new)** **One active run globally**, enforced by the analytics DB (section 6.6). Triggers (manual and, from slice 5, automatic) go into a **run outbox**: a trigger while a run is active is **queued** (`QUEUED`) and dispatched FIFO when the active run ends. *Rev 3.1:* cancelling a queued run **deletes** its row (`WHERE status = 'QUEUED'`); there is no `CANCELLED` status and no audit row in v1 | All recipes share one host Ollama, so parallel runs skew latency and slow each other's indexing |
| S20 | **(rev 3, new)** **Eval results outlive recipes.** Runs, records and scores stay in the analytics store after a recipe is stopped or retired. Retiring may delete index rows and Qdrant collections, never runs. The UI shows offline recipes with their results | Comparing against an old recipe is the point; its numbers must not vanish when its processes stop |
| S21 | **(rev 3, new)** Python namespace isolation: `indexed_documents` keyed on **`(hash, namespace)`**; **one Qdrant collection per namespace** named `<prefix>-<fingerprint>-<namespace>`. The existing `pdf-fixed` collection stays as the default recipe's `user` namespace through a **Qdrant alias**, so nothing is re-indexed | See C3. Today `exists(hash)` would skip the same bytes in the other namespace yet report `INDEXED`, and a config-fixed collection name plus deterministic point ids would let two recipes overwrite each other's points |
| S22 | **(rev 3, new)** The **config fingerprint covers the index only** (rule in section 6.5). Query-time parameters (`k`, `min_score`) are not in it; analytics passes them explicitly and records them in the run | Resolves Q4. Two recipes that build the same index are the same index; query parameters are part of a run, not a recipe |
| S23 | **(rev 3, new)** The recipe contract gains **`Retrieve`** and **`IndexStatus`** unary RPCs on `RagEngineService`, and `namespace` on `AskRequest` / `AskStreamRequest`. All changes are additive (section 6.4) | Resolves Q5. Proto design approved in rev 3.1 (section 6.4) |
| S24 | **(rev 3, new)** The recipe **records the last ingest failure per `(hash, namespace)`** (`attempts`, `reason`, `retryable`) before publishing the `FAILED` status event, and `IndexStatus` returns `INDEXED`, `FAILED` or `NOT_INDEXED` (sections 6.4, 6.5) | Today the registry only records successes, so analytics could not tell a retryable failure from a slow document, and runs would end in a bare timeout. The recipe is the source of truth for its own index, and readiness keeps one source that survives analytics restarts. Resolves Q13 |

### 3.2 Evaluation decisions (E), carried from rev 1

| # | Decision | Reasoning |
|---|---|---|
| E1 | Labels never reference a service's chunk ids | Chunk ids change with chunking and differ between services |
| E2 | A golden item = `question`, `golden_answer`, `evidence: [{doc_hash, text}]`; **any one** evidence passage counts | Finer than document labels; works for every service; handles facts repeated across documents |
| E3 | Retrieval matching is **deterministic**: normalize text, then token coverage of the evidence over the **union** of the top-k chunks; hit at coverage ≥ τ. *Rev 3.1:* coverage is counted through matched word 3-grams (§7.1) | Free and reproducible; handles formatting differences and split evidence. Cosine similarity and per-chunk LLM judging rejected |
| E4 | Analytics computes retrieval metrics itself; **ranx is a test reference** (on fixtures where evidence sits in one chunk). **(rev 3)** ranx stays in a test-only dependency group; runtime code does not import it | ranx metrics are verified against TREC Eval; ranx pulls numba, which is heavy for a runtime image |
| E5 | Judged metrics (correctness, groundedness, abstention) use **DeepEval** with a **local Ollama judge**: **`gpt-oss-20b`** on the MacBook Air M4 (rev 3, Q9) (slice 6) | No per-run cost; data stays local |
| E6 | The judge must agree with **≥ 30 hand grades** (TPR/TNR) before its scores are shown as trusted; until then they are labelled `UNVALIDATED` | A local judge is weaker and must be checked |
| E7 | Ragas only for optional synthetic question drafts (pinned version, every draft reviewed) | Its LLM-judged context metrics aren't needed |
| E8 | **(rev 3)** Comparisons use per-question flips plus an **exact McNemar test** on per-question hit flips, from **slice 1c** (section 7.4). Judged-metric significance and the CI gate stay in slice 6 | McNemar is deterministic and needs no judge, so it can ship with the first comparison. Small differences on ~30 questions are noise, and the UI must say so |
| E9 | **Collect and score are separate stages**; raw service outputs are stored and scores recomputed from them | A metric or judge change re-scores old runs without querying services again |
| E10 | Golden corpus = public documentation. **(rev 3)** Rev 2 named FRR and SR Linux; slice 1 reuses the existing licence-checked `evals/corpus` (Q10, resolved); FRR and SR Linux are reconsidered for slice 6 | Project guardrail |
| E11 | Analytics is written in **Python** | Matches the RAG side and the eval tooling |

### 3.3 Challenges to locked decisions

Each row was raised by analysis of rev 2 against the code. Status "decided" means Ibrahim approved it on 2026-12-16; the tables above already show the new wording.

| # | Challenges | Old decision (rev 2) | New decision | Failure scenario that motivated it | Status |
|---|---|---|---|---|---|
| C1 | S6, S7, S8 | Analytics uploads the eval corpus through center with `namespace = eval`; `upload_intent` and `document_index` carry the namespace; readiness read from `document_index` | Analytics writes to MinIO and the recipe's ingest stream itself and polls the recipe's `IndexStatus` (S16). Center never stores eval documents | (a) **Slice 1 same-bytes conflict:** before slice 3, `document_store` holds one status per hash. If a golden file's bytes were already uploaded as a user document, the eval upload dedupes onto it, no eval-namespace index is built, yet center reports `INDEXED`: the run silently measures an incomplete index. (b) **Presigned URL:** center signs upload URLs for `public_url` (`http://localhost:9000`), which the analytics container can't reach. (c) **Dependency:** eval readiness per namespace needs `document_index`, so eval would wait for slice 3 | Decided |
| C1 costs | | | | Two producers per recipe ingest stream (center and analytics). Analytics needs MinIO and Redis credentials (lab only). A small retry loop is duplicated in analytics. Eval indexing progress comes from analytics, not center | Accepted |
| C2 | S13 rationale | "Eval doesn't need to wait for the center query proxy (milestone 8)" | Analytics still queries recipes directly, for a different reason (S13). User `/ask` goes to a default recipe (S18) | The proxy already exists (`POST /ask`, SSE, one hard-wired `AskStream` target). It calls the LLM, uses a fixed `top_k`, and applies `min_score`, so it can't serve eval | Decided |
| C3 | S2 (implementation gap, not a change) | "A changed fingerprint means a new index" | One collection per namespace and fingerprint, registry keyed on `(hash, namespace)` (S21) | The collection name is fixed in config (`[rag].collection = "pdf-fixed"`) and point ids are `uuid5(hash:chunk_index)`. Two recipes pointed at the same collection would overwrite each other's points. `SqliteIndexRegistry.exists(hash)` ignores namespace | Decided |
| C4 | S15, Q7 | "The UI is new, minimal, served by center"; Q7 suggested htmx | Extend the existing React SPA (S15) | The SPA exists in `services/web` and center already serves it | Decided |
| C5 | E8 | Paired significance test in slice 6 | Exact McNemar on hit flips in slice 1c (E8) | Without a test, the first A vs B comparison invites reading noise as signal | Decided |
| C6 | Slice plan (not a locked decision) | Slices 1 to 6, UI in slice 4, comparison in slice 5 | Slices 1a, 1b, 1c, 1d, then 2, 3, 5, 6 (section 11) | The JTBD needs two recipes and a comparison, not the registry. Rev 2 reached it only at slice 5 | Decided |
| C7 | S8, for slice 3 | Backfill gives every registered service every user document | Registration may declare `namespaces`, so eval-only recipes skip user documents | Every eval recipe would index every user upload for nothing and hold outbox rows when stopped | Decided (rev 3.1) |

## 4. Users and use cases

- **U1:** "A new RAG recipe came up. Show it in the list, index the eval corpus for it, and tell me when its metrics are ready."
- **U2:** "Compare recall@5 and MRR for recipe A and recipe B, show which questions each one missed, and tell me whether the difference is likely real."
- **U3 (slice 2–3):** "Is service X healthy, and how far behind is its indexing of user documents?"
- **U4 (slice 6):** "Is the difference in judged correctness between A and B real?" and "Fail CI if this change makes things significantly worse."

## 5. System overview

Solid lines exist from slice 1. The registry (dashed) arrives in slice 2; until then, analytics reads recipes from its own config.

```mermaid
flowchart LR
    UI["React SPA<br/>(Ask, Evaluation tabs)"]
    subgraph Center["Go center service"]
        API["REST API<br/>/upload, /documents, /ask"]
        PX["/eval/* reverse proxy<br/>(503 if analytics down)"]
        REG["Service registry<br/>+ health sweeper (slice 2)"]
        OW["Outbox workers"]
        SC["Status consumer<br/>(skips namespace=eval)"]
        DB[("SQLite<br/>upload_intent, document_store,<br/>outbox; later rag_service,<br/>document_index")]
    end
    subgraph Redis
        ISA[["ingest stream: recipe A<br/>(default)"]]
        ISB[["ingest stream: recipe B"]]
        SS[["status stream (shared)"]]
    end
    MINIO[("MinIO<br/>ingestion bucket")]
    RA["Recipe A (default)<br/>rag-consumer + rag-server"]
    RB["Recipe B<br/>rag-consumer + rag-server"]
    AN["Analytics service<br/>+ own store<br/>(recipes from config)"]

    UI --> API
    UI --> PX
    PX --> AN
    API --> DB
    API -- "/ask, namespace=user" --> RA
    OW --> DB
    OW -- "user docs" --> ISA
    ISA --> RA
    ISB --> RB
    RA --> SS
    RB --> SS
    SS --> SC --> DB
    AN -- "put aa/bb/hash" --> MINIO
    AN -- "XADD namespace=eval" --> ISA
    AN -- "XADD namespace=eval" --> ISB
    AN -- "IndexStatus, Retrieve (eval)" --> RA
    AN -- "IndexStatus, Retrieve (eval)" --> RB
    RA -. "register, heartbeat (slice 2)" .-> REG
    RB -. "register, heartbeat (slice 2)" .-> REG
    AN -. "read registry (slice 2)" .-> API
    REG --> DB
```

## 6. Data model and contracts

The spec finalizes names and types, and writes **versioned migrations** with `CHECK` constraints for every status column.

### 6.1 New and changed tables (center, slices 2–3)

`rag_service` (slice 2)
- `id` (uuid, PK), `name`, `config_fingerprint`, **UNIQUE (`name`, `config_fingerprint`)**
- `query_endpoint`, `ingest_stream`
- `status`: `HEALTHY | UNHEALTHY` (`RETIRED` deferred with Q3)
- `last_heartbeat_at`, `registered_at`, `updated_at`

`document_index` (slice 3)
- PK (`hash`, `service_id`, `namespace`); FKs to `document_store.hash` and `rag_service.id`
- `namespace`: `user` only in v1 (eval documents never enter center). The column is kept, constrained to `user`, so the key matches the event fields (decided, rev 3.1)
- `status`: `PROCESSING | INDEXED | FAILED`
- `retries` (ingestion attempt number, the CAS key), `failure_reason`, `created_at`, `updated_at`

Changed:
- `outbox`: adds `service_id`, `namespace`.
- `upload_intent`: **unchanged** (rev 2 added a namespace; dropped by C1).
- `document_store`: `status`, `retries` and `failure_reason` (added by migration 0004) move to `document_index`. The spec includes a **data migration** that creates `document_index` rows for the default recipe from today's `document_store` state.
- **Migration risk (slice 3):** center opens SQLite with `foreign_keys` on, and `outbox.hash` references `document_store(hash)` with `ON DELETE CASCADE`. Dropping the `CHECK`ed `status` column needs a table rebuild. Rebuilding `document_store` with foreign keys on would cascade-delete every outbox row, so the rebuild must run with foreign keys off, inside one transaction, followed by `PRAGMA foreign_key_check`. This needs its own test.
- **Read paths (slice 3):** `GET /documents` and `/ask`'s upload resolution (`ResolveUploads`, which the SPA's readiness depends on) read `document_store.status` today. Slice 3 moves them to `document_index` filtered by `namespace = user` and the default recipe's `service_id`.

### 6.2 Registry API (center, slice 2)

- `POST /services/register` `{name, config_fingerprint, query_endpoint, schema_version, namespaces?}` (`namespaces` optional, default `[user]`; C7) → `{service_id, ingest_stream, status_stream, heartbeat_interval_s}`. Upsert on the stable key; idempotent.
- `POST /services/{id}/heartbeat` → `204`; unknown id → `404`, and the service registers again.
- `GET /services` → list with status, last heartbeat, user indexing counts (for the UI and analytics).
- `GET /services/{id}/documents` → user-namespace index status per document.
- `POST /services/{id}/retire`: **deferred** (Q3).

Decisions for slices 2–3 from the rev 2 analysis (lag items resolved with Q2; C7 decided in rev 3.1):
- **Lag is read by center via `XINFO GROUPS`** (Redis 7.4 in compose reports the `lag` field), not reported in the heartbeat. `rag-server` and `rag-consumer` are separate processes, so a heartbeating server can't see a dead consumer.
- **Hold when the group does not exist yet or `lag` is nil** (Redis can't compute lag after some trims). Holding is the cheaper failure.
- **Config-validated invariant:** `lag_threshold + [go.outbox].batch_size < ingest stream MAXLEN`, so the backfill burst for a new service can't be trimmed before it is read.
- **Registration may declare `namespaces`** (C7), so eval-only recipes skip user documents.

### 6.3 Events

- **Ingest event:** existing fields plus `namespace` (`user | eval`, optional, missing = `user`) from slice 1a, plus `service_id` from slice 3. `attempts` = `document_store.retries` (later `document_index.retries`) for user documents, and analytics' own attempt counter for eval documents. Both schemas allow additional properties today, so adding fields is backward compatible; the schemas and fixtures under `contracts/events/` gain the field and fixtures for both namespaces.
- **Status event** (shared stream): existing fields plus `namespace` (echoed from the ingest event) from slice 1a, plus `service_id` from slice 2. Center **XACKs `namespace = eval` events without touching the DB** (S17). Zero rows matched by the CAS = stale or duplicate: log, then `XACK`.

### 6.4 Recipe contract (`RagEngineService`, all additive)

```
Retrieve(query, k, namespace, min_score) -> {
  hits: [ {rank, text, doc_hash, score} ]   // best first, rank from 1
}
IndexStatus(namespace, hashes) -> {
  fingerprint,                               // the recipe's config fingerprint
  documents: [ {hash, status, attempts, reason, retryable} ]
                                             // status: INDEXED | FAILED | NOT_INDEXED
                                             // attempts, reason, retryable: set when FAILED (S24)
}
AskRequest, AskStreamRequest: + namespace    // empty = user
```

- `Retrieve` makes **no LLM call**. Today `Ask` always calls Groq when any chunk passes the threshold, `top_k = 5` is fixed in config (so Recall@10 is impossible), and `min_score = 0.38` drops hits. `QueryService.retrieve` already accepts a `min_score` override (the old eval passes 0); `k` is new.
- `k` is capped by a new **`max_k`** config value; `k > max_k` or `k < 1` → `INVALID_ARGUMENT`. `max_k` must be at least 10.
- Analytics measures latency itself around each call; the contract does not report it.
- `IndexStatus` statuses: `INDEXED` (a registry row exists for `(hash, namespace)`), `FAILED` (the last attempt failed; carries the event's `attempts`, the status-event `reason` and `retryable`), `NOT_INDEXED` (neither: never received, still processing, or the event was lost). `INDEXED` wins over any recorded failure.
- `IndexStatus` with an empty `hashes` list doubles as the slice-1 reachability probe. Returning the fingerprint lets analytics check recipe identity on every run and on resume.
- Errors follow today's mapping (`INVALID_ARGUMENT`, `UNAVAILABLE`).
- **Proto design approved (Gate P, Ibrahim, 2026-12-16):**
  - `namespace` is an enum `Namespace { NAMESPACE_UNSPECIFIED = 0; NAMESPACE_USER = 1; NAMESPACE_EVAL = 2; }`; `UNSPECIFIED` is treated as `user`. Events keep the strings `user` / `eval`.
  - `IndexStatus` document status is an enum with `UNSPECIFIED = 0` (never sent), `INDEXED`, `FAILED`, `NOT_INDEXED`. `reason` uses the same string values as the status event's `reason` enum.
  - `min_score` is a plain `float`, applied as given; `0` means no threshold. `Retrieve` never falls back to `[rag].min_score`. Negative → `INVALID_ARGUMENT`.
  - `IndexStatus.hashes` is capped by `[rag].max_document_ids` (100); above it → `INVALID_ARGUMENT`.
  - The feature spec still carries the full `.proto` diff.

### 6.5 Python namespace isolation and config fingerprint (slice 1a)

- **Registry:** `indexed_documents` keyed on `(hash, namespace)`. `exists`, `register` and counts take the namespace. Note: the registry DB file is named after the collection today (`<db_dir>/<collection>.db`); the spec decides the file layout and migrates today's `pdf-fixed.db` rows to `namespace = user`.
- **Failure record (S24):** the registry also keeps the last ingest failure per `(hash, namespace)`: `attempts`, `reason`, `retryable`, `failed_at`. The stream consumer writes it **before** publishing the `FAILED` status event, for both job failures and `POISON_MESSAGE`. A failure with `attempts` lower than the recorded one is ignored (attempts only grow, as in center's CAS). A later success leaves the failure row in place but `IndexStatus` reports `INDEXED`. The record is kept for every namespace; center ignores it and stays the source of truth for `user` documents.
- **Collections:** one per namespace, named `<prefix>-<fingerprint>-<namespace>`, with the configured `embedding_dim`. *Rev 3.1, amended by D1 (Ibrahim, 2026-12-16):* **only `make run_migrations` creates** both namespace collections, the alias and the `hash` payload index, tolerating "already exists". The consumer and the server only check that both names resolve and exit with code 2 otherwise; nothing is created at startup or on the request path. The server cannot read the registry, so creating at startup would replace lost user vectors with an empty collection and the check would pass.
- **Prefix config:** `[rag].collection` is renamed to **`[rag].collection_prefix`**; config validation fails with a clear message if the old key is still set. The default recipe's prefix stays `pdf-fixed`, so its names read `pdf-fixed-<fp>-user` and `pdf-fixed-<fp>-eval` (rev 3.1). The consumer picks the collection from the event's namespace; `Retrieve` and `Ask` pick it from the request's.
- **Alias:** the default recipe's `user` collection name is a **Qdrant alias** for the existing `pdf-fixed` collection, so user documents are not re-indexed. The migration creates it only when the fingerprint is the legacy `c988179ffe06` and `pdf-fixed` exists (A1): after a `chunk_size` change the alias would serve the old chunks as the new index. If the registry has rows for a namespace but its collection is gone, the migration fails and both processes refuse to start (D1); a missing name is refused whether or not there are rows, which covers the "`user` name resolves to nothing" check.
- **Fingerprint rule:** canonical JSON (sorted keys, no whitespace) of `chunk_size`, `chunk_overlap`, `embedding_model`, `embedding_dim`, `query_instruction`, a `CHUNKER_VERSION` constant and the parser version; sha256, truncated to **12 hex characters**. A test fails if chunking output for a fixed input changes without a `CHUNKER_VERSION` bump. Bumping the parser version (for example `pypdf`) changes the fingerprint and so creates a new index, including for `user`; the spec states how that bump is rolled out for the default recipe.
- **Parser version string (rev 3.1):** the installed versions of `pypdf` and `langchain-text-splitters`, read with `importlib.metadata`, both pinned to exact versions in `pyproject.toml`. Not the `rag-service` package version, which would create a new index on every release. The corpus manifest (golden set) records the same string.
- `k` and `min_score` are not in the fingerprint (S22).

### 6.6 Analytics store and API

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

- **Corpus manifest:** `{path, doc_hash, source_url, license, title, text_sha256}` per document (`text_sha256` = SHA-256 of the extracted text, so a parser change that alters text changes `corpus_hash`), plus the **reference parser version** used by `lint` (the same string as the fingerprint, §6.5). Its hash is the run's `corpus_hash`.
- **Tables** (the spec finalizes names and types):
  - `run(id, recipe_name, fingerprint, endpoint, golden_version, corpus_hash, analytics_sha, k, status, failure_reason, progress, timestamps)`; `status`: `QUEUED | PREPARING | COLLECTING | SCORING | COMPLETE | INCOMPLETE | FAILED`. A `QUEUED` row is the run outbox entry.
  - `record(run_id, question_id, contexts_json, latency_ms, error, PRIMARY KEY (run_id, question_id))`.
  - `score(run_id, scorer_version, question_id, metrics_json)`, unique on `(run_id, scorer_version, question_id)`.
  - One active run (S19): `CREATE UNIQUE INDEX one_active_run ON run((1)) WHERE status IN ('PREPARING','COLLECTING','SCORING');`. The spec verifies this in the chosen engine.
  - One queued run per recipe: `CREATE UNIQUE INDEX one_queued_per_recipe ON run(recipe_name) WHERE status = 'QUEUED';`. A second trigger for a recipe that already has a queued run returns that run (idempotent) instead of queueing a duplicate.
- **Analytics API** (center proxies it at `/eval/*`):
  - `POST /runs {recipe}` → `202` with the run id and its status (`PREPARING` if nothing is active, otherwise `QUEUED` with its queue position). If the recipe already has a queued run, the same run is returned.
  - `POST /runs/{id}/cancel` → removes a `QUEUED` run (decided, Ibrahim 2026-12-16). Active runs are not cancellable in v1; cancelling an active run returns `409`.
  - `GET /recipes` → configured recipes with reachability, fingerprint and latest `COMPLETE` run; also recipes that only exist in run history (offline with results, S20).
  - `GET /runs?recipe=` → run history.
  - `GET /runs/{id}` → run identity, status, progress, `failure_reason`, metrics.
  - `GET /runs/{id}/questions` → per-question results and retrieved contexts.
  - `GET /compare?a=&b=` (`a`, `b` are run ids; rev 3.1) → per-metric deltas, per-question flips and the McNemar p-value; refuses (`409` with a reason) when golden version, corpus hash or `k` differ.

## 7. Metrics

### 7.1 Retrieval (slice 1b onward)

- **Normalization:** lowercase, Unicode NFKC, collapse whitespace, strip punctuation (exact rules in the spec, covered by tests).
- **Coverage(e, k):** the share of evidence passage `e`'s normalized tokens that are covered. A token is covered when it lies inside at least one of the passage's word 3-grams that also appears in a retrieved chunk. 3-grams are formed per chunk (never across chunk boundaries) and unioned over the top-k chunks. Stopwords are kept. *(Rev 3.1, decided:* plain token-set coverage gave 1.0 to a chunk holding every passage word in unrelated sentences.*)*
- **Hit@k:** 1 if any evidence passage reaches coverage ≥ τ. τ starts at 0.8 and is read from config; it is tuned in slice 1b on the coverage of known-correct and known-wrong chunks from the first baseline run (Q9).
- **Recall@k** for k ∈ {1, 3, 5, 10}, all computed from one `Retrieve` call with `k = 10` and `min_score = 0`; **MRR** = 1 / (smallest k at which Hit@k = 1), else 0; **mean coverage@k**.
- `unanswerable` items are left out of retrieval metrics.
- On fixtures where every evidence passage sits in one chunk, Recall@k and MRR must equal ranx's output.

### 7.2 Operational (slice 1b onward)

Query latency p50/p95 (measured by analytics), errors and timeouts per run; time to index the eval corpus per recipe (from first XADD to all `INDEXED`).

### 7.3 Judged (slice 6)

Correctness (pass/fail against the golden answer), groundedness (faithfulness over retrieved contexts), abstention. Temperature 0, fixed seed, structured output, 3 repeats with majority vote; judge model name and **digest** recorded.

### 7.4 Comparison (slice 1c onward)

- Only two `COMPLETE` runs with the same golden version, corpus hash and `k` are compared.
- **Flips** per k: questions hit by A and missed by B, and the reverse.
- **Exact McNemar test** on the flips: with `b` and `c` the two flip counts, the two-sided p-value is the binomial test of `b` against `n = b + c` at p = 0.5. The primary metric is Hit@5; other k are shown without a claim.
- **Implementation:** a small runtime function in analytics, verified in tests against a reference (ranx if it provides an exact McNemar, otherwise `scipy.stats.binomtest` or statsmodels `mcnemar(exact=True)`, test-only). ranx is not a runtime dependency (E4). The spec decides.
- The UI states the p-value and the question count; it never says "better" without both.

## 8. Analytics run flow

```
QUEUED -> PREPARING -> COLLECTING -> SCORING -> COMPLETE | INCOMPLETE
              |            |
              +------------+-> FAILED
```

1. **Trigger:** `POST /runs {recipe}` inserts a `QUEUED` run with its identity (recipe name, endpoint, golden version, corpus hash, analytics sha, `k`). A single dispatcher promotes the oldest `QUEUED` run to `PREPARING` when no run is active; the unique index `one_active_run` makes a double promotion impossible. Golden version and corpus hash are fixed at enqueue time, so a run measures what was current when it was asked for.
2. **PREPARING:**
   - Call `IndexStatus(eval, manifest hashes)`; record the returned fingerprint. Unreachable → `FAILED` ("recipe unreachable").
   - For each hash not yet `INDEXED`: put the bytes to the MinIO ingestion bucket at `aa/bb/<hash>` (idempotent overwrite), then XADD an ingest event with `namespace = eval`, `attempts = 0`, to the recipe's ingest stream.
   - Poll `IndexStatus` until all are `INDEXED`. On `FAILED` with `retryable = true`, or `NOT_INDEXED` with no progress within the progress window, re-XADD with `attempts` = the recipe's recorded `attempts + 1` (or analytics' last sent attempt + 1 when nothing is recorded), up to the retry cap (Q11). Because the attempt count comes from the recipe, analytics does not need to persist it across restarts. Progress (indexed / total) is written to `run.progress`.
   - `FAILED` with `retryable = false`, cap reached or readiness timeout → `FAILED` with a reason built from `IndexStatus`, such as "corpus not indexed: 2 FAILED (CORRUPT_FILE)" or "readiness timeout after 45 min" (Q11). **No queries are sent against a partial index.**
3. **COLLECTING:** for each golden question without a record, call `Retrieve(question, k, eval, min_score = 0)`, time it, and write a record (contexts or error).
4. **SCORING:** compute metrics from the stored records under the current `scorer_version`; upsert score rows.
5. **Publish:** all records without error → `COMPLETE`. Any record with an error → `INCOMPLETE` with "M/N queries errored" (Q12). Only `COMPLETE` runs are shown as results or compared.

**Resume:** on start, analytics resumes every run in `PREPARING`, `COLLECTING` or `SCORING` from its stored state. Records already present without error are skipped. For runs in `PREPARING` or `COLLECTING`, if `IndexStatus` returns a different fingerprint than the run recorded, the run is `FAILED` ("recipe config changed"). A run in `SCORING` skips this check: scoring reads only stored records, so a later config change cannot affect it.

**Re-scoring:** a new `scorer_version` re-scores stored records of `COMPLETE` runs without querying recipes (E9).

Triggers: manual from the UI (slice 1d) or API (slice 1b); automatic (slice 5, policy in Q8).

## 9. UI (extends the existing SPA, slice 1d)

A design pass (`/spartan:ux prototype`) comes first and covers every state below. The Ask view is unchanged.

- **S1 Recipes list:** name, short fingerprint, reachability, latest `COMPLETE` metrics. States: empty, loading, offline recipe with results, latest run on a stale golden version, analytics down (`503`).
- **S2 Recipe detail:** metrics card with run identity (golden version, corpus hash, `k`, analytics sha); progress through the run states; `failure_reason`; run history; "Run evaluation" button; while another run is active it queues the run and the detail shows "Queued, position N" with a cancel action. Disabled only while this recipe already has a queued or active run.
- **S3 Question drawer:** evidence coverage per k; top-k chunks with matched tokens highlighted; `unanswerable` items shown as excluded.
- **S4 Compare:** per-metric deltas, flips, McNemar p-value with question count; refuses with a reason on golden version, corpus hash or `k` mismatch.
- Center serves analytics through a `/eval/*` reverse proxy and returns `503` when analytics is down; the rest of the app is unaffected.

## 10. Failure modes (each row becomes a test)

| Where it dies or breaks | State left | What repairs it |
|---|---|---|
| **Recipe contracts and center (slice 1a)** | | |
| Eval status event reaches center | Event in status stream with `namespace = eval` | Center XACKs it without touching the DB (S17); no user document or outbox row changes |
| Status event without `namespace` (old producer) | Treated as `user` | Normal CAS path, unchanged behaviour |
| Same bytes ingested as `user` and `eval` | One hash, two namespaces | Separate registry rows and collections (S21); each namespace reports its own `INDEXED` |
| Two recipes ingest the same document | Same hash, different fingerprints | Different collections; no point overwrites |
| `Retrieve` with `k > max_k` | Request rejected | `INVALID_ARGUMENT`; analytics records the error |
| **Analytics run (slices 1b–1c)** | | |
| Analytics dies after the MinIO put, before XADD | Object in bucket, no event | Resume: `IndexStatus` shows `NOT_INDEXED`; put again (same key, same bytes) and XADD |
| Analytics dies after XADD, before readiness | Event in stream; may be indexing | Resume: polling `IndexStatus` sees the result (state is in the recipe, not in a stream analytics followed). A duplicate re-XADD is absorbed by the recipe's registry |
| Retryable `FAILED` during `PREPARING` | Recipe has a failure record | `IndexStatus` returns `FAILED, retryable`; re-XADD with recorded `attempts + 1` up to the cap; then run `FAILED` with the reason |
| Recipe records a failure, dies before publishing the status event | Failure record, no status event, entry unacked | Analytics sees `FAILED` through `IndexStatus` and does not depend on the event. The entry is reclaimed and retried as today; a newer attempt's result supersedes the record |
| Late failure for an older attempt arrives after a newer one | Recorded `attempts` is higher | Ignored (attempts only grow) |
| Non-retryable failure (`CORRUPT_FILE`, `POISON_MESSAGE`) | Failure record, `retryable = false` | No re-XADD; run `FAILED` ("corpus not indexed: 1 FAILED (CORRUPT_FILE)") |
| Recipe consumer dead, server up | `IndexStatus` answers, nothing progresses | Readiness timeout; run `FAILED`; no queries sent |
| Recipe unreachable at trigger | No progress | Run `FAILED` ("recipe unreachable") |
| Analytics dies during `COLLECTING` | Some records written | Resume; records present without error are skipped |
| Recipe goes down during `COLLECTING` | Query errors recorded | Run `INCOMPLETE` with "M/N queries errored"; not shown as results |
| Analytics dies after scoring, before `COMPLETE` | Score rows written, status `SCORING` | Resume re-scores (idempotent upsert on `(run_id, scorer_version, question_id)`), then marks `COMPLETE` |
| Two triggers race | Two `QUEUED` inserts, or two dispatchers promoting at once | Same recipe: `one_queued_per_recipe` keeps one, the second caller gets the existing run. Promotion: `one_active_run` lets only one `QUEUED → PREPARING` update succeed; the loser leaves its row `QUEUED` |
| Analytics dies with runs `QUEUED` | Queue rows in the store | On start, resume the active run (if any), then the dispatcher continues FIFO |
| Recipe config changes (new fingerprint) | New collection, new recipe identity | New runs belong to the new recipe; the old one is shown offline with its results (S20). A run in flight across the change is `FAILED` ("recipe config changed") |
| Recipe retired (retire deferred, Q3) | Index rows and collections may be deleted | Runs, records and scores stay (S20) |
| Analytics service down | Center can't proxy | Center returns `503` for `/eval/*`; the rest of the app is unaffected |
| Golden set or corpus edited between runs | Versions differ | Compare refuses with a reason; the UI flags the stale golden version |
| **Registry (slice 2)** | | |
| Center commits a registration, dies before replying | Row exists; service saw an error | Service retries; upsert on the stable key returns the same id |
| Service restarts | Same name + fingerprint | Re-registers and gets the same id; its index is still valid |
| Center DB reset or unknown id on heartbeat | Service holds a stale id | Heartbeat returns `404`; service registers again |
| Center restarts | `last_heartbeat_at` values are old | Sweeper waits one timeout after start; heartbeats refresh the values |
| **Per-service user indexing (slice 3)** | | |
| Registration committed, backfill not yet run | New service has no index or outbox rows | Backfill sweep inserts them (`ON CONFLICT DO NOTHING`) |
| Backfill dies partway through | Some pairs inserted | Next pass inserts the rest; existing pairs are untouched |
| Service stops heartbeating | Marked `UNHEALTHY` after 3 intervals | Its outbox rows are held (no retries spent); publishing resumes on the next heartbeat |
| Service heartbeats but its consumer is dead or behind | Group lag over threshold | Rows held until lag drops (backpressure); lag read via `XINFO GROUPS` (Q2) |
| Consumer group missing or lag nil | Lag unknown | Rows held (Q2) |
| Service never comes back | Held rows forever | Retire is deferred (Q3); stopgap: a `make` script deletes all registered services, and running services register again on their next start |
| Outbox worker dies after `XADD`, before marking published | Event in stream, row `CLAIMED` | Sweeper demotes; duplicate absorbed by `(hash, service_id, namespace, attempts)` |
| Status event arrives for a stale attempt | CAS matches 0 rows | Log, `XACK` |
| `document_store` rebuild in the slice 3 migration | Foreign keys on would cascade-delete outbox rows | Rebuild with foreign keys off in one transaction, then `foreign_key_check` |

Rev 2's row "user uploads bytes identical to a golden-set file" no longer applies: center never sees eval documents, so there is no interaction (the Python side is covered by the "same bytes" row above).

## 11. Slices and acceptance criteria

Slice-1-era recipes are reached through analytics config. "Health" before slice 2 means a reachability probe (`IndexStatus` with no hashes) only.

**Slice 1a: Recipe contracts**
- `namespace` in ingest and status events (schemas and fixtures).
- Python: registry on `(hash, namespace)` with the failure record (S24), one collection per namespace and fingerprint, fingerprint rule with `CHUNKER_VERSION` test, `pdf-fixed` alias for the default recipe's `user` collection.
- `Retrieve` and `IndexStatus` RPCs, `max_k` config, `namespace` on `Ask*` requests (proto design approved, section 6.4).
- `rag.tools.ingest_file` gains `--namespace`.
- Center: skips eval status events; `/ask` sends `namespace = user` to the default recipe.
- *Accept:* `ingest_file --namespace eval` indexes into the eval collection; `Retrieve` returns the top 10 with `min_score = 0`; the existing e2e suite stays green.

**Golden set** (authored in parallel with 1a)
- 20–30 reviewed evidence items. `lint` comes first: every evidence passage must reach coverage 1.0 in its own document's text as extracted by the reference extractor (`rag.adapters.parsers`). The parser version (same string as the fingerprint, §6.5) is recorded in the corpus manifest. Analytics reaches the extractor through a uv path dependency on `rag-service` in a **`golden` dependency group** used only by `lint` and `corpus text`; the analytics runtime image installs without it (rev 3.1).
- `lint` also requires each evidence passage's normalized token sequence to occur **contiguously** in its document (rev 3.1, decided).
- Matcher, golden schema and loader, corpus manifest and `lint` are built in **`services/analytics`** (uv, Python 3.13) as part of the golden set work, so slice 1b scores with the same matcher that lint uses (rev 3.1, decided).
- Markdown and text documents first; NIST PDF items only after lint passes on them.
- Corpus: `evals/corpus` (Q10, resolved). Its 40 existing questions are drafts; each item needs evidence passages.

**Slice 1b: Analytics core against recipe A**
- Golden set + `lint` and corpus manifest (delivered by the golden set work, wired into runs here), store, ingestion driver, readiness, collect, score, analytics API, resume, ranx parity tests.
- **Run outbox** (S19): triggers insert `QUEUED` runs; one dispatcher promotes FIFO with one active run at a time; one queued run per recipe (idempotent trigger); `POST /runs/{id}/cancel` for queued runs.
- *Accept:* a run reaches `COMPLETE`; two runs on an unchanged recipe give identical retrieval metrics; metrics match ranx on single-chunk fixtures; a trigger while a run is active is queued and runs after it; cancelling a queued run removes it.

**Slice 1c: Recipe B and compare**
- Compose `recipe-b` profile: a second `rag-consumer` + `rag-server` with their own config and ingest stream. It is eval-only by construction, because center only publishes user documents to the default recipe's stream.
- Several recipes in analytics config.
- `GET /compare` with flips and the McNemar p-value; refuses on golden version, corpus hash or `k` mismatch.
- *Accept:* a headless A vs B comparison. **The JTBD is met here.**

**Slice 1d: UI**
- Design pass (`/spartan:ux prototype`), center `/eval/*` reverse proxy (`503` when analytics is down), SPA screens S1–S4 (section 9).
- *Accept:* the full loop from the UI: pick a recipe, run evaluation, watch progress, see metrics when `COMPLETE`, compare two recipes.

**Slice 2: Registry and heartbeats**
- `rag_service` table, register / heartbeat / list APIs, health sweeper; both Python processes register on startup and heartbeat. Analytics reads recipes from the registry instead of config.
- **Retire is deferred (Q3, Ibrahim, 2026-12-16).** Known cost: every config change creates a new `service_id`, and dead `UNHEALTHY` services accumulate held outbox rows per user upload once slice 3 lands. Until retire lands, the `make` cleanup script (Q3) deletes all registered services; running ones register again.
- *Accept:* restart keeps the same id; a stopped service turns `UNHEALTHY` after 3 intervals and `HEALTHY` on return; center restart doesn't mark live services unhealthy.

**Slice 3: Per-service user indexing**
- `document_index` for `user` + data migration (section 6.1 risks), outbox per `(hash, service_id, namespace)`, backfill sweep, per-service streams with an hours-sized cap, holding (unhealthy or lag over threshold), status consumer keyed on `(hash, service_id, namespace, attempts)`. `GET /documents` and `ResolveUploads` move to `document_index`.
- *Accept:* a second service registering gets every existing user document indexed; stopping one service holds only its rows while the other keeps indexing; the slice 3 rows in section 10 pass; mutation check: removing the `claimed_by` fence or the hold condition turns a test red.

**Slice 5: Automatic runs**
- A fingerprint worker in analytics (Q8) enqueues a run into the existing run outbox (from slice 1b) for every fingerprint not yet covered. Golden-set-change triggers are deferred.
- *Accept:* registering a service with a new config fingerprint leads to a `COMPLETE` run with no manual steps.

**Slice 6: Judge, calibration and CI gate**
- DeepEval + Ollama judge with calibration (E5, E6), significance for judged metrics, pytest CI gate, golden set grown to 80–120 items.
- *Accept:* as in rev 1: calibration report; a deliberately broken retriever is flagged as significantly worse and turns the gate red; a no-op change stays green.

Rev 2's slice 4 (UI) is now slice 1d; rev 2's slice 5 comparison moved to 1c.

## 12. Open questions (spec recommends, Ibrahim decides)

- **Q1.** *Resolved (Ibrahim, 2026-12-16):* 10 s heartbeat interval, 30 s timeout (3 missed intervals, S3).
- **Q2.** *Resolved (Ibrahim, 2026-12-16):* center reads lag via `XINFO GROUPS`, holds when the group is missing or lag is nil, and validates `lag_threshold + batch_size < MAXLEN` (section 6.2). The threshold value itself is set in the slice 3 spec.
- **Q3.** *Deferred (Ibrahim, 2026-12-16).* Retiring a service: a manual `RETIRED` status that stops backfill and releases or blocks its held rows; cleanup of its index rows and Qdrant collections; never its eval results (S20). Stopgap (decided): this is a POC, so a script runnable via `make` deletes all registered services (and their held rows); it is acceptable that running services register again on their next start (section 10).
- **Q4.** *Resolved:* the fingerprint covers the index only (S22, rule in section 6.5).
- **Q5.** *Resolved:* `Retrieve` and `IndexStatus` unary RPCs on `RagEngineService` (S23). Proto design approved in rev 3.1 (section 6.4).
- **Q6.** *Resolved, reframed:* querying from the UI already works through `/ask`; it goes to a default recipe (S18). Eval recipes are not queryable by users in v1.
- **Q7.** *Resolved:* extend the existing React SPA (S15).
- **Q8.** *Resolved (Ibrahim, 2026-12-16), slice 5:* a worker in the analytics service ensures every new fingerprint gets an eval run. Runs go through a **run outbox** in the analytics store, and only one entry is processed at a time (consistent with S19). Triggering on a golden-set change is **deferred**. Details, *resolved (Ibrahim, 2026-12-16)*: (a) a fingerprint counts as covered when it has a `COMPLETE`, active or queued run under the current golden version and corpus hash, so the worker never queues a duplicate; (b) a `FAILED` or `INCOMPLETE` automatic run is not retried automatically, to avoid loops against a broken recipe, and a manual run retries it; (c) *resolved:* a manual trigger while a run is active is queued in the run outbox (S19); the run outbox therefore arrives in slice 1b, and slice 5 only adds the fingerprint worker as a second producer.
- **Q9.** *Resolved or deferred (Ibrahim, 2026-12-16):* Python packaging is **uv**. Hardware is a local MacBook Air M4 running Ollama with the Qwen3 embedding model (`qwen3-embedding:4b`). Judge model *resolved:* **`gpt-oss-20b` on local Ollama** (about 16 GB; `gpt-oss-120b` needs roughly 60–65 GB, more than a MacBook Air M4 offers, and running it on Groq would break E5's local, no-cost judge). The judge model digest is recorded per run (section 7.3). τ and tokenization *resolved (rev 3.1)*: τ starts at 0.8 and is tuned in slice 1b on real retrieved chunks; coverage is counted through matched word 3-grams (§7.1). CI gate parameters *deferred to the slice 6 spec (Ibrahim, 2026-12-16)*: they need run-to-run variance from slice 1b, judge calibration and the grown golden set before sensible values can be set.
- **Q10.** *Resolved (Ibrahim, 2026-12-16):* reuse `evals/corpus` (NIST CSF 2.0 PDF, Jekyll and Hyde, Rust ownership, Kubernetes pods; licences already recorded in its README). Ibrahim will revisit its 40 questions as drafts for the golden set; each needs evidence passages. E10's FRR and SR Linux docs are reconsidered for slice 6.
- **Q11.** Retry cap *resolved (Ibrahim, 2026-12-16):* 3, matching the recipe's `[ingestion].max_attempts`. Progress window and readiness timeout *resolved (rev 3.1)*: both configurable, starting at a 10 min progress window and a 45 min readiness timeout. Measure the NIST PDF's indexing time on the M4 in slice 1b, then set the window to about 2× the slowest document and the timeout to about 1.5× the whole corpus.
- **Q12.** *Resolved (Ibrahim, 2026-12-16):* any error → `INCOMPLETE`. With ~30 questions, one missing record changes recall by about 3 points.
- **Q13.** *Resolved (Ibrahim, 2026-12-16):* the recipe records the last failure per `(hash, namespace)` and `IndexStatus` returns it (S24). Rejected alternative: analytics runs its own consumer group on `ingest.status`. That would survive restarts too (Redis keeps a group's position), but it duplicates center's status worker in Python, gives readiness a second source, and depends on the status stream's `maxlen` not trimming past the group. Revisit when external sidecar recipes arrive (slice 2 onward), because then each sidecar must implement the failure record.

## 13. Out of scope

Auth, several instances per service key, a streaming query UI per recipe, user questions to non-default recipes, production monitoring, tracing UI, multi-turn evaluation, fine-tuning, evaluation on client or proprietary data.
