# Screen Design: rag-eval-ui (Evaluation tab, S1–S4)

**Date**: 2026-12-30
**Status**: approved
**Designer**: Claude (main agent)
**Critic**: design-critic agent
**Verdict**: PASSED (round 1 NEEDS CHANGES 3H/8M/5L; round 2 NEEDS CHANGES 3M/4L, critic stated ACCEPT once fixed; all fixed 2026-12-30, see section 12)
**AI Assets**: no (not configured; the design needs no images)
**Epic**: `rag-eval-ui` feature 0, PRD rev 3.1 slice 1d (sections 9, 10, 11)
**Inputs**: `.planning/design/system/tokens.md`, `.planning/design/system/components.md`, `.planning/design-config.md`, `.planning/design/screens/web-ui.md` (Ask view), analytics API (`services/analytics/src/analytics/api/app.py`, `views.py`, `service.py`, `compare.py`)

Every value below is a token from `tokens.md`. No new colors, fonts, radii or shadows. Copy is final unless marked *(draft)*.

Owner choices (2026-12-30): **two-panel layout** (recipes left, detail right, S3 as a drawer); **Compare button with two run pickers**, any two `COMPLETE` runs.

**Terms.** Recall@k in this project is the share of answerable questions with at least one evidence hit in the top k (`score.summarize`: mean of `hit@k`). So Recall@5 is the Hit@5 rate, and the McNemar test (on Hit@5 flips) tests the same quantity. The UI labels it "Recall@5" everywhere and the McNemar card says "Recall@5 (Hit@5)".

---

## 1. Screen inventory

| # | Area | States | Priority |
|---|---|---|---|
| 1 | Header with tabs (Ask / Evaluation) | Ask selected, Evaluation selected | must |
| 2 | S1 Recipes panel | loading, empty, populated, unreachable recipe, offline with results, never run, queued, running, stale golden version, analytics down (`503`), refresh error with stale data | must |
| 3 | S2 Recipe detail | nothing selected, no runs yet, `QUEUED` + position + cancel, `PREPARING` n/N, `COLLECTING`, `SCORING`, `COMPLETE`, `INCOMPLETE`, `FAILED` + reason, scores stale, trigger busy, trigger error, cancel race, recipe unreachable | must |
| 4 | S3 Question drawer | loading (opened from S4), load error, hit, miss within k, query error, `unanswerable` excluded, not scored, golden set not on disk, long chunk text | must |
| 5 | S4 Compare | picker, fewer than 2 `COMPLETE` runs, loading, result, no flips, McNemar absent (k < 5), refusal (`409`), run gone (`404`), error | must |

Viewport: laptop only, `--size-app-min` 1280px, reference 1440px (PRD B12; tokens "Layout"). Mobile and tablet are deliberately not designed, same as the Ask view.

There is no "cancelled" run state: cancel deletes the queued row (PRD rev 3.1 change 11), so a cancelled run disappears from history.

---

## 2. Header, tabs and page layout (1440px reference)

```
+------------------------------------------------------------------------------------------+
| Pucho                  [ Ask ]  [ Evaluation ]          ⓘ Demo build · use public docs only |  header 64px
| Ask questions across your uploaded files…                                                 |
+------------------------------------------------------------------------------------------+
| +- Recipes ----------------------+   +- recipe-a ------------------------------------+   |
| | [ Compare runs ]               |   |  (S2 detail, or S4 compare)                    |   |
| |--------------------------------|   |                                                 |   |
| |▌recipe-a          ● Reachable  |   |                                                 |   |
| |  c988179f · run #7 · 2 h ago   |   |                                                 |   |
| |  R@5 0.857   MRR 0.617         |   |                                                 |   |
| |--------------------------------|   |                                                 |   |
| | recipe-b          ● Reachable  |   |                                                 |   |
| |  5e1d02aa · run #8   ◌ Running |   |                                                 |   |
| |  R@5 0.857   MRR 0.466         |   |                                                 |   |
| +--------------------------------+   +-------------------------------------------------+   |
+------------------------------------------------------------------------------------------+
```

### 2.1 Header (final, identical on both tabs)

- Left block as today: "Pucho" `--text-h1`, subtitle below in `--text-sm` `--color-text-secondary`. Right side as today: the data note (info icon + `--text-caption` `--color-text-muted`), visible on both tabs (PRD 5.4).
- **Tabs** sit between the two, left-aligned `--space-8` after the title block, vertically centered in the 64px header. `role="tablist"` with `aria-label="Views"`; two `role="tab"` buttons with `aria-controls` pointing at their `role="tabpanel"`. Label `--text-body-strong`, min height `--size-control`, horizontal padding `--space-3`.
- Selected tab: `--color-text`, 2px `--color-text` bottom border, `aria-selected="true"`. Unselected: `--color-text-secondary`, hover `--color-text`. Not amber: the underline is navigation, and amber stays reserved for selected items and citations.
- Keyboard: one tab stop for the tablist; Left/Right move and activate (automatic activation), Home/End jump.
- The subtitle copy stays as today on both tabs. At 1280px the subtitle may ellipsize (full text in `title`; it is decorative, repeated nowhere else).

The Ask tab's **content** (both panels, all states in `web-ui.md`) is unchanged; only the header gains the tabs. Switching tabs keeps both tabs mounted while the page is open, so an in-flight answer keeps streaming and Evaluation polling pauses (see 3, 4).

### 2.2 Evaluation layout and URL

- `TwoPanelLayout` reused: left panel "Recipes" at `--size-docs-panel` 360px; right panel fills the rest and shows S2 (a recipe is selected), S4 (compare mode) or "nothing selected".
- **URL:** `?tab=eval`, `&recipe=<name>`, `&run=<id>` (run shown in S2), `&q=<question id>` (S3 open), `&compare=<a>,<b>` (S4). Read on load; written with `history.replaceState` except tab changes and opening S4, which push. Unknown values fall back to the parent state silently.
- **First selection:** entering the tab with no `recipe` in the URL selects the first configured recipe once the list loads.

---

## 3. S1 Recipes panel

Data: `GET /eval/recipes`. After #2 each entry carries the latest `COMPLETE` run's headline metrics and identity, a `stale` flag, and `active_run` (§9). Polled every 10 s while the Evaluation tab is visible; paused on `document.hidden` or on the Ask tab; one immediate refetch when the user triggers or cancels a run.

### 3.1 Recipe list and row

- The list is a **single-select listbox**, the same keyboard pattern as the documents list (`web-ui.md` 3.2): `role="listbox"`, rows `role="option"` with `aria-selected`; one tab stop with roving focus (`aria-activedescendant`); Up/Down move, Home/End jump, Enter or Space selects. Each option's accessible name includes status: "recipe-a, reachable, running: preparing, latest run 7, Recall@5 0.857, MRR 0.617".

```
|▌recipe-a                         ● Reachable |   row min 64px
|  c988179f · run #7 · 2 h ago                 |   --text-caption mono, --color-text-muted
|  R@5 0.857   MRR 0.617                       |   --text-caption mono, --color-text-secondary
```

- Line 1: recipe name (`--text-body-strong`, `dir="auto"`) and the reachability badge on the right.
- Line 2: short fingerprint (8 chars), latest `COMPLETE` run id, relative time; the activity badge (Queued / Running), when present, sits right-aligned on this line and replaces the relative time.
- Truncation: the name and line 2 text truncate with an ellipsis (full text in the accessible name); badges never truncate and always show their full label.
- Line 3: Recall@5 and MRR of that run, 3 decimals. **These two are the headline numbers** in S1 and S2 (larger in the grid, 4.1). S4 lists every metric with equal weight, since the deltas table is read row by row.
- Selected row: `--bar-selected` amber left bar + `--color-surface-raised` background.

### 3.2 Row states

| State | Badges | Lines 2–3 | Notes |
|---|---|---|---|
| Reachable, has results | `● Reachable` success | as above | |
| Reachable, never run | `● Reachable` success | `c988179f · No completed runs` | Line 3 hidden |
| Unreachable, configured | `✕ Unreachable` error | fingerprint `—` if the probe returned none; results lines as usual if any | The probe error is shown as visible text in S2 (4.1), not only in a tooltip |
| Offline with results (run history only, S20) | `○ Not configured` neutral (1px `--color-border-control` outline, `--color-text-muted` text, no tint) | that run's fingerprint · run #n | Rows under a divider "Not configured" (`--text-caption`, muted). Selectable; S2 is read-only (no Run button) |
| Queued | `◷ Queued #2` info on line 2 (from `active_run`) | relative time replaced by the badge | |
| Running | `◌ Running` info, spinner icon, on line 2 (from `active_run`) | relative time replaced by the badge | Status word in the accessible name ("running: collecting") |
| Latest run on an old golden version (`golden_version != current_golden_version`) | `Golden v1 · old` info badge on line 3 after the metrics | metrics kept | Explanation is visible text in S2's run card (4.2) |

Badges always carry an icon and a text label. No amber in any badge.

### 3.3 Panel states

| State | What shows |
|---|---|
| Loading (first fetch) | 2 skeleton rows (existing `Skeleton`, 64px) |
| Empty | `--space-12` padding, `--text-body` "No recipes configured." + `--text-sm` muted "Add a recipe under `[recipes]` in the analytics config and restart analytics." |
| Analytics down (`503`) on first load | **Left panel** shows the error card: error icon + "Evaluation service unavailable" (`--text-body-strong`) + `--text-sm` "Center can't reach analytics. The Ask tab still works." + secondary button "Try again". **Right panel** shows the nothing-selected state. Polling continues every 10 s and recovers on its own. |
| `503` or network error after a good load | All loaded data stays (S1, S2, S4, S3). Each panel shows a muted line under its title: spinner + "Can't refresh · evaluation service unavailable" (`503`) or "Can't refresh · retrying" (other). Actions that need the server (Run, Cancel, changing a compare picker, opening a question from S4) show an error toast with the same text and leave the UI as it was. |

### 3.4 Compare runs button

Secondary button at the top of the panel, full content width. Opens S4 in the right panel; the recipe selection is cleared visually (no amber bar) and restored when S4 closes. Disabled with helper text "No completed runs yet" (`aria-describedby`) when no recipe has a latest `COMPLETE` run. One recipe with two `COMPLETE` runs is a valid compare, so the exact "fewer than 2 runs" check lives in S4 (6.2).

---

## 4. S2 Recipe detail (right panel)

Data: `GET /eval/runs?recipe=<name>` (history; after #2 each `COMPLETE` item carries headline metrics, §9) and `GET /eval/runs/<id>` (shown run; defaults to the newest). Poll `GET /eval/runs/<id>` every 2 s while it is `QUEUED`, `PREPARING`, `COLLECTING` or `SCORING`; stop on a terminal state or when another run is shown; pause while `document.hidden` or the Ask tab is selected, and refetch once on return. History refetches once when the polled run turns terminal.

### 4.1 Layout

```
+- recipe-a ----------------------------------------------------- [ Run evaluation ] -+
|  Fingerprint c988179f                                                               |
|                                                                                     |
|  ┌ Run #7 · Complete ──────────────────────────────────────────────────────────┐   |
|  │  1 Queued ─ 2 Preparing ─ 3 Collecting ─ 4 Scoring ─ ✓ Complete             │   |  stepper <ol>
|  │                                                                              │   |
|  │   Recall@5     MRR      │  Recall@1  Recall@3  Recall@10  Coverage@5         │   |
|  │   0.857        0.617    │  0.524     0.762     0.905      0.701              │   |
|  │   (22px)       (22px)   │  (16px)                                            │   |
|  │                                                                              │   |
|  │   21 scored · 4 excluded (unanswerable) · 0 errored                          │   |
|  │   Latency p50 182 ms · p95 340 ms · Index 255.6 s                            │   |
|  │   Golden v1 · corpus 3f9a01c2 · k 10 · analytics 2370d97      Run details ▸  │   |
|  └──────────────────────────────────────────────────────────────────────────────┘   |
|                                                                                     |
|  Questions (25)                                                          hit @ 5 ▾ |
|  ✓  q-0003  What is the default termination grace period for a pod?        rank 1  |
|  ✕  q-0011  Which flag disables the borrow checker…                          miss  |
|  —  q-0019  What is the boiling point of iron?                           excluded  |
|                                                                                     |
|  History                                                                            |
|  #7  ✓ Complete    2 h ago    R@5 0.857  MRR 0.617                         shown   |
|  #5  ✕ Failed      1 d ago    corpus not indexed: 1 FAILED (CORRUPT_FILE)           |
|  #3  ✓ Complete    3 d ago    R@5 0.857  MRR 0.617                                 |
+-------------------------------------------------------------------------------------+
```

- **Title row:** recipe name `--text-h2`; "Run evaluation" is the panel's one **primary** button, right-aligned. Under it, `--text-sm` `--color-text-secondary` "Fingerprint c988179f". **The endpoint is not shown** (it is an internal host:port; this UI is used in client demos).
- **Unreachable recipe:** a visible `--text-sm` line under the fingerprint in `--color-error` with error icon: "Unreachable: <probe_error>". The API returns `probe_error` with any host:port already replaced by the recipe name (4.6).
- **Run card:** `--color-surface-raised`, `--radius-card`, `--space-4` padding. Heading "Run #7 · Complete" (`--text-body-strong`).
- **Stepper:** an `<ol>` of five steps, `--text-caption`. Done steps: `--color-text-secondary` with a check icon. Current step: `--color-info`, spinner icon, `aria-current="step"`. The fifth step shows the outcome with icon + text. A `--text-sm` muted detail line sits under the stepper (4.2).
- **Metrics grid:** two groups split by a 1px `--color-border` divider. Headline group: Recall@5 and MRR, value `--text-metric` (IBM Plex Mono 500, 22px) `--color-text`. Second group: the other scored ks of Recall and Coverage@5, Plex Mono 500 at `--text-h2` size (16px). Labels `--text-caption` `--color-text-muted`. Only ks the run scored are shown (`run_ks(k)`).
- **Counts line** and **operational line:** `--text-sm` `--color-text-secondary`, numbers mono. "Index —" when `time_to_index_s` is null, followed by visible muted text "(already indexed)".
- **Identity line:** `--text-caption` mono muted, short values. **Run details ▸** is a ghost disclosure button (`aria-expanded`) that reveals, in the card: full fingerprint, full corpus hash, full analytics sha, scorer version, created / started / indexed / finished times in absolute UTC. Full values are therefore visible text, not tooltips.
- **History:** compact rows (`--size-row` 44px), a single-select listbox like 3.1. Status badge, relative time, headline metrics (`COMPLETE`) or the `failure_reason` truncated to one line (`INCOMPLETE`, `FAILED`). The shown run's row has `--color-surface-raised` and the muted word "shown"; **no amber bar** here, so at most two amber bars show at once (recipe row, open question).

### 4.2 Run states (run card)

| Status | Stepper | Detail line | Metrics |
|---|---|---|---|
| `QUEUED` | step 1 current (clock icon) | "Queued, position 2." + ghost button **Cancel**. | Hidden |
| `PREPARING`, no progress yet | step 2 current | "Uploading the eval corpus and waiting for the index…" | Hidden |
| `PREPARING` with progress | step 2 current | "Indexing 9 of 14 documents" + a 4px progress bar (`--color-info` on `--color-border`, `role="progressbar"`) | Hidden |
| `COLLECTING` | step 3 current | "Asking the golden questions…" (spinner only; no per-question count in the API) | Hidden |
| `SCORING` | step 4 current | "Scoring retrieved chunks…" | Hidden |
| `COMPLETE`, scores current | steps 1–4 done, `✓ Complete` success | Finished time, relative; absolute in Run details | Shown |
| `COMPLETE`, scores stale (`metrics_status = "stale"`) | `✓ Complete` | Info note with icon: "Scored with an older scorer version. Metrics are hidden until this run is scored again." | Hidden |
| `COMPLETE` on an old golden version (`stale` in S1) | `✓ Complete` | Info note with icon, visible: "This run used golden set v1; the current set is v2. Run again to compare it with new runs." ("v2" = `current_golden_version` from `/recipes`; "old" means `run.golden_version != current_golden_version`, derived client-side for any run.) | Shown |
| `INCOMPLETE` | steps 1–4 muted, `◐ Incomplete` error | `failure_reason` (e.g. "3/25 queries errored") + muted "Incomplete runs are not scored and can't be compared." | Hidden |
| `FAILED` | **outcome only**: steps 1–4 muted (no checks), `✕ Failed` error | `failure_reason` in `--color-error` with icon | Hidden |

`FAILED` does not claim which step failed: the API has no failed-step field, and its timestamps cannot tell `COLLECTING` from `SCORING`. The `failure_reason` says what happened.

Status changes of the polled run are announced once through the existing polite `LiveRegion` ("Run 7 is collecting", "Run 7 completed: Recall@5 0.857").

### 4.3 Run evaluation button

| Condition | Button | Notes |
|---|---|---|
| Configured recipe, no queued or active run for it | enabled "Run evaluation" | Reachability is not checked client-side: analytics fails an unreachable recipe fast ("recipe unreachable"), and the user sees the real reason |
| Request in flight | busy (spinner, label kept), disabled | |
| This recipe has a `QUEUED` or active run | disabled; helper under it (`aria-describedby`): "Run #9 is in progress" / "Run #9 is queued" | PRD §9: disabled only in this case |
| Another recipe's run is active | enabled | The response is `QUEUED`; the card shows the new run with "Queued, position N" |
| Recipe not configured (offline row) | not rendered | History is read-only |
| `POST` error | re-enabled; error toast (4.6) | |
| `POST` returns an existing queued run (`created: false`) | card shows that run; info toast "Already queued as run #9." | |

**Cancel** (queued only): ghost button; busy while in flight. Success: info toast "Run #9 cancelled.", history refetches, card shows the newest remaining run. `409` (it started meanwhile): toast "Run #9 already started and can't be cancelled." and the card keeps polling.

### 4.4 Questions list

Data: `GET /eval/runs/<id>/questions`, fetched when the shown run is `COMPLETE` (current or stale scores; stale shows every row as "not scored") or `INCOMPLETE` (to show which queries errored). Cached per run id for the page's lifetime (terminal runs don't change).

- Header "Questions (25)" with a k selector on the right (native `<select>`, visible label "hit @", options = the run's ks, default 5).
- The list is a single-select listbox (pattern as 3.1). Row 44px: outcome icon, question id (mono caption), question text (one line, ellipsis, `dir="auto"`), right-side word.
- Outcome at the selected k, always icon **and** word:

| Outcome | Rule | Icon / word |
|---|---|---|
| Hit | `scores.hit[k]` true | `✓` success / "rank r" (`first_hit_rank`) |
| Miss | `scores.hit[k]` false | `✕` error / "miss" |
| Excluded | `excluded` true (§10) | `—` muted / "excluded" |
| Error | `error` not null | `!` error / "error" |
| Not scored | no scores, no error (stale scores, or `INCOMPLETE`) | `—` muted / "not scored" |

- Order: as the API returns (golden file order). No sorting or filtering in v1.
- Enter, Space or click opens S3 (`&q=<id>`). The open question's row gets the amber left bar.
- Golden set not on disk (`golden_available = false`): question text shows `—`, and a visible note above the list: "Golden set v1 isn't on disk, so question text is hidden. Scores are still shown."

### 4.5 Detail panel states

| State | What shows |
|---|---|
| Nothing selected | `--space-12` padding, muted "Select a recipe to see its runs." |
| Selected, no runs yet | Title row + primary button; card replaced by "No runs yet. A run indexes the eval corpus into this recipe, asks every golden question and scores the answers. The first run takes several minutes because it indexes the corpus." |
| Loading | Skeleton card (3 lines) + 3 skeleton history rows |
| Run `404` (bad `run` in URL) | Falls back to the newest run silently |
| Fetch error | InlineError "Couldn't load run #7." + secondary "Try again" |
| Analytics down mid-session | 3.3 row 4: data kept, "Can't refresh" line |

### 4.6 Server text shown verbatim

`failure_reason`, `probe_error`, `POST` `detail` and `/compare` `detail` are shown verbatim (fallback text when absent: "Couldn't start the run. Try again." / "Couldn't compare these runs."). `views.py` D1 notes `failure_reason` can contain an internal host:port. **Owner decision 2026-12-30: sanitise.** #2 replaces the recipe's endpoint host:port with the recipe name in `failure_reason`, `probe_error` and error `detail` before the API returns them, so the UI never shows an internal address. The UI shows the sanitised text verbatim.

---

## 5. S3 Question drawer

Right-side drawer over the right panel only; the recipes panel stays usable. Width **440px**, `--color-surface`, 1px left border `--color-border`, `--shadow-float` (added to the token's usage list). Not modal: no backdrop, no focus trap. On open, focus moves to the drawer heading; `Esc` or the close button closes it and returns focus to the opener row. `role="complementary"`, `aria-labelledby` the heading.

At 1280px the right panel is about 850px wide, so about 410px of S2 stays visible: the outcome icon, id and start of the question text, enough to keep your place. The right-side word is covered; the drawer repeats the outcome in its header.

**Data:** opened from S2, it uses the cached questions payload. Opened from S4, it fetches `GET /eval/runs/<run>/questions` for the hitting run (then cached): skeleton while loading; on error, InlineError "Couldn't load questions for run #8." + "Try again". After #2 each context carries `title` and matched spans.

```
+- q-0003 · run #7 --------------------- [ ◂ ] [ ▸ ] [ ✕ ] -+
|  ✓ Hit at rank 1                                           |  outcome repeated, icon + text
|  What is the default termination grace period for a pod?   |  --text-body-strong
|  single_fact · 182 ms                                      |  caption muted
|                                                            |
|  Evidence coverage                                         |
|  @1 0.80  @3 0.80  @5 1.00  @10 1.00                       |  mono
|                                                            |
|  Within k = 5                                              |
|  ┌ 1  kubernetes-pods.md                        0.7134 ┐   |
|  │ …the kubelet sends SIGTERM, then waits for the      │   |
|  │ terminationGracePeriodSeconds, 30 seconds by default│   |  matched span: underline
|  └─────────────────────────────────────────────────────┘   |
|  Beyond k = 5                                              |
|  ┌ 6  …                                                ┐   |
+------------------------------------------------------------+
```

- **Header:** question id and run, then **Previous / Next** icon buttons (`aria-label` "Previous question" / "Next question"), then Close. Previous/Next walk the list the drawer was opened from: the S2 questions list, or the S4 flip column. They update `&q=` and the amber bar on the source row. Disabled at the ends.
- **Matched spans:** text `--color-text` with a 2px `--color-success` underline; unmatched chunk text is `--color-text-secondary`. No background fill (keeps the computed contrast), not amber (amber means citation in Ask and selection here). Each span is a `<mark>`; the first per chunk has a visually hidden "matched evidence:" prefix.
- **Chunk card:** rank (mono), document title (`dir="auto"`, middle-truncated), score (mono muted, 4 decimals). The full title and short `doc_hash` are shown on a second caption line when the title is truncated. Text clamps to 6 lines with a "Show more" text button (`aria-expanded`). Ranks ≤ selected k under "Within k = 5"; the rest under "Beyond k = 5" in `--color-text-muted`.
- **Coverage row:** per-k `scores.coverage`; first-hit rank in the header line ("No hit in top 10" when null).

| State | What shows |
|---|---|
| Hit | as above |
| Miss within k | Header "✕ Miss at k = 5 (first hit at rank 7)" or "✕ No hit in top 10"; chunks without spans unless beyond k |
| Query errored | Header "! Query failed"; `error` text in `--color-error`; "This query failed, so nothing was retrieved." |
| `unanswerable` (excluded) | Header "— Excluded"; note "Unanswerable question: excluded from Recall, MRR and coverage. Shown for inspection only." Chunks without spans |
| Not scored | Header "— Not scored"; chunks shown, no coverage row |
| Golden set not on disk | Heading shows the id only; note "Question text unavailable (golden set v1 not on disk)." Spans shown if returned |
| Long chunk | Clamped to 6 lines; "Show more" |
| Title missing in the manifest | Short `doc_hash` (8 chars, mono) instead of the title |
| Loading / load error (from S4) | Skeleton; InlineError + "Try again" |

---

## 6. S4 Compare (right panel)

### 6.1 Layout

```
+- Compare runs -------------------------------------------------------- [ Close ] -+
|  A [ recipe-a · run #7 · 2 h ago        ▾ ]   B [ recipe-b · run #8 · 1 h ago  ▾ ] |
|                                                                                    |
|  Golden v1 · corpus 3f9a01c2 · k 10 · 21 scored questions                          |
|                                                                                    |
|  Metric          A        B        B − A                                           |
|  Recall@1        0.524    0.381    −0.143                                          |
|  Recall@3        0.762    0.714    −0.048                                          |
|  Recall@5        0.857    0.857     0.000                                          |
|  Recall@10       0.905    0.952    +0.048                                          |
|  MRR             0.617    0.466    −0.151                                          |
|  Coverage@5      0.701    0.688    −0.013                                          |
|  Latency p50     182 ms   240 ms   +58 ms                                          |
|  Latency p95     340 ms   411 ms   +71 ms                                          |
|  Time to index   255.6 s  302.4 s  +46.8 s                                         |
|                                                                                    |
|  ┌ Recall@5 (Hit@5) · exact McNemar ──────────────────────────────────────────┐   |
|  │  p = 1.000   n = 21   discordant 4 (A only 2, B only 2)                    │   |
|  │  No significant difference at Recall@5.                                    │   |
|  └────────────────────────────────────────────────────────────────────────────┘   |
|                                                                                    |
|  Flips at k [ 5 ▾ ]                                                                |
|  A only (2)                                   B only (2)                           |
|  q-0004 How do I set a pod's memory…  rank 4  q-0007 How do I pin a…     rank 2    |
|  q-0015 Where is the TLS config…      rank 5  q-0021 Which RFC defines…  rank 3    |
+------------------------------------------------------------------------------------+
```

- **Pickers:** two native `<select>` with visible labels "A" and "B". Options: every `COMPLETE` run (`GET /eval/runs`), grouped by recipe (`<optgroup>`), newest first, text "recipe · run #id · relative time". Runs whose `golden_version` differs from `current_golden_version` (from `/recipes`) are listed last in their group with "(golden v1, old)" appended, since they can't be compared with current runs. Defaults: A = latest `COMPLETE` of the first recipe that has one; B = latest `COMPLETE` of the next recipe that has one, else the second newest `COMPLETE` run of the same recipe. Changing a picker refetches (`&compare=a,b` via `replaceState`).
- **Deltas table:** `<table>`, `<th scope="col">`, `<th scope="row">`; numbers mono, right-aligned; 3 decimals for rates, integer ms, 1 decimal s. The delta always shows its sign (`+`, `−`, `0.000`). **No green/red on deltas:** "better" differs per row (lower latency is better, higher recall is better), and color would mislead. `—` when either side is null, with a footnote line under the table: "— not available: run #8 was already indexed, so it has no time to index."
- **McNemar card:** `--color-surface-raised` card. Line 1 mono. Line 2 plain sentence: p < 0.05 → "A and B differ at Recall@5 (p < 0.05): B hits 6 questions A misses; A hits 0 that B misses."; p ≥ 0.05 → "No significant difference at Recall@5." `n` always next to `p` (PRD §9). No "better/worse" wording.
- **McNemar absent** (`mcnemar = null`): the card shows `mcnemar_absent_reason` verbatim, e.g. "primary k 5 not scored at k = 3".
- **Flips:** k selector over the ks in `flips`; two columns "A only (n)" and "B only (n)", each a single-select listbox; row: question id (mono), question (ellipsis; `—` when null), "rank r" of the hitting side. Enter or click opens S3 for that question on the hitting run (5, data loaded on demand); Previous/Next walk that column.
- **Same fingerprint** (`same_fingerprint = true`): info note under the identity line: "Both runs used the same index fingerprint, so differences come from run-to-run variation."
- **Close** (ghost) returns to S2 of the previously selected recipe, or the nothing-selected state.

### 6.2 States

| State | What shows |
|---|---|
| Fewer than 2 `COMPLETE` runs in total | Pickers hidden; "Comparing needs two completed runs. Run an evaluation on each recipe first." |
| Loading | Pickers enabled; table skeleton (9 rows) |
| Result | as above |
| No flips at the selected k | "No flips at k = 5: both runs hit the same questions." |
| Refused (`409`) | Info card (the request was valid, the runs just aren't comparable): heading "These runs can't be compared", the `detail` text verbatim (e.g. "runs are not comparable: golden_version differs (v1 vs v2); k differs (10 vs 5)"), and one generic hint: "Pick two completed runs scored on the same golden set, corpus and k." |
| Run gone (`404`) | Inline note "Run #8 no longer exists." and that picker resets to its default |
| Same run picked twice | Allowed (#11 A11): all-zero deltas, no flips |
| Error (`500`, network) | InlineError "Couldn't compare runs #7 and #8." + "Try again" |
| Analytics down | 3.3 rows 3–4 |

---

## 7. New and extended components

Add to `components.md` (Evaluation tab section). Existing components keep their specs.

| Component | Props | States / variants | Notes |
|---|---|---|---|
| Tabs | `tabs: {id, label}[]`, `selected`, `onSelect` | selected, unselected, hover, focus | WAI-ARIA tabs, automatic activation; underline `--color-text` |
| RecipeRow | recipe entry, `selected` | reachable, unreachable, not configured, never run, queued, running, stale golden, selected | `role="option"` in a single-select listbox |
| StatusBadge (extended) | `kind` | new: `reachable` (success), `unreachable` (error), `not-configured` (neutral outline), `queued` (info, clock), `running` (info, spinner), `complete` (success), `incomplete` (error, half circle), `failed` (error), `golden-old` (info) | Icon + text always; neutral = 1px `--color-border-control` outline, muted text, no tint |
| RunStepper | `status`, `progress` | per step: done, current, muted; outcome: complete, incomplete, failed (outcome-only) | `<ol>`, `aria-current="step"` |
| ProgressBar | `value`, `max`, `label` | determinate | 4px, `--color-info` on `--color-border`, `role="progressbar"` |
| MetricsGrid | `metrics`, `ks` | headline group (22px), secondary group (16px), hidden | Plex Mono 500, tabular nums |
| RunDetails | run | collapsed, expanded | Ghost disclosure with `aria-expanded` |
| QuestionRow | question entry, `k`, `selected` | hit, miss, excluded, error, not scored, selected | `role="option"`; name includes outcome |
| QuestionDrawer | `runId`, `questionId`, `source list` | loading, error, loaded (5 states), first/last | Not modal; prev/next |
| ChunkCard | context, `spans`, `withinK` | collapsed, expanded, beyond k | `<mark>` spans |
| RunPicker | runs, `value`, `label` | default, disabled, option "(golden vN, old)" | Native `<select>` with `<optgroup>` |
| DeltaTable | compare `metrics` | loaded, skeleton | `<table>`, signed deltas, no color |
| McNemarCard | `mcnemar`, `absent_reason` | significant, not significant, absent | |
| FlipList | `flips[k]`, side | populated, empty | single-select listbox |
| Button (existing) | | uses existing primary, secondary, ghost variants; new icon-only ghost size for drawer prev/next/close with `aria-label` | |

---

## 8. Motion

| Element | Animation | Trigger | Duration | Easing |
|---|---|---|---|---|
| Tab panel | Fade in | Tab change | `--duration-base` | `--ease-out` |
| Stepper current step | Spinner icon turns | Non-terminal status | continuous | linear |
| Step change | Color cross-fade | Status change on poll | `--duration-base` | `--ease-out` |
| Progress bar | Width transition | Progress change | `--duration-base` | `--ease-out` |
| Metrics grid | Fade in | Run reaches `COMPLETE` | `--duration-base` | `--ease-out` |
| S3 drawer | Slide in `--motion-offset` + fade | Open | `--duration-base` | `--ease-out` |
| Skeleton | Pulse to `--skeleton-opacity-min` | Loading | `--duration-skeleton` loop | ease-in-out |
| Toast | Existing toast motion | Trigger, cancel, errors | existing | existing |

**Reduced motion:** tokens zero the durations; spinners keep turning (they carry state); skeleton pulse stops.

---

## 9. Accessibility

- Contrast: all pairs are token pairs computed in `tokens.md` (≥ 4.5:1). Matched spans: `--color-text` (13.56 on raised) with a `--color-success` underline (7.25 on raised, ≥ 3:1 non-text). Beyond-k chunks: `--color-text-muted` (4.70 on raised).
- Keyboard, in visual order: tablist (one stop), Compare runs, recipes listbox (one stop), Run evaluation / Cancel, Run details, k select, questions listbox (one stop), history listbox (one stop); drawer: heading, Previous, Next, Close, Show more buttons. `Esc` closes the drawer and returns focus.
- Roles: `tablist` / `tab` / `tabpanel` with `aria-controls`; listboxes as in `web-ui.md` 3.2 but single-select; stepper `<ol>` with `aria-current="step"`; drawer `role="complementary"`; deltas `<table>` with scoped headers; progress bar with `aria-valuetext` "9 of 14 documents indexed".
- No information only in `title`: probe errors, stale explanations, full hashes and absolute times are visible text (S2, Run details). `title` is kept only as a convenience duplicate.
- Focus ring `--focus-ring` on every focusable element (`:focus-visible`).
- Status never by color alone: badges, stepper outcomes, question outcomes and flips pair an icon with text, and accessible names include the status word.
- Live updates: the polled run's status changes are announced once via the polite `LiveRegion`; S1 refreshes are not announced.
- Sizes: controls ≥ `--size-control` 32px, rows ≥ `--size-row` 44px.

---

## 10. Data the screens need (input for feature #2)

| Screen need | Today | #2 adds |
|---|---|---|
| S1 headline metrics per recipe | `latest_complete_run` = id, `finished_at`, fingerprint | `recall_at`, `mrr` (or full `metrics`), `golden_version`, `corpus_hash`, `k` on `latest_complete_run` |
| Old golden version (S1 badge, S2 note, S4 picker) | not present | top-level `current_golden_version` on `/recipes` (null when the golden set can't be read; then nothing is marked old). "Old" is derived client-side per run; no per-recipe `stale` flag |
| S1 queued / running badge | not on `/recipes` | `active_run`: `{id, status, queue_position}` or null, per recipe |
| S2 history headline metrics | `GET /runs` items have no metrics | for `COMPLETE` items with current scores: `recall_at["5"]` and `mrr` (null otherwise) |
| S2 queue position, progress, identity | present on `GET /runs/{id}` | none |
| S2 collecting count | not present | not needed for v1 |
| S2 / S4 failed step | not present | not needed: `FAILED` is shown outcome-only |
| S3 / S2 excluded without golden set | derived from `type`, null when golden not on disk | per-question `excluded: bool`, computed server-side as `metrics_status == "current"` and `error` null and no score row (scoring writes a row for every answerable item, so only excluded items lack one). Null when scores are not current, and then the row shows "not scored". Needs no golden set and no new stored column |
| S3 document title per chunk | only `doc_hash` | `title` per context, from the corpus manifest |
| S3 matched spans | not present | per context, matched character ranges `[[start, end], …]` in `text` from the 3-gram matcher against the question's evidence |
| S4 refusal reason code | free text `detail` | not needed: `detail` shown verbatim with one generic hint |
| Internal host in reasons | `failure_reason`, `probe_error`, error `detail` may hold host:port | replace the recipe endpoint's host:port with the recipe name in API responses (owner decision 2026-12-30, 4.6) |

---

## 11. Self-check (step 6)

1. Real app, not a template: reuses the Ask view's panels, listbox rows, badges and tokens; dense numeric tables in Plex Mono; no hero, no card grid, no gradients.
2. Hierarchy: recipe name and primary button, then the run card with Recall@5 and MRR at 22px, then questions, then history.
3. Accent: amber only on the selected recipe row, the open question row and focus rings (two bars at most). One primary button per panel.
4. Whitespace: token spacing only.
5. Copy: specific ("Indexing 9 of 14 documents", "primary k 5 not scored at k = 3"); no marketing language. Sample data aligned across S1, S2 and S4.
6. Personality: calm, ink + one accent, dark.
7. States: every inventory row has a state table; mid-session `503`, S3 loaded from S4, and "not scored" are now covered.

## 12. Round 1 resolution log

| # | Severity | Resolution |
|---|---|---|
| 1 | HIGH | History metrics added to #2 (§10); §4.1 |
| 2 | HIGH | `FAILED` outcome-only (§4.2) |
| 3 | HIGH | S3 fetches on demand from S4 with loading/error (§5) |
| 4 | MEDIUM | `503` first load vs mid-session split (§3.3) |
| 5 | MEDIUM | Queued/Running badges via `active_run` (§3.2, §10) |
| 6 | MEDIUM | Endpoint hidden; verbatim reasons flagged for owner (§4.1, §4.6) |
| 7 | MEDIUM | Probe error, stale note, full values visible (§4.1, §4.2, Run details) |
| 8 | MEDIUM | Drawer 440px, outcome in header, prev/next, S4 behaviour (§5) |
| 9 | MEDIUM | "Not scored" outcome; `excluded` flag in #2 (§4.4, §10) |
| 10 | MEDIUM | Component table (§7), `components.md` updated |
| 11 | MEDIUM | Final header spec (§2.1); listbox pattern for all lists (§3.1, §4.4) |
| 12 | LOW | Verbatim `detail` + generic hint; `404` covered (§6.2) |
| 13 | LOW | Terms note; headline numbers consistent (top, §3.1, §4.1) |
| 14 | LOW | Sample data aligned (§6.1) |
| 15 | LOW | Grid hierarchy, ARIA roles, softened duration copy, drawer in `--shadow-float` usage |
| 16 | LOW | Old-golden picker options annotated and last; amber bars limited to two |
| R2-1 | MEDIUM | `current_golden_version` on `/recipes`; "old" derived per run (§4.2, §6.1, §10) |
| R2-2 | MEDIUM | `excluded` computed server-side from current scores, no golden needed (§4.4, §10) |
| R2-3 | MEDIUM | Activity badge on line 2; name truncates, badges never (§3.1, §3.2) |
| R2-4 | LOW | Stale COMPLETE runs load the list as "not scored" (§4.4) |
| R2-5 | LOW | `--text-metric` token added to tokens.md (§4.1) |
| R2-6 | LOW | Headline numbers: S1 and S2 only (§3.1) |
| R2-7 | LOW | Run polling pauses on the Ask tab (§4) |
