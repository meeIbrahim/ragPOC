# Spec: evidence-matcher-and-lint

> **Superseded 2026-12-16.** Written for the rev 1 standalone harness. Replaced by PRD rev 3 (`docs/rag-eval-prd.md`) and the 2026-12-16 think-session decisions: analytics service inside the app, analytics drives eval ingestion, slices 1a–1d. Kept for history; do not build from it.
> **Reference only (2026-12-16).** Kept for its matcher test cases M1–M18 and lint test cases L1–L12, the starting point for `rag-eval-golden-set` features 3 and 5. Its sibling rev 1 documents were removed; dependencies named below no longer exist.

**Created**: 2026-12-11
**Status**: superseded (2026-12-16)
**Author**: Muhammad Ibrahim
**Epic**: rag-eval-retrieval (feature 2)
**Size**: M
**PRD**: `docs/rag-eval-prd.md` rev 2 (D2, D4, 6.2, 7.1, Q3, Q4)
**Depends on**: `harness-scaffold-and-corpus` (manifest library, `extract_text`, `ragevals` CLI)

---

## Problem

Nothing decides whether a ranked list of retrieved chunks contains a golden item's evidence, and nothing stops a bad label from entering the golden set. A passage that is not verbatim in its document, a question that copies its document's wording, or a three-word passage that matches almost any chunk would each make every later recall number wrong without any visible error. The old doc-level eval cannot express evidence passages, alternatives for repeated facts, or multi-document answers.

## Goal

A pure matcher library in `ragevals.matcher` that, for a golden item and a ranked list of chunk texts, returns per-group coverage, Hit@k and the first-hit rank, deterministically and without models or network. Unrelated chunks that share a passage's vocabulary score below τ, and a passage split cleanly across two chunks scores 1.0. `ragevals lint` checks a YAML golden set against the verified corpus and fails with every problem listed, so no bad label reaches a run.

## User Stories

- As the owner reviewing drafted items, I run `ragevals lint` and see every bad item by id and reason (passage not in its document, copied wording, too short, wrong type shape), so I fix labels before any run uses them.
- As later harness features (run scoring, compare), I call one matcher with an item and the retrieved chunk texts and get the same Hit@k every time, for any service, whatever its chunking.
- As the owner comparing chunk sizes, I trust that a recipe with bigger chunks does not score higher just because its chunks hold more of the passage's words in a different order.

---

## Decisions (spec session 2026-12-11)

| # | Decision | Choice |
|---|---|---|
| D1 | Coverage unit (PRD Q3) | **Token coverage through matched 3-grams.** A passage token is covered when it lies inside at least one of the passage's word 3-grams that appears in the retrieved chunks' 3-grams. Coverage = covered tokens / passage tokens. Stopwords are kept. |
| D2 | Golden set file format | **One YAML file**, `evals/golden.yaml`, a top-level list of items. |

Agent defaults (owner may veto):

| # | Default | Reason |
|---|---|---|
| A1 | τ = 0.8, n = 3, in `services/evals/ragevals.toml` `[matcher]`; a `MATCHER_VERSION` constant changes whenever normalization or coverage logic changes | PRD Q4 starting point; feature 3 measures τ on reviewed items. The version lets scores computed with different matcher logic sit side by side (PRD 6.4) |
| A2 | Normalization: Unicode NFKC, then `casefold`, then rejoin words hyphenated across a line break (`\w-\s*\n\s*\w`), then tokens = `\w+` runs (Unicode word characters, digits included) | NFKC folds PDF ligatures and full-width forms; casefold is the Unicode-correct lowercase; the old ASCII-only `leakage.normalise` drops non-ASCII letters. Punctuation never forms a token, so quote and dash styles do not matter |
| A3 | 3-grams are formed **per chunk**; the union is over chunks | A 3-gram that spans the end of one chunk and the start of the next is not real retrieved text. D1 makes the boundary loss harmless |
| A4 | Evidence passages: 15–80 tokens after normalization, in `[lint]` | Under 15 tokens matches by chance; over 80 asks for more than one chunk holds |
| A5 | `lint` checks a passage against its document by **contiguous token containment** (the passage's token sequence occurs in the document's token sequence), not coverage 1.0 | Coverage 1.0 can be reached by 3-grams from different places in a long document; containment proves the passage is verbatim |
| A6 | Leakage gate: 5-word sequences (`[lint] leakage_n = 5`, as `evals/leakage.py`), using A2 normalization. Answerable items are checked against their evidence documents; `unanswerable` items against every corpus document | Keeps the existing rule. An unanswerable question that copies corpus wording would make abstention look harder than it is |
| A7 | Golden set version = SHA-256 of the canonical JSON of the parsed items (sorted keys, items sorted by id, compact separators) | YAML comments and formatting changes (review notes) do not change the version, so they do not block `compare`; any content change does |
| A8 | YAML loaded with a safe loader that **rejects duplicate keys, anchors/aliases and tags** | PyYAML silently keeps the last of two duplicate keys; anchors can make two items share one evidence list invisibly |
| A9 | `unanswerable` items must carry at least one tag equal to a manifest `topic` | Makes "on the corpus's topics" (PRD 6.2) checkable. `evals/negatives.jsonl` (sourdough, World Cup) does not qualify and is not imported |
| A10 | A passage also found verbatim in another corpus document is a **warning**, not an error, naming that document | Usually a repeated fact that should be added as an alternative in the same group (PRD D2); the author decides |

---

## Requirements

### Must Have

**Matcher (`ragevals.matcher`, no I/O, no `rag` import)**

- R1. `normalize(text) -> list[str]` per A2.
- R2. `ChunkShingles` built once per chunk (its set of 3-grams); `coverage(passage_tokens, shingle_sets) -> float` per D1 and A3. Raises `ValueError` for a passage shorter than n tokens.
- R3. For an item and a ranked list of chunk texts (rank 1 first):
  - `group_coverage_at_k(group, chunks, k) -> float`: the best coverage among the group's passages over the union of the top-k chunks;
  - `hit_at_k(item, chunks, k, tau) -> bool`: every group has coverage ≥ τ (PRD D2);
  - `first_hit_rank(item, chunks, tau) -> int | None`: the smallest k at which `hit_at_k` is true (cumulative, PRD 7.1 MRR definition);
  - `mean_coverage_at_k(item, chunks, k) -> float`: mean over groups of the group coverage.
  - k larger than the list length uses the whole list (whether such k is reported as N/A is the scorer's job, feature 5).
- R4. Results are identical for the same inputs regardless of chunk order beyond rank, process, or platform.

**Golden set schema (`ragevals.golden`)**

- R5. Item fields: `id` (`q-` plus 4 digits), `question`, `golden_answer`, `type` (`single_fact | multi_sentence | multi_doc | unanswerable`), `evidence_groups` (list of groups; group = non-empty list of `{doc_hash, text}`), `tags` (list of strings, may be empty), `provenance` (`human | synthetic_reviewed`). No other fields.
- R6. `load_golden(path) -> GoldenSet` with `items` and `version` (A7); raises `GoldenError(problems)` listing every schema problem with item id or YAML line.

**Lint (`ragevals lint`)**

- R7. `ragevals lint [--golden PATH] [--corpus-dir PATH] [--config PATH]` runs, and reports every problem:
  1. the corpus verifies (feature 1); otherwise exit 1 before item checks;
  2. YAML safety (A8) and schema (R5);
  3. ids unique; questions unique after normalization;
  4. type rules: `unanswerable` has no groups; every other type has at least one group; `multi_doc` has at least two groups and its groups cite at least two different documents; no empty group;
  5. every `doc_hash` is in the manifest;
  6. every passage is 15–80 tokens (A4) and contiguous in its document's extracted text (A5);
  7. leakage gate (A6);
  8. `unanswerable` topic tag (A9);
  9. warnings, not errors: passage verbatim in another document (A10).
  - On success it prints the item count by type and provenance, the warnings, and the golden set version.
  - Exit codes: 0 valid (warnings allowed), 1 problems, 2 usage or setup error.
- R8. Extracted document text is computed once per document per lint run.
- R9. `services/evals/ragevals.toml` with `[matcher] n`, `tau` and `[lint] min_tokens`, `max_tokens`, `leakage_n`; loaded and validated by `ragevals.config`, every key required.
- R10. `evals/golden.yaml` committed with 3–5 hand-written seed items that pass lint (one per type), as the template for feature 3.

### Nice to Have

- N1. `ragevals lint --stats` prints the share of each type and each topic against the feature 3 targets (about 10% `unanswerable`, at least 10% `multi_sentence`, at least 5% `multi_doc`).
- N2. `ragevals match --item q-0001 --chunks FILE` debug command printing per-token coverage.

### Out of Scope

- Recall@k and MRR aggregation, N/A handling, the ranx check, score files (feature 5).
- Writing the 100–120 golden items and calibrating τ (feature 3).
- Ragas generation; LLM-judged metrics.
- Changes to `evals/leakage.py`, `evals/run_eval.py` or `questions.jsonl`.
- Any change to rag-service, Go, Redis contracts or `rag.proto`.

---

## Data Model

### `evals/golden.yaml`

```yaml
- id: q-0001
  question: How does Kubernetes decide that a Pod has finished starting up?
  golden_answer: When all its containers have started and readiness probes, if any, succeed.
  type: single_fact
  evidence_groups:
    - - doc_hash: 3c1f…            # kubernetes-pod-lifecycle.md
        text: >-
          verbatim passage of 15 to 80 words copied from the extracted text of
          the document named by doc_hash
  tags: [kubernetes, pods]
  provenance: human

- id: q-0002
  question: Which BGP timer controls how long FRR waits before declaring a peer down?
  golden_answer: …
  type: multi_doc
  evidence_groups:
    - - {doc_hash: "ab12…", text: "…"}     # group 1: fact A (alternatives may follow)
    - - {doc_hash: "cd34…", text: "…"}     # group 2: fact B from another document
  tags: [frr, bgp]
  provenance: synthetic_reviewed

- id: q-0003
  question: What is the default OSPF hello interval on NBMA networks in FRR?
  golden_answer: The corpus does not cover this.
  type: unanswerable
  evidence_groups: []
  tags: [frr]                # A9: must include a manifest topic
  provenance: human
```

(The questions above show the shape only; seed items are written against the real corpus.)

### `services/evals/ragevals.toml`

```toml
[matcher]
n = 3
tau = 0.8

[lint]
min_tokens = 15
max_tokens = 80
leakage_n = 5
```

## API Changes

None (no HTTP, gRPC or event changes). New CLI:

```
$ uv run ragevals lint
golden OK: 5 items (single_fact 2, multi_sentence 1, multi_doc 1, unanswerable 1; human 5)
warning q-0004 group 1: passage also verbatim in kubernetes-deployments.md (add it as an alternative?)
version 7b0e…c41d

$ uv run ragevals lint
q-0007: question shares 5-word sequence "the default hold time is" with frr-bgp.txt
q-0009 group 1 passage 1: not found verbatim in kubernetes-pods.md
q-0012 group 1 passage 1: 9 tokens, minimum 15
golden INVALID: 3 problems
```

## UI Changes

None.

---

## Edge Cases

1. **Bigger chunks, same vocabulary**: a 2,000-character chunk that holds most of a passage's words in other sentences scores below τ (D1). This is the bias D4 exists to prevent.
2. **Passage split across two adjacent chunks** with no overlap: scores 1.0 over the union (D1, A3); in the top-1 chunk alone it scores only the share on that side.
3. **Formatting differences**: different whitespace, line breaks, smart vs straight quotes, en/em dashes, ligatures (`ﬁ`), full-width characters, case: identical tokens (A2).
4. **Hyphenated line break** in extracted PDF text (`infor-\nmation`) matches `information` in the passage and the reverse.
5. **Repeated tokens and repeated 3-grams** in a passage or chunk: set semantics, counted once per position, never above 1.0.
6. **Passage shorter than n tokens**: matcher raises; lint reports it as too short first.
7. **Empty chunk list, empty chunk text, k = 0**: coverage 0.0, no hit, no exception (k = 0 is a caller error and raises).
8. **Item with several groups**: no hit until every group is found; first-hit rank is the rank where the last group is found.
9. **Alternatives in one group**: the group is found when any alternative reaches τ.
10. **Duplicate YAML keys, anchors, tags**: rejected (A8), not silently resolved.
11. **`doc_hash` not in the manifest**, passage in a different document than its `doc_hash`: errors; passage verbatim in an additional document: warning (A10).
12. **Questions that differ only in case or punctuation**: reported as duplicates.
13. **Unanswerable item with evidence**, answerable item without, `multi_doc` with one group or one document: errors.
14. **Non-ASCII text** (accented names, `Rc<T>`): tokenized consistently on both sides; `Rc<T>` gives `rc`, `t`.
15. **Corpus invalid** (feature 1 verify fails): lint stops before item checks with the corpus problems, exit 1.

---

## Testing Criteria

Proposed test-case list for owner approval (PRD 0.4). Tests are written first and seen failing. No test needs network or models.

### Normalization (`tests/test_normalize.py`)

- M1 whitespace, line breaks and case collapse to the same tokens (edge 3).
- M2 quotes, dashes and other punctuation never form tokens (edge 3).
- M3 NFKC: `ﬁ` ligature and full-width letters fold (edge 3).
- M4 hyphenated line break rejoined; an ordinary hyphen (`well-known`) splits into two tokens consistently (edge 4).
- M5 non-ASCII letters and digits kept; `Rc<T>` gives `rc`, `t` (edge 14).

### Coverage and hits (`tests/test_matcher.py`, small handmade passages and chunks)

- M6 passage verbatim inside one chunk: coverage 1.0.
- M7 passage split cleanly across two chunks: union coverage 1.0; each single chunk below 1.0 (edge 2).
- M8 **long chunk sharing the passage's vocabulary in other sentences scores below τ** (edge 1). Fixture: the passage's words shuffled into different sentences, padded to 2,000 characters.
- M9 the same passage against a 500- and a 2,000-character chunk that both contain it verbatim: both 1.0 (chunk size alone changes nothing).
- M10 3-grams do not cross chunk boundaries (A3): two chunks whose join would complete a 3-gram do not count it.
- M11 repeated tokens and 3-grams: coverage never above 1.0 (edge 5).
- M12 passage under n tokens raises `ValueError` (edge 6).
- M13 empty list and empty chunk give 0.0 and no hit; k = 0 raises (edge 7).
- M14 alternatives: group found when one alternative passes and the other does not (edge 9).
- M15 two groups: no hit at k where only group 1 is found; hit and first-hit rank at the k where group 2 is found (edge 8).
- M16 first-hit rank is cumulative: evidence split across ranks 2 and 4 gives rank 4.
- M17 k beyond the list length uses the whole list.
- M18 determinism: same inputs give equal results across repeated calls, and permuting chunks beyond rank k does not change results at k.

### Golden schema and loader (`tests/test_golden.py`)

- G1 valid file with every type loads; version computed.
- G2 version unchanged by comments, blank lines, key order, and item order; changed by any field value.
- G3 missing field, unknown field, wrong type, bad id format, unknown type, unknown provenance (including `synthetic`): each reported with item id.
- G4 duplicate keys, anchors/aliases and tags rejected (edge 10).
- G5 every schema problem in one file reported together.

### Lint (`tests/test_lint.py`, tmp corpus from feature 1's `make_corpus`)

- L1 valid golden set: exit 0, counts, version.
- L2 duplicate id; duplicate question after normalization (edge 12).
- L3 type rules: unanswerable with groups, answerable without, multi_doc with one group, multi_doc with two groups from one document, empty group (edge 13).
- L4 unknown `doc_hash` (edge 11).
- L5 passage under 15 and over 80 tokens.
- L6 passage not verbatim in its document; passage present only as scattered 3-grams (coverage 1.0 but not contiguous) is still rejected (A5).
- L7 passage verbatim in a second document: warning naming it, exit 0 (A10).
- L8 leakage: answerable question copying 5 words from its evidence document fails; copying from an unrelated document passes; unanswerable copying from any document fails (A6).
- L9 unanswerable without a manifest topic tag fails (A9).
- L10 corpus invalid: corpus problems reported, item checks skipped, exit 1 (edge 15).
- L11 missing golden file, missing or invalid `ragevals.toml`: exit 2.
- L12 each document is extracted once per run (R8), checked with a counting stub around `extract_text`.

### Config (`tests/test_config.py`)

- C1 valid file loads; each missing key and each out-of-range value (`n < 1`, `tau` outside (0, 1], `min_tokens > max_tokens`, `min_tokens < n`) reported.

### Repo check

- R-1 `ragevals lint` passes on the committed seed `evals/golden.yaml` (R10) against the committed corpus.

---

## Dependencies

- Feature 1: `ragevals.corpus` (`load_manifest`, `verify_corpus`, `extract_text`), the CLI entry and the 14-document corpus.
- PyYAML (new dependency, pinned in `services/evals/pyproject.toml`).
- No new rag-service dependency beyond feature 1's.

## Notes

- The PRD rev 2 D4 text says "share of the passage's 3-grams". D1 here refines it to token coverage through matched 3-grams (owner decision, 2026-12-11). Record it in the PRD changelog at the next revision.
- τ = 0.8 is a starting point. Feature 3 measures coverage of known-correct and known-wrong chunks on reviewed items and proposes a calibrated τ.
- `evals/leakage.py` stays for `run_eval.py`; `ragevals` has its own leakage check using A2 normalization.
