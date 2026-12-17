# RAG service

The Python half of the RAG POC (`docs/rag-poc-prd.md` section 5). It has two processes:

- `python -m rag.consumer` reads ingest events from Redis. For each one it fetches the file from MinIO, then parses, chunks and embeds it with Ollama. It stores the chunks in Qdrant, records the document in SQLite, and publishes a status event.
- `python -m rag.server` serves `rag.v1.RagEngineService` (`Ask`, `AskStream`) over gRPC. It retrieves from Qdrant and generates the answer with Groq.

Both read the shared `config.toml` at the repo root, or the path in `$RAG_CONFIG` or `--config`.

## Data handling

Retrieved chunks and the question are sent to Groq, an external service. Ingest only POC test documents, such as the public eval corpus in `evals/corpus`. **Never ingest client or production documents** until the data-handling position is cleared (PRD 5.4).

## Host dev loop

Prerequisites:
- Docker
- `uv`
- [Ollama](https://ollama.com) on the host, with the embedding model pulled: `ollama pull qwen3-embedding:4b`
- `grpcurl`, for queries
- A Groq API key, exported in your shell only. Never put it in a file in git.

From the repo root:

```sh
export GROQ_API_KEY=...           # shell only
make up                           # MinIO, Redis, Qdrant
make go_migrate                   # creates the MinIO buckets (Go owns them)
make run_migrations               # SQLite registry, Qdrant collections and hash indexes
make run_worker                   # terminal 1: the real ingest consumer
make run_server                   # terminal 2: the gRPC server on :50051
```

Ingest a file and wait for its status. The tool prints the content hash, then the status event:

```sh
cd services/rag-service
uv run python -m rag.tools.ingest_file ../../evals/corpus/<file> --wait 900
```

`--namespace {user,eval}` (default `user`) picks the index. `--wait` returns only for the status event of that hash **in that namespace**; a status event with no `namespace` counts as `user`. `make eval` ingests its corpus with `--namespace eval`, so test documents never show up in answers:

```sh
uv run python -m rag.tools.ingest_file ../../evals/corpus/<file> --namespace eval --wait 900
make reset_index ARGS="--namespace eval --yes"   # start the eval index over; user is untouched
```

Query with `grpcurl`. Reflection is on, so it needs no `.proto`:

```sh
grpcurl -plaintext localhost:50051 list
grpcurl -plaintext -d '{"query": "What is X?"}' localhost:50051 rag.v1.RagEngineService/Ask
grpcurl -plaintext -d '{"query": "What is X?", "document_ids": ["<hash>"]}' \
  localhost:50051 rag.v1.RagEngineService/AskStream
```

`Ask` and `AskStream` take an optional `namespace` (`NAMESPACE_USER`, the default, or `NAMESPACE_EVAL`). Any other number is `INVALID_ARGUMENT`; it is never treated as `user`.

`AskStream` returns messages in this order:
1. The first message carries the sources (`contextUsed`) and an empty answer.
2. Later messages carry only answer deltas.

If nothing passes `[rag].min_score`, the answer is a fixed "No relevant information..." text and Groq is not called.

Status codes:
- `INVALID_ARGUMENT`: an empty query, a query over `max_query_chars`, or more than `max_document_ids` ids.
- `UNAVAILABLE`: Ollama, Qdrant or Groq failed.
- `RESOURCE_EXHAUSTED`: more than `[rag_grpc].max_workers` calls are already running. The server rejects the extra call instead of queueing it, and the Phase 3 Go proxy must map this code too.
- `INTERNAL`: anything else, with a generic message.

### Retrieve and IndexStatus

`Retrieve` returns the top `k` chunks of one namespace with no LLM call. `k` and `min_score` are applied exactly as sent: neither falls back to `[rag].top_k` or `[rag].min_score`. `min_score` 0 means no threshold.

```sh
grpcurl -plaintext -d '{"query": "What is X?", "k": 10, "namespace": "NAMESPACE_EVAL"}' \
  localhost:50051 rag.v1.RagEngineService/Retrieve
```

Hits come back best first, with `rank` from 1, `text`, `docHash` and `score`. `INVALID_ARGUMENT`: `k` below 1 or above `[rag].max_k` (a required key, at least 10, not part of the fingerprint), a negative or non-finite `min_score`, an empty query, or a query over `max_query_chars`.

`IndexStatus` reports one entry per hash, in request order: `INDEXED` (a registry row), else `FAILED` with `attempts`, `reason` and `retryable` from the failure record, else `NOT_INDEXED`. A row wins over an older failure record. It also returns the recipe's `fingerprint`. An empty `hashes` list is the reachability probe: it returns the fingerprint and reads nothing.

```sh
grpcurl -plaintext -d '{"namespace": "NAMESPACE_EVAL"}' \
  localhost:50051 rag.v1.RagEngineService/IndexStatus
grpcurl -plaintext -d '{"namespace": "NAMESPACE_EVAL", "hashes": ["<hash>"]}' \
  localhost:50051 rag.v1.RagEngineService/IndexStatus
```

`INVALID_ARGUMENT`: more than `[rag].max_document_ids` hashes. `UNAVAILABLE`: the registry cannot be read. The server reads the registry through a read-only SQLite connection (the file the consumer writes, mounted at the same `[sqlite].dir`) and never writes to it. It refuses to start, naming `make run_migrations`, when the registry is not migrated. An old server answers `UNIMPLEMENTED` for both calls, so a caller can tell "old" from "down".

To run the whole stack in containers, use `make stack` (`rag-consumer` and `rag-server` are included). Ollama stays on the host; the containers reach it at `host.docker.internal:11434`.

## The registry file

The registry of indexed documents is one SQLite file per index configuration: `<[sqlite].dir>/<[rag].collection_prefix>-<fingerprint>.db`. For the default recipe that is `pdf-fixed-c988179ffe06.db`. The fingerprint is logged at startup (`index fingerprint ...`). It has two tables:
- `indexed_documents`, keyed on `(hash, namespace)`. A row means the document is fully indexed in that namespace (`user` or `eval`).
- `ingest_failures`, keyed on `(hash, namespace)`. It holds the last failure only, and a failure of an older attempt never replaces a newer one. The consumer writes it (see "Namespaces in the consumer").

Because the file name carries the fingerprint, changing an index input (chunk size, overlap, embedding model or dimension, query instruction) starts with an empty registry, so documents are re-ingested and not skipped.

### Upgrading from the single-hash registry

Older versions kept the rows in `<[sqlite].dir>/pdf-fixed.db`. `make run_migrations` copies those rows into the new file as `namespace=user`, but only when the fingerprint is the default recipe's `c988179ffe06`, and only once per file. It never changes or deletes `pdf-fixed.db`; SQLite may add empty `-shm` and `-wal` files beside it.

1. Stop the consumer first (`docker compose stop rag-consumer` in the compose stack). A row it writes after the copy would be missed: the document stays searchable but is not registered.
2. Run `make run_migrations`. The log says `copied N rows`, `no legacy file` or `legacy file skipped`.
3. Start the consumer.

The consumer, `reset_index` and the retrieval eval refuse to run (exit code 2) until the registry file has been migrated.

Rollback: check out the old code. It reads `pdf-fixed.db`, which is unchanged. Documents indexed after the upgrade are missing from it; their points are still searchable, and a re-ingest replaces them safely. Upgrading again does not copy rows that were added to `pdf-fixed.db` during the rollback, because the copy runs once.

## Qdrant collections

Each `(fingerprint, namespace)` has its own collection, named `<[rag].collection_prefix>-<fingerprint>-<namespace>`. For the default recipe:

| Name | Upgraded install | Fresh install |
|---|---|---|
| `pdf-fixed` | The old collection, unchanged | Does not exist |
| `pdf-fixed-c988179ffe06-user` | Alias to `pdf-fixed` | Collection |
| `pdf-fixed-c988179ffe06-eval` | Collection, empty | Collection, empty |

`[rag].collection` was renamed `[rag].collection_prefix` (same value). A config file that still has the old key is rejected by every service and tool, and the message names the new key.

**Only `make run_migrations` creates collections and the alias.** The consumer and the server check that both names exist and exit with code 2 if one is missing; they never create one. The `user` and `eval` rows of the migration, in order, for each name:

1. The name already resolves (collection or alias): its vectors are validated (size, cosine, one unnamed dense vector) and nothing changes.
2. For `user` only: the fingerprint is `c988179ffe06` and a collection named `pdf-fixed` exists. It is validated, then `pdf-fixed-c988179ffe06-user` is created as an alias to it, so the documents you already indexed stay searchable with no re-index.
3. The registry has rows for that namespace, but there is no collection: the migration fails and creates nothing (see "Lost Qdrant data" below).
4. Otherwise the collection is created.

### Upgrading

Run `make run_migrations` (after the registry step described above, in the same run). The log has one line per namespace: `exists`, `aliased to pdf-fixed` or `created`. Stop the consumer and the server first if they are running on the old code, then start the new ones.

Rollback: check out the old code and its config files. It uses `pdf-fixed` directly, so the points of documents indexed through the alias are still searchable. On an install that never had `pdf-fixed`, the old code creates an empty one and documents must be re-ingested.

Two warnings:
- Deleting `pdf-fixed` deletes the user vectors **and** the alias that points at it.
- Collections of old fingerprints are never cleaned up. Delete them yourself when you no longer need them.

If a real `…-user` collection and a legacy `pdf-fixed` both exist (fresh install, rollback, upgrade again), the migration keeps the real one and logs a warning naming both. The points in `pdf-fixed` are not searchable until you re-ingest, or delete the `…-user` collection and run the migration again.

### Lost Qdrant data

If the registry has rows but the collection is gone, `make run_migrations` fails with the collection name and the row count, and the consumer and the server refuse to start. It will not replace your vectors with an empty collection. Either restore the Qdrant data, or clear the rows and start over:

```sh
make reset_index ARGS="--namespace user --yes"   # clears the user rows; the collection is already gone
make run_migrations              # creates the empty collections
```

then re-ingest. In the compose stack, use the migration container, because it has the registry volume and does not depend on the failed step:

```sh
docker compose --profile app run --rm rag-migrate python -m rag.tools.reset_index --namespace user --yes
docker compose --profile app run --rm rag-migrate
```

`reset_index --namespace {user,eval}` clears exactly one namespace: its rows, its failure records and its collection. `--namespace` is required, so a mistyped command cannot clear `user`.

Earlier `make eval` runs put the eval corpus into `user`, and no tool removes those rows (`--namespace user` would also delete your real documents). If they bother you, run `make reset_index ARGS="--namespace user --yes"` and re-ingest your real documents from center (dev only).

## Namespaces in the consumer

An ingest event names a `namespace` (`user` or `eval`; a missing one means `user`). The consumer checks the registry, writes the points and registers the row in that namespace only, so the same file sent as `user` and as `eval` is indexed twice, in two collections. Every status event echoes the namespace of its ingest event.

Before the consumer publishes a `FAILED` status, including `POISON_MESSAGE`, it writes the failure to `ingest_failures`. If that write fails (disk full, a read-only file, a lock held longer than the busy timeout), the consumer publishes nothing, stops reading and claiming, and retries the record and then the publish until both go through. The job is not run again. A consumer that logs `still cannot be recorded` is in this state: fix the disk or the file, and it resumes on its own. If the process dies meanwhile, the entry is reclaimed after `min_idle` and the job runs again. The stub consumer (`--mode`) records nothing.

## Re-indexing

Changing an index input (chunk size or overlap, embedding model or dimension, query instruction) gives a new fingerprint, which has its own registry file and its own collections. The old points stay in the old collections.

1. Change the config.
2. Run `make run_migrations`. It creates the registry file and the two collections for the new fingerprint.
3. Re-ingest.

Nothing needs to be dropped or reset first. Changing `[rag].embedding_model` to one with a different output size also needs `embedding_dim` set to the new size (the consumer and the server refuse to start on a size mismatch).

`reset_index` is for starting over, not for re-indexing. It acts on whatever the config points at: never point it at shared data.

## Exit codes

| Process | 0 | 1 | 2 | 3 | 130 |
|---|---|---|---|---|---|
| `rag.consumer`, `rag.server` | normal stop | dependency unreachable at startup (a restart may help) | bad config or setup (wrong `embedding_dim`, missing collection, model not pulled, no `GROQ_API_KEY`; for `rag.consumer` also an unmigrated registry) | | Ctrl-C |
| `rag.tools.ingest_file` | published, or `INDEXED` with `--wait` | `FAILED` | usage or connection error | `--wait` timed out | |

## Tests

```sh
uv run pytest                                  # unit tests, no services needed
REDIS_URL=redis://localhost:6379 MINIO_URL=localhost:9000 MINIO_ACCESS_KEY=... MINIO_SECRET_KEY=... \
  QDRANT_URL=http://localhost:6333 uv run pytest -m integration
RAG_CONFIG=../../config.toml uv run pytest -m ollama   # host Ollama
uv run pytest -m groq                          # needs GROQ_API_KEY; sends one short prompt
```

The gRPC stubs in `src/generated` are committed. After you change `protos/rag/v1/rag.proto`, regenerate them with `make grpc-generate`.
