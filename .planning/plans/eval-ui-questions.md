# Plan: S2 Questions list and S3 Question drawer

**Spec**: `.planning/specs/eval-ui-questions.md`
**Epic**: `rag-eval-ui`, feature 6
**Created**: 2026-12-31
**Status**: done (merge 64c17f1)

---

## Stack

Vite + React 19 + TypeScript SPA in `services/web` (not Next.js). Vitest + Testing Library on jsdom, fake timers, `src/test/fakeFetch.ts`. `make test` runs `npm test && npm run build` for web. No server change.

## Facts checked while planning (2026-12-31)

- `api/eval.ts` has `getQuestions(id, signal)`. `evalTypes.ts` maps it to `QuestionsView { runId, scorerVersion, metricsStatus, goldenAvailable, questions }`. Each `QuestionEntry` has `excluded`, `contexts[]` with `title` and `matchedSpans: [number, number][] | null`, and `scores { hit, coverage, rr, firstHitRank }` keyed by k strings. No type change is needed.
- Analytics `score.run_ks(k)` = `KS (1, 3, 5, 10)` filtered to `≤ k`. The web app has no copy of `KS`; spec A4 derives the options from `scores.hit` keys.
- `usePoll` drops data on a key change. It has no cross-key cache, so the per-run questions cache (spec A2) is a separate hook, not a `usePoll` wrapper.
- `RecipeDetail` is mounted with `key={recipe.name}` (#5 deviation). A recipe switch remounts it, so per-recipe refs reset on their own.
- `useRunSelection` derives `shownId` on render from the seed, the `run` pin and history. A history click, a D3 follow to a newer run, a trigger seed and a cancel all show up as a `shownId` change.
- `useListboxNav(keys, selected, onChoose, optionId)` tracks the active row by key. Once a row was clicked, `activeKey` stays on it, so a later change of `selected` (drawer Previous / Next) does not move the active row by itself. `activate(key)` sets it.
- The right panel `.panel` (`EvalView.module.css`) has no `overflow` and no `position`. `global.css` sets `overflow: hidden` on the page, so 25 question rows plus history would be clipped today. `RecipesPanel` scrolls with `overflow-y: auto`.
- Icons: `CheckIcon`, `CrossIcon`, `ErrorIcon` (circle with "!"), `ChevronIcon` (points right), `InfoIcon` exist. A left chevron and a dash do not.
- `Button` has `variant` and `busy` only; no icon-only size.
- `styles.test.ts` bans hex and px other than ±1px in CSS modules, and checks a list of layout widths in `tokens.css`.
- Test routers in `RecipeDetail.test.tsx`, `EvalView.test.tsx` and `App.test.tsx` throw on unknown URLs. `RecipeDetail.test.tsx` shows `COMPLETE` run 7 by default (and other runs reach `COMPLETE` in S5), so once S2 fetches questions those tests hit `/eval/runs/<id>/questions`. `EvalView.test` and `App.test` answer `/eval/runs?recipe=` with `{ runs: [] }`, so they show no run and fetch no questions.
- `test/setup.ts` stubs `scrollIntoView`. jsdom has no layout: `scrollHeight` and `clientHeight` are 0.
- Baseline on `rag_eval` (42143ed): web 462 tests.

## Plan decisions

- **PD1: Tokens.** `tokens.css` gains `--size-drawer: 440px` (D3) and `--underline-match: 2px` (spec A8), next to `--border-tab`. `tokens.md` documents both (usage: Evaluation question drawer width; matched evidence underline). `styles.test.ts` adds `--size-drawer: 440px` to its layout-width list.
- **PD2: The right panel scrolls; the drawer overlays it.** `.panel` gets `position: relative` and `overflow: hidden`. `RecipeDetail` content goes in a new `.scroll` wrapper (`flex: 1; min-height: 0; overflow-y: auto`). The drawer is a sibling after `.scroll` (later in DOM order, spec A10), `position: absolute; inset: 0 0 0 auto; width: var(--size-drawer)`, with its own `overflow-y: auto`. The header with the fingerprint stays inside `.scroll` (it scrolls away; the design pins nothing).
- **PD3: `useRunQuestions` and `QuestionsCacheProvider`** in `src/hooks/useRunQuestions.tsx`.
  - The provider keeps, in refs, `cache: Map<number, QuestionsView>` and `inflight: Map<number, Promise<QuestionsView>>`. `load(id)` returns the in-flight promise when there is one, else starts `getQuestions(id)` with no abort signal (several consumers share it), stores the result and deletes the in-flight entry when it settles.
  - Without a provider the hook falls back to a module-private store created per hook instance, so `QuestionDrawer` renders in a unit test with no wrapper (same idea as `useToast`'s no-op fallback).
  - `useRunQuestions(runId, { enabled, active, metricsStatus? })`. Local state `{ runId, data, error, loading }`. The returned `data` is derived on render: local data when `local.runId === runId`, else the cached entry for `runId`, else undefined. So a run switch never shows the previous run's rows (C5).
  - An effect fetches when `enabled && active && runId !== null` and either nothing is cached, or `metricsStatus` is given and differs from the cached payload's. A ref keeps the last `runId:metricsStatus` it refetched for, so a payload that still comes back stale does not loop (C4).
  - Results that arrive after the run id changed or after unmount are stored in the cache but not set as local state. Errors are kept in local state only. `refresh()` drops the cache entry and loads again.
- **PD4: Pure models.**
  - `components/eval/spans.ts`: `splitSpans(text, spans): Segment[]`, `Segment = { text: string; matched: boolean }`, per spec A8.
  - `components/eval/questionModel.ts`: `outcome(entry, k): Outcome` (`{ kind: "error" | "excluded" | "hit" | "miss" | "notScored"; rank: number | null }`), `scoredKs(view)`, `defaultK(ks, preferred)`, `toQuestionRow(entry, k, goldenAvailable)`, `toDrawer(entry, k, { goldenAvailable, goldenVersion })`, `middleTruncate(title, max)`. Copy lives here.
  - Numbers: `lib/format.ts` gains `fixed(v, digits)` (`toFixed(digits)` or `—`), used for coverage (2) and chunk score (4). `TITLE_MAX_CHARS = 48` goes in `limits.ts`.
- **PD5: k state** (D2). `EvalView` holds `preferredK: number | null` in `useState` (it outlives the keyed `RecipeDetail`) and passes `k` and `onK` down. `QuestionsSection` computes `effectiveK = defaultK(scoredKs(view), preferredK)`. An effect calls `onK(effectiveK)` when the payload has scored ks and `effectiveK !== preferredK`, so the fallback replaces the preference (spec edge case 6). With no scored ks it changes nothing. The drawer gets `effectiveK`.
- **PD6: `useQuestionSelection({ shownId, questionable, ids, active })`** in `src/hooks/useQuestionSelection.ts`.
  - `q = useUrlParam("q")`. `open(id)` writes `q` by replace. `close()` removes it.
  - A ref holds the previous non-null `shownId`. When `shownId` becomes a different non-null id, `q` is removed (covers history click, D3 follow, trigger seed, cancel). The first non-null value only sets the ref, so a deep link keeps `q`.
  - `questionable === false` (shown run loaded, not `COMPLETE` / `INCOMPLETE`) removes `q`. `ids` loaded and not containing `q` removes it. While `ids` is undefined (loading), `q` stays.
  - Every removal effect runs only while `active` (spec A9). User actions only happen on the selected tab.
  - `useRecipeSelection.select(name)` writes `{ recipe: name, run: null, q: null }`.
- **PD7: `QuestionList`.** `useListboxNav(ids, q, open, optionId)` with `optionId = (i) => "q-opt-" + i`. An effect on `q` calls `nav.activate(q)` and scrolls that option into view, so Previous / Next move the active row and the amber bar together. `forwardRef` to the `<ul>`, so S2 can focus it on close. The list's `onKeyDown` handles `Escape` (when `q` is set) before passing other keys to `nav.onKeyDown`. The open row has `aria-selected="true"` and the `--bar-selected` amber bar (same CSS as `RecipeRow`).
- **PD8: `QuestionDrawer` props** (D1): `{ runId, questionId, questionIds?, k, goldenVersion, active, metricsStatus?, onNavigate(id), onClose(id) }`. It calls `useRunQuestions(runId, { enabled: true, active, metricsStatus })` itself; with S2 the cache makes it share S2's request. `questionIds` defaults to the payload order. A loaded payload without `questionId` renders nothing (S2's PD6 effect removes `q`; #7 handles its own). The heading has `tabIndex={-1}`; an effect on `questionId` focuses it. `Escape` on the drawer root calls `onClose(questionId)`.
- **PD9: Focus return in S2.** `QuestionList` takes `focusRequest: { id: string; n: number } | null`. When `n` changes, an effect calls `nav.activate(id)` and focuses the `<ul>`. S2's `onClose(id)` calls `close()` and sets `focusRequest = { id, n: n + 1 }`. The listbox logic stays inside `QuestionList`, and focus moves after the drawer unmounts.
- **PD10: `ChunkCard`.** `<article>` with a header (rank, title, score) and a `<p>` of segments. Matched segments are `<mark>`; the first gets `<span class="visually-hidden">matched evidence: </span>` (existing utility class if present, else a local one). Clamp with `-webkit-line-clamp: 6` while collapsed. A `useLayoutEffect` on the text sets `overflows = el.scrollHeight > el.clientHeight`; "Show more" renders only when `overflows || expanded`. Tests stub the two properties on the element prototype (U2). `ChunkCard` is keyed by `questionId + index`, so expanded state resets per question.
- **PD11: `Button` icon size.** New prop `size?: "default" | "icon"`. The type makes `aria-label: string` required when `size` is `"icon"`. CSS `.icon { width: var(--size-control); padding: 0; }`.
- **PD12: Icons.** `ChevronLeftIcon` (mirror of `ChevronIcon`'s path) and `DashIcon` (one horizontal stroke). Outcome icons: hit `CheckIcon`, miss `CrossIcon`, error `ErrorIcon`, excluded / not scored `DashIcon`. Close uses `CrossIcon`; Next uses `ChevronIcon`.
- **PD13: Motion.** The drawer root has a CSS `@keyframes` entry (opacity 0 → 1, `translateX(var(--motion-offset))` → 0), `--duration-base`, `--ease-out`. Reduced motion zeroes the duration through the tokens.
- **PD14: Fixtures.** `test/evalFixtures.ts` gains `wireContext(over)`, `wireQuestion(over)` (a hit at rank 1 with spans, matching spec API example) and `questionsBody(questions, over)`.
- **PD15: Test routing.**
  - `RecipeDetail.test.tsx`: the router answers any `GET /eval/runs/<id>/questions` that has no explicit route with `questionsBody([])`. Existing S/X/A tests keep their assertions.
  - New `RecipeDetail.questions.test.tsx` for L and the S2-level W tests (W1, W4, W5, W7, W8), with its own small router, to keep `RecipeDetail.test.tsx` (506 lines) from growing.
  - `QuestionDrawer.test.tsx` renders the drawer alone for W2, W3, W6 (fetch-on-demand, no provider and with one).
  - `EvalView.test.tsx` and `App.test.tsx` need no change (no run shown).
- **PD16: Task size.** At most 3 source files per task, plus its tests and CSS modules. One commit each.
- **PD17: Planning docs commit.** With the owner's go, task 0 commits the spec, this plan and the epic changes on `rag_eval`, then creates worktree `.worktrees/eval-ui-questions` on branch `feature/eval-ui-questions`.

## Components

| Component | Type | Purpose |
|---|---|---|
| `--size-drawer`, `--underline-match` | tokens | drawer width, span underline (PD1) |
| `Button` icon size, `ChevronLeftIcon`, `DashIcon` | UI | drawer header buttons, outcome icons (PD11, PD12) |
| `fixed`, `TITLE_MAX_CHARS`, question fixtures | lib, limits, test | numbers, title cut, test data (PD4, PD14) |
| `splitSpans` | pure function | matched segments (spec A8) |
| `outcome`, `scoredKs`, `defaultK`, `toQuestionRow`, `toDrawer`, `middleTruncate` | pure functions | every outcome and drawer rule (spec A3, A4, A7, D2) |
| `useRunQuestions`, `QuestionsCacheProvider` | hook + context | per-run cache, fetch on demand (spec A2, D1) |
| `ChunkCard` | component | chunk with `<mark>` spans, clamp (spec A8) |
| `QuestionList` | component | single-select listbox (spec A5) |
| `QuestionDrawer` | component | S3, generic (spec A6, A7, D1) |
| `useQuestionSelection` | hook | `q` param and removal rules (spec A9) |
| `QuestionsSection` | component | S2 section, k selector, states (spec A4, A5) |
| `RecipeDetail`, `EvalView` (changed) | components | wiring, scroll container, k state, provider (PD2, PD5) |

## New files

| File | Location | Purpose |
|---|---|---|
| `spans.ts`, `spans.test.ts` | `src/components/eval/` | M1–M3 |
| `questionModel.ts`, `questionModel.test.ts` | `src/components/eval/` | Q1–Q4, D1–D4 |
| `useRunQuestions.tsx`, `useRunQuestions.test.tsx` | `src/hooks/` | C1–C5 |
| `ChunkCard.tsx`, `.module.css`, `ChunkCard.test.tsx` | `src/components/eval/` | U1, U2 |
| `QuestionList.tsx`, `.module.css`, `QuestionList.test.tsx` | `src/components/eval/` | U3 |
| `QuestionDrawer.tsx`, `.module.css`, `QuestionDrawer.test.tsx` | `src/components/eval/` | W2, W3, W6 |
| `useQuestionSelection.ts` | `src/hooks/` | PD6 (covered by L7, W1, W4, W5, W8) |
| `QuestionsSection.tsx`, `.module.css` | `src/components/eval/` | spec A4, A5 |
| `RecipeDetail.questions.test.tsx` | `src/components/eval/` | L1–L7, W1, W4, W5, W7, W8 |

## Files to change

| File | What changes | Why |
|---|---|---|
| `src/styles/tokens.css`, `.planning/design/system/tokens.md` | two tokens | PD1, D3 |
| `src/styles/styles.test.ts` | `--size-drawer: 440px` in the width list | PD1, G2 |
| `src/components/ui/Button.tsx`, `Button.module.css` | `size="icon"` | PD11 |
| `src/components/ui/icons.tsx` | `ChevronLeftIcon`, `DashIcon` | PD12 |
| `src/components/ui/ui.test.tsx` | U4 | spec U4 |
| `src/lib/format.ts` (+ `format.test.ts`) | `fixed(v, digits)` | PD4 |
| `src/limits.ts` | `TITLE_MAX_CHARS` | spec A8 |
| `src/test/evalFixtures.ts` | question fixtures | PD14 |
| `src/hooks/useRecipeSelection.ts` | `select` clears `q` | PD6 |
| `src/components/eval/RecipeDetail.tsx`, `RecipeDetail.module.css` | `.scroll` wrapper, `QuestionsSection`, drawer, `useQuestionSelection` | PD2, spec A5, A6 |
| `src/components/eval/EvalView.tsx`, `EvalView.module.css` | provider, `preferredK`, panel `position`/`overflow` | PD2, PD3, PD5 |
| `src/components/eval/RecipeDetail.test.tsx` | default questions route | PD15, G1 |
| `.planning/epics/rag-eval-ui.md` | row 6 → planned (now), done (end) | tracking |

## Tasks

### Phase 0: Setup

| # | Task | Files |
|---|---|---|
| 0 | Owner go: commit the spec, the plan and the epic changes on `rag_eval`. `git worktree add .worktrees/eval-ui-questions -b feature/eval-ui-questions`. `npm ci` in the worktree's `services/web`. Confirm baseline `npm test` + `npm run build` green (462 tests) | planning docs |

### Phase 1: Foundations (parallel)

| # | Task | Files | Tests |
|---|---|---|---|
| 1 | Tokens, `Button` icon size, `ChevronLeftIcon` / `DashIcon` | `tokens.css` (+ `tokens.md`, `styles.test.ts`), `Button.tsx` (+ css), `icons.tsx` (+ `ui.test.tsx`) | U4, G2 |
| 2 | `fixed`, `TITLE_MAX_CHARS`, question fixtures | `format.ts` (+ test), `limits.ts`, `evalFixtures.ts` | `fixed` unit tests |
| 3 | `splitSpans` | `spans.ts` (+ test) | M1–M3 |

### Phase 2: Model and data (depends on 2)

| # | Task | Files | Tests |
|---|---|---|---|
| 4 | Outcome, row and drawer models | `questionModel.ts` (+ test) | Q1–Q4, D1–D4 |
| 5 | Questions cache hook and provider | `useRunQuestions.tsx` (+ test) | C1–C5 |

### Phase 3: Components (6 depends on 1, 3, 4; 7 on 4; 8 on 1, 5, 6)

| # | Task | Files | Tests |
|---|---|---|---|
| 6 | `ChunkCard` | `ChunkCard.tsx` (+ css, test) | U1, U2 |
| 7 | `QuestionList` listbox with Escape and focus request | `QuestionList.tsx` (+ css, test) | U3 |
| 8 | `QuestionDrawer`: shell, header, prev/next/close, states, loading/error | `QuestionDrawer.tsx` (+ css, test) | W2, W3, W6 |

### Phase 4: S2 wiring (9 depends on nothing new; 10 on 5, 7; 11 on 8, 9, 10)

| # | Task | Files | Tests |
|---|---|---|---|
| 9 | `useQuestionSelection`; `select` clears `q` | `useQuestionSelection.ts`, `useRecipeSelection.ts` | covered by task 11 |
| 10 | `QuestionsSection`: heading, k select, golden note, list, states, PD5 effect | `QuestionsSection.tsx` (+ css) | covered by L1–L6 |
| 11 | Wire into `RecipeDetail` (scroll wrapper, section, drawer, focus return) and `EvalView` (provider, `preferredK`, panel CSS); default questions route in the old test | `RecipeDetail.tsx` (+ css), `EvalView.tsx` (+ css), (+ `RecipeDetail.questions.test.tsx`, `RecipeDetail.test.tsx`) | L1–L7, W1, W4, W5, W7, W8, G1 |

### Phase 5: Gates

| # | Task | Files |
|---|---|---|
| 12 | `make test` green (web tests + build, rest of repo). `styles.test.ts` green (G2) | — |
| 13 | Review rounds (`/spartan:gate-review` or code review). Fixes in separate commits | as needed |
| 14 | Owner visual check: headless Playwright screenshots at 1440px and 1280px on a running stack (owner starts it with `GROQ_API_KEY`, needs a `COMPLETE` run on A): list at k 5 and 10, drawer on a hit and a miss beyond k, Previous / Next, Esc, a long chunk with "Show more", scrolling S2 | — |
| 15 | Build notes in this plan. With the owner's go: `--no-ff` merge into `rag_eval`, `make test` on the merge, epic row 6, spec and plan → done | plan, spec, epic |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---|---|---|
| A | 1, 2, 3 | separate files, no imports between them |
| B | 4, 5 | separate files, both need only task 2 |
| C | 6, 7, 9 | different files once their inputs exist |

| Sequential | Depends on | Why |
|---|---|---|
| 4, 5 | 2 | `fixed`, fixtures, `TITLE_MAX_CHARS` |
| 6 | 1, 3, 4 | `--underline-match`, `splitSpans`, `middleTruncate` |
| 7 | 4 | `toQuestionRow`, `DashIcon` via the model's icon kind |
| 8 | 1, 5, 6 | icon buttons, cache hook, chunk cards |
| 10 | 5, 7 | cache hook, list |
| 11 | 8, 9, 10 | wires everything |
| 12–15 | 11 | gates |

TDD per task: write the listed tests first (red), then the code (green). The tests are the spec's list; the `fixed` unit tests are a plan addition.

## Testing plan

| Spec test | Task | Covers |
|---|---|---|
| M1–M3 | 3 | A8 span rules; edge case 8 |
| Q1–Q4 | 4 | A3 outcome order, A4 ks, D2 default k, A5 row text and name; edge cases 4, 5, 16 |
| D1–D4 | 4 | A7 header, meta, coverage, chunk groups, notes; edge cases 2, 4, 10 |
| C1–C5 | 5 | A2 cache, dedupe, gating, errors, rescore refetch, no stale rows; edge cases 1, 12 |
| U1, U2 | 6 | A8 chunk header, marks, title fallbacks, clamp; edge cases 9, 10 |
| U3 | 7 | A5 listbox keyboard and selection |
| U4 | 1 | icon-only Button |
| W2, W3, W6 | 8 | A7 states, prev/next ends, fetch-on-demand (D1); edge case 11 |
| L1–L6 | 11 | A4, A5 section states, D2 k carry; edge cases 1–6, 11 |
| L7 | 11 | A9 removal on run/recipe change; edge case 13 |
| W1, W4, W5, W7, W8 | 11 | A6 open/focus/close, deep links, k with drawer open, tab switch; edge cases 7, 14 |
| G1 | 11 | existing tests with the default questions route |
| G2 | 1, 12 | tokens only, new widths declared |

Edge case 15 (`dir="auto"`) is checked as an attribute in U1 and U3. No data layer or API tests apply: the feature is UI-only, and `getQuestions` / `fromQuestions` are covered by #3 and #2. Business rules are tested as pure functions (Q, D, M).

## Gate 2

- [x] Follows existing patterns: pure models like `runCardModel.ts`, listbox through `useListboxNav`, URL through `urlState`, render functions in `RecipeDetail`, fixtures in `evalFixtures.ts`
- [x] Layers: components → hooks → `api/eval.ts`; no component calls `fetch`
- [x] Components in `components/eval`, shared UI in `components/ui`, hooks in `hooks`, helpers in `lib`
- [x] All new and changed files listed
- [x] Tasks small (≤ 3 source files), dependencies and parallel groups marked
- [x] Data layer / API tests: not applicable (UI-only); business logic as pure-function tests; UI tests planned
- [x] Every spec edge case mapped to a test

## Build notes (2026-12-31)

**Branch** `feature/eval-ui-questions` in `.worktrees/eval-ui-questions`, from `rag_eval` 12debce (planning docs commit).

**Commits**: afeda0c (tokens, icon Button, icons, `fixed`, `splitSpans`, fixtures), 00b74e9 (question model, `useRunQuestions` cache), 6b16863 (`ChunkCard`, `QuestionList`, `QuestionDrawer`), 176f753 (S2 wiring, `q`, k state), 4be47bb (review round 1), 14be4ff (span offsets as code points), a65b394 (explicit drawer role), e219b71 (build notes), e3e0808 (0/1 hit flags).

**Results**: web 523 tests (baseline 462), `npm run build` green, `make test` green (on 176f753; web re-run green after the fixes).

**Review**: round 1 NEEDS CHANGES (M1 a stale focus request stole focus when the list remounted after a run switch; M2 unused `listRef` plumbing; LOWs: forced refetch reused a pending request, local data shadowed the shared cache, `DEFAULT_HIT_K` to `limits.ts`). All fixed, with regression test "W4 after a close…". Round 2 PASS.

**Deviations from the plan / spec**
- `RecipeDetail` owns `useRunQuestions` (it needs `ks` and `k` for the drawer and the D2 write-back); `QuestionsSection` is presentational.
- `OutcomeIcon.tsx` added (shared by the list and the drawer).
- `q` clearing lives in `useQuestionSelection`; `useRunSelection.ts` is unchanged. `useRecipeSelection.select` clears `q`.
- S2 mounts the drawer only after the questions payload loads (W5); the drawer's own skeleton and error states serve the generic path (W6, #7).
- No scored k (stale or unscored run): the drawer shows one "Retrieved chunks" group (not in design §5).
- `matched_spans` offsets are code points (analytics slices a Python `str`); `splitSpans` maps them to UTF-16 indices. Assumes analytics computes them on the same text it returns.
- `fixed()` unit tests and the `DEFAULT_HIT_K` limit are plan additions.

**Gotchas**
- A one-shot focus request passed as a prop must be consumed (ref seeded on mount) or a remounted child replays it.
- `npx prettier` is not configured in `services/web`; running it reflows existing files.

**Visual check (task 14, 2026-12-31)**: stack `eval-ui-questions` (`make stack` from this worktree, fresh volumes), run #1 on A COMPLETE (R@5 0.857). Headless Playwright at 1440 and 1280 (`/tmp/eval-ui-questions-shots/`). It found a real bug: analytics `score.py` stores `int(hit)`, so `scores.hit` arrives as 0/1, not booleans, and every row read "not scored". Fixed in the client mapper `fromQuestionScores` (e3e0808, test in `evalTypes.test.ts`, fixtures now send 0/1); the #3 wire type and this spec's API example were wrong. After the fix: 25 rows, 18 hits / 3 misses / 4 excluded at k 5 (matches the API), 1 miss at k 10; k options 1,3,5,10; drawer on a hit (heading focused, 2 marks, `q` written), on a miss ("Miss at k = 5 (first hit at rank 8)", Beyond group), Next, Show more / Show less, Esc (drawer gone, list focused, `q` removed), S2 scrolls; no page errors. Notes: at 1280 the drawer covers the right part of the question rows (overlay by design); long titles show the middle cut plus a CSS ellipsis in the header, with the full title on the caption line; chunk text shows raw markdown (`###`) with line breaks kept.

**Pending owner**: go for `--no-ff` merge into `rag_eval`, epic row 6 + spec + plan → done; stack teardown.
