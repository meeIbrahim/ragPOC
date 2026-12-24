# Spec: Eval ingestion driver

**Created**: 2026-12-24
**Status**: done
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-retrieval-e2e`, feature 3
**Source**: epic brief #3, Decisions 7, 12; PRD rev 3.1 section 10 (row "Analytics dies after the MinIO put, before XADD"); `services/rag-service/src/rag/tools/ingest_file.py` (pattern ported); `contracts/events/ingest_event.schema.json`
**Size**: S (up to 1 day)

---

## Problem

Analytics cannot put an eval document into a recipe's index. The readiness loop (#4) must start indexing every manifest hash that is not `INDEXED`, and re-send any that failed or stalled. Today only the rag-service dev tool `ingest_file` does the MinIO put plus XADD, and analytics must not import `rag` at runtime (containment, #2 G3).

## Goal

A stateless ingestion driver in `services/analytics`. Done when:
- `IngestDriver.publish(document, attempts)` reads the corpus file, checks its bytes against the manifest's `doc_hash`, puts them at `aa/bb/<doc_hash>` in the ingestion bucket and XADDs one schema-valid `IngestionRequest` with `namespace = "eval"` to the recipe's stream with its MAXLEN.
- Every failure, whether MinIO, Redis or the corpus file, is one `IngestError` whose `str()` reads as a run `failure_reason`.
- No MinIO or Redis call can block longer than about `[run].io_deadline_s` per connect or read.
- The approved test list passes, and the existing 878 tests stay green.

## User stories

1. **As the builder of #4 (owner or coding agent)**, I want one stateless call, `publish(document, attempts)`, that does the put and the XADD for a recipe. #4 decides when to call it and with what `attempts`, and never touches MinIO or Redis directly.
2. **As the eval operator**, if MinIO or Redis is down or misconfigured, or the corpus was edited after enqueue, I want the run to fail within about 30 s with a reason that names the cause ("ingest of rust-ownership.md to recipe A failed: MinIO put: ..."). It must not hang, and it must not index the wrong bytes.

## Owner decisions (Q&A 2026-12-24)

- **D1 — One error type, and it always fails the run.** Every MinIO, Redis or corpus-file failure raises `IngestError`, and #4 ends the run `FAILED` with its message as `failure_reason`. There is no transient/permanent split. Accepted cost: a brief MinIO or Redis restart during PREPARING kills the run, and the operator re-triggers it.
- **D2 — One bound for both services: `[run].io_deadline_s = 30`.** It is the MinIO urllib3 connect and read timeout, with urllib3 retries disabled (`retries=False`), and the Redis `socket_connect_timeout` and `socket_timeout`. Caveat, as in rag-service's `minio_client`: it bounds the connect and each socket read, not a whole call. A put that trickles bytes is not cut off. With localhost services and files of a few MB this is accepted.
- **D3 — Re-hash on every publish.** The driver reads the file at `<corpus_dir>/<document.path>`. If the SHA-256 of the bytes is not `document.doc_hash`, it raises `IngestError("... corpus file changed: <path>")` before any put. A missing or unreadable file is an `IngestError` too. This keeps the content-addressed key honest: `aa/bb/<doc_hash>` never holds other bytes.
- **D4 — Event validation is test-only.** There is no runtime `jsonschema` dependency and no `contracts/` file in the image. One pure function, `build_ingest_payload`, builds every payload. Tests validate its output against `contracts/events/ingest_event.schema.json` (`jsonschema` in the dev group) and against rag's `IngestEvent.parse` when the golden group is installed.

**Agent defaults (approved by the owner 2026-12-24):**
- **A1 — Dependency injection.** `IngestDriver(recipe, minio_config, bucket_client, redis_client, corpus_dir)` takes ready-made clients. A factory, `drivers_from_config(config, credentials, corpus_dir) -> dict[str, IngestDriver]`, builds one MinIO client (shared) and one Redis client (shared) and one driver per recipe. Unit tests pass fakes, and the integration test passes real clients. This mirrors `clients_from_config` from #2.
- **A2 — Runtime dependencies.** `minio` and `redis` are added with the same floors as rag-service (`minio>=7.2.20`, `redis>=8,<9`). `jsonschema>=4.23.0` goes in the `dev` group.
- **A3 — Always overwrite.** There is no `stat_object` before the put. Same key, same bytes (D3), so an overwrite is idempotent. It costs one upload of a few MB per publish, and #4 publishes rarely.
- **A4 — The event matches what center and `ingest_file` emit.** The stream entry is `{"event_type": "IngestionRequest", "payload": <json>}`. The payload has `id` (uuid4), `hash`, `filename` (the basename of `document.path`; its extension selects the parser), `bucket_path` (`aa/bb/<hash>`), `size` (byte length), `attempts`, `created_at` (UTC, microseconds, `Z`), `schema_version = 1` and `namespace = "eval"`. The XADD passes `maxlen=recipe.stream_max_len, approximate=True`.
- **A5 — `attempts` is checked, not computed.** It must be an `int` (not `bool`) in `0 ≤ attempts ≤ 2**31 - 1`, or `ValueError` is raised. That is a programming error in #4, not an `IngestError`. The cap (`max_attempts`) belongs to #4.
- **A6 — Order and return value.** Put first, then XADD, never the reverse. `publish` returns `PublishResult(hash, attempts, entry_id)`. #4 may log the entry id. The driver keeps no state between calls.
- **A7 — `now` and `new_id` are injectable** (`Callable[[], datetime]`, `Callable[[], str]`), so tests pin `created_at` and `id`.
- **A8 — Error message format.** `ingest of <path> to recipe <name> failed: <stage>: <detail>`. `<stage>` is `corpus file`, `MinIO put` or `Redis XADD`. `<detail>` is the exception type and its message, clipped to 300 characters. Neither the credentials nor a URL with userinfo ever appear. `IngestError` carries `.recipe`, `.path` and `.stage`, and sets `self.args` to its constructor args (#2 gotcha: copy and pickle).

## Requirements

### Must have

**Config** (`src/analytics/config.py`, `analytics.toml`, `tests/conftest.py` fixtures):
- `[run]` gains `io_deadline_s` (int ≥ 1, required). The shipped value is `30`.
- `RunConfig.io_deadline_s`. Existing validation rules apply: no `bool`, unknown keys rejected, all problems reported at once.

**Driver** (`src/analytics/ingest_driver.py`):

```python
INGEST_EVENT_TYPE = "IngestionRequest"
SCHEMA_VERSION = 1
EVAL_NAMESPACE = "eval"

def object_key(doc_hash: str) -> str                    # "aa/bb/<hash>"
def format_timestamp(moment: datetime) -> str           # UTC, microseconds, "Z"
def build_ingest_payload(*, doc_hash, filename, size, attempts, created_at, event_id) -> dict

@dataclass(frozen=True)
class PublishResult:
    hash: str; attempts: int; entry_id: str

class IngestError(Exception):          # .recipe, .path, .stage; str() is the failure_reason

class IngestDriver:
    def __init__(self, recipe: RecipeConfig, minio: MinioConfig, bucket_client: Minio,
                 redis_client: redis.Redis, corpus_dir: Path,
                 now=lambda: datetime.now(UTC), new_id=lambda: str(uuid.uuid4())): ...
    def publish(self, document: manifest.Document, attempts: int) -> PublishResult

def build_minio_client(minio: MinioConfig, credentials: MinioCredentials, run: RunConfig) -> Minio
def build_redis_client(redis: RedisConfig, run: RunConfig) -> redis.Redis
def drivers_from_config(config: Config, credentials: MinioCredentials, corpus_dir: Path) -> dict[str, IngestDriver]
```

- **Steps of `publish`, in order:**
  1. Check `attempts` (A5).
  2. Read the bytes, then check SHA-256 against `doc_hash` (D3).
  3. Build the payload (A4).
  4. `put_object(ingestion_bucket, object_key(hash), bytes, len)`.
  5. `xadd(recipe.stream, {...}, maxlen=recipe.stream_max_len, approximate=True)`.
  6. Return `PublishResult`.
- **Exceptions mapped to `IngestError`:**
  - Corpus file: `OSError`, plus the hash mismatch.
  - MinIO put: `minio.error.MinioException` (S3Error included), `urllib3.exceptions.HTTPError` (MaxRetryError, timeouts) and `OSError`.
  - Redis XADD: `redis.exceptions.RedisError` (ConnectionError and TimeoutError included).
  - Anything else propagates unchanged, because it is a bug.
- **No retries inside the driver** (D1, D2). The MinIO client is built with `retries=False`, so one refused connect is one error.
- **The Redis client** uses `decode_responses=True`, `protocol=2`, and the timeouts from D2. Creating either client makes no request.
- **No bucket creation.** Center owns the buckets (PRD L5). A missing bucket is `IngestError` (stage `MinIO put`, S3 `NoSuchBucket`).
- **Runtime containment:** `ingest_driver.py` imports neither `rag` nor the top-level `generated`, and does not read `contracts/`. The G3 AST scan from #2 is extended to cover it.

### Nice to have

- `IngestDriver.recipe_name` property for #4's logging.

### Out of scope

- When to publish or re-publish, `attempts` arithmetic and the `max_attempts` cap (#4).
- Waiting on the status stream: #4 polls `IndexStatus` instead.
- Creating buckets (center owns them), cleaning the ingestion bucket.
- A transient/permanent error split (D1).
- Recipe B's stream (#10). Compose config and credentials in compose (#9).
- A CLI command for manual ingestion (`ingest_file --namespace eval` already exists for that).

## Data Model

No database changes. The config gains `[run].io_deadline_s`. The stream entry shape is the existing `IngestionRequest` contract (schema_version 1), unchanged.

## API Changes

No HTTP or gRPC changes. Internal Python API only (above). The ingest event contract is consumed unchanged, with `namespace = "eval"`.

## UI Changes

None.

## Edge Cases

1. **Dies after the put, before the XADD** (row "Analytics dies after the MinIO put, before XADD"). The object exists and no event does. The recipe reports `NOT_INDEXED`, and #4 calls `publish` again. The same key gets the same bytes (A3), then the XADD goes out. Nothing in the driver needs repair.
2. **XADD sent, response lost** (Redis timeout after the write). `IngestError` is raised, and under D1 the run fails. The entry may still be in the stream, so the recipe may index the document anyway. That is harmless: the next run finds it `INDEXED`. A re-XADD with the same `attempts` is absorbed by the recipe's registry (`register` keeps the existing row).
3. **MinIO down or refusing:** `IngestError` (stage `MinIO put`) within about `io_deadline_s`, with no urllib3 retry loop. No XADD is sent.
4. **Redis down after a good put:** `IngestError` (stage `Redis XADD`). The object stays, as in edge case 1.
5. **Bucket missing or wrong credentials:** `S3Error` (`NoSuchBucket`, `AccessDenied`, `SignatureDoesNotMatch`) becomes `IngestError`. The message has the S3 code and never the keys.
6. **Corpus file edited after enqueue:** hash mismatch, so `IngestError("... corpus file changed: <path>")` with no put. A deleted file (`FileNotFoundError`) is `IngestError` too. Decision 7's "golden set changed since enqueue" check in #7 normally catches this first; D3 is the last line of defence.
7. **Empty file** (`size = 0`): allowed by the schema (`minimum: 0`). It is put and published, and the recipe reports `EMPTY_TEXT`, which #4 handles.
8. **`attempts` is a `bool` or negative:** `ValueError`, not `IngestError`, because it is a #4 bug (A5).
9. **Stream does not exist yet:** XADD creates it. The recipe's consumer group was created with MKSTREAM at its start, so this only happens when the recipe never started, and #4's readiness timeout catches it.
10. **Path with directories:** the manifest allows only top-level names (`is_corpus_file_name`), so `filename` is the path itself. The driver still uses `Path(path).name` and refuses a path that escapes `corpus_dir` (`..` or absolute) with `IngestError` (stage `corpus file`).

## Testing Criteria

Unit tests live in `tests/test_ingest_driver.py`. They use an in-memory fake bucket client (records `put_object` calls, can raise a given exception) and a fake Redis (records `xadd` calls, can raise). Config tests extend `tests/test_config.py`. Integration tests are marked `integration` and run against a real Redis (`REDIS_URL`) and a throwaway MinIO from `scripts/with-throwaway-minio.sh` (Decision 12; plan PD3), skipped when those variables are unset. **Approved by the owner 2026-12-24 (PRD 0.4).**

### Happy path

- **P1** — `publish(doc, 0)` puts the exact file bytes at `aa/bb/<hash>` in `ingestion_bucket` with the right length, then XADDs once to `recipe.stream` with `maxlen=stream_max_len, approximate=True`. The put comes before the XADD (call-order log).
- **P2** — The XADD fields are `event_type = "IngestionRequest"` and a `payload` JSON with exactly the A4 fields. `namespace = "eval"`, `attempts` as given, `filename` = basename, `size` = byte length, and `id` and `created_at` come from the injected `new_id` and `now`.
- **P3** — `publish(doc, 2)` carries `attempts = 2`. Two publishes of the same document put the same key with the same bytes, and send two XADDs with different `id`s (stateless).
- **P4** — `PublishResult` holds the hash, the attempts and the entry id the fake returned.
- **F1** — `drivers_from_config` returns one driver per recipe, keyed by name, sharing one MinIO and one Redis client. Building them makes no network call.

### Contract

- **V1** — `build_ingest_payload` output passes `Draft202012Validator(ingest_event.schema.json)` for `attempts` in {0, 1, 3}, `size = 0` and a large size.
- **V2** — When rag-service is installed (golden group), rag's `IngestEvent.parse(json.dumps(payload))` accepts it with `namespace = Namespace.EVAL`. Skipped otherwise.
- **V3** — `format_timestamp` matches the schema's `created_at` pattern for an aware UTC time, an aware non-UTC time (converted to UTC) and a time with zero microseconds.
- **V4** — `object_key` gives `aa/bb/<hash>` and equals rag's `ingest_file.object_key` when rag-service is installed.

### Edge cases

- **E1** — The file bytes differ from `doc_hash`: `IngestError`, stage `corpus file`, message names the path. No put, no XADD.
- **E2** — Missing file: `IngestError`, stage `corpus file`. No put, no XADD.
- **E3** — The path escapes `corpus_dir` (`../x`, absolute): `IngestError`, stage `corpus file`.
- **E4** — The fake put raises `S3Error(NoSuchBucket)`, `urllib3` `MaxRetryError` or `OSError`: `IngestError`, stage `MinIO put`. No XADD.
- **E5** — The fake XADD raises `redis.ConnectionError` or `redis.TimeoutError` after a good put: `IngestError`, stage `Redis XADD`. The put happened.
- **E6** — An unexpected exception (`RuntimeError`) from the fake put propagates unchanged, and is not wrapped.
- **E7** — `attempts` of `-1`, `True`, `"1"` or `2**31`: `ValueError`, with no file read and no calls.
- **E8** — `IngestError` survives `copy.copy` and `pickle` with `.recipe`, `.path` and `.stage` intact. Its `str()` matches the A8 format and is clipped to 300 characters of detail.
- **E9** — The credentials never appear in any `IngestError` message or in `repr` of the built clients.
- **T1** — `build_minio_client` builds a urllib3 pool with `Timeout(connect=io_deadline_s, read=io_deadline_s)` and retries disabled. `build_redis_client` sets both socket timeouts to `io_deadline_s`.
- **C1** — `[run].io_deadline_s` missing, `0`, a `bool` or a string is reported, with the other problems, in one `SetupError`. The shipped `analytics.toml` loads with `io_deadline_s = 30`.
- **G1** — Containment: `analytics.ingest_driver` imports neither `rag` nor the top-level `generated` (G3 scan extended).

### Integration (`-m integration`, real Redis + throwaway MinIO)

- **I1** — A real publish to a throwaway stream name (`eval-test.<uuid>`, deleted afterwards) puts an object whose `stat_object` size and downloaded bytes match. The stream holds one entry whose payload passes the schema. The test object key is a real corpus document's, so it is identical to what a real run writes.
- **I2** — MinIO endpoint pointed at a closed localhost port with `io_deadline_s = 2`: `IngestError` (stage `MinIO put`) in under 2 + 1 s, so urllib3 does not retry.

## Dependencies

- **#2 recipe client and config (done):** `RecipeConfig` (stream, MAXLEN), `MinioConfig`, `RedisConfig`, `RunConfig`, `load_minio_credentials`, `MinioCredentials`.
- **golden-set epic (done):** `manifest.Document`, `is_corpus_file_name`, the corpus layout (`evals/corpus`, manifest beside it).
- **recipe-contracts epic (done):** `namespace` in the ingest event schema, and the recipe consumer accepting `eval`.
- **New runtime dependencies:** `minio`, `redis`. **Dev:** `jsonschema`.
- **Consumers:** #4 (calls `publish`), #9 (corpus mount, credentials, compose `[minio]` and `[redis]` values), #10 (recipe B's stream from config).
