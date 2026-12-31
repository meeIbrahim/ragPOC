# Spec: S2 Recipe detail and run control

**Created**: 2026-12-31
**Status**: done (merge b03e2dc)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-ui`, feature 5
**Source**: epic brief #5; `.planning/design/screens/rag-eval-ui.md` §2.2 (URL), §4 intro (data, polling), §4.1 (layout), §4.2 (run states), §4.3 (Run evaluation button, Cancel), §4.5 (panel states), §4.6 (server text), §7 (RunStepper, ProgressBar, MetricsGrid, RunDetails, StatusBadge), §8 (motion), §9 (a11y); `specs/eval-ui-shell.md` (`usePoll`, `urlState`, `EvalError`, shared states); `specs/eval-ui-recipes.md` (A5 selection, A8 `refresh`, `lib/shortId.ts`)
**Size**: M (about 1.5 to 2 days)

---

## Problem

Since #4 the owner can see every recipe's latest score in S1, but selecting a recipe shows only its name. Starting a run, watching it move through `QUEUED` → `PREPARING` → `COLLECTING` → `SCORING`, cancelling a queued run, reading a `failure_reason` and browsing older runs still need curl against `/runs`. The slice 1d loop (pick a recipe, run, watch progress, see metrics) cannot be done in the browser until S2 exists, and #6 (drawer) and #7 (compare) both start from a run shown in S2.

## Goal

- Selecting a recipe shows S2 in the right panel: title row with "Run evaluation", fingerprint, the unreachable line when the probe failed, a run card for the shown run, and the recipe's run history.
- "Run evaluation" posts `POST /eval/runs`. The card switches to the new run at once and follows it through every state by polling `GET /eval/runs/<id>` every 2 s, until it is terminal.
- A queued run shows "Queued, position N." with a Cancel button. Cancel posts `POST /eval/runs/<id>/cancel`.
- A `COMPLETE` run with current scores shows the metrics grid, counts, latency, identity and a "Run details" disclosure. `INCOMPLETE` and `FAILED` show the sanitised `failure_reason` verbatim.
- Every run state in design §4.2 and every panel state in §4.5 renders. Status changes of the polled run are announced once.

## User stories

1. **As the owner**, I want to click "Run evaluation" on recipe A and watch it go from Preparing (with "Indexing 9 of 14 documents") to Complete with Recall@5 and MRR, so I never need curl for a run.
2. **As the owner**, I want to start recipe B while A runs and see "Queued, position 1." with a Cancel button, so I can queue work or take it back.
3. **As the owner**, when a run fails or is incomplete I want to read why ("corpus not indexed: 1 FAILED (CORRUPT_FILE)") without an internal host:port in the text, so I can fix it and also show the screen in a client demo.
4. **As the owner**, I want to click an older run in the history and see its metrics and identity, so I can check what a past run scored and on which golden set.
5. **As a colleague given a link** with `?tab=eval&recipe=recipe-a&run=7`, I want run 7 shown when the page opens.

## Owner decisions (Q&A 2026-12-31)

- **D1: The Questions list moves to #6.** Design §4.4 puts it in S2, but its rows only do something once the drawer exists. #5 ships no Questions section and makes no `GET /runs/<id>/questions` request. #6 owns the list (k selector, outcomes, golden-not-on-disk note) and the drawer, both on that endpoint. The epic briefs for #5 and #6 are updated to match.
- **D2: History follows S1's `active_run`.** S1 already polls `/eval/recipes` every 10 s. When the selected recipe's `active_run` changes between two S1 responses (null ↔ a run, a different id, or a different status), S2 refetches history once. This catches runs started outside this page (curl, another tab, a colleague) with no extra polling.
- **D3: Follow the newest run unless pinned.** No `run` param means "show the newest run": when a newer run appears in history, the card moves to it. Clicking an older history row pins it (`?run=<id>`, replaceState). Clicking the newest row, a successful Run evaluation and a successful Cancel all remove the pin.

## Agent defaults (owner may veto)

- **A1: Files.**
  - `src/components/eval/runCardModel.ts`: pure `toRunCard(run, currentGoldenVersion, now)` that returns everything the card renders: heading, stepper steps, detail line, notes, whether metrics show, metric cells, counts, operational and identity text, run-details rows. Also `statusAnnouncement(prev, run)` (A9). All run-state rules live here, so they are unit-tested without the DOM.
  - `src/components/eval/historyRowModel.ts`: pure `toHistoryRow(item, shownId, now)` (A7).
  - `src/components/eval/RecipeDetail.tsx` + CSS module: S2 panel (title row, fingerprint, unreachable line, panel states, card, history).
  - `src/components/eval/RunCard.tsx`, `RunStepper.tsx`, `MetricsGrid.tsx`, `RunDetails.tsx`, `RunHistory.tsx`, each with a CSS module.
  - `src/components/ui/ProgressBar.tsx` + CSS module (design §7).
  - `src/hooks/useRunHistory.ts`: `usePoll(listRuns(recipe), { key: "runs:<recipe>", isDone: () => true })`. It fetches on key change and on `refresh()` only.
  - `src/hooks/useShownRun.ts`: `usePoll(getRun(id), { key: "run:<id>", intervalMs: EVAL_RUN_POLL_MS, isDone: isTerminal })`.
  - `src/hooks/useRunSelection.ts`: the `run` param and D3.
  - `src/hooks/useRunActions.ts`: trigger and cancel, busy flags, toasts (A5, A6).
  - `EvalView.tsx`: replaces the #4 stub with `RecipeDetail` and passes the selected `Recipe`, `currentGoldenVersion`, `active` and `recipes.refresh`.
  - `useRecipeSelection.ts`: selecting another recipe also removes `run` (a pin belongs to one recipe).
  - `StatusBadge.tsx`: new kinds `complete` (check, success, "Complete") and `incomplete` (half circle, error, "Incomplete"). Run `FAILED` reuses the existing `failed` kind (same icon, tone and label). `icons.tsx`: new `HalfCircleIcon`.
  - `lib/time.ts`: new `formatUtc(iso)`, for example "2026-12-30 08:12:03 UTC" (design §4.1 asks for absolute UTC; the existing `formatAbsolute` is local time).
- **A2: Which run is shown** (D3). History comes back newest first (`ORDER BY id DESC`). Shown id = the `run` param if it names a run in the loaded history, else `history[0]`. If the param names no run in the history, or `GET /runs/<id>` returns `404`, the param is removed by replaceState and the newest run is shown (design §4.5, "Run 404"). While history is loading, the param is kept, so a deep link survives a slow first load. The URL is written only while the Evaluation tab is selected (same rule as #4 A5).
- **A3: Polling and refetches.**
  - The shown run polls every `EVAL_RUN_POLL_MS` (2 s) while it is `QUEUED`, `PREPARING`, `COLLECTING` or `SCORING`, the tab is selected and the page is visible. It stops at a terminal state or when another run is shown. Back on the tab, a non-terminal run is fetched at once (`usePoll` resume).
  - When a poll sees the shown run go from non-terminal to terminal, S2 refetches history once and calls S1 `refresh()` once, so the S1 row shows the new latest run.
  - D2: S2 compares the selected recipe's `activeRun` (`id`, `status`) across S1 responses and refetches history once when it changes.
  - The history row of the shown run uses the polled run's status, which is fresher than the last history fetch.
- **A4: Header** (design §4.1).
  - Recipe name `<h2>` (`--text-h2`, `dir="auto"`). "Run evaluation" is the panel's one primary button, right-aligned, rendered only when the recipe is configured.
  - Under it, `--text-sm` muted "Fingerprint <shortId>". The fingerprint is the probe's `fingerprint` for a configured recipe and `latestCompleteRun.fingerprint` for a history-only one; "—" when null. The endpoint is never shown.
  - `reachable === false`: a `--color-error` line with the error icon, "Unreachable: <probe_error>", or "Unreachable" when `probe_error` is null.
- **A5: Run evaluation** (design §4.3).

  | Condition | Button |
  |---|---|
  | Configured, no queued or active run for this recipe | enabled |
  | POST in flight | busy, label kept, disabled |
  | This recipe has a queued or active run | disabled; helper under it via `aria-describedby`: "Run #9 is queued" or "Run #9 is in progress" |
  | Another recipe's run is active | enabled; the POST returns `QUEUED` |
  | Not configured | not rendered |

  - "Queued or active run for this recipe" = the first non-terminal history item (with A3's status override), else S1's `activeRun` for the recipe.
  - Success, `created: true`: no toast. The card shows the returned run at once (before the history refetch lands), the pin is removed, history refetches, S1 `refresh()`.
  - Success, `created: false`: same, plus info toast "Already queued as run #9.".
  - Error: the button is enabled again and an error toast shows. Kind `unavailable` or `network`: "Couldn't reach the evaluation service. Try again." Any other kind: the server `detail` verbatim (already sanitised by #2), or "Couldn't start the run. Try again." when empty. A `404` ("recipe not configured: …") also calls S1 `refresh()`, since config changed.
  - Reachability is not checked client-side: analytics fails an unreachable recipe fast, and the user sees the real reason in the card (design §4.3).
- **A6: Cancel** (queued only, design §4.3). Ghost button in the card's detail line, busy while in flight.
  - Success: info toast "Run #9 cancelled.", pin removed, history refetches, S1 `refresh()`. The card shows the newest remaining run. Analytics deletes a cancelled `QUEUED` row (`store.cancel`), so the run leaves history, and a `GET /runs/9` that races the refetch returns `404` (handled by A2).
  - `409`: info toast "Run #9 already started and can't be cancelled."; the card keeps polling.
  - `404`: error toast with the server `detail`; history refetches.
  - `unavailable` / `network`: error toast "Couldn't reach the evaluation service. Try again."; other kinds: `detail` verbatim.
- **A7: History** (design §4.1).
  - A single-select listbox like S1: `aria-label="Runs"`, one tab stop, `aria-activedescendant`, Up/Down/Home/End, Enter/Space/click selects. Heading "History".
  - Row, at `--size-row` height: "#7"; status badge (`QUEUED` → `run-queued` "Queued #N", or "Queued" when there is no position; `PREPARING`/`COLLECTING`/`SCORING` → `running`; `COMPLETE` → `complete`; `INCOMPLETE` → `incomplete`; `FAILED` → `failed`); relative time; then "R@5 0.857  MRR 0.617" (mono, 3 decimals, "—" per missing value) for `COMPLETE` with `headlineMetrics`, or the `failure_reason` on one line with ellipsis for `INCOMPLETE` / `FAILED`.
  - Relative time uses `finishedAt` for terminal runs, else `createdAt`. Null drops it.
  - The shown row has `--color-surface-raised`, the muted word "shown" and `aria-selected="true"`. No amber bar (design §4.1: at most two amber bars at once).
  - Accessible name, comma-joined, skipping parts that don't apply: "Run 7", status word ("complete", "queued, position 2", "running: collecting", "incomplete", "failed"), relative time, "Recall@5 0.857, MRR 0.617" or the full `failure_reason`, "shown".
  - Every run is listed (the API has no limit). No paging.
- **A8: Run card** (design §4.1, §4.2). `--color-surface-raised`, `--radius-card`, `--space-4` padding. Heading "Run #7 · <Status>" (Queued, Preparing, Collecting, Scoring, Complete, Incomplete, Failed).
  - **Stepper:** `<ol>` of Queued, Preparing, Collecting, Scoring, then the outcome step. Done steps are muted with a check icon. The current step is `--color-info` with a spinner icon (clock for `QUEUED`) and `aria-current="step"`. `INCOMPLETE` and `FAILED` show steps 1–4 muted with no checks, and the outcome step "◐ Incomplete" or "✕ Failed" in error tone. Before a terminal state the outcome step reads "Complete", muted.
  - **Detail line and metrics:** exactly the design §4.2 table. Additions:
    - `PREPARING` with `progress.total === 0` counts as "no progress yet".
    - The progress bar has `aria-valuenow`, `aria-valuemax` and `aria-valuetext` "9 of 14 documents indexed".
    - `COMPLETE` with `metricsStatus = "none"`: info note "This run has no scores yet. Metrics show once it is scored." and no metrics. *(Not in the design.)*
    - The old-golden note shows for a `COMPLETE` run when the run's `goldenVersion` and S1's `currentGoldenVersion` are both non-null and differ. Golden versions go through `shortId`.
  - **Metrics grid** (shown only for `COMPLETE` with current scores). Headline group: Recall@5 and MRR at `--text-metric`. Secondary group: every other Recall@k the run scored (keys of `recallAt`, numeric order), then Coverage@5. A metric whose key is absent (for example a run with k < 5) is left out, not shown as "—" (design: "only ks the run scored are shown"). A null `mrr` shows "—". 3 decimals, Plex Mono, tabular numbers.
  - **Counts line:** "21 scored · 4 excluded (unanswerable) · 0 errored", with "· N timed out" appended only when `timeouts > 0`.
  - **Operational line:** "Latency p50 182 ms · p95 340 ms · Index 255.6 s". A null `timeToIndexS` gives "Index —" followed by muted "(already indexed)". A null latency gives "—".
  - **Identity line** (all statuses, once the run has the values): "Golden v1 · corpus 3f9a01c2 · k 10 · analytics 2370d97", values through `shortId`, "—" when null.
  - **Run details ▸:** ghost disclosure, `aria-expanded`, collapsed by default and kept per page while the same run is shown. Rows: full fingerprint, corpus hash, analytics sha, scorer version, then Created, Started (`preparingStartedAt`), Indexed (`allIndexedAt`) and Finished in `formatUtc`. Null shows "—".
  - **Finished line** (`COMPLETE` with current scores): "Finished 2 h ago", from `useNow(EVAL_NOW_TICK_MS)`.
- **A9: Announcements** (design §4.2, §9). Only transitions seen by polling the same run are announced, through `useAnnounce`. Nothing is announced on first load, on switching the shown run or on queue position changes. Copy: "Run 7 is preparing", "Run 7 is collecting", "Run 7 is scoring", "Run 7 completed: Recall@5 0.857" (or "Run 7 completed" when metrics are hidden or R@5 is absent), "Run 7 is incomplete: <failure_reason>", "Run 7 failed: <failure_reason>" (the reason is dropped when null).
- **A10: Panel states** (design §4.5).

  | Condition | Right panel |
  |---|---|
  | No recipe selected | "Select a recipe to see its runs." (unchanged) |
  | History loading, no data | title row + skeleton card (3 lines) + 3 skeleton history rows |
  | History loaded, empty | title row + button + the §4.5 "No runs yet…" copy; no History section |
  | History first-load error, kind `unavailable` | title row + `ServiceUnavailable`, "Try again" refetches |
  | History first-load error, other kind | title row + `InlineError` "Couldn't load runs." + secondary "Try again" *(not in the design; same pattern as the run error)* |
  | Shown run loading, no data | title row + skeleton card + history |
  | Shown run error, not `404` | title row + `InlineError` "Couldn't load run #7." + "Try again" in place of the card; history stays |
  | Data, then a failed poll or refetch | data kept, `RefreshStatus` under the title row with `refreshReason(error)`; the next success removes it |

- **A11: Recipe switch and tab switch.** A new recipe gives new hook keys: old data is dropped at once, the skeleton shows, and in-flight requests abort. An in-flight trigger or cancel is not aborted (the server acts anyway); its toast still shows, and its refetches apply to the recipe it was started for. On the Ask tab, polling pauses and the URL is not written.

## Requirements

### Must have

- S2 replaces the #4 right-panel stub: header (A4), run card (A8), history (A7), panel states (A10).
- Shown run per D3 and A2, with `?run=` deep links.
- Polling and refetches per A3, including D2.
- Run evaluation per A5, Cancel per A6, with toasts.
- Announcements per A9.
- `RunStepper`, `ProgressBar`, `MetricsGrid`, `RunDetails` and the new badge kinds per design §7; motion per design §8 using the existing duration and easing tokens.
- `npm run build` and `npm test` stay green. Tokens only: no new colors, fonts, radii or shadows, and no px except ±1px.

### Nice to have

- None.

### Out of scope

- The Questions list and the S3 drawer, the `q` param (D1, #6).
- The Compare runs button, S4, the `compare` param (#7).
- Any server change (center, analytics). All fields needed are in place since #2.
- A per-question count while `COLLECTING` (the API has none; design §10).
- Which step a `FAILED` run failed at (outcome only, design §4.2).
- Sorting, filtering or paging history.
- Rescoring stale runs from the UI.
- Playwright (#8).

## Data Model

None. No server or storage change.

## API Changes

None. The client already has `listRuns`, `getRun`, `triggerRun` and `cancelRun` in `api/eval.ts` (#3), and #2 added every field S2 reads.

| Call | Use | Responses S2 handles |
|---|---|---|
| `GET /eval/runs?recipe=<name>` | history, newest first; `headline_metrics` on `COMPLETE` items with current scores | 200; 503/504 |
| `GET /eval/runs/<id>` | the shown run: status, `queue_position`, `progress`, `failure_reason`, identity, `metrics_status`, `metrics` | 200; 404 (drop pin); 503/504 |
| `POST /eval/runs` `{"recipe": "recipe-a"}` | trigger | 202 with the run plus `created`; 404 not configured; 409 golden set or corpus manifest invalid; 503/504 |
| `POST /eval/runs/<id>/cancel` | cancel a queued run | 200 `{"id", "cancelled": true}`; 404; 409 not queued; 503/504 |

`GET /eval/runs/<id>` while preparing:

```json
{
  "id": 9, "recipe": "recipe-a", "status": "PREPARING", "queue_position": null,
  "fingerprint": "c988179f0a…", "golden_version": "v1", "corpus_hash": "3f9a01c2…",
  "analytics_sha": "2370d97…", "k": 10, "failure_reason": null,
  "progress": {"indexed": 9, "total": 14},
  "created_at": "2026-12-31T09:00:00Z", "preparing_started_at": "2026-12-31T09:00:01Z",
  "first_xadd_at": null, "all_indexed_at": null, "finished_at": null,
  "scorer_version": null, "metrics_status": "none", "metrics": null
}
```

## UI Changes

**Files to change:** `EvalView.tsx`, `EvalView.module.css`, `useRecipeSelection.ts`, `StatusBadge.tsx`, `StatusBadge.module.css`, `icons.tsx`, `lib/time.ts`, plus the new files in A1. `components.md` already lists the new components (design pass).

**TypeScript types:** no change to `evalTypes.ts`. New `RunCardModel` (`runCardModel.ts`) and `HistoryRowModel` (`historyRowModel.ts`). `EvalBadgeStatus` gains `complete` and `incomplete`.

**Right panel:**

```
+- recipe-a ----------------------------------------------- [ Run evaluation ] -+
|  Fingerprint c988179f                                                         |
|  ⟳ Can't refresh · retrying                       only after a failed refresh |
|  ┌ Run #9 · Preparing ───────────────────────────────────────────────────┐    |
|  │  ✓ Queued ─ ◌ Preparing ─ 3 Collecting ─ 4 Scoring ─ Complete          │    |
|  │  Indexing 9 of 14 documents                                            │    |
|  │  ▓▓▓▓▓▓▓▓▓▓▓▓░░░░░░░                                                   │    |
|  │  Golden v1 · corpus 3f9a01c2 · k 10 · analytics 2370d97  Run details ▸ │    |
|  └────────────────────────────────────────────────────────────────────────┘    |
|  History                                                                      |
|  #9  ◌ Running     just now                                            shown  |
|  #7  ✓ Complete    2 h ago    R@5 0.857  MRR 0.617                            |
|  #5  ✕ Failed      1 d ago    corpus not indexed: 1 FAILED (CORRUPT_FILE)     |
+-------------------------------------------------------------------------------+
```

The `COMPLETE` card layout is design §4.1, without the Questions section (D1).

**Behaviour:**
- Run evaluation → busy → card shows the new run (Queued with position and Cancel, or Preparing), then follows it every 2 s to the terminal state; history and S1 update when it ends.
- Clicking an older history row shows it and pins it in the URL; clicking the newest row unpins.
- Cancel on a queued run → toast → card shows the newest remaining run.
- Switching to Ask pauses polling; switching back fetches a non-terminal run at once.

## Edge Cases

1. **Recipe never run.** Empty state with the button; the first Run evaluation shows the new run in the card and creates the History section.
2. **History-only recipe** (not configured). No button; history and cards are read-only; fingerprint from the latest complete run.
3. **Unreachable recipe.** "Unreachable: <probe_error>"; the button stays enabled. A run started anyway fails fast and the card shows the `FAILED` reason.
4. **Trigger while another recipe runs.** The response is `QUEUED` with a position; the card shows "Queued, position 1." and Cancel.
5. **Double trigger** (two tabs, or S1 not yet updated). The server returns the existing queued run with `created: false`; info toast "Already queued as run #9.".
6. **Cancel loses the race** (the run started). `409` toast; the card keeps polling and shows Preparing.
7. **Run started outside this page.** Within one S1 poll (≤ 10 s), S1's `active_run` changes, history refetches, and an unpinned card moves to the new run (D2, D3).
8. **Pinned older run while a new run starts.** The card stays on the pinned run; the new run shows in history as Running, and the button is disabled with "Run #9 is in progress".
9. **Deep link to a run of another recipe or a missing run.** The pin is removed silently; the newest run is shown.
10. **`PREPARING` with `progress` null or `total` 0.** "Uploading the eval corpus and waiting for the index…", no progress bar.
11. **`COMPLETE` with stale scores** (`metrics_status = "stale"`). Info note, metrics hidden; history row shows no metrics (the API sends `headline_metrics: null`).
12. **`COMPLETE` on an old golden version.** Metrics shown with the old-golden note; S1's `current_golden_version` null hides the note.
13. **`INCOMPLETE` / `FAILED` with `failure_reason` null.** The detail line shows the status word only, with no empty error line.
14. **Run with k < 5.** No Recall@5 or Coverage@5 cells; the announcement reads "Run 7 completed".
15. **Analytics down while a run is polled.** The card keeps the last data, `RefreshStatus` shows "Can't refresh · evaluation service unavailable", and polling continues; the next success clears it, and a terminal state seen then triggers the A3 refetches.
16. **Recipe switched while a POST is in flight.** The toast still shows; history refetch applies to the original recipe (A11), and the new recipe's S2 is not disturbed.
17. **Long `failure_reason` or recipe name.** History row ellipsizes the reason (full text in the accessible name and in the card when shown); the name ellipsizes in the title row; the button never truncates.
18. **Unknown run status** (`toRunStatus` maps it to `FAILED`). Shown as Failed; polling stops. *(Should not happen; documented so the card never crashes.)*

## Testing Criteria

Vitest + Testing Library, with the existing `fakeFetch`, `json` helper, fake timers, `setVisibility` and the `ToastProvider` / `LiveRegionProvider` wrappers. This list needs **owner approval before test code is written** (PRD section 0.4).

### Card model (C, `components/eval/runCardModel.test.ts`)

- **C1.** Each status in design §4.2 gives the right heading, stepper (done/current/muted, `aria-current`), detail line and metrics visibility: `QUEUED` with position 2, `PREPARING` without progress, with progress 9/14, with `total` 0, `COLLECTING`, `SCORING`, `COMPLETE` current, `COMPLETE` stale, `COMPLETE` `metrics_status` none, `INCOMPLETE`, `FAILED` (steps 1–4 muted, no checks).
- **C2.** Metrics: headline R@5 and MRR; secondary group lists the other scored ks in numeric order then Coverage@5; k < 5 run omits Recall@5 and Coverage@5; `mrr` null shows "—".
- **C3.** Counts line with and without timeouts; operational line with `timeToIndexS` null ("Index —" + "(already indexed)") and null latency.
- **C4.** Identity line uses `shortId` and "—" for nulls; run-details rows show full values and `formatUtc` times.
- **C5.** Old-golden note when versions differ; none when equal or when `currentGoldenVersion` is null; none for non-`COMPLETE` runs.
- **C6.** `failure_reason` null on `INCOMPLETE` / `FAILED` gives no empty reason line.
- **C7.** `statusAnnouncement`: each transition copy in A9; `null` for first load (no previous), same status, a different run id, or a queue position change.

### History model (H, `components/eval/historyRowModel.test.ts`)

- **H1.** Badge per status, "Queued #2" / "Queued", metrics text for `COMPLETE`, failure reason for `INCOMPLETE` / `FAILED`, nothing for active runs.
- **H2.** Relative time from `finishedAt` for terminal runs and from `createdAt` otherwise; null drops it.
- **H3.** Accessible name per A7, including "shown".

### UI pieces (U, `components/ui/ui.test.tsx` and `components/eval/*.test.tsx`)

- **U1.** `StatusBadge` `complete` and `incomplete` render icon and label; existing kinds unchanged.
- **U2.** `ProgressBar` exposes `role="progressbar"`, `aria-valuenow`, `aria-valuemax`, `aria-valuetext`.
- **U3.** `RunStepper` is an `<ol>` with exactly one `aria-current="step"` for non-terminal runs and none for terminal ones.
- **U4.** `RunDetails` toggles `aria-expanded` and shows the full values as text.
- **U5.** `RunHistory` listbox: one tab stop, arrow/Home/End move `aria-activedescendant`, Enter/Space/click call `onSelect`, "shown" row has `aria-selected="true"`.

### Panel, polling and URL (S, `components/eval/RecipeDetail.test.tsx` or `EvalView.test.tsx`)

- **S1.** Selected recipe, history pending: skeleton card + 3 skeleton rows. Empty history: the "No runs yet" copy and an enabled button.
- **S2.** History loads, no `run` param: newest run fetched and shown; no `run` written to the URL.
- **S3.** `?run=5` naming a listed run: run 5 shown, its row "shown". `?run=99` not listed, or `GET /runs/5` returns 404: param removed by replaceState, newest shown.
- **S4.** Clicking an older row writes `run` by replace and shows it; clicking the newest row removes `run`.
- **S5.** A non-terminal shown run polls every `EVAL_RUN_POLL_MS`; reaching `COMPLETE` stops polling, refetches history once and calls S1 `refresh` once; the metrics grid appears.
- **S6.** No `/eval/runs/<id>` request while the Ask tab is selected; back on Eval, a non-terminal run is fetched at once.
- **S7.** D2: an S1 response whose `active_run` for the selected recipe differs from the previous one refetches history once; an unchanged one does not. With no pin, the card moves to the new newest run; with a pin, it stays.
- **S8.** History-only recipe: no Run evaluation button. Unreachable recipe: "Unreachable: <probe_error>" line.
- **S9.** History 503 on first load: `ServiceUnavailable`; other error: "Couldn't load runs." with "Try again". Run 500: "Couldn't load run #7." with "Try again", history still shown. Data then a failed poll: `RefreshStatus` shown, cleared on the next success.
- **S10.** Switching recipe removes `run` from the URL and shows the new recipe's skeleton, never the old recipe's card.

### Actions (X, same files)

- **X1.** Run evaluation: busy during the POST; on `created: true` the card shows the returned run before the history refetch resolves, `run` is removed, history refetches, S1 `refresh` is called, no toast.
- **X2.** `created: false`: info toast "Already queued as run #9.".
- **X3.** POST 409 with a detail: error toast with the detail verbatim; 503: "Couldn't reach the evaluation service. Try again."; empty detail: "Couldn't start the run. Try again."; the button is enabled again. POST 404 also calls S1 `refresh`.
- **X4.** Button disabled with helper "Run #9 is queued" / "Run #9 is in progress" when this recipe has a queued or active run (from history, or from S1's `activeRun`); enabled when only another recipe's run is active.
- **X5.** Cancel: busy; success toast "Run #9 cancelled.", history refetch, newest remaining run shown. 409: toast "Run #9 already started and can't be cancelled." and polling continues. 404: error toast and history refetch.

### Announcements (A)

- **A1.** Polling a run through `PREPARING` → `COLLECTING` → `COMPLETE` announces "Run 9 is collecting" then "Run 9 completed: Recall@5 0.857" once each; first load and switching runs announce nothing.

### Regression (G)

- **G1.** All existing web tests pass. #4's P6–P8 still hold with S2 in the right panel; the right panel heading is still the recipe name.
- **G2.** `npm run build` passes; `styles.test.ts` token checks pass.

## Dependencies

- #2 eval-ui-api (merged: `headline_metrics` on `GET /runs`, sanitised `failure_reason` / `probe_error` / `detail`, `current_golden_version`, `active_run`).
- #3 eval-ui-shell (merged: `api/eval.ts` calls, `EvalError`, `usePoll`, `urlState`, `ServiceUnavailable`, `RefreshStatus`, `refreshReason`, `TwoPanelLayout`).
- #4 eval-ui-recipes (merged: `useRecipes` with `refresh`, `useRecipeSelection`, `lib/shortId.ts`, listbox pattern, `useNow`).
- Existing `ToastProvider`, `LiveRegionProvider`, `Button` (`busy`), `Skeleton`, `InlineError`.
- No new npm packages. No server change.
- Branch `feature/eval-ui-run-control` from `rag_eval`, merged back into `rag_eval`.
