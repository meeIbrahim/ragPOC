# Spec: Compare endpoint with flips and exact McNemar

**Created**: 2026-12-29
**Status**: done (merge 2370d97)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-retrieval-e2e`, feature 11 (**closes slice 1c; the JTBD is met**)
**Source**: epic brief #11, Decisions 8, 9, 12, 20, 22; PRD rev 3.1 section 6.6 (`GET /compare`), section 7.4 (comparison), E4, E8, C5, user story U2, section 10 row "Golden set or corpus edited between runs"; #0 spike note for #11 (`docs/spikes/eval-e2e-spike.md`); #6 spec D2 (skipped re-scores); #8 spec D3 (`metrics_status`), A6, A7; #10 build notes (A and B tie on Hit@5, 18/21 each)
**Size**: M (1–1.5 days)

---

## Problem

Recipe A and recipe B can both reach `COMPLETE` on the compose stack (#10), but nothing puts two runs side by side. Reading two `GET /runs/{id}` outputs by hand gives metric differences with no per-question view and no significance test. On 21 answerable questions, a small difference is usually noise, and without a test the first A vs B comparison invites reading noise as signal (E8, C5). Slice 1c and the JTBD ("compare two recipes fairly and decide on numbers") stay open until this exists.

## Goal

- `GET /compare?a=<run id>&b=<run id>` on two comparable `COMPLETE` runs returns, in one call: both runs' identity, per-metric values and deltas (B − A), per-question flips for every k, and the exact McNemar p-value on Hit@5 with the question count.
- It refuses with `409` and a reason when the runs cannot be compared fairly: either run is not `COMPLETE`, golden version, corpus hash or `k` differ, or either run lacks scores under the current scorer version.
- The McNemar function is a small runtime function and matches `scipy.stats.binomtest` (test-only) on a table of `(b, c)` cases.
- The headless A vs B comparison runs on the compose stack through a repeatable acceptance script. **JTBD met.**

## User stories

1. **As the eval owner**, I want `GET /compare?a=1&b=2` to show Recall@k, MRR, mean coverage, latency and time to index for both runs with B − A deltas, so I can see what changed between two recipes in one place.
2. **As the eval owner**, I want to see per k which questions A hit and B missed, and the reverse, with each side's first-hit rank, so I can tell a real retrieval change from a rank shuffle and know which questions to inspect in `/runs/{id}/questions`.
3. **As the eval owner**, I want the exact McNemar p-value on Hit@5 with the question count, so I never call B "better" on a difference the test cannot separate from noise (PRD 7.4, U2).
4. **As the eval owner**, I want `/compare` to refuse runs scored against a different golden set, corpus or `k`, or not scored under the current scorer version, so an unfair comparison is never shown.
5. **As the builder of slice 1d**, I want a stable JSON shape in the OpenAPI document, so the compare view in the SPA renders it without extra calls.

## Owner decisions (Q&A 2026-12-29)

- **D1 — Each flip carries the question id, its text and both first-hit ranks.** A flip entry is `{id, question, a_first_hit_rank, b_first_hit_rank}`. `question` comes from the on-disk golden set when its version equals the runs' version, else it is null (as #8 A9). Counts per direction are given next to the lists. Retrieved contexts are not embedded; they stay on `GET /runs/{id}/questions`.
- **D2 — Stale scores refuse with `409`.** If either run has no score rows under the current `scorer_version`, `/compare` answers `409 "run <n> has no scores under the current scorer version <v>"`. There is no fallback to an older or shared version (Decision 8). This happens when the golden file on disk moved on, so the re-score on start skipped the run (#6 D2), or when a re-score failed on malformed data.
- **D3 — Deltas cover retrieval and operational metrics.** Recall@k, MRR, mean coverage@k, latency p50 and p95, and time to index. Each is reported as `{a, b, delta}` with `delta = b − a`. A delta is null when either side is null, for example time to index on an "already indexed" run (Decision 13).
- **D4 — Live acceptance is a stdlib script with fresh runs.** `scripts/acceptance/slice_1c.py`, with helper tests, runs against `make stack-b`. It triggers A, then B, waits for both to reach `COMPLETE`, then checks `/compare` (L1–L6 below). Both indexes already exist after #10, so a run takes about 10 minutes.

**Agent defaults (open for owner veto):**

- **A1 — Where the code lives.** A new pure module `analytics/compare.py` holds `mcnemar_exact(b, c)` and the comparison builder (no store, no clock, no I/O). `EvalService.compare(a_id, b_id)` loads runs and scores and calls the builder. `app.py` adds a thin `GET /compare` route. No store write, no migration, no new store method: `get_run`, `scorer_versions`, `scores` and `records` already exist.
- **A2 — The McNemar function.** `mcnemar_exact(b, c) -> float`. With `n = b + c`, `p = min(1, 2 · Σ_{i=0}^{min(b,c)} C(n, i) / 2^n)`, computed with `math.comb` integers and one final division, so it is exact up to the float conversion. `n = 0` gives `1.0`. A negative count raises `ValueError`. This is the two-sided exact binomial test of `b` against `n` at p = 0.5 (PRD 7.4). Because p = 0.5 is symmetric, it equals `scipy.stats.binomtest(b, n, 0.5).pvalue`.
- **A3 — Flips per k.** For every k in `run_ks(k)` (1, 3, 5, 10 at `k = 10`): `a_only` holds the questions with `hit[k] = 1` in A and `0` in B, and `b_only` holds the reverse. `a_only_count` and `b_only_count` are given too. Lists are in golden order when the on-disk golden version equals the runs' version, else in `question_id` order.
- **A4 — McNemar only on Hit@5.** The response has one `mcnemar` block for k = 5: `{k: 5, n_questions, a_only, b_only, discordant, p_value}`, where `n_questions` is the number of scored (answerable) questions. Other k get flips with no p-value ("shown without a claim", PRD 7.4). If `run_ks(k)` has no 5 (a run with `k < 5`), `mcnemar` is null and `mcnemar_absent_reason` says `"primary k 5 not scored at k = <k>"`.
- **A5 — Check order and messages.** All failures use `{"detail": ...}` (#8 A6).
  1. `a` and `b` are required positive integers. Missing or non-integer → `422` (FastAPI). Zero, negative or above `2**63 − 1` → `404 "run <n> not found"`, as #8.
  2. Each run exists, `a` checked first → `404 "run <n> not found"`.
  3. Each run is `COMPLETE`, `a` first → `409 "run <n> is <STATUS>; only COMPLETE runs are compared"`.
  4. `golden_version`, `corpus_hash` and `k` are equal. Otherwise `409 "runs are not comparable: <field> differs (<a value> vs <b value>)"`. Every differing field is named, joined with `"; "`, in the order golden_version, corpus_hash, k.
  5. Each run has rows under the current `scorer_version`, `a` first → `409` per D2.
  6. Both runs scored the same question ids. Two `COMPLETE` runs on one golden version always do, so a difference is a data bug: `500 "stored scores unreadable for runs <a>, <b>: scored question sets differ (<n> only in a, <m> only in b)"`, logged at ERROR, as #8 A10. Malformed `metrics_json` gives the #8 A10 `500`.
- **A6 — Self-compare and same-recipe compare are allowed.** `a = b` gives deltas of 0, empty flips, `p_value` 1.0 and `same_fingerprint: true` (Decision 9). Two runs of the same recipe can be compared, for example to check run-to-run determinism.
- **A7 — `same_fingerprint`.** It is `true` when both runs' stored fingerprints are equal and non-null (Decision 22). It is a flag, not a refusal: comparing a recipe with itself is legitimate (A6), but on an A vs B request it points to a misconfigured recipe B.
- **A8 — `analytics_sha` is not a comparability field.** Runs taken by different analytics builds can be compared. Both shas are returned, so a reader can see when they differ. Scores always come from the current scorer version, which already pins matcher, τ and scoring code.
- **A9 — scipy stays test-only.** `scipy` is added explicitly to the `parity` dependency group. It is already locked at 1.18.1 through ranx, so the lock gains no new package. The containment test (`tests/test_score_imports.py` style) is extended: importing `analytics.compare` and `analytics.api.app` loads neither `scipy` nor `ranx`.
- **A10 — Numbers are not rounded.** Values and deltas are the floats `summarize` gives; `p_value` is the float from A2. Rounding is the SPA's job (slice 1d).
- **A11 — Query parameters, not path parameters.** `GET /compare?a=&b=` as written in PRD 6.6; this matches the global query-parameter rule too.

## Requirements

### Must have

- `analytics/compare.py`: `mcnemar_exact` (A2) and a pure builder that takes two runs, their current-version score rows and records, and the optional golden items, and returns the response body (A3, A4, D1, D3).
- `EvalService.compare(a_id, b_id)` with the checks in A5, in that order.
- `GET /compare?a=&b=` in `create_app`, in the OpenAPI document, with the response shape below.
- Unit, service and HTTP tests (Testing Criteria). `scipy` in the `parity` group, McNemar reference tests marked to skip cleanly when the group is absent, as the ranx parity tests do.
- `scripts/acceptance/slice_1c.py` with helper tests in `scripts/acceptance/test_slice_1c.py`, reusing `slice_1b.py` helpers by import (as `recipe_b.py` does) (D4).
- The live acceptance run on `make stack-b` passes and its output is recorded in the plan's build notes.
- Epic success criteria for #11 ticked; slice 1c marked closed.

### Nice to have

- `make accept-1c` or a documented one-line command in `docs/demo.md` for the acceptance script.
- A short "how to read a compare" note in `docs/demo.md`: p-value with n, the Hit@5 ceiling on golden v1 (B can only be shown worse, spike note).

### Out of scope

- The compare view in the SPA and the center `/eval/compare` proxy (slice 1d).
- Picking the latest `COMPLETE` run per recipe by name (Decision 9: the slice 1d UI does that; the API takes run ids).
- McNemar or any claim on k other than 5, multiple-testing correction, confidence intervals, effect sizes.
- Judged-metric comparison and the CI gate (slice 6).
- Comparing `INCOMPLETE` runs, or comparing on a shared older scorer version (D2).
- Comparing more than two runs.
- Growing the golden set so B can be shown better (golden v2, separate epic).
- Caching compare results: the call is milliseconds on 25 questions.

## Data Model

No change. `/compare` reads `run`, `score` (current `scorer_version` only) and `record` (latencies, through `summarize`).

## API Changes

### `GET /compare?a=1&b=2` → `200`

```json
{
  "a": {"id": 1, "recipe": "A", "fingerprint": "f1…", "analytics_sha": "e51c389", "finished_at": "2026-12-29T10:00:00.123456Z"},
  "b": {"id": 2, "recipe": "B", "fingerprint": "f2…", "analytics_sha": "e51c389", "finished_at": "2026-12-29T10:06:00.654321Z"},
  "golden_version": "g…",
  "corpus_hash": "c…",
  "k": 10,
  "scorer_version": "s1-m1-tau0.8",
  "same_fingerprint": false,
  "n_questions": 21,
  "metrics": {
    "recall_at": {
      "1":  {"a": 0.476, "b": 0.238, "delta": -0.238},
      "3":  {"a": 0.762, "b": 0.667, "delta": -0.095},
      "5":  {"a": 0.857, "b": 0.857, "delta": 0.0},
      "10": {"a": 0.905, "b": 0.905, "delta": 0.0}
    },
    "mrr": {"a": 0.617, "b": 0.466, "delta": -0.151},
    "mean_coverage_at": {"1": {"a": 0.5, "b": 0.3, "delta": -0.2}, "3": {}, "5": {}, "10": {}},
    "latency_p50_ms": {"a": 210.0, "b": 205.0, "delta": -5.0},
    "latency_p95_ms": {"a": 240.0, "b": 237.0, "delta": -3.0},
    "time_to_index_s": {"a": null, "b": null, "delta": null}
  },
  "flips": {
    "1": {
      "a_only_count": 5,
      "b_only_count": 0,
      "a_only": [{"id": "k8s-static-pod-restart", "question": "…", "a_first_hit_rank": 1, "b_first_hit_rank": 3}],
      "b_only": []
    },
    "3": {}, "5": {}, "10": {}
  },
  "mcnemar": {"k": 5, "n_questions": 21, "a_only": 0, "b_only": 0, "discordant": 0, "p_value": 1.0},
  "mcnemar_absent_reason": null
}
```

Numbers are illustrative (B's recall and MRR are from the #10 build notes; ellipses stand for the same shape). Run identity is a subset of the #8 run view. Per-k maps use string keys (#8 A7). `first_hit_rank` is null when the question has no hit within the run's `k`.

### Errors

| Case | Status | `detail` |
|---|---|---|
| `a` or `b` missing or not an integer | `422` | FastAPI validation list |
| Run id ≤ 0, > 2**63 − 1, or unknown | `404` | `run <n> not found` |
| Run not `COMPLETE` | `409` | `run <n> is <STATUS>; only COMPLETE runs are compared` |
| Golden version, corpus hash or `k` differ | `409` | `runs are not comparable: golden_version differs (g1 vs g2); k differs (10 vs 5)` |
| No rows under current scorer version | `409` | `run <n> has no scores under the current scorer version <v>` |
| Scored question sets differ, or `metrics_json` malformed | `500` | `stored scores unreadable for run(s) …` |

## UI Changes

None in this feature. The slice 1d SPA renders this response; PRD 7.4 requires the UI to state the p-value and the question count and never say "better" without both.

## Edge Cases

1. **Golden set or corpus edited between runs (section 10).** Runs enqueued under different golden versions or corpus hashes → `409` naming the field (A5 step 4).
2. **Golden file on disk moved on after both runs.** Both runs share a golden version, but the re-score on start skipped them (#6 D2), so they have no current-version rows. If τ or the matcher changed too → `409` per D2. If only the golden file changed and the runs keep current-version rows, compare works with `question: null` in flips and `question_id` order (D1, A3).
3. **Self-compare.** `a = b` → `200`, deltas 0, no flips, `p_value` 1.0, `same_fingerprint: true` (A6, Decision 9).
4. **Recipe B misconfigured as a copy of A.** `same_fingerprint: true` on an A vs B request; the reader sees it (A7).
5. **Tie on Hit@5 (the expected v1 live result).** `discordant` 0 → `p_value` 1.0, with flips still listed for k = 1 and 3 where A leads.
6. **Balanced flips.** `b = c` → `p_value` 1.0 (the formula clips at 1).
7. **The ceiling.** Recipe A hits 18/21 at k = 5, so B can win at most 3 Hit@5 flips; the best p for B is 0.25. B can only be shown significantly worse (6 or more losses, p ≤ 0.03125). The API reports it as is; the demo note explains it.
8. **A run of a retired recipe.** Its `COMPLETE` runs stay comparable; only run ids are needed (S20).
9. **Run is `QUEUED` or active while compared.** `409` naming the status (A5 step 3). The acceptance uses this as L4.
10. **`k < 5`.** Flips for the ks that exist, `mcnemar: null`, `mcnemar_absent_reason` set (A4).
11. **Time to index null on one side** ("already indexed", Decision 13). That delta is null; nothing is computed from a null.
12. **Different analytics builds.** Compared; both shas shown (A8).
13. **Corrupt stored scores.** `500` naming the run, logged at ERROR; other endpoints unaffected (A5 step 6).

## Testing Criteria

Unit tests build runs, score rows and records in memory (`tests/score_fakes.py` style). Service and HTTP tests use FastAPI `TestClient` on `create_app` with a real `Store` on a temp file and the #8 fakes (`tests/api_fakes.py`). The test list awaits owner approval (Gate T).

### McNemar (A2)
- **N1** `mcnemar_exact(0, 0) == 1.0`; `(3, 0) == 0.25`; `(5, 0) == 0.0625`; `(6, 0) == 0.03125`; `(4, 2) == 0.6875`; `(10, 3) == 0.09228515625`. Exact float equality (the values are dyadic).
- **N2** Symmetry: `mcnemar_exact(b, c) == mcnemar_exact(c, b)` for all `0 ≤ b, c ≤ 30`.
- **N3** `b = c` gives 1.0 for `b` in 0..30; the result is never above 1.
- **N4** A negative `b` or `c` raises `ValueError`.
- **N5** Reference (parity group, skipped when scipy is absent): for every `0 ≤ b, c ≤ 40` with `n > 0`, `mcnemar_exact(b, c)` equals `scipy.stats.binomtest(b, b + c, 0.5).pvalue` within `1e-12` relative.
- **N6** Containment: in a subprocess, importing `analytics.compare` and `analytics.api.app` leaves `scipy` and `ranx` out of `sys.modules` (A9).

### Builder (A3, A4, D1, D3)
- **B1** Two runs with known per-question `hit` maps: `a_only` and `b_only` per k hold exactly the expected ids, counts match the list lengths, and `a_only_count − b_only_count` equals `n_questions × (recall_a − recall_b)` at every k.
- **B2** Flip entries carry `question` and both `first_hit_rank` values from the score rows; a question with no hit within k shows `null` rank on that side.
- **B3** Golden items given: lists in golden order. Golden items absent: `question: null`, `question_id` order.
- **B4** Metrics: every value equals `summarize(...)` for that run. `delta = b − a` for each. A null side gives a null delta (time to index).
- **B5** `mcnemar` uses the k = 5 flip counts and `n_questions` = scored count; `discordant = a_only + b_only`; `p_value = mcnemar_exact(...)`.
- **B6** Run `k = 3`: flips for "1" and "3" only, `mcnemar: null`, `mcnemar_absent_reason == "primary k 5 not scored at k = 3"`.
- **B7** Self-compare: all deltas 0.0, all flip lists empty, `p_value` 1.0, `same_fingerprint: true`.
- **B8** `same_fingerprint`: equal non-null → true; different → false.

### Service and HTTP (A5, A6, D2)
- **V1** Two comparable `COMPLETE` runs in the store → `200` with the full shape: top-level keys, string per-k keys, `scorer_version` = current.
- **V2** `a` or `b` missing, or `a=abc` → `422`. `a=0`, `a=-1`, `a=2**63` → `404 "run <n> not found"`. Unknown id → `404`; both unknown → the message names `a`.
- **V3** `a` is `QUEUED`, `PREPARING`, `INCOMPLETE` or `FAILED` → `409` naming the status; when both fail, `a` is named.
- **V4** Golden version differs → `409` naming `golden_version` and both values. Corpus hash and `k` both differ → one message naming both, in order.
- **V5** One run has rows only under `s1-m1-tau0.7` while τ = 0.8 → `409 "run <n> has no scores under the current scorer version s1-m1-tau0.8"` (D2).
- **V6** Scored question sets differ (a row deleted in the fixture) → `500` naming both runs, ERROR log captured and asserted. Malformed `metrics_json` → `500` naming the run.
- **V7** `a = b` → `200` per B7 (Decision 9).
- **V8** Two runs of the same recipe → `200`; a run of a recipe no longer in config → `200` (S20).
- **V9** Different `analytics_sha` → `200`, both shas in the body (A8).
- **V10** The route appears in `GET /openapi.json` with parameters `a` and `b`, both required integers.
- **V11** No writes: the store file's `run`, `record` and `score` row counts are unchanged after compare calls.

### Acceptance helpers (D4)
- **S1** The pure check that compares a `/compare` body with two `/runs/{id}` bodies passes on a consistent fixture and names the first mismatch on a broken one (recall, delta sign, flip count vs recall difference, `n_questions`).
- **S2** The p-value check recomputes McNemar from the k = 5 counts in the script (stdlib only) and flags a mismatch.
- **S3** Argument parsing and the step/exit-code layout follow `slice_1b.py` (`EXIT_OK`, `EXIT_FAIL`, `EXIT_SETUP`); an analytics URL that does not answer gives `EXIT_SETUP`.

### Live acceptance (L, needs `make stack-b` and host Ollama; manual, results in build notes)
- **L1** Trigger A, then B. While B is `QUEUED` or active, `/compare?a=<A>&b=<B>` → `409` naming B's status.
- **L2** Both reach `COMPLETE`. `/compare?a=<A>&b=<B>` → `200`: `same_fingerprint: false`, `n_questions = 21`, every metric value equals the one in `GET /runs/{id}`, flip counts agree with each run's Recall@k per S1, and `p_value` matches S2.
- **L3** `/compare?a=<A>&b=<A>` → no flips, `p_value` 1.0, `same_fingerprint: true`.
- **L4** `/compare?a=<A>&b=<B>` and `?a=<B>&b=<A>` are mirrors: deltas negate, `a_only` and `b_only` swap, `p_value` equal.
- **L5** Recorded for the epic: Hit@5 of each, flips per k, the p-value with n. Expected on golden v1: a tie or near-tie at k = 5, A ahead at k = 1 and on MRR (#10 notes).
- **L6** The script exits 0 and prints a one-screen summary: per-metric a / b / delta, flips per k, and "McNemar Hit@5: p = <p>, n = 21 (<a_only> vs <b_only> discordant)".

## Dependencies

- **Code:** #6 `summarize`, `scorer_version`, `run_ks`, `question_scores`, `ScoreDataError`; #8 `EvalService`, `create_app`, `run_view` fields, error mapping, `SQLITE_MAX_INT`; golden loader (`load_golden`) for question text and order; store reads `get_run`, `scorer_versions`, `scores`, `records`.
- **Acceptance:** #10 `make stack-b` and recipe B; `scripts/acceptance/slice_1b.py` helpers (`urllib_http`, `wait_terminal`, exit codes).
- **Packages:** `scipy` added explicitly to the `parity` group (already in the lock via ranx). No runtime package.
- **Consumers:** slice 1d (center `/eval/compare` proxy, SPA compare view).
- **Branch:** `feature/eval-compare` from `rag_eval`, worktree `.worktrees/eval-compare` (plan's call). Live run as compose project `eval-compare` per the #9/#10 pattern (owner runs `make down` on ragpoc first, `make demo-reset` in the worktree after).
