# Plan: Analytics HTTP API

**Spec**: .planning/specs/eval-api.md
**Epic**: `rag-eval-retrieval-e2e`, feature 8
**Created**: 2026-12-29
**Status**: done (merge `06e0787`)
**Branch**: `feature/eval-api` from `rag_eval` (`e424b65`), worktree `.worktrees/eval-api`. On the owner's go, it is merged locally into `rag_eval` with `--no-ff`.

---

## Stack

This is the Python 3.13 uv package `services/analytics`, with no Kotlin and no Next.js. The spartan layering maps onto it like this:

| Spartan layer | Here | Role |
|---|---|---|
| Controller | `api/app.py` routes | Thin: parse, call the service, map errors to status codes. |
| Manager | `api/service.py` `EvalService` | Trigger checks, enqueue/promote/wake, cancel, read assembly. No HTTP types. |
| Repository | `Store` (#1) | Unchanged, except one new read. |
| Service (external) | `RecipeClient.probe` (#2) | The only external call, in `GET /recipes`. |

The executor (#7) is started and stopped by the lifespan, and woken by `EvalService.trigger`.

Run the tests with `cd services/analytics && uv run pytest -W error`. Baseline: 1103 tests, all green on `rag_eval` (`e424b65`).

## Facts checked while planning (2026-12-29)

- **Packages (PyPI today).** fastapi 0.170.1 (requires starlette ≥ 1.6, pydantic ≥ 2.9, anyio ≥ 4.1), uvicorn 0.58.0 and httpx 0.29.0 all support Python ≥ 3.11. The venv already has httpx 0.29.0, pydantic 2.14.4 and anyio 4.16.0, pulled in transitively. Floors: `fastapi>=0.170.1` and `uvicorn>=0.58.0` (runtime), `httpx>=0.29.0` (dev).
- **The CLI imports no rag code at import time.** `cli.py` imports `corpus`, `lint` and `show`. Those import `extractor`, and `extractor` imports `rag.*` only inside functions. So `analytics serve` works in an image built `--no-group golden`. The `__main__.py` entry is `analytics.cli:main`.
- **Import guard.** `tests/test_generated.py:42` parametrizes the runtime modules that must not import `rag` or `generated`. The new `api/*.py` modules join that list.
- **Store reads.** These already exist:
  - `enqueue(identity) -> EnqueueResult(run, created)`
  - `promote_oldest() -> Run | None`
  - `cancel(id) -> CancelResult`
  - `get_run`, `list_runs(recipe)` (newest first), `queued_runs()` (FIFO)
  - `records(id)` (question_id order), `scores(id, version)`
  - `latest_complete_by_recipe()`, `recipe_names_in_history()`

  Each call opens its own connection (WAL, busy_timeout 5 s), so it is safe from FastAPI's thread pool alongside the executor thread.
- **Scoring.** These exist in `score.py`:
  - `scorer_version(tau)`
  - `summarize(run, score_rows, records) -> RunMetrics`, with `recall` and `mean_coverage` dicts keyed by int k
  - `rescore_complete_runs(store, golden, tau) -> RescoreReport`
  - `ScoreDataError`

  Score-row parsing is the private `_parse_row(run_id, row, ks)`. Each row holds `hit` and `coverage` (str k keys), `first_hit_rank` and `rr`.
- **Records.** `contexts_json` is a compact JSON list of `{rank, text, doc_hash, score}` (`collect.contexts_json`). An errored record has `contexts_json` null.
- **Executor.** `RunExecutor(store, config, paths, stages, *, scorer=None)` has `start()`, `wake()` and `stop(timeout) -> bool`. `ProductionStages(store, config, corpus_dir, *, credentials=...)` and `EvalPaths(golden, manifest, corpus)` with `EvalPaths.discover(cwd)` also exist. The executor resumes an active run before it promotes (`_next_run`), so an API-side promotion (spec A1) needs no executor change.
- **Golden, drafts and manifest.**
  - `load_golden(path)` raises `GoldenError` or `SetupError`.
  - `load_manifest(path)` raises `ManifestError`.
  - All three subclass `SetupError`. The "first error" is the first line of `str(error)`, as `executor.golden_invalid_reason` does.
  - `paths.DRAFTS_NAME = "golden.drafts.jsonl"` sits next to `golden.jsonl`. Today it is 0 bytes.
- **Config.** `load_config` rejects unknown tables and reports every problem. The helpers `_keys`, `_int(min)`, `_port`, `_text` exist, and `_load_lint` resolves paths against `path.parent`. `tests/conftest.py` holds `SERVICE_TOML` and `service_config()`. Every fixture config uses them, so any new required table must land in both in the same commit, or every config test fails.
- **uvicorn start order.** `Server.startup()` awaits `lifespan.startup()` before it creates the listening socket, so connections are refused during re-scoring (spec edge 12, Decision 20). Task 0 re-reads this in the installed uvicorn source and records it here. If it is not true, stop and ask the owner.
- **Test helpers.**
  - `tests/store/store_helpers.py`: `FakeClock`, `identity`, `run_in(store, status)`
  - `tests/executor_fakes.py`: `write_golden`, `write_manifest`, `make_executor`
  - `tests/score_fakes.py`: `answerable`, `unanswerable`, `ctx`
  - `tests/recipe_fake.py`: the gRPC `FakeRecipe`

  Gotcha from #1: a `tests/<sub>/conftest.py` shadows the top-level `conftest`, so the new tests stay flat files (`tests/test_api_*.py`).

## Plan decisions

- **PD1 — Thin routes over a plain service.** `EvalService` (in `api/service.py`) holds the logic and raises three domain errors: `NotFound(message)`, `Conflict(message)` and `StoredDataUnreadable(message)`. `app.py` maps them to `404`, `409` and `500` through exception handlers. T10 (8 concurrent triggers) runs against `EvalService.trigger` from threads, not through `TestClient`, so the race is real and the test does not depend on how the test client handles threads. The HTTP tests cover the mapping.
- **PD2 — Sync handlers.** Every route is `def`, not `async def`. Store and gRPC calls block, so FastAPI runs them in its thread pool. `GET /recipes` probes with a `concurrent.futures.ThreadPoolExecutor(max_workers=len(probers))` inside the handler. The deadline is the client's own (`index_status_deadline_s`); there is no extra timeout.
- **PD3 — `ApiDeps`** is a frozen dataclass:
  - `store: Store`, `config: Config`, `paths: EvalPaths`, `analytics_sha: str`
  - `executor: ExecutorLike`: a protocol with `start()`, `wake()`, `stop(timeout) -> bool`
  - `open_probers: Callable[[Config], Mapping[str, Prober]]`, where `Prober` has `probe() -> str` and `close()`. Production passes `clients_from_config`.
  - `rescore: Callable[[], None]`. Production passes `partial(rescore_on_start, store, paths.golden, tau)`.

  `create_app(deps)` returns the FastAPI app. The lifespan:
  1. Calls `deps.rescore()`.
  2. Calls `deps.executor.start()`.
  3. Calls `open_probers(config)` and keeps the result on `app.state`.
  4. Yields.
  5. Calls `executor.stop(config.api.shutdown_timeout_s)`, logging a WARNING on False, then closes each prober.
- **PD4 — `rescore_on_start(store, golden_path, tau)`** lives in `api/service.py`. It loads the golden set. On `SetupError` it logs a WARNING (`"golden set invalid, re-score skipped: <first line>"`) and returns. Otherwise it calls `rescore_complete_runs` and logs the report at INFO.
- **PD5 — Score and context parsing.** `score.py` gains a public `question_scores(run, row) -> dict` that wraps `_parse_row(run.id, row, run_ks(run.k))`, so the per-question view validates rows exactly as `summarize` does. Context JSON is parsed in `views.py`. Invalid JSON, or a value that is not a list of objects, raises `StoredDataUnreadable("stored records unreadable for run <n>: …")`. That is the same `500` path as A10.
- **PD6 — Metrics status** (spec D3) lives in `EvalService`:
  ```
  if run.status not in {COMPLETE, INCOMPLETE}: none
  current = scorer_version(tau); versions = store.scorer_versions(run.id)
  current in versions → current; versions non-empty → stale; else none
  ```
  M4 (`current` with scored = 0) cannot come from the store, because zero rows means `current` is missing from `versions`. M4 is therefore tested at the view level: `metrics_view(summarize(run, [], records))` gives null `recall_at`, `mrr` and `mean_coverage_at`. The service-level case of an `INCOMPLETE` run with every answerable record errored has no rows and shows `none`. The spec's M4 wording ("with zero scored questions under the current version → current") is unreachable through the store. Task 4 notes this in the spec as a clarification; it changes no behaviour.
- **PD7 — Trigger** (spec A1–A3). `EvalService.trigger(name)`:
  1. Look up the recipe → `NotFound`.
  2. `load_golden` → `Conflict("golden set invalid: <first line>")`.
  3. Drafts: `paths.golden.parent / DRAFTS_NAME`. Count the non-blank lines (`OSError` other than `FileNotFoundError` propagates as a 500). If the count is above 0 → `Conflict("golden set invalid: drafts file holds <n> items")`.
  4. `load_manifest` → `Conflict("corpus manifest invalid: <first line>")`.
  5. `enqueue(RunIdentity(...))`.
  6. If `created`, call `promote_oldest()`; the return value is ignored, since it may promote an older run.
  7. Re-read the run. `get_run` can only be None if a cancel slipped in, in which case return the enqueued view.
  8. Call `executor.wake()`, then return `(run, created)`.

  `wake()` is called only when a row was created or promoted, so T4–T7 assert no wake.
- **PD8 — Queue position.** `{run.id: i + 1 for i, run in enumerate(store.queued_runs())}`, computed once per request. List views build this map once, not once per run.
- **PD9 — Views** (`api/views.py`) are pure functions returning dicts. FastAPI serializes them; there are no pydantic response models in v1. The only pydantic model is `TriggerRequest(recipe: str = Field(min_length=1))`, which gives the `422`s. Timestamps go through `store.models.format_ts`, which gives the `Z` form of A7. The OpenAPI document stays FastAPI's default. Response schemas are out of scope; slice 1d can add models later without changing the JSON.
- **PD10 — `analytics_sha`** lives in `api/sha.py`: `resolve_analytics_sha(environ, repo_dir, run=_run_git) -> str`.
  - `_run_git(args, cwd)` runs `subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=5, check=True)`.
  - `FileNotFoundError`, `CalledProcessError` and `TimeoutExpired` → `"unknown"` plus a WARNING.
  - `repo_dir` is `Path(analytics.__file__).resolve().parent`, so git finds the enclosing repo.

  X1 injects `run` and never calls the real binary.
- **PD11 — `analytics serve`** lives in `api/serve.py`: `serve(config_path, *, environ, cwd, uvicorn_run=uvicorn.run) -> int`.
  1. `logging.basicConfig(level=INFO)`.
  2. `load_config`, then `load_minio_credentials`. A `SetupError` from either → stderr, return 2.
  3. Resolve the sha.
  4. `Store(config.store.path).migrate()`. `SchemaTooNew` → return 2.
  5. `paths = EvalPaths.discover(cwd)`. A `SetupError` → return 2.
  6. Build `RunExecutor(store, config, paths, ProductionStages(store, config, paths.corpus, credentials=creds))` and `ApiDeps`.
  7. `uvicorn_run(create_app(deps), host=, port=, workers=1, reload=False, log_level="info")`, then return 0.

  `cli.py` adds a `serve` subcommand with `--config PATH` (default `default_config_path()`). The app object is passed directly, so uvicorn cannot spawn more than one worker anyway.
- **PD12 — Config.** New dataclasses:
  - `StoreConfig(path: Path)`: resolved against the toml folder; not checked for existence, since the store creates its parent.
  - `ApiConfig(host: str, port: int, shutdown_timeout_s: int)`: `_text`, `_port`, `_int(min=1)`.

  Both tables and every key are required, and the strict loader has no fallback; the spec's "defaults" are the shipped values. `Config` gains `store` and `api`. `SERVICE_TOML` and `service_config()` add both tables in the same commit. The `store.path` in `service_config()` is a placeholder; tests that need a real store pass a `tmp_path`.
- **PD13 — Test fakes** go in a new `tests/api_fakes.py`:
  - `FakeExecutor` records its calls; `stop` returns a configurable value.
  - `FakeProber(fingerprint | exception, delay_s=0)` records `close()`.
  - `api_env(tmp_path, **overrides)` builds the real `Store` (migrated), the golden, manifest and drafts files (reusing `executor_fakes.write_golden` and `write_manifest`), `EvalPaths`, `Config` and `ApiDeps`, and returns `(deps, client_factory)`.

  `TestClient(create_app(deps))` is always used as a context manager, so the lifespan runs.
- **PD14 — Log tests** capture at the guarded level and assert the line was captured (gotcha from #5).
- **PD15 — `/healthz`** (the spec's nice-to-have) is planned. It is one route returning `{"status": "ok"}`, tested in task 7, so #9's compose health check has a target. It costs about 5 lines.

## Components

| Component | Type | Purpose |
|---|---|---|
| `create_app`, routes, error handlers, lifespan | Controller (FastAPI) | HTTP surface of PRD 6.6 minus `/compare`, plus `/healthz` |
| `EvalService` | Manager | Trigger (A1–A3), cancel (A4), run/list/questions/recipes reads, metrics status (D3) |
| `rescore_on_start` | Manager helper | Decision 20 start step, golden load failure tolerated (PD4) |
| `views` | Mapper (pure) | Run view, metrics view, questions view, recipe entry (A7) |
| `resolve_analytics_sha` | Utility | A11 |
| `serve` | Entrypoint | A13 start sequence, uvicorn |
| `StoreConfig`, `ApiConfig` | Config | A12 |
| `Store.scorer_versions` | Repository read | D3 |
| `score.question_scores` | Scoring helper | PD5 |

## File locations (new)

| File | Location | Purpose |
|---|---|---|
| `__init__.py` | `services/analytics/src/analytics/api/` | exports `create_app`, `ApiDeps` |
| `app.py` | same | FastAPI app, routes, handlers, lifespan |
| `service.py` | same | `EvalService`, domain errors, `rescore_on_start` |
| `views.py` | same | JSON builders |
| `sha.py` | same | `resolve_analytics_sha` |
| `serve.py` | same | `serve()` entrypoint |
| `api_fakes.py` | `services/analytics/tests/` | fakes and `api_env` |
| `test_api_sha.py`, `test_api_views.py`, `test_api_service.py`, `test_api_trigger.py`, `test_api_runs.py`, `test_api_questions.py`, `test_api_recipes.py`, `test_api_lifespan.py`, `test_serve.py` | `services/analytics/tests/` | tests by area |

## Files to change

| File | What changes | Why |
|---|---|---|
| `services/analytics/pyproject.toml`, `uv.lock` | add `fastapi`, `uvicorn` (runtime) and `httpx` (dev) | spec Must have |
| `services/analytics/src/analytics/config.py` | `StoreConfig`, `ApiConfig`, loaders, `Config.store` and `.api` | A12 |
| `services/analytics/analytics.toml` | `[store]` and `[api]` tables | A12 |
| `services/analytics/tests/conftest.py` | `SERVICE_TOML` and `service_config()` gain both tables | strict loader (fact) |
| `services/analytics/tests/test_config.py` | F1 cases | A12 |
| `services/analytics/src/analytics/store/repository.py` | `scorer_versions(run_id)` | D3 |
| `services/analytics/src/analytics/score.py` | public `question_scores(run, row)` | PD5 |
| `services/analytics/src/analytics/cli.py` | `serve` subcommand | A13 |
| `services/analytics/tests/test_generated.py` | `api/*.py` join the runtime import guard | the image has no rag |
| `.gitignore` | `services/analytics/data/` | A12 |
| `services/analytics/README.md` | "Running the service" section with a `curl` walk-through | spec Must have |
| `.planning/specs/eval-api.md` | M4 clarification (PD6) | spec accuracy |

## Tasks

### Phase 0: Setup

| # | Task | Files |
|---|---|---|
| 0 | Create worktree `.worktrees/eval-api` on `feature/eval-api` from `rag_eval`. Run `uv add 'fastapi>=0.170.1' 'uvicorn>=0.58.0'` and `uv add --group dev 'httpx>=0.29.0'`. Confirm the baseline of 1103 green with `-W error`, since the new packages may emit warnings on import. Read the installed `uvicorn/server.py` and confirm that lifespan startup runs before the socket is bound; record the result under Build notes. | `pyproject.toml`, `uv.lock` |

### Phase 1: Foundations (depends on Phase 0; tasks 1, 2, 3 in parallel)

| # | Task | Files |
|---|---|---|
| 1 | Config: `StoreConfig`, `ApiConfig`, loaders, `Config` fields (PD12). Add both tables to `analytics.toml` and to `SERVICE_TOML`/`service_config()` in the same commit. Add `services/analytics/data/` to `.gitignore`. Tests: F1. | `config.py`, `analytics.toml`, `tests/conftest.py` (+ `tests/test_config.py`, `.gitignore`) |
| 2 | `Store.scorer_versions(run_id)` (M6). `score.question_scores(run, row)` (PD5): a valid row round-trips; a malformed row raises `ScoreDataError` with the run id. | `store/repository.py`, `score.py` (+ `tests/store/test_reads.py` or the existing reads test file, `tests/test_score_summary.py`) |
| 3 | `api/sha.py` (PD10) and the empty `api/__init__.py`. Tests: X1. | `api/sha.py`, `api/__init__.py`, `tests/test_api_sha.py` |

### Phase 2: Service and views (depends on Phase 1)

| # | Task | Files |
|---|---|---|
| 4 | `api/views.py`: `run_view(run, queue_position)`, `metrics_view(RunMetrics)`, `questions_view(...)`, `recipe_entry(...)`, context parsing (PD5, PD9). Tests: the A7 timestamp regex (G2 part), `metrics_view` key mapping (M1 part), M4 at view level, malformed contexts → `StoredDataUnreadable`. Add the M4 clarification to the spec (PD6). | `api/views.py`, `tests/test_api_views.py`, `.planning/specs/eval-api.md` |
| 5 | `api/service.py`, part 1: domain errors, `EvalService.trigger` (PD7), `cancel` (A4), queue positions (PD8). New `tests/api_fakes.py` (PD13). Service-level tests: T10 (8 threads, one row, same id, exactly one `created`), the A1 promotion cases (empty store → PREPARING; older queued run → the new one stays QUEUED), no wake on 404/409. | `api/service.py`, `tests/api_fakes.py`, `tests/test_api_service.py` |
| 6 | `api/service.py`, part 2: `get_run` with metrics status (PD6), `list_runs`, `questions` (A9), `recipes` (D4, parallel probe, PD2), `rescore_on_start` (PD4). Service-level tests: the PD6 table, the recipes ordering rule. | `api/service.py`, `tests/test_api_service.py` |

### Phase 3: HTTP (depends on Phase 2)

| # | Task | Files |
|---|---|---|
| 7 | `api/app.py`: `ApiDeps`, `create_app`, routes, `TriggerRequest`, error handlers (PD1, PD3), `/healthz` (PD15). Export from `__init__`. Tests: T1–T9, C1–C3, G1–G5, `/healthz`. | `api/app.py`, `api/__init__.py`, `tests/test_api_trigger.py` (+ `tests/test_api_runs.py`) |
| 8 | Read routes through HTTP: M1–M5, P1–P5, R1–R4 (R3 timing: two 1 s probers in under 1.8 s). | `tests/test_api_runs.py`, `tests/test_api_questions.py`, `tests/test_api_recipes.py` |
| 9 | Lifespan: S1–S4 (order recorder over `rescore` and `executor.start`; S3 uses the real `rescore_on_start` against a COMPLETE run that is missing current rows). R5 wiring: a real `RecipeClient` against the gRPC `FakeRecipe` through `clients_from_config` as `open_probers`. | `api/app.py`, `tests/test_api_lifespan.py` |

### Phase 4: Entrypoint and docs (depends on Phase 3)

| # | Task | Files |
|---|---|---|
| 10 | `api/serve.py` (PD11), `cli.py` `serve` subcommand, `api/*.py` added to the import-guard parametrize. Tests: S5 (missing creds, config error, `SchemaTooNew` → 2, `uvicorn_run` never called), S6 (args passed: host, port, `workers=1`, `reload=False`). | `api/serve.py`, `cli.py`, `tests/test_serve.py` (+ `tests/test_generated.py`) |
| 11 | README "Running the service": env vars, `uv run analytics serve`, the endpoint table, and the slice 1b `curl` walk-through. Acceptance: `uv run pytest -W error` green (1103 + new), `ruff check` clean on changed files, new files through `ruff format`, `git status` clean except the intended files. L1 (live) only if the owner wants it before #9; it needs `GROQ_API_KEY="$GROQ" make stack` from the main checkout. Build notes go into this plan. | `README.md`, this plan |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---|---|---|
| A | 1, 2, 3 | disjoint files; each depends only on Phase 0 |
| B | 8, 9 | different test files; task 9 touches only the lifespan in `app.py`, after 7 |

| Sequential | Depends on | Why |
|---|---|---|
| 4 | 1, 2 | views read `RunMetrics`, `question_scores`, `format_ts` and config |
| 5 | 1, 3 | trigger needs `config.run.k` and the sha in deps |
| 6 | 2, 4, 5 | same file as 5; uses `scorer_versions` and views |
| 7 | 6 | routes call the service |
| 8, 9 | 7 | need the app |
| 10 | 9 | builds real deps for `create_app` |
| 11 | all | docs and acceptance |

## Testing plan (spec IDs → tasks)

| Spec IDs | Task | Level |
|---|---|---|
| F1 | 1 | config loader |
| M6, PD5 | 2 | store and score unit |
| X1 | 3 | unit, injected git runner |
| G2 timestamps, M1 mapping, M4, malformed contexts | 4 | pure views |
| T10, A1 promotion cases, PD6 table, recipes ordering | 5, 6 | service with a real store, fake executor and probers |
| T1–T9, C1–C3, G1–G5, `/healthz` | 7 | HTTP via `TestClient` |
| M1–M5, P1–P5, R1–R4 | 8 | HTTP |
| S1–S4, R5 | 9 | lifespan, gRPC fake |
| S5, S6, import guard | 10 | entrypoint, patched uvicorn |
| L1 | 11 | manual, optional |

**Spec edge cases → tests:**

| Edge case | Test |
|---|---|
| 1 Two triggers race | T10 (service), T3 (HTTP) |
| 2 Two recipes race, nothing active | T2 plus a task 5 service case: the second trigger's `promote_oldest` loses → QUEUED position 1 |
| 3 API and executor both promote | task 5 case: the store already has an active run when `promote_oldest` is called → None, run stays QUEUED |
| 4 Recipe retired | R4 (`configured: false`, GETs still 200), T4 (POST → 404) |
| 5 Golden, drafts or manifest invalid | T5, T6, T7 |
| 6 Drafts absent | T6 |
| 7 Cancel races a promotion | C2 (active → 409 naming the status) |
| 8 Cancel twice | C3 |
| 9 Recipe down during `/recipes` | R2, R3 |
| 10 τ changed | M2, S3 |
| 11 Golden edited after a run | P3, M2 |
| 12 Request during re-score | task 0 uvicorn source check; S1 order |
| 13 Malformed `metrics_json` | M5 |
| 14 Shutdown mid-run | S4 |
| 15 git missing | X1 |
| 16 Bad config or missing creds | S5, F1 |

## Gate 2

**Architecture**
- [x] Follows existing patterns: strict config loader, store as the only SQL, stages and executor untouched, fakes in `tests/*_fakes.py`, flat test files.
- [x] Each layer calls only the one below: routes → `EvalService` → `Store`, probers and executor. Views are pure.
- [x] Components are in the right directories: `src/analytics/api/` for the service surface, tests flat under `tests/`.

**Task breakdown**
- [x] All files to change are listed (12).
- [x] All new files are listed with locations.
- [x] Each task is small: at most 3 source or test files, plus the paired test or fixture file where noted.
- [x] Dependencies are explicit.
- [x] Parallel and sequential tasks are marked.

**Testing**
- [x] Data layer: M6, PD5.
- [x] Business logic: T10, promotion cases, PD6, recipes ordering, `rescore_on_start`.
- [x] API and integration: T, C, G, M, P, R, S, R5 gRPC wiring.
- [x] UI: none (slice 1d).
- [x] Every spec edge case maps to a test (table above).

## Build notes (2026-12-29)

- **Commits** on `feature/eval-api`:
  - `21df990` foundations: config, `scorer_versions`, `question_scores`, sha
  - `21172b7` service and views
  - `e6aa068` app, routes, lifespan
  - `00667f7` serve, CLI, import guard, README
  - `ab9a67d` review round 1
- **Tests:** 1247 green under `-W error`, up from 1103. ruff check is clean, and ruff format was applied to the new files.
- **Task 0:** in uvicorn 0.58.0, `Server.startup()` awaits `lifespan.startup()` (server.py:117) before `create_server` (line 155 on). Re-scoring therefore finishes before the port opens (edge 12). The new packages emit no warnings under `-W error`.
- **Deviation from PD1:** the domain errors live in `api/errors.py`, not `service.py`. `views.py` raises `StoredDataUnreadable` and `service.py` imports `views`, so keeping the errors in `service.py` would create an import cycle.
- **Smoke run:** real uvicorn on a temp port, temp store and dummy credentials. `/healthz`, `/recipes` (A unreachable, `probe_error` set), `/runs`, the `404` for an unknown recipe and `/openapi.json` all answered correctly. The log order was re-score, executor started, then "Uvicorn running". Shutdown was clean.
- **Review round 1 (NEEDS CHANGES):** 3 MEDIUM and 7 LOW findings, all fixed.
  - MEDIUM: run ids above 2**63-1 crashed SQLite with `OverflowError`, giving a bare 500. They are now guarded and return `404`.
  - MEDIUM: the P1 golden-order tests were vacuous, because golden order equalled id order. They now use a shuffled golden file plus a stray record that must sort last. Mutation-checked: removing the sort fails both tests.
  - MEDIUM: duplicated invalid-golden and invalid-manifest messages. The trigger now reuses the executor's reason builders.
  - LOW: 500s logged once in the handler; each prober closed in its own try; `serve` catches `sqlite3.Error` and `OSError`; `wakes == 0` asserted on refused triggers; inline imports moved; `any(... is None)` in the config loader.
- **Review round 2:** PASS.
- **Gotchas:**
  - `Store` creates its parent with `mkdir`. A file in the way raises `FileExistsError` (an `OSError`), not a `sqlite3` error.
  - zsh does not word-split `$VAR`, so the README uses a `post()` shell function.
  - A test of an ordering must use data in a non-default order.
- **Open / not done:** L1 (live run against the compose stack) is left to #9's acceptance unless the owner wants it first.
