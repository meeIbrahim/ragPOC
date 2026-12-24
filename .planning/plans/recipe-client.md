# Plan: Recipe client and recipes config

**Spec**: .planning/specs/recipe-client.md
**Epic**: `rag-eval-retrieval-e2e`, feature 2
**Created**: 2026-12-24
**Status**: done
**Branch**: `feature/eval-recipe-client` from `rag_eval`, worktree `.worktrees/eval-recipe-client`. On the owner's go, it is merged locally into `rag_eval` with `--no-ff`.

---

## Stack

Python 3.13 uv package `services/analytics`. There is no Kotlin and no Next.js, so the spartan Controller/Manager/Repository layering does not apply. The client is the bottom layer and calls only `grpc` and the generated stubs. Run tests with `cd services/analytics && uv run pytest -W error`. Baseline: 792 tests (604 analytics + 188 store).

## Facts checked while planning (2026-12-24)

- **Gencode versions.** rag-service's committed stubs were generated with protobuf 7.35.1 (`rag_pb2.py` header) and grpc 1.83.1 (`GRPC_GENERATED_VERSION`). The analytics venv runs grpcio 1.86.1 and protobuf 7.37.0, which come in through rag-service in the `golden` group.
- **Same protoc output.** Running protoc from the rag-service env into a temp `analytics/generated/` gives a `rag_pb2.py` byte-identical (`cmp`) to `services/rag-service/src/generated/rag_pb2.py`.
- **Both copies import together.** One process imported both `generated.rag_pb2` and `analytics.generated.rag_pb2`/`rag_pb2_grpc` without a descriptor-pool error, and the two `serialized_pb` are equal (edge case 11).
- **A recipe with no listener fails fast.** A call to a port with nothing listening, without `wait_for_ready`, returned `UNAVAILABLE` after 0.002 s with a 5 s deadline (P2).
- **Reconnect is quick.** After a server starts on that port, the same channel succeeded after about 1.15 s (12 polls at 0.1 s), and a stopped server gives `UNAVAILABLE` at once. E5's 5 s poll budget has headroom.
- **gRPC writes a `GOAWAY` info line to stderr** through absl on server stop. It is harmless, and no test asserts stderr.
- **Fixtures touched by the config change.** `tests/conftest.py` builds `Config(matcher=..., lint=...)` directly and writes an `analytics.toml` for the lint command tests. `tests/test_config.py` concatenates `"[matcher]…" + LINT` bodies. Both need the new tables.

## Plan decisions

- **PD1 — Version floors equal the gencode versions:** `grpcio>=1.83.1` and `protobuf>=7.35.1` in `[project].dependencies`. `ValidateProtobufRuntimeVersion` refuses an older runtime. `grpcio-tools` is not added to analytics.
- **PD2 — One `grpc-generate` target, protoc run twice from the rag-service env.** The second run writes `--python_out/--pyi_out/--grpc_python_out` to `services/analytics/src/analytics/generated`. A second sed then rewrites `import rag_pb2 as rag__pb2` to `from analytics.generated import rag_pb2 as rag__pb2`. After `make grpc-generate`, `git status` must show no change to rag-service's or center's generated files.
- **PD3 — The fake recipe lives in `tests/recipe_fake.py`, a plain module, not a conftest.** This follows the #1 gotcha: a sub-conftest shadows the top-level `conftest`.
  - `FakeRecipe(servicer)` starts `grpc.server(ThreadPoolExecutor(4))` on `127.0.0.1:0`, exposes `.port` and `.target`, and has `stop()` and `restart()` (same port).
  - The servicer records every request. Per test, it is set to return a response, abort with a code, raise, or sleep.
  - The test fixture stops the server with `stop(None)` in teardown.
- **PD4 — Free port for P2:** bind a socket to `127.0.0.1:0`, read the port and close it. The reuse race is negligible on a laptop.
- **PD5 — Restart on the same port (E5):** `FakeRecipe.restart()` builds a new `grpc.server` and `add_insecure_port(f"127.0.0.1:{port}")`. If it returns 0 (port not reusable yet), the test retries binding for up to 2 s before failing. This was not fact-checked; confirm in task 5.
- **PD6 — Test config helpers.**
  - `tests/test_config.py` gains a `SERVICE` text constant (the four new tables with valid values) and `service_with(table, **changes)`, in the style of the existing `lint_with`. Every existing body gets `+ SERVICE`.
  - `tests/conftest.py` gains a `SERVICE_TOML` string and a `service_config()` that builds the dataclasses. It writes `SERVICE_TOML` into the lint command's toml and passes the dataclasses to `Config(...)`.
- **PD7 — Deadlines stay whole seconds (A3).** E2 uses a 1 s deadline with a 3 s fake sleep and asserts the call returns in under 2 s. `dataclasses.replace(run, retrieve_deadline_s=1)` builds the test config.
- **PD8 — Status mapping uses a dict from `rag_pb2.DOCUMENT_STATUS_*` values to `"INDEXED"/"FAILED"/"NOT_INDEXED"`.** proto3 enums are open, so an unknown number arrives as a plain int. Anything not in the dict, `UNSPECIFIED` included, raises `RecipeProtocolError` (M3).
- **PD9 — One translation point.** `_call(method, request, deadline)` wraps every stub call and turns `grpc.RpcError` into the two exception types, using `exc.code().name` and `exc.details()`. Response checks run after `_call` returns. `probe()` is `index_status([])`, and returns its fingerprint, so the empty-fingerprint check (M1) applies to both.
- **PD10 — `RecipeError` carries `recipe`, `code` (a str or `None`) and `details`.** `str()` is built in `__init__` from those three fields, so #4 and #5 can store `str(exc)` as `failure_reason` as is.
- **PD11 — Containment test (G3) parses the two modules' AST.** It fails on any `import rag…`, `from rag…`, `import generated…` or `from generated…`. Relative imports and `analytics.generated` are allowed.
- **PD12 — Credentials share `config.py`** (`MinioCredentials`, `load_minio_credentials`). One module holds every piece of analytics configuration. `load_config` never calls it (A1).

## Components

| Component | Type | Purpose |
|---|---|---|
| `RunConfig`, `MinioConfig`, `RedisConfig`, `RecipeConfig` | Frozen dataclasses | New config tables (spec Config) |
| `Config.recipe(name)` | Lookup | Recipe by name, used by #4 and #8 |
| `load_minio_credentials` / `MinioCredentials` | Env loader + masked value | D2 |
| `analytics.generated` | Generated stubs | D3 |
| `DocumentState`, `IndexStatusResult`, `Hit` | Frozen dataclasses | Plain results; no protobuf types leak out |
| `RecipeError` → `RecipeUnreachable`, `RecipeCallError` → `RecipeProtocolError` | Exceptions | A6 split |
| `RecipeClient` | gRPC client | `probe`, `index_status`, `retrieve`, `close`, context manager, `name`/`endpoint` |
| `clients_from_config` | Factory | One client per recipe |
| `FakeRecipe` | Test helper | In-process server (A8) |

## File locations

| File | Location | Purpose |
|---|---|---|
| `__init__.py`, `rag_pb2.py`, `rag_pb2.pyi`, `rag_pb2_grpc.py` | `services/analytics/src/analytics/generated/` | Generated stubs (committed) |
| `recipe_client.py` | `services/analytics/src/analytics/` | Client, results, exceptions, factory |
| `recipe_fake.py` | `services/analytics/tests/` | `FakeRecipe` + configurable servicer |
| `test_generated.py` | `services/analytics/tests/` | G1, G2, G3 |
| `test_recipe_client.py` | `services/analytics/tests/` | P, I, R, F, E, M |

## Files to change

| File | What changes | Why |
|---|---|---|
| `Makefile` | `grpc-generate` writes analytics stubs too (PD2) | D3 |
| `services/analytics/pyproject.toml`, `uv.lock` | Runtime deps `grpcio`, `protobuf` (PD1) | Client needs them without the `golden` group |
| `services/analytics/src/analytics/config.py` | New tables, validation, `recipe()`, credentials (PD12) | Spec Config |
| `services/analytics/analytics.toml` | `[run]`, `[minio]`, `[redis]`, `[[recipes]]` with host values (A2) | Spec Config, C2 |
| `services/analytics/tests/test_config.py` | `SERVICE` constant, new tests C1–C9, S1–S3 | PD6 |
| `services/analytics/tests/conftest.py` | `SERVICE_TOML`, `service_config()` for the lint fixtures | PD6; keeps 604 tests green |
| `.planning/epics/rag-eval-retrieval-e2e.md`, `.planning/specs/recipe-client.md` | Row 2 and spec status at close | Bookkeeping |

## Tasks

Effort: S overall. Commits may be batched per phase, as in #1.

### Phase 1: Foundations (tasks 1 and 2 in parallel)

| # | Task | Files | Test |
|---|---|---|---|
| 1 | Stubs: extend `grpc-generate` (PD2), run it, commit `analytics/generated/` with an empty `__init__.py`; add the runtime deps (PD1) and `uv lock`. The generated files count as one artifact | `Makefile`, `pyproject.toml` + `uv.lock`, `src/analytics/generated/*`, `tests/test_generated.py` | G1, G2; `git status` clean for rag-service and center generated files after the run |
| 2 | Config tables: dataclasses, validation per spec, `Config.recipe`, shipped `analytics.toml`, fixture updates (PD6). Four files: the fixtures must change in the same commit, or 604 tests break | `config.py`, `analytics.toml`, `tests/test_config.py`, `tests/conftest.py` | C1–C10 |

### Phase 2: Credentials (depends on task 2: same file)

| # | Task | Files | Test |
|---|---|---|---|
| 3 | `MinioCredentials` (masked `__repr__`), `load_minio_credentials(environ)`; not called from `load_config` | `config.py`, `tests/test_config.py` | S1–S3 |

### Phase 3: Client (depends on tasks 1 and 2; sequential, all touch `recipe_client.py`)

| # | Task | Files | Test |
|---|---|---|---|
| 4 | Results, exceptions (PD10), `RecipeClient` happy path with `_call` (PD9), `name`/`endpoint`, context manager, `clients_from_config`; `FakeRecipe` (PD3) | `recipe_client.py`, `tests/recipe_fake.py`, `tests/test_recipe_client.py` | P1, I1, R1, R2, F1 |
| 5 | Error translation in `_call`; `FakeRecipe.restart` (PD5) | `recipe_client.py`, `tests/recipe_fake.py`, `tests/test_recipe_client.py` | P2, E1–E5 |
| 6 | Response checks (PD8), protocol errors | `recipe_client.py`, `tests/test_recipe_client.py` | M1–M4 |
| 7 | Containment (PD11) | `tests/test_generated.py` | G3 |

### Phase 4: Close (depends on Phase 3)

| # | Task | Files | Test |
|---|---|---|---|
| 8 | Full suite under `-W error`. Run `make grpc-generate` once more and check nothing changes. `uv build --wheel` lists `analytics/generated/*.py` (record this in build notes). Review. After the owner merges: epic row 2 → done, spec status → done | `.planning/epics/rag-eval-retrieval-e2e.md`, `.planning/specs/recipe-client.md` | `uv run pytest -W error` |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---|---|---|
| A | 1, 2 | Disjoint files |

| Sequential | Depends on | Why |
|---|---|---|
| 3 | 2 | Same `config.py` and `test_config.py` |
| 4 | 1, 2 | Imports the stubs and `RecipeConfig`/`RunConfig` |
| 5, 6 | previous | Same `recipe_client.py` |
| 7 | 4 | Scans `recipe_client.py` |
| 8 | 7 | Whole suite |

## Testing plan

Each spec test ID maps to one task. There is no data layer or HTTP API in #2. The "business logic" here is config validation and the client's error and response contract, and the "integration" tests are the in-process gRPC tests.

| Spec tests | Task | Spec item covered |
|---|---|---|
| G1, G2 | 1 | D3; edge case 11 |
| C1–C10 | 2 | Config requirements; edge cases 9, 12, 13 |
| S1–S3 | 3 | D2; edge case 10 |
| P1, I1, R1, R2, F1 | 4 | Client must-haves; edge cases 7, 8 |
| P2, E1–E5 | 5 | A6; edge cases 1–5; row "Recipe unreachable at trigger" |
| M1–M4 | 6 | Response checks; edge case 6 |
| G3 | 7 | Runtime containment |

Mutation spot-check at review (not a test). Each of these must fail at least one test:
- Map `DEADLINE_EXCEEDED` to `RecipeCallError` (E2 must fail).
- Send the default namespace (P1, I1, R1).
- Drop the position check on hashes (M2).
- Let `load_config` read the env (S2 or C10).
- Remove the sed (G1).

Restore from a copy, never with `git checkout <file>`.

## Gate 2

- **Architecture: ✅**
  - Matches the analytics package's flat-module style and the strict loader in `config.py`.
  - The client is the bottom layer: it calls only `grpc` and the stubs, and has no store and no HTTP.
  - Files sit under `src/analytics/` and `tests/`.
- **Task breakdown: ✅**
  - All new and changed files are listed. Each task is one commit.
  - Two tasks go over 3 files, with stated reasons: task 1 (generated artifact) and task 2 (fixtures must move with the schema).
  - Dependencies and the parallel group are marked.
- **Testing: ✅**
  - Every spec test ID is mapped. Every spec edge case maps to a test.
  - There is no data layer or UI, which is N/A and stated.

**Gate 2: PASSED.**

## Build notes

Built 2026-12-24 in `.worktrees/eval-recipe-client`, branch `feature/eval-recipe-client`.
- **Commits:**
  - `a59c522`: stubs, config tables, credentials.
  - `092134a`: client, fake recipe, tests.
  - `4f1cee8`: review round 1.
- **Tests:** 792 before the build, 878 after, clean under `-W error`.
- **Task order deviation:**
  - G3 (task 7) was written with G1 and G2 in task 1.
  - Credentials (task 3) were written together with task 2.
  - The client code for tasks 4–6 went in as one piece. Its tests were red first (import error).
  - To prove the tests can fail, the plan's mutations were run. Each one failed at least one test: DEADLINE_EXCEEDED mapped to call error, user namespace in each RPC, no hash position check, no rank check, credential branch removed, no window/timeout check, sed removed.
  - Files were restored from a copy and checked with `cmp`.
- **Spec wording fix:** the proto's user namespace is `NAMESPACE_USER`; `NAMESPACE_UNSPECIFIED` is also treated as user. "Default namespace" in the spec means this. The client only sends `NAMESPACE_EVAL`.
- **PD5 confirmed:** `FakeRecipe.restart()` binds the same port again at once.
- **Checks at close:**
  - `make grpc-generate` run again gives no diff.
  - `uv build --wheel` ships `analytics/generated/*` and `recipe_client.py`.
  - In a separate env with `--no-group golden`, the client, config and generated tests pass (112), and G2 is skipped.
- **Review round 1: PASS, with 8 LOW items.** Fixed:
  - E5 pins the reconnect backoff with a `channel_factory`.
  - The fake shuts down its executors.
  - A context-manager close test was added.
  - Exceptions copy and pickle cleanly, via `args` and `__str__`.
  - The gRPC error is kept as `__cause__`.
  - Endpoint hosts may contain `_`. IPv6 literals are documented as not supported.
  - The README gained a service config section and a note on the `analytics.generated` naming.
  - Skipped as style only: `_int`/`_port` near-duplicates, placement of the env-var constants.
- **Merged** locally with `--no-ff` into `rag_eval` as `da9caba` on 2026-12-24 (not pushed). 878 tests green on the merge under `-W error`.
