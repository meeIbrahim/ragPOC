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

Golden set v1 was frozen by feature 11 (golden-freeze-v1) on 2026-12-22 with 25 items.

- `golden_version`: `8aee0f4038f0dc61b8393ac261d3becd73a688f3ec3a16c21eaf2c6699b155ad`
- `corpus_hash`: `fe11986cf5aebff845e5dd584130b3f59938c7a05bf9bc82179b7b36efa90dd2`

Both values come from `analytics golden lint` and `analytics corpus verify`. If either tool prints
a different value, the golden file or the corpus has changed since the freeze, and run results are
not comparable with runs on v1.

| By type | Count |
|---|---|
| `single_fact` | 15 |
| `multi_sentence` | 6 |
| `unanswerable` | 4 |

| By document | Count |
|---|---|
| `jekyll-and-hyde.txt` | 5 |
| `kubernetes-pods.md` | 5 |
| `nist-csf-2.0.pdf` | 5 |
| `rust-ownership.md` | 6 |
| no evidence (`unanswerable`) | 4 |

| By provenance | Count |
|---|---|
| `synthetic_reviewed` | 25 |

The 4 `unanswerable` items cover one topic per document: `k8s-max-containers`,
`rust-string-growth-factor`, `jekyll-salt-chemical-name` and `nist-csf-1-1-release-year`. Each is a
near miss. The document discusses the topic but does not state the fact. Two-pass absence searches
(raw and with whitespace removed) over all 4 documents back each one.

`single_fact` is 15, one under the soft target of 16–20. This was accepted, and no reserve item was
promoted to reach the target.

Unused reserve questions, for a later version:

- Kubernetes: k801, k802, k805, k809 (draft questions not taken in feature 7).
- Rust: ru05, ru06, ru07 (Move section, whose cap of 1 item is used). Unanswerable: the starting
  capacity of `String::new()`.
- Jekyll and Hyde: jh01, jh02 (chapter 1), jh07 (chapter 8, Poole). Unanswerable: what the salt cost.
- NIST: csf09 (section 5.2). Unanswerable: whether an organization can be certified against the CSF.
