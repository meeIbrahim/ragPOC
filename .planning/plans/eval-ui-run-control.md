# Plan: S2 Recipe detail and run control

**Spec**: `.planning/specs/eval-ui-run-control.md`
**Epic**: `rag-eval-ui`, feature 5
**Created**: 2026-12-31
**Status**: done (merge b03e2dc)

---

## Stack

Vite + React 19 + TypeScript SPA in `services/web` (not Next.js). Vitest + Testing Library on jsdom, fake timers, `src/test/fakeFetch.ts`. `make test` runs `npm test && npm run build` for web. No server change.

## Facts checked while planning (2026-12-31)

- `api/eval.ts` already has `listRuns(recipe)`, `getRun(id)`, `triggerRun(recipe)` and `cancelRun(id)`. `evalTypes.ts` maps them to `RunListItem` (with `headlineMetrics`), `RunDetail` (with `metricsStatus`, `metrics`, `scorerVersion`) and `TriggerResult` (`created`). `isTerminal(status)` and `toRunStatus` exist. No type change is needed.
- Analytics (`api/service.py`, `store/repository.py`):
  - `GET /runs?recipe=` orders by `id DESC`, with no limit.
  - `POST /runs` returns 202. It answers 404 "recipe not configured: …", and 409 when the golden set or the corpus manifest is invalid. `created: false` means a `QUEUED` run already exists for this recipe.
  - `POST /runs/{id}/cancel` answers 404 when the run is missing, and 409 "run 9 is PREPARING; only QUEUED runs can be cancelled". A successful cancel **deletes** the row.
- `usePoll` facts:
  - `refresh()` is **dropped while a request is in flight** (`run()` returns early when `ctrl.current` is set). A history refetch asked for during the first history fetch would be lost (PD2).
  - With `isDone` true, a resume (tab back or page visible) does not fetch, and `refresh()` still fetches once.
  - A new `key` drops data during render.
- `EvalView.test.tsx` and `App.test.tsx` route tables throw on any URL they don't know. Once a recipe is selected, S2 requests `/eval/runs?recipe=…`, so both tables need that route (PD15). App T7 currently asserts "only `/eval/recipes`".
- `App.tsx` wraps the app in `LiveRegionProvider` and `ToastProvider`. `EvalView.test.tsx` renders `EvalView` bare. `useToast` and `useAnnounce` fall back to no-ops without a provider, so X and A tests must wrap.
- `tokens.md` has `--text-metric` (22px / 500 / 1.3, Plex Mono, tabular nums, added 2026-12-30), but **`tokens.css` does not declare it** (PD1).
- `styles.test.ts` bans hex colors and px other than ±1px in CSS modules. `--space-1` is 4px, so the progress bar height can use it.
- `recipeRowModel.ts` has a private 3-decimal formatter (`toFixed(3)`, `—` otherwise) (PD13).
- `RecipeList.tsx` holds the single-select listbox keyboard logic. S2 history is its third use (after `DocumentList` and `RecipeList`) (PD10).
- `InlineError({ id?, children })`, `ServiceUnavailable({ onRetry, retrying })`, `Skeleton({ className })`, `Button({ variant, busy })`, `RefreshStatus({ reason })` and `refreshReason(error)` all exist.

## Plan decisions

- **PD1: `--text-metric` lands in `tokens.css`.** `--text-metric: 500 22px/1.3 var(--font-mono);`, as approved in `tokens.md` on 2026-12-30. It is not a new token. `MetricsGrid` adds `font-variant-numeric: tabular-nums`. The progress bar is `height: var(--space-1)`.
- **PD2: `usePoll` queues one refresh.** A `refresh()` that arrives while a request is in flight sets a `pendingRefresh` flag. When that request settles (not aborted, same key), the hook runs once more, then schedules as usual. A key change or unmount clears the flag. S1 also benefits: its trigger, cancel and terminal refreshes are no longer lost. A new usePoll test covers it (U6).
- **PD3: `useRunHistory(recipe, active)`.** `usePoll((s) => listRuns(recipe, s), { key: recipe ? "runs:" + recipe : null, intervalMs: EVAL_RECIPES_POLL_MS, active, isDone: () => true })`. It fetches on key change and on `refresh()` only. `intervalMs` is unused because `isDone` always holds.
- **PD4: `useShownRun(id, active)`.** `usePoll((s) => getRun(id, s), { key: id === null ? null : "run:" + id, intervalMs: EVAL_RUN_POLL_MS, active, isDone: (r) => isTerminal(r.status) })`.
- **PD5: `useRunSelection(history, active, seedId)`**, shaped like `useRecipeSelection`.
  - `param` = `useUrlParam("run")` parsed as a positive int, else null.
  - Shown id: `seedId` when set (PD6); else `param` when history lists it; else `history[0]?.id ?? null`. Before history loads, it is `param` (the deep link is kept).
  - An effect removes a param that the loaded history doesn't list, by replace and only while `active`.
  - `pin(id)` writes `run` by replace, or removes it when `id === history[0].id` (D3). `unpin()` removes it.
  - `RecipeDetail` calls `unpin()` when the shown run's poll error has kind `notFound`. With no pin, it calls `history.refresh()` instead (a cancelled run raced the refetch).
- **PD6: Trigger seed.** `useRunActions` keeps `seed: TriggerResult | null`, set on a successful POST. While it is set, the shown id is `seed.id`. The card renders `run.data` when its id matches, else the seed through `seedDetail(seed)` (a `RunDetail` with `scorerVersion: null`, `metricsStatus: "none"`, `metrics: null`). The seed clears once history lists its id, when the recipe changes, or on `pin()`. This meets X1: the new run shows before the history refetch lands.
- **PD7: Transitions** live in `useRunTransitions(run, onChange)`. A ref holds the last `{ id, status }` seen.
  - When the same id comes back with a new status, it calls `announce(statusAnnouncement(prev, run))`.
  - If the status went from non-terminal to terminal, it also calls `history.refresh()` and `refreshRecipes()`.
  - A different id only resets the ref, so nothing is announced on first load or on a run switch (spec A9).
- **PD8: D2 watcher.** `useActiveRunChange(recipeName, activeRun, onChange)` keeps a ref `{ name, sig }` with `sig = activeRun ? id + ":" + status : "none"`. It calls `onChange` (`history.refresh`) when the name is the same and the `sig` differs. The first value per recipe only sets the ref.
- **PD9: History status override and the blocking run** are pure functions in `historyRowModel.ts`:
  - `withShownRun(items, shown)` replaces the shown run's `status`, `queuePosition`, `progress` and `failureReason` with the polled values, matched by id.
  - `blockingRun(items, activeRun)` returns `{ id, queued }`: the first non-terminal item, else S1's `activeRun`, else null. The button helper reads "Run #9 is queued" or "Run #9 is in progress".
  - `seed` is put at the head of `items` when history doesn't list it yet.
- **PD10: `useListboxNav` extracted.** A hook built from `RecipeList`'s logic: active item tracked by key, fallback to the selected item then the first, Up/Down/Home/End, Enter/Space choose, `scrollIntoView`, focus flag. It returns `{ current, active, onKeyDown, onFocus, onBlur, setActiveKey }`. `RecipeList` moves to it (L1–L4 must stay green, unchanged) and `RunHistory` uses it with key = run id and option ids `run-opt-<index>`. `DocumentList` (multi-select) is not touched.
- **PD11: Action error text.** `lib/evalErrors.ts` gains `actionErrorText(error, fallback)`. Kind `unavailable` or `network` gives "Couldn't reach the evaluation service. Try again." Any other kind gives `error.message`, except that a message matching `/^HTTP \d+$/` (the client's "no detail" fallback) gives `fallback`.
- **PD12: `formatUtc(iso)`** in `lib/time.ts`. A null or unparsable input gives "—". Otherwise it formats as `new Date(iso).toISOString()`, then `YYYY-MM-DD HH:MM:SS UTC`.
- **PD13: Shared number format.** `lib/format.ts` gets `metric3(v)` (`toFixed(3)` or `—`) and `ms(v)` ("182 ms" or "—"). `recipeRowModel.ts` imports `metric3` in place of its private copy (R tests unchanged).
- **PD14: Wiring.**
  - `EvalView` passes `RecipeDetail` its props: `recipe` (the `Recipe` object for `shown`), `currentGoldenVersion`, `active`, `refreshRecipes = recipes.refresh`.
  - `RecipeDetail` owns `useRunHistory`, `useRunSelection`, `useShownRun`, `useRunActions`, `useRunTransitions` and `useActiveRunChange`.
  - `useRecipeSelection.select(name)` writes `{ recipe: name, run: null }`.
- **PD15: Test routing.**
  - `EvalView.test.tsx` gets a small router: `/eval/recipes`, plus `/eval/runs?recipe=<name>`, which answers `{ runs: [] }` by default. Existing P tests are unchanged apart from the router.
  - S2 tests live in a new `RecipeDetail.test.tsx`. They render `EvalView` inside both providers, with a router keyed by method + URL.
  - `App.test.tsx` gets `/eval/runs?recipe=recipe-a` → `{ runs: [] }`. T7 becomes "the Evaluation tab requests only `/eval/recipes` and `/eval/runs?recipe=recipe-a`, and only while it is selected" (G1).
- **PD16: Fixtures.** `test/evalFixtures.ts` gains `wireRun(over)` (a `COMPLETE` run 7 that matches `wireLatest`), `wireRunDetail(over)` (+ `scorer_version`, `metrics_status`, `metrics`), `wireRunListItem(over)` (+ `headline_metrics`), `runsBody(items)` and `wireTrigger(over)` (+ `created`).
- **PD17: Run details state.** `RunCard` is rendered with `key={run.id}`, and `RunDetails` holds `expanded` in `useState`. A run switch collapses it; polls keep it (spec A8).
- **PD18: Badges.** `HalfCircleIcon` (a stroked circle with its left half filled) on the `Svg` wrapper. `StatusBadge` gets `complete` (`CheckIcon`, success, "Complete") and `incomplete` (`HalfCircleIcon`, error, "Incomplete"). Run `FAILED` maps to the existing `failed` kind.
- **PD19: Relative time.** `RecipeDetail` calls `useNow(EVAL_NOW_TICK_MS, active)` once and passes `now` to `toRunCard` and `toHistoryRow`.
- **PD20: Motion.** CSS transitions on `color` (stepper), `width` (progress bar) and `opacity` (metrics fade-in), with `--duration-base` / `--ease-out`. Spinners reuse `SpinnerIcon`. Reduced motion is handled by the tokens.
- **PD21: Task size.** At most 3 source files per task, plus its test file and CSS modules. One commit each.
- **PD22: Planning docs commit.** With the owner's go, task 0 commits the spec, this plan and the epic changes on `rag_eval`. It then creates worktree `.worktrees/eval-ui-run-control` on branch `feature/eval-ui-run-control`.

## Components

| Component | Type | Purpose |
|---|---|---|
| `--text-metric` | token | headline metric font (PD1) |
| `HalfCircleIcon`, `StatusBadge` (extended) | UI | `complete`, `incomplete` kinds (PD18) |
| `usePoll` (changed) | hook | queued refresh (PD2) |
| `useListboxNav` | hook | shared single-select listbox keyboard (PD10) |
| `formatUtc`, `actionErrorText`, `metric3`, `ms` | lib | UTC times, toast text, numbers (PD11–PD13) |
| `toRunCard`, `statusAnnouncement`, `seedDetail` | pure functions | every run-card rule, A9 copy (spec A8, A9, PD6) |
| `toHistoryRow`, `withShownRun`, `blockingRun` | pure functions | history rows, status override, button gate (spec A5, A7, PD9) |
| `ProgressBar` | UI component | determinate 4px bar (design §7) |
| `RunStepper`, `MetricsGrid`, `RunDetails`, `RunCard` | components | run card pieces (spec A8) |
| `RunHistory` | component | single-select history listbox (spec A7) |
| `useRunHistory`, `useShownRun`, `useRunSelection` | hooks | data and D3 selection (PD3–PD5) |
| `useRunActions`, `useRunTransitions`, `useActiveRunChange` | hooks | trigger and cancel, transitions, D2 (spec A5, A6, A9, PD6–PD8) |
| `RecipeDetail` | component | S2 panel, states, wiring (spec A4, A10, A11) |
| `EvalView` (changed) | component | mounts `RecipeDetail` (PD14) |

## New files

| File | Location | Purpose |
|---|---|---|
| `useListboxNav.ts` | `src/hooks/` | PD10 |
| `format.ts`, `format.test.ts` | `src/lib/` | PD13 |
| `runCardModel.ts`, `runCardModel.test.ts` | `src/components/eval/` | C1–C7 |
| `historyRowModel.ts`, `historyRowModel.test.ts` | `src/components/eval/` | H1–H4 |
| `ProgressBar.tsx`, `.module.css` | `src/components/ui/` | U2 |
| `RunStepper.tsx`, `MetricsGrid.tsx`, `RunDetails.tsx`, `RunCard.tsx` (+ CSS modules) | `src/components/eval/` | card |
| `RunHistory.tsx`, `.module.css` | `src/components/eval/` | history listbox |
| `RunCard.test.tsx`, `RunHistory.test.tsx` | `src/components/eval/` | U3–U5 |
| `useRunHistory.ts`, `useShownRun.ts`, `useRunSelection.ts` | `src/hooks/` | PD3–PD5 |
| `useRunActions.ts`, `useRunTransitions.ts` (also exports `useActiveRunChange`) | `src/hooks/` | PD6–PD8 |
| `RecipeDetail.tsx`, `.module.css`, `RecipeDetail.test.tsx` | `src/components/eval/` | S, X, A tests |

## Files to change

| File | What changes | Why |
|---|---|---|
| `src/styles/tokens.css` | `--text-metric` | PD1 |
| `src/components/ui/icons.tsx` | `HalfCircleIcon` | PD18 |
| `src/components/ui/StatusBadge.tsx` (+ css if a tone is needed) | `complete`, `incomplete` | PD18 |
| `src/components/ui/ui.test.tsx` | U1, U2 | spec U1, U2 |
| `src/hooks/usePoll.ts`, `usePoll.test.ts` | queued refresh, U6 | PD2 |
| `src/components/eval/RecipeList.tsx` | uses `useListboxNav` | PD10 |
| `src/components/eval/recipeRowModel.ts` | imports `metric3` | PD13 |
| `src/lib/time.ts`, `time.test.ts` | `formatUtc` | PD12 |
| `src/lib/evalErrors.ts`, `evalErrors.test.ts` | `actionErrorText` | PD11 |
| `src/test/evalFixtures.ts` | run builders | PD16 |
| `src/hooks/useRecipeSelection.ts` | `select` clears `run` | PD14, spec S10 |
| `src/components/eval/EvalView.tsx`, `.module.css` | mounts `RecipeDetail`, drops the stub | PD14 |
| `src/components/eval/EvalView.test.tsx` | router with `/eval/runs` | PD15 |
| `src/App.test.tsx` | `/eval/runs` route, T7 | PD15, spec G1 |
| `.planning/epics/rag-eval-ui.md` | row 5 → planned (now), done (end) | tracking |

## Tasks

### Phase 0: Setup

| # | Task | Files |
|---|---|---|
| 0 | Owner go: commit the spec, the plan and the epic changes on `rag_eval`. Create the worktree with `git worktree add .worktrees/eval-ui-run-control -b feature/eval-ui-run-control`. Run `npm ci` in the worktree's `services/web`. Confirm baseline `npm test` + `npm run build` are green (expect 362 tests) | planning docs |

### Phase 1: Foundations (parallel)

| # | Task | Files | Tests |
|---|---|---|---|
| 1 | `--text-metric`, `HalfCircleIcon`, `complete` / `incomplete` badges | `tokens.css`, `icons.tsx`, `StatusBadge.tsx` (+ `ui.test.tsx`) | U1 |
| 2 | `usePoll` queued refresh | `usePoll.ts` (+ `usePoll.test.ts`) | U6, existing usePoll tests |
| 3 | Extract `useListboxNav`; `RecipeList` uses it | `useListboxNav.ts`, `RecipeList.tsx` | L1–L4 unchanged, green |
| 4 | `formatUtc`, `actionErrorText`, `metric3` / `ms`, run fixtures; `recipeRowModel` imports `metric3` | `time.ts`, `evalErrors.ts`, `format.ts` (+ tests; `evalFixtures.ts`, `recipeRowModel.ts` one-line import) | PD11–PD13 unit tests, R unchanged |

### Phase 2: Models (depends on 4; 6 also on 1)

| # | Task | Files | Tests |
|---|---|---|---|
| 5 | `toRunCard`, `statusAnnouncement`, `seedDetail` | `runCardModel.ts` (+ test) | C1–C7 |
| 6 | `toHistoryRow`, `withShownRun`, `blockingRun` | `historyRowModel.ts` (+ test) | H1–H4 |

### Phase 3: Card and history UI (7 depends on 1, 5; 8 on 7; 9 on 3, 6)

| # | Task | Files | Tests |
|---|---|---|---|
| 7 | `ProgressBar`, `RunStepper`, `MetricsGrid` | 3 files + CSS modules (+ `ui.test.tsx`, `RunCard.test.tsx`) | U2, U3 |
| 8 | `RunDetails`, `RunCard` (detail line, notes, Cancel slot, identity) | 2 files + CSS (+ `RunCard.test.tsx`) | U4 |
| 9 | `RunHistory` listbox | `RunHistory.tsx` + CSS (+ `RunHistory.test.tsx`) | U5 |

### Phase 4: Hooks (10 depends on 2; 11 on 4, 5)

| # | Task | Files | Tests |
|---|---|---|---|
| 10 | `useRunHistory`, `useShownRun`, `useRunSelection` | 3 hooks | covered by S2–S7, S10 (thin wrappers) |
| 11 | `useRunActions`, `useRunTransitions` + `useActiveRunChange` | 2 hooks | covered by X1–X5, A1, S5, S7 |

### Phase 5: Panel and wiring (depends on 8–11)

| # | Task | Files | Tests |
|---|---|---|---|
| 12 | `RecipeDetail` header, states, card, history, selection, polling. `EvalView` mounts it. `useRecipeSelection.select` clears `run`. `EvalView.test` router | `RecipeDetail.tsx` (+ css), `EvalView.tsx`, `useRecipeSelection.ts` (+ `RecipeDetail.test.tsx`, `EvalView.test.tsx`) | S1–S10 |
| 13 | Run evaluation and Cancel wired, helper text, toasts, announcements | `RecipeDetail.tsx`, `RunCard.tsx` (+ `RecipeDetail.test.tsx`) | X1–X5, A1 |
| 14 | App test update | `App.test.tsx` | T7 (G1) |

### Phase 6: Gates

| # | Task | Files |
|---|---|---|
| 15 | `make test` green (web tests + build, plus the rest of the repo). `styles.test.ts` green (G2) | — |
| 16 | Review rounds (`/spartan:gate-review` or code review). Fixes go in separate commits | as needed |
| 17 | Owner visual check: headless Playwright screenshots at 1440px and 1280px on a running stack. The owner starts the stack with `GROQ_API_KEY`. Trigger a run on A and watch Preparing, then Complete; trigger B while A runs (Queued, then Cancel) | — |
| 18 | Write build notes in this plan. With the owner's go: `--no-ff` merge into `rag_eval`, `make test` on the merge, then set epic row 5, the spec and the plan to done | plan, spec, epic |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---|---|---|
| A | 1, 2, 3, 4 | separate files, no imports between them |
| B | 5, 6 | separate models |
| C | 8, 9, 10 | different files once their inputs exist |

| Sequential | Depends on | Why |
|---|---|---|
| 5 | 4 | uses `formatUtc`, `metric3`, `ms`, fixtures |
| 6 | 1, 4 | badge kinds, formatters |
| 7 | 1, 5 | badge and model output |
| 8 | 7 | card composes stepper, grid, bar |
| 9 | 3, 6 | listbox hook, row model |
| 10 | 2 | history refresh must queue |
| 11 | 4, 5 | `actionErrorText`, `statusAnnouncement` |
| 12 | 8, 9, 10, 11 | wires everything |
| 13 | 12 | actions on the wired panel |
| 14 | 12 | App hits the wired `EvalView` |
| 15–18 | 14 | gates |

TDD per task: write the listed tests first (red), then the code (green). The tests are the spec's approved list. U6 and the PD11–PD13 unit tests are plan additions that support it.

## Testing plan

| Spec test | Task | Covers |
|---|---|---|
| C1–C7 | 5 | A8 run states, metrics, lines, notes, A9 copy; edge cases 10–14, 18 |
| H1–H3 (+ H4: `withShownRun`, `blockingRun`, seed at head) | 6 | A7 rows; A5 gate; edge case 17 (accessible name holds the full reason) |
| U1 | 1 | badges |
| U2, U3 | 7 | progress bar a11y, stepper `aria-current` |
| U4 | 8 | run details disclosure |
| U5 | 9 | history listbox |
| U6 (plan) | 2 | queued refresh: one extra fetch after the in-flight one settles; none after a key change |
| S1–S4, S10 | 12 | A2, A10 states, D3 pin/unpin, deep links; edge cases 1, 9 |
| S5, S6 | 12 | A3 polling, terminal refetch, tab pause; edge case 15 |
| S7 | 12 | D2; edge cases 7, 8 |
| S8, S9 | 12 | A4 header, A10 errors; edge cases 2, 3, 15 |
| X1–X5 | 13 | A5, A6; edge cases 4, 5, 6, 16 |
| A1 | 13 | A9 |
| G1 | 12, 14 | existing P tests with the router; App T7 |
| G2 | 15 | tokens only |

No data layer, business logic or API tests apply: the feature is UI-only, and the client and mappers are covered by #3 (C, M tests). Business rules are tested as pure functions (C, H).

## Gate 2

- [x] Follows existing patterns: models like `recipeRowModel.ts`, listbox like `RecipeList` (now through `useListboxNav`), data through `usePoll`, URL through `urlState`, toasts and announcements through the existing providers
- [x] Layers: components → hooks → `api/eval.ts`; no component calls `fetch`
- [x] Components in `components/eval`, shared UI in `components/ui`, hooks in `hooks`, helpers in `lib`
- [x] All new and changed files listed
- [x] Tasks small (≤ 3 source files), dependencies and parallel groups marked
- [x] Data layer / API tests: not applicable (UI-only); business logic as pure-function tests; UI tests planned
- [x] Every spec edge case mapped to a test

## Build notes (2026-12-31)

- Branch `feature/eval-ui-run-control` from 5cea5bb. Commits: eefd10f (foundations: badges, queued refresh, `useListboxNav`, formatters, fixtures), 9e434eb (models), fe800bc (card, stepper, metrics grid, run details, history listbox), 51c48fa (`RecipeDetail` wiring, test routers), a8db21c (review round 1).
- Web: 36 files and 462 tests (baseline 362), `npm run build` OK, `make test` green.
- **Deviation: P9 rewritten.** The #3 test asserted a refresh during a request is dropped; PD2 changes that, so it is now P9/U6 plus "a key change drops a queued refresh".
- **Deviation: `RecipeDetail` keyed by recipe name.** A recipe switch remounts S2 (spec A11). `useRunActions` checks a mounted ref after each await: a late trigger or cancel still toasts and refreshes S1, but leaves the URL and history alone (test X6).
- **Small additions:** `withShownRun` also overrides `finishedAt`; a cancel error with no better text reads "Couldn't cancel the run. Try again."; `lib/format.ts` has `seconds1`; fixtures have `wireActiveDetail`; `HEADLINE_K` and `withoutCreated` live in `api/evalTypes.ts`; `toEvalError` is exported from `api/eval.ts`.
- **Review round 1: PASS, 2 MEDIUM, 7 LOW.**
  - MEDIUM: a failed history refetch after data never retried, yet showed "retrying". `useRunHistory` now retries every `EVAL_HISTORY_RETRY_MS` (10 s, new in `limits.ts`) while active and visible (test S9b).
  - MEDIUM: the trigger seed stayed in state after history listed it. New `useShownRunRecovery` clears it then, and owns the 404 recovery (seed, then pin, then history refetch); the card choice moved to a `card()` render function (test X7; X7 also passes through the 404 path alone, so it checks behaviour, not the mechanism).
  - LOW, fixed: `prev` reset when the shown run is missing (no announcement after a failed switch, `useRunTransitions.test.tsx`); shared `toEvalError`, `HEADLINE_K`, `withoutCreated`; dead `aborted` branches removed; history columns use CSS subgrid instead of spacing-token width sums; X5 asserts an exact refetch count.
  - LOW, accepted: after a run ends, S1's `active_run` change can refetch history once more than A3's "once" (documented in `useActiveRunChange`). Rows with a null run id would share a key (hypothetical; ids come from SQLite).
- **Review round 2: PASS, no new issues.** Subgrid alignment can't be checked in jsdom; the visual check covers it.
- **Mutation checks:** disabling the trigger seed fails X1, disabling the D2 watcher fails S7, disabling the history retry fails S9b.
- **Extra tests beyond the approved list:** U6, S9b, X6, X7, the `useRunTransitions` reset test, and unit tests for `format`, `formatUtc`, `actionErrorText`.
- **Patterns worth reusing in #6 and #7:** queued refresh in `usePoll` (PD2); optimistic seed run until history lists it (PD6); shown id derived on render from seed, URL pin and history, with the URL synced after (PD5); render functions, not nested components, inside a component with stateful children.
- **Gotcha:** `npm run build` (tsc -b) type-checks test files too; vitest does not. Run the build before committing a new test file.
