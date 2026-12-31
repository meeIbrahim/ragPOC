# Plan: S4 Compare

**Spec**: .planning/specs/eval-ui-compare.md
**Epic**: rag-eval-ui (feature 7)
**Created**: 2026-12-31
**Status**: done (merge 48567c9)
**Stack**: React 19 + Vite + TypeScript SPA (`services/web`), Vitest + Testing Library. Frontend only; no server change.

---

## Plan decisions (PD)

These follow from reading the code. Each one refines a spec default; none adds scope.

- **PD1: `useCompare` is a small fetch hook, not `usePoll`.** When a fetch fails and there is no data yet, `usePoll` retries every interval. A `409` or `404` must not be retried: the pair can never become comparable. So `useCompare(pair, active)` does three things. It fetches once per `a,b` key while active, through an `AbortController`. It aborts on a key change or unmount. It exposes `{data, error, loading, refresh}` in the `PollResult` shape. A COMPLETE pair doesn't change, so a result is never refetched (D3). The only refetch is `refresh()` after an error.
- **PD2: `useCompareRuns` mirrors `useRunHistory`.** It uses `usePoll` with key `runs:*`, `isDone: () => true`, the `EVAL_HISTORY_RETRY_MS` retry for a failed refetch, and `listRuns()` with no recipe. It filters to `status === "COMPLETE"` in a `useMemo`. Its D3 trigger is a `signature` prop: an effect skips the first value and calls `refresh()` on each change. `usePoll` queues a `refresh()` that arrives mid-request (run-control PD2), so a burst of changes costs at most one extra request.
- **PD3: Pair resolution is pure.** Besides the spec's functions, `compareModel.ts` gets `resolvePair(parsed, groups)`. A parsed side whose id is an option in `groups` is kept. Any other side gets the side default from `defaultPair(groups)`. If both sides fall back to defaults that happen to be the same run while two runs exist, B takes the next default candidate. It returns null when `defaultPair` is null. `ComparePanel` writes `compare=<a>,<b>` by replace when the resolved pair's string differs from the param, but only while active and only after runs have loaded.
- **PD4: A `404` is handled by exclusion, not by a reset call.** `ComparePanel` keeps `gone: Set<number>` state. When `useCompare` returns `notFound`, `goneRunId` adds the id(s) to `gone` and calls `runs.refresh()`. `pickerGroups` gets the `COMPLETE` runs minus `gone`. `resolvePair` then falls back for that side on its own, and PD3 rewrites the URL. The note "Run #8 no longer exists." is `goneNote` state, cleared on the next user picker change.
- **PD5: Q-param rules live in `useCompareSelection`, modelled on `useQuestionSelection`.** It reads `compare` and `q`. `setPair(a, b)` replaces `{compare, q: null}`. `close()` replaces `{compare: null, q: null}`. `openQuestion(id)` and `closeQuestion()` replace `q`. Given `flipIds` (the a-only and b-only ids at the current k, or undefined while compare loads), `q` is removed (replace, while active) when the ids are known and don't include it. That one rule covers D1 (reload at another k), A12 (k change) and edge case 12. The derived `side` is `"a"` when `q` is in the a-only ids, `"b"` when in the b-only ids, else null.
- **PD6: `FlipList` is its own component, modelled on `QuestionList`.** It uses `useListboxNav`, the `focusRequest` pattern for focus return (questions PD9) and Escape → `onEscape`. Two lists share the page, so it takes an `idPrefix` (`flip-a`, `flip-b`): `QuestionList` hard-codes `q-opt-${i}`, and duplicate DOM ids would break `aria-activedescendant` and `scrollIntoView`. Its `aria-label` is "A only" / "B only". It doesn't reuse `OutcomeIcon`: a flip row has no outcome, only a hit rank.
- **PD7: The drawer overlays the S4 panel like S2's.** `ComparePanel` returns a fragment: a `.scroll` wrapper (same rules as `RecipeDetail.module.css .scroll`, copied into `ComparePanel.module.css`) and, beside it, `QuestionDrawer`. It renders inside EvalView's right `section.panel`, which is already `position: relative` (questions PD2). `QuestionDrawer` and its CSS are unchanged.
- **PD8: The shared k is written only on an explicit choice in S4.** S4 shows `preferredK` when it is in `flipKs`, else `defaultK(flipKs, preferredK)`. Unlike S2, S4 doesn't write a fallback back to `preferredK`. Opening S4 at a pair that has no k 10 must not change S2's k 10 (spec A9 says only "changing it writes"). W6 tests the explicit path.
- **PD9: The EvalView switch and the S1 button.**
  - `EvalView` reads `useUrlParam("compare")`. Any non-null value (including `""`) shows `ComparePanel` in the right section, labelled "Compare runs", and passes `selected={null}` to `RecipesPanel`.
  - `RecipesPanel` gets `onCompare` and `compareDisabled` props. The button and its helper sit in `.head` under the title row. The helper `<p id="compare-helper">` is rendered only while disabled.
  - `compareDisabled = !data || !data.recipes.some(r => r.latestCompleteRun)`.
  - Click → `writeParams({compare: "", q: null}, "push")`.
  - `useRecipeSelection.select` adds `compare: null` (D2).
  - The D3 signature is `recipes.data?.recipes.map(r => \`${r.name}:${r.latestCompleteRun?.id ?? ""}\`).join("|") ?? ""`.
- **PD10: Relative time ticks with `useNow(EVAL_NOW_TICK_MS, active)`, as S1 does.** Option labels use `formatRelative(now - Date.parse(finishedAt))`. A null `finishedAt` drops the time part.
- **PD11: Test fixtures.** `test/evalFixtures.ts` gets `wireCompare(over)` and `wireFlips(over)` matching the spec's API example, plus `wireRunListItem` overrides for `status` and `recipe` (already supported via `over`). The `EvalView.test.tsx` router gains `GET /eval/runs` (exact, no query) and `GET /eval/compare?…`. `App.test.tsx` T7 is unchanged: S4 is closed by default, so the Evaluation tab still requests only `/eval/recipes` and `/eval/runs?recipe=recipe-a`. Task 15 re-runs T7 to confirm.
- **PD12: The skeleton has 9 rows by spec (A7).** The count is a named constant `DELTA_SKELETON_ROWS = 9` in `DeltaTable.tsx`, like `SKELETON_ROWS` in `RecipesPanel`.
- **PD13: Copy and number formatting live in `compareModel.ts`, not in components.** That keeps K-tests DOM-free. Components render model output only, as `questionModel` / `recipeRowModel` already do.

---

## Architecture

Types → model → hooks → components → view wiring.

### Components

| Component | Type | Purpose |
|-----------|------|---------|
| `listRuns(recipe?)` | API client | all runs when no recipe (spec API Changes) |
| `compareModel` | pure module | parse/resolve pair, picker groups, defaults, delta rows, formats, McNemar lines, flip rows, gone id (A3–A10, PD3, PD13) |
| `useCompareRuns` | hook | `COMPLETE` runs, D3 refetch on signature change (PD2) |
| `useCompare` | hook | one compare per pair, abortable, no retry (PD1) |
| `useCompareSelection` | hook | `compare` + `q` params and removal rules (PD5) |
| `RunPicker` | component | labelled native `<select>` with `<optgroup>` (A4) |
| `DeltaTable` | component | metric rows, signed deltas, footnotes, skeleton (A7) |
| `McNemarCard` | component | p / n line, sentence, absent reason (A8) |
| `FlipList` | component | single-select listbox per side (A9, PD6) |
| `ComparePanel` | component | S4 shell, states, URL resolution, flips + drawer (A6, A10–A12, PD3, PD4, PD7) |
| `RecipesPanel` | component (changed) | Compare runs button + helper (A2, PD9) |
| `EvalView` | view (changed) | right-panel switch, signature, shared k (PD8, PD9) |

### New files

| File | Location | Purpose |
|------|----------|---------|
| `compareModel.ts` / `.test.ts` | `src/components/eval/` | model + K1–K8 |
| `useCompareRuns.ts` / `.test.tsx` | `src/hooks/` | H1, H2 |
| `useCompare.ts` / `.test.tsx` | `src/hooks/` | H3, H4 |
| `useCompareSelection.ts` / `.test.tsx` | `src/hooks/` | PD5 rules (supports V4, W4, W5) |
| `RunPicker.tsx` + `.module.css` | `src/components/eval/` | U1 |
| `DeltaTable.tsx` + `.module.css` | `src/components/eval/` | U2 |
| `McNemarCard.tsx` + `.module.css` | `src/components/eval/` | U3 |
| `FlipList.tsx` + `.module.css` | `src/components/eval/` | U4 |
| `compareParts.test.tsx` | `src/components/eval/` | U1–U4 |
| `ComparePanel.tsx` + `.module.css` / `ComparePanel.test.tsx` | `src/components/eval/` | V3–V10, W1–W5, W7 |

### Files to change

| File | What changes | Why |
|------|-------------|-----|
| `src/api/eval.ts` | `listRuns(recipe?: string)`; no query when undefined | spec API Changes |
| `src/api/eval.test.ts` | case for `listRuns()` → `/eval/runs`; existing `?recipe=` case kept | G1 |
| `src/test/evalFixtures.ts` | `wireCompare`, `wireFlips` | PD11 |
| `src/hooks/useRecipeSelection.ts` | `select` also clears `compare` | D2 |
| `src/components/eval/RecipesPanel.tsx` + `.module.css` | Compare runs button, helper | A2, PD9 |
| `src/components/eval/EvalView.tsx` (+ `.module.css` if needed) | S4 switch, `selected={null}`, signature, `preferredK` to S4 | PD8, PD9 |
| `src/components/eval/EvalView.test.tsx` | router routes; V1, V2, V11–V14, W6 | PD11 |
| `.planning/epics/rag-eval-ui.md`, spec, this plan | status rows | process |

No change to `evalTypes.ts`, `QuestionDrawer`, `useRunQuestions`, tokens or CSS tokens.

---

## Tasks

Each task is one commit, test first (red → green), at most 3 files. CSS modules count with their component.

### Phase 0: Setup (owner go)

| # | Task | Files |
|---|------|-------|
| 0 | Commit the spec, this plan and the epic row on `rag_eval`. Create worktree `.worktrees/eval-ui-compare` on branch `feature/eval-ui-compare` from that commit. `npm ci` there. Baseline: `npx vitest run` in `services/web` (expect 524), `npm run build` OK. | planning docs |

### Phase 1: Client and model (depends on 0)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 1 | `listRuns(recipe?)`; compare fixtures | `api/eval.ts`, `api/eval.test.ts`, `test/evalFixtures.ts` | G1 (`listRuns()` → `/eval/runs`, `listRuns("a")` → `?recipe=a`) |
| 2 | `parsePair`, `pickerGroups`, `defaultPair`, `resolvePair` (PD3) | `compareModel.ts`, `compareModel.test.ts` | K1, K2, K3, PD3 cases (kept side, fallback side, both-default collision) |
| 3 | `deltaRows`, `formatRate`, `formatMs`, `formatIndexSeconds`, `formatDelta` | same | K4, K5 |
| 4 | `mcnemarLines`, `flipKs`, `flipRows`, `goneRunId` | same | K6, K7, K8 |

### Phase 2: Hooks (depends on 1; 5–7 parallel)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 5 | `useCompareRuns` (PD2) | `hooks/useCompareRuns.ts`, `.test.tsx` | H1, H2 (first signature no refetch; change → one refetch; other recipe fields → none) |
| 6 | `useCompare` (PD1) | `hooks/useCompare.ts`, `.test.tsx` | H3, H4, and no retry after `409` (fake timers advance past `EVAL_HISTORY_RETRY_MS`, still 1 request) |
| 7 | `useCompareSelection` (PD5) | `hooks/useCompareSelection.ts`, `.test.tsx` | `setPair` clears `q`; `close` clears both; `q` removed when `flipIds` known and missing it, kept while undefined; `side` derivation; no write while inactive |

### Phase 3: Components (depends on 2–4; 8–11 parallel)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 8 | `RunPicker` | `RunPicker.tsx` + css, `compareParts.test.tsx` | U1 |
| 9 | `DeltaTable` (PD12) | `DeltaTable.tsx` + css, `compareParts.test.tsx` | U2 |
| 10 | `McNemarCard` | `McNemarCard.tsx` + css, `compareParts.test.tsx` | U3 |
| 11 | `FlipList` (PD6) | `FlipList.tsx` + css, `compareParts.test.tsx` | U4, unique ids across two lists, Escape → `onEscape`, `focusRequest` focus return |

Tasks 8–11 all append to `compareParts.test.tsx`, so commit them one after another even if they're written in parallel.

### Phase 4: S4 panel (depends on 5–11)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 12 | `ComparePanel` shell: header + Close, pickers, PD3 URL resolution, identity line, same-fingerprint note, table, McNemar, states (`<2` runs, list loading / error / 503, compare loading / 409 / 404 via PD4 / 500 / 503) | `ComparePanel.tsx` + css, `ComparePanel.test.tsx` | V3–V10 |
| 13 | Flips section + drawer (PD5, PD7, PD8): k select, two `FlipList`s, no-flips message, `QuestionDrawer` on the hitting run, focus return | same | W1–W5, W7 |

### Phase 5: View wiring (depends on 12–13)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 14 | Compare runs button + disabled helper; `select` clears `compare` | `RecipesPanel.tsx` + css, `useRecipeSelection.ts` | covered by V1, V12 in task 15 (written first, red) |
| 15 | `EvalView` switch, `selected={null}` in S4, signature, shared k; router routes | `EvalView.tsx`, `EvalView.test.tsx` (+ `EvalView.module.css` only if needed) | V1, V2, V11, V12, V13, V14, W6; T7 in `App.test.tsx` re-run unchanged |

Tasks 14 and 15 share the red tests in `EvalView.test.tsx`. Write them in 15's file first, then commit 14 with the tests that pass, then 15.

### Phase 6: Verify and ship

| # | Task | Files |
|---|------|-------|
| 16 | Full `npx vitest run`, `npm run build` (type-checks tests), `make test` at the repo root, with `set -o pipefail` before any `| tail`. Write build notes to the plan. | plan |
| 17 | Review round(s): `phase-reviewer` against the spec, plan and rules; fix commits. | as found |
| 18 | Owner visual check on a stack started by the owner in the worktree (`GROQ_API_KEY="$GROQ" make stack-b`; an agent shell has no key). Run A and B to `COMPLETE`, open S4 at 1440 and 1280, change pickers, flip k 5/10, open a flip drawer, Back/Close, S1 click. **Live payload check:** ranks, counts and `p_value` are numbers in `/eval/compare` (the #6 lesson about 0/1 `hit`). Use headless Playwright as in #6 (`/tmp/pw-deps-6`, cached `chromium_headless_shell-1234`). | notes |
| 19 | Owner go: `--no-ff` merge into `rag_eval`, `make test` on the merge, epic row 7 + spec + plan → done, stack teardown with volumes. | planning docs |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|----------------|-------|-----|
| A | 2–4 (sequential in one file) ∥ 1 | model has no client dependency except types |
| B | 5, 6, 7 | separate hook files |
| C | 8, 9, 10, 11 | separate components (shared test file: commit in order) |

| Sequential | Depends on | Why |
|------------|-----------|-----|
| 5 | 1 | `listRuns()` |
| 12 | 2–11 | uses model, hooks, parts |
| 13 | 12 | same file |
| 14, 15 | 12, 13 | wires the panel |
| 16–19 | 15 | verify, review, ship |

---

## Testing plan

The spec's test list maps to tasks as follows. All tests are Vitest + Testing Library with `fakeFetch`, `json`, fake timers, and the `ToastProvider` / `LiveRegionProvider` wrappers.

| Spec tests | Layer | Task | File |
|------------|-------|------|------|
| K1–K8 + PD3 | pure model ("business logic") | 2–4 | `compareModel.test.ts` |
| H1–H4 | data hooks ("data layer": fetch, abort, refetch) | 5, 6 | `useCompareRuns.test.tsx`, `useCompare.test.tsx` |
| PD5 rules | URL state | 7 | `useCompareSelection.test.tsx` |
| U1–U4 | UI parts | 8–11 | `compareParts.test.tsx` |
| V3–V10, W1–W5, W7 | panel integration over fake `/eval/*` ("API integration") | 12, 13 | `ComparePanel.test.tsx` |
| V1, V2, V11–V14, W6 | view + URL + S1 | 15 | `EvalView.test.tsx` |
| G1–G3 | regression | 1, 16 | `eval.test.ts`, full suite, `make test` |

Spec edge cases → tests:

| Edge case | Test |
|-----------|------|
| 1 fewer than two runs | V9, V1 |
| 2 one recipe, two runs | K3 |
| 3 default recipes on different golden versions | K3 (current preferred), V6 |
| 4 bad deep link ids | K1, PD3 cases, V5 |
| 5 run deleted (404) | K8, V7 |
| 6 old golden picked | K2, V6 |
| 7 stale scores | K2, V6 (`409` scorer-version detail) |
| 8 k < 5 | K4 (coverage largest k), K6 (absent reason), K7 |
| 9 same run twice | V10 |
| 10 time to index null | K4, K5, U2 |
| 11 run completes while open | H2, V13 |
| 12 `q` not a flip | hook test 7, W5 |
| 13 k change with drawer | W4 |
| 14 analytics down | V8 |
| 15 rapid picker changes | H3 |
| 16 long / RTL text | U4 (`dir="auto"`, accessible name) |
| 17 Ask tab while open | V14 |

---

## Gate 2

**Architecture**
- [x] Follows existing patterns: pure model + thin components (`questionModel`, `recipeRowModel`); `usePoll` hooks; `urlState` params; `useListboxNav`; drawer overlay (questions PD2).
- [x] Layers call down only: components → hooks → `api/eval.ts` → center `/eval/*`. No component calls `fetch`.
- [x] Files in the right directories: `components/eval`, `hooks`, `api`, `test`.

**Task breakdown**
- [x] All changed files listed; all new files listed with locations.
- [x] Each task ≤ 3 files (CSS module counted with its component), one commit.
- [x] Dependencies and parallel groups marked.

**Testing**
- [x] Data layer: H1–H4 (fetch, abort, refetch, error kinds); no DB in this feature.
- [x] Business logic: K1–K8 + PD3.
- [x] API / integration: V and W groups over fake `/eval/runs` and `/eval/compare`; live check in task 18.
- [x] UI: U1–U4, V, W.
- [x] All 17 spec edge cases mapped.

Gate 2: **passed**.

---

## Build notes (2026-12-31)

Branch `feature/eval-ui-compare`, worktree `.worktrees/eval-ui-compare`, from 27a954e (planning docs on `rag_eval`).

| Commit | Tasks | What |
|--------|-------|------|
| 783ff01 | 1–4 | `listRuns(recipe?)`, compare fixtures, `compareModel` (K1–K8, PD3) |
| 0e0c537 | 5–7 | `useCompareRuns`, `useCompare`, `useCompareSelection` (H1–H4, PD1, PD5) |
| 80d81f7 | 8–11 | `RunPicker`, `DeltaTable`, `McNemarCard`, `FlipList` (U1–U4) |
| 84c7c2c | 12–13 | `ComparePanel` (V3–V10, W1–W5) |
| ea3d8db | 14–15 | Compare runs button, `select` clears `compare`, EvalView switch (V1, V2, V11–V14, W6, W7) |

Results: web 642 tests (baseline 524), `npm run build` OK, `make test` green (py 1009 + 1406, Go ok). App.test T7 unchanged and passing.

Deviations and choices made while building:

- **S4 Close is named "Close compare"** (`aria-label`; visible text stays "Close"). With the drawer open there were two buttons named "Close". The name contains the visible word, so label-in-name holds.
- **`useCompareSelection` doesn't take the resolved pair.** `ComparePanel` reads `compare` itself, resolves it (PD3), fetches, then passes the flip ids to the hook. This avoids a hook cycle (the selection needs flips, flips need the pair).
- **Any pair rewrite clears `q`**, including the PD3 resolution rewrite (A3: "q is removed whenever the pair changes"). A deep link with a valid pair is never rewritten, so its `q` is kept (W5).
- **On a compare error, or a result with no flip ks, the flip ids are `[]`**, so a deep-linked `q` is removed instead of waiting forever.
- **The pair rewrite is skipped when `compare` is absent.** S4 was just closed and EvalView unmounts it; the panel must not write the pair back.
- **`useCompareRuns` ignores a signature change from `""`** (no `/recipes` data yet). Otherwise a deep link would fetch `/eval/runs` twice.
- **A single empty flip column shows "None at k = N."** The spec's no-flips message is only for both columns empty.
- **A 404 whose detail can't be read** gives the note "Runs #7 and #8 no longer exist." and resets both sides (A10).
- **`useCompare` aborts on tab hide and refetches on return** when the request hadn't settled. This matches `usePoll`, not the "in-flight request completes" wording in A13. A settled pair is never refetched.

Review round 1 (`phase-reviewer`): **PASS**, 0 HIGH, 0 MEDIUM, 4 LOW. All 4 fixed in one commit: `useCompareSelection` no longer returns the unused `param`/`pair`; `useCompare` uses `parsePair`; `identityLine` and `signatureOf` moved to `compareModel` (test K9); the "Run #N no longer exists." note now clears on any later pair change, Back/Forward included, not only a picker change. Added tests: the note clearing from the URL, and a 404 whose detail names neither run. Web 645 tests.

**Visual check (task 18, 2026-12-31)**: stack `eval-ui-compare` started by the owner from this worktree; run #2 on A and run #1 on B, both COMPLETE (R@5 0.857 each, MRR 0.617 / 0.466). Live `/eval/compare?a=2&b=1`: metrics, flip ranks, counts and `mcnemar.p_value` are JSON numbers; a miss rank is `null` (`nist-target-profile-contents`, B rank null, shows as A-only at k 5 and 10). Headless Playwright at 1440 and 1280 (`/tmp/eval-ui-compare-shots/`): Compare runs opens with `compare=2,1` (A newest of A, B newest of B), identity line, 9 delta rows with U+2212 signs, McNemar `p = 1.000   n = 21   discordant 4 (A only 2, B only 2)`, no S1 row selected; flip k options 1,3,5,10, default 5 (A only 2 / B only 2), k 10 gives A only 1 and "None at k = 10." on B; a flip opens the drawer on run #2 with `q` written, Esc closes it, removes `q` and focuses the flip list; picking run #1 for A gives `compare=1,1` with zero deltas, the same-fingerprint note and the no-flips message (edge case 9); Back leaves S4 (picker changes replace), Forward returns; Close and an S1 recipe click both clear `compare`; deep link `compare=99,98` falls back to `2,1`. No page or console errors. Notes: the drawer slides in, so a screenshot taken at once can miss it; at 1280 it covers the right side of the panel (overlay by design).
