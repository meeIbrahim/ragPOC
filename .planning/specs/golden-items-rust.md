# Spec: golden-items-rust

**Created**: 2026-12-18
**Status**: done (merge 0fc6d72)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-golden-set`, feature 8 (Items: Rust ownership)

---

## Problem

Slice 1b needs 20–30 reviewed evidence items to score recipes. After feature 7, `evals/golden.jsonl` holds 8 items, and Rust has only the 2 seeds (`rust-drop-call`, `rust-ownership-rules`). The 10 draft questions in `evals/questions.jsonl` (ru01–ru10) label documents only, not evidence. Two of them (ru01, ru02) repeat what the `rust-ownership-rules` seed already covers. Rust is about 30 chunks at `chunk_size=1000`, so items that reuse the page's wording or cluster in one section would saturate retrieval (Decision 14).

## Goal

`evals/golden.jsonl` gains 4 new reviewed answerable items from `rust-ownership.md`, at least 1 of them `multi_sentence`. With the 2 seeds, Rust then has 6 answerable items. `analytics golden lint` exits 0, and the chunker round-trip test (`make test-analytics`) passes.

## User Stories

- As the golden-set owner, I want 4 more Rust items drafted, linted and pre-checked by the agent, so that my time goes only on review, which is the critical path.
- As the slice 1b scorer, I want Rust questions that do not reuse the page's distinctive terms, that come from different sections, and that use prose rather than code, so that Recall@1 and MRR can tell recipes apart and code-token normalization does not distort coverage.

---

## Owner decisions (Q&A 2026-12-18)

1. **4 new items, total 6.** The 2 seeds count toward Rust's total. Feature 8 adds 4 answerable items, at least 1 `multi_sentence`. This is one more than the epic's "about 5", as a buffer for feature 11's mix check. ru01 and ru02 are marked "covered by seed" and are not redrafted.
2. **Stack and Heap sidebar allowed, at most 1 item.** The sidebar (lines 22–80) is a blockquote, so each evidence line keeps its `> ` prefix verbatim. The agent confirms the passage with `golden show` and the round-trip test.
3. **Spread and paraphrase as in feature 7.**
   - Questions avoid the passage's distinctive terms where a plain synonym exists (for example "make an independent copy of the heap data" for `clone`, "leaves the block" for "goes out of scope").
   - The 4 items come from 4 different sections. The sections are: the Stack and Heap sidebar, `### Variable Scope`, `### The String Type`, the body of `### Memory and Allocation` before its first `####`, each `####` subsection (Move, Scope and Assignment, Clone, Copy), `### Ownership and Functions` and `### Return Values and Scope`.
   - No item comes from `### Ownership Rules` or from the body of `### Memory and Allocation` (lines 180–239). The seeds use those.
   - Each passage occurs exactly once in the extracted text (`golden show` count = 1).
   - Prose only. No code fences, `<Listing>` tags, `{{#rustdoc_include}}` lines, compiler error output or image tags.
4. **Same process as feature 7.**
   - Branch `feature/eval-golden-rust` from `rag_eval`, in worktree `.worktrees/eval-golden-rust`.
   - The agent drafts all 4 items and runs `lint --drafts` until it is clean, then hands over one review packet that includes the ru01–ru10 triage table.
   - Accepted items move into `golden.jsonl` with `provenance: synthetic_reviewed`, and lint runs clean without `--drafts`.
   - Everything goes in one commit, merged locally into `rag_eval` with `--no-ff`. The merge needs the owner's go.

---

## Requirements

### Must have

- **R1. Triage of ru01–ru10.** Each draft question gets a recorded verdict: keep, rewrite, drop or covered-by-seed (ru01, ru02), with a one-line reason. Drops include questions whose only answer is in a code block or compiler output, crosses sections, falls in an excluded section, or duplicates another item. The table goes in the review packet and in this spec's build notes.
- **R2. 4 drafts** in `evals/golden.drafts.jsonl` with `provenance: draft`, and with `doc_hash` taken from `evals/corpus-manifest.json` (`873724c6…c0ba`).
  - Ids are slugs prefixed `rust-`, for example `rust-move-invalidates`.
  - Tags are `["rust", <topic>]`.
  - At least 1 item is `multi_sentence`. The rest are `single_fact`.
  - There is no `unanswerable` and no `multi_doc` item.
- **R3. Evidence rules.**
  - Evidence is copied from `analytics corpus text rust-ownership.md`, never from the raw file.
  - Each passage is 15–80 tokens and is the smallest passage that answers the question.
  - Each passage occurs once in the document.
  - No passage comes from an excluded section or contains excluded markup (decision 3).
  - Inline code spans in prose (for example `` `String` ``, `` `clone` ``) are allowed and kept verbatim. `String::from` normalizes to `string`, `from`, so every passage with inline code is checked with `show`.
  - At most 1 passage comes from the Stack and Heap sidebar.
- **R4. Lint-clean drafts.** `analytics golden lint --drafts` exits 0 with no waivers. Leakage failures are fixed by rephrasing the question, and containment failures by re-copying or shortening the passage.
- **R5. Review packet**, handed to the owner in chat. For each item it gives:
  - the JSON line;
  - the `golden show ID` output (piped, with `>>> <<<` markers);
  - the section the passage comes from;
  - a pre-check against each line of the review checklist in `evals/golden.README.md`, with any doubts stated.

  The packet also includes the triage table.
- **R6. Owner verdict per item**: accept, rewrite (with the owner's change) or reject. A rejected item gets one replacement draft from another unused section, in a second packet. If the second draft is also rejected, feature 8 ships with fewer items and the shortfall is recorded for feature 11.
- **R7. Move, not copy.** Accepted items move to `evals/golden.jsonl` with `provenance: synthetic_reviewed`. `golden.drafts.jsonl` ends empty (0 bytes, as committed).
- **R8. Final checks.** `analytics golden lint` exits 0, and its counts show Rust with 6 answerable items. `make test-analytics` passes, which includes `test_golden_roundtrip.py` over every chunk config in `deploy/config.compose.toml`.
- **R9. Epic row 8** is set to done, with spec `golden-items-rust` and plan `—`, after the merge.

### Nice to have

- **N1.** The triage table notes which dropped draft questions could become feature 11 near-miss `unanswerable` candidates (a Rust ownership detail the page does not state).
- **N2.** If a review-checklist line needs a Rust-specific note (for example on inline code or blockquote prefixes), it goes into `evals/golden.README.md` in the same commit, and the owner approves it.

### Out of scope

- Rust `unanswerable` near-miss items: feature 11.
- `multi_doc` items: v2 (Decision 21).
- Any code change to `services/analytics`. If lint or `show` misbehaves, stop and report it as a separate bug; do not work around it in the data.
- Editing the seeds, the feature 7 items, `evals/questions.jsonl`, `evals/leakage.py` or the corpus files.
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

- **E1. Leakage hit after paraphrasing.** Lint reports a shared 5-word run, often a fixed term such as "goes out of scope" or "the stack and the heap". Rephrase the question. If the term has no plain synonym, pick another passage. Never shorten the leakage n-gram.
- **E2. Passage repeats in the document.** `show` reports a count above 1. Rust repeats stock phrases ("goes out of scope", "on the heap", "a `String`"), and repeated headings already misplaced chunks in the feature 5 spike ("The String Type"). Widen the passage until it is unique, staying within 80 tokens, or pick another passage.
- **E3. Inline code normalization.** `String::from`, `s1` and `"hello"` normalize to plain tokens, so a passage heavy with inline code can fall below 15 tokens, or match text elsewhere. Count tokens with lint, and confirm with `show` that only one place is highlighted.
- **E4. Blockquote prefixes.** A sidebar passage keeps `> ` at the start of each line, verbatim from `corpus text`. If lint or the round-trip test fails because of the prefix, pick a passage from another section; do not strip the markers.
- **E5. Round-trip failure.** A passage passes containment but fails `test_golden_roundtrip.py`, because markdown separators or `strip_whitespace` change it across a chunk boundary. Pick a passage that does not span a heading, list or code-block boundary. Do not change the chunk config.
- **E6. Overlap with the seeds.** No new item may ask who owns a value, how many owners it has, when a value is dropped, or how `drop` returns memory. Those duplicate `rust-ownership-rules` or `rust-drop-call`.
- **E7. `multi_sentence` answer needs inference.** The golden answer restates what the passage states and nothing beyond it, the rule fixed on the seed in `f435688`. The move section invites inferred claims ("s1 is invalid, so no double free"); state only what the passage says.
- **E8. Fewer than 4 usable draft questions after triage.** Write new questions from unused sections. The spread rule (decision 3) wins over reusing ru01–ru10.
- **E9. Id collision** with an existing golden or draft id. Lint catches it, and the item is renamed.

---

## Testing Criteria

### Happy path

- **T1.** `analytics golden lint --drafts` exits 0 with the 4 drafts.
- **T2.** `analytics golden show ID` for each item shows count = 1 and the highlight in the expected section.
- **T3.** After the move: `analytics golden lint` exits 0; counts show 12 items in total, Rust 6 answerable (at least 2 `multi_sentence`, counting the seed), Kubernetes unchanged at 6, and all `synthetic_reviewed`.
- **T4.** `make test-analytics` passes, including the golden round-trip over every compose chunk config.
- **T5.** `evals/golden.drafts.jsonl` is 0 bytes, and `git diff rag_eval` touches only `evals/golden.jsonl`, plus `evals/golden.README.md` if N2 applied, plus this spec and the epic row.

### Edge cases

- **T6.** No new passage contains a code fence, `<Listing>`, `{{#rustdoc_include}}`, compiler output or an image tag (manual check in the packet, R5).
- **T7.** No 2 new items share a section as defined in decision 3, none comes from `### Ownership Rules` or the body of `### Memory and Allocation`, and at most 1 comes from the sidebar (manual check in the packet).
- **T8.** No new item overlaps a seed topic (E6).
- **T9.** Every rejected item has a recorded replacement or a recorded shortfall (R6).

---

## Dependencies

- Features 1–6 and 10a are done: `analytics corpus text`, `golden lint`, `golden show`, the manifest and the round-trip test.
- Feature 7 is merged: `rag_eval` at `3d1af71` or later.
- `uv sync --group golden` in `services/analytics`, for the reference extractor.
- The owner's review time for one packet, or two if replacements are needed.
