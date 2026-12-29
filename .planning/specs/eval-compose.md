# Spec: Analytics service in compose (closes slice 1b)

**Created**: 2026-12-29
**Status**: done
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-retrieval-e2e`, feature 9
**Source**: epic brief #9, Decisions 1, 11, 12, 13, 20; epic risk "Slice 1a must land first" (S17 gate); PRD rev 3.1 section 11 (slice 1b acceptance); #4 plan PD11 (live L1 deferred to #9); #8 spec D2 (`analytics serve`, `[store]`/`[api]`, `ANALYTICS_SHA` > git > "unknown") and PD15 (`/healthz` for #9)
**Size**: S (1–1.5 days)

---

## Problem

Every slice 1b stage exists and `analytics serve` hosts them behind an HTTP API (#8), but analytics only runs on the host. Nothing builds an analytics image, the compose stack has no analytics service, and slice 1b's acceptance (a run reaches `COMPLETE`, a second run gives identical metrics, a queued trigger runs after the active one, cancel removes a queued run) has never been checked against the real stack. The readiness check from scratch (#4 L1) was deferred here for the same reason.

## Goal

- `make stack` starts an `analytics` container next to recipe A. It serves the #8 API on `127.0.0.1:8090` and reaches MinIO, Redis and `rag-server` by service name.
- One committed script runs the slice 1b acceptance against that stack and exits 0. Its output goes into the plan's build notes. **That closes slice 1b.**

## User stories

1. As the eval owner, I run `GROQ_API_KEY="$GROQ" make stack` and get analytics with the rest of the system, so I can trigger runs without a host process.
2. As the eval owner, I run the acceptance script once and get a pass/fail verdict on every slice 1b criterion, so I can close the slice on evidence rather than by hand-reading curl output.
3. As a developer, I run `make run_analytics` for the host dev loop against `make up` or `make stack` infrastructure, with no extra setup.
4. As the eval owner, I see which commit produced a run (`analytics_sha`) for runs made by the container too (Decision 11).

---

## Owner decisions (Q&A 2026-12-29)

- **D1 — Scope as drafted.** Build the Dockerfile, the compose config, the compose service, the `run_analytics` target, and the acceptance run including #4 L1. Out of scope: recipe B, compare, a compose e2e scenario, auth, and image publishing.
- **D2 — Startup dependencies are infrastructure only.** `analytics` waits for `redis` and `minio` to be healthy and for `center-migrate` to complete (it creates the ingestion bucket). It does **not** depend on `rag-server`: a recipe that is down shows in `GET /recipes` as `reachable: false`, and a run against it fails with a reason (#4, #7). This departs from the epic brief ("dependencies on ... `rag-server`"). Analytics then starts without a Groq key, and #10 can add recipe B under its own profile without a new dependency rule.
- **D3 — `GIT_SHA` comes from the Makefile.** `make stack` computes `git rev-parse --short HEAD`, adds `-dirty` when `git status --porcelain` prints anything, and exports `GIT_SHA`. Compose passes `${GIT_SHA:-unknown}` as the build argument, and the Dockerfile sets `ENV ANALYTICS_SHA=$GIT_SHA`. A raw `docker compose up --build` records `"unknown"`, which is allowed (Decision 11: record, never refuse). `ARG`/`ENV` are the last image layers, so a new sha rebuilds only one cheap layer.
- **D4 — Acceptance is a committed script.** `scripts/acceptance/slice_1b.py` uses the Python stdlib only (no jq, no httpx). It drives a running `make stack` over HTTP plus one `docker compose exec`, and prints one PASS/FAIL line per check. Its pure helpers have unit tests. It is not part of `make test` (it needs Ollama and takes several minutes).

**Agent defaults (open for owner veto):**

- **A1 — Image.** `services/analytics/Dockerfile` mirrors rag-service's: `python:3.13-slim`, uv pinned to `0.10.9`, `UV_COMPILE_BYTECODE=1`, `UV_LINK_MODE=copy`, `UV_PROJECT_ENVIRONMENT=/app/.venv`, `PYTHONUNBUFFERED=1`. It runs `uv sync --frozen --no-dev --no-group golden --no-group parity`, so the image has no rag-service, ranx or numba. It runs as user `app` (uid 10001), owns `/data`, uses `WORKDIR /eval`, and has `CMD ["analytics", "serve", "--config", "/config/analytics.toml"]`. The build context is `services/analytics`.
- **A2 — `.dockerignore`.** `services/analytics/.dockerignore` excludes `.venv/`, `**/__pycache__/`, `.pytest_cache/`, `tests/` and `data/` (the host store). It matches rag-service's list plus `data/`.
- **A3 — Compose config.** `deploy/analytics.compose.toml` is the in-image copy of `analytics.toml`. Only these values differ: `[minio].endpoint = "minio:9000"`, `[redis].host = "redis"`, recipe A `endpoint = "rag-server:50051"`, `[store].path = "/data/analytics.db"` (absolute, so it is not resolved against the read-only `/config`), `[api].host = "0.0.0.0"` (inside the container only; the published port stays on loopback), and `[lint].recipe_configs = ["config.compose.toml"]` (required by the loader, never read by `serve`). Everything else is equal, including `[run]`, `[matcher]` and the recipe's stream and `stream_max_len`. The file has no credentials.
- **A4 — Compose service `analytics`.** Its settings:
  - `profiles: ["app"]`, `image: ragpoc-analytics:${IMAGE_TAG:-dev}`.
  - `build.context: ./services/analytics`, `build.args.GIT_SHA: ${GIT_SHA:-unknown}`.
  - `environment`: `ANALYTICS_MINIO_ACCESS_KEY: minio_user`, `ANALYTICS_MINIO_SECRET_KEY: minio_password`. These are the local development defaults that compose already gives MinIO; the same lab-only comment applies.
  - `volumes`:
    - `./deploy/analytics.compose.toml:/config/analytics.toml:ro`
    - `./evals:/eval/evals:ro` (golden, drafts, manifest and corpus; `EvalPaths.discover` finds them from `WORKDIR /eval`)
    - `analytics_db:/data` (a new named volume)
  - `ports: ["127.0.0.1:8090:8090"]`.
  - `init: true`.
  - `healthcheck`: Python `urllib` GET of `http://127.0.0.1:8090/healthz`, with the same interval, timeout and retries as `rag-server`.
  - `restart: unless-stopped`.
  - `depends_on` as in D2.
- **A5 — e2e override.** `docker-compose.e2e.yml` gets `analytics: { ports: !reset [] }`. `scripts/e2e.sh` starts services by name and never starts analytics, but a full `up` of the e2e project must not clash with the dev stack's port 8090.
- **A6 — Makefile.**
  - `run_analytics`: `cd services/analytics && uv run analytics serve $(ARGS)`, with `ANALYTICS_MINIO_ACCESS_KEY ?= minio_user` and `ANALYTICS_MINIO_SECRET_KEY ?= minio_password` exported. These are the same dev defaults as compose, and values already set in the shell win. The host `analytics.toml` binds `127.0.0.1:8090`, the same as the container's published port, so a host analytics and the compose one cannot run at the same time. The bind fails at startup, which is the right outcome: two analytics instances would drive recipe A from two stores.
  - `GIT_SHA` is computed once (D3) and exported for `stack`.
  - `make test` and `make test-integration` already run the analytics suite (they predate #9), so they stay unchanged.
- **A7 — Acceptance script steps** (D4). It takes `--base-url` (default `http://127.0.0.1:8090`), `--compose-project` (default: the same rule as the Makefile, from the repo folder name; #0 gotcha), `--skip-reset`, `--deadline-s` (default 1800), and `--out` (write the JSON result).
  1. **Preflight.** `GET /healthz` returns `200`. `GET /recipes` shows A `reachable: true` with a fingerprint. `GET /runs?recipe=A` has no `QUEUED` or active run. Any failure exits 2 without changing anything.
  2. **L1 reset** (unless `--skip-reset`): `docker compose -p <project> exec -T rag-consumer python -m rag.tools.reset_index --namespace eval --yes`. It runs in the container because the compose registry lives in `/data/rag` (#0 gotcha).
  3. `POST /runs {"recipe":"A"}` returns `202 PREPARING`, `created: true` (run 1).
  4. A second trigger returns `202 QUEUED`, `queue_position: 1`, `created: true` (run 2). A third trigger returns `202` with run 2's id and `created: false`.
  5. Cancel run 2 returns `200 {"cancelled": true}`. `GET /runs/<run2>` returns `404`. A second cancel returns `404`.
  6. A trigger returns `202 QUEUED` (run 3). Cancelling run 1 returns `409`, and the message names its active status.
  7. Poll `GET /runs/<id>` every 5 s until both runs are terminal or the deadline passes. Run 1 must be `COMPLETE` with `metrics.time_to_index_s` not null: it indexed from scratch, which is the L1 check. Run 3 must be `COMPLETE` with `preparing_started_at >= ` run 1's `finished_at` (it ran after the active one) and `time_to_index_s` null ("already indexed", Decision 13).
  8. **Identical metrics:** run 1 and run 3 have equal `recall_at`, `mrr` and `mean_coverage_at` (exact equality, all k), and equal `scored`, `errored`, `timeouts`, `excluded`, `fingerprint`, `golden_version`, `corpus_hash` and `k`. Latency and `time_to_index_s` are excluded on purpose.
  9. `GET /runs/<id>/questions` for each run returns one record per golden item. The count comes from `evals/golden.jsonl`, not a hard-coded 25. Both runs show `analytics_sha` equal to the image's `ANALYTICS_SHA`, and neither is `"unknown"` when the script runs after `make stack`.

  It prints one line per check (`PASS 4 queued trigger` / `FAIL 8 identical metrics: mrr 0.617 != 0.611`). It exits 0 when all pass, 1 on any FAIL, and 2 on preflight or setup problems. It never deletes analytics runs.
- **A8 — Helper tests location.** `scripts/acceptance/test_slice_1b.py` runs with `cd services/analytics && uv run pytest ../../scripts/acceptance`, like the #0 spike tests. The script imports no `analytics` package code, so it also runs from any Python 3.13.
- **A9 — Docs.** The analytics README gets a "Running in compose" section: start, port, the volume, how `ANALYTICS_SHA` is set, the host/compose port clash, and the acceptance command. The `docker-compose.yml` header comment lists the new service. The epic's row 9 and the slice 1b success criteria are updated after acceptance passes.

---

## Requirements

### Must have

- `services/analytics/Dockerfile` and `.dockerignore` (A1, A2). The image builds from a clean checkout with `docker compose --profile app build analytics`, and the runtime environment has no `rag`, `ranx` or `numba` module.
- `deploy/analytics.compose.toml` (A3) loads through `load_config` with no problems.
- The `analytics` compose service (A4, D2) and the `analytics_db` volume. `make stack` brings it up healthy, and `make down` stops it.
- `GIT_SHA` plumbing (D3). A run created by the container records the sha `make stack` computed.
- The e2e override entry (A5).
- `make run_analytics` (A6).
- `scripts/acceptance/slice_1b.py` with helper tests (D4, A7, A8).
- **The slice 1b acceptance run passes** against `make stack` with host Ollama. Its output is recorded in the plan's build notes. This includes #4 L1 (readiness from an empty eval index).
- README and compose comments (A9).

### Nice to have

- An acceptance `--restart-check` that runs `docker compose restart analytics` while run 3 is `COLLECTING` and asserts the run still ends `COMPLETE` with the same metrics. This is a live check of #7 resume.
- A `make acceptance-1b` target that wraps the script.

### Out of scope

- Recipe B, `config.recipe-b.toml`, multi-recipe compose (#10).
- `GET /compare` (#11).
- A compose e2e scenario for analytics (v2; Decision 12).
- Auth, TLS, publishing images, and secrets beyond the lab dev defaults.
- Running Ollama in compose (backlog B5).
- Changes to analytics Python code. If acceptance finds a bug, the fix is a separate commit on the same branch, recorded in the build notes.

---

## Data Model

No schema change. A new named volume `analytics_db` holds `/data/analytics.db` (SQLite WAL, #1 migrations run by `serve` at start). `make demo-reset` already removes every named volume of the project with `down -v`, so this one is included.

## API Changes

None. The #8 API is served unchanged on `127.0.0.1:8090`. `GET /healthz` (#8 PD15) is the compose health check.

## UI Changes

None (slice 1d).

---

## Edge Cases

1. **No Groq key.** `rag-server` refuses to start, and analytics still starts (D2). `GET /recipes` shows A `reachable: false`. A run fails in PREPARING with the #4 "unreachable" reason. Acceptance preflight exits 2 and says the recipe is unreachable.
2. **Ollama not running on the host.** The consumer fails embedding jobs. Run 1 ends `FAILED` with the #4 failure-record reason, or the readiness timeout fires (7 min). Acceptance reports FAIL at step 7 with the run's `failure_reason`.
3. **Host analytics already on 8090.** The compose port publish fails, and `make stack` reports it. The reverse case also fails at bind (A6). Two analytics instances never run against recipe A at once.
4. **Stale run left active from an earlier session.** Preflight sees a `QUEUED` or active run and exits 2 without triggering. The owner waits or restarts analytics, and the run resumes or finishes (#7).
5. **`evals/` edited while the stack runs.** The mount is live, so the next `POST /runs` reads the new files. Drafts present → `409`. Golden changed between enqueue and PREPARING → run `FAILED` "golden set changed since enqueue" (Decision 7). The read-only mount stops analytics from writing there.
6. **Build without `make`.** `ANALYTICS_SHA="unknown"` is recorded. Acceptance step 9 then fails on purpose, because the check is about provenance.
7. **Image without rag-service.** `analytics serve` must import nothing from `rag`. #8 checked this on the host. The image is the real proof: if an import leaks, the container exits at start and the health check never passes.
8. **Volume owned by root.** The `/data` directory is created and owned by uid 10001 in the image. A fresh named volume copies that ownership, so `Store` can create the database.
9. **Eval reset run against the wrong project.** `--compose-project` defaults to the Makefile rule, and the script prints the project before it resets. A host `reset_index` against compose is never used (#0 gotcha: it clears Qdrant but not compose's registry).
10. **Index slower than the 7 min readiness timeout** (for example, Ollama is busy with a user upload). Run 1 ends `FAILED` with the timeout reason, and acceptance FAILs at step 7 with that reason. The fix is to re-run on an idle stack, not to change the defaults (Decision 1 assumes one idle consumer).

---

## Testing Criteria

Test IDs for owner approval. **K** = config (pytest, in `make test-analytics`), **H** = acceptance helpers (pytest, `scripts/acceptance`), **B** = image and compose checks (run during build, recorded in notes), **L** = live acceptance (the script itself).

### Compose config (A3)

- **K1** `load_config(deploy/analytics.compose.toml)` succeeds. `store.path == /data/analytics.db`, `api.host == "0.0.0.0"`, `api.port == 8090`, `minio.endpoint == "minio:9000"`, `redis.host == "redis"`, recipe A endpoint `rag-server:50051`.
- **K2 (drift guard)** Parsed with `tomllib`, the compose file and `services/analytics/analytics.toml` are equal after the A3 keys are masked. A `[run]` or `[matcher]` edit to one file alone fails the test.
- **K3** Recipe A's `stream` and `stream_max_len` equal `[redis].stream` and `[redis].stream_max_len` in `deploy/config.compose.toml`, so analytics XADDs to the stream the compose consumer reads.
- **K4** The compose file has no `access_key` or `secret_key` key anywhere (the loader also rejects them; this test also covers a future table the loader does not know).

### Acceptance helpers (A7)

- **H1** `compare_metrics(a, b)` returns no differences for equal metrics and ignores `latency_p50_ms`, `latency_p95_ms` and `time_to_index_s`.
- **H2** It reports each differing key with both values: a `recall_at["5"]` change, an `mrr` change, a `scored` change, and a `fingerprint` change each give one line.
- **H3** `golden_item_count(path)` counts non-blank lines in a fixture golden file.
- **H4** `default_compose_project(Path("/x/RagPOC.v2"))` gives the same name as the Makefile rule (lowercase, only `[a-z0-9_-]`, no leading non-alphanumeric).
- **H5** `wait_terminal` with a fake clock and a fake GET returns when the status is terminal, and raises a timeout naming the last status after the deadline.
- **H6** Exit codes: a preflight failure → 2, any FAIL → 1, all PASS → 0 (tested on the step runner with fake HTTP).

### Image and compose (B, recorded in build notes)

- **B1** `docker compose --profile app config -q` passes. With `-f docker-compose.e2e.yml`, analytics has no published ports.
- **B2** `docker compose --profile app build analytics` succeeds from a clean checkout. `docker run --rm --entrypoint python ragpoc-analytics:dev -c "import rag"` fails with `ModuleNotFoundError`, and the same holds for `ranx` and `numba`.
- **B3** The container runs as uid 10001. `ANALYTICS_SHA` equals `make stack`'s `GIT_SHA`.
- **B4** `make stack` reaches `analytics` healthy with `GROQ_API_KEY` set. Without the key, analytics is still healthy and `GET /recipes` shows A unreachable (edge 1, D2).
- **B5** `make run_analytics` with the compose stack down and `make up` running starts and answers `/healthz`. With `make stack` running, it fails to bind 8090 (A6).

### Live acceptance (L, needs `make stack` + host Ollama)

- **L1** `scripts/acceptance/slice_1b.py` exits 0. Every step 1–9 of A7 prints PASS. The output and the two run ids go in the build notes.
- **L2** Re-run with `--skip-reset`. Both runs are "already indexed" and the metrics are identical to L1's (cross-session determinism, matching the #0 finding).

---

## Dependencies

- **Code:** #8 (`analytics serve`, `/healthz`, `ANALYTICS_SHA` resolution, `[store]`/`[api]`), #7 (executor, queue, cancel), #4 (readiness, timeout defaults), #1 (store migrations at start).
- **Recipe contracts epic:** S17 is merged. Center skips status events outside the `user` namespace (`services/center/internal/status/handler.go`), which satisfies the epic's gate on #9's acceptance.
- **Infra:** Docker with compose ≥ 2.24 (`!reset` is already used by the e2e override). Host Ollama with `qwen3-embedding:4b` pulled. `GROQ_API_KEY` for `rag-server` to start.
- **Consumers:** #10 adds recipe B to `deploy/analytics.compose.toml` and the compose profile. #11's acceptance runs against this service. Slice 1d's center proxy targets `analytics:8090`.
