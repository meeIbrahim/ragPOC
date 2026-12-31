# Spec: golden-freeze-v1

**Created**: 2026-12-18
**Status**: done (merge 2524af8)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-golden-set`, feature 11 (Unanswerable items, mix check, freeze v1)

---

## Problem

Slice 1b needs a frozen, reviewed golden set to score recipes. After feature 10, `evals/golden.jsonl` holds 22 items, and only 1 of them is `unanswerable` (`k8s-max-containers`). The epic wants 2–4. With a single unanswerable item, the slice 6 abstention checks rest on one Kubernetes question, and three of the four documents have no near-miss item at all. The set is also not frozen yet. The "Frozen golden version" section of `evals/golden.README.md` is still a placeholder, so no run can name the golden version and `corpus_hash` it was scored against.

## Goal

- `evals/golden.jsonl` gains 3 reviewed `unanswerable` near-miss items: one from Rust, one from Jekyll and one from NIST. The set then holds 25 items, 4 of them `unanswerable`, and every corpus document has one.
- `analytics golden lint` exits 0, `make test-analytics` passes, and `analytics corpus verify` reports `corpus ok`.
- The README's "Frozen golden version" section records the frozen `golden_version`, the `corpus_hash` and the item counts by type and by document.
- Epic row 11 is marked done.

## User Stories

- As the golden-set owner, I want each unanswerable draft to come with an absence proof (search terms, hit counts in all 4 documents, closest passage), so that I can confirm "no document answers this" without re-reading 163 KB of Jekyll.
- As the slice 1b/6 scorer, I want one near-miss unanswerable item per document, each on a topic the document covers, so that abstention is tested where retrieval returns plausible but insufficient chunks, not on off-topic questions.
- As anyone reading a 1b result, I want the README to name the frozen golden version and `corpus_hash`, so that I can tie a score to the exact items and corpus it used.

---

## Owner decisions (Q&A 2026-12-18)

1. **3 new unanswerable items, 4 in total.** One each from `rust-ownership.md`, `jekyll-and-hyde.txt` and `nist-csf-2.0.pdf`. With the existing `k8s-max-containers`, every document has one. The set lands at 25 items, the top of the epic's 2–4 range for `unanswerable`.
2. **Accept 15 `single_fact`.** The epic's "roughly 16–20" is a soft target. Every document meets its floor (k8s 5, rust 6, jekyll 5, nist 5 answerable) and `multi_sentence` is at 6, against a minimum of 4. F11 adds no answerable items and promotes no reserve question. The README records the count and notes that it is one under the target.
3. **Docs only, no code.** As in F7–F10, F11 changes no code and adds no tests. The mix check means reading the summary that `golden lint` already prints. The freeze is recorded in `evals/golden.README.md`. The existing freeze rule (any edit produces a new version, and 1b runs stay tied to their version) is the guard.
4. **Agent drafts with an absence proof.** The agent drafts and the owner reviews. Items are marked `provenance: synthetic_reviewed`. Each packet entry carries an absence proof: the key terms searched (including synonyms) in the `analytics corpus text` output of all 4 documents, the hit count per document, and the closest passage, which shows why the item is a near miss. Work goes in one review packet, on branch `feature/eval-golden-freeze` from `rag_eval` (worktree `.worktrees/eval-golden-freeze`). The merge is a local `--no-ff` merge, and only on the owner's go.

### Agent defaults (open for veto)

- **A1. Definition of a near miss.** The document discusses the question's topic, but no document in the corpus states the asked-for fact. Questions that are off-topic (as in `evals/negatives.jsonl`), trick questions, and questions that depend on a false premise do not qualify.
- **A2. Starting candidates.**
  - Rust: the growth factor of a `String`'s capacity when it reallocates (carried from F8). The page covers `String` and its capacity but gives no growth factor.
  - Jekyll: the chemical name of the salt (carried from F9). The text covers the salt and its impurity (`jekyll-impure-salt`) but never names it.
  - NIST: a fact the CSF deliberately leaves open, for example how often an organization must update its Profiles, or a required number of Tiers to reach. The agent picks after the absence search.

  If a candidate fails the absence search or lint, the agent proposes another one on the same document.
- **A3. Golden answer form.** Follow `k8s-max-containers`: "The <document> does not state <fact>." One sentence, with no speculation about the real answer.
- **A4. Ids and tags.** Slug ids with the existing document prefixes (`rust-`, `jekyll-`, `nist-`). Tags are `[<doc tag>, <topic>]`, where the doc tag is `rust`, `jekyll` or `nist`, as on existing items.
- **A5. Absence search.** Search case-insensitively in `analytics corpus text <file>` output, not in the raw files. For NIST, also search split forms: page headers sit inline and some words are split. Any passage that plausibly answers the question drops the candidate. An item that a reader could answer only by inference also counts as answered.
- **A6. Paraphrase.** Questions use the document's topic words, because they must be on-topic. They must not copy a 5-word run from any document. The leakage gate checks `unanswerable` items against every document.

---

## Requirements

### Must have

- 3 new `unanswerable` items in `evals/golden.jsonl`, one per document in decision 1. Each has `evidence: []` and `provenance: synthetic_reviewed`, and follows A3 and A4.
- Drafts go through the README workflow: draft in `evals/golden.drafts.jsonl`, run `golden lint --drafts` and `golden show ID` (it must print "no evidence (reviewer checks the topic)"), review, and move (not copy) into `golden.jsonl`.
- One review packet with, per item: question, golden answer, tags, the absence proof (A5), the lint result and the reviewer checklist line for `unanswerable`.
- Mix check, read from the summary of `analytics golden lint`:
  - type: `single_fact` 15, `multi_sentence` 6, `unanswerable` 4;
  - answerable per document: jekyll 5, kubernetes 5, nist 5, rust 6, so each text document has at least 4 and NIST meets its floor of 4;
  - provenance: `synthetic_reviewed` 25. No `draft` and no `multi_doc`.
- Freeze, after the merge into `rag_eval`:
  - `analytics corpus verify` reports `corpus ok`, and its `corpus_hash` equals the committed manifest's (`fe11986c…0dd2` today). `evals/corpus-manifest.json` is unchanged.
  - Fill the "Frozen golden version" section of `evals/golden.README.md` with: the full `golden_version` as printed by lint, the full `corpus_hash`, the freeze date, the counts by type, by document and by provenance, and a note that `single_fact` is 15, one under the soft target of 16–20 (decision 2).
  - Leave `evals/golden.drafts.jsonl` empty (0 bytes). Do not delete it: `lint --drafts` and `show` default to it.
  - Mark epic row 11 done.
- `make test-analytics` passes, including the chunker round-trip test on the frozen set.

### Nice to have

- The packet lists 1 reserve candidate per document, so a rejection does not need a new search round.
- The README's frozen section lists the unused reserve questions from F7–F10 (k801, k802, k805, k809; ru05–ru07; jh01, jh02, jh07; csf09) as a starting point for slice 6 growth.

### Out of scope

- Any code, test, lint rule or CLI change, including a version-pin test or a mix-check test (decision 3).
- New answerable items, and promoting reserve questions (decision 2).
- `multi_doc` items (Decision 21, v2).
- Changes under `evals/corpus/` or to `evals/corpus-manifest.json`.
- Editing or re-reviewing the existing 22 items.
- Removing the F2–F10 worktrees or branches. Ask the owner separately.
- Pushing `rag_eval` to the remote.

---

## Data Model

No schema change. Files touched: `evals/golden.jsonl` (+3 lines), `evals/golden.drafts.jsonl` (temporary drafts, ends empty), `evals/golden.README.md` (frozen section) and `.planning/epics/rag-eval-golden-set.md` (row 11 status).

Item shape, as on `k8s-max-containers`:

```json
{"id": "rust-…", "question": "…?", "golden_answer": "The Rust ownership chapter does not state ….", "type": "unanswerable", "evidence": [], "tags": ["rust", "…"], "provenance": "synthetic_reviewed"}
```

## API Changes

None.

## UI Changes

None.

---

## Edge Cases

1. **A candidate is answered somewhere unexpected.** For example, a NIST fact appears in the Appendix C glossary, or another document mentions a growth factor. The absence search covers all 4 documents, not just the topic document, so this drops the candidate.
2. **Leakage false positive.** The gate compares each unanswerable question against every document. A natural question may share a 5-word run with the 163 KB Jekyll text. Rephrase the question. There are no waivers (Decision 15 hints show the shared run).
3. **A near-miss that is really off-topic.** If the document barely touches the topic, the item tests nothing a negative would not. The packet's closest passage must show that the document discusses the topic.
4. **A near-miss answerable by inference.** For example, the text implies the answer without stating it. Treat it as answered (A5) and drop it, because a recipe that answers correctly must not be scored as a failure.
5. **NIST split words hide a hit.** A search for the term misses `Cur rent`-style splits and inline page headers. A5 requires searching split forms too.
6. **The owner rejects 1 or 2 items.** Use the packet's reserve candidate, as another review round. If the owner stops, at least 1 new item still gives 2 unanswerable items, which meets the epic floor. The README counts then reflect the actual total.
7. **Corpus drift before freeze.** If `corpus verify` fails or `corpus_hash` differs from the manifest, stop and report. Do not run `manifest --update` inside F11.
8. **Version recorded from the wrong tree.** The `golden_version` must come from lint run on `rag_eval` after the merge. A value from the worktree before a late edit is not acceptable. Recompute it after any change, even a reordering of tags.
9. **Copy instead of move.** Lint reports an id that is present in both files. The drafts file must end at 0 bytes.

---

## Testing Criteria

### Happy path

- `analytics golden lint --drafts` exits 0 on the 3 drafts before they are moved.
- `analytics golden show <id>` prints "no evidence (reviewer checks the topic)" for each new id.
- After the merge, on `rag_eval`, `analytics golden lint` exits 0, and its summary shows `unanswerable 4`, `single_fact 15`, `multi_sentence 6`, `synthetic_reviewed 25` and `(no evidence) 4`.
- `make test-analytics` passes, with the same test count as after F10 (604), because no tests are added.
- `analytics corpus verify` prints `corpus ok (4 documents)` and the manifest's `corpus_hash`.
- The `golden_version` in the README equals the lint output character for character, and the `corpus_hash` equals the `corpus verify` output.
- `evals/golden.drafts.jsonl` is 0 bytes, and `git diff rag_eval~1 -- evals/corpus evals/corpus-manifest.json` is empty.

### Edge cases

- Every packet entry carries an absence proof covering all 4 documents, with hit counts and the closest passage (edge cases 1, 3, 5).
- No new question shares a 5-word run with any document (lint, edge case 2).
- No id appears in both files (lint, edge case 9).
- If an item is rejected, the README counts match the final file (edge case 6).

---

## Dependencies

- Features 7, 8, 9 and 10 are done. `rag_eval` is at `1a2d2d9` with 22 items and `golden_version` `5cd3ac2b…1483`.
- The `analytics` CLI from F2, F4, F5 and F6: `corpus text`, `corpus verify`, `golden lint [--drafts]` and `golden show`.
- The committed `evals/corpus-manifest.json` (`corpus_hash` `fe11986c…0dd2`).
- Owner review time: one packet of 3 items, plus reserves if needed.
