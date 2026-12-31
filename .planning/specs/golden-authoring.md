# Spec: golden-authoring

**Created**: 2026-12-17
**Status**: done (merge f00ad74)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-golden-set`, feature 6 (Authoring workflow, review checklist and seed items)

---

## Problem

Lint (feature 5) rejects items that break mechanical rules, but it cannot tell a reviewer whether an item is *right*: whether the question is answerable from the evidence alone, whether the answer says more than the passage, whether the question paraphrases rather than copies. Judging that needs the passage seen in its surrounding extracted text, and there is no tool for it. There is also no written workflow or review checklist, and `evals/golden.jsonl` is empty, so the draft → lint → review → move loop has never run end to end. Features 7–11 (20–30 items, the epic's critical path) would start without a tested loop.

## Goal

- `analytics golden show ID` prints any item from the golden or drafts file with every evidence passage highlighted inside its extracted-text context, using the same token matching as lint.
- `evals/golden.README.md` documents the workflow, the review checklist and the guardrail.
- Four reviewed seed items sit in `evals/golden.jsonl`, and `lint` exits 0 on it. This proves the loop works and gives the first non-empty golden version.

Success is measurable: `show` passes the approved test list; `lint` exits 0 with 4 items (2 `single_fact`, 1 `multi_sentence`, 1 `unanswerable`), all `synthetic_reviewed`; the chunker round-trip test passes on them.

## User Stories

- As the **reviewer** (Ibrahim), I want to run `show k8s-001` and see each passage highlighted in about 300 characters of surrounding extracted text, so I can judge the item in context without opening the document.
- As a **drafting agent**, I want a written workflow and checklist, so the drafts I produce already meet the review bar and the reviewer only reviews.
- As the **reviewer**, I want lint and `show` to agree on where a passage is, so "lint passes" never sits next to "show: not found".

## Owner decisions (2026-12-17)

1. **Build split around spike #10a.** Spec all of F6 now. **Part 1** (`show`, README, checklist) builds right away. **Part 2** (seed items) starts only after spike #10a has run (Decision 19: no authoring before the spike). #10a needs only lint, so it can run in parallel with Part 1.
2. **Token-aligned passage location.** `show` tokenizes the extracted text with the same normalization as `matcher.normalize`, keeping each token's character span in the original text. It finds passages with `matcher.containment` and highlights from the first matched token's start to the last one's end. A passage lint calls contained is always found by `show`, and the reverse. The not-found message is "not contained, run lint" (replaces the brief's "not found verbatim").
3. **Seed mix.** Four seeds: 2 `single_fact` (one Kubernetes, one Rust), 1 `multi_sentence`, 1 `unanswerable`. No `multi_doc` (Decision 21). Seeds count toward the ~5 per document in F7/F8 and toward the 2–4 `unanswerable` in F11.
4. **Seed authorship.** The agent drafts all four into `evals/golden.drafts.jsonl` (`provenance: draft`), starting from `evals/questions.jsonl` where a question fits. Ibrahim reviews each with `show`. Accepted items move to `evals/golden.jsonl` as `synthetic_reviewed`. This tests the agent-draft path that features 7–10 will mostly use.
5. **Drift check in `show`.** `show` checks only the documents the item cites: their file bytes against the manifest `doc_hash`, and the installed parser version against the manifest's. A mismatch exits 2 with "corpus drift, run `analytics corpus verify`". No full `corpus verify`.

## Agent defaults (owner may veto)

- **A1 Context width.** About 300 characters before and 300 after each occurrence, widened to the nearest whitespace so no word is cut. `…` marks truncation; none at document start or end.
- **A2 Highlight.** On a TTY: ANSI reverse video. Piped, or `NO_COLOR` set: `>>>passage<<<` markers. No `--color` flag in v1.
- **A3 Both files always searched.** `show` reads `evals/golden.jsonl` (missing → exit 2, Decision 17) and `evals/golden.drafts.jsonl` (missing → treated as empty, no message). `--golden`, `--drafts`, `--corpus`, `--manifest` override paths, same resolution as lint.
- **A4 Lenient parse.** Both files are parsed with `allow_draft=True`, so a `draft` item left in the golden file still shows (with a stderr warning: "provenance 'draft' in the golden file, run lint"). Problems on other lines are ignored. If the id is found on a line that fails the schema, exit 1: "`<file>:<line> <id>` fails the schema, run lint".
- **A5 Same id in both files.** Show both, each headed by its file and line, with a stderr warning "id in both files, move do not copy". Exit 0.
- **A6 Exit codes.** 0: item shown and every passage contained (warnings allowed). 1: unknown id, schema failure for that item, or any passage not contained (everything else still printed). 2: usage, missing golden file, missing `golden` dependency group, missing manifest, `doc_hash` not in the manifest, or drift.
- **A7 Unknown id.** Exit 1 with up to 3 closest ids across both files (`difflib.get_close_matches`, default cutoff). If none are close: "no similar ids".
- **A8 Span function lives in `analytics.matcher`.** New `normalize_spans(text) -> list[tuple[str, int, int]]`. Its token list must equal `normalize(text)` for every input. `normalize` itself does not change, so `MATCHER_VERSION` stays `"1"`.
- **A9 Output to stdout, warnings to stderr,** matching the other commands. Each document's text is extracted once per run.

## Requirements

### Must have

**Part 1 — tool and docs**

- R1 `analytics golden show ID` registered under the `golden` group, with flags per A3.
- R2 Header: id, `file:line`, type, provenance, tags; then `Q:` question and `A:` golden answer.
- R3 For each `evidence[i]`: the document name (manifest `path`), the occurrence count, then each occurrence as `[n/total]` with context (A1) and highlight (A2).
- R4 `unanswerable` with no evidence prints "no evidence (reviewer checks the topic)".
- R5 A passage not contained prints "not contained, run lint" under its `evidence[i]` heading, then exit 1 (A6).
- R6 `normalize_spans` per A8; highlight boundaries come from it (decision 2).
- R7 Drift check per decision 5.
- R8 `evals/golden.README.md` covers:
  - The workflow: `corpus text` → draft into `golden.drafts.jsonl` (`provenance: draft`) → `lint --drafts` → `show` → review against the checklist → **move** (not copy) into `golden.jsonl`, setting provenance to `human` or `synthetic_reviewed` → `lint`.
  - The review checklist from the epic brief, verbatim in meaning: answerable from evidence alone; answer says nothing beyond it; smallest passage, copied from `corpus text`; no reuse of distinctive wording (lint only catches 5-word runs); `unanswerable` is on a corpus topic and no document answers it (not like `evals/negatives.jsonl`); no passage crosses a PDF page header or table; public corpus text only, no client data, hostnames or credentials.
  - Mistakes lint catches: `provenance: draft` left in the golden file; an id in both files after a copy instead of a move.
  - Freeze rule: any edit after freeze yields a new golden version, and 1b runs stay tied to the version they used.
  - A placeholder section for the NIST floor (filled by #10a) and for the frozen golden version, `corpus_hash` and counts (filled by F11).
- R9 `services/analytics/README.md` gains a short `show` section and links to `evals/golden.README.md`.

**Part 2 — seeds (after #10a)**

- R10 Four seed drafts per decision 3, drafted per decision 4, each passing `lint --drafts`.
- R11 Ibrahim reviews each with `show`. Accepted items move to `evals/golden.jsonl` as `synthetic_reviewed`; rejected ones are rewritten or replaced until four are accepted.
- R12 `lint` exits 0 on the golden file; its printed golden version is recorded in the build notes (not in the README, which F11 owns). The drafts file is left empty.
- R13 The chunker round-trip pytest passes on the four items.

### Nice to have

- `show --all` to page through every draft. (Not in v1 unless trivial.)

### Out of scope

- Item batches for features 7–11, NIST items, the #10a spike itself.
- `multi_doc` items (Decision 21), Ragas (Decision 8), `golden promote`, `golden stats --check`.
- Any lint rule or matcher behaviour change. `normalize` and `MATCHER_VERSION` stay as they are.
- Any change under `evals/corpus/`, to `rag-service`, protos, center or the web UI.
- A `--color` flag, a lint text cache (v2).

## Data Model

None. No database. Files only: `evals/golden.drafts.jsonl` (created by Part 2, left empty), `evals/golden.jsonl` (4 items after Part 2), `evals/golden.README.md` (new). The item schema is unchanged (feature 4).

## API Changes

No HTTP or gRPC. One CLI command:

```
analytics golden show ID [--golden PATH] [--drafts PATH] [--corpus DIR] [--manifest PATH]
```

Example (piped):

```
k8s-001  golden.jsonl:1  single_fact  synthetic_reviewed  tags: pods, lifecycle
Q: What happens to a Pod's containers when its node fails?
A: ...
evidence[0]  kubernetes-pods.md  1 occurrence
  [1/1] …node. Pods are designed as relatively ephemeral, disposable entities. >>>When a Pod
        gets created ... is scheduled to run on a Node<<<. The Pod remains on that node until…
```

Unanswerable:

```
k8s-u01  golden.drafts.jsonl:4  unanswerable  draft  tags: pods
Q: ...
A: ...
no evidence (reviewer checks the topic)
```

## UI Changes

Terminal output only, as above. No web UI.

## Edge Cases

1. **Passage joined across markdown line breaks** (author replaced `\n` with a space): found through token alignment, highlight spans the original line break.
2. **Hyphen rejoined across a line break** (`Cur-\nrent` in NIST): one token; its span covers the raw `Cur-\nrent` and the highlight includes both parts.
3. **NFKC-changed characters** (ligature `ﬁ`, full-width letters): spans index the original text, so the highlight boundary does not shift.
4. **Passage occurs twice** (repeated heading or phrase): both shown, `[1/2]` and `[2/2]`.
5. **Overlapping occurrences** of a self-similar passage: each occurrence is listed; highlights are per occurrence block, never merged.
6. **Passage at the very start or end of the document:** no `…` on that side.
7. **Passage not contained:** "not contained, run lint", rest still printed, exit 1.
8. **Same id in both files:** both shown, warning, exit 0 (A5).
9. **`provenance: draft` in the golden file:** shown with a warning (A4).
10. **Id on a schema-failing line:** exit 1 with file, line, "run lint" (A4).
11. **Unknown id:** exit 1 plus up to 3 close ids (A7).
12. **Drafts file missing:** treated as empty. **Golden file missing:** exit 2.
13. **Cited document changed or parser bumped:** exit 2, "corpus drift, run `analytics corpus verify`".
14. **`doc_hash` not in the manifest:** exit 2 naming the hash (lint also reports it).
15. **`golden` group not installed:** exit 2 with "run `uv sync --group golden`", as `corpus text` does.
16. **Seed fails lint repeatedly** (e.g. leakage on the `unanswerable` against Jekyll): rephrase per the hint; no waiver (Decision 18).

## Testing Criteria

TDD per section 0.4: Ibrahim approves this list before any test code is written. Tests are written first, seen failing, never weakened.

**N — `normalize_spans`**
- N1 Tokens equal `normalize(text)` on each of the 4 real corpus documents.
- N2 Tokens equal `normalize` on targeted inputs: ligature, full-width, casefold expansion (`ß`), soft hyphen, hyphen + line break, Unicode dashes U+2010/U+2011, CRLF.
- N3 Every span satisfies `0 ≤ start < end ≤ len(text)`, spans are increasing and non-overlapping.
- N4 A hyphen-rejoined token's span covers both raw parts.
- N5 A ligature token's span covers exactly the ligature character(s) in the original.

**S — lookup**
- S1 Id in golden file shown with `golden.jsonl:<line>`.
- S2 Id in drafts file shown with `golden.drafts.jsonl:<line>`.
- S3 Id in both files: both shown, warning on stderr, exit 0.
- S4 Unknown id: exit 1, up to 3 close ids; "no similar ids" when none are close.
- S5 Drafts file missing: golden item still shown, no message.
- S6 Golden file missing: exit 2.
- S7 `draft` provenance in golden file: shown, warning.
- S8 Id on a schema-failing line: exit 1 with file and line.
- S9 Malformed JSON on another line does not stop a valid item from showing.

**H — highlight and context**
- H1 Single occurrence: highlight boundaries match the passage's first and last token spans.
- H2 Passage joined across a markdown line break is found and highlighted (decision 2).
- H3 Two occurrences: both printed with `[1/2]`, `[2/2]`.
- H4 Context is about 300 chars each side, widened to whitespace, `…` only where truncated.
- H5 Passage at document start and at document end: no `…` on that side.
- H6 Piped / `NO_COLOR`: `>>> <<<` markers, no ANSI bytes. TTY: ANSI codes, no markers.
- H7 Not contained: "not contained, run lint", other passages still printed, exit 1.
- H8 `unanswerable` with no evidence: "no evidence (reviewer checks the topic)", exit 0.
- H9 Agreement: for every passage in a fixture set, `show` finds it if and only if `matcher.containment` reports it contained.

**D — drift and setup**
- D1 Cited document bytes differ from manifest: exit 2, drift message.
- D2 Parser version differs: exit 2, drift message.
- D3 An uncited document has drifted: no error (only cited docs are checked).
- D4 `doc_hash` not in manifest: exit 2 naming it.
- D5 Missing manifest: exit 2.

**C — CLI**
- C1 `analytics golden show --help` lists the flags; `golden show` with no id exits 2.
- C2 Each cited document is extracted once per run (extractor call count).

**K — docs and seeds**
- K1 `evals/golden.README.md` exists and contains the workflow, all 7 checklist items, the two lint-caught mistakes, the freeze rule, and the NIST-floor and freeze placeholders (checked by a test reading headings/keywords).
- K2 (Part 2) `lint` exits 0 on `evals/golden.jsonl` with exactly 4 items: 2 `single_fact`, 1 `multi_sentence`, 1 `unanswerable`, all `synthetic_reviewed`; Kubernetes and Rust each cited at least once.
- K3 (Part 2) The existing chunker round-trip pytest passes on the 4 items.
- K4 (Part 2) `evals/golden.drafts.jsonl` is empty.

Happy path: S1, H1, H8, K2. Edge cases: N2, N4, H2, H3, H7, S3, S4, D1–D3.

## Dependencies

- Feature 5 (`golden-lint`): done (`023f242`). Provides lint, `parse_golden`, `matcher.containment`, the extractor wrapper, path resolution and the committed empty `evals/golden.jsonl`.
- Spike #10a: **blocks Part 2 only** (decision 1).
- `golden` dependency group (rag-service path dependency) for extraction.
- Ibrahim's review time for Part 2 (critical path).
- Branch: `feature/eval-golden-authoring` from `rag_eval` (trunk rule).
