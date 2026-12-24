# Spec: Retrieval scoring, ranx parity, re-scoring (SCORING)

**Created**: 2026-12-24
**Status**: done
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-retrieval-e2e`, feature 6
**Source**: epic brief #6, Decisions 8, 13, 20, 21; PRD rev 3.1 sections 7.1, 7.2, 8 steps 4–5 and "Re-scoring", E2, E3, E4, E9; section 10 row "Analytics dies after scoring, before `COMPLETE`"; `docs/spikes/eval-e2e-spike.md` section 3 (ceiling: Hit@5 = 18/21, τ has no effect between 0.6 and 0.9); #5 spec A1 and A4 (outcome pattern, `contexts_json` shape)
**Size**: M (1–2 days)

---

## Problem

A run that reaches `SCORING` has stored records, but no code turns them into metrics. #7 cannot chain COLLECTING to COMPLETE, #8 has no metrics to show, and #11 has no per-question hits to flip. A change to the matcher or to τ has no way to update old runs (E9).

## Goal

A scoring stage and a metrics summary in `services/analytics`. Done when:
- `Scorer.score(run, items)` writes one score row per error-free answerable record under the current `scorer_version`, in one transaction, and returns `Scored` or `Abandoned`. It never moves the run's status (same rule as #4 D4 and #5 A1).
- `summarize(run, score_rows, records)` returns the run metrics of PRD 7.1 and 7.2 with no I/O.
- `rescore_complete_runs(store, golden, tau)` re-scores every `COMPLETE` run that lacks rows for the current `scorer_version` and whose golden version is on disk. It skips and logs the others.
- Recall@k and MRR equal ranx's output on single-chunk fixtures (epic success criterion).
- The approved test list passes, and the existing 995 tests stay green.

## User stories

1. **As the builder of #7 (owner or coding agent)**, I want one call, `score(run, items)`, that writes all per-question score rows in one transaction and returns `Scored` or `Abandoned`. #7 then applies `SCORING → COMPLETE | INCOMPLETE` from the records, and every status edge stays in one place.
2. **As the builder of #8 and #11**, I want one pure function that turns a run's score rows and records into run metrics: Recall@1/3/5/10, MRR, mean coverage@k, p50/p95 latency, error and timeout counts, and time to index. The API and compare then never compute metrics on their own.
3. **As the eval operator**, when the scorer, the matcher or τ changes, I want old `COMPLETE` runs re-scored on start, before the API serves anything (Decision 20). I want Recall@k and MRR to match ranx on fixtures, so I can trust the numbers.

## Owner decisions (Q&A 2026-12-24)

- **D1 — Scope as drafted.** The problem, the user stories and the out-of-scope list are as drafted by the agent.
- **D2 — Skip and log runs whose golden set is gone.** Only one golden file exists (`evals/golden.jsonl`), and the store keeps no copy (a snapshot is v2). `rescore_complete_runs` re-scores only `COMPLETE` runs whose `golden_version` equals the on-disk golden set's version. It logs a WARNING for each run it skips. A skipped run keeps the rows of its old scorer version. #8 and #11 read only the current version, so that run shows as "not scored under the current scorer". The next start tries it again.
- **D3 — A composed `scorer_version`.** `scorer_version(tau) = f"s{SCORER_VERSION}-m{MATCHER_VERSION}-tau{tau!r}"`, for example `s1-m1-tau0.8`. Bumping the scorer code, bumping the matcher, or editing `[matcher].tau` each triggers a re-score on the next start. `tests/test_scorer_version.py` pins a hash of the per-question metrics on fixed inputs. It fails when the metric logic changes without a `SCORER_VERSION` bump, the same pattern as `test_matcher_version.py`.
- **D4 — Score only error-free answerable records.** An errored question gets no score row, because an error is not a retrieval miss. `unanswerable` items get no score row either (Decision 21). Run metrics use the scored questions as the denominator. The summary also reports `scored`, `errored` and `excluded` counts. `INCOMPLETE` runs are never compared or shown as results, so their metrics are for diagnosis only.
- **D5 — Run metrics are computed on read.** The pure function `summarize(...)` in `src/analytics/score.py` is called by #8 and #11. No run-level aggregate is stored and there is no migration, so there is no extra write path to make crash-safe and no aggregate that goes stale after a re-score.

**Agent defaults (approved by the owner 2026-12-24):**
- **A1 — Ks.** `KS = (1, 3, 5, 10)`. A run is scored at every k in `KS` with `k <= run.k`, so with `run.k = 10` that is all four, from the one stored `Retrieve` (PRD 7.1). `run.k < 1` is impossible (`CHECK (k > 0)`).
- **A2 — Per-question `metrics_json`.** `{"coverage": {"1": c1, "3": c3, …}, "first_hit_rank": r | null, "hit": {"1": 0|1, …}, "rr": 1/r | 0}`. It is written with `json.dumps(…, sort_keys=True, separators=(",", ":"))`. Coverage is the matcher's `best_coverage_at_k` over the item's evidence passages, as an unrounded float. `hit` is `coverage >= τ` (the matcher's `hit_at_k`). `first_hit_rank` is the matcher's `first_hit_rank` over all stored chunks (at most `run.k`), so `rr` is MRR@`run.k`. Equal records give equal bytes, which is the 1b "identical metrics" criterion.
- **A3 — Recall@k = mean Hit@k.** Under E2 any one evidence passage counts, so per question Recall@k equals Hit@k. The run's Recall@k is the mean of `hit[k]` over scored questions. The summary calls it `recall`, the PRD's word; #11 flips on the per-question `hit`.
- **A4 — Chunks from records.** `contexts_json` is parsed, sorted by `rank`, and each `text` becomes a matcher `Chunk` (`prepare_chunk`). Zero hits (`"[]"`) is a valid record: coverage 0, no hit, `rr = 0`. A record that is not valid JSON, or whose ranks are not `1..n`, raises `ScoreDataError` (a `ValueError`) naming the run and question. Store data is analytics' own output, so this is a bug, not a run outcome.
- **A5 — Outcomes.** `ScoreOutcome = Scored | Abandoned`, as frozen dataclasses. `Scored(scored: int, errored: int, excluded: int)` gives the counts for logging and tests. `Abandoned` is #4's class, reused: `upsert_scores` returned `False` because the run left `SCORING`/`COMPLETE` under another writer. There is no `Failed`: scoring reads only stored data, so it has no external failure (PRD 8 has no `SCORING → FAILED` edge). There is no `Stopped`: one transaction of about 25 rows takes milliseconds.
- **A6 — Input checks (caller bugs → `ValueError`).**
  - `run.status` is not `SCORING` or `COMPLETE`.
  - `items` is empty, item ids repeat, or `golden_version(items) != run.golden_version`. This is Decision 7's version, checked where the evidence is used.
  - No item is answerable, because a run with zero score rows would be re-scored on every start.
  - An answerable item has no record. #7 enters `SCORING` only after `Collected`, which means every item has one.

  Records whose `question_id` is not in `items` are ignored.
- **A7 — Writes.** Exactly one `Store.upsert_scores(run.id, scorer_version, rows)` per call: all rows or none (an existing transaction). Scoring twice writes the same rows again, which is harmless (the PRD row "Analytics dies after scoring, before `COMPLETE`"). Rows of other scorer versions are left alone.
- **A8 — `summarize` fields.** It returns a frozen `RunMetrics`:
  - `ks`. (Amended at build, 2026-12-24: no `scorer_version` field. `ScoreRow` carries no version and `summarize` takes none; the caller picks the rows with `Store.scores(run_id, scorer_version(tau))` and knows it.)
  - `scored`: the score rows.
  - `errored`: records with an error.
  - `timeouts`: errored records whose text holds `": DEADLINE_EXCEEDED:"`, the code field of `str(RecipeError)`. A test builds the text from a real `RecipeUnreachable`.
  - `excluded`: error-free records with no score row, that is unanswerable items.
  - `recall: dict[int, float] | None` and `mean_coverage: dict[int, float] | None`.
  - `mrr: float | None`. `None` when `scored == 0`, never 0, so an all-errored run is not read as a recipe that retrieves nothing.
  - `latency_p50_ms` and `latency_p95_ms`: over error-free records, unanswerable included, because latency is operational. Linear interpolation (`statistics.quantiles(…, n=100, method="inclusive")`); one record gives its own value, zero gives `None`.
  - `time_to_index_s`: `all_indexed_at - first_xadd_at` in seconds. `None` when either is null, which covers "already indexed" (Decision 13).

  `summarize` checks that every score row carries the `ks` it reports. Mixed ks raise `ScoreDataError`.
- **A9 — Re-score report.** `rescore_complete_runs` returns `RescoreReport(rescored: list[int], skipped: list[int], failed: list[int])` and logs one line per run:
  - INFO for a rescored run.
  - WARNING for a skipped run, which is D2 or `Abandoned`.
  - ERROR with the traceback for a failed run, which is a `ScoreDataError` or `ValueError`.

  A failed run does not stop the loop, and it does not crash start. It is retried on the next start. The function is synchronous, and #8 calls it before uvicorn accepts requests (Decision 20). It holds no lock: S19's single analytics process is the only writer.
- **A10 — ranx stays test-only.** Add a new dependency group `parity = ["ranx>=…"]` with the floor pinned at plan time, and add it to `default-groups`, so `make test` runs the parity tests. An image builds without it (#9). `tests/test_score_imports.py` fails if any module under `src/analytics` imports `ranx` (E4).
- **A11 — Config.** No new keys. τ is `[matcher].tau` (the same value lint uses). The ks are a code constant, like the matcher's N.
- **A12 — Logging.** One INFO line per `score()` call with the run, the scorer version and the counts. Question text and contexts are not logged.

## Requirements

### Must have

**Scoring** (`src/analytics/score.py`, new):
- `SCORER_VERSION = "1"`, `KS = (1, 3, 5, 10)` and `scorer_version(tau: float) -> str` (D3).
- `Scorer(store, tau)` with `score(run: Run, items: Sequence[GoldenItem]) -> ScoreOutcome` (A2–A7, D4).
- `summarize(run: Run, score_rows: Sequence[ScoreRow], records: Sequence[Record]) -> RunMetrics` (A8, D5). It is pure: no store, no clock.
- `rescore_complete_runs(store, golden: GoldenSet, tau: float) -> RescoreReport` (D2, A9). It uses `Store.complete_runs_missing_scores(scorer_version(tau))`.
- `ScoreDataError(ValueError)` (A4).
- Reuse `readiness.Abandoned`, and the matcher's `prepare_passage`, `prepare_chunk`, `best_coverage_at_k`, `hit_at_k` and `first_hit_rank`. Add no new matching logic, so `MATCHER_VERSION` is unchanged.

**Tests and tooling:**
- `parity` dependency group with ranx (A10), `tests/test_scorer_version.py` (D3), `tests/test_score_imports.py` (A10).

**Docs:**
- `services/analytics/README.md`: a short SCORING paragraph after the COLLECTING paragraph in "Service config (epic 3)". It covers what is scored, the scorer version format, the re-score rule and skip, and that `summarize` metrics are computed on read.

### Nice to have
- None.

### Out of scope
- Status transitions: #7 applies `SCORING → COMPLETE | INCOMPLETE` and builds "M/N queries errored" (A5, as #4 D4).
- HTTP endpoints and the call to `rescore_complete_runs` before uvicorn: #8.
- Flips and McNemar: #11.
- τ tuning: the spike showed τ has no effect on Hit@5 between 0.6 and 0.9.
- Re-scoring `INCOMPLETE` runs (Decision 8). A re-score API (v2).
- Snapshotting the golden set into the store (v2, D2).
- Judged metrics (slice 6).
- Pruning score rows of old scorer versions.

## Data Model

No change. It uses `score` from #1 (`0003_create_score.sql`) through `Store.upsert_scores`, which is fenced to `SCORING` or `COMPLETE`. It reads `record` through `Store.records`, and `run` through `Store.complete_runs_missing_scores` and the `Run` timestamps.

Per-question `metrics_json` example (`run.k = 10`, first hit at rank 3, τ = 0.8):

```json
{"coverage":{"1":0.12,"10":1.0,"3":0.95,"5":0.95},"first_hit_rank":3,"hit":{"1":0,"10":1,"3":1,"5":1},"rr":0.3333333333333333}
```

## API Changes

None. There is no HTTP API yet (#8). The internal Python API is `Scorer.score`, `summarize`, `rescore_complete_runs` and `scorer_version` above.

## UI Changes

None.

## Edge Cases

1. **Analytics dies after scoring, before `COMPLETE`** (PRD row). The rows are committed. Resume in `SCORING` calls `score()` again, which rewrites the same rows. #7 then publishes.
2. **Analytics dies during `score()`.** The transaction rolls back and no rows exist. Resume scores again.
3. **A record with an error.** No score row. It counts in `errored`, and in `timeouts` if its code is `DEADLINE_EXCEEDED` (D4, A8).
4. **An unanswerable item.** No score row, counted in `excluded`. Its latency still counts towards p50/p95 (A8).
5. **Zero hits.** Coverage 0 at every k, no hit, `rr = 0`, `first_hit_rank = null` (A4).
6. **Fewer than `k` hits** (for example 4 hits at k = 10). Coverage at 5 and 10 uses all 4 chunks, and the matcher slices safely.
7. **Every answerable record errored** (an `INCOMPLETE` run). `upsert_scores` with no rows succeeds. `summarize` gives `recall`, `mrr` and `mean_coverage` as `None`, not 0 (A8).
8. **Golden set moved on** (D2). The re-score skips the run with a WARNING, and the run's old-version rows stay.
9. **τ edited in config** (D3). A new `scorer_version`, so every `COMPLETE` run on the current golden set is re-scored on the next start.
10. **A corrupt `contexts_json`.** `ScoreDataError`. During a re-score it is logged at ERROR and the loop moves on (A9).
11. **A stale scorer.** The run left `SCORING` (for example #7 already published, and a second executor scores). That is impossible for `COMPLETE`, which is terminal, but the fence still holds: `upsert_scores` returns `False`, so the outcome is `Abandoned` and nothing is written.
12. **A run that indexed nothing.** `first_xadd_at` is null, so `time_to_index_s` is `None` (Decision 13).
13. **Two runs with identical records.** Byte-identical `metrics_json` and an equal `RunMetrics` (the 1b criterion).

## Testing Criteria

Unit tests use a real temporary SQLite store (Decision 12), store helpers from `tests/store/store_helpers.py` to put runs into `SCORING` or `COMPLETE`, and hand-built records. There is no recipe fake and no clock. Test list approved by the owner 2026-12-24 (PRD 0.4).

### Per-question scoring (A2, A4, D4)
- **S1** Evidence in the chunk at rank 3 → `hit = {1:0, 3:1, 5:1, 10:1}`, `first_hit_rank = 3`, `rr = 1/3`, and coverage per k as the matcher gives.
- **S2** Two evidence passages, the second retrieved at rank 1 → hit at every k (any one counts, E2).
- **S3** Evidence split across ranks 2 and 4, each half below τ alone → no hit at k = 1 or 3, hit at k = 5 (union of chunks, PRD 7.1).
- **S4** Zero hits (`"[]"`) → coverage 0, no hit, `rr = 0`, `first_hit_rank = null` (edge 5).
- **S5** 4 hits at `run.k = 10` → ks 5 and 10 use all 4 chunks (edge 6).
- **S6** Records stored out of rank order are sorted by `rank` before scoring.
- **S7** An errored record and an unanswerable item get no score row. `Scored(scored, errored, excluded)` counts match (edges 3, 4).
- **S8** `metrics_json` is compact with sorted keys. Two runs with identical records give byte-identical rows (edge 13).
- **S9** `run.k = 5` → ks are `(1, 3, 5)` only (A1).

### Writes and outcomes (A5, A7)
- **W1** Scoring twice gives the same rows and no duplicates (edge 1).
- **W2** Rows of another scorer version on the same run are left untouched.
- **W3** Run not in `SCORING`/`COMPLETE` at write time (moved by another writer after the check) → `Abandoned`, no rows (edge 11).
- **W4** All rows or none: a failure during the write (forced through a store double that raises mid-`executemany`) leaves no rows (edge 2).
- **W5** Every answerable record errored → `Scored(scored = 0, …)`, no rows, no error (edge 7).

### Input guards (A6, A4)
- **G1** Status `COLLECTING` → `ValueError`.
- **G2** Empty items, duplicate ids, or a `golden_version` mismatch → `ValueError`.
- **G3** No answerable item → `ValueError`.
- **G4** An answerable item with no record → `ValueError`.
- **G5** Invalid JSON, or ranks `[1, 3]` in `contexts_json` → `ScoreDataError` naming the run and the question (edge 10).
- **G6** A record whose question is not in `items` is ignored.

### Version (D3)
- **V1** `scorer_version(0.8) == "s1-m1-tau0.8"`. A different τ gives a different string.
- **V2** Pinned hash of per-question metrics on fixed inputs (`test_scorer_version.py`). It fails when the logic changes without a `SCORER_VERSION` bump.

### Summary (A3, A8, D5)
- **M1** Recall@k is the mean of `hit[k]`, MRR is the mean of `rr`, and mean coverage@k is the mean of `coverage[k]`, on 3 hand-computed questions.
- **M2** `scored = 0` → `recall`, `mrr` and `mean_coverage` are `None` (edge 7).
- **M3** `errored`, `timeouts` and `excluded` counts. The timeout text is built from a real `RecipeUnreachable(code="DEADLINE_EXCEEDED")`, and an `UNAVAILABLE` error is not a timeout.
- **M4** p50/p95 over error-free records only, unanswerable included. Values match `statistics.quantiles(method="inclusive")` on 5 latencies, a single record gives its own value, and zero records give `None`.
- **M5** `time_to_index_s` is the difference in seconds. `None` when `first_xadd_at` or `all_indexed_at` is null (edge 12).
- **M6** Score rows with mixed ks → `ScoreDataError`.

### ranx parity (E4, epic criterion)
- **P1** A fixture of 6 questions with one evidence passage each, every passage inside exactly one chunk, and first-hit ranks of 1, 2, 3, 5, 10 and none. Recall@1/3/5/10 equals ranx `hit_rate@k` and `recall@k` (one relevant chunk per question), and MRR equals ranx `mrr@10`, to 1e-12.
- **P2** The same check with fewer than 10 hits for some questions.
- **P3** No module under `src/analytics` imports `ranx` (`test_score_imports.py`).

### Re-scoring (D2, A9, Decision 8)
- **R1** A `COMPLETE` run with rows only under an old version, on the current golden version → rescored, rows under the new version, old rows kept.
- **R2** A `COMPLETE` run on a different golden version → skipped, WARNING logged (captured at WARNING and asserted present), no new rows (edge 8).
- **R3** An `INCOMPLETE` run, a `FAILED` run, and a `COMPLETE` run already scored under the current version → not touched.
- **R4** A corrupt record in one run → that run is in `failed`, ERROR logged, and the next run is still rescored (edge 10).
- **R5** A τ change → every eligible `COMPLETE` run is rescored (edge 9).
- **R6** An empty store → empty report, no error.

## Dependencies

- #1 analytics store (`upsert_scores`, `records`, `complete_runs_missing_scores`): done.
- #5 collect stage (`contexts_json` format, records): done.
- Golden-set epic: matcher (`MATCHER_VERSION = "1"`), `GoldenItem`, `GoldenSet`, `golden_version`: done.
- #4 `readiness.Abandoned`: done.
- ranx (new, test-only `parity` group). It must install on Python 3.13; the plan checks this first.
- Consumers: #7 calls `score()`; #8 calls `rescore_complete_runs()` before serving and `summarize()` on read; #11 reads per-question `hit` and `summarize()`.
