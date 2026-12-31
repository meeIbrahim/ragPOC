# Plan: Playwright setup and slice 1d acceptance

**Spec**: .planning/specs/eval-ui-acceptance.md
**Epic**: rag-eval-ui (feature 8)
**Created**: 2026-12-31
**Status**: done (merge 211e59d)
**Stack**: React 19 + Vite + TypeScript SPA (`services/web`), Vitest; adds `@playwright/test`. Frontend test tooling plus one `Makefile` target; no `src/` or server change expected.

---

## Plan decisions (PD)

These follow from reading the code. Each one refines a spec default; none adds scope.

- **PD1: Pin `@playwright/test` at `1.66.1`.** That is the current stable release (npm, 2026-12-31). The make target installs its chromium build (D3). The cached builds 1228 and 1234 don't match it, so the first run downloads one build.
- **PD2: Docker control by container label, not `docker compose -p`.** `docker compose -p X stop analytics` needs a compose file in the working directory (`services/web` has none). Analytics is also behind the `app` profile, so a compose command without `--profile app` can fail with "no such service". Instead, the helpers run `docker ps -a -q --filter label=com.docker.compose.project=<project> --filter label=com.docker.compose.service=analytics`, then `docker stop <id>` / `docker start <id>`, through `execFile` with no shell. Preflight requires exactly one matching container in the running state (A5, edge case 4).
- **PD3: `COMPOSE_PROJECT_NAME` is required.** The make target passes the Makefile's value. When the spec runs without it (for example `npx playwright test` directly), preflight fails with "set COMPOSE_PROJECT_NAME or run make web-acceptance". No guess from the directory name: worktrees have different project names.
- **PD4: Wait on the API, assert on the UI.** Run waits poll `GET /eval/runs/{id}` every 5 s through the `request` fixture until a terminal status or `EVAL_RUN_TIMEOUT_MS` (default 15 min). After the API says terminal, the UI must show it within the SPA's poll interval: a 10 s `expect` timeout. Polling the API keeps edge cases 6 and 7 exact: an `INCOMPLETE` / `FAILED` status fails with the `failure_reason` text read from the run card; a timeout fails with the last API status and the elapsed time. The run card is what the spec checks for the shown state.
- **PD5: Run ids come from the trigger response.** Each "Run evaluation" click is wrapped in `page.waitForResponse` on `POST /eval/runs`, and the id is read from the response body (A9). No reliance on S4's default pair or on history order.
- **PD6: B is triggered after A leaves `QUEUED`.** `queue_positions()` counts every `QUEUED` run, so B would show position 2 if A were not yet promoted. The trigger calls `executor.wake()`, so promotion is near-instant. The spec waits (API, 200 ms poll, 10 s cap) for A's status to leave `QUEUED`, then triggers B in the UI and expects "Queued, position 1." If A is already terminal by then, it fails with the edge case 5 message. L3's "non-terminal state seen" is met by the trigger seed (#5 PD6): the card shows A as Queued at once, even on warm indexes.
- **PD7: vitest keeps its default excludes.** `test.exclude` replaces the defaults, so it is `[...configDefaults.exclude, "e2e/**/*.spec.ts"]`. Without the spread, vitest would start collecting `node_modules`.
- **PD8: Playwright only matches `*.spec.ts`.** Playwright's default `testMatch` also matches `*.test.ts`, so the config sets `testMatch: "**/*.spec.ts"` with `testDir: "e2e"`. Then the pure helper test (PD9) runs under vitest only.
- **PD9: Pure helpers get a vitest test.** Preflight problem messages, run-status classification and docker argument building live in `e2e/support/checks.ts` (no Playwright or Node I/O imports). `e2e/support/checks.test.ts` covers them under vitest (TDD). This restates spec V1: no `e2e/**/*.spec.ts` is collected by vitest, and the vitest file count grows by exactly one.
- **PD10: Type-check e2e with the main tsconfig.** Add `"e2e"` and `"playwright.config.ts"` to `include`, so `npm run build` type-checks them (V2). Playwright types come in through imports, and `"types": ["vite/client", "node"]` only limits global types. No second tsconfig.
- **PD11: 503 and Ask checks reload the page.** After the stop, the spec opens `/?tab=eval` fresh: S1's first load gets the `503` and shows "Evaluation service unavailable". For Ask, it opens `/` (Ask is the default tab) and waits for `GET /documents` `200` with `page.waitForResponse`, rather than switching tabs, because a tab switch may not refetch documents.
- **PD12: Restart wait.** After `docker start`, poll `GET /eval/recipes` every 2 s until `200`, default cap 60 s (`EVAL_RESTART_TIMEOUT_MS`). Analytics rescores on start (`rescore_on_start`), so the cap is configurable. A failure prints `docker start <id>` and the project name.
- **PD13: Ignore Playwright output.** Add `test-results/` and `playwright-report/` to `services/web/.gitignore`.
- **PD14: Docs.** The root `README.md` "Run it" and "Test" sections document `make stack` but not `make stack-b`. Add a short subsection under "Test": `GROQ_API_KEY=... make stack-b`, then `make web-acceptance`, about 10 to 15 min cold, run from the checkout whose stack is up, and the manual `docker start` line for an interrupted L8 (edge cases 4 and 9).
- **PD15: Selectors.** No `data-testid` is needed. Every locator the spec needs already has a role and name:
  - Tabs: `role=tab`. S1 list: `listbox "Recipes"`, with options whose accessible name starts with the recipe name.
  - Buttons "Run evaluation", "Compare runs", "Close compare". In S2: the run card heading `run-card-title`, `region "Metrics"`, and the stepper labels (Queued, Preparing, Collecting, Scoring, Complete).
  - Question drawer: `listbox "Questions"` and the drawer `role=complementary`, whose close button is "Close".
  - S4: `<select>` pickers labelled "A" and "B" (option values are run ids), `region "Flips"`, and the "Evaluation service unavailable" copy.
  - Locators are scoped to their panel (edge case 11). If one turns out ambiguous at build time, the build notes record it, and a `data-testid` needs the owner's go.

## Architecture

### Components

| Component | Type | Purpose |
|-----------|------|---------|
| `playwright.config.ts` | Config | chromium only, 1 worker, serial, retries 0, trace/screenshot on failure, HTML report (open: never), 40 min test timeout, `baseURL` from `EVAL_UI_BASE_URL` (default `http://localhost:8080`), `testDir: e2e`, `testMatch: **/*.spec.ts` |
| `e2e/support/checks.ts` | Pure helpers | `preflightProblems(recipesBody, containerStates, project)`, `classifyRun(status)` (`active` / `complete` / `failed`), `dockerArgs(action, project / id)`, message builders for edge cases 1 to 10 |
| `e2e/support/stack.ts` | I/O helpers | `findAnalytics(project)`, `stopAnalytics`, `startAnalytics` (`execFile` docker), `waitRun(request, id, timeout)`, `waitLeftQueued`, `waitRecipesOk`, step timing log |
| `e2e/slice-1d.spec.ts` | Acceptance | `test.describe.serial`: L1 to L8 as `test.step`s in one test (state flows between steps; one failure stops the rest) |
| `make web-acceptance` | Make target | `npx playwright install chromium`, then `COMPOSE_PROJECT_NAME=… npm run test:e2e` in `services/web` |

### New files

| File | Location | Purpose |
|------|----------|---------|
| `playwright.config.ts` | `services/web/` | runner config (A4, PD8) |
| `checks.ts` | `services/web/e2e/support/` | pure helpers (PD9) |
| `checks.test.ts` | `services/web/e2e/support/` | vitest unit tests for `checks.ts` |
| `stack.ts` | `services/web/e2e/support/` | docker and API wait helpers (PD2, PD4, PD6, PD12) |
| `slice-1d.spec.ts` | `services/web/e2e/` | the acceptance (L1 to L8) |

### Files to change

| File | What changes | Why |
|------|--------------|-----|
| `services/web/package.json`, `package-lock.json` | devDependency `@playwright/test: 1.66.1` (exact); script `test:e2e: playwright test` | D3, A2, PD1 |
| `services/web/vite.config.ts` | `test.exclude: [...configDefaults.exclude, "e2e/**/*.spec.ts"]` | A2, PD7 |
| `services/web/tsconfig.json` | `include` adds `e2e`, `playwright.config.ts` | PD10 |
| `services/web/.gitignore` | `test-results/`, `playwright-report/` | PD13 |
| `Makefile` | `web-acceptance` target and `.PHONY` entry | A3 |
| `README.md` | "Slice 1d UI acceptance" subsection under Test | A11, PD14 |

## Tasks

### Phase 0: Setup (owner go)

| # | Task | Files |
|---|------|-------|
| 0 | Commit spec and plan docs (plus epic row 8) on `rag_eval`; worktree `.worktrees/eval-ui-acceptance`, branch `feature/eval-ui-acceptance`; `npm ci` in the worktree's `services/web`; baseline `npm test` file and test count, `npm run build` | — |

### Phase 1: Tooling (depends on 0)

| # | Task | Files |
|---|------|-------|
| 1 | Add the pinned `@playwright/test` and the `test:e2e` script; `.gitignore` entries | `package.json`, `package-lock.json`, `.gitignore` |
| 2 | vitest exclude (PD7), tsconfig include (PD10), `playwright.config.ts` (PD8). Check: V1 (count unchanged), V2 build green, V4 `npx playwright test --list` lists nothing yet without error | `vite.config.ts`, `tsconfig.json`, `playwright.config.ts` |

### Phase 2: Helpers (depends on 1, TDD)

| # | Task | Files |
|---|------|-------|
| 3 | Tests first, then `checks.ts`: tests H1 to H8 (Testing plan) red, then green | `e2e/support/checks.test.ts`, `e2e/support/checks.ts` |
| 4 | `stack.ts`: docker helpers (PD2), `waitRun` (PD4), `waitLeftQueued` (PD6), `waitRecipesOk` (PD12), timing log. Type-checked by build; exercised by the spec | `e2e/support/stack.ts` |

### Phase 3: Acceptance spec (depends on 3, 4)

| # | Task | Files |
|---|------|-------|
| 5 | `slice-1d.spec.ts` L1 preflight and L2 shell. V4: `--list` shows the test. V5: no stack running, `make web-acceptance`-equivalent run fails at L1 within 30 s with the edge case 1 message, no docker stop | `e2e/slice-1d.spec.ts` |
| 6 | L3 to L5: trigger A (PD5), wait left-queued (PD6), trigger B, Queued position 1 with Cancel, wait both terminal (PD4), assert run cards | `e2e/slice-1d.spec.ts` |
| 7 | L6 drawer and L7 compare (PD15; drawer motion A10) | `e2e/slice-1d.spec.ts` |
| 8 | L8 analytics down with `try/finally` restart (PD2, PD11, PD12) | `e2e/slice-1d.spec.ts` |

### Phase 4: Wiring and docs (depends on 2; parallel with Phases 2 and 3)

| # | Task | Files |
|---|------|-------|
| 9 | `make web-acceptance` target and `.PHONY`; README subsection | `Makefile`, `README.md` |

### Phase 5: Verify and ship

| # | Task | Files |
|---|------|-------|
| 10 | `make test` green (V3), `npm test`, `npm run build`; review (phase-reviewer); build notes in this plan | plan |
| 11 | Live gate G1: owner starts `GROQ_API_KEY="$GROQ" make stack-b` from the worktree, then `make web-acceptance` there. Record step timings, including warm A duration (edge case 5). Analytics running afterwards | build notes |
| 12 | Owner go: `--no-ff` merge into `rag_eval`, `make test` on the merge, epic row 8 + spec + plan = done, epic success criteria 1 and 2 ticked, stack teardown with `docker compose --profile app --profile recipe-b down -v` | epic, spec, plan |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|----------------|-------|-----|
| A | 3, 4, 9 | independent files once tooling exists |
| B | 6, 7, 8 | same file, so sequential in practice; listed for clarity |

| Sequential | Depends on | Why |
|------------|------------|-----|
| 1 | 0 | worktree |
| 2 | 1 | needs the package installed for config types |
| 5 | 3, 4 | uses the helpers |
| 6 → 7 → 8 | 5 | one spec file, state flows L1 → L8 |
| 10 | 1–9 | full verify |
| 11 | 10 | live stack, owner-started |
| 12 | 11 | owner go |

## Testing plan

### Unit (vitest, `e2e/support/checks.test.ts`), written first in task 3
- **H1** `preflightProblems`: A and B configured, reachable, no `active_run`, one running analytics container: no problems.
- **H2** center unreachable (request error): one problem with the edge case 1 text naming the base URL and `make stack-b`.
- **H3** B missing or `reachable: false`: problem names B and its `probe_error` (edge case 2).
- **H4** `active_run` on A (queued or active): problem names A and the run id; the text says the spec never cancels runs (edge case 3).
- **H5** no analytics container for the project, or more than one, or not running: problem names the project (edge case 4, PD2); missing `COMPOSE_PROJECT_NAME`: PD3 text.
- **H6** `classifyRun`: `QUEUED`, `PREPARING`, `COLLECTING`, `SCORING` → active; `COMPLETE` → complete; `INCOMPLETE`, `FAILED` → failed; unknown → failed (the #3 A-default for unknown status).
- **H7** `dockerArgs`: the `ps` filter args contain both labels; `stop` / `start` take only the id; no shell metacharacters are interpreted (the args are an array).
- **H8** message builders: run timeout text has the last status and elapsed `XmYs` (edge case 7); restart failure text has `docker start <id>` (edge cases 9 and 10); "A finished before B was queued" (edge case 5).

### Acceptance (Playwright, live stack), spec L1 to L8
Mapped one to one to `test.step`s. Edge cases covered: 1 to 3 (L1 via H1 to H5), 4 (PD2 preflight), 5 (PD6), 6 and 7 (PD4), 8 (L7 fails with the S4 refusal text), 9 and 10 (L8 `finally` + PD12), 11 (PD15 scoping).

### Setup checks
- **V1** vitest collects no `e2e/**/*.spec.ts`; file count = baseline + 1 (`checks.test.ts`) (PD9).
- **V2** `npm run build` green with `e2e/` included.
- **V3** `make test` green, no Playwright invoked.
- **V4** `npx playwright test --list` lists the slice-1d test with no stack.
- **V5** no stack: fails at L1 within 30 s, edge case 1 message, no docker stop call (edge cases 1 and 13 by inspection: install errors stop the target first).

### Live gate
- **G1** as in the spec (task 11).

Data-layer and API tests: not applicable (no data or API change). UI component tests: not applicable (no `src/` change; PD15).

## Gate 2

**Architecture**
- [x] Follows existing patterns: test tooling sits in `services/web` next to vitest; make target style matches `stack-b` / `demo`; acceptance mirrors `scripts/acceptance` preflight-first design.
- [x] Layering: spec → support helpers (I/O) → pure checks; no `src/` change.
- [x] Files in the right directories (`services/web/e2e/`, root `Makefile`, `README.md`).

**Task breakdown**
- [x] All files to change listed (6).
- [x] All new files listed with locations (5).
- [x] Tasks small, at most 3 files each.
- [x] Dependencies clear (Phase table, sequential table).
- [x] Parallel vs sequential marked.

**Testing**
- [x] Data layer: n/a, stated.
- [x] Business logic: H1 to H8 for the pure checks.
- [x] API / integration: L1 to L8 against the live stack; V1 to V5.
- [x] UI: acceptance covers S1 to S4 and the Ask view in a real browser.
- [x] Edge cases 1 to 13 mapped (Testing plan, Acceptance).

Gate 2 passed.

## Build notes (2026-12-31)

**Status**: built, review PASS round 2, live gate G1 PASS (2026-12-31); merged 211e59d into rag_eval (2026-12-31).

Commits on `feature/eval-ui-acceptance` (from 25f85bb): 45c8ffa (Playwright setup + helpers), adbf2fc (slice-1d spec), Makefile/README commit, 54958a0 (review round 1).

Checks:
- V1: vitest 50 files / 668 tests (baseline 49 / 645; +`checks.test.ts`, 23 tests H1-H8). No `e2e/**/*.spec.ts` collected.
- V2: `npm run build` green with `e2e/` and `playwright.config.ts` type-checked.
- V3: `make test` green (Go ok, py 1009 + 1406, web 668, build).
- V4: `npx playwright test --list` lists 1 test.
- V5: no stack, `make web-acceptance` fails at L1 in 1.0 s: "center not reachable on http://localhost:8080 (... ECONNREFUSED ...): start the stack with make stack-b"; no docker call.
- chromium-headless-shell 1260 downloaded once by `npx playwright install chromium` (103 MiB).

Deviations from the plan:
- PD15: the run card has no "Metrics" region; L5 uses the existing `data-testid="metrics-grid"` (no `src/` change).
- PD4: UI catch-up timeout is 15 s (`UI_CATCHUP_MS`), not 10 s: S1 polls every 10 s, runs every 2 s.
- PD4 / edge case 6: an INCOMPLETE / FAILED run fails with `failure_reason` from `GET /eval/runs/{id}` (same text the run card shows), not read from the DOM.
- Recipe names default to `A` / `B` (the names `/eval/recipes` reports; first G1 attempt failed preflight on the old `recipe-a` / `recipe-b` defaults), overridable with `EVAL_RECIPE_A` / `EVAL_RECIPE_B`.

Review round 1 (NEEDS CHANGES, 2H/1M/4L, all fixed in 54958a0):
- H: QuestionList uses aria-activedescendant, so focus return is asserted on the listbox (`toBeFocused` + `aria-activedescendant` = clicked row id), not the option.
- H: the "Flips at k" `<select>` options have role option inside region "Flips"; flip rows are now scoped to `getByRole("listbox")`.
- M: `docker stop` moved inside the `try`, so the restart always runs.
- L: `/documents` wait via `Promise.all` with `goto`; `PROBE_ERROR_MAX_CHARS`; question row filter anchored on the spoken outcome suffix; comment on `describe.serial`.

G1 (2026-12-31, owner-started `make stack-b` from the worktree, compose project `eval-ui-acceptance`):
- Attempt 1 failed at L1 preflight in 0.5 s: recipes are named `A` / `B` in `/eval/recipes`, not `recipe-a` / `recipe-b`. No run triggered, no docker call. Defaults fixed.
- Attempt 2 PASS, 1 test, 9.0 min total. Step log: A run #1 triggered 0m0s; B run #2 queued behind A 0m0s (UI showed "Queued, position 1."); A COMPLETE 4m6s; B COMPLETE 8m46s; analytics stopped 8m47s; analytics back (`/eval/recipes` 200) 8m58s.
- A duration on a freshly started stack: about 4m6s, well inside the 15 min run timeout (edge case 5).
- Analytics container running and healthy afterwards.

Merged 211e59d (2026-12-31); `eval-ui-acceptance` stack torn down with `down -v`.
