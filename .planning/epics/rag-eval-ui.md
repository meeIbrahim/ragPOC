# Epic: rag-eval-ui

**Created**: 2026-12-29
**Status**: done (features 0-8, last merge 211e59d, 2026-12-31)
**Owner**: Muhammad Ibrahim
**Source**: `docs/rag-eval-prd.md` rev 3.1, slice 1d (sections 9, 10, 11; decisions S12, S15)
**Depends on epics**: `rag-eval-retrieval-e2e` (slices 1b and 1c: analytics API, runs, compare, compose `recipe-b` profile)
**Follow-up**: slice 2 (registry and heartbeats), not part of this epic

---

## Why

Since slice 1c the job to be done (compare two recipes fairly) works headless, through curl and acceptance scripts only. This epic adds Evaluation screens to the existing React SPA (`services/web`) and a center `/eval/*` reverse proxy to analytics, so the owner and colleagues can run, watch and compare recipe evaluations in a browser. The Ask view is unchanged.

---

## Success Criteria

Slice 1d (PRD section 11):
- [x] The full loop works from the UI: pick a recipe, run evaluation, watch progress, see metrics when `COMPLETE`, compare two recipes. Proven by a Playwright test on the compose stack (A and B).
- [x] Center proxies `/eval/*` to analytics and returns `503` when analytics is down; upload, documents and Ask keep working (PRD section 10 row "Analytics service down").
- [x] Screens S1–S4 render every state from the design pass: empty, loading, error, offline recipe with results, latest run on a stale golden version, analytics down (`503`), queued with position and cancel, `INCOMPLETE` / `FAILED` with `failure_reason`, compare refusal with reason.

Across the epic:
- [x] Each feature spec lists its test cases for owner approval before test code is written (PRD section 0.4).
- [x] Design tokens in `.planning/design/system/tokens.md` are used; no new colors or fonts (design-config "Avoid" list).

---

## Features

| # | Feature | Status | Spec | Plan | Depends On | Effort |
|---|---------|--------|------|------|------------|--------|
| 0 | Design pass for S1–S4 | done (Design Gate passed 2026-12-30) | `design/screens/rag-eval-ui.md` | — | — | M |
| 1 | Center `/eval/*` reverse proxy | done (merge 4cc9efc) | `specs/eval-proxy.md` | `plans/eval-proxy.md` | — | S |
| 2 | Analytics API additions for the UI | done (merge ef53695) | `specs/eval-ui-api.md` | `plans/eval-ui-api.md` | #0 | S–M |
| 3 | SPA shell and eval API client | done (merge 63a54dd) | `specs/eval-ui-shell.md` | `plans/eval-ui-shell.md` | #0, #1 | S |
| 4 | S1 Recipes list | done (merge 7dffb81) | `specs/eval-ui-recipes.md` | `plans/eval-ui-recipes.md` | #2, #3 | S |
| 5 | S2 Recipe detail and run control | done (merge b03e2dc) | `specs/eval-ui-run-control.md` | `plans/eval-ui-run-control.md` | #4 | M |
| 6 | S2 Questions list and S3 Question drawer | done (merge 64c17f1) | `specs/eval-ui-questions.md` | `plans/eval-ui-questions.md` | #2, #5 | M |
| 7 | S4 Compare | done (merge 48567c9) | `specs/eval-ui-compare.md` | `plans/eval-ui-compare.md` | #5 | S–M |
| 8 | Playwright setup and slice 1d acceptance | done (merge 211e59d) | `specs/eval-ui-acceptance.md` | `plans/eval-ui-acceptance.md` | #1–#7 | S–M |

#0 and #1 can run in parallel. #6 and #7 can run in parallel after #5.

---

## Feature Briefs

### Feature 0: Design pass for S1–S4
Run `/spartan:ux prototype` for the Evaluation tab: S1 recipes list, S2 recipe detail, S3 question drawer, S4 compare. Cover every state in PRD section 9 plus loading, empty and error, at laptop width (single user, design-config). Reuse the existing tokens and components (`.planning/design/system/`); the output also fixes which fields #2 must add.

### Feature 1: Center `/eval/*` reverse proxy
Go reverse proxy in `services/center/internal/httpapi`: `/eval/*` strips the prefix and forwards to the analytics base URL from center config. Returns `503` with the standard error body when analytics is unreachable; no other route is affected. Wire the analytics URL in compose and add a center e2e test for the `503` path.

### Feature 2: Analytics API additions for the UI
Close two gaps found on 2026-12-29 (owner chose to fix them in analytics, not work around them in the SPA):
- (a) `GET /runs/{id}/questions` returns no matched spans, so S3 cannot highlight matches. Add the matched evidence spans (character offsets in each context, from the existing 3-gram matcher) per context.
- (b) `GET /recipes` returns only `id`, `finished_at` and `fingerprint` for the latest `COMPLETE` run. Add its headline metrics, its run identity (`golden_version`, `corpus_hash`, `k`) and a stale flag (run golden version differs from the current one), so S1 needs one request.
- (c) Each stored context carries only `rank`, `text`, `doc_hash`, `score`, so S3 would show raw hashes. Add the document `title` from the corpus manifest per context (found in the #0 design pass, 2026-12-30).
- (d) From the design pass: `active_run` per recipe and top-level `current_golden_version` on `/recipes`; headline metrics (`recall_at["5"]`, `mrr`) on `GET /runs` items; per-question `excluded` (current scores, no error, no score row).
The full field list is in `.planning/design/screens/rag-eval-ui.md` section 10. - (e) Owner decisions 2026-12-30: sanitise `failure_reason`, `probe_error` and error `detail` by replacing the recipe endpoint's host:port with the recipe name in API responses; no "starts after run #N" field on queued runs.
Additive fields only; existing acceptance scripts keep passing. Also add any field #0 shows missing (for example queue position on `GET /runs/{id}`, if absent).

### Feature 3: SPA shell and eval API client
Add Ask / Evaluation tabs to `services/web` (Ask view unchanged), a typed eval API client on `/eval/*` with the project's error-body handling, and a shared `503` "analytics unavailable" state. Add a polling hook (fixed interval while a run is non-terminal, stops at `COMPLETE` / `INCOMPLETE` / `FAILED` or when unmounted). Owner chose polling over SSE.

### Feature 4: S1 Recipes list
Table of recipes: name, short fingerprint, reachability, latest `COMPLETE` metrics, stale golden version badge, offline-with-results rows. States: loading, empty, analytics down. Selecting a recipe opens S2. (Owner 2026-12-30: the Compare runs button that opens S4 belongs to #7, not #4.)

### Feature 5: S2 Recipe detail and run control
Metrics card with run identity (golden version, corpus hash, `k`, analytics sha), progress through the run states, `failure_reason`, run history. (Owner 2026-12-31: the S2 Questions list, design §4.4, moves to #6.) "Run evaluation" posts `POST /runs`; while another run is active it shows "Queued, position N" with a cancel action. The button is disabled only while this recipe already has a queued or active run. Progress uses the #3 polling hook.

### Feature 6: S2 Questions list and S3 Question drawer
The S2 Questions list (design §4.4: hit@k selector, per-question outcome, golden-not-on-disk note; moved from #5 by owner 2026-12-31) and the per-question drawer it opens: evidence coverage per k, top-k chunks with matched spans highlighted (from #2a), latency and error, `unanswerable` items shown as excluded. Handles `metrics_status` not current and golden set not available. (Owner 2026-12-31: #6 builds the drawer and a per-run questions cache generically, with fetch-on-demand loading and error states, so #7 only wires its flip rows to it.) (Done 2026-12-31: `QuestionDrawer` takes `runId`, `questionIds`, `onClose(id)`; `QuestionsCacheProvider` already wraps the Evaluation tab. Visual check found analytics sends `scores.hit` as 0/1, mapped to booleans in `fromQuestionScores`; #7 should check flip and hit types against live payloads.)

### Feature 7: S4 Compare
Pick two runs, call `GET /compare?a=&b=`: per-metric deltas (b − a), per-question flips per k, McNemar p-value with question count (null with reason when k < 5). A `409` shows the refusal reason (golden version, corpus hash, `k` mismatch, run not `COMPLETE`, stale scores). (Done 2026-12-31: opened from the "Compare runs" button in S1, state in `?compare=a,b`; flip rows open the #6 drawer. Live payload checked: ranks, counts and `p_value` are numbers, a miss rank is `null`. For #8: picker changes replace history, only opening S4 pushes; the drawer slides in, so wait before asserting or screenshotting it.)

### Feature 8: Playwright setup and slice 1d acceptance
Add Playwright to `services/web` (no setup exists yet) and a `make` target. One acceptance spec on the compose stack with recipes A and B: run A, watch progress to `COMPLETE`, run B (queued behind A, then runs), open a question drawer, compare A vs B. Plus the analytics-down case: `/eval/*` shows the `503` state while Ask still loads.

---

## Risks

- **Long runs in browser tests.** A run takes about 4–5 minutes per recipe from empty indexes (A 255.6 s, B 302.4 s to index in the #11 acceptance). The Playwright loop needs long timeouts, or warm indexes, or both; the #8 spec decides.
- **No Playwright yet.** Browser install and running against compose add setup cost to #8.
- **Matched-span payload size.** Spans for 10 contexts × 25 questions could make `/questions` heavy; #2 decides offsets versus token lists and whether to cap.
- **Polling load.** Each poll of `GET /runs/{id}` hits SQLite; keep the interval modest and stop on terminal states.
- **Proxy and SPA routing.** `/eval/*` must not collide with SPA client routes or the static handler at `/` in `routes.go`.
- **Design drift.** S1–S4 add dense tables and numbers to a one-screen app; keep to the existing tokens (IBM Plex Mono for numbers, amber only for selection).

---

## Notes

- Decisions taken while writing this epic (owner, 2026-12-29): fix API gaps in analytics (#2); polling, not SSE; Playwright for acceptance; epic named `rag-eval-ui`.
- Branches start from and merge into `rag_eval` (trunk for eval work).
- Existing design artifacts: `.planning/design-config.md`, `.planning/design/system/tokens.md`, `.planning/design/system/components.md`, `.planning/design/screens/web-ui.md`.
- Still open from epic `rag-eval-retrieval-e2e`: its two "Across both" criteria. Not blocking this epic.
