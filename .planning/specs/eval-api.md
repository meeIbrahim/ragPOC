# Spec: Analytics HTTP API

**Created**: 2026-12-29
**Status**: done
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-retrieval-e2e`, feature 8
**Source**: epic brief #8, Decisions 4, 6, 8, 11, 15, 17, 20, 22; PRD rev 3.1 section 6.6 (analytics API), S19, S20, section 7.1–7.2 (metrics), section 10 rows "Two triggers race" and "Recipe retired"; #1 spec A1 (`[store]` table left to the first feature that starts the service), #2 spec A1 (the entrypoint calls `load_minio_credentials`), #6 spec D2/D5 (skipped re-scores, `summarize` on read), #7 spec user story 1 and plan item "For #8" (`failure_reason` exposure)
**Size**: M (1.5–2 days)

---

## Problem

Every run stage exists and the executor chains them (#7), but nothing can start a run or read its results. No process hosts the executor, nothing re-scores on start before serving (Decision 20), and there is no way to see a run's progress, failure reason, metrics or per-question contexts. Slice 1b's acceptance ("a run reaches `COMPLETE`; two runs give identical metrics; a trigger while a run is active is queued; cancelling a queued run removes it") cannot be checked without an API, and #9 (compose), #11 (compare) and slice 1d (center proxy, SPA) all build on it.

## Goal

- `analytics serve` starts the service on the host in this order: load config and MinIO credentials, migrate, re-score, start the executor, serve. It stops the executor on shutdown.
- The six PRD 6.6 endpoints, except `/compare` (#11), answer as specified, with FastAPI request validation and an OpenAPI document (Decision 4).
- Slice 1b's acceptance can be run with `curl` against the host service: trigger, watch progress, read metrics, queue a second trigger, cancel it.
- Runs of a recipe that left the config stay readable (S20, "Recipe retired").

## User stories

1. **As the eval owner**, I want to `POST /runs {"recipe": "A"}` and get the run id and its status straight away, so I can trigger an evaluation without a CLI session.
2. **As the eval owner**, I want `GET /runs/{id}` to show status, progress (indexed / total), `failure_reason` and, once the run is `COMPLETE`, Recall@1/3/5/10, MRR, mean coverage, latency and time to index, so I can follow a run and read its result.
3. **As the eval owner**, I want `GET /runs/{id}/questions` to show each question's retrieved contexts, coverage and hits per k, so I can see why a question missed.
4. **As the builder of #9, #11 and slice 1d**, I want stable JSON shapes, an OpenAPI document and an app factory with injectable parts, so the compose image, the compare endpoint and the SPA reuse them unchanged.

## Owner decisions (Q&A 2026-12-29)

- **D1 — `failure_reason` is shown as stored.** The text the executor wrote (clipped to 500 characters by `clip_reason`) is returned unchanged. It can hold an internal `host:port` or client-library detail. That is accepted: the API is lab-only and unauthenticated (PRD non-goals), no secret is stored in it today, and the full text helps debugging. This closes the #7 plan item "For #8".
- **D2 — #8 includes the entrypoint.** #8 adds the `analytics serve` CLI command, the `[store]` and `[api]` config tables, the MinIO credential load from the environment, and the `analytics_sha` resolution (A11). After #8 the service runs on the host end to end. #9 only packages it for compose and sets `ANALYTICS_SHA` from the `GIT_SHA` build argument (Decision 11).
- **D3 — Metrics come only from the current scorer version, with a status.** `GET /runs/{id}` returns `metrics_status`:
  - `current`: the run has score rows under the current `scorer_version`. `metrics` holds `summarize(...)` of those rows.
  - `stale`: the run has score rows only under other versions. This happens to an `INCOMPLETE` run after a τ or matcher change, because Decision 8 re-scores only `COMPLETE` runs, and to a `COMPLETE` run whose golden version is gone from disk (#6 D2). `metrics` is null.
  - `none`: the run has no score rows, or its status is not `COMPLETE` or `INCOMPLETE`. `metrics` is null.

  There is never a fallback to an older version (Decision 8). This needs one new store read, `Store.scorer_versions(run_id)`.
- **D4 — `GET /recipes` probes live and in parallel.** Each request probes every configured recipe concurrently with `RecipeClient.probe()` under `[run].index_status_deadline_s` (5 s). There is no cache. A request with a recipe down takes about 5 s. The others are unaffected.

**Agent defaults (approved by the owner 2026-12-29):**

- **A1 — `POST /runs` promotes when nothing is active.** PRD 6.6 says the response is `PREPARING` when nothing is active. `Store.enqueue` always inserts `QUEUED`, so after enqueueing the handler calls `Store.promote_oldest()`, re-reads its run and then calls `executor.wake()`. `one_active_run` makes a promotion by both the API and the executor safe: at most one wins, and the executor resumes an active run before it promotes (#7 `_next_run`). When an older run is still queued, `promote_oldest` takes that one first (FIFO), and the new run is reported `QUEUED`. This widens #7 user story 1 ("`POST /runs` only enqueues and calls `wake()`"). No executor code changes.
- **A2 — Trigger checks, in order, before any write.**
  1. The recipe is configured, else `404 "recipe not configured: <name>"`.
  2. `load_golden` succeeds, else `409 "golden set invalid: <first error>"`.
  3. The drafts file (`evals/golden.drafts.jsonl`) is absent or has no non-blank line, else `409 "golden set invalid: drafts file holds <n> items"`.
  4. `load_manifest` succeeds, else `409 "corpus manifest invalid: <first error>"`.

  Only then does it enqueue (Decision 17). The identity is `endpoint` from config, the golden version and `corpus_hash` from the loaded files, `k = [run].k`, and the `analytics_sha` resolved at start.
- **A3 — Idempotent trigger.** A trigger for a recipe that already has a queued run returns that run with `202` and `"created": false`. A new run returns `202` and `"created": true`.
- **A4 — Cancel.** `CancelResult.REMOVED` → `200 {"id": n, "cancelled": true}`. `NOT_QUEUED` → `409 "run <n> is <STATUS>; only QUEUED runs can be cancelled"`, with the status read after the cancel. `NOT_FOUND` → `404 "run <n> not found"`. A second cancel of the same run gets `404` (Decision 22).
- **A5 — Queue position.** A queue position is computed only for a `QUEUED` run, as its 1-based index in `Store.queued_runs()`. For any other status it is null. It is never stored.
- **A6 — Error body.** All errors use FastAPI's `{"detail": "<message>"}`. Validation errors keep FastAPI's `422` list form. An unknown or non-positive run id is `404`. A non-integer run id is `422`.
- **A7 — JSON conventions.** Keys are `snake_case`. Timestamps are ISO 8601 UTC with a `Z` suffix, in the store's `TS_FORMAT` (`2026-12-29T10:00:00.123456Z`). Per-k maps use string keys (`"1"`, `"3"`, `"5"`, `"10"`). The PRD's path parameters (`/runs/{id}`) are kept as written. The global "no path parameters" rule applies to the Kotlin/Micronaut stack, and center proxies these paths as is (slice 1d).
- **A8 — `GET /runs` carries no metrics.** It returns the run view without `metrics`, newest first, with no pagination (Decision 22). An unknown recipe filter returns `200` with an empty list. Metrics are read with `GET /runs/{id}`.
- **A9 — Per-question view.** `GET /runs/{id}/questions` has one entry per stored record. The order is golden order when the on-disk golden version equals the run's, else `question_id` order. `question` and `type` come from the on-disk golden set only when the versions match, else they are null, and `golden_available` is false. `scores` (hit and coverage per k, `first_hit_rank`, `rr`) is filled only when `metrics_status` is `current` and the question has a row. A `QUEUED` run returns an empty list.
- **A10 — Unreadable stored scores.** `ScoreDataError` from `summarize` or from parsing a row → `500 "stored scores unreadable for run <n>: <message>"`, logged at ERROR. Nothing tries to repair the data.
- **A11 — `analytics_sha`.** Resolved once at start. It is the env `ANALYTICS_SHA` if set and non-empty. Otherwise it is `git rev-parse --short HEAD` run in the repo that holds the analytics package, with `-dirty` appended when `git status --porcelain` is non-empty (Decision 11). When git is missing or fails, it is `"unknown"` and a WARNING is logged. The service never refuses to start over it.
- **A12 — Config.** `[store] path`: a string, resolved against the folder of `analytics.toml`. The shipped value is `"data/analytics.db"`, and `services/analytics/data/` goes in `.gitignore`. `[api] host` defaults to `"127.0.0.1"`, `[api] port` to `8090` (center has `8080`), and `[api] shutdown_timeout_s` to `10`. The tables are required in every `analytics.toml`, like #2 A1.
- **A13 — Start and stop.** `analytics serve [--config PATH]`:
  1. `load_config`. Any `SetupError` → stderr, exit 2.
  2. `load_minio_credentials(os.environ)`. A `SetupError` → exit 2.
  3. Resolve `analytics_sha` and run `Store.migrate()`. `SchemaTooNew` → exit 2.

  Then uvicorn runs with one worker and no reload (S19: one writer process). The FastAPI lifespan does the rest:
  - **Startup:** re-score, then start the executor, then open the probe clients. Re-scoring is `rescore_complete_runs(store, load_golden(...), tau)`. When the golden file fails to load, re-scoring is skipped with a WARNING, because no stored run could match it anyway. Uvicorn finishes the lifespan startup before it accepts connections (Decision 20).
  - **Shutdown:** `executor.stop(shutdown_timeout_s)`. When it returns False, a WARNING is logged; the run resumes on the next start. Then the probe clients are closed.
- **A14 — The probe uses its own clients.** `GET /recipes` uses long-lived `RecipeClient`s built at startup from `clients_from_config(config)`. They are separate from the executor's per-run clients. gRPC channels are thread-safe, and FastAPI runs sync handlers in its thread pool.

## Requirements

### Must have

- `src/analytics/api/` (module layout is the plan's call) with `create_app(deps)`. `deps` holds the store, config, eval paths, an executor with `start`, `wake` and `stop`, a recipe prober factory, `analytics_sha` and a clock-free view builder. Tests inject fakes for each.
- Endpoints:
  - `POST /runs`: A1–A3.
  - `POST /runs/{id}/cancel`: A4.
  - `GET /recipes`: D4, A14.
  - `GET /runs?recipe=`: A8.
  - `GET /runs/{id}`: D1, D3, A5.
  - `GET /runs/{id}/questions`: A9.
- `analytics serve` CLI command and lifespan (A13). New `[store]` and `[api]` config (A12), `analytics_sha` resolution (A11).
- `Store.scorer_versions(run_id) -> set[str]` (D3). Additive, no migration.
- Runtime dependencies `fastapi` and `uvicorn`. `httpx` goes in the `dev` group for `TestClient`. The floors are set in the plan.
- README section: how to run `analytics serve` on the host against the compose stack, the endpoint list, and a `curl` walk-through of the slice 1b acceptance.

### Nice to have

- `GET /healthz` returning `200 {"status": "ok"}` once the lifespan startup is done, for #9's compose health check.

### Out of scope

- `GET /compare` (#11).
- Compose service, image and `GIT_SHA` build argument (#9). Recipe B config (#10).
- Center `/eval/*` proxy and the SPA (slice 1d).
- Auth, pagination, `CANCELLED` status, cancelling an active run, a re-score API (v2 list in the epic).
- Changing what the executor writes into `failure_reason` (D1 shows it as stored).

## Data Model

No migration. One new read on `Store`:

```python
def scorer_versions(self, run_id: int) -> set[str]:
    """Distinct scorer_version values with score rows for run_id (D3)."""
```

New config tables (`analytics.toml`):

```toml
[store]
path = "data/analytics.db"   # resolved against this file's folder

[api]
host = "127.0.0.1"
port = 8090
shutdown_timeout_s = 10      # executor.stop() bound; a run left active resumes on the next start
```

## API Changes

All responses are JSON. Errors are `{"detail": "..."}` (A6).

### Run view (used by `POST /runs`, `GET /runs`, `GET /runs/{id}`)

```json
{
  "id": 7,
  "recipe": "A",
  "status": "QUEUED",
  "queue_position": 1,
  "endpoint": "localhost:50051",
  "fingerprint": null,
  "golden_version": "3f9c…",
  "corpus_hash": "ab12…",
  "analytics_sha": "6b2f313-dirty",
  "k": 10,
  "failure_reason": null,
  "progress": null,
  "created_at": "2026-12-29T10:00:00.123456Z",
  "preparing_started_at": null,
  "first_xadd_at": null,
  "all_indexed_at": null,
  "finished_at": null
}
```

- `progress` is `{"indexed": 3, "total": 4}` once PREPARING has written it, else null.
- `fingerprint` is null until PREPARING records it. It is always null while `QUEUED`.

`GET /runs/{id}` adds three fields:

```json
{
  "scorer_version": "s1-m1-tau0.8",
  "metrics_status": "current",
  "metrics": {
    "scored": 21, "errored": 0, "timeouts": 0, "excluded": 4,
    "recall_at": {"1": 0.476, "3": 0.762, "5": 0.857, "10": 0.905},
    "mrr": 0.617,
    "mean_coverage_at": {"1": 0.61, "3": 0.80, "5": 0.86, "10": 0.90},
    "latency_p50_ms": 412.3, "latency_p95_ms": 980.1,
    "time_to_index_s": 252.9
  }
}
```

`metrics` maps `RunMetrics` one to one (`recall` → `recall_at`, `mean_coverage` → `mean_coverage_at`). Values that `summarize` returns as None stay null.

### `POST /runs`

Request `{"recipe": "A"}`. The body is required, and `recipe` is a non-empty string (else `422`).

| Case | Response |
|---|---|
| Nothing active, nothing queued | `202` run view, `"status": "PREPARING"`, `"created": true` |
| A run is active | `202`, `"status": "QUEUED"`, `"queue_position": n`, `"created": true` |
| Recipe already has a queued run | `202` with that run, `"created": false` |
| Recipe not in config | `404 "recipe not configured: A"` |
| Golden invalid, drafts present, manifest invalid | `409` (A2), no row |

### `POST /runs/{id}/cancel`

`200 {"id": 7, "cancelled": true}` | `409 "run 7 is PREPARING; only QUEUED runs can be cancelled"` | `404 "run 7 not found"`.

### `GET /recipes`

```json
{
  "recipes": [
    {"name": "A", "configured": true, "endpoint": "localhost:50051",
     "reachable": true, "fingerprint": "9d1e…", "probe_error": null,
     "latest_complete_run": {"id": 5, "finished_at": "…Z", "fingerprint": "9d1e…"}},
    {"name": "old-B", "configured": false, "endpoint": null,
     "reachable": null, "fingerprint": null, "probe_error": null,
     "latest_complete_run": {"id": 2, "finished_at": "…Z", "fingerprint": "77aa…"}}
  ]
}
```

- Configured recipes come first, in config order, followed by recipes that appear only in run history, sorted by name.
- An unreachable recipe has `reachable: false`, `fingerprint: null` and `probe_error` set to `str(RecipeError)`.
- `latest_complete_run` is null when the recipe has no `COMPLETE` run.

### `GET /runs?recipe=A`

`200 {"runs": [<run view>, …]}`, newest first (A8).

### `GET /runs/{id}/questions`

```json
{
  "run_id": 7,
  "scorer_version": "s1-m1-tau0.8",
  "metrics_status": "current",
  "golden_available": true,
  "questions": [
    {"id": "q-0001", "question": "…", "type": "single_fact",
     "latency_ms": 401.2, "error": null,
     "contexts": [{"rank": 1, "text": "…", "doc_hash": "ab12…", "score": 0.71}],
     "scores": {"hit": {"1": 1, "3": 1, "5": 1, "10": 1},
                "coverage": {"1": 0.93, "3": 0.93, "5": 0.93, "10": 0.93},
                "first_hit_rank": 1, "rr": 1.0}}
  ]
}
```

`contexts` is null for an errored record. `scores` is null for unanswerable or errored questions, and whenever `metrics_status` is not `current`.

## UI Changes

None. The SPA screens are slice 1d. The OpenAPI document at `/openapi.json` is FastAPI's default.

## Edge Cases

1. **Two triggers race (section 10).** Concurrent `POST /runs` for one recipe give one row. Both answer `202` with the same id, one with `created: true` and one with `created: false` (`one_queued_per_recipe`, `Store.enqueue` retry).
2. **Triggers for two recipes race while nothing is active.** Both enqueue. `one_active_run` lets one promotion win, so one answer is `PREPARING` and the other is `QUEUED` with position 1.
3. **Trigger while the executor is idle-polling.** Both the API and the executor may call `promote_oldest`. The loser gets None, and the run is driven once (A1).
4. **Recipe retired (section 10).** The recipe is removed from `analytics.toml` and the service restarted. `POST /runs` for it → `404`. `GET /runs?recipe=`, `GET /runs/{id}` and `/questions` still return its runs. `GET /recipes` lists it with `configured: false`.
5. **Golden invalid, drafts present, or manifest invalid at trigger.** `409`, no row written, no wake.
6. **Drafts file absent.** This will be the case in the compose image. The check passes.
7. **Cancel races a promotion.** The cancel loses: `409` naming the new status, and the run keeps going (#7 A7).
8. **Cancel twice.** The second cancel gets `404`.
9. **A recipe is down during `GET /recipes`.** That recipe shows `reachable: false` with `probe_error`. The others are probed concurrently, so the response takes about one deadline, not one per recipe.
10. **τ changed, then restart.** `COMPLETE` runs are re-scored before serving and show `current`. `INCOMPLETE` runs show `stale` with null metrics (D3).
11. **Golden set edited after a run.** That run's `/questions` has `golden_available: false` and null `question` and `type`. A `COMPLETE` run that could not be re-scored shows `stale`.
12. **Request during startup re-score.** The socket is not bound until the lifespan startup ends, so clients get connection refused, never a half-scored read.
13. **Stored `metrics_json` malformed.** `500` with the run id (A10). The other endpoints and runs are unaffected.
14. **Shutdown mid-run.** `executor.stop(10)` returns. A stage still inside a long `Retrieve` (deadline 75 s) can outlive the bound: a WARNING is logged and the process exits (daemon thread). The next start resumes the run (#7 R4).
15. **git missing or not a repo.** `analytics_sha` is `"unknown"`, with a WARNING (A11).
16. **Missing MinIO credentials or bad config.** `analytics serve` exits 2 with the message before binding the port.

## Testing Criteria

The tests use FastAPI `TestClient` against `create_app` with a real `Store` on a temp file. The executor is a fake that records `start`, `wake` and `stop`. The prober is a fake per recipe, plus the gRPC `FakeRecipe` from `tests/recipe_fake.py` for one wiring test. Golden and manifest files are temp copies via `tests/golden_helpers.py`. Test list approved by the owner 2026-12-29 (Gate T).

### Trigger (A1–A3, Decision 17)
- **T1** Empty store: `POST /runs {"recipe":"A"}` → `202`, `status: PREPARING`, `created: true`, `queue_position: null`, `preparing_started_at` set. The fake executor saw exactly one `wake()`.
- **T2** With an active run: → `202 QUEUED`, `queue_position: 1`. A second recipe's trigger → `QUEUED`, position 2.
- **T3** Same recipe triggered twice while it is queued: same id, `created: false` on the second. The store holds one queued row.
- **T4** Unknown recipe → `404 "recipe not configured: Z"`, no row, no wake.
- **T5** Golden file fails `load_golden` → `409` starting `"golden set invalid: "` followed by the first problem. No row.
- **T6** Drafts file with 2 non-blank lines → `409 "golden set invalid: drafts file holds 2 items"`. A drafts file that is empty, whitespace-only or absent → `202`.
- **T7** Manifest fails `load_manifest` → `409` starting `"corpus manifest invalid: "`.
- **T8** Identity stored on the row: `endpoint` from config, `golden_version` and `corpus_hash` from the temp files, `k` from `[run].k`, and `analytics_sha` from deps.
- **T9** Missing body, a missing `recipe`, or an empty `recipe` → `422`.
- **T10** Concurrent triggers for one recipe from 8 threads: one row, every answer carries the same id, and exactly one has `created: true`.

### Cancel (A4, Decision 22)
- **C1** Queued run → `200 {"id": n, "cancelled": true}`. The row is gone and a later GET → `404`.
- **C2** Active run → `409` naming `PREPARING`. A terminal run → `409` naming its status.
- **C3** Unknown id → `404`. Cancelling the same run twice → the second gets `404`.

### Run reads (A5, A7, A8, D1, D3)
- **G1** `GET /runs/{id}` for a `QUEUED` run: `fingerprint: null`, `queue_position` matches the FIFO index, `metrics_status: none`, `metrics: null`.
- **G2** A run with progress 3/4 shows `progress: {"indexed": 3, "total": 4}`. The timestamps match `^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z$`.
- **G3** A `FAILED` run returns `failure_reason` byte-identical to the stored text, including a `host:port` detail (D1).
- **G4** `GET /runs` is newest first. `?recipe=A` filters. `?recipe=nope` → `200 {"runs": []}`. No item has a `metrics` key.
- **G5** Unknown id → `404`. Id `0` → `404`. Id `abc` → `422`.

### Metrics (D3, A10)
- **M1** A `COMPLETE` run with rows under the current version → `metrics_status: current`. `metrics` equals `summarize(...)` field by field, with keys `recall_at`, `mrr`, `mean_coverage_at`, the latencies and `time_to_index_s`.
- **M2** An `INCOMPLETE` run with rows only under `s1-m1-tau0.7` while τ = 0.8 → `stale`, `metrics: null`.
- **M3** A `COMPLETE` run with no rows at all → `none`. A `SCORING` run with rows → `none` (only `COMPLETE` and `INCOMPLETE` show metrics).
- **M4** A run with zero scored questions under the current version → `current`, with `recall_at`, `mrr` and `mean_coverage_at` null (not 0). *Clarified at plan time (PD6): zero score rows means the current version is not in `scorer_versions`, so through the store this run shows `none`. M4 is checked at the view level: `metrics_view(summarize(run, [], records))` gives the nulls.*
- **M5** Malformed `metrics_json` → `500` with the detail naming the run id. An ERROR log line is captured at ERROR and asserted present.
- **M6** `Store.scorer_versions` returns the distinct versions, and an empty set for a run with no rows.

### Per-question view (A9)
- **P1** A `COMPLETE` run: one entry per record, in golden order. Each has `question`, `type`, parsed `contexts` (rank, text, doc_hash, score) and `scores` with hit and coverage per k as string keys.
- **P2** An errored record: `contexts: null`, `error` set, `scores: null`. An unanswerable item: `contexts` present, `scores: null`.
- **P3** The golden version on disk differs from the run's: `golden_available: false`, `question` and `type` null, `question_id` order.
- **P4** `metrics_status: stale`: every `scores` is null.
- **P5** A `QUEUED` run → `200` with an empty `questions` list. Unknown id → `404`.

### Recipes (D4, A14, S20)
- **R1** Two configured recipes, both reachable: config order, `reachable: true`, `fingerprint` from the probe, `latest_complete_run` from the store.
- **R2** One prober raises `RecipeUnreachable`: `reachable: false`, `fingerprint: null`, `probe_error` = `str(error)`. The other is still `true`.
- **R3** Two probers that each block for 1 s: the response arrives in under 1.8 s (concurrent).
- **R4** A recipe only in run history: listed after the configured ones, `configured: false`, `endpoint`, `reachable` and `fingerprint` null, `latest_complete_run` set if it has one. **"Recipe retired":** its `GET /runs/{id}` and `/questions` still answer `200`.
- **R5** Wiring: a real `RecipeClient` against the in-process gRPC `FakeRecipe` returns its fingerprint.

### Startup, config, entrypoint (A11–A13)
- **S1** Lifespan order with fakes: re-score is called before `executor.start()`, and both happen before the first request is served (TestClient context). On exit, `executor.stop(shutdown_timeout_s)` is called and the probe clients are closed.
- **S2** A golden file that fails to load at startup: re-score skipped, WARNING captured and asserted, executor still started, requests served.
- **S3** A `COMPLETE` run missing current-version rows before startup has them after startup, before the first `GET` (Decision 20).
- **S4** `executor.stop` returning False logs a WARNING.
- **S5** `analytics serve` with a missing `ANALYTICS_MINIO_*` variable, a config error, or `SchemaTooNew` → exit 2 with the message, and uvicorn is never called (`uvicorn.run` patched).
- **S6** `analytics serve` passes `host`, `port`, `workers=1` and no reload to `uvicorn.run` (patched).
- **F1** Config: `[store]` and `[api]` are required. `path` is resolved against the toml's folder. `port` must be 1–65535, `shutdown_timeout_s` ≥ 1, and unknown keys are rejected, with all problems reported at once. `tests/conftest.py`'s direct `Config(...)` is updated.
- **X1** `analytics_sha`: env `ANALYTICS_SHA` wins. A clean git tree gives the short sha, a dirty one gives `<sha>-dirty`. A missing git binary or a non-repo gives `"unknown"` plus a WARNING. git is faked through an injected runner, never the real binary.

### Live (manual, not in CI)
- **L1** On the host against the running compose stack: `analytics serve`, `POST /runs {"recipe":"A"}` → `PREPARING`. A second trigger for A → `created: false`. The run reaches `COMPLETE`, and `GET /runs/{id}` shows `metrics_status: current` with Hit@5 matching the #0 spike (18/21). This is a pre-check for #9's acceptance, done if the owner wants it before #9.

## Dependencies

- **Code:** #1 store (`enqueue`, `promote_oldest`, `cancel`, reads, new `scorer_versions`), #2 config and `RecipeClient.probe` / `clients_from_config`, #6 `summarize`, `scorer_version`, `rescore_complete_runs`, `ScoreDataError`, #7 `RunExecutor`, `ProductionStages`, `EvalPaths`, golden loader (`load_golden`, paths `DRAFTS_NAME`), manifest loader (`load_manifest`, `corpus_hash`).
- **New packages:** `fastapi`, `uvicorn` (runtime), `httpx` (dev, for `TestClient`).
- **Consumers:** #9 (compose image runs `analytics serve`, sets `ANALYTICS_SHA`, may use `/healthz`), #11 (adds `GET /compare` to the same app, reuses the run view and `summarize`), slice 1d (center `/eval/*` proxy, SPA via OpenAPI).
- **Branch:** `feature/eval-api` from `rag_eval`, worktree `.worktrees/eval-api` (plan's call).
