# rag_eval: system overview

Status: as built on branch `rag_eval` (trunk for eval work, about 316 commits ahead of `main`), 2026-12-31.
Sources: `docs/rag-eval-prd.md` (rev 3.1), `.planning/epics/rag-eval-*.md`, `docker-compose*.yml`, `deploy/*.toml`,
`Makefile`, `scripts/`. Where code and spec disagree, this page follows the code and lists the gap in
[section 11](#11-code-vs-spec-discrepancies). The pre-eval baseline is `docs/architecture.md` (unchanged).

Diagrams (SVG rendered from the linked D2 sources, in `diagrams/`):
[context](diagrams/system-context.d2), [containers](diagrams/system-containers.d2),
[eval flow](diagrams/system-eval-flow.d2), [slices](diagrams/system-slices.d2),
[before/after](diagrams/system-before-after.d2).

## 1. Purpose and job to be done

The baseline RAG pipeline (Pucho: upload documents, ask questions) was a black box with one hard-wired
RAG service. The eval feature answers one question with numbers:

> When I change a RAG recipe (chunking, embedding, retrieval), I want to see its retrieval quality next to
> the baseline on a fixed golden set, so I can keep or drop the change.

Delivered scope is **retrieval quality only**: Hit@k, Recall@k, MRR, mean coverage@k, latency p50/p95, time to
index, plus per-question flips and an exact McNemar test between two runs. The JTBD was met headless at slice 1c
and in the browser at slice 1d. Judged metrics (correctness, groundedness) are not built.

## 2. Glossary

| Term | Meaning |
|---|---|
| **Recipe** (= "service") | One RAG configuration: a `rag-consumer` plus a `rag-server` sharing one config, identified by name and config fingerprint. A is the default (1000/150 chunks); B is eval-only (500/75). |
| **Namespace** | `user` or `eval`. Travels in ingest events, status events and gRPC calls; missing = `user`. Each namespace has its own registry rows and Qdrant collection, so eval documents never mix with user uploads. |
| **Fingerprint** | 12-hex-char sha256 of canonical JSON of the index-affecting config (chunk size/overlap, embedding model and dim, query instruction, `CHUNKER_VERSION`, parser versions). `k` and `min_score` are not part of it. Recipe A's is `c988179ffe06` (spike). Collection name: `<prefix>-<fingerprint>-<namespace>`. |
| **Golden set** | `evals/golden.jsonl`, v1 frozen 2026-12-22: 25 reviewed items (21 answerable, 4 unanswerable). Item = question, golden answer, evidence passages (`doc_hash` + verbatim text); any one passage counts. |
| **Corpus manifest** | `evals/corpus-manifest.json`: path, doc hash, source, licence, title, text hash per document (NIST CSF PDF, Jekyll and Hyde, Rust ownership, Kubernetes pods). Its hash is the run's `corpus_hash`. |
| **Run** | One evaluation of one recipe: identity (recipe, fingerprint, golden version, corpus hash, `k`, analytics git sha) plus state `QUEUED, PREPARING, COLLECTING, SCORING, COMPLETE / INCOMPLETE / FAILED`. |
| **Run outbox** | The `QUEUED` rows in the analytics store. Only one run is active globally; a trigger while one runs is queued (FIFO), one queued run per recipe. |
| **Coverage / hit** | Share of an evidence passage's normalized tokens lying in word 3-grams that also appear in the top-k retrieved chunks (unioned per chunk). Hit@k = coverage >= tau for any passage. |
| **tau** | Coverage threshold, 0.8 (`[matcher].tau`). Spike showed Hit@5 flat over 0.6 to 0.9 on v1. |
| **Recall@k, MRR** | From one `Retrieve(k=10, min_score=0)` call per question; k in 1, 3, 5, 10. MRR = 1 / first k with a hit. |
| **Flip** | A question hit by one recipe and missed by the other at a given k. |
| **McNemar (exact)** | Two-sided binomial test of the discordant counts (b, c) at p = 0.5 on Hit@5 flips; reported with n. With v1 (21 answerable) B can never be shown significantly better than A, only worse. |
| **Scorer version** | Constant stamped on score rows; COMPLETE runs missing the current version are re-scored at startup from stored records (collect and score are separate stages). |
| **Readiness** | PREPARING step: analytics puts eval docs in MinIO, XADDs events, polls `IndexStatus` until all `INDEXED`. |

## 3. System context

![System context](diagrams/system-context.svg)

Actors: the **evaluator** (runs and compares recipes in the Evaluation tab) and the **document user** (Ask tab,
unchanged). The SPA is served by center. Center never stores eval documents and only talks to recipe A for user
questions. Analytics owns its own store, drives eval ingestion directly and queries each recipe over gRPC.
External: host Ollama (embeddings, shared by all recipes) and Groq (answer generation, Ask path only;
`Retrieve` makes no LLM call). Source: [system-context.d2](diagrams/system-context.d2).

## 4. Container view

![Containers](diagrams/system-containers.svg)

Source: [system-containers.d2](diagrams/system-containers.d2). All published ports bind `127.0.0.1`.

| Compose service | Profile | Port (host) | depends_on | Volumes | Config |
|---|---|---|---|---|---|
| `minio` | always | 9000 (API), 9001 (console) | none | `./ingestion_docs/data` | env (local dev creds) |
| `qdrant` | always | 6333 | none | `./qdrant_data` | none |
| `redis` (7.4, `--proto-max-bulk-len 16 MB`) | always | 6379 | none | none | none |
| `center-migrate` (one-shot) | `app` | none | minio healthy | `center_db` | `deploy/config.compose.toml` |
| `rag-migrate` (one-shot) | `app` | none | qdrant healthy | `rag_db` | `deploy/config.compose.toml` |
| `center` (Go API + SPA + `/eval` proxy) | `app` | 8080 | center-migrate done, redis healthy | `center_db` | `deploy/config.compose.toml` |
| `rag-consumer` (recipe A ingest) | `app` | none | rag-migrate done, redis healthy | `rag_db` | `deploy/config.compose.toml`; `RAG_STUB_MODE` empty = real |
| `rag-server` (recipe A gRPC) | `app` | 50051 | rag-migrate done | `rag_db` | `deploy/config.compose.toml`; `GROQ_API_KEY` from shell env |
| `analytics` (HTTP API, executor) | `app` | 8090 | center-migrate done, minio, redis healthy | `analytics_db`, `./evals` (ro) | `deploy/analytics.compose.toml`; MinIO creds via env; `GIT_SHA` build arg |
| `rag-migrate-b` (one-shot) | `recipe-b` | none | qdrant healthy | `rag_db_b` | `deploy/config.recipe-b.toml` |
| `rag-consumer-b` | `recipe-b` | none | rag-migrate-b done, redis healthy | `rag_db_b` | `deploy/config.recipe-b.toml` |
| `rag-server-b` | `recipe-b` | 50052 -> 50051 | rag-migrate-b done | `rag_db_b` | `deploy/config.recipe-b.toml`; `GROQ_API_KEY` |
| `e2e` (Go test binary) | `e2e` | none | center healthy | `center_db` | `deploy/config.e2e.toml` (override) |
| `blackhole` (TCP sink) | `app`, faults override only | none | none | none | none |

Notes:
- There is no separate web container: the SPA is built into the `center` image (`additional_contexts: web`) and
  served from `/srv/web` (`[go.ui].static_dir`).
- Single default compose network; services reach each other by name. Ollama runs on the **host**
  (`host.docker.internal`); it is not in compose.
- Analytics does **not** wait for `rag-server`: a recipe that is down shows as unreachable in `GET /recipes` and
  fails its run with a reason.
- `docker-compose.e2e.yml` (project `ragpoc-e2e`) swaps bind mounts for named volumes, drops published ports and
  uses `config.e2e.toml`. `docker-compose.faults.yml` (project `ragpoc-p1faults`) does the same with
  `config.faults*.toml` plus the `blackhole` service. Neither starts analytics or recipe B.
- Streams: `ingest.docs` (recipe A, group `rag-pdf-fixed`), `ingest.docs.recipe-b` (group `rag-recipe-b`),
  `ingest.status` (shared, group `center-status`, center is the only consumer).

## 5. Recipe A vs recipe B

`config.recipe-b.toml` is a copy of `config.compose.toml`; a test (`services/analytics/tests/test_recipe_b_config.py`)
fails on any difference beyond these keys:

| Key | Recipe A | Recipe B |
|---|---|---|
| `[rag].chunk_size` / `chunk_overlap` | 1000 / 150 | 500 / 75 |
| `[rag].collection_prefix` | `pdf-fixed` | `recipe-b` |
| `[redis].stream` | `ingest.docs` | `ingest.docs.recipe-b` |
| `[redis].consumer_group` | `rag-pdf-fixed` | `rag-recipe-b` |
| `[rag_grpc].host` | `rag-server` | `rag-server-b` |
| Registry volume | `rag_db` | `rag_db_b` |
| Host gRPC port | 50051 | 50052 |
| Serves users | yes (default recipe for `/ask`, namespace `user`) | no: eval-only |
| Fingerprint | `c988179ffe06` | `18285e2cd920` (computed from config; chunking differs) |

Both share the embedding model (`qwen3-embedding:4b`, dim 2560), `min_score` 0.38 for Ask, and the host Ollama.
Center publishes user documents to A's stream only and skips B's eval status events.

## 6. End-to-end eval flow

![Eval flow](diagrams/system-eval-flow.svg)

Source: [system-eval-flow.d2](diagrams/system-eval-flow.d2).

1. The evaluator picks a recipe in the Evaluation tab and clicks **Run evaluation**.
2. SPA `POST /eval/runs {recipe}`; center proxies to analytics (`503` if down, `504` after 15 s).
3. Analytics inserts a `run` row with its identity; `PREPARING` if nothing is active, else `QUEUED` with position.
   `one_active_run` and `one_queued_per_recipe` indexes enforce the rules.
4. The dispatcher promotes the oldest `QUEUED` run when no run is active.
5. PREPARING: `IndexStatus(eval, manifest hashes)` returns the recipe fingerprint (recorded; unreachable = `FAILED`).
6. For each hash not `INDEXED`: put the bytes at `aa/bb/<hash>` in the ingestion bucket, then XADD an ingest event
   (`namespace=eval`, `attempts=n`) to the recipe's stream.
7. The recipe consumer fetches the object, parses, chunks, embeds (Ollama), upserts into `<prefix>-<fp>-eval`, writes
   its registry (or a failure record) and publishes a status event. Center acknowledges it without touching its DB.
8. Analytics polls `IndexStatus` until all are `INDEXED`; on retryable `FAILED` or no progress it re-XADDs with
   attempts + 1 (cap 3). Non-retryable failure, cap or timeout = `FAILED` with a reason; no queries run on a partial index.
9. COLLECTING: for every golden question without a clean record, `Retrieve(question, k=10, eval, min_score=0)`;
   latency is measured by analytics and a record is upserted. Three consecutive unreachable errors fail the run.
10. SCORING: coverage matcher (tau 0.8, 3-grams) gives Hit/Recall@k, MRR, coverage; `unanswerable` items are excluded.
    Scores are upserted per `(run, scorer_version, question)`.
11. Status becomes `COMPLETE`, or `INCOMPLETE` ("M/N queries errored"). Only `COMPLETE` runs are compared.
12. The SPA polls `GET /eval/runs/{id}` for progress and metrics, and `/eval/runs/{id}/questions` for the drawer.
13. The evaluator runs recipe B the same way (queued behind A if A is still active).
14. `GET /eval/compare?a=&b=` (run ids) returns deltas, flips per k and the McNemar p-value with n; `409` with a
    reason if golden version, corpus hash or `k` differ.

Crash behaviour: all state is in the analytics store and the recipe's index, so a restart resumes `PREPARING`,
`COLLECTING` and `SCORING` runs (a changed fingerprint fails the run with "recipe config changed").

## 7. Slice delivery map

![Slices](diagrams/system-slices.svg)

Source: [system-slices.d2](diagrams/system-slices.d2). Merge dates from `git log --merges main..rag_eval`.

| Slice / epic | What it delivered | Key merge commits | Dates |
|---|---|---|---|
| **1a** Recipe contracts (epic `rag-eval-recipe-contracts`, 9 features) | proto `Retrieve`, `IndexStatus`, `namespace`; event `namespace`; fingerprint; registry on `(hash, namespace)` with failure record; one collection per namespace and fingerprint with `pdf-fixed` alias; center skips eval status events; tools (`ingest_file --namespace`, `reset_index`) | 49af546 (proto) ... 368700f (acceptance) | 12-16 to 12-17 |
| **Golden set v1** (epic `rag-eval-golden-set`, 11 features) | `services/analytics` scaffold, corpus manifest, matcher, schema, `lint`, authoring workflow, items for k8s, Rust, Jekyll, NIST, unanswerables; freeze v1 (25 items) | ef1da28 ... 2524af8 (freeze) | 12-17 to 12-22 |
| **Spike (#0)** | Index time (corpus 253 s warm), determinism (bit-identical), ceiling (Hit@5 18/21) | 7b43429 | 12-22 |
| **1b** Analytics core vs A (epic `rag-eval-retrieval-e2e` #1-#9) | store and migrations, recipe client, ingest driver, readiness, collect, score (ranx parity), executor + run outbox + cancel + resume, HTTP API, analytics in compose; acceptance script `scripts/acceptance/slice_1b.py` | fd1629e, da9caba, cb97b48, ef0358f, f936ff1, 2a37544, 6b2f313, 06e0787, **e51c389** | 12-24 to 12-29 |
| **1c** Recipe B + compare (#10-#11) | `recipe-b` profile and config, multi-recipe analytics config, `/compare` with flips and exact McNemar; `slice_1c.py` acceptance. **JTBD met (headless)** | 6e79b29, **2370d97** | 12-29 |
| **1d** UI (epic `rag-eval-ui`, #0-#8) | design pass, center `/eval/*` proxy, analytics UI API additions, SPA shell, S1 recipes, S2 run control, questions list and S3 drawer, S4 compare, Playwright acceptance (`make web-acceptance`) | 4cc9efc, ef53695, 63a54dd, 7dffb81, b03e2dc, 64c17f1, 48567c9, **211e59d**; epic closed c1cc263 | 12-30 to 12-31 |

## 8. Not built yet

| Slice | Scope (PRD section 11) | Why it matters |
|---|---|---|
| **2** Registry and heartbeats | `rag_service` table, register/heartbeat/list APIs, health sweeper; recipes register themselves; analytics reads recipes from the registry. Retire is deferred (Q3). | Today recipes are listed statically in `analytics.toml`. |
| **3** Per-service user indexing | `document_index` keyed `(hash, service_id, namespace)`, outbox per service, backfill sweep, per-service streams with holding, status consumer keyed by service. | Today center publishes user docs to recipe A only; B never sees user uploads. |
| **5** Automatic runs | Fingerprint worker in analytics enqueues a run for each uncovered fingerprint (reuses the 1b run outbox). | Runs are manual only. |
| **6** Judge, calibration, CI gate | DeepEval + local `gpt-oss-20b` judge, calibration against 30 hand grades, judged-metric significance, pytest CI gate, golden set grown to 80-120. | No correctness or groundedness metrics yet; golden v1 has too few items for significant B-over-A results. |

Also open: the two "Across both" criteria on epic 3; auth (out of scope by decision); Ollama is still outside compose (backlog B5).

## 9. Key decisions (locked in PRD rev 3 / 3.1)

| # | Decision | Reason |
|---|---|---|
| S6, S21 | Namespaces `user` / `eval`; one Qdrant collection per namespace and fingerprint; registry keyed `(hash, namespace)` | Eval must not mix with user data; same bytes can live in both |
| S12 | Analytics is a separate service with its own store; UI reaches it through center's `/eval/*` proxy | Own lifecycle; center stays the single entry point |
| S13, S23 | Analytics queries recipes directly via new `Retrieve` (no LLM, explicit `k`, `min_score`) and `IndexStatus` RPCs | Ask path uses a fixed top_k and calls the LLM |
| S16 | Analytics drives eval ingestion itself (MinIO put + XADD + `IndexStatus`); center never stores eval docs | Avoids same-bytes conflict and presigned-URL problems |
| S17 | Center XACKs `namespace=eval` status events without DB writes | An eval event could mark a user document `INDEXED` |
| S19 | One active run globally; further triggers queue FIFO; cancel deletes a queued row | Recipes share one host Ollama |
| S20 | Results outlive recipes | Comparing to old recipes is the point |
| S22 | Fingerprint covers the index only, not `k` or `min_score` | Query parameters belong to a run |
| S24 | Recipe records last ingest failure per `(hash, namespace)`; `IndexStatus` returns it | Readiness survives analytics restarts |
| E3 | Deterministic matching: normalized 3-gram coverage, tau 0.8 | Free, reproducible |
| E8 | Per-question flips and exact McNemar from slice 1c | Small differences on about 20 questions are noise |
| E9 | Collect and score are separate stages | Re-score old runs without re-querying |
| E4 | ranx and scipy are test-only references | Heavy runtime dependencies |
| Decision 2 | Analytics store is SQLite WAL, plain numbered SQL migrations; FastAPI + uvicorn | Match center, few dependencies |
| Decision 10 | Recipe B = 500/75 chunking, same embedding model | Index-level change with comparable latency |

## 10. How to run

A Groq API key is required as the shell environment variable `GROQ_API_KEY` (never write it to a file). Ollama must
run on the host with `qwen3-embedding:4b` pulled.

| Goal | Command |
|---|---|
| Whole stack, recipe A + analytics | `GROQ_API_KEY=... make stack` (UI on `localhost:8080`, analytics on `:8090`) |
| Stack plus recipe B | `GROQ_API_KEY=... make stack-b` (B gRPC on `:50052`) |
| Stop (always includes recipe B) | `make down` |
| Delete this checkout's stack data | `make demo-reset` (asks you to type `reset`) |
| Scripted Ask demo | `make demo` |
| UI acceptance in a browser (needs `stack-b` up; 10-15 min cold) | `make web-acceptance` |
| Headless acceptance | `scripts/acceptance/slice_1b.py`, `slice_1c.py` against a running stack |
| Unit tests (Go, Python, analytics, web) | `make test` (includes `proto-check`) |
| Analytics tests only | `make test-analytics` |
| Integration tests (throwaway MinIO) | `make test-integration` |
| Compose e2e / fault e2e | `make e2e`, `make e2e-faults` (isolated project, stub ingest) |
| Host dev loop | `make up`, `make go_migrate`, `make run_migrations`, `make run_worker`, `make run_server`, `make run_analytics` |
| Golden-set tools | `uv run --project services/analytics analytics golden lint` (see `evals/golden.README.md`) |
| Regenerate gRPC stubs | `make grpc-generate` |

Do not run `make run_analytics` next to `make stack`: both bind 8090.

## 11. Code vs spec discrepancies

- **Readiness timings.** PRD Q11 says 10 min progress window and 45 min readiness timeout. The spike and epic
  Decision 1 amendment propose 5 min and 7 min. `deploy/analytics.compose.toml` has `progress_window_s = 300` and
  `readiness_timeout_s = 480` (8 min). Code wins.
- **`Retrieve` deadline.** `[run].retrieve_deadline_s = 75`; the spike script used 120 s.
- **Analytics start order.** Epic feature #9 lists a dependency on `rag-server`; compose does not (by design D2).
- **Stub location.** Epic text first put analytics stubs in `src/generated`; they live in `src/analytics/generated`
  (epic Decision 5 amendment).
- **Collection creation.** PRD 6.5 first says collections are created at startup; amended (D1): only
  `make run_migrations` / `rag-migrate` creates them, consumer and server only check.
- **README.** "Only one stack at a time (ports 8080, 9000, 50051)" omits 8090 and 50052.
- Pending verification: the recipe B fingerprint value was not read from a running stack; the web UI
  internals and analytics store schema are covered by other documents.
