# Spec: SPA shell and eval API client

**Created**: 2026-12-30
**Status**: done (merge 63a54dd)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-ui`, feature 3
**Source**: epic brief #3; `.planning/design/screens/rag-eval-ui.md` §2 (header, tabs, layout, URL), §3.3 (`503` and "Can't refresh" states), §3 and §4 (poll cadence), §7 (Tabs), §8 (tab fade), §9 (tabs a11y); `specs/eval-proxy.md` (D1 `{"detail"}` errors, D3 `504`); `specs/eval-ui-api.md` (wire fields)
**Size**: S (about 1 day)

---

## Problem

The eval loop only works headless today. #1 added the center `/eval/*` proxy and #2 added the fields the screens need, but the SPA has no way to reach an Evaluation view, no typed client for `/eval/*`, and no shared handling for "analytics down". If S1–S4 (#4–#7) each built these themselves, they would end up with four copies of the error parsing, four polling loops and four different ideas of what a `503` looks like.

## Goal

- The header has Ask / Evaluation tabs. The Ask view is unchanged and stays mounted, so a streaming answer survives a tab switch.
- One typed client covers all 7 analytics endpoints through `/eval/*`. It parses `{"detail"}` errors into a single `EvalError` and treats `503` and `504` the same.
- One polling hook pauses on a hidden page or an inactive tab, never overlaps requests, stops on terminal states and keeps the last good data.
- Shared `ServiceUnavailable` and `RefreshStatus` components render the design §3.3 copy, so #4–#7 only wire them in.
- `?tab=eval` opens the Evaluation tab; Back/Forward move between tabs.
- Every existing web test passes unchanged, except header tests that gain the tabs.

## User stories

1. **As the owner**, I want an Evaluation tab beside Ask, so I can reach the eval screens without leaving the app. Switching back to Ask doesn't cut off an answer that's still streaming.
2. **As the owner**, when analytics is down I want a clear "Evaluation service unavailable" state that recovers by itself, while Ask keeps working.
3. **As the builder of #4–#7**, I want one typed client and one polling hook, so each screen only handles its own rendering and states.
4. **As a colleague given a link**, I want `?tab=eval` to open the Evaluation tab directly, and Back/Forward to move between tabs.

## Owner decisions (Q&A 2026-12-30)

- **D1: URL split.** #3 owns only the `tab` parameter, plus a small URL-state helper (read on load, push or replace, `popstate`). #4–#7 use the helper to wire `recipe`, `run`, `q` and `compare` themselves.
- **D2: Frame plus shared states, no data.** `TwoPanelLayout` is extracted from the `.main` grid in `App.module.css`. The Evaluation tab renders a left panel titled "Recipes" with an empty body, and a right panel with the nothing-selected state, "Select a recipe to see its runs." (design §4.5). `ServiceUnavailable` and `RefreshStatus` ship as components with their own tests. #3 makes **no** `/eval/*` request at runtime; #4 makes the first `GET /eval/recipes` and wires the states in. Until #4 merges, the Evaluation tab on `rag_eval` has no content. That's accepted.
- **D3: A separate `EvalError` in a new `api/eval.ts`.** The existing `ApiError` in `api/http.ts`, and the Ask, upload and documents code, stay untouched.

## Agent defaults (owner may veto)

- **A1: Files.**
  - `src/api/evalTypes.ts`: wire types (snake_case), domain types (camelCase), and one `from…` mapper per type, following the existing `api/types.ts` pattern (a missing field gets a default; unknown fields are ignored).
  - `src/api/eval.ts`: `EvalError` and the 7 client functions.
  - `src/hooks/usePoll.ts`: the polling hook.
  - `src/hooks/usePageVisible.ts`: `document.visibilityState` as state. `useDocuments` keeps its own copy, so it is not touched.
  - `src/lib/urlState.ts`: the URL helper.
  - `src/lib/evalErrors.ts`: `refreshReason(error)` and `refreshText(reason)`, for the §3.3 copy.
  - `src/components/ui/Tabs.tsx`, `TwoPanelLayout.tsx`, `ServiceUnavailable.tsx`, `RefreshStatus.tsx`, each with a CSS module.
  - `src/components/eval/EvalView.tsx`: the D2 frame. It takes `active: boolean`, for #4–#7 to pass to `usePoll`.
  - `App.tsx`: header tabs and two tab panels. `App.module.css`: `.main` moves into `TwoPanelLayout`.
  - `limits.ts`: `EVAL_RECIPES_POLL_MS = 10000` (design §3) and `EVAL_RUN_POLL_MS = 2000` (design §4).
- **A2: `EvalError` kinds.**

  | Kind | When |
  |---|---|
  | `unavailable` | `503` or `504` |
  | `notFound` | `404` |
  | `conflict` | `409` |
  | `invalid` | `400` or `422` |
  | `server` | any other non-2xx |
  | `network` | `fetch` rejected, or a 2xx body that is not JSON (eval-proxy edge case 2) |
  | `aborted` | the caller's `AbortSignal` fired |

  `status` holds the HTTP status when there was one. `message` is chosen this way:
  - When `detail` is a string, it is `detail`.
  - When `detail` is a list (FastAPI `422`), it is the items' `msg` values joined with `"; "`.
  - Otherwise (no body, not JSON, other shape), it is `HTTP <status>`.

  Error bodies are read once and never throw while being parsed.
- **A3: Client functions.** All paths are relative (`/eval/...`), like the existing client, so the dev-server proxy and center serve them. Each function takes an optional `AbortSignal`.

  | Function | Request | Returns |
  |---|---|---|
  | `getRecipes(signal?)` | `GET /eval/recipes` | `RecipesView` (`currentGoldenVersion`, `recipes[]`) |
  | `listRuns(recipe, signal?)` | `GET /eval/runs?recipe=<enc>` | `RunListItem[]` |
  | `getRun(id, signal?)` | `GET /eval/runs/<id>` | `RunDetail` |
  | `getQuestions(id, signal?)` | `GET /eval/runs/<id>/questions` | `QuestionsView` |
  | `triggerRun(recipe, signal?)` | `POST /eval/runs`, body `{"recipe"}` | `TriggerResult` (`RunView` + `created`) |
  | `cancelRun(id, signal?)` | `POST /eval/runs/<id>/cancel` | `void` |
  | `getCompare(a, b, signal?)` | `GET /eval/compare?a=<a>&b=<b>` | `CompareView` |

  Query values are built with `URLSearchParams`. Run ids are integers; the client does not validate them, and analytics' `404`/`422` is the authority.
- **A4: Domain types.** These mirror the current analytics JSON (`api/app.py`, `api/views.py`, `compare.py`) after #2:
  - `RunStatus` = `"QUEUED" | "PREPARING" | "COLLECTING" | "SCORING" | "COMPLETE" | "INCOMPLETE" | "FAILED"`. `isTerminal(status)` is true for the last three. An unknown status string maps to `"FAILED"`, because the UI must never poll it forever.
  - Per-k maps (`recall_at`, `mean_coverage_at`, `hit`, `coverage`, flips) stay keyed by the string k (`"5"`), as on the wire.
  - Timestamps stay ISO strings (UTC, `Z`). Formatting is the screens' job (`lib/time.ts`).
  - `endpoint` is mapped but marked "do not render" in a comment (design §4, #2 D2).
- **A5: `usePoll<T>(fetcher, options)`.** The options are:
  - `key: string | null`. `null` disables the hook. A new key drops the data and error and fetches at once.
  - `intervalMs: number`.
  - `active: boolean`. This is the caller's tab state.
  - `isDone?: (data: T) => boolean`.

  The hook returns `{ data, error, loading, lastOkAt, refresh }`. It behaves like this:
  - It fetches once when it mounts with a key. After that it schedules the next fetch `intervalMs` **after the previous one settles**, so requests never overlap.
  - It runs only while `active && pageVisible`. When it becomes active or visible again, it fetches once at once, unless `isDone` already holds.
  - It stops scheduling once `isDone(data)` is true. `refresh()` still fetches once.
  - A failure sets `error` and keeps `data` and `lastOkAt`. A success clears `error`.
  - It aborts the in-flight request on unmount and on a key change. `aborted` errors are never stored, and no state updates after unmount.
  - `refresh()` while a request is in flight does nothing.
  - `fetcher` may change identity on every render; the hook reads it through a ref.
- **A6: URL helper.**
  - `readParam(name)` reads a parameter from `location.search`.
  - `writeParams(patch, mode: "push" | "replace")` sets or deletes parameters, keeps the rest, and calls `history.pushState` or `history.replaceState`.
  - `useUrlParam(name)` re-reads on `popstate`.

  For `tab`, Ask is the absence of the parameter and Evaluation is `tab=eval`. Any other value reads as Ask, silently. A tab change pushes and keeps the other parameters, so a return to Evaluation can restore the eval state wired later.
- **A7: Tabs.** These follow design §2.1 and §7:
  - The tablist has `aria-label="Views"`. Each tab has `aria-controls`, and each panel has `role="tabpanel"` with `aria-labelledby`.
  - The selected tab has `tabIndex=0`; the other has `-1`.
  - Left and Right wrap, move focus and select. Home and End do the same for the first and last tab.
  - The unselected panel stays mounted with the `hidden` attribute. The selected panel fades in with `--duration-base` `--ease-out`.
  - Tokens only, with no amber.
- **A8: Shared states.** The copy is from design §3.3:
  - `ServiceUnavailable({ onRetry, retrying? })` renders an error icon, "Evaluation service unavailable", the line "Center can't reach analytics. The Ask tab still works." and a secondary "Try again" button. The button is busy while `retrying`.
  - `RefreshStatus({ reason })` renders a muted line with a spinner. With `"unavailable"` it reads "Can't refresh · evaluation service unavailable"; with `"retrying"` it reads "Can't refresh · retrying".
  - `refreshReason(error)` returns `"unavailable"` for kind `unavailable` and `"retrying"` for anything else.

## Requirements

### Must have

- Header tabs per A7. The Ask panel content is unchanged and stays mounted (D2).
- The Evaluation panel shows the D2 frame inside `TwoPanelLayout`. Ask uses the same `TwoPanelLayout`, with no visual change.
- `api/eval.ts` and `api/evalTypes.ts` per A2–A4.
- `usePoll` and `usePageVisible` per A5.
- `urlState` per A6, with `tab` wired in `App`.
- `ServiceUnavailable`, `RefreshStatus` and `evalErrors` per A8.
- `EVAL_RECIPES_POLL_MS` and `EVAL_RUN_POLL_MS` in `limits.ts`.
- `npm run build` and `npm test` stay green.

### Nice to have

- A `useEvalTab()` context, so deep children read `active` without prop drilling. Add it only if #4's plan shows prop drilling past two levels.

### Out of scope

- S1–S4 content (recipe rows, run card, drawer, compare): #4–#7.
- The `recipe`, `run`, `q` and `compare` URL parameters (D1).
- Toasts and live-region announcements for eval actions: #4–#7, which call the existing `useToast` and `useAnnounce`.
- Playwright: #8.
- Any server change (center, analytics, compose) and SSE.
- An Ask view redesign. Only the header gains tabs.
- Refactoring `useDocuments` onto `usePoll`.

## Data Model

None. No server or storage change.

## API Changes

None on the server. The client consumes the existing analytics API through center (`/eval/*`, eval-proxy). Error bodies the client parses:

```json
{"detail": "run 42 not found"}                                   // 404, 409, 500 from analytics
{"detail": "evaluation service unavailable"}                      // 503 from center
{"detail": "evaluation service timed out"}                        // 504 from center
{"detail": [{"loc": ["body", "recipe"], "msg": "String should have at least 1 character", "type": "string_too_short"}]}  // 422
```

Mapping examples:

| Response | `EvalError` |
|---|---|
| `503 {"detail":"evaluation service unavailable"}` | `unavailable`, 503, "evaluation service unavailable" |
| `504 {"detail":"evaluation service timed out"}` | `unavailable`, 504, "evaluation service timed out" |
| `409 {"detail":"runs are not comparable: k"}` | `conflict`, 409, "runs are not comparable: k" |
| `422` list as above | `invalid`, 422, "String should have at least 1 character" |
| `502` with an HTML body | `server`, 502, "HTTP 502" |
| `200` with a cut-off body | `network`, status 200, "Couldn't reach the evaluation service." |
| `fetch` rejects | `network`, no status, "Couldn't reach the evaluation service." |

## UI Changes

**Files to change:** `App.tsx`, `App.module.css`, `limits.ts`, plus the new files in A1.

**Header (design §2.1):** "Pucho" and the subtitle on the left, then the tablist `--space-8` after the title block, vertically centered in the 64px header, then the data note on the right, which shows on both tabs. Tab labels use `--text-body-strong`, a min height of `--size-control` and horizontal padding of `--space-3`.
- The selected tab uses `--color-text` with a 2px `--color-text` bottom border.
- The unselected tab uses `--color-text-secondary`, and `--color-text` on hover.
- At 1280px the subtitle may ellipsize, with the full text in `title`.

**Evaluation panel (D2):** `TwoPanelLayout`:
- The left panel at `--size-docs-panel` has the heading "Recipes" and an empty body. #4 fills it.
- The right panel reads "Select a recipe to see its runs." with `--space-12` padding, muted.

**Shared states (A8):** these are components only in #3, rendered in tests and not yet on the page.

**Behaviour:**
- Clicking a tab, or Left/Right/Home/End in the tablist, switches the panel and pushes `?tab=eval` or drops `tab`.
- Back and Forward switch tabs.
- Loading `/?tab=eval` opens Evaluation.

## Edge Cases

1. **Ask stream across a tab switch.** The user switches to Evaluation mid-answer. The Ask panel stays mounted (`hidden`), the stream continues, and the answer is complete on return.
2. **Hidden page or inactive tab.** `usePoll` pauses without dropping state, and fetches once on return unless `isDone` holds.
3. **Slow response.** A response can take up to 15 s, then come back as `504`. Polls never overlap; the next fetch is scheduled only after the previous one settles.
4. **Unmount or key change mid-request.** The request is aborted, nothing updates after unmount, and `aborted` errors are not surfaced.
5. **Terminal state.** `isDone` (for example `isTerminal(run.status)`) stops scheduling. `refresh()` still works.
6. **Non-JSON or cut-off 2xx body.** The client reports `network`, never an uncaught parse error.
7. **`422` list `detail`.** It is flattened to readable text, never `[object Object]`.
8. **Bad `?tab=`** (`?tab=foo`). The app falls back to Ask silently. Back and Forward after tab pushes restore the right tab.
9. **StrictMode double mount** in dev. It creates no duplicate polling loop and leaks no timer.
10. **Transient vs persistent failure.** The hook doesn't hide either. It exposes `error` with `data` and `lastOkAt` kept, and #4 decides first-load versus mid-session (design §3.3).
11. **Unknown run status** from a newer analytics. It maps to `FAILED`, which is terminal, so polling stops.
12. **Empty-string `recipe`** passed to `listRuns` or `triggerRun`. It is sent as is; analytics answers `422` and the client maps it to `invalid`.

## Testing Criteria

Vitest + Testing Library. The tests use the existing `fakeFetch` and `json`/`text` helpers, fake timers, and the `setVisibility` fixture. This list needs **owner approval before test code is written** (PRD section 0.4).

### Client and errors (C, `api/eval.test.ts`)

- **C1.** Each of the 7 functions sends the right method, path and query (`recipe` URL-encoded) and, for `triggerRun`, the JSON body `{"recipe"}` with `Content-Type: application/json`.
- **C2.** A table test of the A2 kinds: `503`, `504`, `404`, `409`, `400`, `422`, `500`, `502` (HTML body), each with the right kind, status and message.
- **C3.** A `422` list `detail` joins the `msg` values with `"; "`. A list with no `msg` values falls back to `HTTP 422`.
- **C4.** `fetch` rejecting gives `network`. A 2xx with an invalid JSON body gives `network`.
- **C5.** An aborted signal gives `aborted`.
- **C6.** `cancelRun` resolves on `200 {"id","cancelled"}`, and a `409` gives `conflict` with its `detail`.

### Mappers (M, `api/evalTypes.test.ts`)

- **M1.** `fromRecipes` maps a full #2 `/recipes` body: `current_golden_version`, `active_run`, `latest_complete_run` with metrics, and null `metrics` when `metrics_status` is not current.
- **M2.** `fromRunList` and `fromRunDetail` map `headline_metrics`, `progress`, `queue_position`, `metrics_status`, `metrics` and timestamps. Missing optional fields default to null.
- **M3.** `fromQuestions` maps `golden_available`, `excluded`, the context fields `title` and `matched_spans`, and null spans.
- **M4.** `fromCompare` maps the `a`/`b` identities, the metric pairs with `delta`, `flips` per k, and both `mcnemar` and `mcnemar_absent_reason`.
- **M5.** An unknown status maps to `FAILED`. `isTerminal` is true only for `COMPLETE`, `INCOMPLETE` and `FAILED`.

### Polling hook (P, `hooks/usePoll.test.ts`)

- **P1.** It fetches on mount, then again `intervalMs` after the previous fetch settles.
- **P2.** No overlap: with a fetch that takes longer than `intervalMs`, only one request is in flight.
- **P3.** `active=false` stops fetching. `active=true` fetches once at once and resumes the schedule.
- **P4.** A hidden page stops fetching. Becoming visible fetches once at once.
- **P5.** `isDone` stops scheduling; `refresh()` fetches once more.
- **P6.** A failure keeps `data` and `lastOkAt` and sets `error`. The next success clears `error`.
- **P7.** Unmount aborts the in-flight request. No state is set afterwards, and no `act` warnings appear.
- **P8.** A key change aborts, clears `data` and `error`, and fetches for the new key. `key=null` makes no requests.
- **P9.** `refresh()` while a request is in flight makes no second request.
- **P10.** Under StrictMode, a mount makes exactly one fetch per interval, and no timers remain after unmount.

### URL helper (U, `lib/urlState.test.ts`)

- **U1.** `writeParams` sets and deletes keys and keeps the others. `push` adds a history entry; `replace` does not.
- **U2.** `useUrlParam` updates on `popstate`.

### Shell (T, `App.test.tsx` additions, `components/ui/ui.test.tsx` additions)

- **T1.** The header has a tablist named "Views" with the tabs "Ask" and "Evaluation". Ask is selected by default; the existing header tests still pass.
- **T2.** Keyboard: Right from Ask selects Evaluation and focuses it; Right again wraps to Ask; Home and End work. Only the selected tab has `tabIndex=0`.
- **T3.** Selecting Evaluation shows the panel with the "Recipes" heading and "Select a recipe to see its runs.". The Ask panel is `hidden`, not removed.
- **T4.** An Ask stream started before a switch to Evaluation and back is still complete (uses `controlled()` from `fakeAsk`).
- **T5.** `/?tab=eval` on load opens Evaluation. `?tab=foo` opens Ask.
- **T6.** A tab change pushes history; `popstate` back restores Ask.
- **T7.** The Evaluation panel makes no `/eval/*` request (D2; `fakeFetch` throws on unexpected URLs).
- **T8.** `ServiceUnavailable` renders the §3.3 copy, and "Try again" calls `onRetry`. `RefreshStatus` renders both texts. `refreshReason` maps `unavailable` to `"unavailable"` and every other kind to `"retrying"`.

### Regression (G)

- **G1.** All existing web tests pass (`npm test`), and `npm run build` passes (type check plus Vite).
- **G2.** `styles.test.ts` token checks still pass. No new colors, fonts, radii or shadows.

## Dependencies

- #0 design (approved), #1 eval-proxy (merged, `/eval` already in `vite.config.ts`), #2 eval-ui-api (merged, the wire fields in A4).
- No new npm packages.
- Branch `feature/eval-ui-shell` from `rag_eval`, merged back into `rag_eval`.
