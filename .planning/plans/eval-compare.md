# Plan: Compare endpoint with flips and exact McNemar

**Spec**: .planning/specs/eval-compare.md
**Epic**: `rag-eval-retrieval-e2e`, feature 11 (closes slice 1c)
**Created**: 2026-12-29
**Status**: done (merge 2370d97)
**Branch**: `feature/eval-compare` from `rag_eval` (`fd8ef33`), worktree `.worktrees/eval-compare`

Running `/spartan:plan` is taken as the owner's approval of the spec's test list (N/B/V/S/L) and agent defaults A1–A11, the same as for #9 and #10.

---

## Stack

Neither Kotlin nor Next.js. This is Python in `services/analytics` (uv, Python 3.13, FastAPI, pytest) and a stdlib acceptance script in `scripts/acceptance/`. The global Micronaut/React rules do not apply. Repo conventions apply: TDD, `-W error`, and only the tests listed in the spec.

## Facts checked while planning (2026-12-29)

- **F1** `EvalService` (`api/service.py`) already has what compare needs: `_run(run_id)` (404 on an invalid or unknown id, using `SQLITE_MAX_INT`), `_scorer_version()`, `_golden_items_for(run)` (golden items in file order, or None when the on-disk version differs) and `_unreadable_scores`. `Store.scorer_versions`, `scores` and `records` exist. No store change.
- **F2** `score.summarize(run, rows, records)` gives `RunMetrics` and `score.question_scores(run, row)` parses one row with the same checks; both raise `ScoreDataError` naming the run and question. `run_ks(k)` gives the ks. `views.metrics_view` maps `RunMetrics` to the JSON keys the deltas use.
- **F3** The ranx containment guard is AST-based (`tests/test_score_imports.py`, `ranx_imports(root)` + a planted-import self-test). The ranx parity tests import ranx unconditionally; `parity` is a default group.
- **F4** `scipy` 1.18.1 is already in `uv.lock` as a ranx dependency. Reference values were checked against `binomtest` while writing the spec (N1).
- **F5** `tests/api_fakes.py` gives `make_env`-based `drive(env, status, recipe)`, `make_deps`, `client_for`. `drive` takes a run through the real `Scorer`, so two driven runs have real current-version rows. `tests/score_fakes.py` gives `run_with_records` and `answerable` / `ctx` builders for hit-controlled fixtures.
- **F6** `slice_1b.py` exports `urllib_http`, `wait_terminal`, `Http`, `SetupProblem`, `CheckFailed`, `StepTimeout`, `Result`, the exit codes and `default_compose_project`. `recipe_b.py` exports `preflight_problems(recipes_view, runs_by_recipe)` and `PAIR_FIELDS`. Both are imported as top-level modules from the same folder.
- **F7** One active run globally and one queued run per recipe: triggering A then B straight away leaves B `QUEUED` while A runs. That makes the L1 refusal deterministic (PD8).
- **F8** The Makefile derives `COMPOSE_PROJECT_NAME` from the checkout folder, so `make stack-b` in `.worktrees/eval-compare` runs as project `eval-compare` with its own volumes and empty bind folders.

## Plan decisions

- **PD1 — Live run in the worktree as project `eval-compare`, from empty indexes.** This is the #9/#10 PD1 procedure: the owner runs `make down` in the main checkout, the agent runs `GROQ_API_KEY="$GROQ" make stack-b` in the worktree, and afterwards the owner runs `make demo-reset` in the worktree and restarts `ragpoc` from the main checkout. The worktree stack has no index yet, so A and B both index from scratch (about 255 s and 281 s in #10). This corrects the spec's D4 estimate ("both indexes already exist", about 10 min): expect 12–15 min, and `time_to_index_s` is non-null on both sides. The analytics image must come from the worktree, so the running `ragpoc` stack cannot be reused.
- **PD2 — `analytics/compare.py` public surface.**
  - `mcnemar_exact(b: int, c: int) -> float`.
  - `@dataclass(frozen=True) class Side: run: Run; rows: Sequence[ScoreRow]; records: Sequence[Record]`.
  - `build_comparison(a: Side, b: Side, *, scorer_version: str, items: Mapping[str, GoldenItem] | None) -> dict[str, Any]`. `items` is `_golden_items_for` output (file order, PD4).
  - `class QuestionSetMismatch(ScoreDataError)` with `only_a` and `only_b` counts.

  The builder calls `summarize` and `metrics_view` per side for values, and `question_scores` per row for hits and ranks. It does no I/O. It does not re-check status or pair fields: that is the service's job (A5 steps 1–5), and the builder trusts its caller.
- **PD3 — McNemar arithmetic.** `n = b + c`; `tail = sum(math.comb(n, i) for i in range(min(b, c) + 1))`; `return min(1.0, (2 * tail) / 2**n)`. Python's int / int true division is correctly rounded, so the result is the nearest float to the exact value. `n = 0` → `1.0` before the formula. A negative or a `bool` argument → `ValueError` (bool rejected as in `config._int`).
- **PD4 — Flip order and question text.** When `items` is given, flip lists follow its key order and `question` is the item's text. Otherwise lists are sorted by `question_id` and `question` is null. Both runs share a golden version (step 4), so one `_golden_items_for(a.run)` call serves both.
- **PD5 — Delta rule.** For each `metrics_view` key in `recall_at`, `mrr`, `mean_coverage_at`, `latency_p50_ms`, `latency_p95_ms`, `time_to_index_s`: per-k maps give `{k: {a, b, delta}}`, scalars give `{a, b, delta}`, and `delta = b − a` only when both are not None. Per-k maps from two runs with equal `k` have equal keys (`run_ks`).
- **PD6 — Service error mapping.** `EvalService.compare(a_id, b_id)` runs A5 steps 1–5 and raises `NotFound` / `Conflict` with the spec's exact messages. Step 6: `QuestionSetMismatch` → `StoredDataUnreadable("stored scores unreadable for runs <a>, <b>: scored question sets differ (<n> only in a, <m> only in b)")`; any other `ScoreDataError` → `StoredDataUnreadable(f"stored scores unreadable for runs <a>, <b>: {error}")` (the error text already names the run and question). `app.py`'s handler logs 500s at ERROR, which V6 asserts.
- **PD7 — Route.** `@app.get("/compare") def compare(a: int, b: int) -> dict[str, Any]` in `create_app`. Both are required query ints, so FastAPI gives `422` when missing or non-integer, and the route appears in `/openapi.json` (V10). A plain `def`, like every other route (#8 PD2).
- **PD8 — `slice_1c.py` steps.** Seams: `http: Http`, `clock`, `sleep`, `emit`. No docker command and no reset: the script never touches an index.
  1. Preflight: `recipe_b.preflight_problems` on `GET /recipes` and `GET /runs` (A and B configured, reachable, different fingerprints, no queued or active run). A problem → SetupProblem, exit 2.
  2. Trigger A, then B. Expect A `PREPARING` and B `QUEUED`.
  3. **L1:** `GET /compare?a=<B>&b=<A>` → `409` whose detail names run B as `QUEUED`. `a` is B, so B is checked first (A5 step 3); the result is deterministic because B cannot start while A runs (F7).
  4. Wait for A, then B, to reach `COMPLETE` (`wait_terminal`). Any other terminal status → CheckFailed, naming the `failure_reason`.
  5. **L2:** `GET /compare?a=<A>&b=<B>`, then `check_compare(body, view_a, view_b)` (S1) and `check_p_value(body)` (S2).
  6. **L3:** `?a=<A>&b=<A>` → no flips, `p_value` 1.0, `same_fingerprint` true.
  7. **L4:** `?a=<B>&b=<A>` mirrors step 5: deltas negate, `a_only` and `b_only` swap per k, `p_value` equal.
  8. **L5/L6:** print the summary (per metric a / b / delta, flips per k, `McNemar Hit@5: p = …, n = …`). `--out` writes checks, run ids and the compare body as JSON.
- **PD9 — Script McNemar.** The script cannot import `analytics` (stdlib only), so `check_p_value` recomputes the p-value with its own six-line `math.comb` function. S2 pins it to the same N1 values, so both copies are checked against one table.
- **PD10 — N6 is two tests.** (a) The AST guard in `test_score_imports.py` is generalised from ranx to a forbidden set `{"ranx", "scipy"}`, and its planted-import self-test gains a `scipy` case. (b) A subprocess test runs `python -c "import analytics.compare, analytics.api.app, sys; print(...)"` and asserts neither `scipy` nor `ranx` is in `sys.modules`, which also catches a transitive import.
- **PD11 — N5 skips cleanly.** `pytest.importorskip("scipy.stats")` at the top of the reference test module. This differs from the ranx parity tests (F3), which fail without the group; a skip is what the spec asks for.
- **PD12 — Docs and nice-to-haves.** A "Comparing two runs" section goes in `services/analytics/README.md`, next to the recipe B paragraph, not in `docs/demo.md` (the analytics README is where the API and acceptance commands already live). It covers the `curl`, the acceptance command, and how to read the result: p with n, Hit@5 as the only claim, and the v1 ceiling (B can only be shown worse). A `make accept-1c` target is not built (as #10 PD12).
- **PD13 — Epic updates after merge.** Row 11 → done, the three slice 1c criteria at lines 33–35 ticked, and "slice 1c closed".

---

## Components

| Component | Type | Purpose |
|-----------|------|---------|
| `mcnemar_exact` | Pure function | Exact two-sided McNemar p (A2, PD3) |
| `build_comparison`, `Side`, `QuestionSetMismatch` | Pure builder | Deltas, flips per k, McNemar block, identity (A3, A4, D1, D3, PD2) |
| `EvalService.compare` | Service method | A5 checks, loads runs, rows, records, golden items (PD6) |
| `GET /compare` | FastAPI route | Thin route, 422 from validation (PD7) |
| `slice_1c.py` | Acceptance script | Live L1–L6 against `make stack-b` (D4, PD8) |

## File locations (new)

| File | Location | Purpose |
|------|----------|---------|
| `compare.py` | `services/analytics/src/analytics/` | McNemar and the builder |
| `test_compare_mcnemar.py` | `services/analytics/tests/` | N1–N4 |
| `test_compare_reference.py` | `services/analytics/tests/` | N5 (scipy, skips without it) and N6 (b) subprocess |
| `test_compare_build.py` | `services/analytics/tests/` | B1–B8 |
| `test_api_compare.py` | `services/analytics/tests/` | V1–V11 |
| `slice_1c.py` | `scripts/acceptance/` | Acceptance script |
| `test_slice_1c.py` | `scripts/acceptance/` | S1–S3 |

## Files to change

| File | What changes | Why |
|------|-------------|-----|
| `services/analytics/src/analytics/api/service.py` | `compare(a_id, b_id)` | A5, PD6 |
| `services/analytics/src/analytics/api/app.py` | `GET /compare` route; module docstring drops "minus /compare" | PD7 |
| `services/analytics/pyproject.toml`, `services/analytics/uv.lock` | `scipy` in `parity` (lock: direct-dependency entry only) | A9 |
| `services/analytics/tests/test_score_imports.py` | Forbidden set `{ranx, scipy}`, planted scipy case | N6 (a), PD10 |
| `services/analytics/README.md` | "Comparing two runs" section | PD12 |
| `.planning/epics/rag-eval-retrieval-e2e.md` | Row 11, slice 1c criteria, after merge | PD13 |

---

## Tasks

### Phase 0: Setup

| # | Task | Files |
|---|------|-------|
| 0 | Commit the spec and epic row edit on `rag_eval` (owner's go). Create branch `feature/eval-compare` from `rag_eval` in worktree `.worktrees/eval-compare`. In the worktree, `cd services/analytics && uv sync`, then confirm `uv run pytest -W error` and `uv run pytest ../../scripts/acceptance -W error` are green. | — |

### Phase 1: Pure pieces (depends on 0; tasks 1 and 5 run in parallel, 2 after 1)

| # | Task | Files |
|---|------|-------|
| 1 | **McNemar (TDD).** N1–N4 red, then `mcnemar_exact` in a new `compare.py` (PD3). | `src/analytics/compare.py`, `tests/test_compare_mcnemar.py` |
| 2 | **scipy reference and containment (TDD).** Add `scipy` to `parity`, `uv lock`. N5 (PD11) and N6 (a)+(b) (PD10); N6 (a) must be red against a planted import, then green. | `pyproject.toml` + `uv.lock`, `tests/test_compare_reference.py`, `tests/test_score_imports.py` |
| 5 | **Acceptance pure helpers (TDD).** S1 and S2 red, then `check_compare(body, view_a, view_b) -> list[str]`, `check_p_value(body) -> list[str]` and the script's own `mcnemar_exact` (PD9) in `slice_1c.py`. | `scripts/acceptance/slice_1c.py`, `scripts/acceptance/test_slice_1c.py` |

### Phase 2: Builder, service, route, runner

| # | Task | Files | Depends on |
|---|------|-------|-----------|
| 3 | **Builder (TDD).** B1–B8 red, then `Side`, `QuestionSetMismatch` and `build_comparison` (PD2, PD4, PD5). Fixtures: hit-controlled runs via `score_fakes.run_with_records` + the real `Scorer`, or hand-written `ScoreRow` JSON where a test needs exact ranks. | `src/analytics/compare.py`, `tests/test_compare_build.py` | 1 |
| 4 | **Service and route (TDD).** V1–V11 red via `client_for(make_deps(env))` and `drive(...)`, then `EvalService.compare` (PD6) and the route (PD7). V5 writes rows under `s1-m1-tau0.7` with `upsert_scores` on a driven run with `score=False`. V6 deletes one score row in SQL. V11 counts rows before and after. | `api/service.py`, `api/app.py`, `tests/test_api_compare.py` | 3 |
| 6 | **Runner and CLI (TDD).** S3 red (exit codes; unreachable analytics → `EXIT_SETUP`; a fake `Http` walks steps 1–8 to PASS, and a 200 at step 3 → FAIL), then `run_acceptance_1c(...)` (PD8) and `main()` with `--base-url`, `--deadline-s`, `--out`. | `scripts/acceptance/slice_1c.py`, `scripts/acceptance/test_slice_1c.py` | 5 |
| 7 | **Docs.** README "Comparing two runs" (PD12). | `services/analytics/README.md` | 4, 6 |

### Phase 3: Live (depends on Phase 2; owner steps marked)

| # | Task | Files |
|---|------|-------|
| 8 | **Owner:** `make down` in the main checkout. **Agent, in the worktree:** `GROQ_API_KEY="$GROQ" make stack-b`, wait for health, then `python scripts/acceptance/slice_1c.py --out /tmp/slice-1c.json`, which must exit 0. Record in the build notes: run ids, the summary (L5/L6), the p-value with n, and both `time_to_index_s`. | plan build notes |
| 9 | **Agent:** `make down` in the worktree. **Owner:** `make demo-reset` in the worktree, then `GROQ_API_KEY="$GROQ" make stack` in the main checkout. After merge: PD13. | `.planning/epics/rag-eval-retrieval-e2e.md` |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---------------|-------|-----|
| A | 1, 5 | Separate files, no shared output |
| B | 2, 3 (after 1); 4 and 6 (after their deps) | Separate files, independent |

| Sequential | Depends on | Why |
|-----------|-----------|-----|
| 2 | 1 | N5 and N6 (b) import `analytics.compare` |
| 3 | 1 | Builder calls `mcnemar_exact` |
| 4 | 3 | Service calls the builder |
| 6 | 5 | Runner uses the helpers |
| 7 | 4, 6 | Documents final shape and command |
| 8–9 | 1–7 | Live stack needs the image with `/compare` |

Commits: one per task, 1 to 7 (task 0 commits only the planning docs on `rag_eval`), plus build notes with task 8.

---

## Testing plan (spec IDs → tasks)

| Spec ID | Kind | Task | Note |
|---------|------|------|------|
| N1–N4 | Unit | 1 | Values, symmetry, `b = c` → 1, negatives |
| N5 | Reference (scipy) | 2 | `binomtest` over `0 ≤ b, c ≤ 40` |
| N6 | Containment | 2 | AST guard + subprocess `sys.modules` (PD10) |
| B1–B8 | Builder unit | 3 | Flips, ranks, order, deltas, McNemar block, `k < 5`, self, fingerprint |
| V1–V11 | Service + HTTP | 4 | Shape, 422/404/409/500, self, retired recipe, sha, OpenAPI, no writes |
| S1, S2 | Script unit | 5 | Consistency and p-value checks |
| S3 | Script unit | 6 | Exit codes, step walk with fake `Http` |
| L1–L6 | Live | 8 | `make stack-b` in project `eval-compare` |

Data layer: no schema change and no new store method. V11 proves compare writes nothing. There is no UI.

Edge → test: 1 → V4; 2 → V5, B3; 3 → B7, V7, L3; 4 → B8; 5 → N1, B5, L5; 6 → N3; 7 → N1 `(3, 0)` and `(6, 0)`, README; 8 → V8; 9 → V3, L1; 10 → B6; 11 → B4; 12 → V9; 13 → V6.

---

## Gate 2

**Architecture**
- [x] Follows existing patterns: pure module + `EvalService` method + thin route, as `score.py` / #8. Script follows `slice_1b.py` / `recipe_b.py` (seams, exit codes, import reuse).
- [x] Layering: route → service → store reads + pure builder; the builder does no I/O; runtime code never imports scipy or ranx (N6).
- [x] Files in the right places: `src/analytics/`, `tests/`, `scripts/acceptance/`.

**Task breakdown**
- [x] All changed files listed (7, counting `pyproject.toml` and `uv.lock` separately).
- [x] All new files listed with locations (7).
- [x] Each task ≤ 3 files (task 2 counts the lock with `pyproject.toml`), one commit.
- [x] Dependencies explicit.
- [x] Parallel and sequential marked.

**Testing**
- [x] Data layer: no schema; no-write check V11.
- [x] Business logic: N1–N6, B1–B8, S1–S3.
- [x] API/integration: V1–V11, L1–L6.
- [x] UI: n/a (slice 1d).
- [x] Every spec edge case mapped (above).

Gate 2 passed. Not gate-reviewed.

---

## Build notes

Built 2026-12-29 in worktree `.worktrees/eval-compare`, branch `feature/eval-compare` (from `d337f82`, the planning-docs commit on `rag_eval`).

**Commits:** `9b55ba7` McNemar + scipy reference + import guard (tasks 1-2); `f33efa1` builder (task 3); `f905cce` service + route (task 4); `158ca06` acceptance helpers, runner, CLI (tasks 5-6); `7fb1ff3` README (task 7); `f5acdf9` review round 1.

**Tests:** 1323 analytics (+60) and 128 acceptance (+24), green under `-W error`.

**Deviations from the plan:**
- PD2: the builder builds `{a, b, delta}` from `RunMetrics`, not through `api.views.metrics_view`, so `compare.py` does not import the API package. V1 pins the key set to `metrics_view` (review round 1).
- PD8: the script has 7 numbered checks (preflight, trigger, L1, both COMPLETE, L2, L3, L4) plus the L6 summary; it reuses `recipe_b.preflight_problems` and `completion_problems` (`indexed=None`, no reset).
- Tests beyond the spec list, kept (owner OK 2026-12-29): identity/pair-field body test, `QuestionSetMismatch` counts, malformed-row `ScoreDataError`, a second B5 case (6 vs 0 gives 0.03125), N4 non-int/bool counts (with a matching guard in `mcnemar_exact`, beyond A2).

**Review:** round 1 NEEDS CHANGES, 1 MEDIUM: a score row without `first_hit_rank` raised `KeyError` in the builder (bare 500, no ERROR log). Fixed in `score._parse_row`: `first_hit_rank` must be int (not bool) or null, else `ScoreDataError` (so `/runs/{id}` and `/questions` are hardened too); new parametrized V6 test. LOWs: V1 drift guard added; duplicated message builder and the extra tests left. Round 2 PASS.

**Merge:** `2370d97` into `rag_eval` (local, --no-ff, not pushed); 1323 + 128 green on the merge.

**Live (task 8), compose project `eval-compare`, image `ANALYTICS_SHA=f5acdf9`, empty indexes:** `slice_1c.py --out /tmp/slice-1c.json` exit 0, checks 1-7 PASS.
- L1: `/compare?a=2&b=1` while B queued -> `409 run 2 is QUEUED; only COMPLETE runs are compared`.
- Runs: A = run 1, time_to_index 255.6 s; B = run 2, time_to_index 302.4 s (#10 measured 280.8 s; 63% of the 480 s readiness timeout).
- L5, n = 21 scored: Recall@1 0.476 vs 0.238; @3 0.714 vs 0.667; @5 0.857 vs 0.857 (18/21 each); @10 0.952 vs 0.905; MRR 0.617 vs 0.466; latency p50 200.4 vs 195.0 ms.
- Flips (A only / B only): k=1 5/0, k=3 5/4, k=5 2/2, k=10 1/0. At k=5 the tie is not concordance: A only `jekyll-trampling-payment`, `nist-target-profile-contents`; B only `k8s-pod-template-change`, `rust-copy-eligible-types`.
- **McNemar Hit@5: p = 1.0, n = 21 (2 vs 2 discordant).** No claim either way on Hit@5; A leads at k=1 and on MRR (shown without a test, PRD 7.4).
- L3 self-compare empty, L4 mirror exact.
