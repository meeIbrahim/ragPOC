# analytics

Golden-set tools for the RAG eval (corpus manifest, matcher, golden schema, `lint`) and the eval
analytics service (`analytics serve`, epic 3). One package for both.

## Run

```
cd services/analytics
uv run analytics --help
uv run pytest            # or `make test-analytics` from the repo root
```

From the repo root: `uv run --project services/analytics analytics --help`.

Exit codes for every command: `0` success (warnings allowed), `1` problems found in the input,
`2` usage or setup error.

## Corpus commands

`evals/corpus-manifest.json` records every corpus document (`path`, `doc_hash`, `source_url`,
`license`, `title`, `text_sha256`) and the reference parser version. Its `corpus_hash` (SHA-256 of
the canonical content, never of the file bytes) identifies the corpus for eval runs.

```
uv run analytics corpus manifest            # write it; refuses to change an existing one
uv run analytics corpus manifest --update   # accept the change shown in the diff
uv run analytics corpus verify              # corpus bytes, parser and extraction match it?
uv run analytics corpus text kubernetes-pods.md   # the text exactly as the recipes extract it
```

- Paths default to `evals/corpus` and `evals/corpus-manifest.json` in the first folder above the
  current one that has `evals/corpus/`; `--corpus` and `--manifest` override them. With only
  `--corpus`, the manifest defaults to `corpus-manifest.json` next to that directory. The manifest
  must stay outside `evals/corpus/`, because `run_eval.py` ingests every file there.
- Problems and progress go to stderr; stdout carries only success lines, `corpus_hash` and the
  `corpus text` output. So the diff goes to stderr when `manifest` refuses a change, and to stdout
  when `--update` applies it.
- Title, source URL and licence come from the `File | Title | Source URL | Licence` table in
  `evals/corpus/README.md`. Every corpus file needs exactly one row.
- `--update` changes `corpus_hash`, so runs before and after it are not comparable. Use it only
  for a real corpus or parser change. A README-only edit shows up in `verify` as a warning and
  can wait.
- Copy golden evidence from `corpus text` output only, never from the raw file: PDF text differs
  from what a viewer shows.
- Code that only reads the manifest (slice 1b) imports `analytics.manifest` (`load_manifest`,
  `corpus_hash`, `Manifest.by_path`/`by_hash`), which never imports `rag`. `analytics.corpus`
  holds `verify_corpus` and the commands; it imports `rag` only lazily, inside extraction.
- `make test-analytics` runs `verify` against the committed manifest, so a `pypdf` bump or a
  corpus edit fails the suite until the manifest is updated on purpose.

## The `golden` dependency group

`rag-service` is an editable path dependency in the `golden` group, so lint and the manifest read
documents with the same extractor and chunker as the recipes. The group is a uv default group,
so a plain `uv run` keeps it installed.

- `--no-group golden` is only for image builds that have no `rag-service`. A command that needs
  the extractor then exits 2 with `reference extractor not installed: run uv sync --group golden`.
  A later plain `uv run` reinstalls the group.
- After a change to `services/rag-service/pyproject.toml`, run `uv lock` here too.
- Commands import `rag` lazily, after `analytics.extractor.require_reference_extractor()`.
  `import analytics` and `import analytics.cli` must never import `rag`, and the matcher stays pure.

## Reserved names

`rag-service` installs the top-level packages `rag`, `migration` and `generated`. Do not create
modules with those names under `analytics`.

For the same reason, analytics' own gRPC stubs live in the subpackage `analytics.generated`, not in
a top-level `generated`. `make grpc-generate` writes both copies from the rag-service env, and
`tests/test_generated.py` fails if the two `rag_pb2` descriptors differ: both register `rag.proto`
in protobuf's default pool, which works only while they are identical. Runtime modules
(`config`, `recipe_client`, `ingest_driver`) must not import `rag` or the top-level `generated`, because the analytics
image builds without the `golden` group.

## Service config (epic 3)

`analytics.toml` also carries the eval service's tables. All are required, even for the golden
tools (one file, one schema); unknown keys are rejected. The shipped file holds host dev-loop
values; the compose image gets its own copy.

| Table | Keys |
|-------|------|
| `[run]` | `k` (Retrieve k), `max_attempts` (ingest retries after the first send: attempts 0..`max_attempts`; center's key of the same name counts total sends), `progress_window_s`, `readiness_timeout_s` (must exceed the window), `unreachable_streak`, `index_status_deadline_s`, `retrieve_deadline_s`, `io_deadline_s` (MinIO and Redis connect/read bound for the ingest driver), `readiness_poll_s` (IndexStatus poll interval, must be below the window); integers >= 1 |
| `[minio]` | `endpoint` (`host:port`, never the browser-facing `public_url`), `secure`, `ingestion_bucket` |
| `[redis]` | `host`, `port` |
| `[[recipes]]` | one per recipe: `name` (`[A-Za-z0-9][A-Za-z0-9_-]{0,63}`, unique), `endpoint` (gRPC `host:port`), `stream`, `stream_max_len` |
| `[store]` | `path` (SQLite file, resolved against the folder of `analytics.toml`; the shipped `data/analytics.db` is git-ignored) |
| `[api]` | `host`, `port` (shipped `127.0.0.1:8090`; center has 8080), `shutdown_timeout_s` (bound on stopping the executor) |

MinIO credentials never go in the file (the loader rejects `access_key`, `secret_key` and
`password`). The service reads `ANALYTICS_MINIO_ACCESS_KEY` and `ANALYTICS_MINIO_SECRET_KEY`
through `config.load_minio_credentials`; `load_config` does not, so `lint` runs without them.

`analytics.recipe_client.RecipeClient` talks to one recipe, always in the `eval` namespace.
`UNAVAILABLE` and `DEADLINE_EXCEEDED` raise `RecipeUnreachable`; every other gRPC status raises
`RecipeCallError` (`RecipeProtocolError` for a malformed response). `str(error)` is ready to store
as a run's `failure_reason`.

`analytics.ingest_driver.IngestDriver.publish(document, attempts)` puts one corpus document into a
recipe's eval index: it reads the file from the corpus directory, refuses it if its SHA-256 is not
the manifest's `doc_hash`, puts the bytes at `aa/bb/<hash>` in the ingestion bucket, then XADDs one
`IngestionRequest` with `namespace = "eval"` to the recipe's stream with its MAXLEN. It keeps no
state; the caller picks `attempts`. Every MinIO, Redis or corpus-file failure raises `IngestError`
(stage `corpus file`, `MinIO put` or `Redis XADD`), and `str(error)` is the run's `failure_reason`.
Neither client retries; each connect and read is bounded by `[run].io_deadline_s`. The driver never
creates buckets: center owns them.

`analytics.readiness.ReadinessLoop.prepare(run, documents, stop)` is a run's PREPARING stage. It
polls `IndexStatus` every `readiness_poll_s`, records the fingerprint, progress and `first_xadd_at`,
sends every document that is not `INDEXED` (attempts 0), resends a retryable `FAILED` at once with the
recipe's recorded attempts + 1, and resends every `NOT_INDEXED` document when nothing became indexed
within `progress_window_s` (measured from the later of the last rise and the last initial or stall
send, so a late first send is not followed at once by a resend). It returns `Ready`, `Failed(reason)`, `Stopped` (the stop event was set)
or `Abandoned` (another writer moved the run), and never changes the run's status itself: the
executor does. It fails on a non-retryable failure, a send above `max_attempts`, the readiness
timeout, `unreachable_streak` unreachable polls in a row (an unreachable first call fails at once),
a changed fingerprint or an `IngestError`. The timeout and the window are measured from the run's
stored `preparing_started_at` and `progress_changed_at`, so a restart resets neither; the attempts
it last sent are kept only in memory.

`analytics.collect.Collector.collect(run, items, stop)` is a run's COLLECTING stage. It first
probes the recipe and fails if the fingerprint differs from the one PREPARING recorded ("recipe
config changed") or the recipe is unreachable. Then, in id order, it calls `Retrieve(question,
run.k, eval, min_score = 0)` for every golden item without an error-free record, `unanswerable`
included, and writes one record per call: the hits as compact JSON in rank order, or the error, with
the latency measured around the call. Questions the recipe was unreachable for get one retry pass
at the end; other call errors (for example `INVALID_ARGUMENT`) stay as record errors. After
`unreachable_streak` unreachable calls in a row, counted across both passes, it records the error
and returns `Failed("recipe unreachable during COLLECTING: ...")`. Otherwise it returns
`Collected(total, errored)`, or `Stopped` / `Abandoned` as PREPARING does, and never changes the
run's status itself. A restart loses nothing: resume skips the error-free records.

`analytics.score.Scorer.score(run, items)` is a run's SCORING stage. From the stored records only,
it scores every error-free answerable question with the matcher at `[matcher].tau`: hit and
coverage at k in {1, 3, 5, 10} (up to the run's `k`), the first hit rank and the reciprocal rank.
It writes all rows in one transaction under `scorer_version(tau)`, for example `s1-m1-tau0.8`
(scorer code version, matcher version, τ). Errored records and `unanswerable` items get no row.
It returns `Scored(scored, errored, excluded)`, or `Abandoned` if another writer moved the run, and
never changes the run's status itself. Scoring twice rewrites the same rows.
`analytics.score.summarize(run, rows, records)` turns one version's rows into run metrics on read:
Recall@k (mean Hit@k), MRR, mean coverage@k (all `None` when nothing was scored), errors,
timeouts, p50/p95 latency of the error-free queries and time to index. On start,
`rescore_complete_runs(store, golden, tau)` scores every `COMPLETE` run that lacks rows for the
current version. Editing τ or bumping the matcher therefore re-scores old runs. A run whose golden
version is not the one on disk is skipped with a warning, because its evidence is gone. ranx is a
test-only reference (`parity` group) that the runtime never imports.

`analytics.executor.RunExecutor` chains the stages and owns every status edge. One worker thread
(`start()`) resumes the active run if there is one, otherwise promotes the oldest `QUEUED` run, and
drives it from its stored status: `Ready` → COLLECTING, `Collected` → SCORING, `Scored` → COMPLETE,
or INCOMPLETE with "M/N queries errored" when any golden item's record holds an error (N counts
every golden item). `Failed(reason)` ends the run FAILED with that reason. `Stopped` leaves the
status for the next start to resume; `Abandoned`, or an edge that returns `False`, means another
writer moved the run and the executor writes nothing more to it. Before each stage it re-reads the
golden set (and, entering PREPARING, the corpus manifest) and fails the run with "golden set changed
since enqueue", "corpus changed since enqueue", "golden set invalid" or "corpus manifest invalid".
PREPARING and COLLECTING look the recipe up by name in the current config ("recipe not configured"
when it is gone; a different endpoint is used with a warning); SCORING needs no recipe. Any
exception a stage raises fails the run with "analytics error: ..." (SCORING can fail too, an edge
PRD 8 does not list) and the queue moves on; if even that write fails, the pass logs CRITICAL and the
worker retries after `[run].dispatch_poll_s`. Callers that queue a run call `wake()`; the poll is
only a safety net. `stop()` sets the stop signal the stages watch and joins the thread.
`ProductionStages` builds the real per-run recipe client, ingest driver, readiness loop and
collector; cancelling a queued run is `Store.cancel`.

Integration tests (`-m integration`, off by default) need `REDIS_URL` plus `MINIO_URL`,
`MINIO_ACCESS_KEY` and `MINIO_SECRET_KEY`; `make test-integration` provides a throwaway MinIO:

```
REDIS_URL=redis://localhost:6379/0 ../../scripts/with-throwaway-minio.sh uv run pytest -m integration -rs
```

## Running the service (epic 3 #8)

```
cd services/analytics
export ANALYTICS_MINIO_ACCESS_KEY=... ANALYTICS_MINIO_SECRET_KEY=...   # the compose dev MinIO's
uv run analytics serve            # --config PATH for another analytics.toml
```

Run it from the repo or anywhere below it: it finds `evals/` above the current folder. Start
order: load config and credentials, resolve `analytics_sha` (`ANALYTICS_SHA` if set, else
`git rev-parse --short HEAD` with `-dirty` when the tree has changes, else `unknown`), migrate the
store, then, before uvicorn opens the port, re-score `COMPLETE` runs that lack rows for the current
scorer version and start the run executor. Any setup error exits 2 before the port is bound. One
process, one worker: SQLite has one writer. On shutdown the executor gets `shutdown_timeout_s` to
stop; a run still in a stage resumes on the next start. The API is unauthenticated and lab-only.

| Endpoint | Answer |
|---|---|
| `POST /runs {"recipe": "A"}` | `202` run view plus `created`: `PREPARING` when nothing is active, else `QUEUED` with `queue_position`; a recipe with a queued run gets that run back (`created: false`). `404` for a recipe not in the config; `409` when the golden set does not load, the drafts file holds items, or the manifest does not load |
| `POST /runs/{id}/cancel` | `200 {"id", "cancelled": true}` for a `QUEUED` run (the row is deleted); `409` for any other status; `404` for an unknown or already cancelled run |
| `GET /recipes` | `current_golden_version` (null when the golden file does not load) and `recipes`: configured recipes (live probe, in parallel: `reachable`, `fingerprint`, `probe_error`) and recipes only in run history (`configured: false`). Each has `active_run` (`{id, status, queue_position}` of its `PREPARING`/`COLLECTING`/`SCORING` run, else its `QUEUED` run, else null) and its latest `COMPLETE` run with `golden_version`, `corpus_hash`, `k`, `metrics_status` and `metrics` (only when `current`; never an older run's) |
| `GET /runs?recipe=` | run history, newest first; `headline_metrics` `{"recall_at": {"5": …}, "mrr": …}` for `COMPLETE` runs with `current` scores, else null (`recall_at` is `{}` when `k < 5`) |
| `GET /runs/{id}` | run view plus `scorer_version`, `metrics_status` (`current`, `stale`: rows only under older versions, `none`) and `metrics` (only when `current`) |
| `GET /runs/{id}/questions` | one entry per record: contexts, error, latency, per-k hit and coverage (when `current`); question text only when the golden set on disk is the run's version. `excluded` is true for an item with no error and no score row (unanswerable), null unless scores are `current`. Each context gets `title` (from the on-disk manifest by `doc_hash`, else null) and `matched_spans`: `[start, end)` character ranges in `text` that share a 3-gram with the item's evidence, computed on read; null when the golden set is not the run's version or the item has no evidence |
| `GET /compare?a=&b=` | two `COMPLETE` runs side by side: values and `b − a` deltas, per-k flips, exact McNemar on Hit@5; see "Comparing two runs" |
| `GET /healthz` | `200 {"status": "ok"}` once start-up is done |
| `GET /docs`, `/openapi.json` | FastAPI's OpenAPI document |

Errors are `{"detail": "..."}`. The UI shows reasons verbatim in demos, so `failure_reason`,
`probe_error`, per-question `error` and error `detail` have the recipe's address replaced with its
name: the literal endpoint, its bare host name, and any `host:port`, `ipv4:…:port` or
`ipv6:[…]:port` (also `%5B…%5D`) on the recipe's port. A `detail` is checked against every
configured recipe; an address on a port several recipes share there becomes `recipe endpoint`.
The stored text and the server log keep the full address.
FastAPI's `422` validation bodies echo the request and are not changed.

On the host, `make run_analytics` (repo root) does the same with the compose dev MinIO
credentials as defaults; values already in the shell win.

## Running in compose (epic 3 #9)

`GROQ_API_KEY="$GROQ" make stack` starts an `analytics` container with the rest of the system
(`app` profile). It serves the API above on `127.0.0.1:8090` and reads
`deploy/analytics.compose.toml`: the same values as `analytics.toml` except service names
(`minio:9000`, `redis`, `rag-server:50051`), the store (`/data/analytics.db` on the `analytics_db`
volume) and the bind address. `tests/test_compose_config.py` fails when the two files drift.

- The repo's `evals/` is mounted read-only at `/eval/evals`, so a golden set edit applies to the
  next trigger. Nothing in the container writes there.
- It waits for Redis, MinIO and `center-migrate` only. Without a Groq key `rag-server` does not
  start, analytics still does, and `GET /recipes` shows recipe A unreachable.
- `make stack` passes `GIT_SHA` (short sha, `-dirty` when the tree has changes) into the image as
  `ANALYTICS_SHA`; a plain `docker compose up --build` records `unknown`.
- `make run_analytics` and the container both bind 8090: run one or the other, never both (two
  stores would drive recipe A at once).
- The image has no `golden` or `parity` groups (no rag-service, ranx, numba or scipy), so `lint`, `show`
  and the corpus commands stay host tools.
- `make demo-reset` removes the store volume with the rest of the stack data.

**Slice 1b acceptance** against the running stack, from the repo root (stdlib only, any Python 3.13):

```
uv run --project services/analytics python scripts/acceptance/slice_1b.py --out /tmp/1b.json
uv run --project services/analytics python scripts/acceptance/slice_1b.py --skip-reset   # second pass: already indexed
```

It resets the `eval` namespace inside `rag-consumer` (`--compose-project` defaults to the
Makefile's name for this checkout, so from a worktree it targets the worktree's own project). Then it
starts a run, queues a second one, cancels it, queues a third, and checks that both runs end
`COMPLETE` (the third after the first) with identical retrieval metrics, one record per golden
item and a recorded `analytics_sha` (equal to `$GIT_SHA` when that is set in the shell). Exit 0 means all checks passed, 1 means a check failed (it stops there), and
2 means a setup problem (analytics or the recipe is unreachable, or a run is already queued or
active) with nothing triggered. Helper tests:
`cd services/analytics && uv run pytest ../../scripts/acceptance`.

### Recipe B (epic 3 #10)

`GROQ_API_KEY="$GROQ" make stack-b` starts everything `make stack` does plus recipe B
(`recipe-b` profile): `rag-migrate-b`, `rag-consumer-b` and `rag-server-b`, reading
`deploy/config.recipe-b.toml`. B chunks at 500/75 (A: 1000/150) and has its own ingest stream
(`ingest.docs.recipe-b`), consumer group, registry volume (`rag_db_b`) and Qdrant collections
(`recipe-b-<fingerprint>-{user,eval}`). Its gRPC server is on `127.0.0.1:50052`, which the host
`analytics.toml` uses; the compose copy uses `rag-server-b:50051`.
`tests/test_recipe_b_config.py` fails when B's config drifts from A's outside those keys.

- B is eval-only. Center publishes uploads to recipe A's stream alone, and B's eval status events on
  the shared `ingest.status` leave center's documents untouched (S17). B's `user` collection stays
  empty.
- `rag-server-b` needs `GROQ_API_KEY` too: the server refuses to start without it, although
  Retrieve itself makes no Groq call.
- Plain `make stack` starts recipe A only, and `GET /recipes` then shows B unreachable. `make stack`
  after `make stack-b` leaves B's containers running (harmless, eval-only); run `make down` first
  for an A-only stack. `make down` and `make demo-reset` always include recipe B.
- Analytics refuses a config where two recipes share a `stream` or an `endpoint`.
- From a worktree, run the stack as that worktree's own compose project (the Makefile default).
  Stop the main checkout's stack first (`make down` there): both publish the same host ports.

**Recipe B acceptance** against `make stack-b`, from the repo root:

```
uv run --project services/analytics python scripts/acceptance/recipe_b.py --out /tmp/recipe-b.json
uv run --project services/analytics python scripts/acceptance/recipe_b.py --skip-reset --baseline /tmp/recipe-b.json
```

It records center's document list, then resets B's `eval` namespace inside `rag-consumer-b` (A is
not reset). Then it runs A to `COMPLETE` and counts A's eval points in Qdrant, and runs B to
`COMPLETE` (indexed from scratch, through analytics only). It checks that A's point count did not
change, that B's point count equals the sum of `chunk_count` in B's registry and covers every
manifest document, that B's `user` collection is empty, that center's list is unchanged, and that
both runs share golden version, corpus hash and `k` with different fingerprints (a pair for #11).
`--baseline` adds check 9: B's metrics equal those of an earlier `--out` file (without it, check 9
is skipped). `--qdrant-url` (default `http://127.0.0.1:6333`) and `--center-url` (default
`http://127.0.0.1:8080`) point at the stack's published ports. Exit codes are those of the slice 1b
script; a lost connection mid-run also exits 2, possibly after runs were created. It never deletes
analytics runs.

## Comparing two runs (epic 3 #11)

```
curl -s 'http://127.0.0.1:8090/compare?a=1&b=2' | python -m json.tool
```

`a` and `b` are run ids; any two `COMPLETE` runs that share golden version, corpus hash and `k` can
be compared, including a run with itself and two runs of one recipe. The body holds both runs'
identity (recipe, fingerprint, `analytics_sha`, `finished_at`), `same_fingerprint`, `n_questions`
(scored answerable questions), and per metric `{a, b, delta}` with `delta = b − a`: Recall@k, MRR,
mean coverage@k, latency p50/p95 and time to index (`delta` null when either side is null, for
example an "already indexed" run). `flips` lists per k the questions only A hit (`a_only`) and only
B hit (`b_only`), each with both first-hit ranks and the question text (null when the golden set on
disk is not the runs' version). `mcnemar` is the exact two-sided McNemar test on the k = 5 flips.
Numbers are not rounded.

| Answer | When |
|---|---|
| `422` | `a` or `b` missing or not an integer |
| `404 run <n> not found` | unknown id (`a` is checked first) |
| `409 run <n> is <STATUS>; only COMPLETE runs are compared` | either run is not `COMPLETE` |
| `409 runs are not comparable: <field> differs (...)` | golden version, corpus hash or `k` differ (all differing fields named) |
| `409 run <n> has no scores under the current scorer version <v>` | the run was not re-scored after a τ, matcher or golden-set change; there is no fallback to an older version |
| `500 stored scores unreadable for runs ...` | malformed stored scores, or two runs that scored different questions |

How to read it:

- **Hit@5 is the only claim.** Say "B is better (or worse) on Hit@5" only with the p-value and `n`
  next to it, and only when p < 0.05. Flips at k = 1, 3 and 10 are shown without a test.
- **p comes from the discordant questions alone.** With `a_only` 3 and `b_only` 0, p = 0.25; it takes
  6 one-way flips for p = 0.03125. A tie gives p = 1.0.
- **The golden v1 ceiling.** Recipe A hits 18 of 21 at k = 5, so B can win at most 3 flips (best
  p = 0.25): on golden v1, B can only be shown significantly worse, never better. A larger golden
  set lifts that limit.
- `same_fingerprint: true` on an A vs B request means B is configured as a copy of A.

**Slice 1c acceptance** against `make stack-b`, from the repo root:

```
uv run --project services/analytics python scripts/acceptance/slice_1c.py --out /tmp/1c.json
```

It triggers A, then B (queued behind A), checks that `/compare` refuses B while it is `QUEUED`,
waits for both to reach `COMPLETE`, then checks A vs B against both `GET /runs/{id}` views (values,
deltas, flip counts against the Recall@k difference, a recomputed p-value), A vs A (empty) and B vs A
(the mirror). It prints a one-screen summary ending in `McNemar Hit@5: p = ..., n = ...`. It never
resets an index, so a run may index from scratch or find everything indexed. Exit codes are those of
the slice 1b script.

## Matcher

`analytics.matcher` is the one place that decides whether text contains a golden passage. Lint
(feature 5) and the slice 1b scorer both use it. It is pure: standard library only, no `rag` import.

Normalization (`normalize`): NFKC, casefold, NFKC again, drop soft hyphens (U+00AD), rejoin words
hyphenated across a line break (`-`, U+2010, U+2011), then tokens are the `\w+` runs. An ordinary
hyphen splits (`well-known` gives `well`, `known`); a compound broken at a line end gives
`wellknown`, so copy passages from `analytics corpus text`.

Coverage: a passage position is covered when it lies inside a passage 3-gram that occurs in a
chunk. 3-grams are formed per chunk, never across a chunk boundary, and the passage is scored over
the union of the top-k chunks. A big chunk that only shares vocabulary scores below τ.
`containment` is stricter: the whole passage must appear contiguously in the document.

τ lives in `analytics.toml` (`[matcher] tau = 0.8`), loaded by `analytics.config`. `N = 3` is a code
constant.

Bump `MATCHER_VERSION` on any change to normalization, n-gram formation, coverage, hit or
containment logic, then add the new hash to `PINNED` in `tests/test_matcher_version.py` (the test
failure message prints it). Slice 1b folds the version into `scorer_version`.

## Golden set schema

`analytics.golden` defines the golden item (PRD 6.6) and reads `evals/golden.jsonl` (and, for
lint, `evals/golden.drafts.jsonl`), one JSON object per line. Standard library only: it never
imports `rag` or the matcher.

All seven fields are required on every item; unknown fields are rejected, and so is a key written
twice on one line.

| Field | Rule |
|-------|------|
| `id` | lowercase slug, `^[a-z0-9]+(-[a-z0-9]+)*$`, at most 64 characters, unique in the file |
| `question`, `golden_answer` | non-empty, not whitespace-only; stored exactly as written |
| `type` | `single_fact`, `multi_sentence`, `multi_doc` or `unanswerable` |
| `evidence` | list of `{doc_hash, text}`; `[]` is fine here (type rules belong to lint). `doc_hash` is 64 lowercase hex, `text` is verbatim and non-empty |
| `tags` | list of unique non-empty strings; `[]` is fine |
| `provenance` | `human` or `synthetic_reviewed`; `draft` only in the drafts file |

Only a `\n` ends a line (a trailing `\r` is ignored), because a raw U+2028 or U+0085 can sit inside
a verbatim passage. Blank lines are skipped. A missing file, invalid UTF-8 or a BOM is a
`SetupError` (exit 2).

- `parse_golden(text, allow_draft=False)` returns the clean items, their line numbers and every
  problem (`Problem.line`, `item_id`, `message`), so lint keeps checking the other lines.
- `load_golden(path)` is the strict path for slice 1b: any problem raises `GoldenError`, which
  lists them all.
- `golden_version(items)` is the SHA-256 of the canonical JSON of the items sorted by `id`. Blank
  lines, whitespace, key order, line order, CRLF and `é` vs `é` do not change it. Any change
  to a field value does, including tag order, evidence order and Unicode normalization form.

## Lint

```
uv run analytics golden lint [--golden PATH] [--drafts [PATH]] [--corpus PATH] [--manifest PATH] [--config PATH]
```

Checks the golden file, and with `--drafts` also `evals/golden.drafts.jsonl` (never read without
the flag), against the corpus. Defaults resolve from the eval root, so it works from the repo root
and from `services/analytics`. Exit `0` clean (stdout: counts by type, provenance and document,
then `golden_version`, and `drafts: N items, clean` when drafts were linted), `1` problems (one
line each on stderr as `FILE:LINE ID MESSAGE`, ending `N problems in M items`), `2` setup error.
Progress, warnings and problems go to stderr, so `lint > summary.txt` captures only the result.

The corpus is verified against the manifest first; on drift lint stops and checks no items. Then,
in order, per item: schema (the loader), ids and questions unique across both files, type rules
(`unanswerable` has no evidence; `multi_doc` cites two documents), every `doc_hash` in the
manifest, and per passage: length, contained in its document's normalized tokens (the hint names
the first token that differs), and the chunker round-trip. Then leakage: no run of
`leakage_ngram` question tokens shared with the cited documents (every document for
`unanswerable`). A failed rule skips the later ones for that passage.

**Round-trip.** Each cited document is split with the recipe's chunker, once per recipe config.
The chunks are placed in the document's tokens, and every occurrence of the passage must be
covered 1.0 by the chunks it touches when `chunk_overlap >= full_coverage_min_overlap`, else at
least `tau`. A chunk the matcher cannot place is a problem (the chunker and the matcher disagree),
never a setup error. Placement uses each chunk's character position (found after the previous
chunk's end minus the overlap), then checks the tokens there; an edge token cut by a hyphenated
line break is allowed. This assumes the splitter measures overlap in characters, as `RecursiveCharacterTextSplitter` does. `tests/test_golden_roundtrip.py` runs this on the whole real corpus even
with 0 items.

`[lint]` in `analytics.toml` (all keys required, unknown keys rejected):

| Key | Meaning |
|-----|---------|
| `min_passage_tokens`, `max_passage_tokens` | passage length in normalized tokens, `3 <= min <= max` |
| `leakage_ngram` | shared-run length that counts as leakage |
| `full_coverage_min_overlap` | overlap (characters) from which round-trip coverage must be 1.0 |
| `recipe_configs` | recipe config files, relative to `analytics.toml`; `[rag] chunk_size` and `chunk_overlap` are read from each. Slice 1c adds recipe B's file here |

## Show

```
uv run analytics golden show ID [--golden PATH] [--drafts PATH] [--corpus PATH] [--manifest PATH]
```

Prints one item from the golden file or the drafts file (both are always searched; a missing
drafts file is empty): id, `file:line`, type, provenance, tags, the question and answer, then each
evidence passage inside about 300 characters of extracted text, widened to whitespace. The passage
is highlighted with ANSI reverse video on a terminal and with `>>> <<<` when piped or when
`NO_COLOR` is set. A passage that occurs more than once is listed per occurrence (`[1/2]`,
`[2/2]`). An `unanswerable` item prints `no evidence (reviewer checks the topic)`.

Passages are located with `matcher.normalize_spans` and `matcher.containment`, the same token
matching as lint, so a passage lint calls contained is always found. Exit `0` when the item is
shown and every passage is contained (warnings, such as an id in both files or `provenance: draft`
in the golden file, go to stderr), `1` for an unknown id (with up to 3 close ids), an item on a
line that fails the schema, or a passage that is not contained (everything else is still
printed), `2` for a setup error, including drift: only the documents the item cites are checked
against the manifest and the installed parser (`corpus drift, run analytics corpus verify`).

The authoring workflow and the review checklist are in `evals/golden.README.md`.
