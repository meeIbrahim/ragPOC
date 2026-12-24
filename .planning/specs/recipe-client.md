# Spec: Recipe client and recipes config

**Created**: 2026-12-24
**Status**: done
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-retrieval-e2e`, feature 2
**Source**: epic brief #2, Decisions 1, 5 (amended here), 12, 19; PRD rev 3.1 sections 6.5 (fingerprint), 6.6 (recipes), 10 (row "Recipe unreachable at trigger")
**Size**: S (up to 1 day)

---

## Problem

Analytics cannot talk to a recipe today. It has no list of recipes, no gRPC stubs and no client, so every later stage that touches a recipe (#3 ingestion, #4 readiness, #5 collect, #7 resume fingerprint check, #8 `GET /recipes`) is blocked. Without one shared client, each stage would build its own channel, pick its own deadline and decide on its own which gRPC errors mean "recipe down" and which mean "this question failed". Decision 19 (3 consecutive unreachable errors end the run) and the row "Recipe unreachable at trigger" depend on that split being made once, the same way everywhere.

## Goal

A config extension and a thin, read-only recipe client inside `services/analytics`. Done when:
- `analytics.toml` declares the recipes, shared MinIO/Redis settings (no credentials) and the run parameters, and the strict loader reports every problem at once, as it does for `[matcher]` and `[lint]` today.
- MinIO credentials load from the environment only, and a missing variable is reported by name and never echoed.
- `RecipeClient` exposes `probe`, `index_status` and `retrieve` over `RagEngineService`, always in the `eval` namespace, with per-call deadlines from config. It returns plain dataclasses, and every gRPC failure becomes either `RecipeUnreachable` or `RecipeCallError`.
- `make grpc-generate` also writes stubs to `services/analytics/src/analytics/generated/`.
- The approved test list passes against an in-process fake `RagEngineService`, and the existing 792 tests stay green.

## User stories

1. **As the builder of #4, #5 and #7 (owner or coding agent)**, I want one client that tells me "unreachable" or "this call failed" as two exception types, so the readiness loop, the collect streak (Decision 19) and the resume fingerprint check never inspect raw gRPC status codes.
2. **As the eval operator**, when recipe A is down at trigger time, I want the run to fail within seconds with "recipe A unreachable: UNAVAILABLE: ...", not hang or show a stack trace (row "Recipe unreachable at trigger").
3. **As the eval operator**, I want recipes, deadlines and run limits in one committed config file with no secrets in it, so adding recipe B in #10 is a config change and the keys stay out of git.

## Owner decisions (Q&A 2026-12-24)

- **D1 — Analytics keeps its own recipe list.** `analytics.toml` gets `[[recipes]]` with `name`, `endpoint`, `stream` and `stream_max_len`. These values are not read from the recipe's `deploy/config*.toml`. The values are explicit and correct inside the container. Accepted cost: three values per recipe are duplicated and can drift from the recipe config.
- **D2 — MinIO credentials come from environment variables.** The variables are `ANALYTICS_MINIO_ACCESS_KEY` and `ANALYTICS_MINIO_SECRET_KEY`. `analytics.toml` holds only hosts, ports, buckets and flags. A missing or empty variable is a startup error. Compose passes the local development defaults in #9. A credential key written into `[minio]` is rejected, so it cannot be committed by mistake.
- **D3 — Stubs live in `src/analytics/generated/` (amends Decision 5).** The analytics dev venv installs `rag-service` (the `golden` group) and already imports a top-level `generated` package from it. A second top-level `generated` under `services/analytics/src/` would collide with it. The subpackage is imported as `analytics.generated`. The existing wheel config (`packages = ["src/analytics"]`) already ships it. The epic's Decision 5 gets a note.

**Agent defaults (approved by the owner 2026-12-24):**
- **A1 — The new tables are required in every `analytics.toml`.** This applies even though the golden CLI (`lint`) never uses them. One file has one schema, and the strict loader keeps catching typos. Credentials are not part of `load_config`: `lint` never needs the environment variables. The service entrypoint (#8/#9) calls `load_minio_credentials(os.environ)`.
- **A2 — The shipped `analytics.toml` holds host dev-loop values** (`localhost:50051`, `localhost:9000`, `localhost:6379`). The compose copy with `rag-server:50051` and `minio:9000` (never `public_url`) is added by #9.
- **A3 — Durations are integer seconds** with an `_s` suffix (`progress_window_s = 300`, `readiness_timeout_s = 420`). This matches the existing integer-only analytics config and avoids a duration parser.
- **A4 — Deadlines: `index_status_deadline_s = 5`, `retrieve_deadline_s = 75`.** `IndexStatus` reads only the registry. 75 s is above the recipe's own Ollama `call_timeout` (60 s), so a slow embedding comes back as the recipe's own `UNAVAILABLE` with its message, not as an opaque `DEADLINE_EXCEEDED`.
- **A5 — The client is synchronous** (`grpc`, not `grpc.aio`). It matches the synchronous store from #1. #7 runs the executor in a worker thread, and sync channels are thread-safe.
- **A6 — Error split:** `UNAVAILABLE` and `DEADLINE_EXCEEDED` become `RecipeUnreachable`. Every other status code (`INVALID_ARGUMENT`, `INTERNAL`, `UNKNOWN`, `RESOURCE_EXHAUSTED`, …) becomes `RecipeCallError`. A malformed response becomes `RecipeProtocolError`, a subclass of `RecipeCallError`. Only `RecipeUnreachable` counts toward Decision 19's streak. `INTERNAL` from a recipe bug stays a per-question error.
- **A7 — `unreachable_streak = 3` is a config key in `[run]`,** not a constant (no magic numbers). It is read by #5, not by #2.
- **A8 — Tests start a real gRPC server in-process** on `127.0.0.1:0` with a fake servicer. They do not mock the stub, so real status codes, deadlines and channel reconnects are exercised (Decision 12).

## Requirements

### Must have

**Config** (`src/analytics/config.py`, `analytics.toml`). New tables, validated with the existing all-problems-at-once style:

```toml
[run]
k = 10                       # Retrieve k; scoring derives k in {1,3,5,10} from it (#6)
max_attempts = 3             # ingest retry cap (#4)
progress_window_s = 300      # Decision 1
readiness_timeout_s = 420    # Decision 1
unreachable_streak = 3       # Decision 19 (#5)
index_status_deadline_s = 5
retrieve_deadline_s = 75

[minio]                      # used by #3; credentials from the environment (D2)
endpoint = "localhost:9000"  # host:port, no scheme
secure = false
ingestion_bucket = "ingestion-bucket"

[redis]                      # used by #3
host = "localhost"
port = 6379

[[recipes]]
name = "A"
endpoint = "localhost:50051" # host:port, no scheme
stream = "ingest.docs"
stream_max_len = 324000
```

- `Config` gains `run: RunConfig`, `minio: MinioConfig`, `redis: RedisConfig` and `recipes: tuple[RecipeConfig, ...]` (frozen dataclasses, in file order). It also gains `recipe(name) -> RecipeConfig | None`.
- Validation:
  - Unknown tables and keys are rejected.
  - `bool` is rejected where an integer is expected.
  - Every integer in `[run]` is ≥ 1, and `readiness_timeout_s > progress_window_s`.
  - `port` is in 1–65535.
  - An `endpoint` must be `host:port`, with no scheme and no path.
  - `[[recipes]]` is a non-empty array of tables with unique names matching `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`.
  - `stream` is non-empty, and `stream_max_len` is ≥ 1.
  - `access_key`, `secret_key` or `password` in `[minio]` or `[redis]` is rejected with "credentials come from the environment (ANALYTICS_MINIO_ACCESS_KEY / ANALYTICS_MINIO_SECRET_KEY)".
- `load_minio_credentials(environ: Mapping[str, str]) -> MinioCredentials`:
  - It reports all missing or empty variables in one `SetupError`, by name only.
  - `MinioCredentials.__repr__` masks the secret.
  - It is not called by `load_config`.

**Stubs** (`Makefile`, `src/analytics/generated/`):
- `grpc-generate` runs protoc once more (still from the rag-service uv env, which has `grpcio-tools`), with `--python_out`, `--pyi_out` and `--grpc_python_out` set to `services/analytics/src/analytics/generated`.
- A sed rewrites the bare import to `from analytics.generated import rag_pb2 as rag__pb2`.
- The generated files are committed, as rag-service's are.
- `analytics` gains runtime dependencies `grpcio` and `protobuf`, with minimum versions matching rag-service's (`grpcio>=1.80.0`, and protobuf at least the version that generated the stubs).

**Client** (`src/analytics/recipe_client.py`):

```python
@dataclass(frozen=True)
class DocumentState:      # status: "INDEXED" | "FAILED" | "NOT_INDEXED"
    hash: str; status: str; attempts: int; reason: str; retryable: bool

@dataclass(frozen=True)
class IndexStatusResult:
    fingerprint: str; documents: tuple[DocumentState, ...]

@dataclass(frozen=True)
class Hit:
    rank: int; text: str; doc_hash: str; score: float

class RecipeError(Exception):            # .recipe, .code (grpc status name or None), .details
class RecipeUnreachable(RecipeError)     # UNAVAILABLE, DEADLINE_EXCEEDED
class RecipeCallError(RecipeError)       # any other status code
class RecipeProtocolError(RecipeCallError)  # malformed response

class RecipeClient:
    def __init__(self, recipe: RecipeConfig, run: RunConfig, channel_factory=grpc.insecure_channel): ...
    def probe(self) -> str                                   # IndexStatus(eval, []) -> fingerprint
    def index_status(self, hashes: Sequence[str]) -> IndexStatusResult
    def retrieve(self, query: str, k: int) -> tuple[Hit, ...]  # namespace eval, min_score 0
    def close(self) -> None                                  # also a context manager
```

- **Namespace is always `NAMESPACE_EVAL`.** No method can reach the default namespace, so analytics never reads user documents.
- **One channel per client**, created in `__init__`, reused for every call and closed by `close()`. There is no `wait_for_ready`, so a down recipe fails fast with `UNAVAILABLE` instead of blocking until the deadline.
- **Deadlines:** `probe` and `index_status` use `run.index_status_deadline_s`. `retrieve` uses `run.retrieve_deadline_s`.
- **Error messages read as a `failure_reason`.** Each exception's `str()` is `recipe <name> unreachable: <CODE>: <details>` or `recipe <name> call failed: <CODE>: <details>`. For a protocol error it is `recipe <name> sent a malformed response: <what>`.
- **Response checks** raise `RecipeProtocolError`:
  - The fingerprint is empty.
  - `documents` does not have the same length as the request, or a hash differs from the request at the same position.
  - A status is `UNSPECIFIED` or an unknown enum value.
  - Retrieve returns more than `k` hits.
  - Hit ranks are not exactly 1..n in order.
- `clients_from_config(config) -> dict[str, RecipeClient]`, keyed by recipe name.
- **Runtime containment:** `config.py` and `recipe_client.py` import neither `rag` nor the top-level `generated` package.

### Nice to have

- `RecipeClient.endpoint` and `.name` properties, so `GET /recipes` (#8) can show them without reaching into config.

### Out of scope

- MinIO and Redis clients, the ingest event and XADD (#3).
- Polling, retry loops, the progress window, the readiness timeout logic (#4) and the unreachable streak logic (#5). #2 only carries their config values.
- Recipe B's config and compose profile (#10). The compose copy of `analytics.toml` (#9).
- `Ask` and `AskStream`: analytics only retrieves in slice 1b–1c.
- TLS and auth on the gRPC channel (lab only, PRD non-goals).
- Batching `index_status` over the recipe's `max_document_ids` (100). The corpus manifest has 4 documents. Over the limit, the recipe's `INVALID_ARGUMENT` surfaces as `RecipeCallError`.
- A drift check between `[[recipes]]` and the recipe's own config (D1 accepted the duplication).

## Data Model

No database changes. Config shape is under Requirements.

## API Changes

No HTTP changes. Internal Python API only (`RecipeClient`, config dataclasses, `load_minio_credentials`). The gRPC contract (`protos/rag/v1/rag.proto`) is consumed unchanged.

## UI Changes

None.

## Edge Cases

1. **Recipe down at trigger** (row "Recipe unreachable at trigger"). Nothing listens on the endpoint, so `probe` raises `RecipeUnreachable(UNAVAILABLE)` well inside the 5 s deadline. #4 turns this into the run's `failure_reason`.
2. **Recipe hangs** (accepts the connection, never answers). The call ends at the configured deadline with `RecipeUnreachable(DEADLINE_EXCEEDED)`. It never blocks past the deadline.
3. **Recipe restarts between calls.** The same client's channel reconnects. A later call succeeds without rebuilding the client. Calls during gRPC's reconnect backoff fail fast as `RecipeUnreachable`, and #4 and #5 retry by their own rules.
4. **`INVALID_ARGUMENT` on one question** (for example, a query over `max_query_chars`) becomes `RecipeCallError`, not unreachable. Under Decision 19 it is a record error and does not count toward the streak.
5. **Recipe bug (`INTERNAL`/`UNKNOWN`)** becomes `RecipeCallError`, per question (A6).
6. **Malformed response** (empty fingerprint, missing or reordered document, `UNSPECIFIED` status, too many hits, rank gap): `RecipeProtocolError` is raised. The client never passes a half-valid result on to scoring.
7. **Duplicate hashes in a request:** the recipe answers one entry per requested hash, duplicates included. The client checks position by position, so duplicates pass.
8. **Zero hits** (empty `eval` collection): an empty tuple is returned. It is not an error; #5 records it and #6 scores it as a miss.
9. **Credentials in the committed toml:** rejected at load with the environment-variable hint (D2).
10. **One credential variable missing:** a single `SetupError` names exactly the missing variables. Neither value appears in any message or `repr`.
11. **Two `rag_pb2` modules in one process.** The dev venv can import both `generated.rag_pb2` (rag-service, through lint's extractor) and `analytics.generated.rag_pb2`. Both register `rag.proto` in the default descriptor pool. This works only while the serialized descriptors are byte-identical. A test pins that the two copies are identical, so regenerating only one copy fails the suite.
12. **`readiness_timeout_s <= progress_window_s`:** rejected at load. Otherwise the timeout would always fire before the first re-XADD could.
13. **Endpoint written as a URL** (`http://rag-server:50051`): rejected at load. gRPC targets take no scheme here, and the spike hit the same confusion with MinIO's `public_url`.

## Testing Criteria

Tests for the config live in `tests/test_config.py`, extended. The existing fixtures in `conftest.py` gain the new tables. Client tests live in `tests/test_recipe_client.py`, against a fake `RagEngineServiceServicer` on a real in-process server (A8). **Approved by the owner 2026-12-24 (PRD 0.4).**

### Happy path

- **C1** — A file with all tables loads. Every new field has its value, and recipes keep file order. `config.recipe("A")` returns the recipe, and `config.recipe("Z")` returns `None`.
- **C2** — The shipped `services/analytics/analytics.toml` loads: `k = 10`, `max_attempts = 3`, window 300, timeout 420, streak 3, recipe `A` at `localhost:50051`, stream `ingest.docs`, MAXLEN 324000.
- **S1** — Both environment variables are set, so `load_minio_credentials` returns them.
- **P1** — `probe()` returns the fake's fingerprint. The fake saw `namespace = NAMESPACE_EVAL` and an empty `hashes` list.
- **I1** — `index_status([h1, h2, h3, h1])` maps INDEXED, FAILED (`attempts`, `reason`, `retryable` carried over), NOT_INDEXED and the duplicate, in request order. The fake saw `NAMESPACE_EVAL`.
- **R1** — `retrieve(q, 10)` returns `Hit`s with rank, text, doc_hash and score. The fake saw `query = q`, `k = 10`, `namespace = NAMESPACE_EVAL` and `min_score = 0`.
- **R2** — Zero hits gives `()`.
- **F1** — `clients_from_config` returns one client per recipe, keyed by name. `close()` and the context manager close the channel.

### Edge cases

- **C3** — Missing `[run]`, `[minio]`, `[redis]` and `[[recipes]]` are all reported in one `SetupError`.
- **C4** — An unknown key in each new table is reported.
- **C5** — Wrong types (`bool`, string or float where an integer is expected) and integers ≤ 0 in `[run]` are reported, plus a port outside 1–65535.
- **C6** — A duplicate recipe name, an empty `[[recipes]]` and an invalid name pattern are each reported.
- **C7** — A malformed endpoint (no port, port not numeric, `http://` scheme, path) is reported, for both a recipe and `[minio]`.
- **C8** — `readiness_timeout_s` ≤ `progress_window_s` is reported.
- **C9** — `access_key`, `secret_key` or `password` in `[minio]` or `[redis]` is rejected with the environment-variable hint. The value is not echoed.
- **C10** — All existing `[matcher]`/`[lint]` config tests still pass (only the fixtures change).
- **S2** — One or both variables missing or empty: one `SetupError` lists exactly the missing names, and the values never appear.
- **S3** — `repr(MinioCredentials(...))` does not contain the secret.
- **P2** — Probe of a port with no listener raises `RecipeUnreachable`, code `UNAVAILABLE`, in under the deadline + 1 s. This covers row "Recipe unreachable at trigger".
- **E1** — The fake aborts with `UNAVAILABLE`, so `RecipeUnreachable` carries the code and details. Its `str()` is `recipe A unreachable: UNAVAILABLE: <details>`.
- **E2** — The fake sleeps past a short configured deadline, so `RecipeUnreachable` has code `DEADLINE_EXCEEDED`. The call returns within the deadline + 1 s, for both `retrieve` and `index_status`, each with its own deadline key.
- **E3** — `INVALID_ARGUMENT` gives `RecipeCallError`, not `RecipeUnreachable`.
- **E4** — The fake raises an exception (`UNKNOWN`) or aborts with `INTERNAL`, so `RecipeCallError` is raised.
- **E5** — The server is stopped and then restarted on the same port. The same client succeeds again within 5 s of polling (channel reconnect).
- **M1** — Empty fingerprint gives `RecipeProtocolError`.
- **M2** — `documents` too short, too long, or with a hash out of order gives `RecipeProtocolError`.
- **M3** — `DOCUMENT_STATUS_UNSPECIFIED` or an unknown enum number gives `RecipeProtocolError`.
- **M4** — More than `k` hits, or ranks not 1..n in order, gives `RecipeProtocolError`.
- **G1** — `analytics.generated.rag_pb2_grpc` imports cleanly, and its source has no bare `import rag_pb2` line.
- **G2** — When rag-service is installed (the `golden` group), `analytics.generated.rag_pb2.DESCRIPTOR.serialized_pb` equals rag-service's `generated.rag_pb2.DESCRIPTOR.serialized_pb`. The test is skipped otherwise.
- **G3** — Containment: the modules `analytics.config` and `analytics.recipe_client` import neither `rag` nor the top-level `generated`. The check scans their AST imports.

## Dependencies

- **recipe-contracts epic (done):** `Retrieve`, `IndexStatus` with failure records, `Namespace` in `protos/rag/v1/rag.proto`.
- **golden-set epic (done):** the `services/analytics` package and its strict `config.py` loader.
- **#1 analytics store (done):** not imported here. Only the sync-API choice (A5) follows it.
- **Tooling:** the rag-service uv env with `grpcio-tools` runs protoc for both outputs. New analytics runtime dependencies: `grpcio`, `protobuf`.
- **Consumers:** #3 (MinIO/Redis config, recipe stream and MAXLEN), #4 (`probe`, `index_status`, run limits), #5 (`retrieve`, streak), #7 (fingerprint on resume), #8 (`GET /recipes`), #9 (compose config, environment credentials), #10 (second `[[recipes]]` entry).
