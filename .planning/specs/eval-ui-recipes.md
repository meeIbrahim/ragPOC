# Spec: S1 Recipes list

**Created**: 2026-12-30
**Status**: done (merge 7dffb81)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-ui`, feature 4
**Source**: epic brief #4; `.planning/design/screens/rag-eval-ui.md` §2.2 (URL, first selection), §3 (S1: rows, row states, panel states), §4.5 row 1 (nothing selected), §7 (RecipeRow, StatusBadge extended), §9 (listbox a11y); `specs/eval-ui-shell.md` (A5 `usePoll`, A6 `urlState`, A8 shared states); `specs/eval-ui-api.md` (`/recipes` fields)
**Size**: S (about 1 day)

---

## Problem

The Evaluation tab is an empty frame since #3. The owner still has to curl `GET /recipes` to see which recipes exist, whether they are reachable, what the latest completed run scored and whether a run is queued or in progress. Every later screen (S2 to S4) starts from a selected recipe, so nothing else in the epic can be used until S1 exists.

## Goal

- The left panel lists every recipe from `GET /eval/recipes` in API order: configured recipes first, then recipes that only exist in run history under a "Not configured" divider.
- Each row shows the name, short fingerprint, reachability, the latest `COMPLETE` run's id, age and Recall@5 / MRR, a Queued or Running badge, and an old-golden badge. Status is always icon plus text.
- The list refreshes every 10 s while the tab is visible, and exposes `refresh()` for #5 to call after a trigger or cancel.
- Loading, empty, analytics down on first load, and "Can't refresh" after a good load all render per design §3.3.
- Selecting a recipe writes `?recipe=<name>` and shows the recipe name in the right panel. A deep link restores the selection. With no valid `recipe` param, the first configured recipe is selected once the list loads.

## User stories

1. **As the owner**, I want to open the Evaluation tab and see every recipe's reachability and latest Recall@5 / MRR at a glance, so I know where things stand without curl.
2. **As the owner**, I want to see that recipe B is queued (#2) or running while A runs, so I don't trigger it twice.
3. **As the owner**, I want a recipe I removed from config to still show its past results under "Not configured", so old runs stay visible (S20).
4. **As the owner**, when analytics is down I want the panel to say so and recover by itself, while Ask keeps working.
5. **As a colleague given a link** with `?tab=eval&recipe=recipe-b`, I want recipe B selected when the page opens.

## Owner decisions (Q&A 2026-12-30)

- **D1: Right panel stub.** #4 owns the `recipe` URL param, the selection and the first-selection rule (design §2.2). When a recipe is selected, the right panel shows only its name as the heading. #5 replaces the stub with S2.
- **D2: Compare runs button belongs to #7.** It needs compare mode and the `compare` param, so #4 ships no button. The epic brief line "selecting two runs opens S4" predates the design and is corrected in the epic.
- **D3: Stale scores in S1.** When the latest `COMPLETE` run has `metrics_status` other than `current` (the API sends `metrics: null`), line 3 shows muted text in place of the numbers. The accessible name says "scores stale". Copy: "Scores stale · rescored when analytics restarts". Analytics rescores `COMPLETE` runs on start (`rescore_on_start`), so this is the accurate hint; the wording chosen in Q&A ("rescore to see metrics") named no way to rescore. *(Agent adjusted the copy; owner may veto.)*

## Agent defaults (owner may veto)

- **A1: Files.**
  - `src/components/eval/recipeRowModel.ts`: a pure `toRecipeRow(recipe, currentGoldenVersion, now)` that returns everything a row renders (lines, badges, accessible name, `domId`). All row rules live here, so they are unit-tested without the DOM.
  - `src/components/eval/RecipeList.tsx` + CSS module: the single-select listbox and the "Not configured" divider.
  - `src/components/eval/RecipeRow.tsx` + CSS module: one `role="option"` row.
  - `src/components/eval/RecipesPanel.tsx` + CSS module: the panel title, `RefreshStatus`, and the panel states (A4).
  - `src/hooks/useRecipes.ts`: `usePoll(getRecipes, { key: "recipes", intervalMs: EVAL_RECIPES_POLL_MS, active })`. No `isDone`.
  - `src/hooks/useRecipeSelection.ts`: the `recipe` URL param and the first-selection rule (A5).
  - `EvalView.tsx`: wires the above, renders the D1 stub, and keeps `refresh` reachable for #5.
  - `StatusBadge.tsx` (extended, A2), `icons.tsx` only if an icon is missing.
- **A2: StatusBadge extension** (design §7). New kinds, each icon plus text, no amber:

  | Kind | Icon | Tone | Label |
  |---|---|---|---|
  | `reachable` | dot | success | "Reachable" |
  | `unreachable` | cross | error | "Unreachable" |
  | `not-configured` | hollow dot | neutral: 1px `--color-border-control` outline, `--color-text-muted` text, no tint | "Not configured" |
  | `run-queued` | clock | info | "Queued #N" or "Queued" when `queue_position` is null |
  | `running` | spinner | info | "Running" |
  | `golden-old` | info | info | "Golden v1 · old" (the run's `golden_version` verbatim) |

  The existing document kinds (`queued`, `uploading`, `processing`, `indexed`, `failed`) are unchanged. An optional `label` prop carries the dynamic text for `run-queued` and `golden-old`.
- **A3: Row content** (design §3.1, §3.2):
  - **Line 1**: name (`--text-body-strong`, `dir="auto"`, ellipsis) and, on the right, `reachable` / `unreachable` for a configured recipe, `not-configured` for a history-only one. A configured recipe with `reachable: null` shows no reachability badge.
  - **Line 2**: short fingerprint (first 8 chars), then " · run #<id> · <relative time>". The fingerprint is the probe's `fingerprint` for a configured recipe and `latest_complete_run.fingerprint` for a history-only one; `—` when null. With no `latest_complete_run`, line 2 reads "<fp> · No completed runs". A `finished_at` of null drops the time part. An `active_run` puts `run-queued` (status `QUEUED`) or `running` (any other status) right-aligned on line 2, and the badge replaces the relative time.
  - **Line 3** (only with a `latest_complete_run`): "R@5 0.857   MRR 0.617", mono, 3 decimals. `recall_at["5"]` missing (a run with k < 5) or `mrr` null shows `—` for that number. With metrics null, line 3 shows the D3 text instead. `golden-old` follows on line 3 when `latest_complete_run.golden_version` and `current_golden_version` are both non-null and differ.
  - **Relative time**: `formatRelative(now − finished_at)` from `lib/time.ts`, with `useNow(60 000)`.
  - **Accessible name**, comma-joined, skipping parts that don't apply: name; "reachable" / "unreachable" / "not configured"; "queued, position 2" or "running: collecting" (status lowercased); "latest run 7" or "no completed runs"; "Recall@5 0.857, MRR 0.617" or "scores stale"; "golden v1, old". Example from design §3.1: "recipe-a, reachable, running: preparing, latest run 7, Recall@5 0.857, MRR 0.617".
  - `endpoint` and `probe_error` are not rendered in S1 (the probe error is S2's job, design §3.2 row 3).
- **A4: Panel states** (design §3.3). `usePoll` gives `data`, `error`, `loading`:

  | Condition | Left panel | Right panel |
  |---|---|---|
  | no data, loading | 2 `Skeleton` rows, 64px | nothing selected |
  | no data, error kind `unavailable` | `ServiceUnavailable`; "Try again" calls `refresh` and is busy while it runs. Polling continues and recovers by itself | nothing selected |
  | no data, any other error | `InlineError` "Couldn't load recipes." + secondary "Try again" *(not in the design; same pattern as §4.5 "Fetch error")* | nothing selected |
  | data, empty list | "No recipes configured." + muted "Add a recipe under `[recipes]` in the analytics config and restart analytics." | nothing selected |
  | data | the list | D1 stub or nothing selected |
  | data and a later error | the list as last loaded, plus `RefreshStatus` under the title with `refreshReason(error)` | unchanged |
- **A5: Selection and URL.**
  - The selected recipe is `useUrlParam("recipe")`. Selecting a row calls `writeParams({ recipe: name }, "replace")` (design §2.2: only tab changes and opening S4 push).
  - Once data has loaded, if the param is absent or names no recipe in the list, the hook replaces it with the first configured recipe. With no configured recipe, it removes the param and nothing is selected. This also covers a recipe that disappears from a later response.
  - While there is no data (loading, first-load error), the param is left alone, so a deep link survives a slow or failed first load.
  - History-only rows are selectable (design §3.2).
  - The URL is written only while the Evaluation tab is selected. `EvalView` stays mounted on Ask, so Back to Ask must not regain the param (review round 1, 2026-12-30).
- **A6: Listbox** (design §3.1, `web-ui.md` 3.2, single-select): `role="listbox"`, `aria-label="Recipes"`, one tab stop, roving focus through `aria-activedescendant`. Up/Down move, Home/End jump, Enter or Space selects, click selects. The active descendant starts on the selected row. The divider is `role="presentation"` and not focusable. The selected row has the `--bar-selected` amber left bar and `--color-surface-raised` background, with `aria-selected="true"`.
- **A7: Right panel stub (D1).** Selected recipe: `<h2>` with the name (`--text-h2`, `dir="auto"`) inside the existing "Recipe details" section. Otherwise "Select a recipe to see its runs." as today.
- **A8: Refresh for #5.** `EvalView` holds `useRecipes` and passes `refresh` down to the right panel's slot, so #5 can refetch S1 once after a trigger or cancel (design §3). #4 only exposes it; nothing calls it except "Try again".
- **A9: No announcements.** S1 refreshes are not sent to the `LiveRegion` (design §9).

## Requirements

### Must have

- `GET /eval/recipes` fetched through `useRecipes` per A1, polled every `EVAL_RECIPES_POLL_MS` while the Evaluation tab is selected and the page is visible.
- Rows per A3, badges per A2, order as the API returns, "Not configured" divider before the first history-only row.
- Panel states per A4.
- Single-select listbox per A6.
- Selection, URL param and first-selection rule per A5; right panel stub per A7.
- `refresh` exposed per A8.
- `npm run build` and `npm test` stay green. Tokens only, no new colors, fonts, radii or shadows.

### Nice to have

- None.

### Out of scope

- S2 content: run card, run trigger and cancel, questions, history, probe error line (#5).
- The Compare runs button and S4 (D2, #7).
- S3 drawer (#6).
- Sorting, filtering or searching recipes.
- Any server change (center, analytics).
- Toasts: S1 has no actions that can fail except "Try again".
- Playwright (#8).

## Data Model

None. No server or storage change.

## API Changes

None. The client reads `GET /eval/recipes` (eval-ui-api), already mapped by `fromRecipes` in `api/evalTypes.ts`:

```json
{
  "current_golden_version": "v1",
  "recipes": [
    {
      "name": "recipe-a", "configured": true, "endpoint": "rag-server:50051",
      "reachable": true, "fingerprint": "c988179f0a…", "probe_error": null,
      "active_run": {"id": 9, "status": "PREPARING", "queue_position": null},
      "latest_complete_run": {
        "id": 7, "finished_at": "2026-12-30T08:12:03Z", "fingerprint": "c988179f0a…",
        "golden_version": "v1", "corpus_hash": "3f9a01c2…", "k": 10,
        "metrics_status": "current",
        "metrics": {"recall_at": {"1": 0.524, "3": 0.762, "5": 0.857, "10": 0.905}, "mrr": 0.617, "…": "…"}
      }
    },
    {
      "name": "recipe-old", "configured": false, "endpoint": null, "reachable": null,
      "fingerprint": null, "probe_error": null, "active_run": null,
      "latest_complete_run": {"id": 2, "golden_version": "v0", "metrics_status": "current", "…": "…"}
    }
  ]
}
```

## UI Changes

**Files to change:** `EvalView.tsx`, `EvalView.module.css`, `StatusBadge.tsx`, `StatusBadge.module.css`, maybe `icons.tsx`, plus the new files in A1.

**TypeScript types:** no change to `evalTypes.ts`. New `RecipeRowModel` in `recipeRowModel.ts` (`domId`, `name`, `reachability`, `fingerprintShort`, `runText`, `activity`, `metricsText` or `staleText`, `goldenOld`, `accessibleName`, `configured`). `BadgeStatus` gains the A2 kinds.

**Left panel (design §3):**

```
+- Recipes ------------------------------+
|  ⟳ Can't refresh · retrying            |   only after a failed refresh
|▌recipe-a                  ● Reachable  |   selected: amber bar, raised bg
|  c988179f · run #7          ◌ Running  |
|  R@5 0.857   MRR 0.617                 |
|  recipe-b                 ✕ Unreachable|
|  —  · No completed runs                |
|  Not configured                        |   divider, caption muted
|  recipe-old            ○ Not configured|
|  1a2b3c4d · run #2 · 6 d ago           |
|  R@5 0.810   MRR 0.590  Golden v0 · old|
+----------------------------------------+
```

**Right panel:** D1 stub (`<h2>recipe-a</h2>`) or "Select a recipe to see its runs.".

**Behaviour:**
- Click, or Enter/Space on the active row, selects it and replaces `recipe` in the URL.
- The list refreshes every 10 s while the tab is visible; the selection and the active row survive a refresh.
- Switching to Ask pauses polling; switching back fetches once at once (`usePoll` A5).

## Edge Cases

1. **No recipes configured and no history.** Empty state; nothing selected; no `recipe` param.
2. **Only history-only recipes.** The list shows them under the divider; nothing is auto-selected (A5), and the user can still select one.
3. **Analytics down on first load, then back.** `ServiceUnavailable`; the next 10 s poll succeeds and the list replaces the card without a reload. A `recipe` deep link is kept through the outage.
4. **Analytics down after a good load.** Rows stay, `RefreshStatus` shows "Can't refresh · evaluation service unavailable"; the next success removes it.
5. **Deep link to an unknown recipe** (`?recipe=nope`). Replaced silently by the first configured recipe.
6. **Selected recipe removed** from config between polls with no run history. Selection moves to the first configured recipe.
7. **Recipe removed from config but with history.** It moves under the divider and stays selected.
8. **Run with k < 5.** `recall_at` has no `"5"`: "R@5 —".
9. **Stale scores.** `metrics: null` with a `latest_complete_run`: D3 text, no numbers.
10. **`current_golden_version` null** (golden set unreadable). No row shows `golden-old`.
11. **Queued with no position** (`queue_position` null). Badge reads "Queued".
12. **Unknown `active_run.status`.** Mapped to `FAILED` by `toRunStatus`; shown as "Running" since a non-null `active_run` means non-terminal on the server. The accessible name says "running: failed". *(Should not happen; documented so the row never crashes.)*
13. **Long recipe name or long text.** Name and line 2 text ellipsize; badges never truncate (design §3.1).
14. **`finished_at` null on the latest run.** Line 2 drops the relative time.
15. **StrictMode / tab switch / hidden page.** One polling loop, paused while hidden or on Ask (covered by `usePoll` tests; S1 tests only check it is wired with `active`).

## Testing Criteria

Vitest + Testing Library, with the existing `fakeFetch`, `json` helper, fake timers and `setVisibility`. This list needs **owner approval before test code is written** (PRD section 0.4).

### Row model (R, `components/eval/recipeRowModel.test.ts`)

- **R1.** Reachable recipe with a current `COMPLETE` run: fingerprint 8 chars, "run #7 · 2 h ago", "R@5 0.857", "MRR 0.617", accessible name exactly as design §3.1 when an `active_run` is `PREPARING`.
- **R2.** Never run: "c988179f · No completed runs", no metrics, name includes "no completed runs".
- **R3.** Unreachable with null fingerprint: `unreachable`, "—".
- **R4.** History-only: `not-configured`, fingerprint from `latest_complete_run`.
- **R5.** `active_run` `QUEUED` position 2: "Queued #2", replaces the relative time, name "queued, position 2". Position null: "Queued". Status `COLLECTING`: `running`, name "running: collecting".
- **R6.** Old golden: run `v0`, current `v1` gives `golden-old` "Golden v0 · old". Same version, or current null, gives none.
- **R7.** Stale scores (`metrics` null): D3 text, name "scores stale". k < 5: "R@5 —". `mrr` null: "MRR —".
- **R8.** `finished_at` null: no relative time.

### Badges (B, `components/ui/ui.test.tsx` additions)

- **B1.** Each A2 kind renders its icon and label; `run-queued` and `golden-old` use the `label` prop. Existing document kinds render unchanged.

### List and keyboard (L, `components/eval/RecipeList.test.tsx`)

- **L1.** `role="listbox"` named "Recipes", one tab stop, rows `role="option"` with the A3 accessible names, `aria-selected` on the selected row only.
- **L2.** Down/Up/Home/End move `aria-activedescendant`; Enter and Space call `onSelect` with the active row's name; click calls `onSelect`.
- **L3.** The "Not configured" divider renders before the first history-only row and is skipped by the arrow keys.

### Panel and selection (P, `components/eval/EvalView.test.tsx`)

- **P1.** First fetch pending: 2 skeleton rows; right panel shows nothing selected.
- **P2.** First fetch `503`: `ServiceUnavailable` in the left panel; nothing selected on the right. The next poll returns data and the list appears.
- **P3.** First fetch `500`: "Couldn't load recipes." with "Try again"; clicking it refetches.
- **P4.** Empty list: the empty-state copy.
- **P5.** Data then `503` on a poll: rows kept, "Can't refresh · evaluation service unavailable" shown; a network error shows "Can't refresh · retrying"; the next success removes the line.
- **P6.** No `recipe` param: after load the first configured recipe is selected, the URL has `recipe=recipe-a` via `replaceState` (no new history entry), and the right panel heading is "recipe-a".
- **P7.** `?recipe=recipe-b` on load: recipe B selected. `?recipe=nope`: replaced by `recipe-a`. Only history-only recipes: no selection, no param.
- **P8.** Selecting another row updates the URL by replace and the heading; a later poll keeps the selection.
- **P9.** A selected recipe that disappears from a poll response moves the selection to the first configured recipe.
- **P10.** Polls every `EVAL_RECIPES_POLL_MS` while active; no `/eval/recipes` request while the Ask tab is selected (`active=false`).

### Regression (G)

- **G1.** All existing web tests pass, including #3's T7 updated: the Evaluation panel now makes exactly the `/eval/recipes` request, and no other `/eval/*` request.
- **G2.** `npm run build` passes; `styles.test.ts` token checks pass (no new colors, fonts, radii, shadows; no px except ±1px).

## Dependencies

- #2 eval-ui-api (merged: `active_run`, `current_golden_version`, latest-run metrics and identity).
- #3 eval-ui-shell (merged: `getRecipes`, `fromRecipes`, `usePoll`, `urlState`, `ServiceUnavailable`, `RefreshStatus`, `refreshReason`, `TwoPanelLayout`, `EvalView`).
- No new npm packages. No server change.
- Branch `feature/eval-ui-recipes` from `rag_eval`, merged back into `rag_eval`.
