# Plan: Eval ingestion driver

**Spec**: .planning/specs/eval-ingest-driver.md
**Epic**: `rag-eval-retrieval-e2e`, feature 3
**Created**: 2026-12-24
**Status**: done
**Branch**: `feature/eval-ingest-driver` from `rag_eval`, worktree `.worktrees/eval-ingest-driver`. On the owner's go, it is merged locally into `rag_eval` with `--no-ff`.

---

## Stack

Python 3.13 uv package `services/analytics`. There is no Kotlin and no Next.js, so the spartan Controller/Manager/Repository layering does not apply. The driver is a bottom-layer adapter: it calls only the MinIO and Redis clients and the filesystem, and #4 calls it. Run tests with `cd services/analytics && uv run pytest -W error`. Baseline: 878 tests, all green on `rag_eval` (`c020c3f`).

## Facts checked while planning (2026-12-24)

- **Library versions in the analytics venv** (from rag-service via the golden group): minio 7.2.20, redis 8.2.1, urllib3 2.8.1. `jsonschema` is **not** in the analytics venv, so it must be added to `dev`.
- **redis-py 8 retries by default.** A `redis.Redis(...)` with only timeouts set has a `Retry` with 10 retries and backoff. An XADD to a closed port took **4.9 s** before `ConnectionError`. With `retry=Retry(NoBackoff(), 0)` it failed in 0.001 s. On a hung Redis the default would wait about 10 × `io_deadline_s`, which breaks D2.
- **MinIO with `retries=False` fails at once.** `urllib3.PoolManager(timeout=Timeout(connect=2, read=2), retries=False)`: a put to a closed port raised `urllib3.exceptions.NewConnectionError` (a `urllib3.exceptions.HTTPError`) in 0.004 s.
- **`S3Error` can be built without a response.** `S3Error(None, "NoSuchBucket", msg, resource, request_id, host_id)` works, and `str()` starts with `S3 operation failed; code: NoSuchBucket`. Fakes can raise it.
- **Neither client prints credentials.** `repr(Minio)` is the default object repr. `repr(redis.Redis)` shows `username=<REDACTED>, password=<REDACTED>`.
- **The analytics pytest config has no markers and no addopts.** rag-service uses `markers = [...]` with `addopts = "-m 'not integration and not ollama and not groq'"`.
- **`make test-integration` covers center and rag-service only.** rag-service gets MinIO from `scripts/with-throwaway-minio.sh`, which sets `MINIO_URL`, `MINIO_ACCESS_KEY` and `MINIO_SECRET_KEY` for a throwaway container with random credentials. The Makefile defines `REDIS_URL ?= redis://localhost:6379/0`.
- **The G3 containment test** is `tests/test_generated.py::test_g3_runtime_modules_never_import_rag_service`, parametrized over module files.

## Plan decisions

- **PD1 — Redis client without retries.** `build_redis_client` passes `retry=Retry(NoBackoff(), 0)`, plus `socket_connect_timeout` and `socket_timeout` set to `io_deadline_s`, `decode_responses=True` and `protocol=2`. T1 asserts the retry count is 0.
- **PD2 — MinIO client without retries.** `urllib3.PoolManager(timeout=Timeout(connect=io_deadline_s, read=io_deadline_s), retries=False)` is passed as `http_client`. Also `secure=minio.secure`, and the credentials come from `MinioCredentials`.
- **PD3 — Integration tests use a throwaway MinIO plus `REDIS_URL`, not the compose MinIO.** This deviates from the spec's "compose MinIO" wording: the environment changes, the assertions do not. It follows rag-service: no credentials are read from config, and the dev MinIO is never touched. Integration tests are skipped unless `MINIO_URL`, `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY` and `REDIS_URL` are set. The test creates and removes its own bucket `eval-it-<hex>` and stream `eval-test.<uuid>`. The driver itself never creates buckets. `make test-integration` gains an analytics line. The spec's I1 and I2 wording is amended in task 1.
- **PD4 — Fakes live in `tests/ingest_fakes.py`, a plain module, not a conftest** (#1 gotcha).
  - `FakeBucket` records `put_object(bucket, key, data_bytes, length)` (it reads the stream) and can be set to raise.
  - `FakeRedis` records `xadd(name, fields, maxlen, approximate)`, returns ids `"1-0"`, `"2-0"`, … and can be set to raise.
  - Both append to one shared `calls` list, so P1 can assert put-before-XADD.
- **PD5 — Path check.**
  - `target = (corpus_dir / document.path).resolve()` must satisfy `target.is_relative_to(corpus_dir.resolve())`. Otherwise: `IngestError`, stage `corpus file`, detail `path escapes the corpus directory`.
  - An absolute `document.path` fails the same way, because `/` joined with an absolute path yields that path.
  - `filename = PurePosixPath(document.path).name`.
- **PD6 — Read the whole file into memory.** The corpus files are a few MB, so `data = target.read_bytes()`, `hashlib.sha256(data).hexdigest()`, and `put_object(..., io.BytesIO(data), len(data))`. No streaming.
- **PD7 — `IngestError(recipe, path, stage, detail)` sets `self.args = (recipe, path, stage, detail)`.** `str()` is `ingest of {path} to recipe {recipe} failed: {stage}: {detail}`. Each call site builds `detail` with `_describe(exc) = f"{type(exc).__name__}: {exc}"`, clipped to 300 characters. The hash-mismatch detail is `corpus file changed (expected doc_hash <first 12>…, actual <first 12>…)`.
- **PD8 — Attempts check.** `type(attempts) is int and 0 <= attempts <= 2**31 - 1`, else `ValueError`. The check runs first, before any file read (E7). `2**31 - 1` matches rag's `MAX_INTEGER`; V2 pins that against rag when rag-service is installed.
- **PD9 — `format_timestamp(moment)`** raises `ValueError` on a naive datetime. Otherwise it returns `moment.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")`, the same as rag's.
- **PD10 — E9 uses real clients against a closed port** with sentinel credentials (`AKSENTINEL…`, `SKSENTINEL…`). It asserts neither sentinel appears in `str(IngestError)`, in `repr(err)` or in the `repr` of either client. It runs in the unit suite, because a closed localhost port needs no infra.
- **PD11 — `pyproject.toml` pytest config** gains `markers = ["integration: needs Redis (REDIS_URL) and MinIO (MINIO_URL, MINIO_ACCESS_KEY, MINIO_SECRET_KEY); run with -m integration"]` and `addopts = "-m 'not integration'"`. `make test-analytics` keeps running `uv run pytest` and so skips them.

## Components

| Component | Type | Purpose |
|---|---|---|
| `RunConfig.io_deadline_s` | Config field | D2 |
| `object_key`, `format_timestamp`, `build_ingest_payload` | Pure functions | A4, D4 (the one payload builder the tests validate) |
| `PublishResult` | Frozen dataclass | A6 |
| `IngestError` | Exception | D1, A8 |
| `IngestDriver.publish` | Adapter | Steps 1–6 of the spec |
| `build_minio_client`, `build_redis_client` | Factories | D2, PD1, PD2 |
| `drivers_from_config` | Factory | A1, mirrors `clients_from_config` |
| `FakeBucket`, `FakeRedis` | Test helpers | PD4 |

## File locations (new)

| File | Location | Purpose |
|---|---|---|
| `ingest_driver.py` | `services/analytics/src/analytics/` | Driver, payload, error, client builders |
| `test_ingest_driver.py` | `services/analytics/tests/` | Unit tests P, F, V, E, T, G1-adjacent |
| `ingest_fakes.py` | `services/analytics/tests/` | `FakeBucket`, `FakeRedis` |
| `test_ingest_driver_integration.py` | `services/analytics/tests/` | I1, I2 (`-m integration`) |

## Files to change

| File | What changes | Why |
|---|---|---|
| `services/analytics/pyproject.toml` | `minio>=7.2.20`, `redis>=8,<9` in dependencies; `jsonschema>=4.23.0` in dev; pytest markers and addopts | A2, PD11 |
| `services/analytics/uv.lock` | Relocked | A2 |
| `services/analytics/src/analytics/config.py` | `RunConfig.io_deadline_s`, validated like the other `[run]` ints | D2 |
| `services/analytics/analytics.toml` | `io_deadline_s = 30` with a comment | D2 |
| `services/analytics/tests/test_config.py` | `SERVICE` constant gains the key; C1 tests | C1 |
| `services/analytics/tests/conftest.py` | `SERVICE_TOML` and `service_config()` gain the key | Builds `RunConfig` directly |
| `services/analytics/tests/test_generated.py` | G3 parametrize gains `ingest_driver.py` | G1 |
| `Makefile` | `test-integration` runs the analytics integration tests | PD3 |
| `services/analytics/README.md` | Short "Ingestion driver" section, integration-test command | Docs |
| `.planning/specs/eval-ingest-driver.md` | I1 and I2 environment wording (PD3); status | PD3 |

## Tasks

TDD per task: write the task's tests, see them fail for the right reason, implement, then run the full suite with `-W error`. One commit per task.

### Phase 0: Setup

| # | Task | Files |
|---|---|---|
| 0 | Worktree `.worktrees/eval-ingest-driver` on a new branch `feature/eval-ingest-driver` from `rag_eval`; symlink `.planning` the same way as before (never `git add` it); `uv sync` and run the baseline (878). No commit: `.planning` is not in the branch. | — |

### Phase 1: Dependencies and config

| # | Task | Files |
|---|---|---|
| 1 | Add `minio`, `redis` (runtime) and `jsonschema` (dev); add pytest markers and addopts (PD11); `uv lock`. Check: `uv run pytest -W error` still 878, and `uv run pytest -m integration` collects 0. | `pyproject.toml`, `uv.lock` |
| 2 | `[run].io_deadline_s`. Tests first: C1 (missing, `0`, `bool`, string, each reported with the others; the shipped toml has 30). Then the field, the validation and the toml value. **4 files** (deviation, like #2): the conftest builds `RunConfig` directly and breaks without the key. | `config.py`, `analytics.toml`, `tests/test_config.py`, `tests/conftest.py` |

### Phase 2: Driver (depends on Phase 1)

| # | Task | Files |
|---|---|---|
| 3 | Pure parts: `object_key`, `format_timestamp` (PD9), `build_ingest_payload`, `_check_attempts` (PD8). Tests V1 (jsonschema against `contracts/events/ingest_event.schema.json`, located from `REPO`), V2 (`IngestEvent.parse`, skipped without rag), V3, V4 (equals rag's `object_key` when installed), and E7 at the function level. | `ingest_driver.py`, `tests/test_ingest_driver.py` |
| 4 | `IngestError` (PD7), `PublishResult` and `IngestDriver.publish` (steps 1–6, PD5, PD6), with fakes. Tests P1–P4 and E1–E8. E7 also checks that no fake was called and no file was read (a path that does not exist proves it). | `ingest_driver.py`, `tests/ingest_fakes.py`, `tests/test_ingest_driver.py` |
| 5 | `build_minio_client` (PD2), `build_redis_client` (PD1) and `drivers_from_config`. Tests T1 (pool timeout and `retries is False`, redis kwargs, retry count 0), F1 (one shared client each, keyed by recipe, no network: the endpoints are closed ports and building succeeds), E9 (PD10). | `ingest_driver.py`, `tests/test_ingest_driver.py` |
| 6 | Containment: add `ingest_driver.py` to the G3 parametrize (G1). | `tests/test_generated.py` |

### Phase 3: Integration and docs (depends on Phase 2)

| # | Task | Files |
|---|---|---|
| 7 | I1: a real publish of one real corpus document (the smallest, `rust-ownership.md`) to a throwaway bucket and stream. `stat_object` size, downloaded bytes, one stream entry, payload passes the schema; bucket and stream removed in teardown. I2: closed port, `io_deadline_s = 2`, `IngestError` stage `MinIO put` in under 3 s. Makefile: `cd services/analytics && REDIS_URL=$(REDIS_URL) ../../scripts/with-throwaway-minio.sh uv run pytest -m integration -rs`. | `tests/test_ingest_driver_integration.py`, `Makefile` |
| 8 | README section (what `publish` does, D1 failure semantics, the integration command). Acceptance: `uv run pytest -W error` green (878 + new); `make test-integration` analytics line green with Redis up (`make up`, or skip with the reason stated if the owner does not start it); `git status` clean apart from intended files. Build notes go into this plan. | `README.md` |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---|---|---|
| A | 5, 6 | Different files; 6 only needs the module to exist (after 3) |

| Sequential | Depends on | Why |
|---|---|---|
| 3 | 1 | `jsonschema` in dev for V1 |
| 4 | 2, 3 | `RunConfig`, payload builder |
| 5 | 4 | Builds `IngestDriver` |
| 7 | 5 | Real clients from the builders |
| 8 | 7 | Acceptance over everything |

## Testing plan (spec IDs → tasks)

| Spec test | Task | Notes |
|---|---|---|
| C1 | 2 | Config, all-problems-at-once |
| V1–V4 | 3 | Contract; V2 and V4 skip without the golden group |
| P1–P4 | 4 | Fakes, shared call log |
| E1–E8 | 4 | E7 also at the function level in 3 |
| T1, F1, E9 | 5 | Real clients, no network beyond a closed localhost port |
| G1 | 6 | AST scan |
| I1, I2 | 7 | `-m integration`, throwaway MinIO + `REDIS_URL` (PD3) |

Spec edge cases 1–10 map to: 1 → P3 + E5 (put without XADD, then a second publish), 2 → E5, 3 → E4 + I2, 4 → E5, 5 → E4 + E9, 6 → E1 + E2, 7 → V1 (`size = 0`) plus a P-case with an empty file in 4, 8 → E7, 9 → I1 (the stream is created by XADD), 10 → E3.

There are no data-layer, HTTP or UI tests: the feature has no database, endpoint or UI.

## Gate 2

**Architecture**
- [x] Follows existing patterns: strict config loader, frozen dataclasses, injected clients, factory like `clients_from_config`, fakes in a plain test module.
- [x] Layering: the driver calls only MinIO, Redis and the filesystem; #4 calls the driver. No `rag` import at runtime (G1).
- [x] Files are in `src/analytics/` and `tests/`, as in #2.

**Task breakdown**
- [x] All changed files listed; all new files listed with locations.
- [x] Tasks are small; task 2 has 4 files (deviation stated, same reason as #2).
- [x] Dependencies and parallel/sequential marked.

**Testing**
- [x] Data layer: n/a (no database). Config tests: C1.
- [x] Business logic: P, E, V, T, F.
- [x] Integration: I1, I2.
- [x] UI: n/a.
- [x] Spec edge cases 1–10 mapped above.

---

## Build notes (2026-12-24)

- **Commits** on `feature/eval-ingest-driver`: `3719a89` (deps, marker, `io_deadline_s`), `dfe4503` (driver, fakes, unit tests, G3), `3747045` (integration tests, Makefile line, README), `66bcbcb` (review round 1 fixes). Merged locally `--no-ff` into `rag_eval` as `cb97b48` (not pushed); 916 tests green on the merge.
- **Tests:** 916 unit tests green under `-W error` (878 baseline + 38). I1 and I2 pass live: Redis is `ragpoc-redis-1` and MinIO is a throwaway from `with-throwaway-minio.sh`. No container or `eval-test.*` stream is left behind.
- **Mutation check:** removing `retry=Retry(NoBackoff(), 0)` fails T1 and E9 (E9 took 4.5 s with the default retries).
- **Found while building:** minio-py raises a bare `ValueError` for an invalid bucket name (for example `b`, too short). The config only checks that `ingestion_bucket` is non-empty, so a bad name would reach #4 as an unwrapped `ValueError`. This is not fixed here (config validation, out of #3 scope); it is a candidate follow-up: validate S3 bucket naming in `config.py`.
- **Review:** PASS in round 1, with 7 LOW items. Fixed:
  1. A NUL in the path is now an `IngestError` (`invalid path`).
  2. The `corpus file` detail uses `strerror`, so no absolute host path reaches `failure_reason`.
  3. T1 has a comment explaining that it reads client internals.
  4. The E9 bound is now 3 s.
  5. The integration fixture skips only on `redis.ConnectionError`.

  Not changed:
  6. The double `_check_attempts` is intentional: each function is safe on its own.
  7. `addopts` deselects integration tests even when one is named on the command line, so use `-m integration`. The README says so.
