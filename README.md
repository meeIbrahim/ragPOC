# Pucho (ragPOC)

Pucho ("ask" in Urdu) is a document question-answering proof of concept. You upload PDF, text or
Markdown files in a browser, watch them get indexed, and ask questions. The answer streams back
with its sources.

It is two independent services that meet only at written contracts:

- **Go center** (`services/center`): HTTP API, uploads through presigned MinIO URLs, content
  hashing, a transactional outbox to Redis Streams, the status consumer, and the Ask proxy (gRPC to
  SSE). It also serves the web UI.
- **Python RAG service** (`services/rag-service`): an ingest consumer (parse, chunk, embed with
  Ollama, store in Qdrant) and a gRPC server that retrieves and answers with Groq.
- **Web UI** (`services/web`): a Vite + React + TypeScript single-page app, served by Go from the
  same origin.

```mermaid
flowchart LR
    Browser["Browser (Pucho SPA)"] -->|"REST + SSE"| Go["Go center<br/>SQLite"]
    Browser -->|"presigned PUT"| MinIO[("MinIO")]
    Go --> MinIO
    Go -->|"ingest.docs"| Redis[["Redis Streams"]]
    Redis -->|"ingest.docs"| Consumer["rag.consumer"]
    Consumer -->|"ingest.status"| Redis
    Redis -->|"ingest.status"| Go
    Consumer --> MinIO
    Consumer --> Qdrant[("Qdrant")]
    Go -->|"gRPC AskStream"| Server["rag.server"]
    Server --> Qdrant
    Consumer --> Ollama["Ollama (host)"]
    Server --> Ollama
    Server --> Groq["Groq API"]
```

Delivery is at-least-once with idempotent consumers. Full diagrams (data model, flows, state
machines, crash windows) are in [docs/architecture.md](docs/architecture.md).

## Data rule

Questions and retrieved chunks are sent to Groq, an external service. Use only public or synthetic
documents, such as `evals/corpus/` and `demo/pucho-demo.pdf`. Never upload client or personal files.

## Prerequisites

- Docker with compose
- [Ollama](https://ollama.com) running on the host, with the embedding model pulled:
  `ollama pull qwen3-embedding:4b`
- A Groq API key, exported in your shell only. Never write it to a file in git.
- For local development and tests: Go, `uv` (Python), Node and npm.

## Run it

```sh
GROQ_API_KEY=... make stack   # the whole system in containers; UI at http://localhost:8080
make demo                     # scripted demo against the running stack (see docs/demo.md)
make down                     # stop the stack, keep its data
make demo-reset               # delete this checkout's stack data after you type `reset`
```

The compose project is named after the checkout folder, and only one stack can run at a time
because it binds fixed ports on `127.0.0.1`: 8080 (center and UI), 8090 (analytics), 50051 (recipe A
gRPC), 50052 (recipe B gRPC), 9000/9001 (MinIO API/console), 6333 (Qdrant) and 6379 (Redis). To work
on the UI with hot reload against the running
stack: `cd services/web && npm run dev`, then open http://localhost:5173.

## Test

| Command | What it runs |
| --- | --- |
| `make test` | Go unit tests (`-race`), Python `pytest`, web tests and type-checked build |
| `make test-integration` | Go and Python tests against real Redis, Qdrant, MinIO and the gRPC server |
| `make e2e` | The full system in compose with stubbed ingest modes |
| `make e2e-faults` | Failure injection: Redis outages, killed workers, concurrent duplicates |
| `make eval` | Retrieval eval over `evals/corpus` (hit@k; no Groq calls) |

### Slice 1d UI acceptance

`make web-acceptance` drives the Evaluation tab in a real browser (Playwright, chromium) against
a running stack with recipe B:

```sh
GROQ_API_KEY=... make stack-b
make web-acceptance
```

It runs recipe A, queues recipe B behind it, waits for both to complete, opens a question,
compares the two runs, then stops analytics to check the Evaluation tab's unavailable state and
starts it again. Expect about 10 to 15 minutes on cold indexes. The first run downloads the
pinned chromium build. Run it from the checkout whose stack is up: it controls that compose
project's analytics container. If the run is interrupted while analytics is stopped, start it
with `docker start <id>` (the id is in the failure message) or rerun `make stack-b`. The HTML
report is written to `services/web/playwright-report/`.

## Host dev loop

`make up` starts only MinIO, Redis and Qdrant. Then `make go_migrate` (SQLite and buckets),
`make run_migrations` (Python SQLite and the Qdrant collections; the only step that creates them), `make run_worker` and
`make run_server`. See [services/rag-service/README.md](services/rag-service/README.md).

## Repository layout

| Path | Contents |
| --- | --- |
| `services/center` | Go service: `cmd/api`, `internal/*`, SQLite `migrations` |
| `services/rag-service` | Python service: `rag.consumer`, `rag.server`, adapters, tools |
| `services/analytics` | Python analytics service: golden set tooling, eval runs, scoring, compare API |
| `services/web` | Web UI source |
| `protos/rag/v1` | gRPC contract (`RagEngineService`) |
| `contracts/events` | Event JSON schemas and golden fixtures shared by both services |
| `deploy` | Compose, e2e and fault-test configs |
| `config.toml` | Shared config for the host dev loop |
| `evals` | Eval corpus, manifest and frozen golden set (`golden.jsonl`) |
| `scripts` | e2e, demo and reset scripts |
| `docs` | PRD, architecture, design decisions, demo runbook |

## Docs

- [docs/architecture.md](docs/architecture.md): system, deployment, data model, flows, state
  machines, crash windows
- [docs/design-decisions.md](docs/design-decisions.md): key decisions, their reasoning, and lessons
- [docs/rag-poc-prd.md](docs/rag-poc-prd.md): requirements, contracts, phases and backlog (the
  source of truth)
- [docs/rag-eval-prd.md](docs/rag-eval-prd.md): multi-service RAG and analytics PRD (rev 3.1),
  slices 1a to 6
- [docs/spikes/](docs/spikes/): spike results
- [docs/demo.md](docs/demo.md): demo runbook

## Status

Phases 0 to 4 of the system PRD are done: walking skeleton, real RAG with an eval (40/40 at rank 1),
hardening and fault e2e, the UI backend, and the web UI. Open system items are the PRD section 8
backlog, led by reconciling documents stuck in `PROCESSING` (B2) and dead-letter replay (B1).

Slice 1 of the eval PRD (`docs/rag-eval-prd.md`) is done on `rag_eval` (2026-12-31):

- 1a recipe contracts: `Retrieve` and `IndexStatus` RPCs, `eval` namespace, config fingerprint.
- Golden set v1: 25 reviewed items, frozen 2026-12-22.
- 1b and 1c analytics: eval runs against recipes A and B, retrieval scoring, compare with flips
  and exact McNemar.
- 1d UI: Evaluation screens S1 to S4 behind the center `/eval/*` proxy, proven by
  `make web-acceptance`.

Next are slice 2 (service registry and heartbeats), 3 (per-service user indexing), 5 (automatic
runs) and 6 (judge, calibration and CI gate). Epics and feature specs live in `.planning/`.
