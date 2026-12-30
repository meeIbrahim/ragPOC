# Plan: Analytics API additions for the UI

**Spec**: `.planning/specs/eval-ui-api.md`
**Epic**: `rag-eval-ui`, feature 2
**Created**: 2026-12-30
**Status**: planned (Gate 2 passed 2026-12-30)

---

## Stack

Python analytics service: FastAPI routes in `services/analytics/src/analytics/api/`, pytest under `services/analytics/tests/`. Center, web and Kotlin are untouched.

## Facts checked while planning (2026-12-30)

- `GET /recipes` already returns `{"recipes": [...]}`, and `GET /runs` returns `{"runs": [...]}` (`api/app.py`). A top-level `current_golden_version` is therefore additive. The spec's D4 was revised to that during planning.
- Acceptance scripts read `recipes["recipes"]`, `probe_error` and `failure_reason` only for messages (`scripts/acceptance/slice_1b.py`, `recipe_b.py`). No script asserts exact reason text.
- `/compare` doesn't embed `failure_reason` (`compare._identity`). Only its error `detail` needs sanitising, and the global error handler covers that.
- Contexts are stored as JSON dicts with `rank`, `text`, `doc_hash` and `score`. `views.parse_contexts` already parses them into dicts.
- `matcher.normalize_spans`, `grams` and `N` exist and are tested (`tests/test_normalize_spans.py`). `Manifest.by_hash()` exists and `Document.title` is a string.
- `Store.runs_in_status(*statuses)` and `ACTIVE` (`store/models.py`) are enough for `active_run`, so no new store method is needed.
- Unanswerable items have `type == UNANSWERABLE` and empty `evidence`.

## Plan decisions

- **PD1: No store change.** `active_run` comes from one `runs_in_status(PREPARING, COLLECTING, SCORING, QUEUED)` call per `/recipes` request. Per recipe, the active run wins and otherwise it's the oldest queued one. Queue positions reuse `EvalService.queue_positions()`.
- **PD2: Spans live in a new pure module, `src/analytics/spans.py`.** It exposes `matched_spans(text: str, evidence_texts: Sequence[str]) -> list[list[int]]`. Evidence grams are the union of `grams(normalize(e))`. Tokens come from `normalize_spans(text)`. Runs of consecutive marked tokens merge into `[start_of_first, end_of_last]`. Standard library and `matcher` only, with no `rag` import, like `matcher.py`. `MATCHER_VERSION` is untouched.
- **PD3: The sanitiser is a pure module, `src/analytics/api/sanitise.py`.** It exposes `sanitise(text: str | None, recipe: str, endpoint: str | None) -> str | None`.
  - The port is the part of `endpoint` after its last `:`, when that part is all digits.
  - Replaced in order: the literal endpoint, `ipv6:[…]:PORT`, `ipv4:<dotted>:PORT`, `[…]:PORT`, and `<host>:PORT`. The host pattern is `[A-Za-z0-9][A-Za-z0-9.-]*` and must not follow `[\w.:-]`. Every pattern ends with `(?!\d)` after PORT.
  - With no port, only the literal endpoint is replaced. With a null or empty endpoint, the text is returned unchanged.
  - The recipe name is inserted literally (a replacement function, not a template string), so `\1`-style names are safe (Z4).
  - `sanitise_all(text, recipes)` applies it for each configured recipe, in config order.
- **PD4: Where sanitising runs.**
  - `views.run_view` sanitises `failure_reason` with `run.recipe_name` and `run.endpoint`, so every run view is covered: `POST /runs`, `GET /runs`, `GET /runs/{id}`.
  - `views.recipe_entry` sanitises `probe_error` with the configured recipe's endpoint.
  - The `ApiError` handler in `app.py` runs `sanitise_all` on `detail` against `deps.config.recipes`.
  - FastAPI's own `422` validation bodies are left alone, because they echo request input, not stored text.
  - The `views.py` D1 comment is updated.
- **PD5: Headline metrics reuse `summarize`.** For each `COMPLETE` item with `metrics_status == "current"`, `EvalService.list_runs` calls `summarize(run, scores, records)` and keeps `recall[5]` (when 5 is in `ks`) and `mrr`. That's 3 queries per COMPLETE run. History is tens of runs (lab-only), so this is accepted. A `ScoreDataError` becomes the existing `StoredDataUnreadable` (500).
  - `RunListItem` gains `headline: dict | None`.
  - `views.run_list_view(run, position, headline)` wraps `run_view` and adds `headline_metrics`. `run_view` itself doesn't change shape.
- **PD6: `/recipes` reuses the metrics path.** `EvalService` gets a private `_current_metrics(run) -> tuple[MetricsStatus, RunMetrics | None]`, shared by `run_detail`, `recipes` and `list_runs`. This keeps D3 in one place.
  - `recipes()` returns a `RecipesView(current_golden_version, entries)`, and the route builds `{"current_golden_version": ..., "recipes": [...]}`.
  - `current_golden_version` comes from one `load_golden` call. It is None on `SetupError`.
- **PD7: Questions view.**
  - `EvalService.questions` loads the manifest once (`load_manifest`, None on `SetupError`) and builds a `titles: dict[str, str]` from `by_hash()`.
  - `views.question_entry` gains `titles`, `evidence_texts: list[str] | None` and `excluded: bool | None`.
  - Each parsed context dict gets `title` (from `titles.get(doc_hash)`) and `matched_spans`. A context whose `text` isn't a `str` gets `matched_spans: null`, defensively. It never raises.
  - `evidence_texts` is None when `items is None` or the item has no evidence. `excluded` follows spec A7.
- **PD8: Task size.** Each task is at most 3 source files plus its own test file. This matches earlier analytics plans.
- **PD9: Planning docs commit.** With the owner's go, task 0 commits the spec, this plan, the epic row and the design doc on `rag_eval` before the worktree is created. Same as eval-proxy PD10.

## Components

| Component | Type | Purpose |
|---|---|---|
| `matched_spans` | pure function (`spans.py`) | S3 highlight ranges (D1, A6) |
| `sanitise`, `sanitise_all` | pure functions (`api/sanitise.py`) | strip internal addresses from reasons (D2, A8) |
| `EvalService._current_metrics` | service helper | one D3 rule for detail, recipes and history (PD6) |
| `EvalService.recipes` / `RecipesView` | service | `current_golden_version`, `active_run`, latest COMPLETE metrics (D3, D4, A1–A3) |
| `EvalService.list_runs` / `RunListItem.headline` | service | history headline (A4) |
| `EvalService.questions` | service | titles, spans, excluded (A5–A7) |
| `views.recipe_entry`, `run_view`, `run_list_view`, `question_entry` | JSON builders | new fields, sanitised text |
| `ApiError` handler | route layer | sanitised `detail` (PD4) |

## File locations (new)

| File | Location | Purpose |
|---|---|---|
| `spans.py` | `services/analytics/src/analytics/` | PD2 |
| `test_spans.py` | `services/analytics/tests/` | S1–S6 |
| `sanitise.py` | `services/analytics/src/analytics/api/` | PD3 |
| `test_api_sanitise.py` | `services/analytics/tests/` | Z1–Z4 |
| `test_api_errors_sanitised.py` | `services/analytics/tests/` | E1, H5 |

## Files to change

| File | What changes | Why |
|---|---|---|
| `src/analytics/api/views.py` | `run_view` sanitises; new `run_list_view`; `recipe_entry` gains identity, metrics, `active_run`, sanitised `probe_error`; `question_entry` gains `excluded`, `title`, `matched_spans`; D1 comment | spec D1–D3, A1, A3–A8 |
| `src/analytics/api/service.py` | `_current_metrics`; `RecipesView`; `recipes()` with golden version and active runs; `RunListItem.headline`; `questions()` with manifest and evidence | PD1, PD5–PD7 |
| `src/analytics/api/app.py` | `/recipes` adds `current_golden_version`; `/runs` uses `run_list_view`; the error handler sanitises `detail` | D4, A4, PD4 |
| `tests/test_api_recipes.py` | R1–R6 | spec |
| `tests/test_api_runs.py` | H1–H4 | spec |
| `tests/test_api_questions.py` | Q1–Q5 | spec |
| `tests/api_fakes.py` | helpers for a seeded manifest title and active and queued runs, only if the existing helpers don't cover them | test setup |
| `services/analytics/README.md` | new fields in the endpoint section | spec must-have |

## Tasks

TDD throughout: red test first, then code, one commit per task. Every task ends with `cd services/analytics && uv run pytest` green.

### Phase 0: Setup (owner go)

| # | Task | Files |
|---|---|---|
| 0 | With the owner's go: commit the planning docs on `rag_eval` (PD9). Then `git worktree add .worktrees/eval-ui-api -b feature/eval-ui-api rag_eval` | `.planning/**` |

### Phase 1: Pure functions (depends on 0; tasks 1 and 2 in parallel)

| # | Task | Files |
|---|---|---|
| 1 | `matched_spans` (PD2). Tests S1–S6, with S6 as a table over the real corpus documents and targeted inputs, like `test_normalize_spans.py` (`hypothesis` is not a dev dependency, so none is added) | `src/analytics/spans.py`, `tests/test_spans.py` |
| 2 | `sanitise`, `sanitise_all` (PD3). Tests Z1–Z4 plus the spec's sanitising table | `src/analytics/api/sanitise.py`, `tests/test_api_sanitise.py` |

### Phase 2: Endpoints (depends on 1 and 2; sequential, since all touch `views.py` and `service.py`)

| # | Task | Files |
|---|---|---|
| 3 | Sanitise wiring: `run_view` `failure_reason`, the `ApiError` handler `detail`, the D1 comment (PD4). Tests H5, E1 | `api/views.py`, `api/app.py`, `tests/test_api_errors_sanitised.py` |
| 4 | `_current_metrics` refactor (PD6). `run_detail` uses it with no behaviour change; the existing `test_api_runs.py` / `test_api_views.py` must stay green unchanged | `api/service.py` |
| 5 | `/recipes`: `RecipesView`, `current_golden_version`, `active_run` (PD1), latest COMPLETE identity, `metrics_status` and `metrics` (D3, A1), sanitised `probe_error`. Tests R1–R6 | `api/service.py`, `api/views.py`, `api/app.py` (+ `tests/test_api_recipes.py`) |
| 6 | `/runs` headline (PD5): `RunListItem.headline`, `run_list_view`. Tests H1–H4 | `api/service.py`, `api/views.py`, `api/app.py` (+ `tests/test_api_runs.py`) |
| 7 | `/runs/{id}/questions` (PD7): titles, `matched_spans`, `excluded`. Tests Q1–Q5 | `api/service.py`, `api/views.py` (+ `tests/test_api_questions.py`, `tests/api_fakes.py` if needed) |

### Phase 3: Docs (depends on 2)

| # | Task | Files |
|---|---|---|
| 8 | README endpoint section: new fields, the sanitising rule, `current_golden_version`. Run `test_readme_table.py` if it covers the README | `services/analytics/README.md` |

### Phase 4: Verification and review (depends on 3; owner steps marked)

| # | Task | Files |
|---|---|---|
| 9 | `make test` green in the worktree (G1); code review (`phase-reviewer`); fix rounds | — |
| 10 | **Owner:** make sure no other stack holds ports 8080/8090. In the worktree: `make stack`, then run the epic 3 acceptance scripts (`scripts/acceptance/slice_1b.py`, `slice_1c.py`, `recipe_b.py` as their READMEs say) (G2). Spot-check `curl :8090/recipes`, `/runs` and `/runs/{id}/questions` for the new fields and for no IP in any reason. Record the results in the build notes below | (build notes) |
| 11 | **Owner go:** merge `--no-ff` into `rag_eval`, `make test` on the merge, epic row 2 → done, memory update. Teardown: `make demo-reset` in the worktree | `.planning/epics/rag-eval-ui.md`, this plan |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---|---|---|
| A | 1, 2 | Separate new modules with no shared files |

| Sequential | Depends on | Why |
|---|---|---|
| 3 | 2 | uses `sanitise` |
| 4 | 3 | same files; a refactor before the new readers |
| 5 | 4 | uses `_current_metrics` |
| 6 | 5 | same files; uses `_current_metrics` |
| 7 | 1, 6 | uses `matched_spans`; same files |
| 8 | 7 | documents final shapes |
| 9–11 | 8 | verification on the finished branch |

## Testing plan (spec IDs → tasks)

| Spec test | Layer | Task | Edge case covered |
|---|---|---|---|
| S1–S6 | pure (spans) | 1 | 10 |
| Z1–Z4 | pure (sanitise) | 2 | 9 |
| H5, E1 | API | 3 | 9 (wired) |
| R1 | API | 5 | 2 |
| R2, R3 | API | 5 | D3, stale scores |
| R4 | API | 5 | 4 |
| R5 | API | 5 | D2 resolved address |
| R6 | API | 5 | 6 |
| H1–H2 | API | 6 | A4 |
| H3 | API | 6 | 5 |
| H4 | API | 6 | 11 |
| Q1 | API | 7 | A5, A6 |
| Q2 | API | 7 | 1 |
| Q3 | API | 7 | 3 |
| Q4 | API | 7 | 7, 8 |
| Q5 | API | 7 | 7 |
| G1 | full suite | 9 | 12 |
| G2 | live acceptance | 10 | 12 |

Data layer: no store change (PD1), so there are no new store tests. Existing store tests run in G1. UI tests: not applicable (#3–#7).

## Gate 2

**Architecture**
- [x] Follows the existing analytics pattern: thin routes (`app.py`) → `EvalService` → `Store`; pure JSON builders in `views.py`; pure helpers beside `matcher.py`.
- [x] Each layer calls only the one below. Routes don't touch the store, and views have no store or clock.
- [x] New files sit with their peers (`spans.py` by `matcher.py`, `sanitise.py` in `api/`).

**Task breakdown**
- [x] All changed files listed; all new files listed with locations.
- [x] Tasks are small: at most 3 source files plus a test (PD8).
- [x] Dependencies explicit; parallel group A marked.

**Testing**
- [x] Data layer: no change, existing suite in G1.
- [x] Business logic: S, Z, `_current_metrics` regression (task 4).
- [x] API: R, H, Q, E.
- [x] UI: n/a.
- [x] All 12 spec edge cases are mapped in the table above.

## Build notes

- 2026-12-30: worktree `.worktrees/eval-ui-api`, branch `feature/eval-ui-api` from `540a95e` (planning docs on `rag_eval`). Baseline analytics suite 1323 passed.
- Tasks 1–8 done: `a322fa6` (spans, sanitiser), sanitise wiring, `70656fa` (endpoints), `2c37138` (README). `make test` green; analytics 1393 passed.
- Review round 1 (`phase-reviewer`): NEEDS CHANGES. Fixed: URL-encoded IPv6 leak; error `detail` mislabelled between recipes on one port (compose has `rag-server:50051` and `rag-server-b:50051`); bare host in DNS errors; port-less endpoint boundaries; `normalize_spans` self-check failure now costs one highlight, not a 500; tests for each. Owner: sanitise per-question `error` too; keep the `/recipes` 500 on corrupt scores (spec D5).
- Gotcha: the `:` in a shared lookbehind blocked gRPC's `dns:host:port` target form; `ipv4:`/`ipv6:` are handled by earlier alternatives instead.
- Review round 2: PASS. Open LOW items, accepted for now:
  - (1) a port-less dotted name like `rag-a.internal` is not replaced, a consequence of the prefix guard; compose hosts have no domain suffix.
  - (2) with an IP endpoint, `ipv4:127.0.0.1:50051` becomes `ipv4:A` (cosmetic, nothing leaks).
  - (3) `ipv4:`/`ipv6:` forms have no left boundary (harmless).
  - (4) `question_entry` skips sanitising `error` when `recipe` is None; its only caller always passes it.
- Live G2 (2026-12-30, `make stack-b` in the worktree, analytics sha `ac4265f`). The first attempt stopped at setup (exit 2): `GROQ_API_KEY` was not in the agent's shell, so the rag servers crash-looped. The owner restarted with `GROQ_API_KEY="$GROQ" make stack-b`. Results:
  - `slice_1b` PASS (run 1 `time_to_index_s` 380.9, scored 21, MRR 0.617; identical metrics; queue and cancel).
  - `recipe_b` PASS (run 5, `time_to_index_s` 465.8, MRR 0.466; no point overwrites).
  - `slice_1c` PASS (McNemar Hit@5 p = 1.0, n = 21).
  - Spot-checks: `/recipes` has `current_golden_version` and per-recipe `active_run` null; `latest_complete_run` is `current` with R@5 0.857 (A MRR 0.617, B 0.466). Every `/runs` item has `headline_metrics`. `/runs/5/questions`: 25 questions, 4 `excluded: true` (the unanswerable items), all 250 contexts have a title, 65 have spans, 40 null (the unanswerable items' contexts). A sample span covers the evidence text in "Kubernetes documentation: Pods". While the servers were down, probe errors read `last error: UNKNOWN: A: Failed to connect…` with no IP.
- Gotcha: a hand-made worktree has no `GROQ_API_KEY`. The live stack must be started by the owner with the key.
