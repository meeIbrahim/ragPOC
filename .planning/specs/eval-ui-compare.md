# Spec: S4 Compare

**Created**: 2026-12-31
**Status**: done (merge 48567c9)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-ui`, feature 7
**Source**: epic brief #7; `.planning/design/screens/rag-eval-ui.md` §2.2 (URL `compare`, `q`, push vs replace), §3.4 (Compare runs button), §6.1 (S4 layout), §6.2 (S4 states), §7 (RunPicker, DeltaTable, McNemarCard, FlipList), §9 (a11y); `specs/eval-compare.md` (the `GET /compare` body and 409 checks, epic 3 #11); `specs/eval-ui-questions.md` (generic `QuestionDrawer`, `QuestionsCacheProvider`, page-level k D2); `specs/eval-ui-run-control.md` (`useListboxNav`, PD2 queued refresh); `specs/eval-ui-shell.md` (`urlState`, `EvalError`)
**Size**: S–M (about 1 to 1.5 days)

---

## Problem

Since slice 1c the whole point of the eval work, comparing two recipes fairly, only works through curl: `GET /compare?a=7&b=8` returns per-metric deltas, per-question flips per k and an exact McNemar p-value as raw JSON, and a `409` refusal is a line of text in a terminal. The Evaluation tab (#4–#6) can run, watch and inspect one recipe, but it can't put two runs side by side. Until S4 exists, the demo stops at "here are two sets of numbers", and the owner must work out by hand which questions flipped and whether the difference is significant.

## Goal

- An S1 "Compare runs" button opens S4 in the right panel (`?compare=a,b`, pushed), with the recipe selection visually cleared.
- S4 has two run pickers (A, B) over every `COMPLETE` run, grouped by recipe. It shows the shared run identity, a deltas table (B − A, signed, no color), a McNemar card at Recall@5 with `p` and `n`, and two flip lists ("A only", "B only") at a selectable k.
- A flip row opens the S3 drawer (from #6) on the run that hit that question, with `?q=` in the URL (D1).
- Every design §6.2 state renders: fewer than two `COMPLETE` runs, loading, result, no flips at k, refused (`409`) with the `detail` verbatim, run gone (`404`), same run picked twice, error, analytics down.

## User stories

1. **As the owner**, after running A and B I want to click "Compare runs" and see Recall@1/3/5/10, MRR, coverage, latency and time to index for both, with the signed difference, so I know where B differs from A without curl.
2. **As the owner**, I want the McNemar result in one sentence with `p` and `n`, so I don't claim "B is better" on a 2-question difference.
3. **As the owner**, I want to see which questions only A hit and which only B hit at k = 5, and open one to see what each run retrieved, so I can explain a difference in a client demo.
4. **As the owner**, when I pick two runs that can't be compared (different golden version, corpus or k), I want the reason in plain text, not a broken table.
5. **As a colleague given a link** `?tab=eval&compare=7,8&q=q-0004`, I want S4 open on that pair with the drawer showing q-0004.

## Owner decisions (Q&A 2026-12-31)

- **D1: `q` in the URL in S4.** Opening a flip row writes `?q=<id>` next to `?compare=a,b` (replace). The drawer's run is derived from the flip column that holds `q` at the current flip k. A question that is A-only at one k is never B-only at another (if A hits at rank ≤ k1 and B doesn't, B can't hit at a larger k while A misses), so the column is unambiguous. After a reload k is the default again (#6 D2: k is page state). If `q` isn't a flip at that k, `q` is removed silently (design §2.2 fallback).
- **D2: An S1 click leaves S4.** Clicking a recipe while S4 is open removes `compare` and `q` and selects that recipe (replace, like every recipe selection). Back still returns to the entry before S4 opened.
- **D3: Picker freshness follows S1.** S4 refetches `GET /eval/runs` once when any recipe's `latestCompleteRun` id changes in S1's polled `/recipes` data. The chosen pair stays. Defaults are recomputed only when no valid pair is chosen yet. The compare result is never refetched for the same pair: `COMPLETE` runs don't change.

## Agent defaults (owner may veto)

- **A1: Files.**
  - `src/api/eval.ts`: `listRuns(recipe?: string)`. With no recipe it calls `/eval/runs` with no query (analytics already returns every recipe's runs). Existing callers are unchanged.
  - `src/components/eval/compareModel.ts`: pure functions, unit-tested without the DOM. `parsePair(param)` (A3); `pickerGroups(runs, recipeOrder, currentGoldenVersion, now)` (A4); `defaultPair(groups)` (A5); `deltaRows(view)` (A7); `formatDelta`, `formatRate`, `formatMs`, `formatIndexSeconds` (A7; `lib/time.ts` already has an unrelated `formatSeconds`); `mcnemarLines(mcnemar, absentReason)` (A8); `flipKs(view)` and `flipRows(view, k)` (A9); `goneRunId(detail, a, b)` (A10).
  - `src/components/eval/ComparePanel.tsx` + CSS module: S4 shell, header with Close, pickers, identity line, same-fingerprint note, states (A11).
  - `src/components/eval/RunPicker.tsx`, `DeltaTable.tsx`, `McNemarCard.tsx`, `FlipList.tsx` + CSS modules (design §7).
  - `src/hooks/useCompareRuns.ts`: all runs, filtered to `COMPLETE`, refetched per D3.
  - `src/hooks/useCompare.ts`: `getCompare(a, b)` for the chosen pair, aborting the previous request when the pair changes.
  - `src/hooks/useCompareSelection.ts`: the `compare` and `q` params in S4: open, close, set pair, open/close question, removal rules (A3, D1).
  - `RecipesPanel.tsx`: the Compare runs button (A2).
  - `EvalView.tsx`: right panel shows `ComparePanel` while `compare` is present, else S2 or nothing selected; passes the recipe list no selected name while S4 is open; passes `recipes.data` to S4 for order, current golden version and the D3 signature.
  - `useRecipeSelection.ts`: `select(name)` also removes `compare` (D2).
- **A2: Compare runs button** (design §3.4). Secondary, full content width, at the top of the S1 panel above the list. Disabled with visible helper text "No completed runs yet" (`aria-describedby`) when no recipe has a `latestCompleteRun`, and while `/recipes` has no data (loading, error, 503). Click: `writeParams({compare: "", q: null}, "push")`. S4 writes the resolved pair by replace once runs load (A5).
- **A3: The `compare` param.** `parsePair("7,8")` → `{a: 7, b: 8}`. Anything else (empty, one id, non-integer, extra parts) → null, meaning "use defaults". Once runs are loaded, an id that isn't a `COMPLETE` run in the list falls back to that side's default, silently, and the param is rewritten by replace (design §2.2). An id on an old golden version is a valid choice and is kept; the server's `409` explains it. Picker changes write `compare=a,b` by replace. `q` is removed whenever the pair changes. Close removes `compare` and `q` by replace. No URL write while the Ask tab is selected (the #4–#6 rule).
- **A4: Picker options** (design §6.1). Native `<select>` per side with visible labels "A" and "B". One `<optgroup>` per recipe, in `/recipes` order, with recipes absent from `/recipes` after them by name. Groups with no `COMPLETE` run are omitted. Within a group: runs on the current golden version first, newest first by id, then runs on another golden version, newest first. Option text: `recipe · run #id · <relative finished time>`. Old-golden runs append `(golden <shortId>, old)`. A run is old only when `currentGoldenVersion` is not null and differs. `COMPLETE` runs with no headline metrics (scores not current) append `· scores stale`, because the server will refuse them with a `409`. This is an addition to the design.
- **A5: Default pair** (design §6.1, refined). A = newest current-golden run of the first group that has one. B = newest current-golden run of the next group that has one, else the second-newest current-golden run of A's group. If fewer than two current-golden runs exist, fall back to the same rule over all `COMPLETE` runs. If there are fewer than two `COMPLETE` runs in total, show the "needs two completed runs" state. Refinement: the design says "latest `COMPLETE`". Preferring current-golden runs keeps the default pair from opening on a `409`.
- **A6: Identity line and notes.** `Golden <shortId(goldenVersion)> · corpus <shortId(corpusHash)> · k <k> · <nQuestions> scored questions`. A null part is left out. When `sameFingerprint` is true, add the info note "Both runs used the same index fingerprint, so differences come from run-to-run variation." On a `409` the identity line is hidden: there is no shared identity.
- **A7: Deltas table** (design §6.1). Rows in order:
  - Recall@k for each k in `metrics.recallAt` (ascending).
  - MRR.
  - Coverage@5: `HEADLINE_K`, or the largest k when 5 is absent, labelled with that k.
  - Latency p50.
  - Latency p95.
  - Time to index.

  Formats: rates 3 decimals, latency integer `ms`, time to index 1 decimal `s`, and the same unit on the delta. The delta always shows a sign: `+`, U+2212 `−` for negative, and zero shows `0.000` / `0 ms` / `0.0 s` with no sign. `—` when a side or the delta is null. One footnote under the table per null cell kind. Time to index null: "— not available: run #8 was already indexed, so it has no time to index." Any other null: "— not available for run #8." No color on deltas. Skeleton while loading: 9 rows.
- **A8: McNemar card** (design §6.1). Title "Recall@5 (Hit@5) · exact McNemar".
  - Line 1, mono: `p = 0.344   n = 21   discordant 4 (A only 3, B only 1)`. `p` has 3 decimals; below 0.001 it shows `p < 0.001`.
  - Line 2 when p < 0.05: "A and B differ at Recall@5 (p < 0.05): B hits <bOnly> questions A misses; A hits <aOnly> that B misses." Otherwise: "No significant difference at Recall@5."
  - `mcnemar` null: the card shows `mcnemarAbsentReason` verbatim.
  - No "better/worse" wording.
- **A9: Flips** (design §6.1).
  - "Flips at k" `<select>` over `flipKs(view)`, the ascending keys of `flips`.
  - The selected k is the page-level `preferredK` from #6 (`EvalView`) when it is in `flipKs`, else `defaultK` from `questionModel` (5, else the largest). Changing it writes `preferredK`, so S2 and S4 share one k, as #6 D2 intends.
  - Two columns "A only (n)" and "B only (n)", each a single-select listbox using `useListboxNav`.
  - Row: question id (mono), question text (ellipsis, `dir="auto"`, `—` when null), "rank r" from the hitting side's first-hit rank (`—` when null).
  - Accessible name: `q-0004, <text>, hit by A at rank 4`.
  - Empty at k: "No flips at k = 5: both runs hit the same questions." shown once, in place of both columns.
- **A10: `404` handling.** The detail is `run <id> not found`. `goneRunId` reads the id and matches it to side a or b. That side resets to its default, recomputed without the gone id, and the runs list is refetched. An inline note "Run #8 no longer exists." shows until the next pair change. When the id can't be read, both sides reset.
- **A11: Request states** (design §6.2).
  - Runs list loading: pickers disabled, table skeleton.
  - Runs list error (non-503): `InlineError` "Couldn't load runs." + "Try again".
  - Compare loading: pickers enabled, previous result replaced by the skeleton.
  - `409`: an info card with heading "These runs can't be compared", the `detail` verbatim, and the hint "Pick two completed runs scored on the same golden set, corpus and k."
  - `500` / network: `InlineError` "Couldn't compare runs #7 and #8." + "Try again".
  - `503` / `504`: the existing `ServiceUnavailable` state (design §3.3 rows 3–4).
  - Same run picked twice: request sent as usual (the server allows it). All-zero deltas and no flips.
- **A12: Drawer from a flip row** (D1).
  - `QuestionDrawer` gets `runId` = the hitting run (a for "A only", b for "B only"), `questionIds` = that column's ids at the current k, `k` = flip k, `goldenVersion` = compare `goldenVersion`, `active`, and no `metricsStatus`. Compare already requires current scores, so the cache is used as is (#6 A2).
  - Previous / Next walk that column.
  - Close / Esc remove `q` and return focus to that column's listbox with the row active.
  - Changing k keeps the drawer when `q` is still a flip, else closes it and removes `q`.
  - The selected row has the amber bar.
  - Drawer layout and positioning are as in S2 (#6 PD2).
- **A13: Tab switch.** S4 stays mounted, hidden with the Evaluation panel. No requests start while hidden (`active` gates `useCompareRuns` and `useCompare`). A request in flight completes.
- **A14: Back / Forward.** Opening S4 pushes, so Back closes S4 and restores S2 for the `recipe` still in the URL. Forward reopens it. The pair comes from the URL, and its compare result loads again.

## Requirements

### Must have

- Compare runs button in S1 with its disabled state (A2).
- S4 pickers, defaults, URL sync (A3–A5, D3).
- Identity line, same-fingerprint note, deltas table with signed deltas and footnotes, McNemar card, flips with k selector (A6–A9).
- Flip row opens the S3 drawer with `q` in the URL (D1, A12).
- Every §6.2 state, including `409` verbatim and `404` reset (A10, A11).
- S1 click leaves S4 (D2); Close and Back leave S4 (A3, A14).
- Keyboard and roles per design §9: labelled selects, `<table>` with scoped headers, listboxes with one tab stop each, focus ring, status words in accessible names.

### Nice to have

- Keep the last compare result per pair in memory, so Back / Forward don't refetch.
- A "Swap A and B" ghost button.

### Out of scope

- Playwright acceptance for compare (#8).
- Any analytics or center change: `GET /compare` and `GET /runs` already return what S4 needs.
- Charts, p-values at other ks, multiple-comparison correction, comparing more than two runs.
- Color-coded "better/worse" deltas (design rules them out).
- Mobile or tablet layouts (design-config: single user, laptop width; 1280 and 1440 must work).

## Data Model

None. No new tables, columns or tokens.

## API Changes

No server change. Client only:

- `listRuns(recipe?: string)`. `GET /eval/runs` without `recipe` returns `{"runs": [...]}` for every recipe, same item shape as today (`id`, `recipe`, `status`, `golden_version`, `finished_at`, `headline_metrics`, …).
- `getCompare(a, b)` (exists): `GET /eval/compare?a=7&b=8`. The body is as in `specs/eval-compare.md`:

```json
{
  "a": {"id": 7, "recipe": "recipe-a", "fingerprint": "…", "analytics_sha": "…", "finished_at": "2026-12-31T08:00:00Z"},
  "b": {"id": 8, "recipe": "recipe-b", "fingerprint": "…", "analytics_sha": "…", "finished_at": "2026-12-31T09:00:00Z"},
  "golden_version": "3f9a01c2…", "corpus_hash": "…", "k": 10, "scorer_version": "…",
  "same_fingerprint": false, "n_questions": 21,
  "metrics": {"recall_at": {"1": {"a": 0.524, "b": 0.381, "delta": -0.143}, "…": {}},
              "mrr": {"a": 0.617, "b": 0.466, "delta": -0.151},
              "mean_coverage_at": {"5": {"a": 0.701, "b": 0.688, "delta": -0.013}},
              "latency_p50_ms": {"a": 182, "b": 240, "delta": 58},
              "latency_p95_ms": {"a": 340, "b": 411, "delta": 71},
              "time_to_index_s": {"a": 255.6, "b": null, "delta": null}},
  "flips": {"5": {"a_only_count": 2, "b_only_count": 2,
                  "a_only": [{"id": "q-0004", "question": "How do I…", "a_first_hit_rank": 4, "b_first_hit_rank": null}],
                  "b_only": [{"id": "q-0007", "question": "How do I pin…", "a_first_hit_rank": 7, "b_first_hit_rank": 2}]}},
  "mcnemar": {"k": 5, "n_questions": 21, "a_only": 2, "b_only": 2, "discordant": 4, "p_value": 1.0},
  "mcnemar_absent_reason": null
}
```

- Errors (center proxies analytics' `{"detail": …}`):
  - `404`: `run 8 not found`.
  - `409`: `run 8 is RUNNING; only COMPLETE runs are compared`, or `runs are not comparable: golden_version differs (…); k differs (10 vs 5)`, or `run 8 has no scores under the current scorer version …`.
  - `503` / `504`: from center.
- **Wire-type check (from #6):** `hit` came as 0/1 on `/questions`. The compare body computes flips server-side, so the client reads only counts and ranks. The visual check confirms ranks, counts and `p_value` are numbers on a live payload before merge.

## UI Changes

**Files** (A1): `api/eval.ts`, `components/eval/{compareModel.ts, ComparePanel.tsx, RunPicker.tsx, DeltaTable.tsx, McNemarCard.tsx, FlipList.tsx}` + CSS modules, `hooks/{useCompareRuns.ts, useCompare.ts, useCompareSelection.ts}`, `RecipesPanel.tsx`, `EvalView.tsx`, `useRecipeSelection.ts`, and tests. Test routers in `EvalView.test.tsx` and `App.test.tsx` gain `/eval/runs` (no recipe) and `/eval/compare` routes.

**Types:** no change to `evalTypes.ts` domain types (`CompareView`, `FlipEntry`, `Mcnemar` exist). New local view types live in `compareModel.ts` (`PickerGroup`, `PickerOption`, `DeltaRow`, `FlipRow`).

**Layout** (design §6.1). Right panel:
1. Header "Compare runs" with a ghost Close.
2. Picker row A | B.
3. Identity line, then the same-fingerprint note.
4. Deltas table, then footnotes.
5. McNemar card.
6. "Flips at k" select, then two columns.

The S3 drawer overlays the right panel as in S2. The S1 list shows no amber bar while S4 is open; the Compare runs button sits above it.

**Behavior:**
- Click Compare runs: push `compare=`, S4 opens, defaults resolve and are written by replace.
- Change a picker: replace `compare=a,b`, remove `q`, fetch the new pair.
- Change flip k: columns update; an open drawer stays if `q` is still a flip, else it closes.
- Click / Enter on a flip row: drawer opens on the hitting run, `q` written.
- Close / Esc in the drawer: `q` removed, focus back to the row.
- Close S4: `compare` and `q` removed, S2 for `recipe` or nothing selected.
- Click a recipe in S1: leave S4, select that recipe (D2).
- Back: leave S4 (A14).

## Edge Cases

1. **Fewer than two `COMPLETE` runs in total.** The button is disabled when no recipe has one. With exactly one (reachable by a deep link or after a run is deleted), S4 hides the pickers and shows "Comparing needs two completed runs. Run an evaluation on each recipe first."
2. **One recipe with two `COMPLETE` runs** and the other never run. Default pair is that recipe's two newest runs; the compare works.
3. **Default recipes on different golden versions.** A5 prefers current-golden runs. If only old-golden runs pair up, the `409` card shows the reason verbatim.
4. **Deep link with an unknown, non-`COMPLETE` or malformed id** (`compare=7,abc`, `compare=7,99`, `compare=7,12` where 12 is RUNNING). That side falls back to its default once runs load; the param is rewritten by replace; no error shown.
5. **Run deleted between list and compare** (`404`). Note "Run #8 no longer exists.", that side resets, list refetched (A10).
6. **Run on old golden version picked.** Option shows "(golden 1a2b3c4d, old)". The request returns `409` and the card quotes `golden_version differs (…)`.
7. **`COMPLETE` run with stale scores.** Option shows "· scores stale". Picking it gives a `409` "run 8 has no scores under the current scorer version …". After analytics rescores it, D3's refetch drops the suffix.
8. **k < 5 on both runs.** `mcnemar` null: the card shows "primary k 5 not scored at k = 3". Flip k defaults to the largest. Coverage row uses the largest k.
9. **Same run on both sides.** All deltas `0.000` / `0 ms` / `0.0 s`, no flips message at every k, McNemar `p = 1.000 n = 21 discordant 0`.
10. **Time to index null on one side** (already indexed). Cell and delta `—`, footnote names that run.
11. **A run completes while S4 is open** (D3). The picker list gains it; the chosen pair and result don't change.
12. **Deep link `q` not a flip at the default k**, or not in this pair. `q` removed silently after the compare loads (D1).
13. **Flip k change with drawer open.** Drawer stays if `q` is still in its column at the new k, else it closes (A12).
14. **Analytics goes down mid-session** (`503` on compare or runs). `ServiceUnavailable` shows. When S1 recovers, S4 retries on the next pair change or "Try again".
15. **Rapid picker changes.** The previous compare request is aborted. Only the last pair's result renders; no flicker of an older pair.
16. **Long question text, RTL text.** Ellipsis with full text in the accessible name; `dir="auto"`.
17. **Ask tab selected while S4 open.** No requests, no URL writes; S4 and an open drawer are still there on return.

## Testing Criteria

Vitest + Testing Library, using the existing `fakeFetch`, `json` helper, fake timers and the `ToastProvider` / `LiveRegionProvider` wrappers. This list needs **owner approval before test code is written** (PRD section 0.4).

### Model (K, `components/eval/compareModel.test.ts`)

- **K1.** `parsePair`: `"7,8"`, `"7,7"` valid; `""`, `"7"`, `"7,"`, `"7,abc"`, `"7,8,9"`, `"-1,8"`, `"1.5,8"` → null.
- **K2.** `pickerGroups`: groups in `/recipes` order with unknown recipes last by name; empty groups omitted; non-`COMPLETE` runs dropped; current-golden runs before old ones, each newest first; old suffix with `shortId`; nothing marked old when `currentGoldenVersion` is null; "· scores stale" when headline metrics are null.
- **K3.** `defaultPair`: two recipes → newest of each; one recipe with two runs → its two newest; current-golden runs preferred over a newer old-golden run; fallback over all runs; fewer than two runs → null.
- **K4.** `deltaRows`: row order and labels, Recall@k per k ascending, Coverage@5 or largest k, null cells and footnote kinds (time to index vs other).
- **K5.** Formats: rate `0.857`, delta `+0.048`, `−0.143` (U+2212), `0.000`; `182 ms`, `+58 ms`, `0 ms`; `255.6 s`, `+46.8 s`, `0.0 s`; null → `—`.
- **K6.** `mcnemarLines`: significant sentence with counts, not significant, `p < 0.001`, `p = 1.000`, absent reason verbatim.
- **K7.** `flipKs` ascending; `flipRows` text, `—` for null question or rank, accessible name with side and rank.
- **K8.** `goneRunId`: `run 8 not found` with a=7, b=8 → b; with a=8 → a; same id both sides → both; unparseable → both.

### Hooks (H, `hooks/*.test.tsx`)

- **H1.** `useCompareRuns` calls `/eval/runs` with no query once when active; not while inactive.
- **H2.** `useCompareRuns` refetches once when the `latestCompleteRun` id signature changes, not on other `/recipes` changes (D3).
- **H3.** `useCompare` fetches once per pair; a pair change aborts the in-flight request and only the newer result is returned.
- **H4.** `useCompare` maps `409`, `404`, `500`, network and `503` to the matching `EvalError` kinds with `detail` kept.

### UI pieces (U, `components/eval/*.test.tsx`)

- **U1.** `RunPicker`: labelled `<select>`, `<optgroup>` per recipe, option text, old and stale suffixes, `onChange` with the run id.
- **U2.** `DeltaTable`: `<table>` with `th scope="col"` and `th scope="row"`, signed deltas, footnote text, 9-row skeleton.
- **U3.** `McNemarCard`: both sentences, line 1 text, absent reason.
- **U4.** `FlipList`: listbox, one tab stop, arrows / Home / End, Enter / click call `onOpen`, selected row `aria-selected="true"`, empty-state text.

### S4 view and URL (V, `components/eval/ComparePanel.test.tsx`, `EvalView.test.tsx`)

- **V1.** Compare runs button disabled with "No completed runs yet" when no recipe has a latest `COMPLETE` run and while `/recipes` is loading; enabled otherwise.
- **V2.** Click pushes `compare=` and removes `q`. S4 resolves defaults and writes `compare=7,8` by replace. The S1 list has no selected option. The right panel is named "Compare runs".
- **V3.** Result: identity line with short hashes and `n`, deltas, McNemar, flips at k 5 with counts in the headings.
- **V4.** Picker change replaces `compare`, removes `q`, sends one `/eval/compare` request for the new pair.
- **V5.** Deep link `compare=7,99`: side b falls back to its default after runs load and the URL is rewritten. `compare=abc` uses both defaults.
- **V6.** `409`: card heading, `detail` verbatim, hint; no identity line or table.
- **V7.** `404` on b: note "Run #8 no longer exists.", b resets to its default, runs refetched.
- **V8.** `500`: "Couldn't compare runs #7 and #8." and "Try again" resends. `503`: `ServiceUnavailable`.
- **V9.** Fewer than two `COMPLETE` runs: pickers hidden, message shown, no compare request.
- **V10.** Same-fingerprint note shown only when `same_fingerprint` is true. Same run on both sides renders zero deltas and the no-flips message.
- **V11.** Close removes `compare` and `q` and shows S2 for the `recipe` in the URL (or nothing selected). Back after opening S4 does the same.
- **V12.** Clicking a recipe in S1 while S4 is open removes `compare` and `q` and shows that recipe's S2 (D2).
- **V13.** D3: a polled `/recipes` with a new `latestCompleteRun` id refetches `/eval/runs`; the pair and result stay; no second compare request.
- **V14.** No requests and no URL writes while the Ask tab is selected; S4 is still shown on return.

### Drawer from flips (W, `ComparePanel.test.tsx`)

- **W1.** Clicking an "A only" row opens `QuestionDrawer` for run a (named "q-0004 · run #7"), writes `q=q-0004` by replace, row has the amber bar. A "B only" row opens it for run b.
- **W2.** Previous / Next walk the column's ids; disabled at the ends.
- **W3.** Esc / Close remove `q` and return focus to that column's listbox at the row.
- **W4.** Changing flip k keeps the drawer when `q` is still a flip, closes it and removes `q` when not.
- **W5.** Deep link `compare=7,8&q=q-0004`: drawer opens once compare and questions load; an unknown `q` is removed with no drawer.
- **W6.** Flip k and S2's "hit @" k are shared: k 10 chosen in S4 shows k 10 in S2 after Close when that run scored 10.
- **W7.** A run's questions already cached by S2 make no second `/questions` request.

### Regression (G)

- **G1.** All existing web tests pass. `listRuns(recipe)` callers still send `?recipe=`.
- **G2.** `npm run build` passes (type-checks tests too). `styles.test.ts` token checks pass: no new tokens, no raw px.
- **G3.** `make test` green.

## Dependencies

- Epic 3 #11 eval-compare (merged 2370d97: `GET /compare`, 409 checks, McNemar).
- #1 eval-proxy (merged: `/eval/*` through center).
- #3 eval-ui-shell (merged: `getCompare`, `fromCompare`, `EvalError`, `urlState`, `ServiceUnavailable`).
- #4 eval-ui-recipes (merged: `RecipesPanel`, `useRecipeSelection`, `lib/shortId.ts`).
- #5 eval-ui-run-control (merged: `useListboxNav`, queued refresh PD2).
- #6 eval-ui-questions (merged 64c17f1: `QuestionDrawer`, `QuestionsCacheProvider`, `defaultK`, page-level `preferredK`).
- No new npm packages. No server change. No new tokens.
- Branch `feature/eval-ui-compare` from `rag_eval`, merged back into `rag_eval`.
