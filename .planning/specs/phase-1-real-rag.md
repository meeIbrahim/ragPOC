# Spec: Phase 1 — Real Basic RAG Service

**Created**: 2026-10-23
**Status**: draft (amended by `/spartan:think`, 2026-10-23)
**Author**: Muhammad Ibrahim
**Epic**: RAG POC (`docs/rag-poc-prd.md` is the epic; this spec is its Phase 1, section 7)
**Source of truth**: `docs/rag-poc-prd.md` rev 2. Where this spec and the PRD differ, the PRD wins, except for the decisions in "Decisions Taken in This Spec".
**Builds on**: Phase 0 (PR "Feature/phase 0 walking skeleton", merged 2026-10-23). Branch `feature/phase-1-real-rag` from an up-to-date `main`.

---

## Problem

Phase 0 proved the event pipe, but the Python consumer is a stub. No document is fetched, parsed, embedded or stored in Qdrant, and nothing can be queried. The gRPC contract (`Ask`, `AskStream`) has no server, and Groq generation has never run. There is no evidence that retrieval returns the right document. So the POC cannot answer a question about an uploaded document yet (PRD 1.2, first objective).

## Goal

A standalone Python RAG service (no Go needed) meets every PRD Phase 1 "Done when" item:
- `.pdf`, `.txt` and `.md` files ingested with `python -m rag.tools.ingest_file` reach `INDEXED`.
- The files can be queried with `grpcurl` (`Ask`, `AskStream`), and sources carry the hash and filename.
- Failure classes, timeouts, watchdog and poison behave as specified.
- A retrieval eval puts the expected hash in the top-k for at least 8 of 10 questions per document.
- The Phase 0 `make e2e` still passes unchanged.

## User Stories

- As the **owner**, I want to ingest a PDF, text or Markdown file with one command and ask questions about it over gRPC, with a streamed answer and its sources, so I can judge the RAG quality myself.
- As the **owner**, I want a repeatable retrieval eval with a pass bar, so I can tell whether a later change to chunking, the prompt or the model makes retrieval better or worse.
- As the **coding agent on Phase 3**, I want a working `AskStream` with the final proto (`document_ids`, `Source.filename`) and the L16 message shape, so the Go proxy only maps messages to SSE.

## Current State (after Phase 0, `main` 2026-10-23)

| Area | State |
|---|---|
| Transport | `rag.transport.stream_consumer` (group at `0`, `<host>/ingest/<uuid>`, recovery pass, poison, cleanup), `status_publisher`, `watchdog` (`Deadline`, exit after `job_timeout + watchdog_grace`). Tested. Reused unchanged. |
| Ingest seam | `rag.ingest.outcome`: `Processor.process(event, deadline) -> Indexed \| Failed`; `run_job` classifies `PermanentError`/`TransientError`/uncaught. `rag.ingest.errors` exists. Only `StubProcessor` implements it. |
| Entry point | `python -m rag.consumer` **requires** `--mode`/`RAG_STUB_MODE` (exit 2 without). No `rag.server`, no `rag.tools`. |
| Config | Python `RagConfig` has `top_k`, `chunk_size=0`, `chunk_overlap=0`, `embedding_dim=4096`, `call_timeout`. No Ollama URL, no prompt, no score threshold. Go `RAGConfig` mirrors `[rag]` and warns on unknown keys. |
| Qdrant | Migration creates `pdf-fixed` (4096, cosine). **No payload index on `hash`.** |
| SQLite | `indexed_documents(hash PK, filename, object_path, chunk_count, indexed_at)` created by migration; nothing writes it. |
| Proto | `rag.proto` lacks `document_ids` and `Source.filename`; `src/generated/` is empty. |
| Dependencies | `pypdf`, `ollama`, `qdrant-client`, `minio`, `grpcio`, `grpcio-reflection`, `langchain-text-splitters` present. `groq` missing. |
| Compose | `rag-consumer` runs the stub (`RAG_STUB_MODE` default `indexed`). No `rag-server`. No Ollama service (B5). |

## Requirements

### Must Have

**R0. Day-0 spike (before any build task; throwaway, not committed)** (D12)
- Time `qwen3-embedding` on the host Ollama: chunks/sec at batch 8, 16 and 32 on 1000-char chunks, plus the cold-load time after idle.
- Dump the `pypdf` text of the candidate eval PDF. Read it for column mixing, broken ligatures and hyphenation.
- Record the results in the plan's build notes. They set `embed_batch_size` and confirm that `job_timeout=15m` covers a 50 MB file; if not, report it, and do not change `max_file_bytes` silently. If the PDF text is bad, they change the PDF pick.

**R1. Config (`config.toml`, `deploy/*.toml`, Python `config_reader`, Go `internal/config`)**
- New keys:

  ```toml
  [ollama]
  url="http://localhost:11434"          # deploy/config.compose.toml: http://host.docker.internal:11434

  [rag]
  chunk_size=1000                       # characters; was 0
  chunk_overlap=150                     # was 0
  top_k=5
  min_score=0.0                         # Qdrant score_threshold; 0.0 = no threshold until the eval sets it
  embed_batch_size=16                   # chunks per Ollama call; deadline checked between batches
  query_instruction="Given a question, retrieve passages from documents that answer it"
  reasoning_effort="low"                # low | medium | high
  max_query_chars=2000                  # longer query -> INVALID_ARGUMENT (A9)
  max_document_ids=100                  # more ids -> INVALID_ARGUMENT (A9)
  system_prompt="""..."""               # multi-line; answer only from the numbered context, cite [n], say so when the context does not answer

  [rag.consumer]
  max_file_bytes=10485760               # 10 MB (D13)

  [rag_grpc]
  max_workers=8
  ```
- Python validates at startup:
  - `chunk_size > 0` and `0 <= chunk_overlap < chunk_size`.
  - `top_k >= 1` and `0.0 <= min_score < 1.0`.
  - `embed_batch_size >= 1` and `max_file_bytes >= 1`.
  - `reasoning_effort` is in the enum.
  - `system_prompt`, `query_instruction` and `ollama.url` are non-empty.
  - `max_workers >= 1`.
- Go (D4): add the new keys to `RAGConfig`, `RAGConsumerConfig` and `RAGGRPCConfig`, and add a new `OllamaConfig`, as **parsed, unvalidated** fields. After that, Go logs no unknown-key warning for the shared files. Go behaviour is otherwise unchanged. A Go config test asserts that the three tracked config files have zero unknown keys.
- All three tracked config files (`config.toml`, `deploy/config.compose.toml`, `deploy/config.e2e.toml`) get every key.

**R2. Ports and adapters (`src/rag/ports.py`, `src/rag/adapters/`)**, per PRD 5.1
- `ports.py` (typing `Protocol`):
  - `BlobStore.get(key, max_bytes) -> bytes`
  - `Parser.parse(data) -> str`
  - `Embedder.embed_documents(texts) -> list[vector]`, `Embedder.embed_query(text) -> vector`, `Embedder.dimension() -> int`
  - `VectorIndex.delete_by_hash(hash)`, `VectorIndex.upsert(points)`, `VectorIndex.search(vector, top_k, min_score, hashes) -> list[Hit]`
  - `LLM.stream(system, user) -> Iterator[str]` (answer text only)
  - `IndexRegistry.exists(hash)`, `IndexRegistry.register(row)`
- Adapters, each with a client timeout from `[rag].call_timeout`:
  - `MinioBlobStore`: bucket `[minio].ingestion_bucket`. Reads at most `max_bytes + 1` bytes; more than that raises `PermanentError(UNSUPPORTED_TYPE, "file too large")` (D8).
  - `PdfParser` (`pypdf`), `TextParser`, `MarkdownParser`: UTF-8 (BOM tolerated). Invalid UTF-8, an unreadable PDF or an encrypted PDF raises `PermanentError(CORRUPT_FILE)`. Parsers never put document text in error details.
  - `OllamaEmbedder`: model `[rag].embedding_model`, URL `[ollama].url`, batch `embed`. `embed_query` prefixes `Instruct: {query_instruction}\nQuery: {text}` (D2); documents get no prefix. `dimension()` embeds one probe string.
  - `QdrantIndex`: point id `uuid5(NAMESPACE, f"{hash}:{chunk_index}")` with a fixed `NAMESPACE` UUID constant. Payload `hash`, `filename`, `chunk_index`, `text` (PRD 5.2.3). Search uses `query_points` with `limit=top_k`, `score_threshold=min_score` when `> 0`, and a `MatchAny` filter on `hash` when `hashes` is non-empty.
  - `GroqLLM`: `groq` SDK, `GROQ_API_KEY` from env only, `max_retries=0`, `include_reasoning=False`, `reasoning_effort` from config, `stream=True`. Yields only non-empty `delta.content`; any reasoning field is dropped (L16). Parameter names must be checked against Groq's current API docs before the build relies on them.
  - `SqliteIndexRegistry`: `INSERT ... ON CONFLICT(hash) DO NOTHING` on `indexed_documents`.
- Error mapping in adapters:
  - Connection error, timeout or 5xx from MinIO, Ollama or Qdrant raises `TransientError(DEPENDENCY_UNAVAILABLE)`.
  - MinIO `NoSuchKey` raises `TransientError(INTERNAL, "object missing")` (A1).
- Fakes for every port live in `tests/fakes.py`, with call recording and injectable errors.

**R3. Qdrant payload index (migration)**
- New idempotent migration `qdrant_payload_index_v2`: keyword payload index on `hash` in `[rag].collection`. Registered in `migration.main` after `qdrant_collection_v1`. Needed for the filter and for delete-by-hash.

**R4. `IngestService` (`src/rag/ingest/service.py`)**, implements `Processor`
Steps, in this order, with a deadline check (`TransientError(JOB_TIMEOUT)`) between steps and between embedding batches:
1. `registry.exists(hash)`: skip everything and return `Indexed(chunk_count=None)` (PRD 5.2.1).
2. Extension (case-insensitive `.pdf`/`.txt`/`.md`) from the event `filename`. Anything else gets `PermanentError(UNSUPPORTED_TYPE)`. No fetch.
3. Event `size > max_file_bytes` gets `PermanentError(UNSUPPORTED_TYPE, "file too large")`. No fetch (D8).
4. Fetch `bucket_path` with `max_bytes=max_file_bytes`.
5. Parse. If the text is empty or whitespace-only, raise `PermanentError(EMPTY_TEXT)`.
6. Chunk with `RecursiveCharacterTextSplitter(chunk_size, chunk_overlap)`; Markdown uses the Markdown separators (`from_language(Language.MARKDOWN)`). Drop whitespace-only chunks. Zero chunks raises `EMPTY_TEXT`.
7. Embed in batches of `embed_batch_size`.
8. `delete_by_hash(hash)`, then `upsert` all points.
9. `registry.register(hash, filename, object_path=bucket_path, chunk_count, indexed_at=now UTC)`.
10. Return `Indexed(chunk_count)`.

The status event, the ack order (publish then `XACK`) and the watchdog stay in the existing transport code.

**R5. Consumer entry point (`python -m rag.consumer`)** (D6)
- If `--mode`/`RAG_STUB_MODE` is set, run the stub exactly as in Phase 0. If it is not set, run the real `IngestService`. An empty `RAG_STUB_MODE` counts as unset.
- The real mode runs a startup check before reading the stream: `embedder.dimension() == [rag].embedding_dim`. A mismatch exits 2 with a message naming the model, both sizes and the fix (re-create the collection or set `embedding_dim`). If Ollama is unreachable at startup, the process exits non-zero with a clear message, and compose restarts it.
- Also before reading the stream:
  - Exit 2 if `[rag].collection` does not exist, with "run `make run_migrations`" (A7).
  - An Ollama 404 for the model exits 2 with "run `ollama pull <model>`" (A8).
- `GROQ_API_KEY` is not needed by the consumer.

**R6. Query service (`src/rag/query/service.py`)**
- `ask(query, document_ids) -> (answer, sources)` and `ask_stream(query, document_ids) -> Iterator[Message]`. Both use `embed_query`, then `search(top_k, min_score, hashes=document_ids)`.
- **Zero hits** (empty collection, filter on unindexed or malformed hashes, or every hit under `min_score`): return the fixed answer `NO_RELEVANT_ANSWER` ("No relevant information was found in the indexed documents.") with empty sources. **No Groq call** (D1).
- With hits, build the user message: numbered context blocks `[n] (filename)\n<chunk text>`, then `Question: <query>`. The system message is `[rag].system_prompt`.
- Sources: `document_id` = hash, `filename`, `snippet` = full chunk text (A4), `similarity_score` = Qdrant score. Order is by score.
- Stream shape (L16):
  - Message 1 has `context_used` = sources and an empty `answer`.
  - Messages 2..n have answer deltas and an empty `context_used`.
  - Zero hits: message 1 has an empty `context_used`, and message 2 is the fixed answer.
  - **Sources first** (D9): message 1 is sent right after the search, before Groq is called. If Groq fails after that, the stream ends with `UNAVAILABLE`, and messages already sent stand. Clients (Phase 3) must handle a stream that has sources and maybe some deltas, then an error.
- `ask` joins the same stream internally.
- An empty or whitespace-only query, a query over `max_query_chars`, or more than `max_document_ids` ids raises `InvalidQuery` (A9). An Ollama, Qdrant or Groq error or timeout raises `QueryUnavailable`. Neither error carries document text.

**R7. Proto and gRPC server (`python -m rag.server`)**
- `rag.proto` per PRD 4.4:
  - `document_ids = 4` on both request messages.
  - `Source.filename = 4`.
  - A comment marking field 3 `chat_history` as reserved and ignored.
- Python stubs are generated into `src/generated/` by a new `make proto` target (`grpcio-tools`) and committed. Go stubs are Phase 3.
- `transport/grpc_server.py` is a thin adapter: sync `grpcio` server with `max_workers` from `[rag_grpc]`, port `[rag_grpc].port`, server reflection on (so `grpcurl` works without the proto file).
- Error mapping: `InvalidQuery` maps to `INVALID_ARGUMENT`; `QueryUnavailable` maps to `UNAVAILABLE`; anything else maps to `INTERNAL` with a generic message.
- `user_id` and `chat_history` are ignored (L8, L9).
- `AskStream` stops pulling from Groq when `context.is_active()` turns false.
- Startup:
  - Exit 2 if `GROQ_API_KEY` is empty.
  - Exit 2 if the embedder dimension check fails (same check as R5).
  - Exit 2 if `[rag].collection` does not exist, with "run `make run_migrations`" (A7).

**R8. Dev ingest tool (`python -m rag.tools.ingest_file <path> [--wait SECONDS]`)**, per PRD 5.1
- Computes the SHA-256 and uploads to `[minio].ingestion_bucket` at `aa/bb/<hash>`, using the same key format Go's hash worker uses (verify against `internal/hashing`).
- `XADD`s an ingest event to `[redis].stream` with `event_type="IngestionRequest"`, `id` = uuid4, `attempts=0`, `size`, the basename `filename`, `created_at` in UTC and `schema_version=1`. The payload is validated against `contracts/events/ingest_event.schema.json` before the `XADD`.
- Prints the hash.
- With `--wait`, it reads `[redis].status_stream` from the ID taken just before the `XADD` until it sees a status event for that hash. It prints the event and exits 0 on `INDEXED`, 1 on `FAILED`, and 3 on timeout. The timeout message adds "is rag-consumer running?" (A10).
- MinIO or Redis errors print one line naming the service and the configured address, with exit 2. No traceback (A10).

**R8b. Dev reset tool (`python -m rag.tools.reset_index --yes`)** (D10)
- Deletes every point in `[rag].collection` and every `indexed_documents` row. It keeps the collection, its payload index and the table.
- Without `--yes` it prints what it would delete (point and row counts) and exits 1.
- Dev only: it operates on whatever the config points at, so the README warns never to point it at shared data.
- Used to re-index after a chunk-parameter change (R10 tuning).

**R9. Compose and Makefile** (D6)
- `rag-consumer`:
  - Its `RAG_STUB_MODE` default becomes empty, so it runs the real service.
  - It gets `extra_hosts: ["host.docker.internal:host-gateway"]`.
  - `deploy/config.e2e.toml` and `scripts/e2e.sh` keep setting a stub mode, so `make e2e` is unchanged and still passes.
- New `rag-server` service in profile `app`:
  - Same image, command `python -m rag.server`, `GROQ_API_KEY: ${GROQ_API_KEY:-}`. Use `:-`, not `:?`, so e2e and infra-only runs do not fail interpolation; the server itself refuses to start without the key.
  - `50051` is published only in the base file; the e2e override resets it.
  - `restart: unless-stopped`.
- Makefile:
  - `run_server` runs `python -m rag.server` on the host.
  - `run_worker` runs the real consumer.
  - `proto` generates the stubs.
  - `eval` (see R10).
  - `reset_index` (see R8b).
- `pyproject.toml`: add `groq`; regenerate `uv.lock`.

**R10. Retrieval eval (`evals/`)** (D3, D7)
- `evals/corpus/`: 4 public-domain or permissively licensed files, each under 1 MB: 1 `.pdf`, 1 `.txt`, 2 `.md`. `evals/corpus/README.md` lists the source URL and licence for each. No client or production data (PRD 5.4).
- `evals/questions.jsonl`: about 10 questions per document, `{"id", "question", "expected_hash", "file"}`. The agent drafts them. **The owner reviews them before any eval result counts.** Questions must be answerable from a single document.
- `evals/negatives.jsonl`: about 5 off-topic questions (no expected hash), used only to calibrate `min_score`.
- **Leakage check** (D11): before any retrieval, `run_eval.py` normalises the text (lowercase, punctuation stripped, whitespace collapsed). It **rejects the run** if any question shares a 5-word (or longer) sequence with its source document's parsed text, and lists the offending questions and phrases. Negatives are exempt.
- `evals/run_eval.py` (`make eval`), retrieval only (no Groq):
  1. Ingests the corpus via `ingest_file --wait`; skips files already indexed.
  2. Runs `QueryService` retrieval with `min_score=0`.
  3. Reports hit@k per document and overall, the score of each correct hit, and the top score of each negative.
  4. Writes `evals/results/<UTC date>-<chunk_size>-<overlap>-k<top_k>.md`.
- Tuning: run once at 1000/150/k=5. Adjust only if any document is under 8/10; re-index with `reset_index` (R8b) after a chunk change. Then set `min_score` below the lowest correct-hit score, and above the negatives' top scores if possible. If the ranges overlap, report it and keep the lower value. Record the final values in all three config files and in the results file.

**R11. Fault acceptance: manual runbook (Must), script (Nice to Have)** (D12)
- **Must:** `services/rag-service/docs/phase1-faults.md`, a step-by-step runbook for the three scenarios below. Run it once, and paste its observed output (status events, `XINFO CONSUMERS`, restart counts) into the plan's build notes as the acceptance record.
- **Nice to Have:** the same scenarios automated as `scripts/phase1_faults.sh` / `make phase1_faults`.
- Setup for both: runs on compose project `ragpoc-p1faults` with `docker-compose.faults.yml` (named volumes, no published ports) and `deploy/config.faults.toml`: `job_timeout="3s"`, `watchdog_grace="2s"`, `min_idle="10s"`, `recovery_interval="2s"`. Needs host Ollama and no Groq. Tears down with `down -v`. Three scenarios:
  - **JOB_TIMEOUT**: ingest a generated large `.txt` (~2 MB) with real Ollama. Expect `FAILED JOB_TIMEOUT retryable=true` from a deadline check, not from the watchdog.
  - **Watchdog, restart, reclaim, poison**: a `blackhole` service (accepts TCP on 11434, never replies) set as `[ollama].url`, with `call_timeout="60s"` > `job_timeout + watchdog_grace`. Skip the startup dimension check against the blackhole with the env `RAG_SKIP_DIM_CHECK=1`, which is honoured **only** together with the faults config marker `[rag.consumer].allow_skip_dim_check=true`. Expect:
    - exactly 3 watchdog exits with restarts and a new consumer name each time
    - on the 4th delivery, `FAILED POISON_MESSAGE retryable=false`
  - **Startup dimension mismatch**: `embedding_dim=1024` against real Ollama. The consumer exits 2 and its log names both sizes.
- A script, if built, polls with deadlines (no fixed sleeps, except where it proves something does *not* happen) and dumps the status stream, `XINFO CONSUMERS` and logs on failure.

### Nice to Have
- R11 automated fault script (`scripts/phase1_faults.sh`, `make phase1_faults`).
- `IngestService` verifies the SHA-256 of the fetched bytes against the event `hash`. A mismatch gets `PermanentError(CORRUPT_FILE, "hash mismatch")`.
- `evals/run_eval.py --answers` also calls Groq and prints the answers for a manual read (no automatic scoring).
- A `grpcurl` cheat sheet in `services/rag-service/README.md`.

### Out of Scope (Phase 1)
- Any Go behaviour change. The only Go change is the R1 parsed-but-unused config fields and their test.
- Go gRPC stubs and the query proxy: Phase 3.
- Ollama in compose, CI and lint: B5.
- Multi-turn (B6), auth and `user_id` scoping (B8), OCR, Office formats, reranking, hybrid or keyword search.
- A `TOO_LARGE` status reason: backlog (D8).
- Renaming the `pdf-fixed` collection: B10.
- Phase 2 test backfill for existing Go code.
- Grid sweeps of chunk parameters (D3).

## Decisions Taken in This Spec

| # | Decision | Why |
|---|---|---|
| D1 | "Nothing relevant" = zero hits after Qdrant `score_threshold=[rag].min_score`. Zero hits return a fixed answer with **no Groq call**. | A vector search always returns `top_k` hits otherwise. Skipping Groq saves a call and sends no data out. |
| D2 | Queries get the Qwen3 instruction prefix from `[rag].query_instruction`; documents get none. | Recommended by the Qwen3-Embedding model card (about 1-5% retrieval gain). Changing it needs no re-index. |
| D3 | Chunk 1000 chars / 150 overlap / `top_k=5`. One eval run; adjust only if a document misses 8/10. `min_score` is calibrated from correct hits and negatives. | Fastest path to a defensible value. Re-chunking needs a re-index, so no sweep. |
| D4 | `system_prompt` lives in `config.toml` (PRD 11). Go's config structs gain every new key as parsed, unused fields. | Matches the PRD. No unknown-key warnings at Go startup. |
| D5 | `[rag].reasoning_effort="low"` by default; Groq is called with `include_reasoning=False`; only `delta.content` is forwarded. | Fastest first token for a POC. Belt and braces for L16. |
| D6 | One `rag.consumer` entry: stub when `RAG_STUB_MODE` is set, real otherwise. Compose runs the real consumer plus a new `rag-server`. Host Ollama is reached through `[ollama].url` (`host.docker.internal` in `deploy/`). | Phase 0 e2e is untouched. The watchdog restart check needs the compose restart policy. |
| D7 | Eval corpus: 4 public, licensed, small files. The agent drafts the questions and the owner reviews them. Pass bar: at least 8/10 **per document**. | The Groq data-handling position (PRD 5.4). A per-document bar is the strict reading of "8 of 10 questions". |
| D9 | `AskStream` sends sources first, then calls Groq; a later Groq failure ends the stream with `UNAVAILABLE`. (think 2026-10-23) | Fastest first byte. Phase 3 SSE shows sources at once. |
| D10 | Add the dev tool `rag.tools.reset_index --yes`. (think) | Re-chunking during tuning is otherwise blocked by the registry skip (E1). |
| D11 | The eval rejects questions sharing a 5+ word sequence with their source. (think) | Agent-drafted questions copy phrases and inflate hit@k; an objective check backs the owner review. |
| D12 | A Day-0 spike (Ollama throughput, `pypdf` text) before the build. The R11 script drops to Nice to Have; a manual runbook proves the faults. (think) | De-risks pre-mortem items 2 and 3. The PRD needs the fault proof once, not a script. |
| D13 | **Spike result (2026-10-23):** `embedding_model="qwen3-embedding:4b"`, `embedding_dim=2560`; `job_timeout` stays `15m`; `max_file_bytes` = 10 MB (replaces D8's 50 MB). Supersedes Phase 0 D3 (4096). | 8B embeds 0.75 chunks/s on the M4 (~0.57 MB of text per 15 min); 4b embeds 1.52/s (~1.16 MB). It keeps L15 timing and is still `qwen3-embedding` (L7). |
| D8 | `[rag.consumer].max_file_bytes=50 MB` (value superseded by D13: 10 MB). Over it: `FAILED UNSUPPORTED_TYPE retryable=false`, detail `"file too large"`. Checked on the event `size` and enforced again on the bytes read. | No contract change. A proper `TOO_LARGE` reason goes to the backlog. |

**Defaults taken by the agent (veto in review):**

| # | Default | Why |
|---|---|---|
| A1 | MinIO `NoSuchKey` maps to `TransientError(INTERNAL, "object missing")`. | Go writes the object before it publishes, so a missing object is a bug or a race. Bounded by `max_attempts`. |
| A2 | Encrypted PDFs and invalid UTF-8 map to `CORRUPT_FILE` (permanent). | They will not parse on a retry. |
| A3 | Markdown uses the splitter's Markdown separators; `.txt` uses the default separators. | Keeps headings with their sections; no extra dependency. |
| A4 | `Source.snippet` is the full chunk text (up to 1000 chars). | No truncation constant needed; the Phase 3 UI can trim. |
| A5 | `embed_batch_size=16`, `[rag_grpc].max_workers=8`. | Small values; config, not magic numbers. |
| A6 | The fault runbook uses a blackhole TCP service plus a guarded `RAG_SKIP_DIM_CHECK` to prove the real watchdog path. | It is the only way to make a real pipeline step never return without a test hook in production code. |
| A7 | The consumer and server check at startup that the collection exists; exit 2 with "run `make run_migrations`". | Querying before migrations otherwise gives an unclear `UNAVAILABLE` on every call. |
| A8 | An Ollama 404 for the model at startup exits 2 with "run `ollama pull <model>`". | The most likely first-run mistake. |
| A9 | `max_query_chars=2000`, `max_document_ids=100`; over either is `INVALID_ARGUMENT`. | Bounds what goes to Ollama, Qdrant and Groq. Config, not magic numbers. |
| A10 | `ingest_file` turns MinIO and Redis errors into a one-line message with exit 2; its `--wait` timeout hints "is rag-consumer running?". | The usual cause of a silent wait. |

## Data Model

- `indexed_documents` (exists, unchanged): `hash TEXT PRIMARY KEY, filename TEXT NOT NULL, object_path TEXT NOT NULL, chunk_count INTEGER NOT NULL, indexed_at TIMESTAMP`. First writer in Phase 1. `indexed_at` is UTC ISO 8601. The row means the document is complete (PRD 5.2.2). No soft delete: this is Python's private table and the PRD fixes the schema.
- Qdrant `[rag].collection`: new keyword payload index on `hash` (R3). Point payload: `hash`, `filename`, `chunk_index`, `text`.
- No Go table change.

## API / Contract Changes

**gRPC (`protos/rag/v1/rag.proto`)**
```proto
message AskRequest {
  string query = 1;
  string user_id = 2;                 // ignored in v1 (L8)
  repeated string chat_history = 3;   // reserved, ignored (L9)
  repeated string document_ids = 4;   // content hashes; empty = whole collection
}
// AskStreamRequest: same four fields.
message Source {
  string document_id = 1;             // content hash
  string snippet = 2;
  float similarity_score = 3;
  string filename = 4;
}
```

Example (`grpcurl -plaintext -d '{"query":"What is X?","document_ids":["<hash>"]}' localhost:50051 rag.v1.RagEngineService/AskStream`):
```json
{"contextUsed":[{"documentId":"3f…a1","snippet":"…","similarityScore":0.71,"filename":"guide.md"}]}
{"answer":"X is "}
{"answer":"… [1]."}
```

Zero hits:
```json
{}
{"answer":"No relevant information was found in the indexed documents."}
```
(`grpcurl` omits empty fields and prints proto3 JSON in camelCase.)

**Events**: no schema change. The real consumer emits only the existing reasons.

**Config**: R1 keys. Durations keep the Phase 0 grammar.

## UI Changes

None. No UI in Phase 1; the clients are `grpcurl` and the CLI tool.

## Edge Cases

| # | Case | Expected |
|---|---|---|
| E1 | Same hash ingested twice (redelivery or second CLI run) | Second run skips via `indexed_documents` and emits `INDEXED` with the event's `attempts`. No new points. |
| E2 | Crash after upsert, before `register` | The retry deletes by hash and upserts the same ids. Point count equals the chunk count; no orphans or duplicates. |
| E3 | Re-chunking changes the chunk count (only after a manual registry delete) | delete-by-hash removes the old points first, so no stale high-index chunks remain. |
| E4 | `.PDF` / `.Md` uppercase extension | Accepted (case-insensitive). |
| E5 | `.docx` or no extension | `FAILED UNSUPPORTED_TYPE retryable=false`, no fetch. |
| E6 | Image-only (scanned) PDF | `FAILED EMPTY_TEXT retryable=false`. |
| E7 | Truncated or garbage PDF; encrypted PDF; `.txt` with invalid UTF-8 | `FAILED CORRUPT_FILE retryable=false`. |
| E8 | Event `size` over the cap, or a lying `size` with a bigger object | `FAILED UNSUPPORTED_TYPE` "file too large", before or during the fetch. |
| E9 | Ollama or Qdrant down mid-job | `FAILED DEPENDENCY_UNAVAILABLE retryable=true`. |
| E10 | Job passes its deadline between embedding batches | `FAILED JOB_TIMEOUT retryable=true`. |
| E11 | Embedding call never returns | Watchdog exit, restart, reclaim after `min_idle`; the 4th delivery is poisoned. |
| E12 | `embedding_dim` differs from the model output | Consumer and server exit 2 at startup with a clear message. |
| E13 | Empty or whitespace query | `INVALID_ARGUMENT`. |
| E14 | `document_ids` with an unindexed or malformed hash; empty collection | Fixed "nothing relevant" answer, empty sources, no Groq call. |
| E15 | Groq 429, 5xx or timeout; missing `GROQ_API_KEY` | `UNAVAILABLE` per call; the server refuses to start without the key. |
| E16 | Client cancels `AskStream` midway | The server stops reading the Groq stream; no error logged as a failure. |
| E17 | Groq emits a reasoning delta despite `include_reasoning=False` | Dropped, never forwarded. |
| E18 | CLI-ingested hash while the Go stack is also running | Go's status consumer finds no `PROCESSING` row: CAS 0 rows, log and ack (Phase 0 behaviour). |
| E19 | Status publish fails after a successful ingest | Entry stays pending; redelivery hits E1 and republishes `INDEXED`. |
| E20 | Groq fails after `AskStream` message 1 (sources) was sent | Stream ends with `UNAVAILABLE`; sources and any deltas already sent stand (D9). |
| E21 | Query over `max_query_chars`, or more than `max_document_ids` ids | `INVALID_ARGUMENT`; no Ollama, Qdrant or Groq call. |
| E22 | Consumer or server started before migrations; model not pulled | Exit 2 with the fix named (A7, A8). |
| E23 | `ingest_file --wait` with no consumer running | Timeout, exit 3, hint "is rag-consumer running?". |
| E24 | Eval question copies a 5-word phrase from its source | Eval run rejected, offenders listed (D11). |
| E25 | `reset_index` without `--yes` | Prints the counts, deletes nothing, exit 1. |

## Testing Criteria

### Happy Path
- Unit (port fakes, no network):
  - `IngestService` happy path. Call order: exists, fetch, parse, chunk, embed batches, delete, upsert, register. Returns `Indexed(n)`.
  - Point ids are deterministic (`uuid5`), and the payload has exactly the 4 keys.
- Unit: `QueryService`:
  - The filter is passed through.
  - The user message numbers blocks with filenames.
  - `ask` joins the deltas.
  - Stream message 1 has sources and an empty answer, and later messages have only deltas.
- Unit: `GroqLLM` with a fake SDK stream yields only `content` deltas.
- Unit: config validation for every new rule; the Go config test sees no unknown keys in the 3 tracked files.
- Unit: the parsers on checked-in tiny fixtures (`tests/fixtures/`: text PDF, UTF-8 `.txt` with BOM, `.md`).
- gRPC: an in-process server with fake ports. `Ask`, `AskStream`, reflection lists the service, and the status code mapping is correct.
- Integration (`-m integration`, compose infra): `MinioBlobStore`, `QdrantIndex` (delete-by-hash, idempotent upsert, `MatchAny` filter, `score_threshold`), `SqliteIndexRegistry`, `ingest_file` → real consumer → `INDEXED`.
- Integration (`-m ollama`, host Ollama): `OllamaEmbedder` dimension and batch embedding.
- Integration (`-m groq`, needs the key): one short streamed answer; no reasoning text in the output.
- Manual acceptance:
  - Ingest one `.pdf`, one `.txt` and one `.md` with `ingest_file --wait`; all reach `INDEXED`.
  - Query each via `grpcurl` with `Ask` and `AskStream`; sources show the hash and filename.
- `make eval`: every document reaches at least 8/10. The results file is committed.
- Regression: `make e2e` (Phase 0) passes; `go test -race ./...` and `uv run pytest` pass.

### Edge Cases
- Unit, one test per row: E1, E2 (fake index counts points across a simulated crash), E4–E10, E13, E14, E15, E17, E19.
- Unit: E20 (fake LLM fails after the first delta), E21, E24 (leakage checker on a crafted pair), E25.
- Fault runbook, run once and recorded: E10 (real JOB_TIMEOUT), E11 (exactly 3 restarts and then `POISON_MESSAGE`), E12.
- Manual: E22, E23.
- Manual: E16 (Ctrl-C on `grpcurl` mid-stream; server log shows a clean stop), E18 (with the Go stack up).

## Dependencies

- Phase 0 merged (done 2026-10-23).
- Host Ollama with `qwen3-embedding` pulled. Its output must be 4096 (Phase 0 D3); otherwise re-create the collection and update `embedding_dim`.
- A Groq account and `GROQ_API_KEY` in the shell env (never in a file in git).
- Docker Desktop (`host.docker.internal`), Compose v5.2+, `grpcurl` on the host.
- Day-0 spike done (R0) before the plan's first build task.
- Local `main` fast-forwarded to `origin/main` (`9297128`) before branching.
- Python packages: `groq` (new); `pypdf`, `ollama`, `qdrant-client`, `grpcio`, `grpcio-reflection`, `langchain-text-splitters` (present).

## Risks and Notes

- **Data handling:** retrieved chunks and questions go to Groq, an external service. Use only the public eval corpus and POC test files until the data-handling position is cleared (PRD 5.4). Do not ingest client or production documents.
- **Groq parameters** (`include_reasoning`, `reasoning_effort`, the delta field names for `gpt-oss-120b`) are taken from memory. Verify them against Groq's API docs at build time; R2's "forward only `content`" rule holds either way.
- **Qwen3 instruction format** comes from the model card as remembered. Verify the exact `Instruct: …\nQuery: …` form when building `OllamaEmbedder`.
- **`call_timeout` and streaming:** for a Groq stream, the client timeout bounds connect and each read, not the whole answer. A slow but live stream can run long. Accepted for v1; a total-answer bound is a Phase 3 concern.
- **`min_score` overlap:** with 4 small documents, negative and correct-hit score ranges may overlap. R10 says to report it, not hide it.
- **Docker restart backoff** resets only after 10s of runtime (Phase 0 build note), so the fault config keeps `min_idle >= 10s`.
- **`RAG_SKIP_DIM_CHECK`** is a test-only escape hatch. It is honoured only with the faults-config marker, so a stray env var in a normal deploy does nothing. Review it as a security-relevant flag.
- **Backlog additions:**
  - B12: `TOO_LARGE` status reason (contract change).
  - B13: a total-duration bound on streamed answers.
