# Spec: golden-items-jekyll

**Created**: 2026-12-18
**Status**: done (merge 4b9e2e8)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-golden-set`, feature 9 (Items: Jekyll and Hyde)

---

## Problem

Slice 1b needs 20–30 reviewed evidence items to score recipes. After feature 8, `evals/golden.jsonl` holds 12 items, and none of them comes from `jekyll-and-hyde.txt`. Feature 11 needs at least 4 items per text document. The 10 draft questions in `evals/questions.jsonl` (jh01–jh10) label documents only, not evidence. The book is long (about 160 KB, 10 chapters) and narrative. Many facts are implied rather than stated, and the main character names occur on almost every page. A careless item would test inference or match many places in the text.

## Goal

`evals/golden.jsonl` gains 5 new reviewed answerable items from `jekyll-and-hyde.txt`, at least 1 of them `multi_sentence`. Jekyll then has 5 answerable items, 1 above feature 11's floor. `analytics golden lint` exits 0, and the chunker round-trip test (`make test-analytics`) passes.

## User Stories

- As the golden-set owner, I want 5 Jekyll items drafted, linted and pre-checked by the agent, so that my time goes only on review, which is the critical path.
- As the slice 1b scorer, I want Jekyll questions whose answers the text states outright, that come from different chapters, and that do not reuse the passage's rare words, so that Recall@1 and MRR measure retrieval, not the reader's inference.

---

## Owner decisions (Q&A 2026-12-18)

1. **5 new items.** Feature 9 adds 5 answerable items, at least 1 `multi_sentence`, matching the epic's "about 5". There are no Jekyll seeds.
2. **One item per chapter.** A section is a chapter. No 2 items come from the same chapter. At least 1 item comes from one of the two first-person chapters (`DR. LANYON’S NARRATIVE`, `HENRY JEKYLL’S FULL STATEMENT OF THE CASE`). Chapters, by line in the file (the extracted text equals the file bytes, because `text_sha256` equals `doc_hash`):

   | # | Chapter | Lines |
   |---|---------|-------|
   | 1 | STORY OF THE DOOR | 58–285 |
   | 2 | SEARCH FOR MR. HYDE | 286–589 |
   | 3 | DR. JEKYLL WAS QUITE AT EASE | 590–677 |
   | 4 | THE CAREW MURDER CASE | 678–838 |
   | 5 | INCIDENT OF THE LETTER | 839–1026 |
   | 6 | INCIDENT OF DR. LANYON | 1027–1165 |
   | 7 | INCIDENT AT THE WINDOW | 1166–1230 |
   | 8 | THE LAST NIGHT | 1231–1716 |
   | 9 | DR. LANYON’S NARRATIVE | 1717–1992 |
   | 10 | HENRY JEKYLL’S FULL STATEMENT OF THE CASE | 1993–2583 |

   Lines 1–57 (the Gutenberg header and the contents list) and lines 2584 to the end (the Project Gutenberg licence) are excluded.
3. **Character names are allowed in questions.** Utterson, Hyde, Jekyll, Lanyon, Enfield and Poole occur too often to give retrieval a shortcut, and descriptions such as "the doctor" are ambiguous (Jekyll or Lanyon). Questions still paraphrase the passage's rare, distinctive words where a plain synonym exists: places, objects, and the name of the victim in chapter 4 when the passage is about the murder.
4. **Same process as features 7 and 8.**
   - Branch `feature/eval-golden-jekyll` from `rag_eval`, in worktree `.worktrees/eval-golden-jekyll`.
   - The agent drafts all 5 items and runs `lint --drafts` until it is clean, then hands over one review packet that includes the jh01–jh10 triage table.
   - Accepted items move into `golden.jsonl` with `provenance: synthetic_reviewed`, and lint runs clean without `--drafts`.
   - Everything goes in one commit, merged locally into `rag_eval` with `--no-ff`. The merge needs the owner's go.
   - No code changes. Each passage shows count = 1 in `golden show`.

---

## Requirements

### Must have

- **R1. Triage of jh01–jh10.** Each draft question gets a recorded verdict: keep, rewrite or drop, with a one-line reason. Drops include:
  - questions whose answer is inferred, not stated;
  - questions whose answer spans two chapters;
  - questions that would put a second item in a chapter already used;
  - questions that duplicate another item.

  The table goes in the review packet and in this spec's build notes.
- **R2. 5 drafts** in `evals/golden.drafts.jsonl` with `provenance: draft`, and with `doc_hash` taken from `evals/corpus-manifest.json` (`b43448a8…b990`).
  - Ids are slugs prefixed `jekyll-`, for example `jekyll-door-trampling`.
  - Tags are `["jekyll", <topic>]`.
  - At least 1 item is `multi_sentence`. The rest are `single_fact`.
  - There is no `unanswerable` and no `multi_doc` item.
- **R3. Evidence rules.**
  - Evidence is copied from `analytics corpus text jekyll-and-hyde.txt`, never retyped. It keeps the curly quotes (`“ ” ’`) and the `_italic_` underscores verbatim. The tokenizer (`\w+`) keeps `_` inside a token, so `_is_` and `is` are different tokens.
  - Each passage is 15–80 tokens and is the smallest passage that answers the question.
  - Each passage occurs once in the document (`golden show` count = 1).
  - No passage comes from lines 1–57 or from line 2584 onward (decision 2).
  - No passage includes a chapter heading. Every heading also appears in the contents list, so a heading inside a passage risks a second match.
  - The golden answer states only what the passage states. Where the passage is a character's speech or a first-person narrative, the answer reports what the text says, not whether the character is right.
- **R4. Lint-clean drafts.** `analytics golden lint --drafts` exits 0 with no waivers. Leakage failures are fixed by rephrasing the question, and containment failures by re-copying or shortening the passage.
- **R5. Review packet**, handed to the owner in chat. For each item it gives:
  - the JSON line;
  - the `golden show ID` output (piped, with `>>> <<<` markers);
  - the chapter the passage comes from;
  - a pre-check against each line of the review checklist in `evals/golden.README.md`, with any doubts stated, and a note that the answer is stated, not inferred.

  The packet also includes the triage table.
- **R6. Owner verdict per item**: accept, rewrite (with the owner's change) or reject. A rejected item gets one replacement draft from another unused chapter, in a second packet. If the second draft is also rejected, feature 9 ships with fewer items and the shortfall is recorded for feature 11. Below 4 items, the floor for feature 11 is not met, and the packet says so.
- **R7. Move, not copy.** Accepted items move to `evals/golden.jsonl` with `provenance: synthetic_reviewed`. `golden.drafts.jsonl` ends empty (0 bytes, as committed).
- **R8. Final checks.** `analytics golden lint` exits 0, and its counts show `jekyll-and-hyde.txt` with 5 answerable items. `make test-analytics` passes, which includes `test_golden_roundtrip.py` over every chunk config in `deploy/config.compose.toml`.
- **R9. Epic row 9** is set to done, with spec `golden-items-jekyll` and plan `—`, after the merge.

### Nice to have

- **N1.** The triage table notes which dropped draft questions could become feature 11 near-miss `unanswerable` candidates (a story detail the book does not state).
- **N2.** If a review-checklist line needs a note for narrative text (for example "stated, not inferred" or verbatim curly quotes and underscores), it goes into `evals/golden.README.md` in the same commit, and the owner approves it.

### Out of scope

- Jekyll `unanswerable` near-miss items: feature 11.
- `multi_doc` items: v2 (Decision 21).
- Any code change to `services/analytics`. If lint or `show` misbehaves, stop and report it as a separate bug; do not work around it in the data.
- Editing the seeds, the feature 7 and 8 items, `evals/questions.jsonl`, `evals/leakage.py` or the corpus files.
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

- **E1. Inferred answer.** Many jh questions invite inference. For example, jh08 asks what happened to Lanyon after "a shocking revelation", but the cause is told only across chapters 6 and 9. Pick a passage that states the answer within one chapter, or drop the question. Never write a golden answer that joins two passages.
- **E2. Passage repeats in the document.** Names and stock phrases repeat ("Mr. Utterson", "the lawyer", "Dr. Jekyll"). `show` reports a count above 1. Widen the passage until it is unique, staying within 80 tokens, or pick another passage. Uniqueness checks are slower here than for Kubernetes or Rust, because the text is about 6 times longer.
- **E3. Leakage hit after paraphrasing.** Lint reports a shared 5-word run, often a fixed term such as "by-street" (9 occurrences) next to a name. Rephrase the question. If the phrase has no plain synonym, pick another passage. Never shorten the leakage n-gram.
- **E4. CRLF and hard wraps.** The extracted text has CRLF line ends and lines wrapped at about 70 characters. Evidence copied across a wrap keeps the `\r\n` in the JSON string. The tokenizer treats it as whitespace, so containment holds, but `show` must still highlight one place. The file has no hyphen at a line end, so hyphen rejoin does not apply.
- **E5. Curly quotes and italics.** Retyping `’` as `'` or dropping `_..._` changes the tokens. `'` and `’` both split words, but a dropped underscore turns `_is_` into `is` and breaks containment. Always copy from `corpus text`.
- **E6. Round-trip failure.** A passage passes containment but fails `test_golden_roundtrip.py`, because a markdown-style separator or `strip_whitespace` changes it across a chunk boundary. Blank lines between paragraphs are the likely cause. Prefer a passage within one paragraph. Do not change the chunk config.
- **E7. Dialogue spread over many short paragraphs.** In THE LAST NIGHT, an answer can span several one-line speeches by Poole and Utterson. That passage may cross many blank lines (E6) or exceed 80 tokens. Prefer narration, or a single speech.
- **E8. Fewer than 5 usable draft questions after triage.** Write new questions from unused chapters. The spread rule (decision 2) wins over reusing jh01–jh10.
- **E9. Id collision** with an existing golden or draft id. Lint catches it, and the item is renamed.

---

## Testing Criteria

### Happy path

- **T1.** `analytics golden lint --drafts` exits 0 with the 5 drafts.
- **T2.** `analytics golden show ID` for each item shows count = 1 and the highlight in the expected chapter.
- **T3.** After the move:
  - `analytics golden lint` exits 0;
  - its counts show 17 items in total, all `synthetic_reviewed`;
  - `jekyll-and-hyde.txt` has 5 answerable items, at least 1 `multi_sentence`;
  - Kubernetes is unchanged at 6 items and Rust at 6.
- **T4.** `make test-analytics` passes, including the golden round-trip over every compose chunk config.
- **T5.** `evals/golden.drafts.jsonl` is 0 bytes. `git diff rag_eval` touches only:
  - `evals/golden.jsonl`;
  - `evals/golden.README.md`, if N2 applied;
  - this spec and the epic row.

### Edge cases

- **T6.** No passage comes from lines 1–57 or 2584 onward, and no passage contains a chapter heading (manual check in the packet, R5).
- **T7.** No 2 new items share a chapter, and at least 1 comes from chapter 9 or 10 (manual check in the packet).
- **T8.** Each golden answer is stated by its passage alone (R3, E1). The packet's pre-check marks this for every item.
- **T9.** Every rejected item has a recorded replacement or a recorded shortfall (R6).

---

## Dependencies

- Features 1–6 and 10a are done: `analytics corpus text`, `golden lint`, `golden show`, the manifest and the round-trip test.
- Feature 8 is merged: `rag_eval` at `0fc6d72` or later.
- `uv sync --group golden` in `services/analytics`, for the reference extractor.
- The owner's review time for one packet, or two if replacements are needed.
