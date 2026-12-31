# Recipe contract, namespaces and golden set

Scope: what is **built** on branch `rag_eval` (diverged from `main`). Where code and specs disagree, this document follows the code; the disagreements are listed in [Known gaps and code-vs-spec notes](#12-known-gaps-and-code-vs-spec-notes). Paths are relative to the repo root; `path:line` references were taken from the working tree at the time of writing.

Diagrams (SVG embedded; `.d2` source linked):

| Diagram | Source |
|---|---|
| gRPC contract | [`contract-grpc.d2`](diagrams/contract-grpc.d2) |
| Namespace flow | [`contract-namespaces.d2`](diagrams/contract-namespaces.d2) |
| Collection naming | [`contract-collections.d2`](diagrams/contract-collections.d2) |
| Retrieve / IndexStatus sequence | [`contract-retrieve-sequence.d2`](diagrams/contract-retrieve-sequence.d2) |
| Golden pipeline | [`golden-pipeline.d2`](diagrams/golden-pipeline.d2) |

## 1. Purpose

The eval feature must compare retrieval *recipes* (a chunking/embedding configuration) on a fixed golden set without disturbing real user documents. Three things make that possible, and this document describes all three:

1. **A recipe contract**: two new unary gRPC RPCs (`Retrieve`, `IndexStatus`) plus a `namespace` on the ask RPCs, so an outside client can run retrieval with explicit parameters and no LLM call, and can learn whether a corpus is indexed.
2. **Namespaces** (`user` / `eval`): the same bytes can be indexed once per namespace; eval traffic never touches user data and center ignores eval status events.
3. **A golden set**: 25 frozen question/evidence items over a 4-document public corpus, with tooling (in `services/analytics`) that lints, versions and hashes it.

## 2. What a recipe is

A recipe is a pair of processes that share one config file (index-level keys):

- **Consumer** (`rag-consumer`, `services/rag-service/src/rag/consumer.py`): reads an ingest stream, chunks/embeds documents, writes Qdrant + the registry, publishes status events.
- **Server** (`rag-server`, `services/rag-service/src/rag/server.py`): serves `RagEngineService` over gRPC.

A recipe is identified by:

- a **name**, which is only a label in analytics config (`deploy/analytics.compose.toml`: `A` -> `rag-server:50051`, stream `ingest.docs`; `B` -> `rag-server-b:50051`, stream `ingest.docs.recipe-b`);
- a **config fingerprint** (12 hex chars) returned by `IndexStatus`, which names the *index* it builds (section 7). Verified by running the code against the repo configs:

| Recipe | Config | prefix | chunk size/overlap | fingerprint |
|---|---|---|---|---|
| A (default) | `config.toml` | `pdf-fixed` | 1000/150 | `c988179ffe06` (equals `LEGACY_FINGERPRINT`) |
| B | `deploy/config.recipe-b.toml` | `recipe-b` | 500/75 | `18285e2cd920` |

Recipe B's stream is `ingest.docs.recipe-b`, consumer group `rag-recipe-b`, gRPC host `rag-server-b` (`deploy/config.recipe-b.toml:31,87-88`). Recipe A: stream `ingest.docs`, group `rag-pdf-fixed` (`config.toml:75-77`).

Only the default recipe answers user questions: center's `ragclient` always sends `NAMESPACE_USER` (`services/center/internal/ragclient/client.go:72`). Eval recipes are only ever queried by analytics, in the `eval` namespace (`services/analytics/src/analytics/recipe_client.py:127,155`).

## 3. gRPC contract

Source: `protos/rag/v1/rag.proto` (package `rag.v1`, service `RagEngineService`, line 6). All changes vs `main` are additive (82 added lines). Generated stubs are committed for center (`services/center/internal/gen/ragv1/`), rag-service (`services/rag-service/src/generated/`) and analytics (`services/analytics/src/analytics/generated/`).

![gRPC contract](diagrams/contract-grpc.svg)

### 3.1 RPCs

| RPC | Request -> response | Proto line | Status |
|---|---|---|---|
| `Ask` | `AskRequest` -> `AskResponse` | `rag.proto:8` | existing; gains `namespace` |
| `AskStream` | `AskStreamRequest` -> stream `AskStreamResponse` | `rag.proto:12` | existing; gains `namespace`. Message 1 carries `context_used` and an empty answer; later messages carry only answer deltas |
| `Retrieve` | `RetrieveRequest` -> `RetrieveResponse` | `rag.proto:16` | **new**; no LLM call |
| `IndexStatus` | `IndexStatusRequest` -> `IndexStatusResponse` | `rag.proto:21` | **new** |

Server handlers: `services/rag-service/src/rag/transport/grpc_server.py` (`Ask` :84, `AskStream` :92, `Retrieve` :119, `IndexStatus` :132).

### 3.2 Enums

| Enum | Values | Notes |
|---|---|---|
| `Namespace` (`rag.proto:25`) | `NAMESPACE_UNSPECIFIED=0`, `NAMESPACE_USER=1`, `NAMESPACE_EVAL=2` | `0` is treated as user (`grpc_server.py:37-41`). A number outside the map aborts `INVALID_ARGUMENT "unknown namespace N"` (`grpc_server.py:50-56`): proto3 enums are open, and guessing user would search the wrong index |
| `DocumentStatus` (`rag.proto:115`) | `UNSPECIFIED=0` (never sent), `INDEXED=1`, `FAILED=2`, `NOT_INDEXED=3` | `INDEXED` wins over a recorded failure |

### 3.3 Messages

| Message | Field (number) | Type | Rule |
|---|---|---|---|
| `AskRequest` (`rag.proto:32`) / `AskStreamRequest` (:50) | `query` (1) | string | non-empty, <= `[rag].max_query_chars` (2000) |
| | `user_id` (2) | string | ignored in v1 |
| | `chat_history` (3) | repeated string | reserved, ignored |
| | `document_ids` (4) | repeated string | empty = all documents; <= `[rag].max_document_ids` (100) |
| | `namespace` (5) | `Namespace` | **new**; unspecified = user |
| `AskResponse` (:44) / `AskStreamResponse` (:63) | `answer` (1), `context_used` (2) | string, repeated `Source` | |
| `Source` (:68) | `document_id` (1), `snippet` (2), `similarity_score` (3), `filename` (4) | | `document_id` is the content hash |
| `RetrieveRequest` (:77) | `query` (1) | string | same query rules as Ask |
| | `k` (2) | int32 | `1 <= k <= [rag].max_k` (config 50, must be >= 10) |
| | `namespace` (3) | `Namespace` | |
| | `min_score` (4) | float | finite and `>= 0`; `0` = no threshold. **Never** replaced by `[rag].min_score` |
| `RetrieveResponse` (:87) | `hits` (1) | repeated `RetrieveHit` | best first; at most `k` |
| `RetrieveHit` (:92) | `rank` (1), `text` (2), `doc_hash` (3), `score` (4) | int32, string, string, float | `rank` is 1-based |
| `IndexStatusRequest` (:102) | `namespace` (1), `hashes` (2) | `Namespace`, repeated string | **hashes <= `[rag].max_document_ids`; configured value 100** |
| `IndexStatusResponse` (:108) | `fingerprint` (1), `documents` (2) | string, repeated `DocumentState` | one entry per requested hash, request order, duplicates included |
| `DocumentState` (:126) | `hash` (1), `status` (2) | string, `DocumentStatus` | |
| | `attempts` (3), `reason` (4), `retryable` (5) | int32, string, bool | set only when `FAILED`; `reason` is a status-event reason (e.g. `CORRUPT_FILE`) |

The 100-hash cap is **not in the proto**: it is the config value `[rag].max_document_ids=100` (`config.toml:46`), passed to `IndexStatusService` (`services/rag-service/src/rag/core/wiring.py`, `index_status_service`) and enforced at `services/rag-service/src/rag/query/index_status.py:30`. `max_k` is `config.toml:48`.

### 3.4 Behaviour and error mapping

- `Retrieve` (`services/rag-service/src/rag/query/service.py:80`): validates query, `k`, `min_score`; embeds the query (with `query_instruction`); searches the namespace's collection with **no hash filter**; sorts by score descending. It never falls back to `top_k` or `[rag].min_score`, so a run's parameters are fully explicit (PRD S22).
- `IndexStatus` (`query/index_status.py:29`): empty `hashes` returns only the fingerprint without reading the registry (the reachability probe). Otherwise it reads the registry in the requested namespace (`SqliteRegistryReader.states`, `adapters/sqlite_index_registry.py:144`) in one read transaction over both tables; per hash: row in `indexed_documents` -> `INDEXED`; else row in `ingest_failures` -> `FAILED` (+attempts/reason/retryable); else `NOT_INDEXED`. A reason value the server does not know, or any sqlite error, becomes `UNAVAILABLE`.
- Status codes (`grpc_server.py:68-76`): `InvalidQuery` -> `INVALID_ARGUMENT`; `QueryUnavailable` (Ollama/Qdrant/Groq/registry down) -> `UNAVAILABLE`; anything else -> `INTERNAL "internal error"` (details logged only). The server also caps concurrency at `max_workers`; beyond that new calls fail with `RESOURCE_EXHAUSTED` (`grpc_server.py:149-151`).
- Reflection is enabled (`grpc_server.py:154`).

Analytics' view of the contract (`services/analytics/src/analytics/recipe_client.py`): every call is hard-wired to `NAMESPACE_EVAL`; `UNAVAILABLE`/`DEADLINE_EXCEEDED` become `RecipeUnreachable`, other statuses `RecipeCallError`, contract breaks (empty fingerprint, wrong document count, hit count != k, ranks not 1..n) `RecipeProtocolError`; `Retrieve` is called with `min_score=0.0`.

![Retrieve and IndexStatus sequence](diagrams/contract-retrieve-sequence.svg)

## 4. Event contracts

Redis streams (names are config, not code constants):

| Stream | Config key | Value (default recipe) | Direction | Payload schema |
|---|---|---|---|---|
| ingest stream | `[redis].stream` | `ingest.docs` (recipe B: `ingest.docs.recipe-b`) | center or analytics -> rag-consumer | `contracts/events/ingest_event.schema.json` (`event_type` `IngestionRequest`) |
| status stream | `[redis].status_stream` | `ingest.status` (shared by all recipes) | rag-consumer -> center | `contracts/events/status_event.schema.json` (`event_type` `IngestionStatus`) |

Consumer groups: rag `rag-pdf-fixed` / `rag-recipe-b`; center `center-status` (`config.toml:77,80`; `deploy/config.recipe-b.toml:88`). Both schemas set `schema_version` const `1` and `additionalProperties: true`.

**Ingest event** (required: `id`, `hash`, `filename`, `bucket_path`, `size`, `attempts`, `created_at`, `schema_version`): optional **`namespace`** `enum ["user","eval"]`, missing = user (`ingest_event.schema.json`, `namespace` property). `bucket_path` is the object key `aa/bb/<hash>`. `created_at` is RFC 3339 UTC, 0 or 1-9 fraction digits.

**Status event** (required: `id`, `hash`, `status`, `attempts`, `created_at`, `schema_version`): `status` `INDEXED|FAILED`; optional **`namespace`** (same enum, **echoes the ingest event**); `FAILED` additionally requires `retryable` and `reason` (`UNSUPPORTED_TYPE`, `EMPTY_TEXT`, `CORRUPT_FILE`, `DEPENDENCY_UNAVAILABLE`, `JOB_TIMEOUT`, `POISON_MESSAGE`, `INTERNAL`); optional `detail` (<= 500 chars on the Python side, log only), `chunk_count`.

Parsing is strict on both sides and fixture-driven: 12 valid fixtures plus 14 invalid ones in `contracts/events/fixtures/` (new for namespace: `ingest_event_eval.json`, `ingest_event_no_namespace.json`, `status_indexed_eval.json`, `status_failed_eval.json`, `status_indexed_no_namespace.json`, `invalid/status_namespace_{empty,null,unknown,wrong_type}.json`). Python runs them in `services/rag-service/tests/test_contracts.py`, Go in `services/center/internal/events/fixtures_test.go`.

Namespace parsing rules:

- Python (`services/rag-service/src/rag/transport/status_event.py:59`): `Namespace(StrEnum)` `user|eval`; missing key = user; other values rejected.
- Go (`services/center/internal/events/status.go:215`, `fieldReader.namespace`): missing key = `user`; **`null`, empty or unknown values are rejected** (not read as absent), because reading a broken eval event as user would apply it to a user document with the same hash (PRD S17).
- Center writes `Namespace` explicitly (no `omitempty`) on every ingest event (`events/models.go`; `outbox/worker.go:163`), always `"user"`.

Other contract file: `contracts/config/duration_vectors.json` (Go/Python duration-parsing vectors); unchanged by this feature.

## 5. Namespaces end to end

![Namespace flow](diagrams/contract-namespaces.svg)

| Component | User namespace | Eval namespace |
|---|---|---|
| **center upload / outbox** | writes every ingest event with `namespace:"user"`; owns `document_store` | never produces eval events |
| **analytics ingest driver** | n/a | `ingest_driver.py`: checks file bytes against manifest `doc_hash`, MinIO put at `aa/bb/<hash>`, then XADD `IngestionRequest` with `namespace:"eval"` to the recipe's own stream. Put first, XADD second: a crash between leaves an object and no event, harmless on re-publish |
| **rag-consumer** | `IngestService` picks the index, registry check, points and row all from `event.namespace` (`ingest/service.py`): the same bytes are indexed once in each namespace. Constructor refuses a missing namespace index. Echoes the namespace in the status event | same code path |
| **registry** | `(hash, namespace)` rows | `(hash, namespace)` rows; failure rows kept for **every** namespace |
| **rag-server** | `Ask*` with unspecified/`USER`; `IndexStatus`/`Retrieve` | `Retrieve`/`IndexStatus` with `EVAL` |
| **center status handler** | applies the event to `document_store` | **acks without a DB write** (`services/center/internal/status/handler.go:77`, log "skipping status event outside the user namespace") |
| **center `ragclient`** | `NAMESPACE_USER` hard-wired (`client.go:72`) | callers cannot choose another |
| **center `/eval/*`** | n/a | `internal/evalproxy` reverse-proxies `/eval/<path>` to analytics `/<path>` (`routes.go`, `docs/eval-proxy.md`); `503` unreachable/unconfigured, `504` header timeout. Not a recipe-contract item; included because it is how the UI reaches eval data |

**Why center skips eval status events** (PRD S17): center's CAS is `(hash, retries)` on `document_store`. An eval `INDEXED` for a hash matching a `PROCESSING` user document at the same attempt would mark the user document `INDEXED`; an eval retryable `FAILED` would insert a phantom user outbox row.

**Last-ingest-failure recording** (S24): `StreamConsumer._record` (`transport/stream_consumer.py:413`) writes `IngestFailure` to `ingest_failures` **before** publishing a `FAILED` status (job failures and `POISON_MESSAGE`, `_report_poison` :318). If recording or publishing fails the entry is *held* and retried (`_hold` :409), not acked, so a lost status still leaves the failure readable by `IndexStatus`. `record_failure` is one upsert with `WHERE excluded.attempts >= ingest_failures.attempts`: a late older attempt never overwrites a newer one; an equal attempt replaces (`sqlite_index_registry.py:79-101`).

**Registry schema v2** (`services/rag-service/src/migration/sqlite_registry_v2.py:29-53`; `PRAGMA user_version = 1`, `SCHEMA_VERSION` at `sqlite_index_registry.py:17`):

- `indexed_documents(hash, namespace CHECK in ('user','eval'), filename, object_path, chunk_count, indexed_at, PRIMARY KEY (hash, namespace))`
- `ingest_failures(hash, namespace, attempts >= 0, reason, retryable 0|1, failed_at, PRIMARY KEY (hash, namespace))`; `reason` has no CHECK so a new reason needs no table rebuild.
- The whole migration is one `BEGIN IMMEDIATE` transaction. The legacy `<prefix>.db` rows are copied as `namespace='user'` **only** when the fingerprint is `LEGACY_FINGERPRINT`; any other fingerprint is a different, empty index (decision D1).
- The registry file is `<db_dir>/<index_name>.db`, i.e. `<prefix>-<fingerprint>.db` (`fingerprint.index_name`), not named after the collection as PRD 6.5 says.

**Tools:** `rag.tools.ingest_file --namespace {user,eval}` (default user; waits for the status event matching hash *and* namespace). `rag.tools.reset_index --namespace {user,eval}` (required, no default so a typo cannot clear user): deletes points, `indexed_documents` rows **and** failure rows for that namespace only, in one transaction; needs a migrated registry.

## 6. Qdrant collections, alias and migration

![Collection naming](diagrams/contract-collections.svg)

Names come from one function: `collection_name(rag, namespace) = f"{collection_prefix}-{fingerprint}-{namespace}"` (`services/rag-service/src/rag/core/fingerprint.py:54-62`). Examples (computed): `pdf-fixed-c988179ffe06-user|eval`, `recipe-b-18285e2cd920-user|eval`.

**Creation** happens **only** in `make run_migrations`. Order (`migration/main.py`): `SqliteRegistry` -> `QdrantCollection` -> `QdrantPayloadIndex`. For each namespace, `ensure_collections` (`migration/qdrant_collection_v1.py:20`) applies the first matching row:

1. The name already resolves (collection or alias): validate it (one unnamed dense vector, size == `embedding_dim`, no multivector, cosine).
2. Namespace is `user`, fingerprint equals `LEGACY_FINGERPRINT` (`c988179ffe06`) and the legacy collection `pdf-fixed` exists: validate `pdf-fixed`, then create a Qdrant **alias** `pdf-fixed-c988179ffe06-user` -> `pdf-fixed`. No re-index. (If the real collection already exists beside the legacy one, it logs a warning and keeps it.)
3. The registry has rows for that namespace but the collection is gone: **fail** with remediation text (restore Qdrant data, or `reset_index`, re-migrate and re-ingest).
4. Create (cosine, `embedding_dim`, HNSW `m=4, ef_construct=100, full_scan_threshold=10`). A `400`/`409` from a concurrent creator is tolerated when the name then resolves.

`QdrantPayloadIndex` creates a **keyword** payload index on `hash` for both names (through the alias for legacy) and rejects a pre-existing index of another type (`qdrant_payload_index_v2.py`).

**Startup checks**: both consumer (`consumer.py`) and server call `check_collections` (`core/startup.py:64`): both names must resolve or the process exits with code 2; nothing is created. `check_registry` requires a migrated registry. A changed embedding dimension, versus the live model, is a startup error that points at the new-fingerprint workflow.

## 7. Config fingerprint

Code: `services/rag-service/src/rag/core/fingerprint.py`.

- **Inputs** (`fingerprint_inputs`, :31-41): `chunk_size`, `chunk_overlap`, `embedding_model`, `embedding_dim`, `query_instruction`, `chunker_version`, `parser_version`. Values go in exactly as read (no trimming/case folding).
- **Canonical form** (`canonical_json` :44): `json.dumps(..., sort_keys=True, separators=(",", ":"), ensure_ascii=True)`.
- **Digest** (`config_fingerprint` :49): SHA-256, first **12** hex chars (`FINGERPRINT_LENGTH`, :17).
- **Not hashed**: `top_k`, `min_score`, `max_k`, LLM model, system prompt, collection prefix (the prefix changes the *name*, not the fingerprint). Query-time parameters belong to a run, not a recipe (S22).
- **`CHUNKER_VERSION = 1`** (`ingest/chunking.py:14`): version of *our* parse/split code; bump on any change to that file. `tests/test_chunk_golden.py` compares chunking of fixed inputs against `tests/golden/chunks.json` so a silent change fails the build (`tests/golden/update_chunks.py` regenerates).
- **Parser version string** (`parser_version()` :25): `";".join(f"{name}=={version}")` over `("pypdf", "langchain-text-splitters")`, in that order, via `importlib.metadata`. Current value: `pypdf==6.16.2;langchain-text-splitters==1.1.2`. This single function feeds both the fingerprint and the golden corpus manifest (`corpus-manifest.json` `parser_version`). A missing package raises `PackageNotFoundError`.
- `LEGACY_FINGERPRINT = "c988179ffe06"` (:20): the fingerprint of the pre-fingerprint index; it never follows the config. Verified equal to the live fingerprint of `config.toml`, so the default recipe keeps its data.
- Logged once at startup with the exact hashed JSON (`startup.log_fingerprint`).

Consequence: changing any input yields a **new** registry file and new collections; run `make run_migrations` and re-ingest. `reset_index` is no longer needed after a config change.

## 8. Golden set

![Golden pipeline](diagrams/golden-pipeline.svg)

Files (all under `evals/`): `golden.jsonl` (the set), `golden.drafts.jsonl` (empty at freeze), `golden.README.md` (process, checklist, freeze record), `corpus-manifest.json`, `corpus/` (documents + README table), `negatives.jsonl`/`questions.jsonl`/`run_eval.py`/`leakage.py` (the older retrieval harness, section 8.7).

### 8.1 Item schema

Defined by `services/analytics/src/analytics/golden.py`; seven required fields, unknown fields and duplicate keys rejected:

| Field | Rule |
|---|---|
| `id` | slug `^[a-z0-9]+(-[a-z0-9]+)*$`, <= 64 chars, unique |
| `question`, `golden_answer` | non-empty, kept verbatim |
| `type` | `single_fact`, `multi_sentence`, `multi_doc`, `unanswerable` |
| `evidence` | list of `{doc_hash (64 lowercase hex), text (verbatim, non-empty)}` |
| `tags` | unique non-empty strings |
| `provenance` | `human`, `synthetic_reviewed`; `draft` only in the drafts file |

`golden_version(items)` = SHA-256 of the canonical JSON of items sorted by `id`; any value change (tag order, evidence order, Unicode form) changes it; blank lines, whitespace, key and line order, CRLF do not.

### 8.2 Corpus and manifest

Four public documents (`evals/corpus-manifest.json`; sources and licences in `evals/corpus/README.md`):

| File | Licence | Items in v1 |
|---|---|---|
| `jekyll-and-hyde.txt` | Public domain (Gutenberg) | 5 |
| `kubernetes-pods.md` | CC BY 4.0 | 5 |
| `nist-csf-2.0.pdf` | US Government work | 5 |
| `rust-ownership.md` | MIT or Apache-2.0 | 6 |
| (no evidence, `unanswerable`) | | 4 |

Manifest entry: `{path, doc_hash, text_sha256, source_url, license, title}`; top-level `parser_version`. `doc_hash` = SHA-256 of file bytes (the same hash center/consumer use as document identity); `text_sha256` = SHA-256 of the extracted text, so a parser change that alters text changes the corpus hash. For the three text files the two are equal; they differ for the PDF. `corpus_hash` = SHA-256 of the canonical manifest, documents sorted by path (`manifest.py:74-84`), reimplemented rather than imported from `rag` because analytics images build without rag-service.

### 8.3 Frozen v1

Frozen 2026-12-22 by feature 11 (`evals/golden.README.md`, "Frozen golden version"): **25 items**, `golden_version` `8aee0f4038f0dc61b8393ac261d3becd73a688f3ec3a16c21eaf2c6699b155ad`, `corpus_hash` `fe11986cf5aebff845e5dd584130b3f59938c7a05bf9bc82179b7b36efa90dd2`. By type: 15 `single_fact`, 6 `multi_sentence`, 4 `unanswerable`, 0 `multi_doc`. All 25 are `synthetic_reviewed`. I counted the file independently: 25 lines, types 15/6/4. The four unanswerables are near misses: `k8s-max-containers`, `rust-string-growth-factor`, `jekyll-salt-chemical-name`, `nist-csf-1-1-release-year`. The NIST floor is 4 items from single-page prose (lint cannot detect page-crossing or table passages; the reviewer must). The single_fact count (15) is one under the soft 16-20 target, accepted. Any edit after freeze means a new golden version; runs record the version they used. Unused reserve questions are listed in the README.

### 8.4 Lint rules (`analytics golden lint`)

`services/analytics/src/analytics/lint.py`; exit 0 clean, 1 problems (`FILE:LINE ID MESSAGE` on stderr), 2 setup error. The corpus is verified against the manifest first; on drift lint stops. Per item, in order:

1. Schema (the loader).
2. Ids and questions unique across golden and drafts files.
3. Type rules: `unanswerable` has no evidence; `multi_doc` cites two documents.
4. Every `doc_hash` is in the manifest.
5. Per passage: token length within `[lint] min_passage_tokens=15 .. max_passage_tokens=80`; **contiguous containment** (the whole passage must occur contiguously in its document's normalized tokens; the hint names the first differing token); then the **chunker round-trip**: the document is split with each recipe's chunk size/overlap (`recipe_configs`: `config.compose.toml`, `config.recipe-b.toml`), and every occurrence of the passage must be covered 1.0 by the chunks it touches when `chunk_overlap >= full_coverage_min_overlap (50)`, else at least `tau`.
6. **Leakage**: no run of `leakage_ngram` (5) question tokens shared with the cited documents (every document for `unanswerable`).

A failed rule skips later ones for that passage. There are no waivers. Thresholds live in `services/analytics/analytics.toml` `[lint]`; compose copy `deploy/analytics.compose.toml` is kept in sync by a test.

**Matcher** (`matcher.py`): NFKC + casefold normalization, `\w+` tokens, soft-hyphen removal, rejoin of line-break hyphenation; coverage counts passage positions inside passage **3-grams** that occur in a chunk (per chunk, never across boundaries), over the union of top-k chunks; hit when coverage >= `tau` (`[matcher] tau = 0.8`). `MATCHER_VERSION` is pinned by a test.

### 8.5 Authoring workflow

From `evals/golden.README.md`: (1) read the document as the parser sees it (`analytics corpus text <file>`); (2) draft in `golden.drafts.jsonl` with `provenance: draft`, `doc_hash` from the manifest; (3) `analytics golden lint --drafts`; (4) `analytics golden show ID` to see passages in ~300 chars of context; (5) review against the checklist (answerable from evidence alone, smallest passage, no reuse of distinctive wording, `unanswerable` must be an on-topic near miss, no page-header or table crossing, public text only); (6) **move** (not copy) the line to `golden.jsonl`, set provenance to `human` or `synthetic_reviewed`; (7) `analytics golden lint` must exit 0. Ragas is not used in v1.

### 8.6 How analytics consumes it

Runs call `Retrieve(k, min_score=0, namespace=EVAL)` for each golden item (`unanswerable` items get no score row) and score with the matcher at `tau`; each run stores `golden_version` and `corpus_hash` and is only comparable with runs that match (analytics internals are documented elsewhere). The service re-loads the golden file and manifest at run start and fails the run if either changed since enqueue. In compose, `evals/` is mounted read-only into the analytics container.

### 8.7 Legacy harness (`evals/run_eval.py`)

Changed on `rag_eval` to use the eval namespace: it ingests the corpus with `ingest_file --namespace eval`, retrieves via `QueryService.retrieve(k, namespace=EVAL, min_score=0.0)`, checks `top_k <= max_k` before ingesting, requires the eval collection and migrated registry, exits 2 on setup problems. `evals/leakage.py` (5-word overlap, default `DEFAULT_N=5`) gates `questions.jsonl`. The file notes it is to be removed when analytics reaches parity (PRD rev 3.1, epic decision 14).

## 9. Changes vs `main` per service

`git diff main...rag_eval --stat -- services/rag-service services/center protos contracts evals`: 118 files, +7180/-495 (includes tests and generated stubs).

| Area | Change |
|---|---|
| `protos/rag/v1/rag.proto` | +82: `Namespace`, `DocumentStatus`, `Retrieve`, `IndexStatus`, `namespace` on Ask requests |
| `contracts/events/` | `namespace` optional in both schemas; fixtures for eval/no-namespace; 4 invalid namespace fixtures |
| **rag-service** | `core/fingerprint.py` (new); `core/startup.py` `check_collections`/`log_fingerprint`; `core/wiring.py` per-namespace indexes, `registry_reader`, `index_status_service`; `query/service.py` `retrieve`, per-namespace indexes; `query/index_status.py` (new); `transport/grpc_server.py` Retrieve/IndexStatus/namespace mapping; `adapters/sqlite_index_registry.py` `(hash, namespace)`, `record_failure`, `SqliteRegistryReader`; `transport/stream_consumer.py` failure recording + hold/retry; `ingest/service.py` namespace routing; `migration/*` (registry v2, collection v1 with alias, payload index on both); `core/config_reader.py` `collection_prefix`, `max_k`; `ingest/chunking.py` `CHUNKER_VERSION`; tools `--namespace`; pinned `pypdf`/splitter in `pyproject.toml`; many tests (collection namespace, fingerprint, index status, eval namespace integration) |
| **center** | `events/models.go`, `events/status.go`: `Namespace` type, strict parsing; `outbox/worker.go` writes `user`; `status/handler.go` skips non-user events; `ragclient/client.go` sends `NAMESPACE_USER`; regenerated `ragv1` stubs; `config` `[rag]` mirror keys (`collection_prefix`, `max_k`, ...) with stale-key check, `[go.analytics]`; `evalproxy/` + `httpapi/routes.go` `/eval/*` proxy; e2e tests |
| **evals** | `corpus-manifest.json`, `golden.jsonl` (25), `golden.drafts.jsonl` (empty), `golden.README.md`, `run_eval.py` eval namespace, `corpus/README.md` table |
| **analytics** (role only) | `golden.py`, `manifest.py`, `corpus.py`, `lint.py`, `matcher.py`, `roundtrip.py`, `show.py`, `recipe_client.py`, `ingest_driver.py` |

## 10. Operational notes

- After pulling these changes run `make run_migrations` before starting consumer or server; both refuse to start (exit 2) on an unmigrated registry or a missing collection.
- `[rag].collection` was renamed to `collection_prefix`; the old key fails validation in both Go and Python configs with a rename message.
- An index-affecting config change gives a new fingerprint: migrate, then re-ingest. The old registry file and collections are left in place.

## 11. Related documents

`docs/rag-eval-prd.md` (6.4, 6.5, 6.6, 11); epics `.planning/epics/rag-eval-recipe-contracts.md`, `.planning/epics/rag-eval-golden-set.md`; specs under `.planning/specs/` (`recipe-contract-proto`, `retrieve-index-status`, `collection-namespace`, `consumer-namespace`, `event-namespace`, `registry-namespace`, `config-fingerprint`, `center-eval-skip`, `corpus-manifest`, `golden-*`, `recipe-client`, `go-grpc-client`). Specs were not re-read line by line; the code is the authority here.

## 12. Known gaps and code-vs-spec notes

- **Registry file name**: PRD 6.5 says the file is named after the collection; code names it `<prefix>-<fingerprint>.db` (`index_name`).
- **100-hash cap** is config-enforced (`max_document_ids`), not a proto constraint; changing the config changes the cap. `Ask*` `document_ids` share the same cap.
- **`k` cap**: `max_k` default must be >= 10 (config validation) and lives in both rag-service and center config mirrors; center does not call `Retrieve`.
- **Retrieve has no hash filter**, so on a shared eval collection every ingested eval document competes; this is intended (distractors) but means the eval index must only hold the golden corpus.
- **`user_id` / `chat_history`** are still ignored; no per-user scoping.
- **Collection creation outside migrations**: none by design. A fingerprint change without migration therefore stops the processes; there is no auto-migration.
- **Parser pin drift**: `parser_version` reads installed packages; the manifest records the version at manifest time. `corpus verify` flags drift; a `pypdf` upgrade changes the fingerprint (new index for `user` too) and the manifest.
- **`multi_doc` items**: schema and lint support them; v1 has none.
- **Lint cannot see page-crossing or table passages**; this relies on reviewers (NIST floor note).
- **Single_fact is 15**, below the soft target; recipe A already hits 18/21 answerable items at k=5 (analytics README), so the v1 ceiling limits what B can show.
- **`golden.drafts.jsonl`** exists empty; analytics refuses a run (`409`) when it holds items.
- Not verified: end-to-end behaviour on a running stack. This document comes from reading code, configs and by computing the two fingerprints with the repo's own functions; I did not run migrations or the test suites.
