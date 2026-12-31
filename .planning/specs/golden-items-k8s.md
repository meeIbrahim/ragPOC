# Spec: golden-items-k8s

**Created**: 2026-12-18
**Status**: done (merge 3d1af71)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-golden-set`, feature 7 (Items: Kubernetes pods)

---

## Problem

Slice 1b needs 20–30 reviewed evidence items to score recipes, and today `evals/golden.jsonl` holds only the 4 seeds. Kubernetes has 1 answerable item (`k8s-static-pod-restart`). The 10 draft questions in `evals/questions.jsonl` (k801–k810) label documents only, not evidence, and several reuse the page's wording, so they would saturate retrieval.

## Goal

`evals/golden.jsonl` gains 4 new reviewed answerable items from `kubernetes-pods.md`, at least 1 of them `multi_sentence`. With the seed, Kubernetes then has 5 answerable items. `analytics golden lint` exits 0, and the chunker round-trip test (`make test-analytics`) passes.

## User Stories

- As the golden-set owner, I want 4 more Kubernetes items drafted, linted and pre-checked by the agent, so that my time goes only on review, which is the critical path.
- As the slice 1b scorer, I want Kubernetes questions that do not reuse the page's distinctive terms and that come from different sections, so that Recall@1 and MRR can tell recipes apart.

---

## Owner decisions (Q&A 2026-12-18)

1. **The seed counts.** `k8s-static-pod-restart` counts toward the "about 5" in the epic brief. Feature 7 adds 4 answerable items, at least 1 `multi_sentence`. k808 is marked "covered by seed" and is not redrafted. `k8s-max-containers` (`unanswerable`) belongs to feature 11's quota.
2. **The agent drafts and the owner reviews.** Items go in with `provenance: synthetic_reviewed`, as the seeds did.
3. **Harder paraphrase plus spread.**
   - Questions avoid the passage's distinctive terms where a plain synonym exists (for example "node agent" for kubelet, "group of containers" for Pod).
   - The 4 items come from 4 different sections of the page. None comes from `## Static Pods`, which the seed already uses.
   - Each passage occurs exactly once in the extracted text (`golden show` count = 1).
4. **One-batch review.**
   - Branch `feature/eval-golden-k8s` from `rag_eval`, in worktree `.worktrees/eval-golden-k8s`.
   - The agent drafts all 4 items and runs `lint --drafts` until it is clean, then hands over one review packet.
   - Accepted items move into `golden.jsonl`, and lint runs clean without `--drafts`.
   - Everything goes in one commit, merged locally into `rag_eval` with `--no-ff`. The merge needs the owner's go.

---

## Requirements

### Must have

- **R1. Triage of k801–k810.** Each draft question gets a recorded verdict: keep, rewrite, drop or covered-by-seed (k808), with a one-line reason. Drops include questions whose only answer needs a code block or YAML, crosses sections, or duplicates another item. The triage table goes in the review packet and in this spec's build notes.
- **R2. 4 drafts** in `evals/golden.drafts.jsonl` with `provenance: draft`, and with `doc_hash` taken from `evals/corpus-manifest.json` (`dbc592a9…7792`).
  - Ids are slugs prefixed `k8s-`, for example `k8s-pod-shared-ip`.
  - Tags are `["kubernetes", <topic>]`.
  - At least 1 item is `multi_sentence`. The rest are `single_fact`.
  - There is no `unanswerable` and no `multi_doc` item.
- **R3. Evidence rules.**
  - Evidence is copied from `analytics corpus text kubernetes-pods.md`, never from the raw file.
  - Each passage is 15–80 tokens and is the smallest passage that answers the question.
  - Each passage occurs once in the document.
  - No passage comes from a code block, a YAML example, Hugo shortcode lines (`{{< … >}}`, `{{% … %}}`) or front matter.
- **R4. Lint-clean drafts.** `analytics golden lint --drafts` exits 0 with no waivers. Leakage failures are fixed by rephrasing the question, and containment failures by re-copying or shortening the passage.
- **R5. Review packet**, handed to the owner in chat. For each item it gives:
  - the JSON line;
  - the `golden show ID` output (piped, with `>>> <<<` markers);
  - the section the passage comes from;
  - a pre-check against each line of the review checklist in `evals/golden.README.md`, with any doubts stated.

  The packet also includes the triage table.
- **R6. Owner verdict per item**: accept, rewrite (with the owner's change) or reject. A rejected item gets one replacement draft from another unused section, in a second packet. If the second draft is also rejected, feature 7 ships with fewer items and the shortfall is recorded for feature 11.
- **R7. Move, not copy.** Accepted items are moved to `evals/golden.jsonl` with `provenance: synthetic_reviewed`. `golden.drafts.jsonl` ends empty (0 bytes, as committed).
- **R8. Final checks.** `analytics golden lint` exits 0, and its counts show Kubernetes with 5 answerable items plus 1 `unanswerable`. `make test-analytics` passes, which includes `test_golden_roundtrip.py` over every chunk config in `deploy/config.compose.toml`.
- **R9. Epic row 7** is set to done, with spec `golden-items-k8s` and plan `—`, after the merge.

### Nice to have

- **N1.** The triage table notes which dropped draft questions could become feature 11 near-miss `unanswerable` candidates.
- **N2.** Any change made to a review-checklist line while tuning it on this first document (the epic expects tuning here) goes into `evals/golden.README.md` in the same commit, and the owner approves it.

### Out of scope

- Kubernetes `unanswerable` near-miss items: feature 11.
- `multi_doc` items: v2 (Decision 21).
- Any code change to `services/analytics`. If lint or `show` misbehaves, stop and report it as a separate bug; do not work around it in the data.
- Editing the 4 seeds, `evals/questions.jsonl`, `evals/leakage.py` or the corpus files.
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

- **E1. Leakage hit after paraphrasing.** Lint reports a shared 5-word run, often a fixed term such as "the same network namespace". Rephrase the question. If the term has no plain synonym, pick another passage. Never shorten the leakage n-gram.
- **E2. Passage repeats in the document.** `show` reports a count above 1, which is common for stock phrases like "Pods in a Kubernetes cluster". Widen the passage until it is unique, staying within 80 tokens, or pick another passage.
- **E3. Round-trip failure.** A passage passes containment but fails `test_golden_roundtrip.py`, because markdown separators or `strip_whitespace` change it across a chunk boundary. Pick a passage that does not span a heading or list boundary. Do not change the chunk config.
- **E4. Markdown markup inside a passage.** Links `[text](url)`, backticks, `_emphasis_` and shortcodes are kept verbatim in the evidence, because extracted text equals the bytes. They normalize away in matching. Prefer prose without shortcodes, and check every marked-up passage with `show`.
- **E5. Fewer than 4 usable draft questions after triage.** Write new questions from unused sections. The spread rule (decision 3) wins over reusing k801–k810.
- **E6. Overlap with the seed or the unanswerable seed.** No new item may cover static-Pod supervision or container count limits. That would duplicate `k8s-static-pod-restart` or make `k8s-max-containers` answerable.
- **E7. `multi_sentence` answer needs inference.** The golden answer must restate what the passage states, nothing beyond it. That rule was already fixed once on the seed (`f435688`).
- **E8. Id collision** with an existing golden or draft id. Lint catches it, and the item is renamed.

---

## Testing Criteria

### Happy path

- **T1.** `analytics golden lint --drafts` exits 0 with the 4 drafts.
- **T2.** `analytics golden show ID` for each item shows count = 1 and the highlight in the expected section.
- **T3.** After the move: `analytics golden lint` exits 0; counts show 8 items in total, Kubernetes 6 (5 answerable, 1 `unanswerable`), at least 1 Kubernetes `multi_sentence`, and all `synthetic_reviewed`.
- **T4.** `make test-analytics` passes, including the golden round-trip over every compose chunk config.
- **T5.** `evals/golden.drafts.jsonl` is 0 bytes, and `git diff rag_eval` touches only `evals/golden.jsonl`, plus `evals/golden.README.md` if N2 applied, plus this spec and the epic row.

### Edge cases

- **T6.** No new passage contains a shortcode, a code fence or YAML (manual check in the packet, R5).
- **T7.** No 2 new items share a `##`/`###` section, and none uses `## Static Pods` (manual check in the packet).
- **T8.** Every rejected item has a recorded replacement or a recorded shortfall (R6).

---

## Dependencies

- Features 1–6 and 10a are done: `analytics corpus text`, `golden lint`, `golden show`, the manifest and the round-trip test.
- `rag_eval` at `3af8c2c` or later, with the 4 seeds merged.
- `uv sync --group golden` in `services/analytics`, for the reference extractor.
- The owner's review time for one packet, or two if replacements are needed.
