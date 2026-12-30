# Plan: SPA shell and eval API client

**Spec**: `.planning/specs/eval-ui-shell.md`
**Epic**: `rag-eval-ui`, feature 3
**Created**: 2026-12-30
**Status**: done (merge 63a54dd)

---

## Stack

Vite + React 19 + TypeScript SPA in `services/web` (not Next.js). Vitest + Testing Library on jsdom, fake timers, and `src/test/fakeFetch.ts`. `make test` runs `npm test && npm run build` for web. Center, analytics and compose are untouched.

## Facts checked while planning (2026-12-30)

- `TwoPanelLayout` exists only as the `.main` grid in `App.module.css`: two columns, `--size-docs-panel` and `minmax(0, 1fr)`, with `gap` and `padding` of `--space-8`. The panels (`DocumentsPanel`, `AskPanel`) own their card styling (`.panel` in their CSS modules: border, `--radius-panel`, `--color-surface`, `--space-6` padding, `h2` in `--text-h2`).
- `styles.test.ts` fails on any px value other than `±1px` in a CSS module, and on any hex color. The tab underline (2px, design §2.1) therefore needs a token. `tokens.css` has `--border-dragover: 2px` and `--bar-selected: 3px`, but nothing named for tabs.
- The header is `display: flex; justify-content: space-between` with two children, the title block and `.note`. The tabs go into a new left group next to the title block.
- No code uses `history` or `location` yet. jsdom supports `pushState` and `replaceState`, and they don't fire `popstate`.
- `test/fixtures.ts` has `setVisibility`, and `test/fakeAsk.ts` has `controlled()` for driving an Ask stream. `renderHook` comes from `@testing-library/react` 16.
- The analytics wire shapes are confirmed in `api/app.py`, `api/views.py` (`run_view`, `run_list_view`, `metrics_view`, `question_entry`, `_context_view`, `recipe_entry`) and `compare.py` (`compare`, `_identity`, `_flips`, `_metrics`, `_pair`). Per-question `scores` is `{hit: {k: bool}, coverage: {k: number}, rr, first_hit_rank}`.
- `main.tsx` renders `<App />` under `StrictMode`.

## Plan decisions

- **PD1: A new token, `--border-tab: 2px`.** It goes in `tokens.css` next to `--border-dragover`, and in the `tokens.md` sizes table ("Selected tab underline width, `rag-eval-ui`"). It is a size token, not a color, font, radius or shadow, so the spec's G2 still holds.
- **PD2: Tab panels and `hidden`.** Each tabpanel wrapper gets `.tabpanel { flex: 1; min-height: 0; display: flex; flex-direction: column; }` and `.tabpanel[hidden] { display: none; }`, because a class `display` overrides the attribute otherwise. The fade is `animation: fade-in var(--duration-base) var(--ease-out)` on `.tabpanel:not([hidden])`; reduced motion zeroes it through the token.
- **PD3: `TwoPanelLayout` is a grid wrapper only.** It is `TwoPanelLayout({ left, right, className? })` and renders `<main>`-free markup: a `div` with the `.main` grid. The page's single `<main>` wraps both tab panels in `App`. Panels keep their own card styles. The Evaluation frame adds a small `EvalView.module.css` with the same panel card rules (the `DocumentsPanel` values: tokens only).
- **PD4: Header markup.** The new structure is `<header><div class=lead>{title block}<Tabs/></div><p class=note/></header>`. `.lead` is `display: flex; align-items: center; gap: var(--space-8); min-width: 0`. The subtitle gets `overflow: hidden; text-overflow: ellipsis; white-space: nowrap` and `title={subtitle}` (design §2.1, 1280px).
- **PD5: URL helper events.** `writeParams` calls `history.pushState` or `replaceState`, then dispatches `new Event("urlstatechange")` on `window`. `useUrlParam(name)` is a `useSyncExternalStore` that subscribes to `popstate` and `urlstatechange` and reads `new URLSearchParams(location.search).get(name)`. Every reader updates on both its own writes and Back/Forward. Params are kept by mutating a `URLSearchParams` copy, and the path and hash are preserved.
- **PD6: Tab state lives in the URL only.** `App` derives `tab` with `useUrlParam("tab") === "eval" ? "eval" : "ask"`. Selecting Evaluation calls `writeParams({ tab: "eval" }, "push")`; selecting Ask calls `writeParams({ tab: null }, "push")`. Selecting the already-selected tab writes nothing.
- **PD7: `usePoll` mechanics.**
  - It uses a `setTimeout` chain with refs: `timer`, `ctrl` (an `AbortController`), `fetcherRef` and `isDoneRef`.
  - One effect depends on `[key, active, visible, intervalMs]`:
    - When `key === null` or the hook is not running, it clears the timer, aborts, and returns.
    - Otherwise it fetches now, unless `isDone(data)` holds for the current key's data, and schedules the next fetch after the fetch settles.
    - Its cleanup clears the timer and aborts.
  - A key change also resets the state through a `keyRef` comparison inside the same effect, before fetching.
  - State updates are guarded by `ctrl.signal.aborted`, and `aborted` `EvalError`s are dropped.
  - `refresh` is a stable `useCallback`. It returns early while `ctrl.current` is in flight and otherwise runs the same `run()`.
  - `lastOkAt` is `Date.now()` at success, so fake timers control it.
  - The return type is `{ data: T | undefined; error: EvalError | undefined; loading: boolean; lastOkAt: number | undefined; refresh: () => void }`. `loading` is true only while a request is in flight.
- **PD8: P10 restated (StrictMode).** In dev, StrictMode mounts, unmounts and remounts, so the first mount's fetch starts and is aborted by the cleanup. P10 becomes: under `<StrictMode>`, (a) the first mount's request is aborted, (b) exactly one request completes per interval after that, and (c) `vi.getTimerCount()` is 0 after unmount. This is the spec's intent ("no duplicate polling loop and no leaked timer", edge case 9), stated so it can hold.
- **PD9: Non-JSON error bodies.** `eval.ts` reads the body once with `res.text()`, then `JSON.parse`s it in a `try`. A 2xx parse failure throws `network` and keeps `status`, and its message is "Couldn't reach the evaluation service." A non-2xx parse failure falls back to `HTTP <status>`. `fetch` rejecting with an `AbortError` `DOMException` becomes `aborted`; any other rejection becomes `network`.
- **PD10: Mappers default, never throw.** A missing scalar becomes `null`, a missing list `[]` and a missing map `{}`. `status` goes through `toRunStatus` (unknown becomes `"FAILED"`, spec A4/M5). The domain types are exported from `evalTypes.ts`, and `eval.ts` imports them. Only `compare` keeps nested `{a, b, delta}` pairs as `MetricPair` (`{ a: number | null; b: number | null; delta: number | null }`).
- **PD11: Where `active` comes from.** `EvalView` receives `active={tab === "eval"}` from `App`. #3 doesn't use it yet, apart from a test that the prop is passed. #4 passes it to `usePoll`.
- **PD12: Test URL hygiene.** `App.test.tsx` gets `afterEach(() => history.replaceState(null, "", "/"))`, so tab pushes don't leak between tests. `urlState.test.ts` does the same.
- **PD13: Task size.** Each task is at most 3 source files plus its own test file and CSS module, like the earlier web plans. Each task is one commit.
- **PD14: Planning docs commit.** With the owner's go, task 0 commits the spec, this plan and the epic row on `rag_eval` before the worktree is created. This is the same as eval-ui-api PD9.

## Components

| Component | Type | Purpose |
|---|---|---|
| `EvalError` | error class | one typed error for every `/eval/*` failure (D3, A2) |
| eval client (7 functions) | API module | typed calls through center (A3) |
| `from…` mappers, `toRunStatus`, `isTerminal` | pure functions | wire to domain (A4, PD10) |
| `usePageVisible` | hook | `document.visibilityState` as state |
| `usePoll` | hook | shared polling (A5, PD7) |
| `readParam`, `writeParams`, `useUrlParam` | URL helper | query-string state for `tab` now, the other params later (D1, A6, PD5) |
| `refreshReason`, `refreshText` | pure functions | §3.3 copy from an `EvalError` (A8) |
| `Tabs` | UI component | WAI-ARIA tablist with automatic activation (A7) |
| `TwoPanelLayout` | UI component | the shared two-column grid (D2, PD3) |
| `ServiceUnavailable` | UI component | the 503 card (A8) |
| `RefreshStatus` | UI component | the "Can't refresh" line (A8) |
| `EvalView` | page component | the Evaluation frame (D2) |

## File locations (new)

All paths are under `services/web/src/`.

| File | Purpose |
|---|---|
| `api/evalTypes.ts` | wire and domain types, mappers, `toRunStatus`, `isTerminal` |
| `api/evalTypes.test.ts` | M1–M5 |
| `api/eval.ts` | `EvalError` and the client functions |
| `api/eval.test.ts` | C1–C6 |
| `hooks/usePageVisible.ts` | visibility state |
| `hooks/usePoll.ts` | polling hook |
| `hooks/usePoll.test.ts` | P1–P10 |
| `lib/urlState.ts` | URL helper |
| `lib/urlState.test.ts` | U1–U2 |
| `lib/evalErrors.ts` | `refreshReason`, `refreshText` |
| `lib/evalErrors.test.ts` | T8 (the pure part) |
| `components/ui/Tabs.tsx`, `Tabs.module.css` | tabs |
| `components/ui/TwoPanelLayout.tsx`, `TwoPanelLayout.module.css` | grid |
| `components/ui/ServiceUnavailable.tsx`, `ServiceUnavailable.module.css` | 503 card |
| `components/ui/RefreshStatus.tsx`, `RefreshStatus.module.css` | "Can't refresh" line |
| `components/eval/EvalView.tsx`, `EvalView.module.css` | Evaluation frame |

## Files to change

| File | What changes | Why |
|---|---|---|
| `services/web/src/limits.ts` | add `EVAL_RECIPES_POLL_MS = 10000` and `EVAL_RUN_POLL_MS = 2000` with design refs | spec A1 |
| `services/web/src/styles/tokens.css` | add `--border-tab: 2px` | PD1 |
| `services/web/src/App.tsx` | header `.lead` with `Tabs`; `<main>` wraps two tab panels; Ask content goes into `TwoPanelLayout`; Evaluation renders `EvalView`; tab state from the URL | spec D1, D2, A6, A7; PD4, PD6 |
| `services/web/src/App.module.css` | `.main` moves to `TwoPanelLayout.module.css`; add `.lead`, `.tabpanel`, `.tabpanel[hidden]`, fade keyframes, subtitle ellipsis | PD2, PD4 |
| `services/web/src/App.test.tsx` | T1, T3–T7; URL reset `afterEach` | spec tests, PD12 |
| `services/web/src/components/ui/ui.test.tsx` | Tabs (T2), ServiceUnavailable and RefreshStatus (T8) | spec tests |
| `.planning/design/system/tokens.md` | `--border-tab` row | PD1 |
| `.planning/design/system/components.md` | `TwoPanelLayout` row notes the component, and the `Tabs` props match the code | keep the design system true |
| `.planning/epics/rag-eval-ui.md` | row 3 status | workflow |

## Tasks

### Phase 0: Setup (owner go needed)

| # | Task | Files |
|---|---|---|
| 0 | Commit the planning docs on `rag_eval` (spec, plan, epic row). Create the worktree `.worktrees/eval-ui-shell` on the new branch `feature/eval-ui-shell` from that commit. Run `npm ci` in `services/web` in the worktree, then a baseline `npm test` and `npm run build`. | `.planning/specs/eval-ui-shell.md`, `.planning/plans/eval-ui-shell.md`, `.planning/epics/rag-eval-ui.md` |

### Phase 1: Types, client and pure helpers (TDD, each red then green)

| # | Task | Files | Tests |
|---|---|---|---|
| 1 | Wire and domain types, mappers, `toRunStatus`, `isTerminal`. Also the poll constants. | `api/evalTypes.ts`, `api/evalTypes.test.ts`, `limits.ts` | M1–M5 |
| 2 | `EvalError` and the 7 client functions | `api/eval.ts`, `api/eval.test.ts` | C1–C6 |
| 3 | URL helper | `lib/urlState.ts`, `lib/urlState.test.ts` | U1–U2 |
| 4 | `refreshReason` and `refreshText` | `lib/evalErrors.ts`, `lib/evalErrors.test.ts` | T8 (pure) |

### Phase 2: Hooks (depends on task 2 for the `EvalError` type)

| # | Task | Files | Tests |
|---|---|---|---|
| 5 | `usePageVisible` and `usePoll` | `hooks/usePageVisible.ts`, `hooks/usePoll.ts`, `hooks/usePoll.test.ts` | P1–P10 (P10 per PD8) |

### Phase 3: UI components

| # | Task | Files | Tests |
|---|---|---|---|
| 6 | `Tabs` and the `--border-tab` token | `components/ui/Tabs.tsx` + `.module.css`, `styles/tokens.css`, `components/ui/ui.test.tsx` | T2 (unit: roles, `aria-selected`, roving `tabIndex`, Left/Right wrap, Home/End, `onSelect` calls) |
| 7 | `ServiceUnavailable` and `RefreshStatus` | `components/ui/ServiceUnavailable.tsx` + `.module.css`, `components/ui/RefreshStatus.tsx` + `.module.css`, `components/ui/ui.test.tsx` | T8 (render) |
| 8 | `TwoPanelLayout`. The Ask view switches to it with no visual change. | `components/ui/TwoPanelLayout.tsx` + `.module.css`, `App.tsx`, `App.module.css` | G1 (the existing `App.test.tsx` and panel tests pass unchanged) |

### Phase 4: Page wiring (depends on tasks 3, 6 and 8)

| # | Task | Files | Tests |
|---|---|---|---|
| 9 | `EvalView` frame. Header tabs, two tab panels, tab state from the URL. | `components/eval/EvalView.tsx` + `.module.css`, `App.tsx`, `App.module.css`, `App.test.tsx` | T1, T3, T4, T5, T6, T7; T2 through `App` (Right moves Ask to Evaluation) |

### Phase 5: Docs, review, ship

| # | Task | Files |
|---|---|---|
| 10 | Design-system docs: the `--border-tab` row, and `TwoPanelLayout` and `Tabs` matching the code | `.planning/design/system/tokens.md`, `.planning/design/system/components.md` |
| 11 | Full `make test` in the worktree. Gate 3.5 review (`phase-reviewer`) on the diff against `rag_eval`, plus fix rounds. Visual check: `npm run dev` with center down, Evaluation shows the frame and Ask still loads (its own "Couldn't reach the server" state). Build notes go in this plan. | as review finds |
| 12 | With the owner's go: `--no-ff` merge into `rag_eval`, `make test` on the merge, epic row 3 set to done, plan and spec status set to done | `.planning/epics/rag-eval-ui.md`, this plan, the spec |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---|---|---|
| A | 1, 3, 4, 6, 7, 8 | independent files (6 and 7 both append to `ui.test.tsx`, so run them one after the other when one agent builds) |

| Sequential | Depends on | Why |
|---|---|---|
| 2 | 1 | imports the domain types |
| 5 | 2 | `EvalError` type, `aborted` kind |
| 9 | 3, 6, 8 | URL helper, `Tabs`, `TwoPanelLayout` |
| 10 | 6, 8 | docs match the code |
| 11 | 1–10 | review needs everything |
| 12 | 11 + owner go | merge |

One builder working in order: 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12.

## Testing plan

| Layer | Tests | Spec trace |
|---|---|---|
| Data mapping (wire to domain) | M1–M5 | A4, edge case 11 |
| Client / API boundary (fake `fetch`, no server) | C1–C6 | A2, A3, edge cases 6, 7, 12 |
| Business logic: polling | P1–P10 | A5, edge cases 2, 3, 4, 5, 9, 10 |
| URL state | U1–U2, T5, T6 | D1, A6, edge case 8 |
| UI components | T2, T8 | A7, A8 |
| Page integration | T1, T3, T4, T7 | D2, edge case 1 |
| Regression | G1, G2 | Goal (last bullet), PD1 |

No data layer or HTTP server tests: #3 changes no server code (spec "Data Model" and "API Changes"). The end-to-end `503` path in a real browser is #8.

Edge-case coverage: 1→T4, 2→P3 and P4, 3→P2, 4→P7 and P8, 5→P5, 6→C4, 7→C3, 8→T5 and T6, 9→P10, 10→P6, 11→M5, 12→C2 (`422`).

## Risks

- **Fake timers and `renderHook`.** `usePoll` tests need `vi.advanceTimersByTimeAsync` inside `act`, like `useDocuments.test.ts`. The `jest` shim in `test/setup.ts` already makes user-event work under fake timers.
- **The Ask test suite depends on `App` markup.** Task 8 must keep the DOM order and roles of the panels. Task 9 adds the tablist before them. The existing queries are by role and name, so they should survive.
- **Subtitle ellipsis at 1280px** can't be checked in jsdom. It is covered by the manual visual check in task 11.

## Gate 2

- [x] Follows the existing patterns: `Wire*` + `from…` mappers (`api/types.ts`), the hooks with abort and visibility of `useDocuments`, CSS modules on tokens only, components in `components/ui` and features in `components/<area>`.
- [x] Layering: components call hooks, hooks call the client, the client calls `fetch`. No component calls `fetch`.
- [x] Every new file is listed with its location, and every changed file is listed.
- [x] Tasks are small (at most 3 source files plus test and CSS), with one commit each.
- [x] Dependencies and parallel/sequential groups are marked.
- [x] Tests planned for mapping, client, hook logic, UI and page integration. Data layer and HTTP server tests are N/A and the reason is stated.
- [x] Every spec edge case maps to a test.

## Build notes (2026-12-30)

- Commits on `feature/eval-ui-shell` (from 46a341f): 76cda18 (client, types, URL helper, refresh copy), 1be3dd5 (hooks), ba99a04 (tabs, frame, shared states), 977d97d (design docs), 05051f2 (review round 1).
- Commits are per phase, not per task (PD13), following the build workflow's batching.
- `make test` green after the fixes: web 319 tests and build OK, analytics 1406, the other Python suite 1009. Go suites green too.
- Review (phase-reviewer):
  - Round 1: NEEDS CHANGES. Fixed:
    - MEDIUM: `usePoll` showed stale data on A → B → A before B settled. The snapshot now resets during render on any key change. New P8 case.
    - LOW: `eval.ts` checks `signal.aborted` before classifying an error. Two new C5 cases.
  - Round 1, kept with reasons the reviewer accepted:
    - `id: number | null`, per PD10.
    - `endpoint` mapped, per spec A4.
    - `active` exposed as `data-active` until #4, per A1 and PD11.
  - Round 2: PASS.
- Gotchas:
  - A CSS comment containing "1280px" fails the `styles.test.ts` px ban.
  - dom-testing-library computes no accessible name for a `hidden` tabpanel, so tests find panels by id (`panel-ask`, `panel-eval`).
- Not done by the agent: the manual visual check (subtitle ellipsis at 1280px, tab underline, fade). It needs the owner's browser: `npm run dev` in `services/web`.
