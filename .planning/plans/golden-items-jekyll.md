# Plan: Jekyll and Hyde golden items

**Spec**: .planning/specs/golden-items-jekyll.md
**Epic**: rag-eval-golden-set (feature 9)
**Created**: 2026-12-18
**Status**: done (merge 4b9e2e8)

---

## Summary

This is a data-only feature: there is no code, no schema change and no UI. The agent triages draft questions jh01–jh10 and drafts 5 Jekyll items from 5 different chapters. It gets them clean under lint and hands the owner one review packet. Accepted items move into `evals/golden.jsonl`. Everything lands in one commit on `feature/eval-golden-jekyll`, which merges into `rag_eval` locally with `--no-ff` once the owner gives the go.

- **Stack:** Python `services/analytics` CLI (uv) plus JSONL data. The Kotlin and Next.js stacks don't apply.
- **Branch / worktree:** `feature/eval-golden-jekyll` in `.worktrees/eval-golden-jekyll`, from `rag_eval` `0fc6d72` or later (spec decision 4).
- **`.planning` gotcha** (carried over from features 6–8): the spec and plan are untracked, so they aren't in the worktree. Read and edit them at `/Users/ibrahim/Projects/ragPOC/.planning/...`. Never `git add .planning` from the worktree, and never symlink it.
- **Commands** run from the worktree root as `uv run --project services/analytics analytics ...`.

## Plan decisions

- **PD1. Pick chapters before drafting.** The agent chooses 5 target chapters first, then drafts, so the one-per-chapter rule (spec decision 2) is a constraint from the start. Candidates, by the draft question that points to each (line numbers from a first `grep`, to be confirmed in `corpus text`):

  | Chapter | Draft questions | Where the answer seems to be stated |
  |---------|-----------------|-------------------------------------|
  | 1 STORY OF THE DOOR | jh01 (lawyer, line 60), jh02 (trampled child), jh03 (cheque, lines 176–189) | Several candidates; pick at most 1 |
  | 2 SEARCH FOR MR. HYDE | jh05 (will: disappearance over three calendar months, line 304) | Will wording |
  | 4 THE CAREW MURDER CASE | jh04 (maid servant at the window, line 683), jh10 (Soho rooms, line 767) | Pick at most 1; "Soho" occurs 8 times, so jh10 needs a unique passage |
  | 5 INCIDENT OF THE LETTER | jh06 (Mr. Guest compares the handwriting, lines 954–967) | Likely a `multi_sentence` candidate |
  | 8 THE LAST NIGHT | jh07 (Poole comes to Utterson) | Prefer narration over the short speeches (spec E7) |
  | 10 JEKYLL'S STATEMENT | jh09 (impure salt, line 2556) | Satisfies the first-person rule; also echoed in chapter 8 (line 1392), so check uniqueness |
  | 6 INCIDENT OF DR. LANYON | jh08 | Likely a drop: the cause of Lanyon's decline is told only in chapter 9 (spec E1) |
  | 3, 7, 9 | none | Usable if a candidate above fails (spec E8) |

  The first-person rule is met by chapter 10 (jh09) or, failing that, by a new question from chapter 9.
- **PD2. The `multi_sentence` item comes from a prose run of 2–3 sentences in one paragraph.** jh06 (Guest's comparison of the two hands) and jh05 (the will's two conditions) are likely sources. The agent confirms this against the `corpus text` output; it isn't fixed in advance.
- **PD3. Uniqueness and token check before drafting the question.** Names and places repeat, so for each candidate the agent counts normalized tokens (15–80) and runs `show` on a scratch draft before writing the question. A passage that repeats is widened within the paragraph or dropped (spec E2).
- **PD4. Copy evidence by script, not by hand.** The agent slices the passage out of the `corpus text` output by character offset and writes it with `json.dumps`, so CRLF, curly quotes and `_italic_` underscores survive byte for byte (spec E4, E5).
- **PD5. Stated-not-inferred note per item.** In the packet, each item quotes the exact sentence in the passage that states the golden answer. An item without one is redrafted before the packet goes out (spec R3, T8).
- **PD6. The review packet is a chat message, not a file.** The triage table and the verdicts are copied into this plan's Build notes.
- **PD7. One commit for the data, separate from `.planning`.** The worktree commit touches only `evals/golden.jsonl` and `evals/golden.drafts.jsonl`, plus `evals/golden.README.md` if N2 applies. The spec, plan and epic row stay untracked in the main checkout.

---

## Components

| Component | Type | Purpose |
|-----------|------|---------|
| Triage table | Review artifact (chat + Build notes) | Verdict per jh01–jh10 (R1, N1) |
| 5 draft items | JSONL data, `golden.drafts.jsonl` | Items under lint (R2–R4) |
| Review packet | Chat message | JSON line, `show` output, chapter, checklist pre-check, stating sentence per item (R5, PD5) |
| Accepted items | JSONL data, `golden.jsonl` | Moved items, `synthetic_reviewed` (R7) |

No new code components. Existing tools used: `analytics corpus text`, `analytics golden lint [--drafts]`, `analytics golden show`, `make test-analytics` (includes `test_golden_roundtrip.py`).

## New files

None.

## Files to change

| File | What changes | Why |
|------|-------------|-----|
| `evals/golden.drafts.jsonl` | Gets 5 drafts, then is emptied back to 0 bytes | R2, R7 |
| `evals/golden.jsonl` | Gets the accepted items appended (5 if all are accepted) | R7 |
| `evals/golden.README.md` | Only if N2 applies: narrative-text checklist note, with the owner's approval | N2 |
| `.planning/specs/golden-items-jekyll.md` (main checkout) | Status set to built | — |
| `.planning/plans/golden-items-jekyll.md` (main checkout) | Build notes: triage table, verdicts, commit, counts | R1, PD6 |
| `.planning/epics/rag-eval-golden-set.md` (main checkout) | Row 9 set to done, plan `golden-items-jekyll` | R9 |

---

## Tasks

### Phase 0: Setup

| # | Task | Files | Check |
|---|------|-------|-------|
| 0 | Create worktree `.worktrees/eval-golden-jekyll` on a new branch `feature/eval-golden-jekyll` from `rag_eval`. Run `uv sync --group golden` in `services/analytics`. Baseline: `make test-analytics` passes, `analytics golden lint` exits 0 on the 12 existing items, and `golden.drafts.jsonl` is 0 bytes. | — | baseline green |

### Phase 1: Triage and selection (depends on 0)

| # | Task | Files | Check |
|---|------|-------|-------|
| 1 | Run `analytics corpus text jekyll-and-hyde.txt` into a scratch file outside the repo. Read the passages behind jh01–jh10. Give each a verdict (keep / rewrite / drop) with a one-line reason: drop if inferred, cross-chapter, a second pick in a used chapter, or a duplicate. Add an N1 note for near-miss `unanswerable` candidates. | — | R1, E1, E8 |
| 2 | Pick 5 chapters (PD1), one passage each, 15–80 tokens, within one paragraph, no chapter heading, not in lines 1–57 or 2584+. At least 1 from chapter 9 or 10. Choose the `multi_sentence` item (PD2). Apply PD3 to each candidate. | — | R3, decision 2, E2, E6, E7, T6, T7 |

### Phase 2: Draft and lint (depends on 1)

| # | Task | Files | Check |
|---|------|-------|-------|
| 3 | Write the 5 drafts: `jekyll-` slug ids, `doc_hash` `b43448a8…b990` from the manifest, tags `["jekyll", <topic>]`, `provenance: draft`. Evidence is sliced by script (PD4). Questions may name characters but paraphrase rare words (decision 3). Golden answers restate the evidence only. | `evals/golden.drafts.jsonl` | R2, R3, E4, E5 |
| 4 | Loop `analytics golden lint --drafts` until it exits 0. On leakage, rephrase (E3). On containment, re-slice or shorten. On an id clash, rename (E9). No waivers and no config changes. | `evals/golden.drafts.jsonl` | R4, T1, E3, E9 |
| 5 | Run `analytics golden show ID \| cat` per item and confirm count = 1 and the highlight lies in the intended chapter's line range (E2). The pytest round-trip covers only `golden.jsonl`, so it runs at task 8; if it fails there (E6), return to task 3 with another passage. Write the PD5 stating sentence for each item. | — | T2, T8, E2, E6 |

### Phase 3: Review (depends on 5, owner stop)

| # | Task | Files | Check |
|---|------|-------|-------|
| 6 | Hand over the review packet: the triage table, then for each item the JSON line, the `show` output with `>>> <<<` markers, the chapter, the stating sentence, and a pre-check of each README checklist line with any doubts. **Stop until the owner gives a verdict.** | — | R5, T6, T7, T8 |
| 7 | Apply the verdicts. Rewrites are edited and re-linted (task 4). Each rejection gets one replacement from an unused chapter, in a second packet. A second rejection is recorded as a shortfall for feature 11; below 4 items, say the feature 11 floor is not met. | `evals/golden.drafts.jsonl` | R6, T9 |

### Phase 4: Move, verify, commit (depends on 7)

| # | Task | Files | Check |
|---|------|-------|-------|
| 8 | Move (not copy) the accepted lines into `golden.jsonl` and set `provenance: synthetic_reviewed`. Truncate the drafts file to 0 bytes. Run `analytics golden lint`: it must exit 0, and the counts must show `jekyll-and-hyde.txt` with 5 answerable items and 17 items in total. Run `make test-analytics`, which must pass. Run `git diff --stat rag_eval`: only `evals/` files. Commit `feat(evals): 5 reviewed Jekyll and Hyde items in the golden set`. | `evals/golden.jsonl`, `evals/golden.drafts.jsonl` (+ `evals/golden.README.md` if N2) | R7, R8, T3, T4, T5 |
| 9 | Write the Build notes in this plan: triage table, verdicts, commit, lint counts, golden version. **Stop: ask the owner for the go on the local `--no-ff` merge into `rag_eval`.** After the merge, run `make test-analytics` on `rag_eval`, set epic row 9 to done, and update memory. Keep the worktree and branch; ask before removing them. | main-checkout `.planning` files | R9 |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---------------|-------|-----|
| — | — | Every task depends on the one before; the work is one linear authoring loop |

| Sequential | Depends on | Why |
|-----------|-----------|-----|
| 1 | 0 | needs the synced `golden` group for `corpus text` |
| 3 | 1, 2 | drafts follow the triage and the chosen chapters |
| 6 | 4, 5 | the packet is built only from lint-clean drafts |
| 8 | 7 | only accepted items move |
| 9 merge | 8 + owner go | the merge is outward-facing on the trunk |

---

## Testing plan

There is no new test code. Verification uses the existing tools; each check is tied to a spec item.

| Check | How | Spec |
|-------|-----|------|
| Drafts lint-clean | `golden lint --drafts` exit 0 | T1, R4 |
| Passage unique, right chapter | `golden show ID \| cat`, count = 1, highlight inside the chapter's line range | T2, E2, T7 |
| Golden file clean + counts | `golden lint` exit 0; Jekyll 5 answerable (≥1 `multi_sentence`); 17 total; Kubernetes 6 and Rust 6 unchanged | T3, R8 |
| Chunker round-trip | `make test-analytics` (`test_golden_roundtrip.py`, every compose chunk config) | T4, E6 |
| Scope of diff | `git diff --stat rag_eval` lists only `evals/` files; drafts file is 0 bytes | T5, R7 |
| No header/licence text, no headings, spread, first-person rule | Manual, in the packet's pre-check | T6, T7 |
| Stated, not inferred | PD5 stating sentence in the packet | T8, E1 |
| Rejections handled | Build notes list a replacement or a shortfall | T9, R6 |

The data, logic, API and UI test layers in Gate 2 don't apply: this feature has no code, no API and no UI. Lint and `test_golden_roundtrip.py` act as the data-layer tests and run on the new items.

---

## Gate 2

- [x] Follows existing patterns: same flow as `golden-items-k8s` and `golden-items-rust`; trunk is `rag_eval`
- [x] Layering: n/a (no code)
- [x] All files to change are listed; no new files
- [x] Each task is small; dependencies and the linear order are marked
- [x] Data checks planned (lint, round-trip); logic/API/UI n/a with the reason stated
- [x] Spec edge cases E1–E9 map to tasks 1–5 and 7
- [x] Owner stops: task 6 (review) and task 9 (merge)

---

## Build notes

**Built 2026-12-18**, branch `feature/eval-golden-jekyll`, commit `f5fb0e8` (1 commit, `evals/golden.jsonl` only).

Triage: jh03 -> `jekyll-trampling-payment` (ch1); jh05 -> `jekyll-will-absence-clause` (ch2); jh04 -> `jekyll-maid-recognises-hyde` (ch4, multi_sentence, reframed to recognition + cane); jh06 -> `jekyll-guest-handwriting` (ch5); jh09 -> `jekyll-impure-salt` (ch10, multi_sentence). Dropped: jh01, jh02 (ch1 used; reserve), jh07 (reserve, ch8 Poole's "shut up again in the cabinet" speech), jh08 (inferred, spans ch6 + ch9), jh10 (ch4 used; "Soho" occurs 8 times). N1 near-miss idea for F11: the salt's chemical name (never stated).

Verdicts: owner accepted all 5 as drafted (no rewrites, no replacements, no shortfall). First draft lint was clean. Passage for `jekyll-impure-salt` was trimmed from 91 to 70 tokens by starting at "I sent out".

Results: `golden lint` exit 0; 17 items (11 single_fact, 5 multi_sentence, 1 unanswerable); Jekyll 5, Kubernetes 5 answerable + 1 unanswerable, Rust 6; golden_version `5952406a...d926`; `make test-analytics` 604 passed; drafts file 0 bytes; diff vs rag_eval = `evals/golden.jsonl` only.

Review: phase-reviewer PASS, no HIGH/MEDIUM. LOW notes, not acted on (owner had accepted): "recognise" reused in one question (common verb); trampling question names Enfield from context; Poole aside inside the impure-salt passage (kept for contiguity).
Merged into rag_eval `4b9e2e8` (--no-ff, not pushed); `make test-analytics` 604 passed on the merge.
