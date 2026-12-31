# Spec: golden-items-nist

**Created**: 2026-12-18
**Status**: done (merge 1a2d2d9)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-golden-set`, feature 10 (NIST PDF items)

---

## Problem

Slice 1b needs 20–30 reviewed evidence items to score recipes. After feature 9, `evals/golden.jsonl` holds 17 items, and none of them comes from `nist-csf-2.0.pdf`. Spike #10a set a NIST floor of 4 items, and feature 11 must reach it. The 10 draft questions in `evals/questions.jsonl` (csf01–csf10) label documents only, not evidence. The PDF is the only document whose extracted text differs from its bytes. Page headers sit inline, tables come out cell by cell, footnotes land mid-sentence, and some words are split. Lint passes passages that cross a page or sit in a table, so the author and the reviewer must catch those by hand.

## Goal

`evals/golden.jsonl` gains 5 new reviewed answerable items from `nist-csf-2.0.pdf`, at least 1 of them `multi_sentence`. NIST then has 5 answerable items, 1 above the #10a floor. `analytics golden lint` exits 0, and the chunker round-trip test (`make test-analytics`) passes.

## User Stories

- As the golden-set owner, I want 5 NIST items drafted, linted and pre-checked by the agent, including a page check, so that my time goes only on review, which is the critical path.
- As the slice 1b scorer, I want NIST questions whose evidence is clean prose on one page, from different sections, that do not name the term they ask for, so that a recipe's score reflects retrieval and not PDF extraction noise.

---

## Owner decisions (Q&A 2026-12-18)

1. **5 new items.** Feature 10 adds 5 answerable items, at least 1 `multi_sentence`. That is the #10a floor (4) plus 1 buffer, so one rejection does not drop NIST below the floor. With feature 11's 2–4 `unanswerable` items, v1 lands at 24–26 items.
2. **Prose sections only, at most 1 item per section.** Evidence comes from the prose of sections 1 to 5. Excluded: the front matter (title page, abstract, acknowledgments, table of contents, list of figures, preface at lines 76–119), figure captions, footnotes, Appendix A (CSF Core table), Appendix B (Tiers table), Appendix C (glossary, which repeats section 3.1 wording) and the references. Sections, by line in the output of `analytics corpus text nist-csf-2.0.pdf` (pypdf version as pinned in the manifest):

   | Unit | Section | Lines |
   |------|---------|-------|
   | 1 | 1. Cybersecurity Framework (CSF) Overview | 120–192 |
   | 2 | 2. Introduction to the CSF Core | 193–285 |
   | 3 | 3.1. CSF Profiles (with the section 3 heading) | 286–349 |
   | 4 | 3.2. CSF Tiers | 350–379 |
   | 5 | 4. Introduction to Online Resources That Supplement the CSF | 380–412 |
   | 6 | 5. Improving Cybersecurity Risk Communication and Integration (intro, before 5.1) | 413–426 |
   | 7 | 5.1. Improving Risk Management Communication | 427–476 |
   | 8 | 5.2. Improving Integration with Other Risk Management Programs | 477–572 |

   No 2 new items come from the same unit.
3. **No split words.** No passage may contain a word that extraction split (for example `Cur` / `rent` at line 296, `th e`, `risk s`, `a nd`, `O rganizational`, `machine-read able`). Pick another passage.
4. **CSF terms are allowed in questions, except the answer term.** Function names (Govern, Identify, Protect, Detect, Respond, Recover), "Organizational Profile", "Tier" and similar may appear, because they repeat throughout the PDF, like character names in Jekyll. The term the question asks for never appears in the question (csf06 must not say "Community Profile"; csf03 must not name the Tiers). Other rare wording is paraphrased where a plain synonym exists.
5. **Same process as features 7–9, plus a page check.**
   - Branch `feature/eval-golden-nist` from `rag_eval`, in worktree `.worktrees/eval-golden-nist`.
   - The agent drafts all 5 items and runs `lint --drafts` until it is clean, then hands over one review packet that includes the csf01–csf10 triage table.
   - Each packet entry states the PDF page the passage is on and confirms that no inline page header (`NIST CSWP 29 ...`, `February 26, 2024`, page number) lies inside it.
   - Accepted items move into `golden.jsonl` with `provenance: synthetic_reviewed`, and lint runs clean without `--drafts`.
   - Everything goes in one commit, merged locally into `rag_eval` with `--no-ff`. The merge needs the owner's go.
   - No code changes. Each passage shows count = 1 in `golden show`. No separate plan file (feature 7 pattern).

### Agent defaults (open for veto)

- **A1.** The section 5 intro (lines 413–426) counts as its own unit, separate from 5.1 and 5.2, giving 8 units for 5 items.
- **A2.** A numbered or bulleted list inside prose (for example the two Profile kinds in 3.1, or the five Profile steps) is allowed, because it is not a table. The passage must still stay on one page and contain no split word.
- **A3.** A passage containing an inline footnote marker or footnote text (for example `organization-wide1` followed by `1 For the purposes of this document ...` in 3.2) is rejected, like a page header.
- **A4.** A passage that crosses a line-end hyphen (for example `mission-` / `essential` in section 5) is allowed only if `golden show` highlights it in one place. Otherwise pick another passage.
- **A5.** Ids are slugs prefixed `nist-`, for example `nist-function-groupings`. Tags are `["nist", <topic>]`.

---

## Requirements

### Must have

- **R1. Triage of csf01–csf10.** Each draft question gets a recorded verdict: keep, rewrite or drop, with a one-line reason. Drops include:
  - questions answered only in a table, a figure, the glossary or the front matter (csf10's date is a likely case: it sits in the page header and title page);
  - questions whose answer crosses a page break or a split word;
  - questions that would put a second item in a unit already used;
  - questions that duplicate another item.

  The table goes in the review packet and in this spec's build notes.
- **R2. 5 drafts** in `evals/golden.drafts.jsonl` with `provenance: draft`, and with `doc_hash` taken from `evals/corpus-manifest.json` (`3c31f46f…433c`).
  - Ids and tags follow A5.
  - At least 1 item is `multi_sentence`. The rest are `single_fact`.
  - There is no `unanswerable` and no `multi_doc` item.
- **R3. Evidence rules.**
  - Evidence is copied from `analytics corpus text nist-csf-2.0.pdf`, never retyped. It keeps curly quotes (`“ ” ’`), em dashes and the trailing spaces and line breaks of the extracted text.
  - Each passage is 15–80 tokens and is the smallest passage that answers the question.
  - Each passage occurs once in the document (`golden show` count = 1).
  - Each passage lies in one unit of decision 2, on one PDF page, with no page header, footnote (A3), figure caption or split word (decision 3) inside it.
  - The golden answer states only what the passage states.
- **R4. Lint-clean drafts.** `analytics golden lint --drafts` exits 0 with no waivers. Leakage failures are fixed by rephrasing the question, and containment failures by re-copying or shortening the passage.
- **R5. Review packet**, handed to the owner in chat. For each item it gives:
  - the JSON line;
  - the `golden show ID` output (piped, with `>>> <<<` markers);
  - the unit and the PDF page the passage comes from;
  - the page check (decision 5) and the split-word check (decision 3);
  - a pre-check against each line of the review checklist in `evals/golden.README.md`, with any doubts stated.

  The packet also includes the triage table.
- **R6. Owner verdict per item**: accept, rewrite (with the owner's change) or reject. A rejected item gets one replacement draft from another unused unit, in a second packet. If the second draft is also rejected, feature 10 ships with fewer items and the shortfall is recorded for feature 11. Below 4 items, the #10a floor is not met, and the packet says so.
- **R7. Move, not copy.** Accepted items move to `evals/golden.jsonl` with `provenance: synthetic_reviewed`. `golden.drafts.jsonl` ends empty (0 bytes, as committed).
- **R8. Final checks.** `analytics golden lint` exits 0, and its counts show `nist-csf-2.0.pdf` with 5 answerable items. `make test-analytics` passes, which includes `test_golden_roundtrip.py` over every chunk config in `deploy/config.compose.toml`.
- **R9. Epic row 10** is set to done, with spec `golden-items-nist` and plan `—`, after the merge.

### Nice to have

- **N1.** The triage table notes which dropped draft questions could become feature 11 near-miss `unanswerable` candidates (a CSF detail the document does not state).
- **N2.** The "NIST floor" section of `evals/golden.README.md` says the spike's 5 passages had no split words, which can read as "the text has no split words". If the owner agrees, reword it to say split words exist elsewhere and that NIST evidence avoids them, plus a line on footnotes (A3). Same commit, owner approves the wording.

### Out of scope

- NIST `unanswerable` near-miss items: feature 11.
- `multi_doc` items: v2 (Decision 21).
- Any code change to `services/analytics`. If lint or `show` misbehaves, stop and report it as a separate bug; do not work around it in the data.
- Loosening lint or adding a page-header check to lint (Decision 18, epic risk "NIST PDF extraction").
- Editing the seeds, the feature 7–9 items, `evals/questions.jsonl`, `evals/leakage.py` or the corpus files.
- Freezing the golden version and recording counts in the README: feature 11.
- τ tuning: slice 1b.

---

## Data Model

No schema change. Items follow the golden item schema from feature 4 (`id`, `question`, `golden_answer`, `type`, `evidence[{doc_hash, text}]`, `tags`, `provenance`). Adding items changes the computed golden version, which is expected before freeze.

## API Changes

None.

## UI Changes

None. This is a data-only feature with no UI.

---

## Edge Cases

- **E1. Passage crosses a page break.** The page header sits inline, so lint passes it. Reject it (decision 5). A sentence that runs over a page end, as in 3.2 ("agile, risk-informed, and" / header / "continuously improving"), cannot be evidence as a whole; use the part on one page if it still answers the question, or pick another passage.
- **E2. Answer lives only in a table or the glossary.** The Tier names and the Function list appear in prose as well as in Appendix A/B and the glossary. Copy from the prose. If `show` reports count > 1 because the glossary repeats the wording, widen the passage within its prose context until it is unique, within 80 tokens, or pick another passage.
- **E3. Footnote inline.** pypdf places footnote text in the middle of the sentence that cites it (3.2, line 368). Reject such passages (A3).
- **E4. Split word inside an otherwise good passage.** Reject it (decision 3). Do not trim the passage around the split if the trimmed passage no longer answers the question.
- **E5. Leakage hit after paraphrasing.** CSF prose repeats fixed phrases ("cybersecurity risk management", "an organization can"). Lint reports a shared 5-word run. Rephrase the question. If a fixed phrase has no plain synonym, pick another passage. Never shorten the leakage n-gram.
- **E6. Trailing spaces and line breaks.** Extracted lines end with a space before `\n`. Evidence copied across a line keeps both in the JSON string. The tokenizer treats them as whitespace, so containment holds.
- **E7. Round-trip failure.** A passage passes containment but fails `test_golden_roundtrip.py`, because the splitter breaks near a page join or a blank line. Prefer a passage inside one paragraph. Do not change the chunk config.
- **E8. Fewer than 5 usable draft questions after triage.** Write new questions from unused units. The spread rule (decision 2) wins over reusing csf01–csf10.
- **E9. Id collision** with an existing golden or draft id. Lint catches it, and the item is renamed.

---

## Testing Criteria

### Happy path

- **T1.** `analytics golden lint --drafts` exits 0 with the 5 drafts.
- **T2.** `analytics golden show ID` for each item shows count = 1 and the highlight in the expected unit.
- **T3.** After the move:
  - `analytics golden lint` exits 0;
  - its counts show 22 items in total, all `synthetic_reviewed`;
  - `nist-csf-2.0.pdf` has 5 answerable items, at least 1 `multi_sentence`;
  - Kubernetes (6), Rust (6) and Jekyll (5) are unchanged.
- **T4.** `make test-analytics` passes, including the golden round-trip over every compose chunk config.
- **T5.** `evals/golden.drafts.jsonl` is 0 bytes. `git diff rag_eval` touches only:
  - `evals/golden.jsonl`;
  - `evals/golden.README.md`, if N2 applied;
  - this spec and the epic row.

### Edge cases

- **T6.** No passage contains a page header line, a footnote, a figure caption or a split word (manual check in the packet, R5).
- **T7.** No 2 new items share a unit, and every passage lies in one of the 8 units (manual check in the packet).
- **T8.** No question contains the term it asks for (decision 4), and each golden answer is stated by its passage alone.
- **T9.** Every rejected item has a recorded replacement or a recorded shortfall (R6).

---

## Dependencies

- Features 1–6 and 10a are done: `analytics corpus text`, `golden lint`, `golden show`, the manifest and the round-trip test.
- Feature 9 is merged: `rag_eval` at `4b9e2e8` or later.
- `uv sync --group golden` in `services/analytics`, for the reference extractor (pypdf).
- The owner's review time for one packet, or two if replacements are needed.
