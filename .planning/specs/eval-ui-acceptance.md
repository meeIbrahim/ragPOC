# Spec: Playwright setup and slice 1d acceptance

**Created**: 2026-12-31
**Status**: done (merge 211e59d)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-ui`, feature 8
**Source**: epic brief #8 and success criteria; `docs/rag-eval-prd.md` rev 3.1 §11 slice 1d (accept: the full loop from the UI), §10 row "Analytics service down"; `specs/eval-proxy.md` (E1 already proves the proxy `503` in Go e2e); #5 to #7 specs and build notes (UI copy, drawer slide-in, push vs replace)
**Size**: S–M (about 1 day, mostly waiting on live runs)

---

## Problem

Features #1 to #7 built the Evaluation tab screen by screen, with vitest on jsdom and manual headless visual checks on a stack. Nothing repeatable proves the slice 1d acceptance from PRD §11: a real browser on the compose stack doing pick recipe, run, watch progress, see metrics at `COMPLETE`, compare two recipes. So the epic's first success criterion is still open. `services/web` has no Playwright setup, and each visual check needed a scratch install in `/tmp` with a hand-picked chromium build.

## Goal

- `services/web` has a pinned Playwright setup and a `make` target that runs one acceptance spec against an already-running `make stack-b` (A and B) through center on `:8080`.
- The spec drives the full loop in the built UI: run A to `COMPLETE` with progress seen, B queued behind A and then `COMPLETE`, a question drawer opened, A vs B compared.
- The spec then stops analytics, checks the Evaluation tab's `503` state while Ask and documents still load, and always restarts analytics.
- A green run closes the epic's first two slice 1d criteria (full loop; `503` with the rest of the app working).
- `make test` and `npm test` (vitest) don't change: the acceptance runs only through its own target.

## User stories

1. **As the owner**, after starting `GROQ_API_KEY="$GROQ" make stack-b`, I want one command that proves the whole Evaluation UI loop in a real browser, so I can close slice 1d without a manual click-through.
2. **As the owner**, when the acceptance fails, I want a message naming the step and the UI state seen (for example the run card's `failure_reason`, or a compare refusal reason), plus a trace and screenshot, so I know whether it is the stack or the UI.
3. **As a colleague**, I want the same command to install the right browser itself, so I don't repeat the `/tmp` scratch install and `executablePath` hacks.

## Owner decisions (Q&A 2026-12-31)

- **D1 Stack lifecycle and time.** The owner starts the stack (`GROQ_API_KEY="$GROQ" make stack-b`); the `make` target only runs Playwright against it. A preflight fails fast, before any run is triggered, unless A and B are configured and reachable and neither has a queued or active run. Each run gets a long timeout (about 15 min), so the spec passes on cold indexes (about 4 to 5 min per recipe) and warm ones.
- **D2 Analytics down.** The `503` case is the last step of the same spec, after the full loop passes. It runs `docker compose stop analytics` on the stack's compose project, checks the UI, and runs `docker compose start analytics` in a `finally`. It tests the real proxy path, at the cost of a short outage on the owner's stack.
- **D3 Browser.** `@playwright/test` is pinned exactly in `services/web` devDependencies. The `make` target runs `npx playwright install chromium` (idempotent; a one-time download of about 150 MB) before the tests. The plan picks the current stable version. No `executablePath` override.

## Agent defaults (owner may veto)

- **A1 Target.** The built UI served by center (`[go.ui].static_dir = /srv/web` in `deploy/config.compose.toml`) at `http://localhost:8080`, overridable with `EVAL_UI_BASE_URL`. The spec doesn't use the vite dev server, because the stack's own UI is what slice 1d ships.
- **A2 Layout.** `services/web/playwright.config.ts` and `services/web/e2e/slice-1d.spec.ts`. Add `npm run test:e2e` (`playwright test`). Exclude `e2e/**` from vitest (`test.exclude`): vitest's default include matches `*.spec.ts`. `npm run build` stays green; the plan decides whether `e2e/` is type-checked by the main tsconfig or by its own.
- **A3 Make target.** `make web-acceptance` runs `npx playwright install chromium`, then `npm run test:e2e` in `services/web`. It passes `COMPOSE_PROJECT_NAME` (the Makefile's value) to the spec. It isn't part of `make test`.
- **A4 Runner settings.** Chromium only, one worker, tests serial, `retries: 0`, trace and screenshot kept on failure, HTML report written but not opened. Spec timeout about 40 min. Per-run wait 15 min, overridable with `EVAL_RUN_TIMEOUT_MS`.
- **A5 Preflight.** Through Playwright's `request` fixture on `/eval/recipes` before any UI action: A and B configured and reachable, no `active_run` on either. Then `docker compose -p $COMPOSE_PROJECT_NAME ps analytics` must show it running, so D2 can't stop a different project's analytics. Failure messages name what to fix (for example "recipe B unreachable: start the stack with make stack-b").
- **A6 Docker control.** `child_process.execFile("docker", ["compose", "-p", project, "stop" | "start", "analytics"])`, no shell. After `start`, poll `/eval/recipes` until `200` (up to 60 s), so the stack is left healthy. If restart fails, the error prints the exact command to run by hand.
- **A7 Selectors.** Roles and accessible names first (`getByRole`, `getByLabel`), as in the vitest suites ("Run evaluation", "Compare runs", "Close compare", drawer `role=complementary`). Add `data-testid` only where no role or name selector exists; the plan lists each one. No other `src/` changes are expected.
- **A8 Assertions on values.** No exact metric values are asserted; they depend on the recipes and the LLM-free retrieval. The spec checks presence and shape: numeric Recall@5 and MRR on the run card, a deltas table with signed values, a McNemar line with `p` and `n` or null with its reason, and flip lists (possibly empty, with the "no flips" state).
- **A9 Pairing.** The compare step picks the two runs this spec created, by run id read from the UI or API. It doesn't rely on S4's default pair, because history accumulates across acceptance runs.
- **A10 Motion.** Wait for the drawer to be visible and stable before asserting or screenshotting it (#7 note: it slides in). Picker changes replace history, and only opening S4 pushes; the spec doesn't use the back button.
- **A11 Docs.** One short README section in `services/web` (or the repo `README.md`, whichever already documents `make stack-b`): start the stack, run `make web-acceptance`, expect about 10 to 15 min cold.

## Requirements

### Must have
- Pinned `@playwright/test` devDependency, `playwright.config.ts`, `e2e/slice-1d.spec.ts`, `npm run test:e2e` (D3, A2).
- `make web-acceptance` (A3); browser installed by the target (D3).
- vitest ignores `e2e/**`; `npm test`, `npm run build` and `make test` unchanged in what they run.
- Preflight (D1, A5) before any trigger.
- Full loop L1 to L7 and analytics-down L8 (Testing Criteria), in one spec file, serial.
- Analytics always restarted after L8, even when L8 fails (D2, A6).
- Clear failure messages naming the step and the UI state seen; trace and screenshot on failure (A4).

### Nice to have
- A short `console` timing line per step (for example "A COMPLETE after 4m12s"), to size timeouts later.
- A full-page screenshot of S4 on success, saved next to the report.

### Out of scope
- Starting, building or tearing down the stack (D1).
- Cancel in the browser, `INCOMPLETE` / `FAILED` / stale-golden / `409` states in the browser. vitest covers them and #5 to #7 visual checks saw them. They would need fault injection on a live stack.
- Running in CI. There is no CI for compose stacks, and the stack needs the owner's GROQ key.
- Firefox and WebKit, mobile widths (single user, laptop width; design-config).
- Visual regression (screenshot diffs).
- Any change to analytics, center or the Python services.
- The two open "Across both" criteria of epic `rag-eval-retrieval-e2e`.

## Data Model

None.

## API Changes

None. The spec reads `GET /eval/recipes` (and, where it needs run ids, `GET /eval/runs?recipe=`) through center, as the UI does.

## UI Changes

None expected. The only allowed `src/` change is a `data-testid` where no role or name selector exists (A7), listed in the plan.

## Edge Cases

1. **Stack not running, or center down.** Preflight request fails: fail at once with "center not reachable on <base URL>: start the stack with make stack-b". No run triggered, no docker call.
2. **Stack started with `make stack` (no recipe B).** `/eval/recipes` shows B not reachable or not configured: preflight fails naming B.
3. **A leftover queued or active run** (from a manual click or an earlier aborted acceptance). Preflight fails naming the recipe and run id; the owner cancels it or waits. The spec never cancels runs itself.
4. **Port 8080 belongs to another worktree's stack.** Preflight can't tell from HTTP alone. The `docker compose ps analytics` check (A5) only confirms the Makefile's project has analytics running. The README notes that the target must run from the checkout whose stack is up.
5. **A finishes before B is triggered** (warm indexes, fast run). Then B never shows "Queued, position 1." The spec triggers B immediately after A's trigger is acknowledged in the UI. If the queued state is never seen, the spec fails with "A finished before B was queued; queue path not exercised" rather than passing silently. The plan measures a warm A run to confirm the window; if it is under a few seconds, the plan proposes how to widen it (owner decides).
6. **A run ends `INCOMPLETE` or `FAILED`.** Fail with the run card's status and `failure_reason` text, not a timeout.
7. **Run exceeds the timeout** (cold indexes on a slow machine). Fail naming the last state seen on the stepper and the elapsed time; `EVAL_RUN_TIMEOUT_MS` raises it.
8. **Compare refused (`409`)**, for example a golden version change between A and B. Fail with the refusal `detail` shown in S4.
9. **The spec dies during L8** (assertion, timeout, Ctrl-C). `finally` restarts analytics. On Ctrl-C, Playwright may not run `finally`, so the failure message and README give `docker compose -p <project> start analytics`.
10. **Analytics restarts but rescoring on start is slow.** The A6 poll waits for `/eval/recipes` `200` (up to 60 s) before the spec ends; otherwise it fails with the manual command.
11. **Ambiguous names.** The drawer and S4 both have close buttons ("Close" vs "Close compare"); recipe names appear in S1 and S4 pickers. Scope locators to their region or panel.
12. **vitest picks up `e2e/*.spec.ts`** and fails on Playwright imports. Prevented by A2; check V1 catches a regression.
13. **Browser download blocked** (offline). `npx playwright install chromium` fails, and the target stops with its error before any test.

## Testing Criteria

The acceptance spec is the test. Its steps are listed here for owner approval before test code is written (PRD §0.4).

### Acceptance spec `e2e/slice-1d.spec.ts` (serial, on `make stack-b`)
- **L1 Preflight.** A5 checks pass; otherwise fail with edge cases 1 to 3 messages and trigger nothing.
- **L2 Shell.** Open `/`; the Ask view renders. Switch to the Evaluation tab; S1 lists A and B as reachable.
- **L3 Run A.** Select A, click "Run evaluation". The run card shows at least one non-terminal state (Queued, Preparing, Collecting or Scoring), and the button is disabled while the run is active.
- **L4 Queue B.** Immediately select B and click "Run evaluation". S2 for B shows "Queued, position 1." with a Cancel action (not clicked). Edge case 5 applies.
- **L5 Both complete.** A reaches `COMPLETE`: the run card shows numeric Recall@5 and MRR, and run identity (golden version, corpus hash, k). B leaves Queued, runs, and reaches `COMPLETE` with the same fields. Edge cases 6 and 7 apply.
- **L6 Question drawer.** In A's S2 Questions list, open the first question. The drawer (`role=complementary`) shows the question, evidence coverage per k and a ranked chunk list. Esc closes it and focus returns to the list row.
- **L7 Compare.** Click "Compare runs" in S1 and pick A's and B's new runs (A9). S4 shows the shared identity, the deltas table (B − A), the McNemar line (`p` and `n`, or null with reason) and both flip lists. If a flip row exists, open it: the drawer shows that question. Close S4 with "Close compare".
- **L8 Analytics down.** `docker compose stop analytics`. Reload the Evaluation tab: S1 shows the `503` analytics-unavailable state. Switch to Ask: the view renders and the documents list loads (`GET /documents` `200`). `finally`: `docker compose start analytics`, then wait for `/eval/recipes` `200` (A6).

### Setup checks (run by the build, not the acceptance)
- **V1.** `npm test` in `services/web` runs the same vitest file count as before; no `e2e/` file is collected.
- **V2.** `npm run build` passes with the e2e files present.
- **V3.** `make test` is green and doesn't invoke Playwright.
- **V4.** `npx playwright test --list` lists exactly the slice-1d tests, without a stack running.
- **V5.** With no stack running, `make web-acceptance` fails at L1 with the edge case 1 message within 30 s, and no docker stop is attempted.

### Live gate
- **G1.** On `GROQ_API_KEY="$GROQ" make stack-b` (owner-started, cold or warm), `make web-acceptance` passes L1 to L8, and analytics is running afterwards. A green G1 ticks the epic's first two slice 1d success criteria.

## Dependencies

- #1 to #7 merged into `rag_eval` (done; last merge 48567c9).
- Docker compose stack with recipe B (`make stack-b`) and the owner's `GROQ_API_KEY`.
- Node 24 (`services/web` engines), npm, network access for the one-time chromium download.
- `docker` CLI on the host, same compose project name as the Makefile (`COMPOSE_PROJECT_NAME`).
- Branching: from and into `rag_eval` (worktree `.worktrees/eval-ui-acceptance`, branch `feature/eval-ui-acceptance`).
