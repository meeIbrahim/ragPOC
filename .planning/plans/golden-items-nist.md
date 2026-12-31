# Plan: NIST CSF golden items

**Spec**: .planning/specs/golden-items-nist.md
**Epic**: rag-eval-golden-set (feature 10)
**Created**: 2026-12-18
**Status**: done (merge 1a2d2d9)

---

## Summary

This is a data-only feature: there is no code, no schema change and no UI. The agent triages draft questions csf01–csf10 and drafts 5 NIST items from 5 different prose units. It gets them clean under lint, checks each passage for page headers, footnotes and split words, and hands the owner one review packet. Accepted items move into `evals/golden.jsonl`. Everything lands in one commit on `feature/eval-golden-nist`, which merges into `rag_eval` locally with `--no-ff` once the owner gives the go.

- **Stack:** Python `services/analytics` CLI (uv) plus JSONL data. The Kotlin and Next.js stacks don't apply.
- **Branch / worktree:** `feature/eval-golden-nist` in `.worktrees/eval-golden-nist`, from `rag_eval` `4b9e2e8` or later (spec decision 5).
- **`.planning` gotcha** (carried over from features 6–9): the spec and plan are untracked, so they aren't in the worktree. Read and edit them at `/Users/ibrahim/Projects/ragPOC/.planning/...`. Never `git add .planning` from the worktree, and never symlink it.
- **Commands** run from the worktree root as `uv run --project services/analytics analytics ...`.
- **Plan file:** the spec said "no separate plan file"; the owner asked for one with `/spartan:plan`, so this plan supersedes that line (F8/F9 pattern).

## Plan decisions

- **PD1. Pick units before drafting.** The agent chooses 5 target units first, then drafts, so the one-per-unit rule (spec decision 2) is a constraint from the start. Candidates, by the draft question that points to each (line numbers from a first `grep` of `corpus text` output, to be confirmed):

  | Unit | Draft questions | Where the answer seems to be stated |
  |------|-----------------|-------------------------------------|
  | 1 §1 Overview (120–192) | none | New question needed; csf07's Quick Start Guides also appear around line 139–148 |
  | 2 §2 Core (193–285) | csf01 (highest level, line 204), csf02 (GOVERN, about line 220), csf08 (DETECT, lines 235–236) | Pick at most 1; csf08 is the strongest single_fact, csf02 a `multi_sentence` candidate |
  | 3 §3.1 Profiles (286–349) | csf05 (Current vs Target), csf06 (Community Profile, line 306) | csf05 likely drops: the Current Profile definition holds the split word `Cur`/`rent` (line 296), and the glossary repeats both definitions. csf06 must not say "Community Profile" (decision 4) |
  | 4 §3.2 Tiers (350–379) | csf03 (four Tiers, lines 355–356) | Tier names are on one page (header at 358). Glossary line 1076 repeats them, so check count = 1. Footnote at line 368 is out of the passage (A3) |
  | 5 §4 Online resources (380–412) | csf07 | Prose at 381–385 |
  | 6 §5 intro (413–426) | none | New question; line-end hyphen `mission-`/`essential` near the end (A4) |
  | 7 §5.1 (427–476) | none | New question |
  | 8 §5.2 (477–572) | csf09 (types of ICT risk, line 478) | The preface line 86 has the same list but is excluded; use the §5.2 wording |
  | — | csf04 (lowest Tier) | Likely drop: stated only in the Appendix B table |
  | — | csf10 (publication date) | Likely drop: only in page headers and the title page |

- **PD2. The `multi_sentence` item comes from a prose run of 2–3 sentences in one paragraph on one page.** csf02 (what GOVERN covers) or csf06 (what a Community Profile is and what it is used for) are likely sources. The agent confirms against `corpus text`; it isn't fixed in advance.
- **PD3. Hazard scan before drafting the question.** For each candidate passage the agent, by script over the `corpus text` output:
  - counts normalized tokens (15–80);
  - checks that no page-header line (`NIST CSWP 29`, `February 26, 2024`, a lone page number) falls inside its character span;
  - checks for known split words (`Cur`/`rent`, `th e`, `risk s`, `a nd`, `O rganizational`, `read able`) and for any token not in an English word list, flagged for a manual look;
  - checks for footnote markers (a digit glued to a word, or a line starting with a digit and a space);
  - runs `show` on a scratch draft for count = 1.

  A failing passage is narrowed within the paragraph or dropped (spec E1–E4). The scan script lives outside the repo (`/tmp`), so no code lands.
- **PD4. Copy evidence by script, not by hand.** The agent slices the passage out of the `corpus text` output by character offset and writes it with `json.dumps`, so trailing spaces, line breaks, curly quotes and em dashes survive byte for byte (spec E6).
- **PD5. Stated-not-inferred note and answer-term check per item.** In the packet, each item quotes the exact sentence that states the golden answer, and confirms the answer term is absent from the question (decision 4). An item without both is redrafted before the packet goes out (spec R3, T8).
- **PD6. The review packet is a chat message, not a file.** The triage table and the verdicts are copied into this plan's Build notes.
- **PD7. One commit for the data, separate from `.planning`.** The worktree commit touches only `evals/golden.jsonl` (the drafts file starts and ends at 0 bytes), plus `evals/golden.README.md` if N2 applies. The spec, plan and epic row stay untracked in the main checkout.
- **PD8. PDF page per passage.** The page is the number on the nearest header line before the passage (pages 1–14 for the units). The packet shows it next to the unit (spec R5).

---

## Components

| Component | Type | Purpose |
|-----------|------|---------|
| Triage table | Review artifact (chat + Build notes) | Verdict per csf01–csf10 (R1, N1) |
| Hazard scan | Throwaway script in `/tmp` | Header, footnote, split-word, token-count checks (PD3) |
| 5 draft items | JSONL data, `golden.drafts.jsonl` | Items under lint (R2–R4) |
| Review packet | Chat message | JSON line, `show` output, unit, page, hazard checks, checklist pre-check, stating sentence per item (R5, PD5, PD8) |
| Accepted items | JSONL data, `golden.jsonl` | Moved items, `synthetic_reviewed` (R7) |

No new code components. Existing tools used: `analytics corpus text`, `analytics golden lint [--drafts]`, `analytics golden show`, `make test-analytics` (includes `test_golden_roundtrip.py`).

## New files

None in the repo. The hazard-scan script is a throwaway in `/tmp`.

## Files to change

| File | What changes | Why |
|------|-------------|-----|
| `evals/golden.drafts.jsonl` | Gets 5 drafts, then is emptied back to 0 bytes | R2, R7 |
| `evals/golden.jsonl` | Gets the accepted items appended (5 if all are accepted) | R7 |
| `evals/golden.README.md` | Only if N2 applies: reworded "NIST floor" split-word line plus a footnote line, with the owner's approval | N2 |
| `.planning/specs/golden-items-nist.md` (main checkout) | Status set to built | — |
| `.planning/plans/golden-items-nist.md` (main checkout) | Build notes: triage table, verdicts, commit, counts | R1, PD6 |
| `.planning/epics/rag-eval-golden-set.md` (main checkout) | Row 10 set to done, plan `golden-items-nist` | R9 |

---

## Tasks

### Phase 0: Setup

| # | Task | Files | Check |
|---|------|-------|-------|
| 0 | Create worktree `.worktrees/eval-golden-nist` on a new branch `feature/eval-golden-nist` from `rag_eval`. Run `uv sync --group golden` in `services/analytics`. Baseline: `make test-analytics` passes, `analytics golden lint` exits 0 on the 17 existing items, `golden.drafts.jsonl` is 0 bytes, and `analytics corpus verify` exits 0 (pypdf matches the manifest). | — | baseline green |

### Phase 1: Triage and selection (depends on 0)

| # | Task | Files | Check |
|---|------|-------|-------|
| 1 | Run `analytics corpus text nist-csf-2.0.pdf` into a scratch file in `/tmp`. Confirm the unit line ranges from spec decision 2. Read the passages behind csf01–csf10. Give each a verdict (keep / rewrite / drop) with a one-line reason: drop if table-only, glossary-only, front-matter-only, split-word or page-crossing, a second pick in a used unit, or a duplicate. Add an N1 note for near-miss `unanswerable` candidates. | — | R1, E2, E8 |
| 2 | Pick 5 units (PD1), one passage each, within one paragraph on one page. Write new questions for units with no usable draft (E8). Choose the `multi_sentence` item (PD2). Run the PD3 hazard scan on each candidate. | — | R3, decisions 2–3, E1–E4, E7, T6, T7 |

### Phase 2: Draft and lint (depends on 1)

| # | Task | Files | Check |
|---|------|-------|-------|
| 3 | Write the 5 drafts: `nist-` slug ids, `doc_hash` `3c31f46f…433c` from the manifest, tags `["nist", <topic>]`, `provenance: draft`. Evidence sliced by script (PD4). Questions may use CSF terms but never the answer term (decision 4). Golden answers restate the evidence only. | `evals/golden.drafts.jsonl` | R2, R3, E6 |
| 4 | Loop `analytics golden lint --drafts` until it exits 0. On leakage, rephrase (E5). On containment, re-slice or shorten. On an id clash, rename (E9). No waivers and no config changes. | `evals/golden.drafts.jsonl` | R4, T1, E5, E9 |
| 5 | Run `analytics golden show ID \| cat` per item: count = 1 and highlight inside the intended unit's line range (E2). Record the page (PD8). Re-run the PD3 hazard scan on the final passages. Write the PD5 stating sentence and answer-term check. The round-trip pytest covers only `golden.jsonl`, so it runs at task 8; if it fails there (E7), return to task 3 with another passage. | — | T2, T6, T8, E2, E7 |

### Phase 3: Review (depends on 5, owner stop)

| # | Task | Files | Check |
|---|------|-------|-------|
| 6 | Hand over the review packet: the triage table, then for each item the JSON line, the `show` output with `>>> <<<` markers, the unit and page, the page/footnote/split-word checks, the stating sentence, the answer-term check, and a pre-check of each README checklist line with any doubts. Include the N2 README wording for approval if proposed. **Stop until the owner gives a verdict.** | — | R5, T6, T7, T8 |
| 7 | Apply the verdicts. Rewrites are edited and re-linted (task 4). Each rejection gets one replacement from an unused unit, in a second packet. A second rejection is recorded as a shortfall for feature 11; below 4 items, say the #10a floor is not met. | `evals/golden.drafts.jsonl` | R6, T9 |

### Phase 4: Move, verify, commit (depends on 7)

| # | Task | Files | Check |
|---|------|-------|-------|
| 8 | Move (not copy) the accepted lines into `golden.jsonl` and set `provenance: synthetic_reviewed`. Truncate the drafts file to 0 bytes. Apply N2 if approved. Run `analytics golden lint`: exit 0, counts show `nist-csf-2.0.pdf` with 5 answerable items and 22 items in total. Run `make test-analytics`, which must pass. Run `git diff --stat rag_eval`: only `evals/` files. Commit `feat(evals): 5 reviewed NIST CSF items in the golden set`. | `evals/golden.jsonl`, `evals/golden.drafts.jsonl` (+ `evals/golden.README.md` if N2) | R7, R8, T3, T4, T5 |
| 9 | Write the Build notes in this plan: triage table, verdicts, commit, lint counts, golden version. **Stop: ask the owner for the go on the local `--no-ff` merge into `rag_eval`.** After the merge, run `make test-analytics` on `rag_eval`, set epic row 10 to done, and update memory. Keep the worktree and branch; ask before removing them. | main-checkout `.planning` files | R9 |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---------------|-------|-----|
| — | — | Every task depends on the one before; the work is one linear authoring loop |

| Sequential | Depends on | Why |
|-----------|-----------|-----|
| 1 | 0 | needs the synced `golden` group for `corpus text` (pypdf) |
| 3 | 1, 2 | drafts follow the triage and the chosen units |
| 6 | 4, 5 | the packet is built only from lint-clean, hazard-clean drafts |
| 8 | 7 | only accepted items move |
| 9 merge | 8 + owner go | the merge is outward-facing on the trunk |

---

## Testing plan

There is no new test code. Verification uses the existing tools plus the throwaway hazard scan; each check is tied to a spec item.

| Check | How | Spec |
|-------|-----|------|
| Extraction matches manifest | `corpus verify` exit 0 at task 0 | Dependencies |
| Drafts lint-clean | `golden lint --drafts` exit 0 | T1, R4 |
| Passage unique, right unit | `golden show ID \| cat`, count = 1, highlight inside the unit's line range | T2, E2, T7 |
| No header, footnote, caption, split word | PD3 scan + manual look in the packet | T6, E1, E3, E4 |
| Answer term absent, stated not inferred | PD5 in the packet | T8 |
| Golden file clean + counts | `golden lint` exit 0; NIST 5 answerable (≥1 `multi_sentence`); 22 total; Kubernetes 6, Rust 6, Jekyll 5 unchanged | T3, R8 |
| Chunker round-trip | `make test-analytics` (`test_golden_roundtrip.py`, every compose chunk config) | T4, E7 |
| Scope of diff | `git diff --stat rag_eval` lists only `evals/` files; drafts file is 0 bytes | T5, R7 |
| Rejections handled | Build notes list a replacement or a shortfall | T9, R6 |

The data, logic, API and UI test layers in Gate 2 don't apply: this feature has no code, no API and no UI. Lint and `test_golden_roundtrip.py` act as the data-layer tests and run on the new items.

---

## Gate 2

- [x] Follows existing patterns: same flow as `golden-items-k8s`, `-rust` and `-jekyll`; trunk is `rag_eval`
- [x] Layering: n/a (no code)
- [x] All files to change are listed; no new repo files
- [x] Each task is small; dependencies and the linear order are marked
- [x] Data checks planned (lint, round-trip, hazard scan); logic/API/UI n/a with the reason stated
- [x] Spec edge cases E1–E9 map to tasks 1–5 and 7
- [x] Owner stops: task 6 (review) and task 9 (merge)

---

## Build notes

Built 2026-12-18. Worktree `.worktrees/eval-golden-nist`, branch `feature/eval-golden-nist` from `4b9e2e8`, commit `4859d1b`. Owner accepted all 5 drafts unchanged.

Triage: csf01, csf02 dropped (second pick in unit 2); csf03 rewritten (`nist-tier-names`); csf04 dropped (Appendix B table only); csf05 dropped (split word `Cur`/`rent`); csf06 dropped (split word `P rofile`; clean wording only in glossary); csf07 replaced by a new §4 question; csf08 rewritten (`nist-detect-function`); csf09 kept as reserve (§5.2); csf10 dropped (date only in headers/title page).

Items (unit, page): `nist-core-central-component` (§1, p1), `nist-detect-function` (§2, p4), `nist-target-profile-contents` (§3.1, p6, multi_sentence), `nist-tier-names` (§3.2, p7), `nist-implementation-example-verbs` (§4, p9). Hazard scan clean; N2 README change not needed.

Result: `golden lint` exit 0, 22 items (single_fact 15, multi_sentence 6, unanswerable 1), NIST 5. golden_version `5cd3ac2bd4d382c7ecd73f295ce67a8a646a604e42b37274fa3fa040485d1483`. `make test-analytics` 604 passed. Diff vs rag_eval: `evals/golden.jsonl` only. Review agent: PASS, round 1. Note: `nist-implementation-example-verbs` has the vaguest question; sharpen later if wanted.

