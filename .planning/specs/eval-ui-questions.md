# Spec: S2 Questions list and S3 Question drawer

**Created**: 2026-12-31
**Status**: done (merge 64c17f1)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-ui`, feature 6
**Source**: epic brief #6; `.planning/design/screens/rag-eval-ui.md` §2.2 (URL, `q`), §4.1 (S2 layout, Questions section between card and History), §4.4 (Questions list), §5 (S3 drawer), §7 (QuestionRow, QuestionDrawer, ChunkCard, icon-only ghost Button), §8 (drawer motion), §9 (a11y, focus order, `<mark>`); `specs/eval-ui-run-control.md` (shown run, D3 pin, A2, A11, `useListboxNav`); `specs/eval-ui-shell.md` (`urlState`, `EvalError`); `specs/eval-ui-api.md` (`matched_spans`, `title`, `excluded`, `golden_available`)
**Size**: M (about 1.5 to 2 days)

---

## Problem

Since #5 the owner can run a recipe and read its Recall@5 and MRR in S2, but not why it scored that way. Which questions missed, at which rank the evidence first showed up, what the retriever actually returned and which part of a chunk matched the golden evidence still need curl against `GET /runs/<id>/questions` and reading raw JSON with character offsets. That is the step that turns a score into a fix (chunking, k, embedding), and it is also the screen that makes a client demo convincing. #7 (compare) also opens this drawer from its flip list.

## Goal

- S2 shows a Questions section between the run card and History for a `COMPLETE` or `INCOMPLETE` shown run: header "Questions (N)" with a "hit @" k selector, one row per golden question with an outcome icon and word at the selected k.
- Enter, Space or click on a row opens the S3 drawer over the right panel (`&q=<id>`): outcome repeated, question text, type and latency, evidence coverage per k, the retrieved chunks split into "Within k" and "Beyond k", with matched evidence spans underlined, Previous / Next and Close.
- Every outcome (hit, miss, excluded, error, not scored), the golden-set-not-on-disk case and stale scores render as design §4.4 and §5 say.
- The drawer and its data hook are generic: they take a run id and an ordered list of question ids, and fetch on demand with their own loading and error states, so #7 only wires flip rows to them.

## User stories

1. **As the owner**, after a run completes I want to scan 25 questions and see which missed at k = 5, so I know where retrieval fails without reading JSON.
2. **As the owner**, I want to open a missed question and see the top-k chunks it got, with the evidence span underlined in the chunk that matched (at rank 7, beyond k = 5), so I can tell a ranking problem from a chunking problem.
3. **As the owner**, I want to switch "hit @" from 5 to 10 and see which misses become hits, and keep that k when I click an older run.
4. **As the owner**, I want to step through questions with Previous / Next without closing the drawer, so reviewing all misses is quick.
5. **As a colleague given a link** with `?tab=eval&recipe=recipe-a&run=7&q=q-0003`, I want the drawer open on that question when the page loads.
6. **As the owner running a demo**, I want unanswerable questions shown as "excluded" with the reason, so nobody thinks they count as misses.

## Owner decisions (Q&A 2026-12-31)

- **D1: Generic drawer and data hook.** #6 builds a per-run questions cache (`useRunQuestions`) and a `QuestionDrawer` that takes `(runId, questionIds, questionId)` and handles its own loading and error states ("Couldn't load questions for run #8." + "Try again"). #6 tests the fetch-on-demand path directly. #7 only wires flip rows to it and supplies its own source list.
- **D2: k is page state, kept if available.** The selected k is not in the URL. Switching runs keeps it if the new run scored that k; else 5; else the run's largest scored k. A deep link always opens at that default.
- **D3: New token `--size-drawer: 440px`** in `tokens.css` and `tokens.md` (usage: Evaluation question drawer width). No colors, fonts, radii or shadows added.

## Agent defaults (owner may veto)

- **A1: Files.**
  - `src/components/eval/questionModel.ts`: pure functions. `outcome(entry, k)` (A3); `scoredKs(view)` (A4); `defaultK(ks, previous)` (D2); `toQuestionRow(entry, k, goldenAvailable)` returns icon, word, id, text and accessible name; `toDrawer(entry, k, opts)` returns header outcome text, meta line, coverage cells, notes and chunk groups (A7). All outcome rules live here, unit-tested without the DOM.
  - `src/components/eval/spans.ts`: pure `splitSpans(text, spans)` that returns `{text, matched}` segments (A8).
  - `src/components/eval/QuestionsSection.tsx` + CSS module: header, k selector, golden note, list, section states (A5).
  - `src/components/eval/QuestionList.tsx` + CSS module: single-select listbox using `useListboxNav`.
  - `src/components/eval/QuestionDrawer.tsx` + CSS module: drawer shell, header, prev/next/close, focus, states (A6, A7).
  - `src/components/eval/ChunkCard.tsx` + CSS module: rank, title, score, clamped text with `<mark>` spans, "Show more" (A8).
  - `src/hooks/useRunQuestions.ts` + `QuestionsCacheProvider` (A2).
  - `src/hooks/useQuestionSelection.ts`: the `q` param, open/close/prev/next, removal rules (A9).
  - `RecipeDetail.tsx`: renders `QuestionsSection` between the card and History, and the drawer over the right panel.
  - `EvalView.tsx`: wraps the Evaluation tab in `QuestionsCacheProvider`; holds the page-level k (D2).
  - `useRunSelection.ts` / `useRecipeSelection.ts`: changing the shown run or the recipe also removes `q`.
  - `Button.tsx`: icon-only ghost size (`aria-label` required, `--size-control` square), design §7.
  - `icons.tsx`: `ChevronLeftIcon`, `ChevronRightIcon`, `CloseIcon`, `DashIcon`, `BangIcon` (whichever are missing).
  - `styles/tokens.css` + `.planning/design/system/tokens.md`: `--size-drawer: 440px` (D3) and `--underline-match: 2px` (A8; one 2px token per purpose, like `--border-tab` and `--border-dragover`).
- **A2: Questions cache** (D1, design §4.4 "cached per run id").
  - `QuestionsCacheProvider` holds a `Map<runId, QuestionsView>` for the page's lifetime, plus one in-flight promise per run id, so S2 and S4 asking for the same run make one request.
  - `useRunQuestions(runId, { enabled, active, metricsStatus? })` returns `{ data, error, loading, refresh }`. It fetches once when `enabled && active` and the run id is not cached. Errors are not cached; `refresh()` refetches.
  - **Rescored runs:** when the caller passes `metricsStatus` (S2 passes the shown run's) and it differs from the cached payload's `metricsStatus`, the hook refetches once. This covers a stale run rescored on analytics restart (`rescore_on_start`). #7 passes nothing and uses the cache as is.
  - A new run id shows that run's cached data at once, or loading; never the previous run's rows.
- **A3: Outcome at k** (design §4.4), checked in this order:

  | # | Condition | Icon / tone | Row word | Drawer header |
  |---|---|---|---|---|
  | 1 | `error` not null | `!` error | "error" | "! Query failed" |
  | 2 | `excluded === true` | `—` muted | "excluded" | "— Excluded" |
  | 3 | `scores.hit[k] === true` | `✓` success | "rank r" (`firstHitRank`; "hit" when null) | "✓ Hit at rank r" |
  | 4 | `scores.hit[k] === false` | `✕` error | "miss" | "✕ Miss at k = 5 (first hit at rank 7)", or "✕ No hit in top N" when `firstHitRank` is null (N = largest key of `scores.hit`) |
  | 5 | anything else (no scores, or k not in `scores.hit`) | `—` muted | "not scored" | "— Not scored" |

  Icon always comes with the word (status never by color alone).
- **A4: k selector** (D2). Options = the union of numeric keys of `scores.hit` over the payload's questions, ascending (no client copy of analytics' `KS`). Native `<select>` with visible label "hit @", `--size-control` high. When no question has scores (stale scores, or `INCOMPLETE` with nothing scored) the selector is not rendered and rows show their non-hit outcome. The drawer's "Within k" split uses the same k.
- **A5: Questions section in S2** (design §4.1, §4.4).
  - Rendered only when the shown run is `COMPLETE` (any `metrics_status`) or `INCOMPLETE`. Not for `QUEUED`, active or `FAILED` runs, and no request is made then. When a polled run turns `COMPLETE`, the section appears and fetches once.
  - Heading `<h3>` "Questions (25)" (count = `questions.length`), k selector right-aligned.
  - `golden_available === false`: visible note above the list "Golden set v1 isn't on disk, so question text is hidden. Scores are still shown." (version = the shown run's `goldenVersion` through `shortId`; "Golden set isn't on disk…" when null). Row text shows "—".
  - Row (`--size-row`): outcome icon, id (mono caption), question text (one line, ellipsis, `dir="auto"`), right-side word. Order as the API returns. Listbox `aria-label="Questions"`, one tab stop, `aria-activedescendant`, Up/Down/Home/End, Enter/Space/click opens the drawer. The open question's row gets the amber bar (`--bar-selected`) and `aria-selected="true"`.
  - Accessible name, comma-joined: id, question text (skipped when null), outcome ("hit at rank 1", "miss at k 5", "excluded", "query failed", "not scored").
  - States:

    | Condition | Section |
    |---|---|
    | Loading, no data | heading "Questions" (no count) + 3 skeleton rows |
    | Error | `InlineError` "Couldn't load questions for run #7." + secondary "Try again" (any error kind; the card's `RefreshStatus` already covers analytics down) |
    | Empty list | muted "This run has no questions." *(not in the design; should not happen)* |
- **A6: Drawer shell** (design §5).
  - Positioned over the right panel only (the right panel gets `position: relative`), full panel height, width `--size-drawer`, `--color-surface`, 1px left border `--color-border`, `--shadow-float`, its own scroll. `role="complementary"`, `aria-labelledby` the heading. Not modal: no backdrop, no focus trap; the recipes panel and the visible part of S2 stay usable.
  - Heading "q-0003 · run #7" (`tabIndex=-1`). On open, and on Previous / Next, focus moves to the heading.
  - Header buttons, icon-only ghost: Previous question, Next question, Close (`aria-label`s as named). Previous / Next walk the source list (`questionIds`), update `q` by replaceState, move the source row's amber bar and scroll it into view. Disabled at the ends.
  - `Esc` closes when focus is inside the drawer or the questions listbox. Close and `Esc` remove `q` and return focus to the source: S2 focuses the questions listbox with that row active. The drawer takes an `onClose(questionId)` callback so #7 can return focus to its flip row.
  - Motion: slide in by `--motion-offset` plus fade, `--duration-base`, `--ease-out` (zero under reduced motion).
- **A7: Drawer content** (design §5).
  - Outcome line from A3, with icon. Question text `--text-body-strong`, `dir="auto"`. Meta line caption muted: "single_fact · 182 ms" (`type`, `latencyMs`; nulls dropped, line hidden when both null).
  - **Evidence coverage:** "@1 0.80  @3 0.80  @5 1.00  @10 1.00" (mono, 2 decimals, keys of `scores.coverage` ascending). Hidden when `scores` is null.
  - **Chunks:** contexts by `rank` ascending; rank ≤ k under "Within k = 5", the rest under "Beyond k = 5" (muted); a null rank goes last in Beyond. An empty group's heading is not shown.
  - **Notes per state:**

    | State | Note |
    |---|---|
    | Query errored | `error` text in `--color-error`, then "This query failed, so nothing was retrieved." No chunks, no coverage |
    | Excluded | "Unanswerable question: excluded from Recall, MRR and coverage. Shown for inspection only." Chunks shown (no spans: the API sends `matched_spans: null`) |
    | Not scored | no coverage row; chunks shown |
    | Golden not on disk | heading id only; "Question text unavailable (golden set v1 not on disk)."; spans shown if returned |
    | No error and `contexts` empty or null | muted "No chunks were returned." *(not in the design)* |

  - **Loading / error** (fetch-on-demand path, D1): heading "q-0003 · run #8", skeleton (3 lines + 2 chunk cards); on error `InlineError` "Couldn't load questions for run #8." + "Try again" (calls `refresh`).
  - **Unknown question:** if the loaded payload has no question with that id, the drawer closes and `q` is removed (design §2.2: unknown values fall back silently).
- **A8: Chunk card and spans** (design §5).
  - `splitSpans` sorts spans, clamps them to `[0, text.length]`, drops empty or reversed ranges and merges overlaps, then returns alternating plain and matched segments. Null or empty spans give one plain segment.
  - Matched segments render as `<mark>`: `--color-text`, `text-decoration: underline`, thickness `--underline-match`, color `--color-success`, no background. The first `<mark>` per chunk starts with a visually hidden "matched evidence: ". Plain text is `--color-text-secondary`; Beyond-k chunks use `--color-text-muted` for plain text.
  - Header: rank (mono), document title (`dir="auto"`), score (mono muted, 4 decimals; "—" when null). Titles longer than `TITLE_MAX_CHARS` (48) are middle-truncated in code (first and last parts with "…"); then a caption line under it shows the full title and `shortId(docHash)`. A null title shows `shortId(docHash)` in mono instead; both null shows "Untitled document".
  - Text clamps to 6 lines (`line-clamp`). "Show more" / "Show less" text button with `aria-expanded`, rendered only when the text overflows the clamp (measured after layout; tests stub the element sizes). Expanded state is kept per chunk while the same question is open.
- **A9: `q` param and selection** (design §2.2).
  - `q` belongs to the S2 shown run. Opening a row writes `q` by replaceState; Close, `Esc`, a recipe switch, a shown-run change (history click, D3 follow to a newer run, trigger, cancel) and an unknown id remove it.
  - While the questions payload is loading, `q` is kept, so a deep link survives a slow load. If the shown run turns out not to be `COMPLETE` / `INCOMPLETE`, `q` is removed.
  - The URL is written only while the Evaluation tab is selected (same rule as #4 A5). On the Ask tab the drawer stays mounted and hidden with the tab panel.
- **A10: Tab order** (design §9): … Run details, k select, questions listbox, history listbox; then the drawer (heading, Previous, Next, Close, Show more buttons) after the right panel's content in DOM order.

## Requirements

### Must have

- Questions section in S2 per A4, A5, with outcomes per A3 and the golden-not-on-disk note.
- `QuestionDrawer` per A6, A7 with every state in design §5, prev/next, Esc and focus return.
- `ChunkCard` with `<mark>` spans per A8.
- `useRunQuestions` cache per A2, including the fetch-on-demand path with loading and error (D1).
- `q` deep links per A9; k per D2.
- Tokens `--size-drawer` and `--underline-match` added to `tokens.css` and `tokens.md`.
- `npm run build` and `npm test` stay green. Tokens only: no new colors, fonts, radii or shadows, and no px except ±1px.

### Nice to have

- None.

### Out of scope

- S4, the Compare runs button, the flip list and the `compare` param (#7). #7 wires flip rows to `QuestionDrawer` and supplies `questionIds`.
- `k` in the URL (D2).
- Sorting, filtering or searching questions (design: API order, no filter in v1).
- Showing golden evidence text, or questions for `FAILED` runs.
- Any server change. All fields are in place since #2.
- Playwright (#8).

## Data Model

None. No server or storage change.

## API Changes

None. `getQuestions(id)` exists in `api/eval.ts` (#3); `fromQuestions` already maps `title`, `matched_spans`, `excluded` and `golden_available`.

| Call | Use | Responses handled |
|---|---|---|
| `GET /eval/runs/<id>/questions` | Questions list and drawer | 200; 404; 503/504; other errors as `InlineError` |

```json
{
  "run_id": 7, "scorer_version": "s1-m1-tau0.8", "metrics_status": "current", "golden_available": true,
  "questions": [
    {
      "id": "q-0003", "question": "What is the default termination grace period for a pod?",
      "type": "single_fact", "latency_ms": 182, "error": null, "excluded": false,
      "contexts": [
        {"rank": 1, "text": "…the kubelet sends SIGTERM, then waits for the terminationGracePeriodSeconds, 30 seconds by default…",
         "doc_hash": "9c1e…", "score": 0.7134, "title": "kubernetes-pods.md", "matched_spans": [[34, 98]]}
      ],
      "scores": {"hit": {"1": true, "3": true, "5": true, "10": true},
                 "coverage": {"1": 0.8, "3": 0.8, "5": 1.0, "10": 1.0}, "rr": 1.0, "first_hit_rank": 1}
    }
  ]
}
```

## UI Changes

**Files to change:** `RecipeDetail.tsx` + CSS module, `EvalView.tsx`, `useRunSelection.ts`, `useRecipeSelection.ts`, `Button.tsx` + CSS module, `icons.tsx`, `styles/tokens.css`, `.planning/design/system/tokens.md`, plus the new files in A1. `components.md` already lists QuestionRow, QuestionDrawer and ChunkCard (design pass).

**TypeScript types:** no change to `evalTypes.ts`. New `Outcome`, `QuestionRowModel`, `DrawerModel`, `Segment` in `questionModel.ts` / `spans.ts`.

**Right panel with the drawer open (1280px):**

```
+- recipe-a ------------------------------ +- q-0011 · run #7 ---------- [◂] [▸] [✕] -+
|  Fingerprint c988179f                    |  ✕ Miss at k = 5 (first hit at rank 7)     |
|  ┌ Run #7 · Complete ───────────────     |  Which flag disables the borrow checker…   |
|  │  …                                    |  single_fact · 211 ms                      |
|  └───────────────────────────────────    |  Evidence coverage                         |
|  Questions (25)                          |  @1 0.00  @3 0.00  @5 0.00  @10 0.60       |
|  ✓  q-0003  What is the default termi…   |  Within k = 5                              |
|▌ ✕  q-0011  Which flag disables the b…   |  ┌ 1  rust-book-ch04.md          0.6012 ┐  |
|  —  q-0019  What is the boiling point…   |  │ …ownership rules are checked at…    │  |
|  History                                 |  Beyond k = 5                              |
|  #7  ✓ Complete  2 h ago  R@5 0.857 …    |  ┌ 7  rust-reference-unsafe.md   0.5120 ┐  |
|                                          |  │ …there is no flag that turns off    │  |
|                                          |  │ the borrow checker; unsafe…  (marked)│  |
+------------------------------------------+---------------------------------------------+
```

**Behaviour:**
- Run reaches `COMPLETE` → Questions section loads → rows show outcomes at k = 5.
- Change "hit @" → rows and an open drawer's outcome and Within/Beyond split update.
- Click a row → drawer opens, focus on its heading, row gets the amber bar, `q` written.
- Previous / Next → next question, `q` updated, row bar moves.
- `Esc` / Close → drawer closes, focus back on the questions list at that row, `q` removed.
- Click another history row → drawer closes; that run's questions load (or come from the cache).

## Edge Cases

1. **Run `COMPLETE` with stale scores.** Every row "not scored" (`excluded` and `scores` are null), no k selector; when analytics rescores and the shown run's `metrics_status` becomes `current`, the payload is refetched (A2).
2. **`INCOMPLETE` run.** Errored rows show "error"; the rest "not scored" (no scores written); the drawer for an errored row shows the error text.
3. **`FAILED` or active run.** No Questions section, no request; a `q` in the URL is removed.
4. **Golden set not on disk.** Note above the list, rows show "—" for text, drawer heading shows the id only with the note; outcomes and spans still render.
5. **Run with k < 5** (scored ks 1, 3). Default k is 3 (largest scored, D2); Beyond-k split at 3.
6. **k carried across runs.** k = 10 chosen on run 7; run 5 scored only up to 5 → k falls back to 5; back on run 7, k is 5 (the fallback replaced it).
7. **Deep link `q` to an unknown id**, or to a run of another recipe (A2 of #5 already drops the run pin). Drawer closes silently, `q` removed.
8. **Overlapping or out-of-range spans** from the server. Merged and clamped; never throws; text is never duplicated or lost.
9. **Very long chunk or title.** Text clamps to 6 lines with "Show more"; title middle-truncates with the full title and short hash on a caption line.
10. **Null `title` and `doc_hash`.** "Untitled document".
11. **Questions request fails** (503 mid-session, 500). `InlineError` with "Try again"; the run card is unaffected. The drawer's fetch-on-demand path shows its own error.
12. **Same run opened from S2 and (later) S4.** One request; the second consumer reads the cache.
13. **Shown run follows a newer run (D3 of #5) while the drawer is open.** Drawer closes, `q` removed, the new run's section shows only when it is terminal.
14. **Tab switch with the drawer open.** Drawer stays mounted, hidden with the Evaluation panel; back on the tab it is still open on the same question.
15. **Right-to-left or mixed text** in questions or chunks. `dir="auto"` on question text, row text and titles.
16. **Excluded question that also has an error.** Shown as error (A3 order: error first).

## Testing Criteria

Vitest + Testing Library, with the existing `fakeFetch`, `json` helper, fake timers and the `ToastProvider` / `LiveRegionProvider` wrappers. This list needs **owner approval before test code is written** (PRD section 0.4).

### Outcome and row model (Q, `components/eval/questionModel.test.ts`)

- **Q1.** `outcome` for each A3 row: error, excluded, hit with rank, hit with null rank ("hit"), miss, k not in `scores.hit`, no scores; error beats excluded.
- **Q2.** `scoredKs` returns the ascending union of `scores.hit` keys; empty when no question has scores.
- **Q3.** `defaultK`: keeps the previous k when present; else 5; else the largest; null for an empty list.
- **Q4.** `toQuestionRow`: icon, word, text ("—" when golden not available or text null), accessible name per A5.

### Drawer model (D, same file)

- **D1.** Header text for hit, miss with first-hit rank, miss with no hit ("No hit in top 10"), error, excluded, not scored.
- **D2.** Meta line with both, one and no values; coverage cells with 2 decimals, ascending; hidden when `scores` is null.
- **D3.** Chunk groups split at k, sorted by rank, null rank last in Beyond, empty group omitted; changing k moves chunks between groups.
- **D4.** Notes per A7 state table, including "No chunks were returned." and the golden-not-on-disk note with `shortId` version and with null version.

### Spans (M, `components/eval/spans.test.ts`)

- **M1.** No spans / null → one plain segment equal to the text.
- **M2.** One span in the middle, at the start, at the end.
- **M3.** Unsorted, overlapping and adjacent spans merge; out-of-range ends clamp; empty and reversed ranges drop; concatenated segments always equal the input text.

### Cache (C, `hooks/useRunQuestions.test.tsx`)

- **C1.** First use fetches once; a second consumer of the same run id makes no request (cached and in-flight dedupe).
- **C2.** Not fetched while `enabled` is false or `active` is false; fetched once when both become true.
- **C3.** Error is returned and not cached; `refresh()` refetches and succeeds.
- **C4.** A different `metricsStatus` from the caller than the cached payload's triggers one refetch; the same value does not.
- **C5.** Switching run id never returns the previous run's data.

### UI pieces (U, `components/eval/*.test.tsx`, `components/ui/ui.test.tsx`)

- **U1.** `ChunkCard` renders rank, title, score (4 decimals); `<mark>` per matched segment with the hidden "matched evidence:" prefix on the first only; null title shows short hash; both null shows "Untitled document"; long title middle-truncates with the caption line.
- **U2.** `ChunkCard` "Show more" appears only when the stubbed sizes overflow, toggles `aria-expanded`.
- **U3.** `QuestionList` listbox: one tab stop, arrow/Home/End move `aria-activedescendant`, Enter/Space/click call `onOpen`, open row has `aria-selected="true"`.
- **U4.** Icon-only ghost `Button` requires and exposes `aria-label`; existing variants unchanged.

### S2 section and URL (L, `components/eval/RecipeDetail.test.tsx`)

- **L1.** `COMPLETE` current run: section fetches `/eval/runs/7/questions` once, shows "Questions (25)", rows at k = 5, selector options from scored ks.
- **L2.** Active and `FAILED` runs: no section and no questions request. A polled run turning `COMPLETE` shows the section and fetches once.
- **L3.** Stale run: rows "not scored", no selector. `INCOMPLETE` run: errored rows "error", others "not scored".
- **L4.** `golden_available: false`: note text with short version, rows show "—".
- **L5.** Changing k updates outcomes; switching to a run without that k falls back per D2.
- **L6.** Loading skeleton; error shows "Couldn't load questions for run #7." and "Try again" refetches.
- **L7.** Clicking a history row, a recipe switch and a D3 follow to a newer run remove `q` and close the drawer.

### Drawer (W, `components/eval/QuestionDrawer.test.tsx` and `RecipeDetail.test.tsx`)

- **W1.** Clicking a row opens the drawer: `role="complementary"` named "q-0003 · run #7", focus on the heading, row has the amber bar, `q=q-0003` written by replace.
- **W2.** Each A7 state renders its header and note: hit, miss beyond k with spans in the Beyond group, error, excluded, not scored, golden not on disk.
- **W3.** Previous / Next move through the source list, update `q`, disabled at the ends.
- **W4.** `Esc` inside the drawer and the Close button close it, remove `q` and return focus to the questions listbox with that row active.
- **W5.** Deep link `?run=7&q=q-0003`: drawer opens once questions load; `q` kept while loading; an unknown `q` is removed and no drawer shows.
- **W6.** Fetch-on-demand (D1): rendering `QuestionDrawer` for an uncached run shows the skeleton, then content; a 500 shows "Couldn't load questions for run #8." and "Try again" recovers.
- **W7.** Changing k with the drawer open updates its outcome line and Within/Beyond split.
- **W8.** No URL write while the Ask tab is selected; the drawer is still open after switching back.

### Regression (G)

- **G1.** All existing web tests pass, including #5's S1–S10 and X1–X5 with the Questions section present.
- **G2.** `npm run build` passes; `styles.test.ts` token checks pass with the two new tokens.

## Dependencies

- #2 eval-ui-api (merged: `matched_spans`, `title`, `excluded`, `golden_available`, sanitised text).
- #3 eval-ui-shell (merged: `getQuestions`, `EvalError`, `urlState`).
- #5 eval-ui-run-control (merged b03e2dc: `RecipeDetail`, shown run and pin, `useListboxNav`, `lib/shortId.ts`).
- Existing `Button`, `Skeleton`, `InlineError`, icons, `useListboxNav`.
- No new npm packages. No server change.
- Branch `feature/eval-ui-questions` from `rag_eval`, merged back into `rag_eval`.
