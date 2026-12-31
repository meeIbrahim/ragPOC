# Evaluation web UI (epic 4, slice 1d)

Status: documents what is built on branch `rag_eval` (epic `rag-eval-ui` done 2026-12-31). Where code and specs differ, code wins and the difference is listed under [Known gaps](#known-gaps). All paths are relative to the repo root; `src/` means `services/web/src/`.

Diagrams (D2 sources next to the SVGs in `diagrams/`):

| Diagram | Source |
|---|---|
| Request path | [ui-request-path.d2](diagrams/ui-request-path.d2) |
| Component tree | [ui-component-tree.d2](diagrams/ui-component-tree.d2) |
| Screen map | [ui-screen-map.d2](diagrams/ui-screen-map.d2) |
| Run control sequence | [ui-run-control-sequence.d2](diagrams/ui-run-control-sequence.d2) |
| Compare flow | [ui-compare-flow.d2](diagrams/ui-compare-flow.d2) |

## 1. Purpose

An **Evaluation** tab in the existing React SPA (`services/web`, package name Pucho) so the owner can pick a recipe, trigger an evaluation run, watch it progress, read its metrics and per-question results, and compare two runs, without curl. The Ask tab is unchanged. The UI is read/control only: all state lives in analytics (SQLite). The SPA keeps no persistent state except the URL query string and an in-page per-run questions cache.

## 2. Request path

![Request path](diagrams/ui-request-path.svg)

The SPA calls same-origin relative paths (`fetch("/eval/...")`, `src/api/eval.ts:141-170`). There is no base-URL config.

| Mode | Hops |
|---|---|
| Dev (`npm run dev`) | browser `:5173` → Vite `server.proxy` (`services/web/vite.config.ts:11-18`: `/upload`, `/documents`, `/ask`, `/eval` all to `http://localhost:8080`) → center → analytics. Dev proxy does not rewrite `/eval`. |
| Compose / built UI | browser `:8080` → center serves the built SPA at `/` (`[go.ui].static_dir=/srv/web`, `services/center/Dockerfile:41`) and mounts the `/eval/` proxy (`services/center/internal/httpapi/routes.go:41`, handler `internal/evalproxy/proxy.go`) → analytics `:8090` |

Center strips `/eval` and forwards method, headers, body and query unchanged (`services/center/docs/eval-proxy.md`):

| UI call (`src/api/eval.ts`) | Browser path | Analytics path |
|---|---|---|
| `getRecipes` | `GET /eval/recipes` | `GET /recipes` |
| `listRuns(recipe?)` | `GET /eval/runs` or `GET /eval/runs?recipe=<name>` | `GET /runs[?recipe=]` |
| `getRun(id)` | `GET /eval/runs/{id}` | `GET /runs/{id}` |
| `getQuestions(id)` | `GET /eval/runs/{id}/questions` | `GET /runs/{id}/questions` |
| `triggerRun(recipe)` | `POST /eval/runs` body `{"recipe": "<name>"}` | `POST /runs` (202) |
| `cancelRun(id)` | `POST /eval/runs/{id}/cancel` (no body) | `POST /runs/{id}/cancel` |
| `getCompare(a,b)` | `GET /eval/compare?a=<id>&b=<id>` | `GET /compare?a=&b=` |

Center's own answers (JSON `{"detail": ...}`, `Cache-Control: no-store`): `503` "evaluation service unavailable" (refused, DNS, dial error, reset), `503` "evaluation service not configured" (`[go.analytics].url` empty), `504` "evaluation service timed out" (no response headers within `[go.analytics].timeout`, default 15 s). Analytics' own errors pass through untouched. Analytics behind it is FastAPI on `127.0.0.1:8090` backed by SQLite (`analytics_db` volume, `services/analytics/src/analytics/store/db.py`); upload, documents and Ask do not depend on it.

## 3. Screen inventory

Navigation: [screen map](diagrams/ui-screen-map.svg).

![Screen map](diagrams/ui-screen-map.svg)

Shell: `src/App.tsx:118-120` — tab = `?tab=eval` (anything else is Ask); switching pushes history. Both tab panels stay mounted (`App.tsx:143-175`), so an Ask answer keeps streaming while Evaluation is shown; `EvalView` gets `active` to gate polling and URL writes.

| Screen | Component | Shows | Calls |
|---|---|---|---|
| **S1 Recipes list** | `RecipesPanel` / `RecipeList` / `RecipeRow` (`components/eval/RecipesPanel.tsx:27`) | Per recipe: name, fingerprint, reachability, latest COMPLETE run headline metrics, stale-golden badge, offline-with-results rows (`recipeRowModel.ts`). "Compare runs" button (disabled with helper "No completed runs yet" unless some recipe has `latestCompleteRun`, `EvalView.tsx:29`). Loading skeleton (2 rows), empty ("No recipes configured"), error + Try again, `ServiceUnavailable` for 503/504, "Can't refresh" line when stale data is kept. | `GET /eval/recipes` every 10 s (`useRecipes`, `EVAL_RECIPES_POLL_MS`) |
| **S2 Recipe detail** | `RecipeDetail` (`RecipeDetail.tsx:57`), keyed by recipe name so a switch drops all per-recipe state | Header: recipe name, "Run evaluation" button (disabled while this recipe has a queued/active run, helper "Run #N is queued / in progress"), fingerprint, "Unreachable: <probe error>". Run card, Questions, History. States: loading skeletons, "No runs yet" empty text, retry blocks, ServiceUnavailable. | `GET /eval/runs?recipe=`, `GET /eval/runs/{id}`, `POST /eval/runs`, `POST /eval/runs/{id}/cancel`, `GET /eval/runs/{id}/questions` |
| S2 **Run card** | `RunCard` + `RunStepper`, `ProgressBar`, `MetricsGrid`, `RunDetails` (all text from `toRunCard`, `runCardModel.ts:113`) | Heading "Run #N · status"; five-step stepper; QUEUED "Queued, position N." + Cancel (`runCardModel.ts:123`); PREPARING/COLLECTING indexing progress bar from `progress{indexed,total}`; COMPLETE: headline (22 px) and secondary (16 px) metrics, counts, operational line, "already indexed"; INCOMPLETE/FAILED: `failure_reason` (error tone for FAILED) and hint "Incomplete runs are not scored and can't be compared."; stale-scores / stale-golden notes; collapsed "Run details" with full hashes and UTC times. | polled `GET /eval/runs/{id}` |
| S2 **Run history** | `RunHistory` (`historyRowModel.ts`) | Rows for this recipe's runs (newest first), shown row marked; click pins `?run=`. History is merged with the just-triggered seed and the polled shown run (`withSeed`, `withShownRun`). | `GET /eval/runs?recipe=` once, plus refetch triggers (§6) |
| S2 **Questions** | `QuestionsSection` + `QuestionList` (listbox) | Only for a COMPLETE/INCOMPLETE shown run (`RecipeDetail.tsx:87`). "Questions (N)", "hit @ k" select (scored ks), per-question outcome (hit/rank, miss, error, excluded, not scored; `questionModel.ts:18`), golden-not-on-disk note. | `GET /eval/runs/{id}/questions` (cached) |
| **S3 Question drawer** | `QuestionDrawer` (`QuestionDrawer.tsx`, `role=complementary`, not modal), `ChunkCard`, `OutcomeIcon`, `spans.ts` | Question id · run #, outcome, question text, meta, notes, "Evidence coverage" per k, retrieved chunks grouped within/beyond k with matched spans highlighted (offsets are code points, mapped to UTF-16, clamped and merged in `spans.ts`), Previous/Next/Close, Escape. | questions cache (no extra call if S2/S4 loaded the run) |
| **S4 Compare** | `ComparePanel` (`ComparePanel.tsx`), `RunPicker` ×2, `DeltaTable`, `McNemarCard`, `FlipList` ×2 | See below and [compare flow](diagrams/ui-compare-flow.svg). | `GET /eval/runs`, `GET /eval/compare` |
| S4 **DeltaTable** | `DeltaTable.tsx` | Rows Recall@1/3/5/10, MRR, coverage@k, latency p50/p95, time to index: A, B, signed B − A, no better/worse color; 9 skeleton rows while loading; footnotes. | — |
| S4 **McNemarCard** | `McNemarCard.tsx`, `mcnemarLines` (`compareModel.ts:259`) | "Recall@k (Hit@k) · exact McNemar", `p` (`p < floor` or 3 decimals) always with `n`, a-only/b-only/discordant counts; or the analytics `mcnemar_absent_reason`. | — |
| S4 **FlipList** | `FlipList.tsx` (listbox per side) | "Flips at k" select (shares `preferredK` with S2); "A only (n)" / "B only (n)" columns, `None at k = K.`; click opens S3 on that side's run. | — |
| S4 states | `ComparePanel.tsx:result` | 409 → "These runs can't be compared" + server detail + hint; 404 → "Run #N no longer exists" and run dropped from pickers; 503/504 ServiceUnavailable; other error → Retry; "Comparing needs two completed runs…" when fewer than two COMPLETE runs. Same-fingerprint info line. | — |

Shared UI (`components/ui/`): `Button`, `Tabs`, `TwoPanelLayout`, `Skeleton`, `ProgressBar`, `StatusBadge`, `InlineError`, `ServiceUnavailable`, `RefreshStatus`, `Toast`, `LiveRegion`, `Spinner`, `icons`.

## 4. Component tree

![Component tree](diagrams/ui-component-tree.svg)

`EvalView` (`components/eval/EvalView.tsx:21`) owns `useRecipes`, the recipe selection and the page-level `preferredK` (the "hit @" k shared by S2 and S4). It wraps the two panels in `QuestionsCacheProvider`. Right panel is S4 when any `compare` URL param exists (even empty), else S2, else "Select a recipe to see its runs."; S1 shows no selection while comparing.

## 5. API client layer

Files: `src/api/eval.ts` (transport + 7 functions), `src/api/evalTypes.ts` (658 lines: wire types, domain types, mappers).

**Functions** (all take an optional `AbortSignal`): `getRecipes`, `listRuns(recipe?)` (empty string is still sent), `getRun`, `getQuestions`, `triggerRun`, `cancelRun` (returns void), `getCompare` — endpoints in §2.

**Case conversion.** Not the `keysToSnake/keysToCamel` helpers of the global frontend rules. Each response goes through one explicit mapper `fromRecipes | fromRunList | fromRunDetail | fromQuestions | fromTrigger | fromCompare` (`evalTypes.ts:475-652`) from snake_case `Wire*` types to camelCase domain types. The only request body is `{recipe}` (one word, nothing to convert); query params `recipe`, `a`, `b` are single words. Mappers never throw: missing scalar → `null`, list → `[]`, map → `{}`. Per-k maps keep string keys (`"5"`), timestamps stay ISO UTC strings, `scores.hit` 0/1 is mapped to booleans. An unknown run status maps to `FAILED` (terminal) so nothing polls forever (`toRunStatus`, `evalTypes.ts:23`). Run statuses: `QUEUED, PREPARING, COLLECTING, SCORING, COMPLETE, INCOMPLETE, FAILED`; terminal = last three. `HEADLINE_K = "5"`.

**Errors** (`eval.ts:14-139`): `EvalError {kind, message, status}`. Kinds: `unavailable` (503/504), `notFound` (404), `conflict` (409), `invalid` (400/422), `server` (other non-2xx), `network` (fetch rejected, or a 2xx non-JSON body), `aborted`. Kept apart from `ApiError` in `api/http.ts` because bodies are FastAPI `{"detail"}` JSON, not Go plain text. `detail` string is used verbatim; a FastAPI 422 list becomes its `msg` values joined by `; `; otherwise `HTTP <status>`. Abort detection checks `signal.aborted` first (custom abort reasons). `lib/evalErrors.ts`: `refreshText` ("Can't refresh · evaluation service unavailable" / "· retrying") and `actionErrorText` for trigger/cancel toasts (unavailable/network → "Couldn't reach the evaluation service. Try again."; else server detail, or fallback when detail is only `HTTP nnn`).

## 6. State and data fetching

No global store, router or query library. State is: React component state, hooks, the URL query string (`lib/urlState.ts`: `writeParams(patch, push|replace)` + `useUrlParam` via `useSyncExternalStore`), and one context cache.

**URL params**: `tab` (push), `recipe`, `run`, `q`, `compare=a,b` (opening S4 pushes so Back closes it; everything else replaces).

**Polling** — `hooks/usePoll.ts`: a `setTimeout` chain (next fetch `intervalMs` after the previous settles, so no overlap); runs only while `key !== null && active && page visible`; new key drops data and aborts in flight; failure keeps last data; `isDone(data)` stops scheduling; `refresh()` during a request queues one re-run.

| Hook | Endpoint | Cadence |
|---|---|---|
| `useRecipes` | `/eval/recipes` | 10 s (`limits.ts` `EVAL_RECIPES_POLL_MS`) |
| `useShownRun` | `/eval/runs/{id}` | 2 s (`EVAL_RUN_POLL_MS`) until `isTerminal` |
| `useRunHistory` | `/eval/runs?recipe=` | once; `isDone` always true; failed refetch retried every 10 s (`EVAL_HISTORY_RETRY_MS`); refetch on trigger, cancel, shown-run terminal, S1 `activeRun` change (`useActiveRunChange`) |
| `useCompareRuns` | `/eval/runs` (COMPLETE filter client-side) | once; refetch when S1's latest-complete signature changes |
| `useCompare` | `/eval/compare` | custom, not `usePoll`: one fetch per pair, never refetched, no retry on 409/404 |
| `useRunQuestions` | `/eval/runs/{id}/questions` | per-run cache in `QuestionsCacheProvider` (deduped in-flight promise; refetch once if cached `metricsStatus` differs from the shown run's) |

Run control: `useRunActions` (`hooks/useRunActions.ts`): `trigger` → `triggerRun`; if `!created` toast "Already queued as run #N."; sets a seed run so the card shows at once; clears the `run` pin; refreshes history and S1. `cancel` → toast "Run #N cancelled."; 409 → "already started and can't be cancelled." `useRunTransitions` announces status changes via the polite live region and calls history + recipes refresh once on non-terminal → terminal. `useShownRunRecovery` handles a 404 for the shown run. `useRunSelection` picks the shown run: seed, else valid `?run=`, else newest.

Sequence: [run control](diagrams/ui-run-control-sequence.svg).

![Run control sequence](diagrams/ui-run-control-sequence.svg)

Compare: [flow](diagrams/ui-compare-flow.svg).

![Compare flow](diagrams/ui-compare-flow.svg)

**Loading / empty / error pattern** (every screen): no data + 503/504 → `ServiceUnavailable` with Retry; no data + other error → `InlineError` + "Try again"; data + error → keep data and show `RefreshStatus`; no data, no error → `Skeleton`s; zero items → explanatory empty text.

## 7. Design tokens

`src/styles/tokens.css` is the single source (dark theme; colors, IBM Plex Sans/Mono, 4-px spacing scale, radii, `--shadow-float`, `--focus-ring`, durations). Per-component CSS Modules (20 under `components/eval/`) reference only `var(--…)`. `src/styles/styles.test.ts` fails on any hex color or px value (other than ±1px) outside `tokens.css`, and checks `TOAST_TIMEOUT_MS` equals `--toast-timeout`. Design sources: `.planning/design/system/tokens.md`, `.planning/design-config.md`, `.planning/design/screens/rag-eval-ui.md`. Accessibility patterns: listboxes with `aria-activedescendant`, drawer `role=complementary`, polite `LiveRegion`, focus returned to the source row on drawer close.

## 8. Tests

Vitest + jsdom + Testing Library (`vite.config.ts` `test`); at merge 211e59d: 50 files, 668 tests, `e2e/**/*.spec.ts` excluded. Eval-relevant coverage:

- API: `api/eval.test.ts` (transport, error kinds, messages), `api/evalTypes.test.ts` (mappers).
- Hooks: `usePoll`, `useCompare`, `useCompareRuns`, `useCompareSelection`, `useRunTransitions`, `useRunQuestions`.
- Models: `recipeRowModel`, `runCardModel`, `historyRowModel`, `questionModel`, `compareModel`, `spans`.
- Components: `EvalView`, `RecipeList`, `RecipeDetail` (+ `.questions`), `RunCard`, `RunHistory`, `QuestionList`, `QuestionDrawer`, `ChunkCard`, `ComparePanel`, compare parts.
- Lib/shell: `urlState`, `evalErrors`, `format`, `time`, `shortId`, `App.test.tsx`, `styles.test.ts`, `limits.test.ts` (fails if limits drift from `deploy/config.compose.toml`).
- Helpers/fakes: `src/test/` (`evalFixtures`, `fakeFetch`, …). Center side: `services/center/internal/evalproxy/*_test.go`, `services/center/e2e/eval_proxy_test.go`.

## 9. Acceptance (eval-ui-acceptance, G1)

`services/web/e2e/slice-1d.spec.ts` (Playwright, chromium 1440×900, serial, one worker, 40 min timeout; `playwright.config.ts`). Run: owner starts `GROQ_API_KEY=… make stack-b`, then `make web-acceptance` (`Makefile:129`, installs chromium, passes `COMPOSE_PROJECT_NAME`). Targets the built UI at `http://localhost:8080` (`EVAL_UI_BASE_URL`). One test, steps L1–L8:

L1 preflight (center reachable, recipes `A`/`B` configured and reachable, no active run, analytics container of this compose project running) · L2 shell (tabs, recipe options) · L3 run A · L4 queue B ("Queued, position 1.", Cancel visible) · L5 both COMPLETE, metrics grid · L6 question drawer open/Escape/focus return · L7 compare A vs B (deltas table, McNemar, flips; fails with the 409 detail if refused) · L8 `docker compose stop analytics`, Evaluation tab shows the 503 state while Ask/documents still load, analytics always restarted in `finally` and polled to `/eval/recipes` 200. Helper logic is unit-tested in `e2e/support/checks.test.ts` (23 tests, run by vitest).

**G1 result (2026-12-31, compose project `eval-ui-acceptance`)**: attempt 1 failed preflight in 0.5 s (recipe names are `A`/`B`, not `recipe-a`/`recipe-b`; defaults fixed, overridable by `EVAL_RECIPE_A/B`); attempt 2 PASS, 9.0 min: A triggered 0m0s, B queued behind A 0m0s, A COMPLETE 4m6s, B COMPLETE 8m46s, analytics stopped 8m47s, back 8m58s. Merged 211e59d. Also: `scripts/acceptance/` (Python, `slice_1b.py`, `slice_1c.py`, `recipe_b.py`) are the earlier headless API acceptances the UI replaces for slice 1d.

## 10. Known gaps

- **Not covered in a real browser** (vitest only): cancel, INCOMPLETE/FAILED, stale golden, 409 compare refusal. Needs fault injection on a live stack (acceptance spec "out of scope").
- No CI for the compose-stack acceptance; it needs the owner's GROQ key and takes ~10–15 min cold.
- Chromium only, laptop widths only (design-config); no visual regression.
- No SSE/websocket: owner chose polling. Run progress lags up to 2 s, S1 up to 10 s.
- Questions cache lives for the page life with no invalidation except `metricsStatus` mismatch or manual Try again.
- Extra `GET /runs` after a run ends is accepted (`useRunTransitions.ts` comment: terminal refresh also changes S1's `active_run`).
- Run status unknown to the SPA reads as FAILED.
- Slice 2 (registry, heartbeats) is out of scope.

### Code vs spec differences

- Eval client uses explicit `from*` mappers, not the global-rule `keysToSnake/keysToCamel` helpers.
- Acceptance plan PD15: the run card has no "Metrics" region; L5 uses `data-testid="metrics-grid"`.
- Acceptance PD4: UI catch-up timeout is 15 s (`UI_CATCHUP_MS`), not 10 s.
- Acceptance: an INCOMPLETE/FAILED run reports `failure_reason` from `GET /eval/runs/{id}` rather than the DOM.
- Epic brief #1 says the proxy lives in `internal/httpapi`; code is `internal/evalproxy` mounted from `internal/httpapi/routes.go`.
- Epic brief #3 says "fixed interval while non-terminal" for one hook; code has several cadences (10 s / 2 s / once with retry) in `usePoll`.
- Epic brief #4 puts "Compare runs" in #7; code has it in S1 (`RecipesPanel`), as the owner decided 2026-12-30.
