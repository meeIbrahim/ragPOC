# Epic: rag-eval-retrieval-e2e

**Created**: 2026-12-16
**Status**: done (features 0-11, slices 1b and 1c closed, last merge 2370d97)
**Owner**: Muhammad Ibrahim
**Source**: `docs/rag-eval-prd.md` rev 3.1, slices 1b and 1c
**Depends on epics**: `rag-eval-recipe-contracts` (slice 1a: `Retrieve`, `IndexStatus`, namespace routing, center skips eval status events), `rag-eval-golden-set` (the `services/analytics` uv package, golden item schema, normalization and coverage matcher, corpus manifest, `lint`)
**Follow-up**: slice 1d (UI and center `/eval/*` proxy), not part of this epic

> Updated 2026-12-16: all open questions decided; see the Decisions section. PRD now rev 3.1.
>
> Updated 2026-12-22: `/spartan:think epic-3` (phases 2, 3, 5) added feature 0 (spike) and Decisions 14–22. Estimate 10–19 days, likely about 14.

---

## Why

We cannot say whether a change to a RAG recipe moved retrieval quality, and we cannot run two recipes side by side. This epic builds the analytics service core on top of the golden set and the recipe contract: it ingests the eval corpus into a recipe, waits until the index is ready, retrieves for every golden question, scores the results and stores them (slice 1b, against recipe A). It then adds a second recipe in compose and a comparison with per-question flips and an exact McNemar test (slice 1c). At the end of this epic the job to be done is met headless: compare two recipes on a fixed golden set and decide on numbers.

---

## Success Criteria

Slice 1b (PRD section 11):
- [x] A run triggered with `POST /runs {recipe: A}` goes `QUEUED → PREPARING → COLLECTING → SCORING → COMPLETE` against recipe A in compose. (#9 acceptance L1/L2, 2026-12-29)
- [x] Two runs on an unchanged recipe A give identical retrieval metrics (Recall@1/3/5/10, MRR, mean coverage@k). (#9 L1 runs 1/3, L2 runs 4/6: Recall@5 0.857, MRR 0.617)
- [x] Recall@k and MRR equal ranx's output on single-chunk fixtures (ranx test-only). (#6 parity tests)
- [x] A trigger while a run is active returns `202` with `QUEUED` and its position, and runs after the active run ends. (#9 acceptance steps 4, 6, 7)
- [x] `POST /runs/{id}/cancel` removes a queued run; cancelling an active run returns `409`. (#9 acceptance steps 5, 6)

Slice 1c (PRD section 11):
- [x] The compose `recipe-b` profile starts a second `rag-consumer` + `rag-server` with its own config, ingest stream and fingerprint-named collections; recipe B indexes the eval corpus through analytics only. (#10 acceptance L1 checks 1-8, L2 checks 1-9)
- [x] `GET /compare?a=&b=` on a COMPLETE run of A and a COMPLETE run of B returns per-metric deltas, per-question flips per k and the exact McNemar p-value on Hit@5 with the question count. **JTBD met.** (#11 acceptance L2-L6, 2026-12-29: runs 1 vs 2, Hit@5 18/21 each, 2 vs 2 discordant, p = 1.0, n = 21)
- [x] `GET /compare` refuses with `409` and a reason when golden version, corpus hash or `k` differ. (#11 V3-V5; live L1)
- [x] The McNemar function matches `scipy.stats.binomtest` (test-only) on a table of `(b, c)` cases. (#11 N1, N5: 0 <= b, c <= 40)

**Slice 1c closed 2026-12-29** (#11 merge `2370d97`).

Across both:
- [x] Every slice 1b–1c row of PRD section 10 has at least one test (mapping in Notes).
- [x] Each feature spec lists its test cases for owner approval before test code is written (PRD section 0.4).

---

## Features

| # | Feature | Status | Spec | Plan | Depends On | Effort | Slice |
|---|---------|--------|------|------|------------|--------|-------|
| 0 | Determinism and timing spike | done (merge `7b43429`; results in `docs/spikes/eval-e2e-spike.md`) | `specs/eval-spike.md` | `plans/eval-spike.md` | recipe-contracts epic, golden-set epic | S | 1b |
| 1 | Analytics store and migrations | done | `specs/analytics-store.md` | `plans/analytics-store.md` | golden-set epic | M | 1b |
| 2 | Recipe client and recipes config | done | `specs/recipe-client.md` | `plans/recipe-client.md` | recipe-contracts epic, golden-set epic | S | 1b |
| 3 | Eval ingestion driver | done | `specs/eval-ingest-driver.md` | `plans/eval-ingest-driver.md` | #2, recipe-contracts epic | S | 1b |
| 4 | Readiness loop (PREPARING) | done | `specs/eval-readiness.md` | `plans/eval-readiness.md` | #1, #2, #3 | M | 1b |
| 5 | Collect stage (COLLECTING) | done | `specs/eval-collect.md` | `plans/eval-collect.md` | #1, #2 | S | 1b |
| 6 | Retrieval scoring, ranx parity, re-scoring | done | `specs/eval-score.md` | `plans/eval-score.md` | #1, #5, golden-set epic (matcher) | M | 1b |
| 7 | Run executor, outbox dispatcher, cancel, resume | done | `specs/eval-executor.md` | `plans/eval-executor.md` | #1, #4, #5, #6 | M | 1b |
| 8 | Analytics HTTP API | done (merge `06e0787`) | `specs/eval-api.md` | `plans/eval-api.md` | #7 | M | 1b |
| 9 | Analytics service in compose (**closes slice 1b**) | done (merge `e51c389`; slice 1b acceptance PASS) | `specs/eval-compose.md` | `plans/eval-compose.md` | #8 | S | 1b |
| 10 | Recipe B compose profile and multi-recipe config | done (merge `6e79b29`; recipe B acceptance L1+L2 PASS) | `specs/eval-recipe-b.md` | `plans/eval-recipe-b.md` | #2, #9, recipe-contracts epic | M | 1c |
| 11 | Compare endpoint with flips and exact McNemar (**closes slice 1c**) | done (merge `2370d97`; slice 1c acceptance PASS) | `specs/eval-compare.md` | `plans/eval-compare.md` | #6, #8; acceptance needs #10 | M | 1c |

Effort: S = up to 1 day, M = 1–2 days, L = 3 days.

#0 runs first: its numbers set the defaults in #4 and may add a tie-break to #5 (Decision 14). Parallel work: #2 and #1 are independent. #5 and #3 can run in parallel once #2 lands. #11's code and tests need only #6 and #8, so it can be built alongside #10; only its acceptance run needs recipe B.

This epic has 12 features (including the #0 spike), more than the usual 3–8, because it covers two PRD slices. Splitting it at #9 into a 1b epic and a 1c epic is possible if the owner prefers.

---

## Feature Briefs

Every brief that adds a write path names where a process can die, what state that leaves and what repairs it (PRD section 0.5). Section 10 rows are referenced by their "Where it dies or breaks" text.

### Feature 0: Determinism and timing spike (S)
Spike scripts against the existing stack with recipe A; nothing merges except a notes file with the measured numbers. Three measurements:
1. **Index time:** reset the `eval` namespace on recipe A, ingest the corpus with `ingest_file --namespace eval`, and time each document to `INDEXED`. Sets the progress window (about 2× the slowest document) and the readiness timeout (about 1.5× the whole corpus) per Decision 1, before #4 instead of during it.
2. **Determinism:** two passes of `Retrieve(question, k = 10, eval, min_score = 0)` over all golden questions; diff ranks, texts and scores. If identical, the "identical metrics" criterion stands. If ties or drift appear, #5 adds a fixed tie-break (score desc, then `doc_hash`, then text) or the criterion is relaxed to identical metrics.
3. **Ceiling:** Hit@k (Recall@k is defined by #6; with one evidence passage per item it equals Hit@k) on recipe A with the golden-set matcher at τ = 0.8, recorded here so the #11 result is read correctly (pre-mortem: Hit@5 near 1.0 leaves few flips).
No write path in shipped code.

### Feature 1: Analytics store and migrations (M)
Versioned migrations for the analytics store with `CHECK` constraints on every status column: `run` (identity fields recipe name, endpoint, fingerprint, golden version, corpus hash, analytics sha, `k`; `status`, `failure_reason`, `progress`, timestamps including first XADD and all-indexed for time-to-index), `record` (PK `(run_id, question_id)`) and `score` (unique `(run_id, scorer_version, question_id)`). The partial unique indexes `one_active_run` and `one_queued_per_recipe` from PRD 6.6, with a test that proves each rejects a second row in the chosen engine. A repository layer with the guarded transitions the later features need: idempotent enqueue (a conflict on `one_queued_per_recipe` returns the existing run), conditional promote `QUEUED → PREPARING` (loser keeps `QUEUED`), conditional cancel `WHERE status = 'QUEUED'`, record upsert, score upsert. Write paths are single statements or single transactions, so a crash leaves either the old or the new row; the tests cover the "Two triggers race" row at the store level.

### Feature 2: Recipe client and recipes config (S)
An analytics config section listing recipes: name, gRPC endpoint, ingest stream, stream `MAXLEN`, plus shared MinIO (internal host `minio:9000`, never `public_url`, which is `http://localhost:9000` and unreachable from the container) and Redis settings, and the run parameters `k = 10`, retry cap 3, progress window and readiness timeout (decision 1, which resolves PRD Q11). A thin gRPC client over `RagEngineService.IndexStatus` and `Retrieve` with per-call deadlines and error mapping (`UNAVAILABLE` and deadline exceeded as "unreachable", `INVALID_ARGUMENT` as a recorded error). `IndexStatus` with an empty hash list is the reachability probe and returns the fingerprint. Read-only, no write path. Tests run against an in-process fake `RagEngineService`.

### Feature 3: Eval ingestion driver (S)
Port the MinIO put + XADD pattern from `services/rag-service/src/rag/tools/ingest_file.py` into analytics: put the manifest document's bytes at `aa/bb/<hash>` in the ingestion bucket (idempotent overwrite), then XADD a schema-valid ingest event with `namespace = eval` and the given `attempts` to the recipe's ingest stream with its `MAXLEN`. The event is validated against `contracts/events/ingest_event.schema.json` in tests. The caller passes `attempts` (from the recipe's recorded attempts + 1, or analytics' last sent + 1), so the driver keeps no state. Where it dies: after the put, before XADD, leaves an object and no event; repaired because readiness sees `NOT_INDEXED` and calls the driver again with the same key and bytes (row "Analytics dies after the MinIO put, before XADD"). After XADD, a duplicate re-XADD is absorbed by the recipe's registry.

### Feature 4: Readiness loop (PREPARING) (M)
The PREPARING stage: call `IndexStatus(eval, manifest hashes)`, record the fingerprint (or fail with "recipe unreachable"), drive the ingestion of every hash not `INDEXED`, then poll until all are `INDEXED`. On `FAILED` with `retryable = true`, or `NOT_INDEXED` with no progress within the progress window, re-XADD with the recipe's recorded `attempts + 1`, capped at 3. A non-retryable failure, the cap or the readiness timeout ends the run `FAILED` with a reason built from `IndexStatus` ("corpus not indexed: 2 FAILED (CORRUPT_FILE)", "readiness timeout after N min"); no query is sent against a partial index. Writes `run.progress` (indexed / total) and the time-to-index timestamps. The readiness timeout and progress window are measured from `preparing_started_at` and `progress_changed_at` stored on `run` (Decision 18), so a restart neither resets the timeout nor re-XADDs early. Because the attempt count and the index state live in the recipe, a restart in this stage loses nothing: resume polls again (rows "Analytics dies after XADD, before readiness", "Retryable FAILED during PREPARING", "Recipe records a failure, dies before publishing the status event", "Late failure for an older attempt", "Non-retryable failure", "Recipe consumer dead, server up", "Recipe unreachable at trigger").

### Feature 5: Collect stage (COLLECTING) (S)
For each golden question without an error-free record, call `Retrieve(question, k = 10, eval, min_score = 0)`, time the call in analytics, and upsert a record with the contexts (`rank`, `text`, `doc_hash`, `score`) or the error. Questions are taken from the golden version fixed at enqueue. Each record is one upsert, so a crash leaves the records written so far and resume skips the error-free ones (rows "Analytics dies during COLLECTING", "Recipe goes down during COLLECTING"). Records with errors are retried on resume. All golden questions are retrieved, `unanswerable` included, so slice 6 has their contexts; scoring excludes them (Decision 21). After 3 consecutive `UNAVAILABLE` or deadline-exceeded errors the stage stops and the run ends `FAILED` ("recipe unreachable during COLLECTING") instead of `INCOMPLETE` with every query errored; `INVALID_ARGUMENT` on one question stays a record error (Decision 19).

### Feature 6: Retrieval scoring, ranx parity, re-scoring (M)
Score stored records under a `scorer_version` constant: Hit@k and Recall@k for k in {1, 3, 5, 10} from the one `k = 10` call, MRR, mean coverage@k, using the golden-set epic's normalization and coverage matcher with τ (start 0.8); `unanswerable` items excluded. Operational metrics: latency p50/p95, error and timeout counts, time to index. Scores are upserted on `(run_id, scorer_version, question_id)`, so scoring twice is harmless (row "Analytics dies after scoring, before COMPLETE"). Parity tests against ranx on single-chunk fixtures; ranx stays in a test-only dependency group and runtime code never imports it (E4). Re-scoring: COMPLETE runs that lack rows for the current `scorer_version` are re-scored from stored records without querying recipes (E9; trigger in decision 8). Re-scoring runs synchronously on start, before the HTTP server accepts requests, so read endpoints never see a run without current-version scores (Decision 20).

### Feature 7: Run executor, outbox dispatcher, cancel, resume (M)
The state machine that chains #4, #5 and #6 and publishes `COMPLETE` (no record errors) or `INCOMPLETE` ("M/N queries errored", Q12). One dispatcher promotes the oldest `QUEUED` run when nothing is active; it wakes on a trigger, on run end, on start and on a short poll interval. Cancel deletes a run only while it is `QUEUED`; a cancel that races a promotion loses cleanly (0 rows, `409`). On start: resume the run in `PREPARING`, `COLLECTING` or `SCORING` from stored state, fail it with "recipe config changed" if `IndexStatus` returns a different fingerprint, then continue FIFO (rows "Analytics dies with runs QUEUED", "Recipe config changes", "Two triggers race"). Every transition is a conditional update on the expected current status, so a stale executor cannot overwrite a newer state.

### Feature 8: Analytics HTTP API (M)
The PRD 6.6 API: `POST /runs {recipe}` → `202` with run id and `PREPARING` or `QUEUED` plus 1-based queue position (same run returned when the recipe already has a queued run; unknown recipe → `404`; golden set that fails `load_golden` or still holds drafts → `409 "golden set invalid: <first error>"` and no row, Decision 17); `POST /runs/{id}/cancel` (`QUEUED` removed; active or terminal → `409`; unknown or already cancelled → `404`); `GET /recipes` (configured recipes with reachability, fingerprint and latest `COMPLETE` run, plus recipes that only exist in run history, S20); `GET /runs?recipe=`; `GET /runs/{id}` (identity, status, progress, `failure_reason`, metrics under the current `scorer_version`; `fingerprint` is null and queue position is computed at read time while `QUEUED`); `GET /runs/{id}/questions` (per-question results, coverage per k, retrieved contexts). Unauthenticated and lab-only (PRD non-goals). Tests cover the "Recipe retired" row: runs stay readable after a recipe leaves the config.

### Feature 9: Analytics service in compose (S, closes slice 1b)
An `analytics` image built from `services/analytics` with uv, a compose service under the `app` profile with its own store volume, the golden set and `evals/corpus` mounted read-only, the port bound to loopback, and dependencies on Redis, MinIO and `rag-server`. Its config reaches MinIO as `minio:9000` and recipe A as `rag-server:50051`. Makefile targets for the host dev loop (`run_analytics`) and `make test` running the analytics suite. Done when the slice 1b acceptance run passes against the real stack with host Ollama: a run reaches `COMPLETE`, a second run gives identical metrics, a queued trigger runs after the active one, and cancel removes a queued run.

### Feature 10: Recipe B compose profile and multi-recipe config (M)
A `recipe-b` compose profile with `rag-consumer-b`, `rag-server-b` and their migrate step, sharing the infrastructure but with their own `deploy/config.recipe-b.toml`, own ingest stream and consumer group, own registry volume, and an index-level config difference so the fingerprint and collection names differ (S21). Recipe B is eval-only by construction: center publishes user documents only to recipe A's stream. Recipe B's status events go to the shared status stream with `namespace = eval`, which center skips (S17, from the recipe-contracts epic; this must be in place before B runs). Analytics config lists both recipes. Tests: "Two recipes ingest the same document" end to end (different collections, no point overwrites) and `GET /recipes` showing both with different fingerprints.

### Feature 11: Compare endpoint with flips and exact McNemar (M, closes slice 1c)
`GET /compare?a=&b=` over two `COMPLETE` runs: refuses with `409` and a reason when either run is not `COMPLETE` or when golden version, corpus hash or `k` differ (row "Golden set or corpus edited between runs"). Returns per-metric deltas, per-question flips per k (hit by A and missed by B, and the reverse), and the exact McNemar p-value on Hit@5 flips with the question count; other k are shown without a claim (7.4). A `same_fingerprint: true` flag is returned when both runs share a fingerprint, to catch a misconfigured recipe B (Decision 22). The McNemar test is a small runtime function (two-sided exact binomial of `b` against `n = b + c` at p = 0.5, `n = 0` gives p = 1); tests check it against `scipy.stats.binomtest` in the test-only group (ranx has no McNemar test, so it is not the reference). Read-only. Done when the headless A vs B comparison runs on the compose stack: **the JTBD is met.**

---

## Risks

- **Slice 1a must land first.** Every feature that calls a recipe needs `Retrieve`, `IndexStatus` with failure records (S24) and namespace routing. If center does not yet skip `namespace = eval` status events (S17), an eval run can mark a user document `INDEXED` or create a phantom outbox row. Gate #9's acceptance run and all of #10 on S17 being merged.
- **Readiness timing is unknown (Q11).** Starting values are decided (decision 1); the real numbers are not. The NIST PDF is the slowest document to embed on the M4. A progress window that is too short re-XADDs live work and spends attempts; one that is too long makes a dead consumer take a long time to fail. Measure in #4, then re-set the defaults.
- **Shared host Ollama.** Recipe B doubles corpus indexing time, and indexing on one recipe skews query latency on the other. One active run (S19) covers runs, but the user path on recipe A still shares Ollama with eval indexing.
- **Determinism of "identical metrics".** It depends on Qdrant returning a stable order (score ties) and Ollama giving the same query embedding on each call. If either varies, the 1b acceptance fails for reasons outside analytics. Checked first by the #0 spike (Decision 14).
- **Small golden set.** With 20–30 items, McNemar will rarely be significant for small differences. That is the expected, honest result; the API must always return the question count with the p-value. With 21 answerable items, the exact two-sided test needs at least 6 flips all in one direction for p < 0.05 (5 give p = 0.0625). If recipe A's Hit@5 is near 1.0 (measured in #0), few flips are possible at all; the owner kept recipe B as decided (Decision 16).
- **Coverage across chunk cuts.** Coverage unions per-chunk 3-grams over the top k (PRD 7.1), so split evidence still counts when both halves are retrieved. Residual bias: 3-grams that cross a cut are lost, which hits recipe B's 500-character chunks slightly more. Low; #6 and #11 should not read a small coverage drop on B as a retrieval loss without looking at the flips.
- **Executor interleavings (#7).** Promote/cancel races, stale executors and resume with the fingerprint check are the densest logic in the epic. Covered with fakes and conditional updates; medium confidence.
- **Two producers per ingest stream.** Center and analytics both XADD to recipe A's stream (accepted cost of C1). Analytics needs MinIO and Redis credentials; today these are local development defaults in `deploy/config.compose.toml`, lab only.
- **Shared ingestion bucket.** Eval objects share the `aa/bb/<hash>` keyspace with user documents. Center only deletes from the upload bucket today; any future cleanup of the ingestion bucket must not remove eval objects mid-run.

---

## Decisions (formerly open questions)

Ibrahim decided all of these on 2026-12-16, as recommended. Gate T is unchanged: each named feature's spec records its decision and lists its test cases for approval.

1. **Progress window and readiness timeout (PRD Q11, #4).** **Decided (Ibrahim, 2026-12-16):** make both configurable, start with a 10 min progress window and a 45 min readiness timeout, measure the NIST PDF's indexing time on the M4 (moved from #4 to the #0 spike by Decision 14), then set the window to about 2× the slowest document and the timeout to about 1.5× the whole corpus. This resolves PRD Q11. **Updated (Ibrahim, 2026-12-22), from the #0 spike:** defaults are a **5 min progress window** and a **7 min readiness timeout**, still configurable. Measured on the M4 (`docs/spikes/eval-e2e-spike.md`): the slowest gap was 150.5 s (Jekyll, not NIST) and the whole corpus took 252.9 s; 2 × 150.5 s ≈ 5 min, 1.5 × 252.9 s ≈ 6.3 min rounded up to 7. Both assume one idle consumer with nothing queued ahead.
2. **Store engine (#1).** **Decided (Ibrahim, 2026-12-16):** SQLite in WAL mode, matching center, with one writer process. The spec must prove `CREATE UNIQUE INDEX one_active_run ON run((1)) WHERE ...` works in the bundled SQLite; if the constant expression is rejected, index a generated constant column instead.
3. **Migration tooling (#1).** **Decided (Ibrahim, 2026-12-16):** plain numbered SQL files and a small runner with a `schema_version` table, like center's migrations, instead of Alembic. Fewer dependencies for three tables.
4. **HTTP framework (#8).** **Decided (Ibrahim, 2026-12-16):** FastAPI with uvicorn, for request validation and an OpenAPI document the slice 1d SPA can use. Alternative: Starlette alone if image size matters.
5. **Where analytics gets the gRPC stubs (#2).** **Decided (Ibrahim, 2026-12-16):** extend `make grpc-generate` to also write Python stubs into `services/analytics/src/generated` from `protos/rag/v1/rag.proto`. Do not depend on the `rag-service` package at runtime: that would pull Groq, Ollama, Qdrant and pypdf clients into the analytics image. **Amended (Ibrahim, 2026-12-24, #2 spec D3):** stubs go in `services/analytics/src/analytics/generated/` (imported as `analytics.generated`), because the analytics dev venv already imports a top-level `generated` package from rag-service (golden group).
6. **Cancel semantics (#1, #7).** The PRD says cancel "removes" a queued run, and the status `CHECK` list has no `CANCELLED`. **Decided (Ibrahim, 2026-12-16):** delete the row with `WHERE status = 'QUEUED'`; no `CANCELLED` status and no audit row in v1. Now in PRD S19.
7. **Golden set or corpus changed on disk between enqueue and PREPARING (#7).** Golden version and corpus hash are fixed at enqueue, but analytics reads the files when the run starts. **Decided (Ibrahim, 2026-12-16):** fail the run with "golden set changed since enqueue" when the on-disk versions differ (the cheaper failure); snapshotting the golden set into the store is the alternative if this happens often.
8. **Re-scoring trigger (#6).** **Decided (Ibrahim, 2026-12-16):** on start, re-score every `COMPLETE` run that has no score rows for the current `scorer_version`; read endpoints and compare use only the current version. No re-score API in v1. `INCOMPLETE` runs are not re-scored.
9. **`/compare` parameters (#11).** PRD 6.6 does not say whether `a` and `b` are run ids or recipe names. **Decided (Ibrahim, 2026-12-16):** run ids. The slice 1d UI picks the latest `COMPLETE` run per recipe. Comparing a run with itself is allowed (no flips, p = 1) as a sanity check.
10. **What recipe B changes (#10).** **Decided (Ibrahim, 2026-12-16):** `chunk_size = 500`, `chunk_overlap = 75`, same embedding model and dimension (the shared Ollama keeps latency and embedding comparable), stream `ingest.docs.recipe-b`, consumer group `rag-recipe-b`, host gRPC port `127.0.0.1:50052`, own registry volume. The owner may prefer a different variant; any index-level change works.
11. **Source of `analytics_sha` (#9).** **Decided (Ibrahim, 2026-12-16):** a `GIT_SHA` build argument baked into the image environment; on the host dev loop, `git rev-parse --short HEAD` with a `-dirty` suffix when the tree has changes. Record it; do not refuse to run on a dirty tree.
12. **Test strategy for acceptance (#4–#11).** **Decided (Ibrahim, 2026-12-16):** unit tests against an in-process fake `RagEngineService` and a fake driver; integration tests (`-m integration`) against the compose Redis and MinIO; the acceptance runs of #9 and #11 are manual or `-m ollama` against the real stack. A compose e2e scenario for analytics is deferred, because today's stub consumer does not serve `IndexStatus` or `Retrieve`.
13. **Index time on a run that indexes nothing (#6).** A second run on an unchanged recipe finds every document already `INDEXED`. **Decided (Ibrahim, 2026-12-16):** report time to index as "already indexed" (null) for that run instead of zero, so it is not read as a fast recipe.

Decisions 14–22 come from `/spartan:think epic-3` (phases 2, 3, 5) on 2026-12-22. Ibrahim chose 14–16 and accepted the recommendations for 17–22.

14. **Spike first (#0).** **Decided (Ibrahim, 2026-12-22):** add feature 0, a determinism and timing spike, before #1 (brief above). Pre-mortem: "identical metrics" could fail for reasons outside analytics and would only surface at #9.
15. **Queue stays in v1 (#1, #7, #8).** **Decided (Ibrahim, 2026-12-22):** keep `QUEUED`, queue position, `one_queued_per_recipe` and cancel as in PRD S19. Returning `409` to a trigger during an active run was the rejected alternative.
16. **Recipe B unchanged (#10).** **Decided (Ibrahim, 2026-12-22):** keep Decision 10 (`chunk_size = 500`, `chunk_overlap = 75`) even if #0 shows recipe A near the Hit@5 ceiling.
17. **Golden set invalid at trigger (#8).** **Decided (Ibrahim, 2026-12-22):** `POST /runs` refuses with `409 "golden set invalid: <first error>"` when the golden set fails `load_golden` or still holds drafts, and creates no row.
18. **Readiness timers survive restart (#1, #4).** **Decided (Ibrahim, 2026-12-22):** store `preparing_started_at` and `progress_changed_at` on `run`; the readiness timeout and progress window are measured from them.
19. **Recipe down during COLLECTING (#5, #7).** **Decided (Ibrahim, 2026-12-22):** after 3 consecutive `UNAVAILABLE` or deadline-exceeded errors, stop and end the run `FAILED` ("recipe unreachable during COLLECTING"). This is the concrete trigger for PRD 8's `COLLECTING → FAILED` edge. `INVALID_ARGUMENT` on one question stays a record error.
20. **Re-score before serving (#6, #8).** **Decided (Ibrahim, 2026-12-22):** re-scoring on start runs synchronously before uvicorn accepts requests (25 questions per run, milliseconds); no "rescoring" state.
21. **Unanswerable items are collected (#5, #6).** **Decided (Ibrahim, 2026-12-22):** every golden question gets a record; only answerable ones are scored. Slice 6 (abstention) needs their contexts.
22. **API defaults (#8, #11).** **Decided (Ibrahim, 2026-12-22):** cancel of a terminal run → `409`, of an unknown or already cancelled run → `404`; `GET /runs` has no pagination in v1; `/compare` returns `same_fingerprint: true` when both runs share a fingerprint.

**Verified 2026-12-22 (Decision 2):** `CREATE UNIQUE INDEX one_active_run ON run((1)) WHERE status IN ('PREPARING','COLLECTING','SCORING')` works in host SQLite 3.54.1: a second active row fails with `UNIQUE constraint failed`, a `QUEUED` row is accepted. #1 re-checks it in the analytics image's SQLite.

**v2 (explicitly out of this epic):** compose e2e scenario for analytics, re-score API, `CANCELLED` status and audit row, golden set snapshot in the store, pagination on `GET /runs`, cancel of an active run, auth.

---

## Notes

- **Not re-planned here:** the `services/analytics` uv package, golden item schema, normalization and coverage matcher, τ, corpus manifest and `lint` belong to `rag-eval-golden-set`; the proto, Python registry, collections, fingerprint and center S17 belong to `rag-eval-recipe-contracts`. Features here import them.
- **Superseded sources:** the rev 1 harness epics, specs and plans were read for ideas only and removed on 2026-12-16; PRD rev 3.1 wins.
- **uv conventions:** follow `services/rag-service/pyproject.toml` (Python ≥ 3.13, `dependency-groups` for dev, pytest markers `integration` and `ollama`, `-m 'not integration and not ollama'` by default). ranx and scipy go in a test-only group.
- **Run stages:** `QUEUED → PREPARING → COLLECTING → SCORING → COMPLETE | INCOMPLETE`, with `FAILED` from `PREPARING` or `COLLECTING` (PRD section 8). Only `COMPLETE` runs are shown as results or compared.
- **Credentials:** the MinIO and Redis credentials analytics needs are the local development defaults from `docker-compose.yml`. Anything beyond a laptop must take them from the environment or a secrets manager.
- **Section 10 rows (slices 1b–1c) to features:**

| Row | Feature |
|---|---|
| Analytics dies after the MinIO put, before XADD | #3, #4 |
| Analytics dies after XADD, before readiness | #4, #7 |
| Retryable `FAILED` during `PREPARING` | #4 |
| Recipe records a failure, dies before publishing the status event | #4 |
| Late failure for an older attempt arrives after a newer one | #4 (attempt taken from the recipe's record) |
| Non-retryable failure | #4 |
| Recipe consumer dead, server up | #4 |
| Recipe unreachable at trigger | #2, #4 |
| Analytics dies during `COLLECTING` | #5, #7 |
| Recipe goes down during `COLLECTING` | #5, #7 |
| Analytics dies after scoring, before `COMPLETE` | #6, #7 |
| Two triggers race | #1, #7, #8 |
| Analytics dies with runs `QUEUED` | #7 |
| Recipe config changes (new fingerprint) | #7, #10 |
| Recipe retired | #8 (runs stay readable; retiring a registered service, PRD Q3, is deferred) |
| Analytics service down | slice 1d (center proxy), out of scope |
| Golden set or corpus edited between runs | #11 (and #7, decision 7) |

- **Next steps:** `/spartan:spec eval-spike` (#0) first, then `/spartan:spec analytics-store` and the other features in table order. Per PRD section 0.4, each spec lists its test cases for owner approval before any test code is written.
