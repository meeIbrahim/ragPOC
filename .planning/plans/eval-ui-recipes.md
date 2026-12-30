# Plan: S1 Recipes list

**Spec**: `.planning/specs/eval-ui-recipes.md`
**Epic**: `rag-eval-ui`, feature 4
**Created**: 2026-12-30
**Status**: done (merge 7dffb81)

---

## Stack

Vite + React 19 + TypeScript SPA in `services/web` (not Next.js). Vitest + Testing Library on jsdom, fake timers, `src/test/fakeFetch.ts`. `make test` runs `npm test && npm run build` for web. No server change.

## Facts checked while planning (2026-12-30)

- `EvalView({ active })` is mounted by `App` inside the Evaluation tabpanel with `active={view === "eval"}`. It renders `TwoPanelLayout` with a "Recipes" section (carrying a placeholder `data-active`) and a "Recipe details" section with the nothing-selected copy. `EvalView.module.css` has `.panel`, `.heading`, `.empty`.
- `usePoll` runs only while `key !== null && active && pageVisible`. So the Evaluation panel, mounted but hidden on the Ask tab, makes no request until the tab is selected.
- `useUrlParam` is a `useSyncExternalStore` over `popstate` + `urlstatechange`; `writeParams(patch, "replace")` calls `replaceState` and dispatches `urlstatechange`.
- `App.test.tsx` routes throw on any unknown URL (`unexpected GET …`), so `/eval/recipes` needs a route there. T6 seeds `?recipe=baseline` and T7 asserts no `/eval/*` request: both change (PD12).
- `StatusBadge` has tones `queued` (outline info), `info`, `success`, `error`. Icons: `CheckIcon`, `CrossIcon`, `ClockIcon`, `InfoIcon`, `ErrorIcon`, `ChevronIcon`, `SpinnerIcon`. No dot icons.
- `DocumentRow.module.css` has the selected-bar pattern (`.selected::before`, `--bar-selected`, `--color-accent`) and hover/active `--color-surface-raised`. `DocumentList` has the roving `aria-activedescendant` keyboard pattern (multi-select, Space toggles).
- `styles.test.ts` bans px other than ±1px and hex colors in CSS modules. Tokens have `--size-row` 44px, `--space-1..4`, `--size-header` 64px; no 64px row token. `--text-caption-mono` exists.
- `Skeleton` has `min-height: var(--size-row)` and accepts `className`.
- `lib/time.ts` has `formatRelative(msAgo)`; `hooks/useNow.ts` has `useNow(tickMs)`.
- Analytics returns configured recipes in config order, then history-only recipes by name (`api/service.py` `recipes`).

## Plan decisions

- **PD1: Row height.** Rows get `min-height: calc(var(--size-row) + var(--space-4) + var(--space-1))` (64px, design §3.1) and skeleton rows reuse that class. No new token.
- **PD2: Dot icons.** `icons.tsx` gains `DotIcon` (filled circle, `fill="currentColor"`, r 3) and `RingIcon` (stroked circle, r 3.5) on the existing `Svg` wrapper. `reachable` uses `DotIcon`, `not-configured` uses `RingIcon`.
- **PD3: Neutral tone.** `StatusBadge.module.css` gains `.neutral { border-color: var(--color-border-control); color: var(--color-text-muted); }` (no background).
- **PD4: Badge label.** `StatusBadge({ status, label? })`: `label` overrides the default text. Defaults: `run-queued` "Queued", `golden-old` "Golden · old". The row model always passes the full label ("Queued #2", "Golden v0 · old").
- **PD5: Relative time tick.** `limits.ts` gains `EVAL_NOW_TICK_MS = 60000`; `RecipesPanel` calls `useNow(EVAL_NOW_TICK_MS)` once and passes `now` to `toRecipeRow`.
- **PD6: Derived selection, URL synced after.** `useRecipeSelection(recipes: Recipe[] | undefined)` returns `{ selected: string | null, select(name) }`. `selected` is derived on render: the param when it names a listed recipe, else the first configured recipe, else null; while `recipes` is undefined it is the raw param (deep link kept, spec A5). A `useEffect` on `[recipes, param, selected]` calls `writeParams({ recipe: selected }, "replace")` only when `recipes` is defined and `selected !== param`. So P6's heading appears on the first render with data, and the URL follows without a history entry.
- **PD7: Row ids by index, active row by name.** Options get `id="recipe-opt-<index>"` (names may hold any characters). `RecipeList` tracks the active row by name, so a refresh that reorders rows keeps it; it falls back to the selected row, then the first row.
- **PD8: Single-select listbox.** `RecipeList` copies the `DocumentList` keyboard handler with Enter and Space both calling `onSelect(activeName)`; no `aria-multiselectable`. The "Not configured" divider is an `<li role="presentation">` outside the option index, so arrows skip it.
- **PD9: Panel state choice.** In `RecipesPanel`: `data === undefined` → error `unavailable` → `ServiceUnavailable(onRetry=refresh, retrying=loading)`; other error → `InlineError` + secondary "Try again" (`Button busy={loading}`); else skeletons. `data` defined → empty copy or list, plus `RefreshStatus reason={refreshReason(error)}` under the heading when `error` is set.
- **PD10: Right panel.** `EvalView` renders `<h2 className={styles.heading} dir="auto">{selected}</h2>` when `selected` is non-null and data is loaded; otherwise the nothing-selected copy (spec A7, A4 table). A selected name with no data yet (deep link during a first-load error) shows nothing-selected.
- **PD11: `refresh` for #5.** `EvalView` owns `const recipes = useRecipes(active)` and passes `recipes` to `RecipesPanel`; `recipes.refresh` is the handle #5 will pass to S2. #4 uses it only for "Try again". The placeholder `data-active` attribute goes.
- **PD12: App test changes.** `App.test.tsx` routes answer `GET /eval/recipes` with one configured recipe `recipe-a`. T6 seeds `?recipe=recipe-a` (a valid name, so A5 keeps it). T7 becomes "the Evaluation tab requests only `/eval/recipes`": every `/eval` call URL is `/eval/recipes`, and there is at least one. This is the spec's G1 change.
- **PD13: Test fixtures.** `test/evalFixtures.ts` gets `wireRecipe(over)` and `recipesBody(recipes, currentGoldenVersion = "v1")` builders, used by R, L and P tests and App tests.
- **PD14: URL hygiene.** `EvalView.test.tsx` resets with `afterEach(() => history.replaceState(null, "", "/"))`, like `App.test.tsx`.
- **PD15: Task size.** At most 3 source files per task plus its test file and CSS module; one commit each (eval-ui-shell PD13).
- **PD16: Planning docs commit.** With the owner's go, task 0 commits the spec, this plan and the epic row on `rag_eval`, then creates worktree `.worktrees/eval-ui-recipes` on branch `feature/eval-ui-recipes`.

## Components

| Component | Type | Purpose |
|---|---|---|
| `DotIcon`, `RingIcon` | icons | reachability and not-configured badges (PD2) |
| `StatusBadge` (extended) | UI component | six new kinds, `label` prop (spec A2, PD3, PD4) |
| `toRecipeRow` | pure function | every row rule: lines, badges, accessible name (spec A3) |
| `RecipeRow` | component | one `role="option"` row |
| `RecipeList` | component | single-select listbox, divider, keyboard (spec A6, PD7, PD8) |
| `useRecipes` | hook | `usePoll(getRecipes)` every `EVAL_RECIPES_POLL_MS` (spec A1) |
| `useRecipeSelection` | hook | `recipe` URL param + first-selection rule (spec A5, PD6) |
| `RecipesPanel` | component | heading, `RefreshStatus`, panel states (spec A4, PD9) |
| `EvalView` (changed) | component | wiring, right-panel stub (spec D1, A7, PD10, PD11) |

## New files

| File | Location | Purpose |
|---|---|---|
| `evalFixtures.ts` | `src/test/` | wire recipe builders (PD13) |
| `recipeRowModel.ts`, `recipeRowModel.test.ts` | `src/components/eval/` | row rules + R1–R8 |
| `RecipeRow.tsx`, `RecipeRow.module.css` | `src/components/eval/` | row markup and styles |
| `RecipeList.tsx`, `RecipeList.module.css`, `RecipeList.test.tsx` | `src/components/eval/` | listbox + L1–L3 |
| `useRecipes.ts` | `src/hooks/` | polling wrapper |
| `useRecipeSelection.ts` | `src/hooks/` | selection + URL |
| `RecipesPanel.tsx`, `RecipesPanel.module.css` | `src/components/eval/` | panel states |
| `EvalView.test.tsx` | `src/components/eval/` | P1–P10 |

## Files to change

| File | What changes | Why |
|---|---|---|
| `src/components/ui/icons.tsx` | `DotIcon`, `RingIcon` | PD2 |
| `src/components/ui/StatusBadge.tsx`, `.module.css` | new kinds, `label`, `.neutral` | spec A2, PD3, PD4 |
| `src/components/ui/ui.test.tsx` | B1 | spec B1 |
| `src/limits.ts` | `EVAL_NOW_TICK_MS` | PD5 |
| `src/components/eval/EvalView.tsx`, `.module.css` | wiring, stub, drop `data-active` | spec D1, A7, PD10, PD11 |
| `src/App.test.tsx` | `/eval/recipes` route, T6 param, T7 rewritten | PD12, spec G1 |
| `.planning/epics/rag-eval-ui.md` | row 4 → planned (now), done (end) | tracking |

## Tasks

### Phase 0: Setup

| # | Task | Files |
|---|---|---|
| 0 | Owner go: commit spec + plan + epic row on `rag_eval`; `git worktree add .worktrees/eval-ui-recipes -b feature/eval-ui-recipes`; `npm ci` in the worktree's `services/web`; baseline `npm test` + `npm run build` green, note the test count | planning docs |

### Phase 1: Building blocks (parallel)

| # | Task | Files | Tests |
|---|---|---|---|
| 1 | Dot icons, StatusBadge kinds + `label`, neutral tone | `icons.tsx`, `StatusBadge.tsx`, `StatusBadge.module.css` (+ `ui.test.tsx`) | B1 |
| 2 | Wire fixtures + `toRecipeRow` | `test/evalFixtures.ts`, `recipeRowModel.ts`, `limits.ts` (+ `recipeRowModel.test.ts`) | R1–R8 |
| 3 | `useRecipes` + `useRecipeSelection` | `hooks/useRecipes.ts`, `hooks/useRecipeSelection.ts` | covered by P6–P10 in task 6 (thin wrappers; no separate test file) |

### Phase 2: List (depends on 1, 2)

| # | Task | Files | Tests |
|---|---|---|---|
| 4 | `RecipeRow` + `RecipeList` with divider and keyboard | `RecipeRow.tsx` (+ css), `RecipeList.tsx` (+ css) (+ `RecipeList.test.tsx`) | L1–L3 |

### Phase 3: Panel and wiring (depends on 3, 4)

| # | Task | Files | Tests |
|---|---|---|---|
| 5 | `RecipesPanel` states | `RecipesPanel.tsx` (+ css) | via P1–P5 in task 6 |
| 6 | `EvalView` wiring + right-panel stub; `EvalView.test.tsx` | `EvalView.tsx`, `EvalView.module.css` (+ `EvalView.test.tsx`) | P1–P10 |
| 7 | App test update | `App.test.tsx` | T6, T7 (G1) |

### Phase 4: Gates

| # | Task | Files |
|---|---|---|
| 8 | `make test` green (web tests + build, plus the rest of the repo); `styles.test.ts` green (G2) | — |
| 9 | Review round(s) (`/spartan:gate-review` or code review); fixes as separate commits | as needed |
| 10 | Owner visual check: headless Playwright screenshot of the Evaluation tab against a running stack, or `npm run dev` (owner starts the stack with `GROQ_API_KEY`) | — |
| 11 | Build notes in this plan; owner go: `--no-ff` merge into `rag_eval`, `make test` on the merge, epic row 4 + spec + plan → done | plan, spec, epic |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---|---|---|
| A | 1, 2, 3 | separate files, no imports between them |

| Sequential | Depends on | Why |
|---|---|---|
| 4 | 1, 2 | rows render badges from the row model |
| 5 | 3, 4 | panel renders the list from the hook's data |
| 6 | 3, 5 | wires hooks and panel |
| 7 | 6 | App tests hit the wired `EvalView` |
| 8–11 | 7 | gates |

TDD per task: write the listed tests first (red), then the code (green). The tests are the spec's approved list.

## Testing plan

| Spec test | Task | Covers |
|---|---|---|
| R1–R8 | 2 | A3 row rules; edge cases 8, 9, 10, 11, 14 |
| B1 | 1 | A2 badges |
| L1–L3 | 4 | A6 listbox, divider; edge case 13 (truncation is CSS; L1 checks the full name is in the accessible name) |
| P1–P5 | 6 | A4 panel states; edge cases 1, 3, 4 |
| P6–P9 | 6 | A5 selection, URL by replace; edge cases 2, 5, 6, 7 |
| P10 | 6 | polling wired with `active`; edge case 15 |
| T6, T7 (G1) | 7 | App-level wiring, no stray `/eval/*` requests |
| G2 | 8 | tokens only |

Edge case 12 (unknown `active_run.status`) is folded into R5 as one extra assertion: status `"BOGUS"` gives `running` and "running: failed".

No data layer, business logic or API tests apply: the feature is UI-only and the client and mappers are covered by #3 (C, M tests).

## Gate 2

- [x] Follows existing patterns: row model like `documents/rowModel.ts`, listbox like `DocumentList`, polling through `usePoll`, URL through `urlState`
- [x] Layers: components → hooks → `api/eval.ts`; no component calls `fetch`
- [x] Components in `components/eval`, shared UI in `components/ui`, hooks in `hooks`
- [x] All new and changed files listed
- [x] Tasks small (≤ 3 source files), dependencies and parallel groups marked
- [x] Data layer / business logic / API tests: not applicable (UI-only, stated above); UI tests planned
- [x] Every spec edge case mapped to a test

## Build notes (2026-12-30)

- Branch `feature/eval-ui-recipes` from faca390. Commits: 153d6e2 (badges, row model, hooks), b0573c8 (list, panel, `EvalView`, App tests), 9a266a8 (review round 1).
- Web: 28 files and 361 tests (baseline 319), `npm run build` OK, `make test` green.
- **Deviation: `BadgeStatus` split.** It is now `DocumentBadgeStatus | EvalBadgeStatus`, because `documents/rowModel.ts` keeps a `Record` over the document kinds. The document badges are unchanged.
- **Deviation: App T2.** Entering Evaluation writes `recipe=recipe-a`, and a tab change keeps other params (eval-ui-shell A6). So T2 checks only the `tab` param, not the whole `location.search`.
- **Review round 1: PASS, 2 MEDIUM, 6 LOW. All fixed except two LOW test gaps.**
  - The "Not configured" divider is now a `role="group"` with `aria-label`, and the visible label is `aria-hidden`. Indexes stay global.
  - `useRecipeSelection(recipes, active)` writes the URL only while active.
  - `RecipesBody` uses early returns.
  - `useNow(tickMs, enabled)` stops the ticks on Ask.
  - A `.trailing` badge wrapper keeps badges from truncating.
  - The skeleton has `data-testid`.
  - New tests: L4 (the active row follows its name across a reorder), P6b (StrictMode writes the URL once), P6c (no URL write while inactive).
  - Not done (LOW): tests for the active highlight on blur and for the `useNow` tick.
- **Review round 2: PASS, no new issues.**
- **Extra tests beyond the approved list:** R3b, L2b, L3b, L4, P6b, P6c, P7b, P9b.
- **Gotchas:**
  - Run vitest from `services/web`. Run from `services/`, it fails with "document is not defined" and leaves a vitest cache in `services/node_modules/`.
  - `prettier` is not a project tool, and untouched files fail it too.
- **Owner visual check (2026-12-30), headless Playwright 1.62 at 1440px and 1280px on stack `eval-ui-recipes`.** The stack had A reachable and B unreachable, both never run. Rows, badges, selected bar, right-panel stub and URL behaviour all matched; Back from Ask returned to `?tab=eval&recipe=B`.
- **Finding: live golden versions are 64-char hashes, not `v1`.** The old-golden badge never truncates, so a full hash would overflow the row. Owner chose 8 chars: new `lib/shortId.ts`, used for the fingerprint and the golden version. The badge reads "Golden 8aee0f40 · old". Tests: an R6 hash case and `shortId.test.ts`, for 29 files and 362 tests. #5 and #7 should reuse `shortId` for the S2 golden note, the corpus hash and the S4 picker. This small fix was not sent through another review round.
