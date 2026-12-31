# Analytics service architecture

Branch `rag_eval`, state of 2026-12-31. This document describes what the code in `services/analytics/` does. Where a spec or the PRD (`docs/rag-eval-prd.md`, rev 3.1) disagrees with the code, the code wins and the difference is listed in section 11. All `path:line` references are relative to `services/analytics/src/analytics/` unless they start with `tests/`.

Diagrams (rendered with `d2 --layout=elk`; the `.d2` source sits next to each SVG):

| Diagram | Source |
|---|---|
| Components | [analytics-components.d2](diagrams/analytics-components.d2) |
| Store schema | [analytics-erd.d2](diagrams/analytics-erd.d2) |
| Run states | [analytics-run-states.d2](diagrams/analytics-run-states.d2) |
| Run sequence | [analytics-run-sequence.d2](diagrams/analytics-run-sequence.d2) |
| Scoring and compare | [analytics-scoring.d2](diagrams/analytics-scoring.d2) |

![Analytics components](diagrams/analytics-components.svg)

---

## 1. Purpose

The analytics service measures retrieval quality of RAG "recipes" (a recipe is one `rag-consumer` + `rag-server` pair with its own chunking and embedding config) against a frozen golden question set, and compares two recipes with an exact significance test. It is the eval half of the RAG POC (PRD S12, S16, S23).

What it does, in order:

1. Accepts a trigger (`POST /runs`) and records a run identity (recipe, golden version, corpus hash, `k`, code sha).
2. Puts the eval corpus into the recipe's index itself: MinIO put, Redis `XADD` with `namespace=eval`, then polls the recipe's `IndexStatus` RPC (center never sees eval documents).
3. Asks every golden question through the recipe's `Retrieve` RPC (no LLM) and stores the raw hits.
4. Scores the stored hits offline with a deterministic 3-gram coverage matcher and threshold τ.
5. Serves run history, per-question detail and a two-run comparison (flips + exact McNemar on Hit@5) over HTTP. Center proxies it at `/eval/*`; the web SPA reads it through center.

The package also ships offline golden-set tools (`analytics corpus ...`, `analytics golden lint|show`) that share the matcher, golden and manifest code with the service but are not used by `analytics serve`.

Out of scope here: center's `/eval/*` proxy, the SPA, the recipe-side `IndexStatus`/`Retrieve` implementation (see `.planning/specs/eval-proxy.md`, `eval-ui-*.md`, `retrieve-index-status.md`).

---

## 2. Module map

Entry points: `python -m analytics` (`__main__.py`), console script `analytics` -> `cli.main` (`cli.py:128`). Sub-commands: `corpus manifest|verify|text`, `golden lint|show`, `serve` (`cli.py:35-116`).

### 2.1 Service runtime

| Module | Responsibility | Key symbols |
|---|---|---|
| `api/serve.py` | `analytics serve`: everything that can refuse to start runs before uvicorn binds (config, MinIO credentials from env, eval paths, sha, `Store.migrate()`); then builds `RunExecutor` + `ApiDeps` and runs uvicorn with `workers=1`. Exit 2 on setup error. | `serve` `:33` |
| `api/app.py` | FastAPI app factory, routes (thin), lifespan, error mapping. | `create_app` `:50`, `lifespan` `:56`, `ApiDeps` `:36`, routes `:92-146` |
| `api/service.py` | `EvalService`: all API logic without HTTP; the only layer that composes store, golden, manifest, summarize and compare. | `EvalService` `:108`, `trigger` `:125`, `cancel` `:155`, `list_runs` `:178`, `run_detail` `:191`, `questions` `:199`, `recipes` `:242`, `compare` `:285`, `rescore_on_start` `:441` |
| `api/views.py` | Pure JSON builders (snake_case, `Z` timestamps, string per-k keys). | `run_view` `:40`, `run_list_view` `:67`, `metrics_view` `:81`, `question_entry` `:116`, `recipe_entry` `:172` |
| `api/sanitise.py` | Replaces a recipe's internal address with its name in text returned to the UI (`failure_reason`, `probe_error`, question `error`, error `detail`). | `sanitise` `:73`, `sanitise_all` `:84` |
| `api/sha.py` | `analytics_sha` from env `ANALYTICS_SHA`, else `git rev-parse --short HEAD` (+`-dirty`), else `unknown`. | `resolve_analytics_sha` `:32` |
| `api/errors.py` | `NotFound` (404), `Conflict` (409), `StoredDataUnreadable` (500). | `:4-19` |
| `executor.py` | `RunExecutor`: one daemon worker thread; resumes the active run or promotes the oldest QUEUED run, drives it stage by stage, applies every status edge. Defines failure-reason builders for golden/corpus/recipe/analytics errors and the INCOMPLETE reason. | `RunExecutor` `:223`, `_work` `:272`, `run_once` `:284`, `_next_run` `:303`, `_drive` `:316`, `_step` `:336`, `_end_on` `:365`, `_checked_golden` `:381`, `_checked_manifest` `:394`, `_publish` `:432`, `_fail` `:452`, `ProductionStages` `:152`, reasons `:59-84` |
| `readiness.py` | PREPARING stage: poll `IndexStatus`, send documents through the ingest driver, retry/stall resends, fingerprint pin, timeout. Returns `Ready`/`Failed`/`Stopped`/`Abandoned`. | `ReadinessLoop` `:138`, `prepare` `:153`, `_step` `:179`, `_initial_send` `:222`, `_retry_failures` `:239`, `_resend_stalled` `:250`, `_send` `:271`, `_poll` `:289`, reasons `:83-110` |
| `ingest_driver.py` | Put one corpus doc into a recipe's eval index: read + re-hash file, MinIO put at `aa/bb/<hash>`, then `XADD` one `IngestionRequest` (`namespace=eval`). Stateless. | `IngestDriver` `:117`, `publish` `:166`, `_read` `:143`, `build_ingest_payload` `:74`, `object_key` `:55`, `build_minio_client` `:193`, `build_redis_client` `:208`, `IngestError` `:98` |
| `collect.py` | COLLECTING stage: fingerprint probe, one `Retrieve` per question lacking an error-free record, one retry pass for unreachable questions. | `Collector` `:97`, `collect` `:110`, `_check_fingerprint` `:170`, `_ask` `:180`, `contexts_json` `:79` |
| `recipe_client.py` | Read-only gRPC client for `RagEngineService` (`IndexStatus`, `Retrieve`), always `NAMESPACE_EVAL`; maps gRPC errors to `RecipeUnreachable` (UNAVAILABLE, DEADLINE_EXCEEDED) or `RecipeCallError`/`RecipeProtocolError`. | `RecipeClient` `:91`, `index_status` `:126`, `retrieve` `:153`, `_call` `:164`, `clients_from_config` `:174` |
| `generated/` | Checked-in protobuf/gRPC stubs (`rag_pb2*.py`), byte-identical to rag-service's (tests/test_generated.py). | |
| `score.py` | SCORING stage and run-level metrics. `Scorer.score` writes per-question metrics; `summarize` computes run metrics on read; `rescore_complete_runs` re-scores on start. | `SCORER_VERSION` `:41`, `KS` `:45`, `scorer_version` `:50`, `parse_chunks` `:72`, `question_metrics` `:106`, `Scorer` `:125`, `summarize` `:201`, `question_scores` `:234`, `rescore_complete_runs` `:304` |
| `matcher.py` | Pure matching logic: normalisation, word 3-grams, coverage, Hit@k, first-hit rank, containment (used by lint). | `N=3` `:9`, `MATCHER_VERSION` `:13`, `normalize` `:22`, `normalize_spans` `:36`, `grams` `:88`, `coverage` `:115`, `best_coverage_at_k` `:148`, `hit_at_k` `:154`, `first_hit_rank` `:159`, `containment` `:181` |
| `spans.py` | `matched_spans(text, evidence_texts)`: character ranges in a chunk that share a 3-gram with evidence (S3 question drawer highlight). | `:13` |
| `compare.py` | Pure: exact McNemar and the `/compare` body (metric pairs, flips per k). | `mcnemar_exact` `:30`, `build_comparison` `:69`, `_flips` `:137`, `PRIMARY_K=5` `:27` |
| `config.py` | Strict `analytics.toml` loader (all problems reported at once, no defaults, credentials rejected in file). | `load_config` `:114`, `load_minio_credentials` `:100`, dataclasses `:11-84` |
| `golden.py` | Golden item schema, strict JSONL parser, `golden_version` (SHA-256 of canonical items sorted by id). | `parse_golden` `:184`, `load_golden` `:258`, `golden_version` `:277` |
| `manifest.py` | Corpus manifest model, loader, canonical JSON, `corpus_hash` (hash of content, not file bytes). | `load_manifest` `:206`, `corpus_hash` `:81`, `canonical_json` `:74` |
| `paths.py` | Locates `evals/corpus`, `corpus-manifest.json`, `golden.jsonl`, `golden.drafts.jsonl`. | `find_eval_root` `:20`, `resolve_corpus_paths` `:29` |
| `errors.py` | `SetupError`, exit codes 0/1/2. | `:1-10` |

### 2.2 Store package (`store/`)

| Module | Responsibility | Key symbols |
|---|---|---|
| `store/repository.py` | `Store`: every state change is one guarded statement or one transaction. Lost races return a value (`False`, `None`, `CancelResult`); programming errors raise. Sync API, one connection per call. | `Store` `:57`; writes `enqueue :67`, `promote_oldest :99`, `cancel :117`, `transition :127`, `record_fingerprint :159`, `set_progress :162`, `mark_first_xadd :180`, `upsert_record :184`, `upsert_scores :217`; reads `get_run :234`, `records :239`, `ok_question_ids :244`, `scores :249`, `scorer_versions :258`, `list_runs :264`, `runs_in_status :270`, `queued_runs :279`, `latest_complete_by_recipe :283`, `recipe_names_in_history :291`, `complete_runs_missing_scores :297` |
| `store/models.py` | `RunStatus`, `ACTIVE`, `TERMINAL`, `FAILURE_STATUSES`, `LEGAL_EDGES`, dataclasses (`Run`, `Record`, `ScoreRow`, `RunIdentity`, `EnqueueResult`), `CancelResult`, fixed-width UTC timestamp format. | `RunStatus :9`, `LEGAL_EDGES :25`, `format_ts :117` |
| `store/migrate.py` | Forward-only runner: each `NNNN_*.sql` in one `BEGIN IMMEDIATE` transaction with its `schema_version` row; refuses a newer DB (`SchemaTooNew`). | `migrate :69`, `load_migrations :34` |
| `store/db.py` | `connect()`: WAL, `busy_timeout` 5 s, autocommit (`isolation_level=None`), `sqlite3.Row`. | `:8` |
| `store/migrations/0001..0003_*.sql` | Schema (section 3). | |

### 2.3 Offline golden tools (not loaded by `serve`)

| Module | Responsibility |
|---|---|
| `corpus.py` | `analytics corpus manifest/verify/text`: build/verify the manifest, print parser-extracted text. |
| `extractor.py` | Boundary to the reference parser (`rag` imported lazily; `golden` dependency group). |
| `readme_table.py` | Parses the corpus README table with columns File, Title, Source URL, Licence. |
| `lint.py` | `analytics golden lint`: schema, membership, containment, chunker round-trip, leakage rules. |
| `roundtrip.py` | Would a recipe's chunker keep each golden passage retrievable (uses the recipe toml files listed in `[lint].recipe_configs`). |
| `show.py` | `analytics golden show ID`: highlight evidence in context. |

---

## 3. Store schema

Engine: **SQLite** (file path from `[store].path`, `/data/analytics.db` in compose, on the `analytics_db` volume). The PRD allowed the spec to choose the engine; there is no Postgres. One process and one uvicorn worker, because SQLite has one writer (`api/serve.py:86`). Timestamps are TEXT `%Y-%m-%dT%H:%M:%S.%fZ`, fixed width so text order equals time order (`store/models.py:6`). No foreign keys and no soft delete (cancel deletes QUEUED rows; QUEUED rows never have records).

![Store schema](diagrams/analytics-erd.svg)

Source: [analytics-erd.d2](diagrams/analytics-erd.d2). Migrations: `store/migrations/0001_create_run.sql`, `0002_create_record.sql`, `0003_create_score.sql`.

### `run` (0001)

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK AUTOINCREMENT | |
| `recipe_name` | TEXT NOT NULL | |
| `endpoint` | TEXT NOT NULL | address at enqueue; the executor uses the *config* endpoint if it differs (warning logged) |
| `golden_version` | TEXT NOT NULL | fixed at enqueue |
| `corpus_hash` | TEXT NOT NULL | fixed at enqueue |
| `analytics_sha` | TEXT NOT NULL | |
| `k` | INTEGER NOT NULL, CHECK `k > 0` | `[run].k` at enqueue |
| `fingerprint` | TEXT | recipe config fingerprint, recorded by PREPARING |
| `status` | TEXT NOT NULL, CHECK in the 7 statuses | |
| `failure_reason` | TEXT | |
| `progress_indexed`, `progress_total` | INTEGER, CHECK `>= 0` | high-water mark of INDEXED docs / manifest size |
| `created_at` | TEXT NOT NULL | |
| `preparing_started_at` | TEXT | set by `promote_oldest`; readiness timeout runs from here |
| `progress_changed_at` | TEXT | set at promote; moves only when `progress_indexed` rises |
| `first_xadd_at` | TEXT | first XADD of the run (`COALESCE`, never moves) |
| `all_indexed_at` | TEXT | set by the transition into COLLECTING |
| `finished_at` | TEXT | set by any transition into a terminal status |

Table CHECKs: `failure_reason IS NOT NULL` iff status in (FAILED, INCOMPLETE); `finished_at IS NOT NULL` iff status in (COMPLETE, INCOMPLETE, FAILED); `preparing_started_at IS NULL` iff status = QUEUED; `progress_indexed <= progress_total` when both set.

Indexes:

| Index | Definition | Purpose |
|---|---|---|
| `one_active_run` | UNIQUE ON `run((1))` WHERE status IN (PREPARING, COLLECTING, SCORING) | at most one active run globally (S19); a second promotion raises `IntegrityError`, which `promote_oldest` turns into `None` |
| `one_queued_per_recipe` | UNIQUE (`recipe_name`) WHERE status = 'QUEUED' | idempotent trigger; the loser of an enqueue race reads the existing queued row |
| `idx_run_recipe_name_status` | (`recipe_name`, `status`) | history and latest-COMPLETE reads |

### `record` (0002)

| Column | Type | Notes |
|---|---|---|
| `run_id` | INTEGER NOT NULL | PK part; logical reference, no FK |
| `question_id` | TEXT NOT NULL | PK part |
| `contexts_json` | TEXT | `[{"rank","text","doc_hash","score"}, ...]`, compact JSON (`collect.py:79`) |
| `latency_ms` | REAL NOT NULL, CHECK `>= 0` | measured with `perf_counter` around the `Retrieve` call; errors too |
| `error` | TEXT | clipped to 500 chars; a recipe error string |
| `created_at`, `updated_at` | TEXT NOT NULL | |

CHECK: exactly one of `contexts_json` and `error` is NULL. Primary key `(run_id, question_id)`.

### `score` (0003)

| Column | Type | Notes |
|---|---|---|
| `run_id` | INTEGER NOT NULL | logical reference |
| `scorer_version` | TEXT NOT NULL | `s{SCORER_VERSION}-m{MATCHER_VERSION}-tau{tau}`, e.g. `s1-m1-tau0.8` |
| `question_id` | TEXT NOT NULL | |
| `metrics_json` | TEXT NOT NULL | `{"coverage":{k:..},"first_hit_rank":int or null,"hit":{k:0 or 1},"rr":float}` |
| `created_at` | TEXT NOT NULL | |

`UNIQUE (run_id, scorer_version, question_id)`. No separate index.

### `schema_version` (created by the runner, not a migration file)

`version INTEGER PRIMARY KEY`, `applied_at TEXT NOT NULL`. `migrate()` creates it with `CREATE TABLE IF NOT EXISTS` (`store/migrate.py:80`).

### Run outbox

There is **no separate outbox table**. As in PRD 6.6, a `run` row with `status = 'QUEUED'` is the outbox entry. FIFO order is `ORDER BY id`; queue position is computed at read time (`api/service.py:171`), never stored. Cancel deletes the row (`store/repository.py:117`).

---

## 4. Run lifecycle state machine

![Run states](diagrams/analytics-run-states.svg)

Source: [analytics-run-states.d2](diagrams/analytics-run-states.d2).

### 4.1 Statuses and edges

`LEGAL_EDGES` (`store/models.py:25`) is the complete set `Store.transition` accepts; anything else raises `IllegalTransition` before any SQL.

| Edge | Applied by | Condition |
|---|---|---|
| (insert) -> QUEUED | `Store.enqueue` via `EvalService.trigger` | all trigger checks passed |
| QUEUED -> PREPARING | `Store.promote_oldest` only (called by the trigger thread and by the executor) | no other run active (`one_active_run`) |
| QUEUED -> (deleted) | `Store.cancel` | status is QUEUED |
| PREPARING -> COLLECTING | executor `_move` | `prepare()` returned `Ready` |
| PREPARING -> FAILED | executor `_fail` | `Failed` outcome, or a pre-stage check failed |
| COLLECTING -> SCORING | executor `_move` | `collect()` returned `Collected` (even with errored questions) |
| COLLECTING -> FAILED | executor `_fail` | `Failed` outcome or a check failed |
| SCORING -> COMPLETE | executor `_publish` | zero errored records among golden items |
| SCORING -> INCOMPLETE | executor `_publish` | one or more errored records; reason `"M/N queries errored"` |
| SCORING -> FAILED | executor `_fail` | golden set invalid/changed, or an unexpected exception. **Not in PRD section 8**; added by epic 3 #7 D2 (`store/models.py:33-35`) so a broken SCORING run cannot hold `one_active_run` forever |

Properties: terminal statuses have no outgoing edge; no active run can be cancelled (409); `transition()` requires a `failure_reason` for FAILED/INCOMPLETE and rejects one otherwise (`ValueError`).

### 4.2 `failure_reason` values

Stored text is clipped to 500 chars (`readiness.py:83`). The API returns it through `sanitise()` so recipe endpoints appear as the recipe name (`api/views.py:57`).

| Reason (format) | Produced by | In status |
|---|---|---|
| `golden set invalid: <first line>` | `executor.py:67`, every `_step` | any active |
| `golden set changed since enqueue: <old> -> <new>` | `executor.py:59` | any active |
| `corpus manifest invalid: <first line>` | `executor.py:71`, PREPARING | PREPARING |
| `corpus changed since enqueue: <old> -> <new>` | `executor.py:63`, PREPARING | PREPARING |
| `recipe not configured: <name>` | `executor.py:75`, first PREPARING/COLLECTING stage | PREPARING, COLLECTING |
| `analytics error: <ExceptionType>: <msg>` | `executor.py:79`, any unexpected exception in a stage | any active |
| `corpus not indexed: N FAILED (<reasons>): <paths>` | non-retryable doc failure, `readiness.py:87` | PREPARING |
| `corpus not indexed: retry cap reached for <path> (attempts N, last <reason>)` | `readiness.py:94` | PREPARING |
| `readiness timeout after M min (I/T indexed)` | `readiness.py:98` (M = ceil(`readiness_timeout_s`/60)) | PREPARING |
| `recipe unreachable: <err>` / `recipe unreachable during PREPARING or COLLECTING: <err>` | `readiness.py:103` | PREPARING, COLLECTING |
| `recipe config changed: fingerprint <old> -> <new>` | `readiness.py:109`, also `collect.py:170` | PREPARING, COLLECTING |
| `recipe <name> call failed: <CODE>: <details>` | any non-unreachable gRPC error in `index_status`/probe | PREPARING, COLLECTING |
| `recipe <name> sent a malformed response: ...` | `RecipeProtocolError` | PREPARING, COLLECTING |
| `ingest of <path> to recipe <name> failed: <corpus file / MinIO put / Redis XADD>: <detail>` | `ingest_driver.py:109` | PREPARING |
| `M/N queries errored` | `executor.py:83` | **INCOMPLETE** (not FAILED) |

Per-question `record.error` strings use the same `RecipeError.__str__` format (`recipe <name> unreachable: DEADLINE_EXCEEDED: ...`); `summarize` counts a timeout by the `": DEADLINE_EXCEEDED:"` substring (`score.py:179`).

### 4.3 Resume

There is no separate resume routine. `RunExecutor._next_run` (`executor.py:303`) takes the single run in `ACTIVE` statuses if there is one, else promotes the oldest QUEUED. `_drive` re-reads the row each iteration and runs the stage for its stored status, so a fresh promotion and a restart share one path. What each stage rebuilds on resume:

| Stage | State survives in | Rebuilt per call |
|---|---|---|
| PREPARING | the recipe (`IndexStatus`: INDEXED/FAILED+attempts/NOT_INDEXED) and run-row timers (`preparing_started_at`, `progress_changed_at`, `first_xadd_at`, `fingerprint`, `progress_*`) | last-sent attempts, last wave time, unreachable streak |
| COLLECTING | `record` rows | unreachable streak, retry-pass list; questions with an error-free record are skipped (`ok_question_ids`) |
| SCORING | `record` rows; score upsert is idempotent | nothing |

On shutdown `executor.stop()` sets the stop event; stages return `Stopped` and the run stays in its status for the next start (`executor.py:260`, `:369`).

### 4.4 One-active-run rule, claim and fencing (as implemented)

There is **no claim token, lease or heartbeat** on a run. Safety comes from three mechanisms:

1. **`one_active_run` partial unique index**: the database refuses a second active row, so a double promotion cannot succeed. The loser of `promote_oldest` gets `None` and its QUEUED row stays queued.
2. **Status-guarded writes ("fencing by status")**: `Store.transition` is `UPDATE ... WHERE id = :id AND status = :expected` and returns `False` when the run moved (`store/repository.py:153-157`). `record_fingerprint`, `set_progress`, `mark_first_xadd` only update rows still PREPARING (`_update_preparing :342`). `upsert_record` is a single `INSERT ... SELECT ... WHERE EXISTS (run COLLECTING)` (`:198-215`). `upsert_scores` checks `status IN ('SCORING','COMPLETE')` inside a `BEGIN IMMEDIATE` transaction (`:217-230`; COMPLETE is allowed for re-score under a new scorer version). A `False` makes the stage return `Abandoned` and the executor stops touching the run.
3. **Single process, single worker, single executor thread** (`serve.py:86`, `executor.py:247`). The executor itself does not guard against a second analytics process on the same DB file; see section 11.

---

## 5. Eval run pipeline

![Run sequence](diagrams/analytics-run-sequence.svg)

Source: [analytics-run-sequence.d2](diagrams/analytics-run-sequence.d2).

### 5.0 Trigger and dispatch

`EvalService.trigger` (`api/service.py:125`) runs every check before any write: recipe configured (404), golden loads and the drafts file is empty (409), manifest loads (409). It then enqueues with identity `(recipe, endpoint, golden_version, corpus_hash(manifest), analytics_sha, k)`. If a QUEUED run for the recipe already exists, that run is returned with `created: false`. When a row was created, the trigger thread itself calls `promote_oldest()` (which may promote an older queued run instead) and `executor.wake()`. The executor worker also calls `promote_oldest` when idle (poll every `dispatch_poll_s`, woken by `wake()`).

Golden version and corpus hash are fixed at enqueue; the executor refuses to run if the files on disk differ (`_checked_golden` at every stage entry, `_checked_manifest` in PREPARING).

### 5.1 Readiness: PREPARING (`readiness.py`, `ingest_driver.py`)

`ReadinessLoop.prepare` loops until an outcome or stop. Each poll (`_step :179`):

1. `IndexStatus(namespace=eval, hashes)` for all manifest doc hashes in batches of 100 (`INDEX_STATUS_MAX`, `:41`). The same fingerprint must come back for every batch. First answer: record the fingerprint (`record_fingerprint`); a later poll or resume with a different fingerprint fails the run.
2. `set_progress(indexed, total)`. All INDEXED -> `Ready`.
3. Any doc `FAILED` with `retryable = false` -> run fails with the non-retryable reason (no further sends).
4. `now - preparing_started_at >= readiness_timeout_s` -> fail with the timeout reason.
5. First poll of this call, and `first_xadd_at` is NULL: **initial send** of every non-INDEXED doc (attempts 0, or `attempts+1` for a retryable FAILED). Then sleep.
6. Otherwise: **retry** each FAILED doc whose recorded `attempts` is not older than the last attempt sent in this call (`attempts + 1`), and **stall resend**: if the window since `max(progress_changed_at, last wave)` is at least `progress_window_s`, resend every NOT_INDEXED doc with `last_sent + 1` (0 + 1 after a restart).
7. A send with `attempts > max_attempts` fails the run (retry cap). `max_attempts = 3` means attempts 0..3, four sends in total (it counts retries after the first send, unlike center's total-sends meaning).

`IngestDriver.publish(document, attempts)` (`ingest_driver.py:166`): resolves the path inside the corpus dir (must not escape), reads the file, **re-hashes the bytes against the manifest `doc_hash`** (refuses on mismatch), `put_object` to `<ingestion_bucket>/aa/bb/<hash>`, **then** `XADD` to the recipe stream with fields `event_type=IngestionRequest` and `payload=<JSON>` (`id` uuid4, `hash`, `filename`, `bucket_path`, `size`, `attempts`, `created_at`, `schema_version=1`, `namespace="eval"`), `MAXLEN ~ stream_max_len`. Neither client retries: MinIO uses `urllib3` `retries=False`, Redis `Retry(NoBackoff(), 0)`; both bounded by `io_deadline_s`. Any MinIO, Redis or file failure becomes an `IngestError` and fails the run.

On the recipe side (`rag-consumer`) the event is consumed, indexed into the eval-namespace collection, and success or failure is recorded so `IndexStatus` can report it (PRD S24; not analyzed here).

### 5.2 Collect: COLLECTING (`collect.py`)

`Collector.collect` (`:110`) requires COLLECTING status, a recorded fingerprint and unique golden ids. Then:

1. `probe()` (an `IndexStatus` with no hashes) must return the recorded fingerprint, else `Failed("recipe config changed ...")`; unreachable fails at once.
2. For each golden item (sorted by id) without an error-free record: `Retrieve(question, k=run.k, namespace=eval, min_score=0.0)` with `retrieve_deadline_s`. The result is one `upsert_record` (contexts JSON, or a clipped error string, plus latency). A `False` from the upsert means the run moved on: `Abandoned`.
3. A `RecipeUnreachable` increments a streak (reset by any other outcome) and queues the question for the retry pass; `unreachable_streak` (3) in a row fails the run. Other recipe errors (`RecipeCallError`) are recorded as that question's error and not retried.
4. After the main pass, each unreachable question is asked once more.
5. Returns `Collected(total, errored)`; the executor always advances to SCORING.

`RecipeClient.retrieve` rejects a response with more than `k` hits or ranks not equal to `1..n` as a protocol error.

### 5.3 Score: SCORING (`score.py`, `matcher.py`)

![Scoring and compare](diagrams/analytics-scoring.svg)

Source: [analytics-scoring.d2](diagrams/analytics-scoring.d2).

`Scorer.score(run, items)` (`score.py:131`) first checks inputs (run SCORING or COMPLETE, items non-empty, golden version equals the run's, at least one answerable item). For each golden item, sorted by id:

- Unanswerable item: no score row (counted as `errored` if its record errored, else `excluded`).
- Answerable with no record: `ValueError` (becomes `analytics error` and FAILED).
- Record with `error`: no score row.
- Otherwise rows are built as below and **all rows are written in one transaction** (`upsert_scores`, ON CONFLICT updates `metrics_json`).

Metrics per question (`question_metrics :106`):

- Evidence passages: `prepare_passage(evidence.text)`; at least `N = 3` tokens.
- Chunks: `parse_chunks` requires ranks exactly `1..n`; `prepare_chunk` forms word 3-grams per chunk (never across chunk boundaries).
- `coverage(passage, chunks[:k])`: fraction of the passage's normalised tokens that lie inside at least one passage 3-gram also present in the union of the top-k chunks' 3-grams. Normalisation: NFKC, casefold, drop soft hyphens, rejoin line-break hyphens, `\w+` tokens, stopwords kept (`matcher.py:22`).
- `coverage[k]` = best coverage over the item's evidence passages (any one passage counts, E2).
- `hit[k]` = 1 if `coverage[k] >= tau` (`tau` from `[matcher].tau`, 0.8).
- `first_hit_rank` = smallest `k` over **all stored chunks** at which Hit@k holds, else null; `rr = 1/rank` or 0.
- `k` values: `KS = (1, 3, 5, 10)` restricted to `k <= run.k` (`score.py:54`).

Run metrics are **computed on read** by `summarize` (`:201`), never stored: `recall_at[k]` (mean of `hit`), `mrr`, `mean_coverage_at[k]`, `latency_p50_ms`/`p95_ms` (inclusive quantiles over error-free records), `scored`, `errored`, `timeouts`, `excluded`, `time_to_index_s = all_indexed_at - first_xadd_at` (null if the run sent nothing). Retrieval metrics are null, never 0, when nothing was scored.

Scorer version = `s<SCORER_VERSION>-m<MATCHER_VERSION>-tau<tau>`. Editing the scorer, the matcher or τ changes it; the API only shows metrics under the **current** version (`metrics_status`: `current`, `stale`, `none`). On every start, before the API serves, `rescore_on_start` re-scores every COMPLETE run that lacks rows under the current version, using stored records only, and skips runs whose golden version is not the one on disk (`score.py:304`, `api/service.py:441`).

### 5.4 Publish

`RunExecutor._publish` (`executor.py:432`): counts golden-item records with an error, read from the store (so a resumed SCORING run decides the same way). Zero -> COMPLETE; otherwise INCOMPLETE with `"M/N queries errored"`. Only COMPLETE runs can be compared or appear as a recipe's latest result.

### 5.5 Compare: exact McNemar (`compare.py`, `api/service.py:285`)

`EvalService.compare(a, b)` refuses with 409 unless both runs are COMPLETE, share `golden_version`, `corpus_hash` and `k` (all differences listed in one message), and both have score rows under the current scorer version (no fallback to older versions). It loads both sides and calls `build_comparison`:

- both runs must have the same scored question ids (else `QuestionSetMismatch`, surfaced as 500 `stored scores unreadable`);
- per k: `a_only` (hit by A, missed by B) and `b_only` lists with `first_hit_rank` on each side; question text only when the on-disk golden set is the runs' version (else `question: null`);
- `mcnemar` only for `k = 5` (`PRIMARY_K`): `b = a_only_count`, `c = b_only_count`, `n = b + c`, `p = min(1, 2 * sum_{i<=min(b,c)} C(n,i) / 2^n)`, `p = 1.0` when `n = 0`, integer arithmetic (`compare.py:30`). Equal to `scipy.stats.binomtest(b, n, 0.5).pvalue`, checked in a test-only table. `mcnemar` is null with `mcnemar_absent_reason` when `run.k < 5`;
- metric pairs `{a, b, delta = b - a}` (delta null when either side is null);
- `same_fingerprint` is informational only; a differing fingerprint is expected when comparing two recipes.

---

## 6. HTTP API

Served by uvicorn (`api/app.py`), all handlers are plain `def` (FastAPI thread pool; the store blocks). JSON keys are snake_case; timestamps are UTC with `Z`; per-k maps use string keys (`"1"`, `"3"`, `"5"`, `"10"`). No authentication: the process binds loopback on the host loop and the container interface in compose, published on loopback only; center proxies it. OpenAPI document: `/openapi.json` (FastAPI default).

Errors: `ApiError` subclasses return `{"detail": "<message>"}` with 404 / 409 / 500; the message passes through `sanitise_all` so no configured recipe address leaks (`app.py:82-90`). FastAPI itself returns 422 for a malformed body or non-integer path/query parameter.

| Method and path | Request | Success | Errors |
|---|---|---|---|
| `GET /healthz` | none | `200 {"status":"ok"}` | none |
| `POST /runs` | body `{"recipe": "<name>"}` (min length 1) | `202` run view + `"created": bool` (see below) | 404 recipe not configured; 409 golden set invalid or drafts file non-empty; 409 corpus manifest invalid; 422 bad body |
| `POST /runs/{run_id}/cancel` | path int | `200 {"id": <id>, "cancelled": true}` | 404 unknown (or id outside 1..2^63-1); 409 `run N is <STATUS>; only QUEUED runs can be cancelled` |
| `GET /recipes` | none | `{"current_golden_version": str or null, "recipes": [recipe entry]}` | 500 unreadable stored scores |
| `GET /runs` | optional `?recipe=` | `{"runs": [run list item]}` newest first | 500 unreadable stored scores |
| `GET /runs/{run_id}` | path int | run view + `scorer_version`, `metrics_status`, `metrics` | 404; 500 |
| `GET /runs/{run_id}/questions` | path int | `{run_id, scorer_version, metrics_status, golden_available, questions:[...]}` | 404; 500 |
| `GET /compare?a=&b=` | `a`, `b` run ids (required ints) | comparison body (section 5.5) | 404; 409 (not COMPLETE / not comparable / no current scores); 500 |

**Run view** (`views.py:40`): `id`, `recipe`, `status`, `queue_position` (1-based, QUEUED only), `endpoint`, `fingerprint`, `golden_version`, `corpus_hash`, `analytics_sha`, `k`, `failure_reason` (sanitised), `progress` (`{indexed,total}` or null), `created_at`, `preparing_started_at`, `first_xadd_at`, `all_indexed_at`, `finished_at`.

**`POST /runs`**: run view + `created`. `status` is PREPARING when nothing was active and this run was promoted, else QUEUED with `queue_position`. When the recipe already had a QUEUED run, that run comes back with `created: false`.

**Run list item** (`GET /runs`): run view + `headline_metrics` = `{"recall_at": {"5": x}, "mrr": y}` for COMPLETE runs with current scores, else null.

**`GET /runs/{id}` metrics** (`metrics_view :81`): `scored`, `errored`, `timeouts`, `excluded`, `recall_at{k}`, `mrr`, `mean_coverage_at{k}`, `latency_p50_ms`, `latency_p95_ms`, `time_to_index_s`. `metrics` is null unless `metrics_status` is `current`; INCOMPLETE runs also carry metrics.

**Question entry** (`question_entry :116`): `id`, `question`, `type` (null when the golden set on disk is not the run's version), `latency_ms`, `error` (sanitised), `excluded` (true for an unanswerable item with a record; null unless scores are current), `contexts` (each stored context plus `title` from the manifest and `matched_spans` against the item's evidence, null when no evidence or version mismatch), `scores` (the stored `metrics_json` object or null). One entry per stored record, in golden file order when available.

**Recipe entry** (`views.py:172`): `name`, `configured`, `endpoint`, `reachable`, `fingerprint`, `probe_error` (sanitised), `active_run` (`{id,status,queue_position}`: the recipe's active run, else its queued one), `latest_complete_run` (`id`, `finished_at`, `fingerprint`, `golden_version`, `corpus_hash`, `k`, `metrics_status`, `metrics`). Configured recipes are probed concurrently with `IndexStatus([])`; recipes that exist only in history appear after them, `configured: false`, no probe (results outlive recipes, S20).

Lifespan (`app.py:56`): `rescore()` -> `executor.start()` -> open probe clients; on shutdown `executor.stop(shutdown_timeout_s)` (warns if still busy) and close probers.

---

## 7. Configuration

Loader: `config.py:114`. Every key is required, unknown keys and tables are errors, all problems are reported at once, nothing falls back to a default. Credentials in the file are rejected. Shipped files: `services/analytics/analytics.toml` (host dev loop) and `deploy/analytics.compose.toml` (compose; `tests/test_compose_config.py` fails if they drift outside the masked service-name, store and bind keys).

| Table.key | Host / compose value | Meaning |
|---|---|---|
| `matcher.tau` | 0.8 | Hit threshold, in (0, 1]; part of the scorer version |
| `lint.*` | see file | golden lint limits; required by the loader, unused by `serve` |
| `run.k` | 10 | Retrieve `k`; recorded per run; metrics reported for k in {1,3,5,10} with k <= this |
| `run.max_attempts` | 3 | ingest retries after the first send (attempts 0..3) |
| `run.progress_window_s` | 300 | no rise in INDEXED count for this long -> resend NOT_INDEXED docs |
| `run.readiness_timeout_s` | 480 | PREPARING fails after this long from `preparing_started_at`; must exceed the window |
| `run.unreachable_streak` | 3 | consecutive unreachable polls/Retrieves that fail a run |
| `run.index_status_deadline_s` | 5 | gRPC deadline for `IndexStatus` |
| `run.retrieve_deadline_s` | 75 | gRPC deadline for `Retrieve` (above the recipe's own 60 s Ollama call timeout) |
| `run.io_deadline_s` | 30 | MinIO and Redis connect/read bound, no client retries |
| `run.readiness_poll_s` | 5 | `IndexStatus` poll interval; must be below the progress window |
| `run.dispatch_poll_s` | 5 | executor queue poll; `wake()` on trigger shortens it |
| `minio.endpoint` / `secure` / `ingestion_bucket` | `host:port`, false, `ingestion-bucket` | `host:port` as seen by analytics, never the browser URL |
| `redis.host` / `port` | per environment | ingest stream producer |
| `[[recipes]]` `name`, `endpoint`, `stream`, `stream_max_len` | recipes A and B | unique names, endpoints and streams (checked); `endpoint` is gRPC `host:port` |
| `store.path` | `data/analytics.db` / `/data/analytics.db` | SQLite file, resolved against the toml folder |
| `api.host` / `port` / `shutdown_timeout_s` | loopback or `0.0.0.0` (in-container) / 8090 / 10 | |

Environment: `ANALYTICS_MINIO_ACCESS_KEY`, `ANALYTICS_MINIO_SECRET_KEY` (required by `serve`; `MinioCredentials.__repr__` masks the secret), `ANALYTICS_SHA` (optional; else git). Values are not documented here.

---

## 8. Crash windows and failure handling

Where a process can die or a dependency can fail, and what repairs it. "Test" names the main covering test file; some rows come from reading the code rather than a spec row and are marked *(code-derived)*.

| Where it dies or breaks | State left | What repairs it |
|---|---|---|
| After `enqueue`, before `promote_oldest`/`wake` | QUEUED row | Executor poll (`dispatch_poll_s`) promotes it |
| Two triggers race for one recipe | one INSERT hits `one_queued_per_recipe` | loser reads and returns the existing queued run (`created: false`); enqueue retries up to 3 times (`repository.py:45`) |
| Two promotions race | `one_active_run` violation | `promote_oldest` returns `None`; the row stays QUEUED |
| Cancel races a promotion | `DELETE ... WHERE status='QUEUED'` matches 0 rows | `409` (now PREPARING) or `404` |
| Analytics dies after MinIO put, before XADD | object in bucket, no event | next send puts the same key with the same bytes and XADDs (the recipe reports NOT_INDEXED meanwhile) |
| Analytics dies after XADD, before readiness progress | event in stream | resume polls `IndexStatus`; the state is in the recipe. A duplicate XADD is absorbed by the recipe registry |
| Analytics dies part-way through the initial wave of sends *(code-derived)* | `first_xadd_at` set after the first send; some docs never sent | resume skips the initial wave (`first_xadd_at` is set); unsent docs are caught by the stall resend after `progress_window_s`, counted as attempt 1 |
| Retryable FAILED in PREPARING | recipe holds attempts/reason | re-XADD with `attempts+1`; run FAILED at the cap |
| Non-retryable FAILED | recipe failure record | run FAILED `corpus not indexed: ...`, no queries sent |
| Recipe consumer dead, server up | `IndexStatus` answers, nothing progresses | stall resends, then `readiness timeout`, run FAILED |
| Recipe unreachable at the first poll / `unreachable_streak` polls in a row | none | run FAILED `recipe unreachable...` |
| MinIO or Redis refuses or hangs | none | `IngestError` fails the run at once (decision D1, accepted: a blip kills the run) |
| Corpus file edited after enqueue | manifest/hash mismatch | `corpus changed since enqueue` (executor) or `corpus file changed` (driver re-hash); run FAILED |
| Golden file edited after enqueue | version mismatch | `golden set changed since enqueue`; run FAILED at the next stage entry |
| Recipe fingerprint changes mid-run | row has old fingerprint | PREPARING poll or COLLECTING probe fails the run `recipe config changed` |
| Analytics dies during COLLECTING | some records written | resume skips error-free records, re-asks the rest |
| Recipe down during COLLECTING | error records | one retry pass for unreachable questions; 3 unreachable in a row fails the run; otherwise INCOMPLETE `M/N queries errored` |
| Stale collector/scorer after the run moved | none | fenced writes return `False`; stage returns `Abandoned` |
| Analytics dies after scores written, before COMPLETE | score rows, status SCORING | resume re-scores (idempotent upsert) then publishes |
| Scoring data malformed (bad `contexts_json`) | SCORING run | `ScoreDataError` -> `analytics error:` FAILED |
| Unexpected exception in a stage | active run | `_fail_current` -> FAILED `analytics error:`; the queue moves on |
| The FAILED write itself fails (store down) | active run unchanged | `run_once` logs CRITICAL, returns False; worker retries after `dispatch_poll_s`; next pass resumes |
| Shutdown with a run active | active run | stages return `Stopped`; `stop(timeout)` waits `shutdown_timeout_s`; next start resumes |
| Scorer/matcher/τ edited | COMPLETE runs without current rows | `rescore_on_start` before the API serves; skipped if golden version differs |
| Golden file does not load on start | none | re-score skipped with a warning; trigger returns 409 |
| DB newer than code | none | `SchemaTooNew`, `serve` exits 2 |
| Migration crash | none | each migration file is one transaction with its `schema_version` row (all or nothing) |
| Stored scores unreadable | none | read endpoints return 500 `stored scores unreadable` |
| Analytics down | none | center returns 503 for `/eval/*` |

---

## 9. Test coverage summary

About 911 test functions under `services/analytics/tests/` (count of `def test_`, parametrisation not expanded). pytest default is `-m 'not integration'` (`pyproject.toml:59`); the `integration` marker needs Redis and MinIO.

| Area (test functions) | What they pin |
|---|---|
| Store (`tests/store/*`, 94) | schema (both partial indexes, CHECKs, error messages), enqueue races, promote/cancel, every legal and illegal transition, fenced record/score upserts, reads, migrations (atomicity, numbering, too-new DB) |
| Readiness (`test_readiness.py`, 36) | initial send, retry, stall resend, caps, non-retryable, timeout, fingerprint, unreachable streak, resume, Abandoned, Stopped |
| Ingest driver (`test_ingest_driver.py` 23, `test_ingest_driver_integration.py` 2 integration) | key layout, re-hash, event payload validated against `contracts/events/ingest_event.schema.json`, failure stages, no-retry clients; integration against real Redis + throwaway MinIO |
| Recipe client (`test_recipe_client.py`, 20) | in-process gRPC fake; status mapping, protocol errors, namespace always eval |
| Collect (`test_collect.py`, 31) | skip-done resume, streak, retry pass, fingerprint probe, Abandoned, deterministic `contexts_json` |
| Score / matcher / summary (`test_score*.py`, `test_matcher*.py`, `test_normalize*.py`, `test_spans.py`, `test_rescore.py`, `test_scorer_version.py`, `test_matcher_version.py`) | parity with ranx on single-chunk fixtures, version-bump guards, re-score rules |
| Compare (`test_compare_*.py`, `test_api_compare.py`) | McNemar vs `scipy.stats.binomtest` (b, c in 0..40), flips, refusal order |
| Executor (`test_executor*.py`, ~52) | FIFO, resume per status, each failure reason, publish rule, wake/stop, thread lifecycle, production wiring |
| API (`test_api_*.py`, ~149) | every route, trigger checks, sanitising of addresses, lifespan order, views, sha resolution |
| Config (`test_config.py` 40, `test_compose_config.py` 6, `test_recipe_b_config.py`) | strict loader, compose/host drift, per-recipe streams |
| Serve / CLI (`test_serve.py`, `test_cli.py`) | startup refusals, exit codes |
| Golden tools (`test_golden_*`, `test_lint*`, `test_roundtrip.py`, `test_show*`, `test_corpus_*`, `test_manifest.py`, `test_real_corpus.py`) | schema, lint rules, corpus build/verify |

Not covered by automated tests (per `.planning/epics/rag-eval-retrieval-e2e.md` Decision 12): a compose e2e scenario for analytics (deferred; acceptance runs of #9 and #11 were manual against the real stack, results recorded in the epic).

---

## 10. Related artifacts

PRD sections 6.6, 7, 8, 10; specs `analytics-store`, `recipe-client`, `eval-ingest-driver`, `eval-readiness`, `eval-collect`, `eval-score`, `eval-executor`, `eval-api`, `eval-compose`, `eval-compare`, `coverage-matcher`, `evidence-matcher-and-lint` under `.planning/specs/`; epic `.planning/epics/rag-eval-retrieval-e2e.md` (status done, features 0-11).

---

## 11. Known gaps, open follow-ups and code-vs-spec differences

`grep` finds no `TODO`/`FIXME` in `src/analytics` (generated code excluded). The items below come from reading the code and the epic files.

### 11.1 Differences from the PRD / specs (code wins)

1. **Store engine is SQLite**, not a server database; no outbox table exists beyond QUEUED rows (consistent with PRD 6.6 wording, but "run outbox" is not a table).
2. **`SCORING -> FAILED` edge** exists in code (`store/models.py:36`) but not in PRD section 8.
3. PRD 6.6 lists `progress`; the schema has `progress_indexed` and `progress_total`. PRD readiness example "after 45 min" vs configured 480 s (the reason prints `ceil(readiness_timeout_s/60)` minutes). Epic Decision 1 set 7 min; the shipped config is 8 min.
4. `POST /runs` returns `202` for every accepted trigger and adds a `created` flag (PRD: "same run returned"). `failure_reason` is sanitised (recipe address -> recipe name), which epic 3 #8 originally returned "as stored" (changed by epic 4 #2 D2).
5. `max_attempts` counts retries after the first send (attempts 0..3); center's `[ingestion].max_attempts` counts total sends.
6. `.planning/specs/failure-reason.md` is about center's `document_store`/upload failure reasons, not analytics `run.failure_reason`; analytics reasons are defined in `readiness.py` and `executor.py`.
7. A run resumed in SCORING does not need its recipe in the config (spec D5 as amended); only PREPARING and COLLECTING look the recipe up.

### 11.2 Gaps in the implementation

1. **No ownership/lease on an active run.** Fencing is by status only. A second analytics process pointed at the same DB file would also resume the active run and duplicate sends and Retrieves (writes stay consistent, work is duplicated). Mitigated only by deployment (one container, `workers=1`).
2. **Partial initial send wave** is repaired only by the stall resend after `progress_window_s` (section 8, code-derived), which costs up to the window and spends one retry attempt.
3. **INCOMPLETE runs are not re-scored** on a scorer-version bump (`complete_runs_missing_scores` selects COMPLETE only); their `metrics_status` becomes `stale` permanently.
4. **`time_to_index_s`** is `first_xadd_at` to the moment of the PREPARING -> COLLECTING transition, so it includes up to one `readiness_poll_s` and any executor latency; recipes found fully indexed report null.
5. **Transient MinIO/Redis errors fail the run** (accepted decision D1 of `eval-ingest-driver`). minio-py raises a bare `ValueError` for an invalid bucket name, which config only checks as non-empty (noted in the epic 3 session record, not verified here).
6. `GET /runs` summarises every COMPLETE run on each call (fine for tens of runs).
7. No authentication on the analytics API; it relies on loopback publishing and center.

### 11.3 Open items recorded in the epics

- `rag-eval-retrieval-e2e.md`: all rows done and all criteria ticked; compose e2e scenario for analytics deferred (Decision 12).
- `rag-eval-recipe-contracts.md`: open criteria (2026-12-31): the real-data `pdf-fixed` alias check (collection-namespace task 11) was never run and no `make e2e-faults` run is recorded after #9; the "red step seen failing" claim for every slice 1a row is only recorded in plan TDD notes.
- `rag-eval-golden-set.md`: open criterion: the NIST spike ran before authoring, but git cannot show the order (owner to confirm).
- Statistical power (spike notes, epic 3 session): with golden v1 (21 answerable items) recipe B can win at most 3 Hit@5 flips, so Hit@5 can never show B significantly better. The owner decision (accept / grow golden set / revisit k) is not verified as closed here.
- Out of this service's scope and still open in the PRD: slices 2, 3, 5, 6 (registry, per-service user indexing, automatic triggers, judged metrics and CI gate).
