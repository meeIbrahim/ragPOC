# Golden set: authoring workflow

How questions and evidence passages get into `evals/golden.jsonl`. The item schema and the lint
rules are in `services/analytics/README.md`; this file is the human process around them. Commands
run from the repo root as `uv run --project services/analytics analytics ...`, or as
`uv run analytics ...` from `services/analytics`.

## Workflow

1. **Read the document as the parser sees it.** `analytics corpus text kubernetes-pods.md` prints
   the extracted text. Copy evidence from this output, never from the raw file: PDFs extract
   differently from how they look.
2. **Draft** the item in `evals/golden.drafts.jsonl` with `provenance: draft`. Only the drafts file
   accepts that value. Take `doc_hash` from `evals/corpus-manifest.json`.
3. **Lint the draft.** `analytics golden lint --drafts` checks the schema, that each passage is
   contained in its document, the chunker round-trip, and leakage. Fix what it reports. Lint never
   gets a waiver: rephrase the question or shorten the passage.
4. **Show it.** `analytics golden show ID` prints the item with each passage highlighted inside
   about 300 characters of surrounding text (ANSI colour on a terminal, `>>> <<<` markers when
   piped). Every occurrence is listed, so a passage that repeats shows each place.
5. **Review** it against the checklist below, in context.
6. **Move, not copy,** the line from `golden.drafts.jsonl` into `golden.jsonl`, and change
   `provenance` to `human` (you wrote it) or `synthetic_reviewed` (an agent drafted it and you
   reviewed it).
7. **Lint again** without `--drafts`: `analytics golden lint` must exit 0.

Ragas is not used in v1.

## Review checklist

Check each item in context, with `golden show`:

- [ ] The question is answerable from the evidence alone.
- [ ] The golden answer matches the evidence and says nothing beyond it.
- [ ] The evidence is the smallest passage that answers the question, copied from `corpus text`.
- [ ] The question does not reuse the passage's distinctive wording. Lint only catches 5-word runs; the reviewer catches paraphrase.
- [ ] For `unanswerable`: the question is on a corpus topic and no document answers it. Off-topic questions like those in `evals/negatives.jsonl` do not qualify.
- [ ] No passage crosses a PDF page header or a table.
- [ ] Public corpus text only. No client data, hostnames or credentials.

## Guardrail

The corpus and all items are public data only. No client data, device configs, hostnames or
credentials. Indexed text reaches Groq only through `Ask`, which the eval never calls (`Retrieve`
makes no LLM call).

## Mistakes lint catches

- **`provenance: draft` left in the golden file.** The golden file rejects it. Change it to `human` or `synthetic_reviewed` when you move the item.
- **An id in both files after a copy instead of a move.** Lint reports the id as present in both
  files. Delete the line from the drafts file. `show` also warns "id in both files".

## Freeze rule

Once a golden version is frozen, any edit (a question, an answer, a passage, a tag, even the order
of the tags) produces a new golden version. Slice 1b runs stay tied to the golden version they
used, so edits never rewrite old results.

## NIST floor

Spike #10a (2026-12-18) ran `golden lint --drafts` on 5 throwaway passages from
`nist-csf-2.0.pdf`. All 5 passed lint, and the extracted text showed no split words. Lint passes
two kinds of passage that are still bad evidence, so the reviewer must reject them by hand:

- **Passages that cross a page break.** Each page header (`NIST CSWP 29 ... February 26, 2024 <n>`)
  sits inline in the extracted text, so a passage across a page boundary contains it.
- **Passages from a table.** Cells come out line by line. A single cell can look contiguous, but
  rows of the Tier table interleave their two columns.

**NIST floor: 4 items.** Write NIST items from prose passages that stay on one page and are not in a
table. Feature 11 must reach at least this floor. Lint is not loosened to make NIST passages pass.

## Frozen golden version

_To be filled by feature 11: the frozen `golden_version`, the `corpus_hash` it was written
against, and the item counts by type and document._
