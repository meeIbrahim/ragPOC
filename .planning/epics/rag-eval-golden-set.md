# Epic: rag-eval-golden-set

**Created**: 2026-12-16
**Status**: done (features 1-11, v1 frozen, last merge 2524af8, 2026-12-22)
**Owner**: Muhammad Ibrahim
**Source**: `docs/rag-eval-prd.md` rev 3.1, "Golden set" in section 11 (authored in parallel with slice 1a). Also E1, E2, E3, E7, E10 (3.2), 6.6, 7.1, Q9, Q10 and section 0.
**Related epics**: `rag-eval-retrieval-e2e` (slices 1b and later) reuses the code built here; see "Dependency note" below.

> Updated 2026-12-16: all open questions decided; see the Decisions section. PRD now rev 3.1.
> Updated 2026-12-17: think session (pre-mortem, CLI walk-through, final cut) added Decisions 13–21. NIST spike moved before authoring; `multi_doc` items, the duplicate-passage warning and the difficulty probe moved to v2.

---

## Why

Slice 1b cannot score a recipe without a golden set, and the existing `evals/questions.jsonl` only labels documents, not evidence. It scored 40/40, so it cannot tell recipes apart. This epic produces 20–30 reviewed evidence items over the existing `evals/corpus`, plus the tools that keep bad labels out: the golden item schema, the normalization and coverage matcher, the corpus manifest and `lint`. Authoring runs in parallel with slice 1a, so 1b starts with a ready, lint-clean golden set and a matcher it can reuse.

---

## Success Criteria

- [x] `evals/golden.jsonl` holds 20–30 reviewed items (`provenance: human` or `synthetic_reviewed`) and `lint` exits 0 on it. The mix includes `single_fact`, `multi_sentence` and `unanswerable` items. `multi_doc` items are v2 (Decision 21); lint still enforces the `multi_doc` rule.
- [x] Every answerable item's evidence reaches coverage 1.0 in its own document's text, as extracted by `rag.adapters.parsers`.
- [x] The chunker round-trip test passes on the frozen golden set for every chunk config in compose (Decision 13).
- [x] The corpus manifest is committed with `path`, `doc_hash`, `source_url`, `license` and `title` and `text_sha256` per document, plus the reference parser version. The `corpus_hash` and golden version are computed from the files, not stored in them.
- [x] The matcher passes the approved test-case list. The list includes a passage split across two chunks (coverage 1.0 over the union) and a long chunk that shares the passage's vocabulary but not its text (coverage below τ, which starts at 0.8).
- [ ] The NIST spike (Decision 19) ran before any item was authored, and NIST items were written only after lint passed on NIST passages. *Open (2026-12-31): spike recorded in `evals/golden.README.md`, but the floor and the first seed items landed in one commit (`bfb2d7e`), so git cannot show the order; owner to confirm.*

---

## Features

| # | Feature | Status | Spec | Plan | Depends On | Effort |
|---|---------|--------|------|------|------------|--------|
| 1 | Analytics package scaffold (lint scope only) | done | `analytics-scaffold` | `analytics-scaffold` | — | S (0.5–1 d) |
| 2 | Corpus manifest and extracted-text tool (+ README table restructure, `--update`) | done | `corpus-manifest` | `corpus-manifest` | #1 | S (1–1.25 d) |
| 3 | Normalization and coverage matcher | done | `coverage-matcher` | `coverage-matcher` | #1 | M (1.5–2 d) |
| 4 | Golden item schema, loader and golden version | done | `golden-schema` | `golden-schema` | #1 | S (1 d) |
| 5 | `lint` CLI (+ mismatch hints, chunker round-trip test) | done | `golden-lint` | `golden-lint` | #2, #3, #4 | M (2–2.75 d) |
| 6 | Authoring workflow, review checklist and seed items | done | `golden-authoring` | `golden-authoring` | #5, #10a | M (1–1.5 d) |
| 7 | Items: Kubernetes pods | done | `golden-items-k8s` | — | #6 | M (1–1.5 d) |
| 8 | Items: Rust ownership | done | `golden-items-rust` | `golden-items-rust` | #6 | M (1–1.5 d) |
| 9 | Items: Jekyll and Hyde | done | `golden-items-jekyll` | `golden-items-jekyll` | #6 | M (1.5 d) |
| 10a | NIST spike: lint on 3–5 candidate passages, set NIST floor | done | — | — | #5 | S (0.25–0.5 d) |
| 10 | NIST PDF items | done | `golden-items-nist` | `golden-items-nist` | #6, #10a, after #7–#9 | M–L (1.5–2.5 d) |
| 11 | Unanswerable items, mix check, freeze v1 | done | `golden-freeze-v1` | `golden-freeze-v1` | #7, #8, #9, #10 | S (1 d) |

Total: about 14–18 working days (was 13–17; the think session on 2026-12-17 added about 1.25 days and removed about 0.5). Features 1–6 and 10a are code and spike and take about 8–9.5 days. Features 7–11 are authoring and review and take about 6–8 days.

Features 2, 3 and 4 can run in parallel after #1. Feature 10a runs right after #5, before any authoring, so a weak NIST result is known around day 8, not day 15. Features 7, 8 and 9 can run in any order. Ibrahim's review time is the critical path: every item is read in context before it enters the golden file.

Effort for features 7–10 covers reading the document, choosing passages, drafting about 5 items, fixing lint failures and reviewing each item in context. Expect the first document (#7) to take longest, because the checklist gets tuned on it.

---

## Feature Briefs

### Feature 1: Analytics package scaffold (lint scope only)
Create `services/analytics` as a uv project on Python 3.13, with package `analytics`, pytest and a CLI entry point (`uv run analytics ...`). Add only what lint needs: no store, no gRPC, no HTTP. `rag-service` is a path dependency in a separate dependency group (`golden`), so lint uses the same reference extractor as the recipes (Decision 4). Add a `make` target that runs the analytics tests. Slice 1b extends this package. It does not create a second one.

### Feature 2: Corpus manifest and extracted-text tool
`analytics corpus manifest` writes `evals/corpus-manifest.json`. It records `path`, `doc_hash` (SHA-256 of the file bytes), `source_url`, `license` and `title` per document, plus the reference parser version (Decision 5). `title`, `source_url` and `license` come from `evals/corpus/README.md`, whose table is first restructured to `File | Title | Source URL | Licence` (Decision 20). The parser version comes from `rag.core.fingerprint.parser_version()`, imported, not reimplemented. The `corpus_hash` is the SHA-256 of the manifest's canonical JSON. One progress line per document goes to stderr.

States (Decision 16):
- `manifest`: no documents besides `README.md` exits 2. A file missing from the README table exits 1, lists every such file and writes nothing. An existing manifest that differs is not overwritten unless `--update` is given; the command prints which documents changed. Without the `golden` dependency group it exits 2 with "run `uv sync --group golden`".
- `analytics corpus verify` exits 2 when the manifest is missing. It exits 1 when a file's hash differs (path, expected and actual), the installed parser version differs (both strings), a corpus file is not in the manifest (`run_eval` would ingest it), or `text_sha256` differs with the same parser version ("extraction not deterministic", separate message).
- `analytics corpus text PATH` prints a document's text exactly as `rag.adapters.parsers` extracts it, raw on stdout with no decoration. A path not in the manifest exits 1; an unsupported extension exits 2. Authors copy evidence from this output, never from the raw file.

The manifest sits outside `evals/corpus/`, because `run_eval.py` ingests every file in that directory except `README.md`.

### Feature 3: Normalization and coverage matcher
This is a pure library (`analytics.matcher`) with no I/O and no `rag` import. Normalization per 7.1: Unicode NFKC, casefold, whitespace collapsed, punctuation stripped, and words hyphenated across a line break rejoined. Tokens are `\w+` runs. Coverage of an evidence passage over the union of the top-k chunks, and Hit@k at coverage ≥ τ (τ = 0.8 in config), where any one passage counts (E2, E3). A `MATCHER_VERSION` constant changes with any change to normalization or coverage logic, so 1b can fold it into `scorer_version`. The coverage unit (Decision 2) must make the "shared vocabulary, different text" case score below τ. The test-case list is approved by Ibrahim before any test code is written (section 0.4).

### Feature 4: Golden item schema, loader and golden version
The item schema is exactly section 6.6: `id`, `question`, `golden_answer`, `type` (`single_fact | multi_sentence | multi_doc | unanswerable`), `evidence: [{doc_hash, text}]`, `tags` and `provenance` (`human | synthetic_reviewed`). Unknown fields are rejected. Items are stored as versioned JSONL in `evals/golden.jsonl`. The loader reports every problem at once, with the line number and item id. Duplicate JSON keys are rejected, because Python's `json` silently keeps the last one. The golden version is the SHA-256 of the canonical JSON of the items, sorted by id. Whitespace and line order do not change it; any content change does.

### Feature 5: `lint` CLI
`analytics golden lint [--golden PATH] [--drafts PATH]` reports every problem, then exits 0 (clean, warnings allowed), 1 (problems) or 2 (usage or setup error). Rules:
- The corpus verifies against the manifest (feature 2). If it does not, lint stops before checking items.
- Schema rules (feature 4). Ids are unique, across the drafts file too when one is given. Questions are unique after normalization.
- Type rules: `unanswerable` has no evidence. Every other type has at least one passage. `multi_doc` cites at least two documents (Decision 1).
- Every `doc_hash` is in the manifest.
- Every passage reaches coverage 1.0 in its own document's extracted text, plus the containment check in Decision 3.
- Passage length is 15–80 tokens (Decision 9).
- Leakage gate: no 5-word sequence is shared between a question and its evidence documents, or between an `unanswerable` question and any corpus document.
- No waivers: every rule above is a hard error (Decision 18).
- The cross-document duplicate-passage warning is v2 (Decision 21).

Output (Decisions 15 and 17):
- One line per problem, grouped by item, with file, line and id, for example `golden.drafts.jsonl:12 k8s-003 evidence[0]: not contained`. A malformed JSON line is reported and the other lines are still checked.
- Mismatch hints are required: a containment failure shows the first mismatching token and the longest matched prefix; a leakage failure shows the shared 5-word run and the document.
- Blank lines are ignored and do not affect the golden version. A missing golden file exits 2; a golden file with 0 items exits 0 with a warning.
- On success, lint prints counts by type, provenance and document, and the golden version of the golden file only (never the drafts). Each document's text is extracted once per run, with progress on stderr.

Chunker round-trip test (Decision 13): a pytest over `evals/golden.jsonl`, run by the analytics `make` target. For every chunk config in compose, it splits each document's extracted text with `rag.ingest.chunking.split` and checks each passage's coverage over the union of the chunks that overlap it.

Feature 5 also commits an empty `evals/golden.jsonl` (moved from feature 6, spec `golden-lint` owner decision 3), so spike #10a can run lint before feature 6.

The test-case list, including the round-trip test, is approved before any test code is written.

### Feature 6: Authoring workflow, review checklist and seed items
Drafts go in `evals/golden.drafts.jsonl` with `provenance: draft`. Only `lint --drafts` accepts that value (Decision 6). `analytics golden show ID` prints an item with each passage highlighted inside about 300 characters of surrounding extracted text, so the reviewer sees context. `evals/golden.README.md` describes the workflow (draft, lint, show, review, move into the golden file), the review checklist below and the guardrail. Ragas is not used in v1 (Decision 8). Four seed items, one per answerable type plus one `unanswerable`, are written from Kubernetes or Rust text. They prove the loop end to end. They count toward the 20–30. The empty `evals/golden.jsonl` is already committed by feature 5 (spec `golden-lint`, owner decision 3), so a missing file is a setup error (Decision 17).

`show` details (Decision 16): it searches both files. Highlighting uses ANSI colour on a TTY and `>>> <<<` markers when piped. A passage that occurs more than once shows every occurrence with a count. An `unanswerable` item prints "no evidence (reviewer checks the topic)". A passage that is not contained prints "not found verbatim, run lint". An unknown id exits 1 and lists the 3 closest ids.

The README also covers the review-loop mistakes lint catches: `provenance: draft` left in the golden file, and an id present in both files after a copy instead of a move. It states that any edit after freeze produces a new golden version, and that 1b runs stay tied to the version they used.

Review checklist (each item, in context):
- The question is answerable from the evidence alone. The golden answer matches the evidence and says nothing beyond it.
- The evidence is the smallest passage that answers the question, copied from `corpus text`.
- The question does not reuse the passage's distinctive wording. Lint only catches 5-word runs; the reviewer catches paraphrase.
- For `unanswerable`: the question is on a corpus topic and no document answers it. Off-topic questions like those in `evals/negatives.jsonl` do not qualify.
- No passage crosses a PDF page header or a table.
- Public corpus text only. No client data, hostnames or credentials (section 0.7).

### Feature 7: Items: Kubernetes pods
About 5 answerable items from `kubernetes-pods.md`, with at least 1 `multi_sentence`. Start from the document's 10 draft questions in `evals/questions.jsonl` (Q10): keep, rewrite or drop each one, then add evidence. Markdown comes first, because its extracted text equals its bytes.

### Feature 8: Items: Rust ownership
About 5 answerable items from `rust-ownership.md`, with at least 1 `multi_sentence`, starting from its 10 draft questions. Watch code blocks: tokens like `String::from` normalize to `string`, `from`. Prefer prose passages, or check code passages with `show`.

### Feature 9: Items: Jekyll and Hyde
About 5 answerable items from `jekyll-and-hyde.txt`, with at least 1 `multi_sentence`, starting from its 10 draft questions. The text is long (about 160 KB) and narrative. Questions need an answer that is stated, not inferred. Character names repeat everywhere, so checking that a passage is unique is slower. Evidence must not come from the Project Gutenberg licence text.

### Feature 10a: NIST spike
Runs right after #5, before any authoring (Decision 19). Run lint and the chunker round-trip test on 3–5 candidate NIST passages to check that extraction and normalization behave. Known flaws: split words ("Cur rent"), page headers on every page (pages are joined with `"\n"`, so headers sit inline), table cells interleaved by column. The output is a NIST floor: 4–5 items if the spike passes cleanly, or at least 2 with the problem recorded in `evals/golden.README.md`. Spike passages are throwaway drafts.

### Feature 10: NIST PDF items
Write NIST answerable items up to the floor set by #10a, from the document's 10 draft questions, avoiding passages across page breaks or in tables. This comes after the text documents (section 11). If lint cannot pass on usable passages, stop and record the problem rather than loosening lint.

### Feature 11: Unanswerable items, mix check, freeze v1
Add 2–4 `unanswerable` near-miss items on corpus topics, for example a Pod detail the Kubernetes page does not state. No `multi_doc` items in v1 (Decision 21). Check the mix: roughly 16–20 `single_fact`, at least 4 `multi_sentence` and 2–4 `unanswerable`, with at least 4 items per text document and at least the #10a floor for NIST. Run lint, then commit `evals/golden.jsonl` and `evals/corpus-manifest.json`, and record the computed golden version and `corpus_hash` in `evals/golden.README.md`. Empty or delete the drafts file. Record the counts in `evals/golden.README.md`.

---

## Where the matcher, schema, manifest and lint live (decision)

**Decided (Ibrahim, 2026-12-16):** the matcher, golden schema and loader, corpus manifest, leakage gate and `lint` are built as the first features of this epic, inside the future `services/analytics` package (uv project, Python 3.13). They are not built in `evals/` scripts or in a separate `services/evals` project.

Reasons:
- Lint needs the normalization and coverage logic that slice 1b uses to score recipes (7.1). If both use one implementation, "lint passes" and "a run scores 1.0 on a perfect chunk" mean the same thing.
- PRD rev 3.1 puts that logic in the analytics service, which the PRD schedules for slice 1b. Building the package's pure core now removes 1b as a blocker for authoring. Nothing built here needs gRPC, Redis, MinIO or the store.
- A throwaway copy in `evals/` would drift from the scorer and would have to be ported later.

Scope limit: this epic adds no run store, ingestion driver, API or Dockerfile to `services/analytics`. Those belong to `rag-eval-retrieval-e2e`.

### Dependency note for epic `rag-eval-retrieval-e2e` (slice 1b onward)

- 1b **extends** `services/analytics`. It does not scaffold it again. It imports `analytics.matcher` for scoring and folds `MATCHER_VERSION` into `scorer_version`.
- 1b reads the golden set through the feature 4 loader and uses its golden version as the run's `golden_version`.
- 1b reads `evals/corpus-manifest.json` for ingestion (paths, `doc_hash`) and uses its `corpus_hash` as the run's `corpus_hash`.
- 1b's "Golden set + `lint`, corpus manifest" line in section 11 is delivered by this epic. 1b only wires those pieces into runs.
- If 1b's runtime image must not carry `rag-service`, it installs without the `golden` dependency group. Only lint and `corpus text` need the reference extractor (Decision 4).
- τ tuning (Q9) needs real retrieved chunks, so it happens in 1b (Decision 11).

---

## Ideas carried over from superseded documents

These come from the rev 1 harness documents, removed on 2026-12-16. `.planning/specs/evidence-matcher-and-lint.md` is kept as a reference only, for its test cases M1–M18 and L1–L12. PRD rev 3.1 wins where they differ.

Carried over:
- Normalization details (old A2): NFKC, casefold, rejoining hyphenated line breaks, `\w+` tokens.
- Token coverage through matched word 3-grams, with 3-grams formed per chunk (old D1, A3). Approved in Decision 2.
- Contiguous containment as a lint check (old A5). Approved as an addition to coverage 1.0 in Decision 3.
- Evidence length 15–80 tokens (old A4).
- The leakage gate at 5 words: answerable items against their evidence documents, `unanswerable` items against all documents (old A6).
- Golden version as the SHA-256 of canonical content (old A7).
- Rejecting duplicate keys in the parser (old A8, adapted from YAML to JSONL).
- A warning for a passage that also appears verbatim in another document (old A10). Moved to v2 on 2026-12-17 (Decision 21).
- `corpus text` for copying evidence (old golden-set R1) and `show` with highlighted context (old R2).
- Drafts in a separate file with `provenance: draft`, accepted only by `lint --drafts` (old A8 in the removed golden-set-v1 spec).
- Keeping `evals/questions.jsonl` and `evals/leakage.py` unchanged. `evals/run_eval.py` is adapted by `rag-eval-recipe-contracts` (its decision 14) to use `namespace=eval`, and retired when slice 1b reaches parity.
- The `rag-service` path dependency for the reference extractor (rev 2 Q8).
- Matcher test cases M1–M18 and lint test cases L1–L12 as the starting point for the feature 3 and feature 5 test-case lists, minus anything tied to evidence groups.

Not carried over, because rev 3 differs:
- `evidence_groups` (all-of groups). Rev 3 E2 uses a flat `evidence` list where any one passage counts (see Decision 1).
- The YAML format. Rev 3 6.6 says versioned JSONL.
- A size of 120 items, the pilot gate and the overlap mix target. Rev 3 sets 20–30 for slice 1, and growth comes in slice 6.
- Core and distractor document roles, and FRR documents. Rev 3 reuses `evals/corpus` as is (Q10).
- A topic field in the manifest for checking `unanswerable` tags. The manifest fields are fixed in PRD 6.6, so the reviewer checks topic instead (Decision 10).
- The `services/evals` project and the `ragevals` CLI, replaced by `services/analytics`.
- `golden promote` and `golden stats --check`. These are optional here: moving 20–30 items by hand is cheap, and lint already prints counts.

---

## Risks

- **Review time.** Every item needs Ibrahim's review in context. At 20–30 items this is several sessions, and it is the critical path. Mitigation: per-document batches of about 5, plus the `show` tool.
- **NIST PDF extraction.** Split words, headers and interleaved tables can make good passages fail lint or read badly. Mitigation: the #10a spike runs right after #5 and sets a NIST floor (at least 2); items come last (#10). If extraction is poor, ship v1 with fewer NIST items rather than loosening lint.
- **Lint and the real chunks disagree.** Lint checks passages against parser output; recipes score against chunker output (markdown separators, `strip_whitespace`, PDF page joins). If they disagree, a perfect retrieval scores below τ and 1b debugs the golden set instead of recipes. Mitigation: the chunker round-trip test (Decision 13).
- **Lint fights the author.** Containment, 3-gram coverage, the 15-token minimum and the leakage gate are hard errors with no waivers. Leakage against the whole 163 KB Jekyll text may give false positives for `unanswerable` questions. Mitigation: mismatch hints (Decision 15). Revisit waivers only if false positives become frequent.
- **Parser version drift.** A `pypdf` bump can change the extracted text. Evidence then stops matching and the `corpus_hash` changes. Mitigation: the manifest records the parser version and `corpus verify` fails on a mismatch. Slice 1a's fingerprint rule also includes the parser version, so the two must use the same version string.
- **Easy questions.** Questions written by reading a passage tend to reuse its words, so every recipe finds them and comparisons show no difference. The leakage gate catches only 5-word runs. Mitigation: the review checklist item on paraphrase. Treat saturation in 1b's first run as a signal to harden items in slice 6.
- **`multi_doc` does not fit this corpus.** The four documents are unrelated, and with E2's any-one rule a `multi_doc` item does not test multi-document retrieval (Decision 1).
- **Small set.** On 20–30 items, one question moves recall by 3–5 points. This is expected for slice 1. The McNemar test in 1c reports it honestly.
- **v1 cannot reach significance (Decision 14).** With about 25 items, the exact two-sided McNemar test needs at least 6 discordant flips, all in one direction, for p < 0.05 (6–0 gives p = 0.031; 5–0 gives p = 0.0625). Kubernetes and Rust are about 30 chunks each at `chunk_size=1000`, so Recall@5 and Recall@10 will likely saturate and only Recall@1 and MRR move. v1 is a pipeline proof, not a decision instrument; slice 6 grows the set.
- **Path dependency weight.** `rag-service` brings in groq, qdrant-client, grpcio and ollama just for the parser. This is acceptable in a dependency group used only for lint.

---

## Decisions (formerly open questions)

Ibrahim decided all of these on 2026-12-16, as recommended. Decision 5 follows the shared parser version rule set for slice 1a.

1. **What does `multi_doc` mean under E2's "any one passage counts"?** With a flat `evidence` list, a `multi_doc` item counts as a hit when any one document's passage is found. That tests the same thing as alternatives for a repeated fact, not retrieval across documents. The four unrelated documents also leave few natural cross-document questions. **Decided (Ibrahim, 2026-12-16):** keep the rev 3 schema. Lint requires `multi_doc` evidence from at least two documents. Allow 0–2 `multi_doc` items in v1, and only for questions that read naturally. Raise all-of evidence groups as a rev 4 change before slice 6 grows the set.
2. **What is the coverage unit (Q9, tokenization)?** Plain token-set coverage gives 1.0 to a long chunk that holds every passage word in other sentences. That fails the required "shared vocabulary, different text" test case. **Decided (Ibrahim, 2026-12-16):** token coverage through matched word 3-grams (from the old D1). A passage token counts as covered when it lies inside at least one of the passage's 3-grams that appears in a retrieved chunk. 3-grams are formed per chunk and unioned over the top-k. Stopwords are kept. τ starts at 0.8 and is tuned in slice 1b. This narrows Q9's tokenization question; it does not settle τ.
3. **Is lint's "coverage 1.0 in its own document" enough?** Against a whole document, even 3-gram coverage can reach 1.0 from 3-grams scattered across the text, so the passage need not be verbatim. **Decided (Ibrahim, 2026-12-16):** keep coverage 1.0 as rev 3 states, and add contiguous token containment (the passage's normalized token sequence occurs in the document's sequence) as a second error. This is stricter than rev 3, not different from it.
4. **How does analytics import the reference extractor?** The options are (a) a uv path dependency on `services/rag-service` (rev 2 Q8), (b) moving the parsers into a small shared package used by both, or (c) a copy with a version check. **Decided (Ibrahim, 2026-12-16):** (a), a uv path dependency in a `golden` dependency group only. The analytics runtime image installs without it (consistent with `rag-eval-retrieval-e2e` decision 5). (b) means changing rag-service during slice 1a and is not worth it yet. (c) drifts.
5. **What is the "reference parser version", and what goes into `corpus_hash`?** **Decided (Ibrahim, 2026-12-16):** the parser version is the same string slice 1a's fingerprint uses: the installed versions of `pypdf` and `langchain-text-splitters`, read via `importlib.metadata`. Both are pinned to exact versions in `pyproject.toml`. The manifest stores exactly the canonical parser version string that `rag-eval-recipe-contracts` feature 4 defines (one serialization, shared with the fingerprint), not the `rag-service` package version. It also records `text_sha256` per document (SHA-256 of the extracted text). `corpus_hash` = SHA-256 of the canonical manifest JSON, so a parser change that alters extracted text also changes `corpus_hash`, and `compare` refuses across it.
6. **How are drafts kept apart from reviewed items?** Rev 3's `provenance` enum has no draft value. **Decided (Ibrahim, 2026-12-16):** use a separate `evals/golden.drafts.jsonl` with `provenance: draft`. Only `lint --drafts` accepts it, and ids must be unique across both files. `evals/golden.jsonl` only ever holds `human` or `synthetic_reviewed`. Items Ibrahim writes from his 40 draft questions are `human`. Items an agent drafts and Ibrahim reviews are `synthetic_reviewed`.
7. **Where do the files go?** **Decided (Ibrahim, 2026-12-16):** `evals/golden.jsonl`, `evals/golden.drafts.jsonl`, `evals/golden.README.md` and `evals/corpus-manifest.json`. The manifest must not go in `evals/corpus/`, because `run_eval.py`'s `corpus_files()` would try to ingest it. Golden version and `corpus_hash` are computed, not stored in the files.
8. **Should Ragas drafts be used (E7)?** **Decided (Ibrahim, 2026-12-16):** no, not in v1. Twenty to thirty items over four documents are faster to write by hand than to set up, pin and review Ragas output. Reconsider in slice 6 at 80–120 items, with a pinned version and every draft reviewed.
9. **Should evidence length be limited?** Rev 3 is silent. **Decided (Ibrahim, 2026-12-16):** 15–80 normalized tokens, as configuration. Under 15 tokens a passage matches by chance; over 80 it asks for more than one chunk holds at today's chunk size.
10. **How is "on a corpus topic" checked for `unanswerable` items?** The rev 3 manifest has no topic field. **Decided (Ibrahim, 2026-12-16):** the reviewer checks it (it is on the checklist), and lint does not. `evals/negatives.jsonl` stays unchanged and is not imported. Its off-topic questions would make abstention trivial in slice 6. Retrieval metrics exclude `unanswerable` items anyway (7.1).
11. **When is τ tuned (Q9)?** **Decided (Ibrahim, 2026-12-16):** not in this epic; τ starts at 0.8. Tuning needs real retrieved chunks, so it happens in 1b. Look at the coverage of known-correct and known-wrong top-k chunks on the first baseline run, then propose a τ. The matcher reads τ from config, so no code change is needed.
12. **What happens to `evals/run_eval.py`, `questions.jsonl` and `leakage.py`?** **Decided (Ibrahim, 2026-12-16):** `questions.jsonl` and `leakage.py` stay unchanged. This epic does not touch `run_eval.py`: `rag-eval-recipe-contracts` adapts it to `namespace=eval` (its decision 14) and retires it once slice 1b reaches parity. The analytics leakage gate reimplements the 5-word rule with the feature 3 normalization. It does not import `evals/leakage.py`, whose ASCII-only tokenizer differs.

### Added by the think session (Ibrahim, 2026-12-17)

13. **Chunker round-trip test.** Lint proves a passage is in the parser's text, not that it survives chunking. **Decided:** add a pytest (in #5's test-case list) that, for every chunk config in compose, splits each document with `rag.ingest.chunking.split` and checks each golden passage over the union of chunks that overlap it. It asserts coverage 1.0 when `chunk_overlap` is at least 50 characters (today it is 150; overlap is in characters, per `chunking.py`), and coverage ≥ τ otherwise. With little or no overlap, a boundary that leaves only 1–2 passage tokens on one side loses their 3-gram, so 1.0 is not reachable. The splitter's real overlap can be smaller than configured, so a failure is investigated, not loosened.
14. **Significance expectation.** **Decided:** state in Risks that v1 at about 25 items cannot reach McNemar significance unless at least 6 flips go one way, and that v1 is a pipeline proof.
15. **Lint mismatch hints are required.** **Decided:** containment failures show the first mismatching token and the longest matched prefix; leakage failures show the 5-word run and the document. Without them, authors guess.
16. **CLI states.** **Decided:** as written in the #2, #5 and #6 briefs. The key one: `corpus manifest` refuses to overwrite a manifest that differs unless `--update` is given, and prints which documents changed, because a silent overwrite changes `corpus_hash` and invalidates a frozen golden set.
17. **Empty golden file.** **Decided:** #5 commits an empty `evals/golden.jsonl` (moved from #6 on 2026-12-17, spec `golden-lint`); a missing file exits 2. Lint ignores blank lines.
18. **Lint waivers.** **Decided:** none. Keep lint strict; revisit only if leakage false positives become frequent.
19. **NIST timing.** **Decided:** the NIST lint check becomes spike #10a, run right after #5 and before any authoring. It sets the NIST floor: 4–5 items if clean, otherwise at least 2 with the problem recorded. NIST items (#10) are still written last.
20. **Where `title` and `source_url` come from.** The README's `Source` column is free text that mixes title, date and URL. **Decided:** option (a), restructure the table in `evals/corpus/README.md` to `File | Title | Source URL | Licence`. The README is not ingested (`run_eval.py` skips it) and not in the manifest, so no corpus hash changes. This is the only change this epic makes under `evals/corpus/`. Rejected: (b) a separate `evals/corpus-sources.toml`, (c) heuristic parsing.
21. **v1/v2 cut.** **Decided:** moved to v2: `multi_doc` items (the lint rule stays), the cross-document duplicate-passage warning, a lint text cache, and a difficulty probe (report-only rank distribution from recipe A's `Retrieve` over drafts; it must never filter items, because that biases the set against A). Kept in v1: `show`, because review is the critical path.

---

## Notes

- **TDD (section 0.4):** features 2–5 each carry a proposed test-case list in their spec. Ibrahim approves each list before any test code is written. Tests are written first and seen failing, and are never weakened to get green.
- **Guardrail (section 0.7):** the corpus and all items are public data only. No client data, device configs, hostnames or credentials. Indexed text reaches Groq only through `Ask`, which eval never calls (`Retrieve` makes no LLM call).
- **Files changed by this epic:** new `services/analytics/`, new `evals/golden*.jsonl`, `evals/golden.README.md` and `evals/corpus-manifest.json`, and a `make` target. In `evals/corpus/`, only the `README.md` table changes (Decision 20); no corpus file changes. No changes to the `rag-service` code, protos, center or the web UI.
- **This epic and slice 1a** share no code. They share only the parser version string (Decision 5).
- Next step: `/spartan:spec analytics-scaffold`, then specs for features 2–5. Features 3 and 4 can be specced together. Specs for #2, #5 and #6 must carry Decisions 13–21.
