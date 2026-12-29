# Plan: Analytics service in compose (closes slice 1b)

**Spec**: .planning/specs/eval-compose.md
**Epic**: `rag-eval-retrieval-e2e`, feature 9
**Created**: 2026-12-29
**Status**: done (merge `e51c389`)
**Branch**: `feature/eval-compose` from `rag_eval` (`2adce69`), worktree `.worktrees/eval-compose`. On the owner's go, it is merged locally into `rag_eval` with `--no-ff`.

The spec's agent defaults A1–A9 and test list K/H/B/L are taken as approved by the owner running `/spartan:plan`. A veto still changes the plan before build.

---

## Stack

Neither Kotlin nor Next.js. This feature is infrastructure (a Dockerfile, compose, a Makefile) plus a pytest config test in `services/analytics` (Python 3.13, uv) and one stdlib Python script with its own pytest file. The layered backend rules do not apply. No analytics Python code changes (spec, out of scope).

## Facts checked while planning (2026-12-29)

- **F1. No-golden sync works without rag-service on disk.** I copied `pyproject.toml`, `uv.lock`, `README.md` and `src/` into an empty temp folder and ran `uv sync --frozen --no-dev --no-group golden --no-group parity` with uv 0.10.9. It succeeded: the `rag-service` path source is never touched. `import analytics.api.serve, analytics.executor` works. `import rag`, `ranx` and `numba` each fail with `ModuleNotFoundError`. So the Dockerfile can copy only `services/analytics`.
- **F2.** `load_config` resolves `[store].path` as `base / path`. An absolute path stays absolute (`/data/analytics.db`).
- **F3.** `[lint]` is required, and `recipe_configs` must be a non-empty list of strings. `serve` never opens those files.
- **F4.** `serve` finds `evals/` with `EvalPaths.discover(cwd)`, which walks up from the working directory to the first folder that holds `evals/corpus/`. With `WORKDIR /eval` and `./evals` mounted at `/eval/evals`, discovery works.
- **F5.** Recipe A's stream settings in compose are in `[redis]` (`stream = "ingest.docs"`, `stream_max_len = 324000`) of `deploy/config.compose.toml`.
- **F6.** `scripts/e2e.sh` runs `up ... center rag-consumer` by name, so the `analytics` service never starts in e2e. `make demo-reset` runs `down -v`, which removes the new volume too.
- **F7.** Docker Compose v5.2.0 is installed, and `!reset` is already used in `docker-compose.e2e.yml`.
- **F8.** The `ragpoc` stack is running now (`rag-consumer`, `rag-server`, `center`). `services/analytics/data/`, `qdrant_data/` and `ingestion_docs/` are git-ignored.
- **F9.** The #0 spike tests run with `cd services/analytics && uv run pytest ../../scripts/spikes/eval-e2e`. The test file imports its module from the same folder (pytest `rootdir` insertion, no `__init__.py`, no conftest).
- **F10.** The Makefile's project name rule is `basename | tr 'A-Z' 'a-z' | tr -cd 'a-z0-9_-' | sed 's/^[^a-z0-9]*//'`. From `.worktrees/eval-compose`, it gives `eval-compose`.

## Plan decisions

- **PD1 — Live checks run in the worktree as project `eval-compose`** (owner, 2026-12-29). The owner stops the `ragpoc` stack with `make down`, which keeps its volumes and bind folders. Then `GROQ_API_KEY="$GROQ" make stack` runs from the worktree. That gives fresh volumes and empty bind folders under the worktree, so L1 really starts from an empty index. After the live tasks, the owner runs `make demo-reset` in the worktree (it asks for a typed "reset") and restarts `ragpoc` from the main checkout. Never run `make stack` from the worktree under project `ragpoc`: compose would recreate MinIO and Qdrant on the worktree's empty bind folders.
- **PD2 — `GIT_SHA` is target-specific.** It is set only on `stack`, so no other target runs git:
  ```make
  stack: GIT_SHA ?= $(shell git rev-parse --short HEAD 2>/dev/null || echo unknown)$(shell [ -n "$$(git status --porcelain 2>/dev/null)" ] && echo -dirty)
  stack: export GIT_SHA
  ```
  A `GIT_SHA` set in the shell wins. Untracked files count as dirty, the same as `api/sha.py`'s host rule. The Dockerfile has `ARG GIT_SHA=unknown` and `ENV ANALYTICS_SHA=$GIT_SHA` as its last two instructions.
- **PD3 — Dockerfile layer order:** base → uv → env → `COPY pyproject.toml uv.lock README.md` → `COPY src` → `uv sync` → user and `/data` → `WORKDIR /eval` → `ARG`/`ENV` sha → `CMD`. A new sha rebuilds only the last layer (D3).
- **PD4 — Healthcheck:** `["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8090/healthz', timeout=2)"]` with interval 2s, timeout 3s, retries 30 (the `rag-server` values). `urlopen` raises on a non-2xx status, so the exit code follows the response.
- **PD5 — K2 masks an explicit key list:** `minio.endpoint`, `redis.host`, `recipes[*].endpoint`, `store.path`, `api.host`, `lint.recipe_configs`. Both files are parsed with `tomllib`, the masked keys are removed from each, and the rest must be equal. Adding a key to only one file fails the test.
- **PD6 — K tests find the repo files from `Path(__file__).resolve().parents[2]`** (`services/analytics/tests` → the repo root). They skip nothing: the files are in the repo.
- **PD7 — One script file.** `scripts/acceptance/slice_1b.py` holds pure helpers, a step runner and `main()`. Calls go through two injected seams: `http(method, path, body) -> (status, json)` (urllib by default) and `clock` / `sleep`. H tests pass fakes. The docker exec goes through a third seam, `run_cmd(argv) -> returncode`, called with `cwd` set to the repo root (`Path(__file__).resolve().parents[2]`), so `docker compose -p <project>` finds `docker-compose.yml`.
- **PD8 — Polling.** `wait_terminal` polls every 5 s until a status in `{COMPLETE, INCOMPLETE, FAILED}` appears or the deadline passes. On timeout it raises `StepTimeout` naming the last status and `progress`. Run 3 is polled only after run 1 is terminal.
- **PD9 — `analytics_sha` check (step 9):** both runs equal each other, and the value is not `"unknown"`. The script cannot read the image env over HTTP. B3 compares the value with `GIT_SHA` by hand.
- **PD10 — The B checks are run and recorded, not automated.** B1–B5 are shell commands in tasks 3, 4 and 8, with output summarized in the build notes.
- **PD11 — Nice-to-haves.** `--restart-check` and `make acceptance-1b` are built only if tasks 1–9 finish inside the S estimate. Otherwise they are left out and noted.

---

## Components

| Component | Type | Purpose |
|---|---|---|
| analytics image | Dockerfile | Runtime-only venv (no golden/parity/dev), runs `analytics serve` as uid 10001 |
| `deploy/analytics.compose.toml` | config | In-container analytics config, service hostnames, store in `/data` |
| `analytics` compose service | compose | Wires image, config, `evals/`, volume, port, health, dependencies |
| `run_analytics`, `GIT_SHA` | Makefile | Host dev loop; build provenance for `make stack` |
| `slice_1b.py` | script | Slice 1b acceptance against a running stack |
| `test_compose_config.py` | pytest | K1–K4: compose config loads and does not drift |
| `test_slice_1b.py` | pytest | H1–H6: acceptance helpers and step runner |

## File locations (new)

| File | Location | Purpose |
|---|---|---|
| `Dockerfile` | `services/analytics/` | Image (A1, PD3) |
| `.dockerignore` | `services/analytics/` | Build context filter (A2) |
| `analytics.compose.toml` | `deploy/` | Compose config (A3) |
| `test_compose_config.py` | `services/analytics/tests/` | K1–K4 |
| `slice_1b.py` | `scripts/acceptance/` | Acceptance script (A7) |
| `test_slice_1b.py` | `scripts/acceptance/` | H1–H6 |

## Files to change

| File | What changes | Why |
|---|---|---|
| `docker-compose.yml` | `analytics` service, `analytics_db` volume, header comment line | A4, D2, A9 |
| `docker-compose.e2e.yml` | `analytics: ports: !reset []` | A5 |
| `Makefile` | `run_analytics` target and `.PHONY`, target-specific `GIT_SHA` on `stack` | A6, D3, PD2 |
| `services/analytics/README.md` | "Running in compose" section | A9 |
| `services/analytics/analytics.toml` | Comment on `[api].host`/`port` points to the compose file and the port clash | A3, A6 |
| `.planning/specs/eval-compose.md`, epic | Status and row 9 after acceptance | A9 |

---

## Tasks

### Phase 0: Setup

| # | Task | Files |
|---|---|---|
| 0 | Create branch `feature/eval-compose` from `rag_eval` and worktree `.worktrees/eval-compose`. Run `make test-analytics` in the worktree to get a green baseline (1247 tests). | — |

### Phase 1: Config, image, script helpers (depends on 0; tasks 1, 2 and 3 can run in parallel)

| # | Task | Files |
|---|---|---|
| 1 | **Compose config (TDD).** Write K1–K4 first and see them fail (file missing). Then write `deploy/analytics.compose.toml` from `analytics.toml` with the A3 changes, and comment `analytics.toml`'s `[api]` lines. K green. | `services/analytics/tests/test_compose_config.py`, `deploy/analytics.compose.toml`, `services/analytics/analytics.toml` |
| 2 | **Image.** Write the Dockerfile (A1, PD3) and `.dockerignore` (A2). Check by building: `docker build -t ragpoc-analytics:dev --build-arg GIT_SHA=test services/analytics`. Then B2 (the `import rag`/`ranx`/`numba` checks fail) and B3 (`id -u` = 10001, `ANALYTICS_SHA=test`), using `docker run --rm --entrypoint ...`. | `services/analytics/Dockerfile`, `services/analytics/.dockerignore` |
| 3 | **Acceptance helpers (TDD).** H1–H5 first, then `compare_metrics`, `golden_item_count`, `default_compose_project`, `wait_terminal` and the `StepTimeout` error in `slice_1b.py`. | `scripts/acceptance/slice_1b.py`, `scripts/acceptance/test_slice_1b.py` |

### Phase 2: Wiring and runner (depends on Phase 1)

| # | Task | Files |
|---|---|---|
| 4 | **Compose service.** Add `analytics` (A4, D2, PD4), the `analytics_db` volume, the header comment line, and the e2e override (A5). B1: `docker compose --profile app config -q`, and with the e2e file, check that analytics has no ports. | `docker-compose.yml`, `docker-compose.e2e.yml` |
| 5 | **Makefile.** Add `run_analytics` with the exported dev credential defaults (A6), and the target-specific `GIT_SHA` on `stack` (PD2). Check: `make -n stack` shows no git output on other targets, and `make -p stack \| grep GIT_SHA` shows the value. | `Makefile` |
| 6 | **Step runner and CLI (TDD).** H6 first (preflight failure → 2, a FAIL → 1, all PASS → 0, using fake `http`/`run_cmd`/`clock`). Then steps 1–9 (A7), the PASS/FAIL lines, `--out` JSON, and argparse. Depends on task 3. | `scripts/acceptance/slice_1b.py`, `scripts/acceptance/test_slice_1b.py` |
| 7 | **Docs.** The README "Running in compose" section (A9): start, port 8090, the volume, `ANALYTICS_SHA`, the host/compose port clash, the acceptance command, and the worktree project note (PD1). | `services/analytics/README.md` |

### Phase 3: Live (depends on Phase 2; owner steps marked)

| # | Task | Files |
|---|---|---|
| 8 | **Owner:** run `make down` in the main checkout. **Owner:** run `GROQ_API_KEY="$GROQ" make stack` in the worktree. Agent: B4 (analytics healthy, `GET /recipes` shows A reachable), B3 (the run's `analytics_sha` equals `make stack`'s `GIT_SHA`, checked after task 9's first run), and B5: `make run_analytics` fails to bind 8090 while the stack runs. The other half of B5 (the host loop starts with only `make up`) runs after task 9: `docker compose stop analytics`, then `make run_analytics` + `/healthz`, then `docker compose start analytics`. B4's no-key half: `docker compose stop rag-server`, check that `GET /recipes` shows A unreachable and analytics stays healthy, then start it again. | — |
| 9 | **Live acceptance.** L1: `uv run --project services/analytics python scripts/acceptance/slice_1b.py --out <tmp>`, with the project defaulting to `eval-compose`. L2: the same with `--skip-reset`. Record the output, run ids, metrics and timings in the build notes. If a check fails, debug it (systematic-debugging). A code fix is its own commit, recorded in the notes. | plan build notes |
| 10 | **Close.** Spec status → done; epic row 9 → done (after merge); tick slice 1b success criteria lines 25–28 that L1/L2 proved. **Owner:** run `make demo-reset` in the worktree, then `make stack` in the main checkout. | spec, epic, plan |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---|---|---|
| A | 1, 2, 3 | Separate files, no shared output |
| B | 4, 5, 7 | Separate files, all need Phase 1 only |

| Sequential | Depends on | Why |
|---|---|---|
| 6 | 3 | Extends the same script and test files |
| 4 | 1, 2 | Mounts the config and builds the image |
| 8 | 4, 5 | Needs the service and the `GIT_SHA` plumbing |
| 9 | 6, 8 | Needs the runner and a running stack |
| 10 | 9 | Records the acceptance results |

---

## Testing plan (spec IDs → tasks)

| Spec ID | Kind | Task |
|---|---|---|
| K1–K4 | pytest, `make test-analytics` | 1 |
| H1–H5 | pytest, `scripts/acceptance` | 3 |
| H6 | pytest, `scripts/acceptance` | 6 |
| B1 | shell | 4 |
| B2, B3 (image half) | shell | 2 |
| B3 (run half), B4, B5 | shell, live | 8 |
| L1, L2 | live script | 9 |

No data-layer, business-logic or UI tests: this feature changes no Python service code, schema or UI (spec). The config tests (K) stand in for business logic, the helper tests (H) for the script, and the live run (L) for integration.

**Spec edge cases → tests:**

| Edge | Covered by |
|---|---|
| 1 No Groq key | B4 (no-key half), H6 (preflight unreachable → exit 2) |
| 2 Ollama down | H6 (a FAILED run → FAIL line with `failure_reason`); not provoked live |
| 3 Host analytics on 8090 | B5 |
| 4 Stale active run | H6 (preflight sees an active run → exit 2) |
| 5 `evals/` edited | Read-only mount (task 4); behaviour already tested in #7/#8 |
| 6 Build without make | B3 with `--build-arg` absent → `unknown`; H6 (`"unknown"` sha → FAIL 9) |
| 7 rag import leak | B2, B4 (container healthy) |
| 8 Volume ownership | B4 (store created on a fresh volume, PD1) |
| 9 Wrong project reset | H4 (project rule), the script prints the project before the reset |
| 10 Slow index | H5 (timeout names the last status); L1 on an idle stack |

---

## Gate 2

**Architecture**
- [x] Follows existing patterns: the Dockerfile mirrors rag-service's, the compose service mirrors `rag-server` (loopback port, `init`, healthcheck, profile), the script mirrors the #0 spike layout.
- [x] Layering: no service code changes, so there is no layer to cross.
- [x] Files are in the conventional folders (`deploy/`, `services/analytics/`, `scripts/`).

**Task breakdown**
- [x] Every file to change is listed.
- [x] Every new file is listed with its location.
- [x] Each task touches 3 files or fewer.
- [x] Dependencies are explicit.
- [x] Parallel and sequential tasks are marked.

**Testing**
- [x] Data layer: none (no schema). K tests cover config.
- [x] Business logic: H tests cover the acceptance logic.
- [x] Integration: B checks plus the L live run.
- [x] UI: n/a.
- [x] All 10 spec edge cases are mapped.

Gate 2: PASS.

---

## Build notes (2026-12-29)

**Commits** on `feature/eval-compose`: `8574eea` (compose config, image, acceptance helpers), `e34db08` (compose service, Makefile, runner, README), `7fa2cc6` (review round 1).

**Tests:** 1252 analytics tests (+5 K tests) and 48 acceptance tests (H1–H6), all green under `-W error`.

**Deviations from the plan**
- **PD2:** macOS has GNU Make 3.81, which rejects target-specific `export` (`stack: export GIT_SHA` fails with "No rule to make target `export'"). `GIT_SHA` stays target-specific (`stack: GIT_SHA ?= ...`, expanded only by `stack`), and the recipe passes it inline: `GIT_SHA="$(GIT_SHA)" docker compose ...`. `run_analytics` sets its credential defaults the same way, with `${VAR:-default}` in the recipe.
- **Process slip:** a check with `make -p run_analytics` executed the target, which started a host `analytics serve` against the then-running `ragpoc` stack. It was stopped within seconds. The host store it created was empty (no runs), and it was deleted. Lesson: `make -p` runs the goal; use `make -n` or `make -pn`.

**Review:** round 1 NEEDS CHANGES (1 MEDIUM, 4 LOW), all fixed in `7fa2cc6`; round 2 PASS.
- MEDIUM: compose's default 10 s stop grace equalled `[api].shutdown_timeout_s`. Fixed with `stop_grace_period: 30s`.
- LOW: added a healthcheck `start_period: 30s`.
- LOW: step 7 fails on null metrics instead of a TypeError.
- LOW: step 7 requires `errored == timeouts == 0`, `scored > 0` and `scored + excluded == golden count`, so two equally empty runs cannot pass step 8. Checked against `score.summarize`: `excluded` counts the error-free records without a score row.
- LOW: optional `GIT_SHA` env check on `analytics_sha`.

**Image and compose checks (B)**
- B1: `docker compose --profile app config -q` passes. With the e2e file, analytics has `ports: None`. Analytics `depends_on` is `center-migrate`, `minio`, `redis` (D2).
- B2: the image is 439 MB. `import rag`, `import ranx` and `import numba` each fail with `ModuleNotFoundError`. `import analytics.api.serve` works.
- B3: uid 10001, `WORKDIR /eval`, `/data` owned by `app`. `--build-arg GIT_SHA=test` gives `ANALYTICS_SHA=test`, and no arg gives `unknown`. Live: `make stack` baked `e34db08` (the worktree was clean). The rebuild with `GIT_SHA=7fa2cc6` recorded `7fa2cc6` on runs 1–6.
- B4: analytics is healthy and the store was created on the fresh `analytics_db` volume (uid 10001 ownership works). With `rag-server` stopped, analytics stayed healthy and `GET /recipes` gave `reachable: false`, "recipe A unreachable: DEADLINE_EXCEEDED: Deadline Exceeded". After `start`, A was reachable again with the same fingerprint.
- B5: with the stack up, `make run_analytics` ran its lifespan startup, then failed with `[Errno 48] error while attempting to bind on address ('127.0.0.1', 8090): address already in use`, stopped the executor and exited (make Error 3). The first half (host loop with only `make up`) was not run: the host serve path is unchanged since #8's smoke run, and B5's bind failure shows `run_analytics` starts serve with the credentials.

**Live acceptance (L)**, compose project `eval-compose` from the worktree (PD1), host Ollama, recipe A fingerprint `c988179ffe06`:
- **L1 PASS** (runs 1, 2 cancelled, 3). `reset_index` ran in `rag-consumer` and reported "deleted 0 points ... 0 eval indexed_documents rows": the fresh project had nothing to delete. The reset command is proven to run, not to delete. Run 1 indexed the corpus from empty: `time_to_index_s` 245.5 (spike: 252.9). It started at 08:20:31.07 and finished at 08:24:41.40. Run 3 started 2 ms after run 1 finished (08:24:41.401) and finished at 08:24:46.25, already indexed.
  - Metrics, identical on runs 1 and 3:
    - Recall@1 0.476 (10/21), @3 0.714, @5 0.857 (18/21), @10 0.952
    - MRR 0.6167
    - scored 21, excluded 4, errored 0
  - This equals the #0 spike (Hit@5 18/21, MRR 0.617, Hit@1 10/21).
  - Latency p50 196/201 ms, p95 201/207 ms.
- **L2 PASS** (runs 4, 5 cancelled, 6) with `--skip-reset`. Both runs were already indexed (`time_to_index_s` null). Their metrics are identical to L1's: cross-session determinism holds.
- Nice-to-haves (PD11): `--restart-check` and `make acceptance-1b` were not built.

**Merged** locally into `rag_eval` with `--no-ff` as `e51c389` (not pushed); 1252 analytics + 43 acceptance tests green on the merge under `-W error`. Spec and epic row 9 done; slice 1b success criteria ticked.

**Open for the owner**
- Tear down: `make demo-reset` in the worktree, then `make stack` in the main checkout.
