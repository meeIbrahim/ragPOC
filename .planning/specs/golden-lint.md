# Spec: golden-lint

**Created**: 2026-12-17
**Status**: approved (Gate T passed 2026-12-17; PD1 amendment applied)
**Author**: Muhammad Ibrahim
**Epic**: rag-eval-golden-set (feature 5)
**Size**: M (2.5–3 d). The epic said 2–2.75 d; running the round-trip check inside lint (owner decision 1) adds about half a day.
**PRD**: `docs/rag-eval-prd.md` rev 3.1 (6.6 golden set item, 7.1 normalization and coverage, E1–E3, 0.4, 0.7)
**Depends on**: feature 2 `corpus-manifest` (done), feature 3 `coverage-matcher` (done), feature 4 `golden-schema` (done)
**Blocks**: spike #10a (runs lint and the round-trip check on NIST candidates), feature 6 (authoring loop), features 7–11 (every item must pass lint), slice 1b (relies on a lint-clean golden set and the round-trip guarantee)
**Carries epic decisions**: 1, 3, 6, 9, 12, 13, 15, 16, 17, 18, 21

---

## Problem

Features 2–4 give us a verified corpus, a matcher and a strict schema loader, but nothing applies the golden-set rules to an item. An author can write a passage that is not in its document, a question that copies its evidence word for word, or an `unanswerable` item with evidence. None of that is caught before review or before slice 1b scores recipes against it. Worse, a passage can be in the parser's text and still be cut by the chunker so that no retrieval can score it 1.0. Slice 1b would then debug the golden set instead of the recipes.

## Goal

`analytics golden lint` is the one gate an item must pass to enter the golden set:

- it checks every rule in the feature 5 brief, plus the chunker round-trip, on the golden file and, when asked, the drafts file;
- it reports every problem at once, one line each, with a hint the author can act on;
- it exits 0 only when every rule passes, 1 when any item or the corpus has a problem, and 2 on a usage or setup error;
- `make test` runs the round-trip check on the committed `evals/golden.jsonl` for every recipe chunk config, so a chunker or config change that breaks the frozen set fails the build.

Success is measured by the approved test-case list below passing, and by lint exiting 0 on the empty golden file this feature commits.

## User Stories

- As the golden-set author, I run `uv run analytics golden lint --drafts` after writing items. I get every problem with its file, line, id and a hint (first mismatching token, shared 5-word run), and I fix them without guessing.
- As the reviewer, I move a clean item from drafts into `evals/golden.jsonl`. Lint catches a `provenance: draft` left behind or an id left in both files.
- As the person running spike #10a, I put 3–5 NIST candidate passages in the drafts file and run lint. I see at once whether extraction, normalization or chunking breaks them, before anyone authors NIST items.
- As slice 1b, I can trust that every golden passage scores 1.0 over the chunks that hold it (≥ τ for low-overlap configs), so a low score means the recipe missed, not that the label is wrong.

---

## Requirements

### Must-have

1. **Command.** `analytics golden lint [--golden PATH] [--drafts [PATH]] [--corpus PATH] [--manifest PATH] [--config PATH]`.
   - `--golden` defaults to `evals/golden.jsonl` under the eval root (`paths.find_eval_root`, as `corpus` commands do).
   - `--drafts` with no value means `evals/golden.drafts.jsonl`. Without the flag, the drafts file is not read, even if it exists.
   - `--corpus` and `--manifest` behave exactly as in `corpus verify` (`paths.resolve_corpus_paths`).
   - `--config` defaults to `analytics.config.default_config_path()`.
2. **Setup errors exit 2** and print one message to stderr. The cases: golden file missing (Decision 17); drafts file missing when `--drafts` is given; golden or drafts file that is a directory, unreadable, not UTF-8 or starts with a BOM (`golden.read_golden_text`); manifest missing or malformed; corpus directory not found; `analytics.toml` invalid (including the new `[lint]` table); a recipe config file missing, not TOML, or with a missing or invalid `[rag]` `chunk_size`/`chunk_overlap`; the `golden` dependency group not installed (`extractor.require_reference_extractor`). Any other exception is a bug and must not be swallowed into exit 1.
3. **Corpus gate first.** Lint calls `corpus.verify_corpus` and reuses its `texts_by_path`, so each document is extracted exactly once per run, with progress on stderr. If verify reports problems, lint prints them, checks no items, and exits 1. Verify warnings (README drift) are printed and do not change the exit code.
4. **Schema rules** come from `golden.parse_golden`: `allow_draft=False` for the golden file, `True` for the drafts file. An item with a schema problem is reported and skipped by the later rules, because the loader drops it. A malformed JSON line is reported and the other lines are still checked.
5. **Cross-file rules** (golden file read first, then drafts):
   - Ids are unique across both files. A draft whose id is also in the golden file is reported on the drafts line: `id also in golden.jsonl:7 (move the item, do not copy it)`.
   - Questions are unique across both files after normalization (`matcher.normalize`, equal token sequences). The later one is reported and names the first file and line.
6. **Type rules** (Decision 1): `unanswerable` has no evidence; every other type has at least one passage; `multi_doc` cites at least two distinct `doc_hash` values. `multi_doc` items are v2 (Decision 21), but the rule is enforced now.
7. **Manifest membership.** Every `evidence[i].doc_hash` is in the manifest. A passage with an unknown hash is reported and skipped by the per-passage rules below.
8. **Per-passage rules**, for each passage of an answerable item, in this order. A failed rule skips the ones after it for that passage:
   1. **Length** (Decision 9): 15–80 normalized tokens, both limits from `[lint]` config. Message: `evidence[0]: 9 tokens, minimum 15`.
   2. **Containment and coverage** (Decision 3): the passage's normalized tokens occur contiguously in its document's normalized text (`matcher.containment`), and its coverage over the whole document is 1.0. Containment implies coverage 1.0 for passages of at least 3 tokens, so one failure prints one line with the required hint (Decision 15): `evidence[0]: not contained (coverage 0.93): matched 7 tokens, expected 'pods', found 'pod'`. When no token matches at all, the hint says `first token 'x' not in document`.
   3. **Chunker round-trip** (Decision 13, owner decisions 1, 2 and 4); see requirement 10.
9. **Leakage gate** (old A6, reimplemented on `matcher.normalize`; `evals/leakage.py` is not imported, Decision 12): no run of `leakage_ngram` (5) normalized tokens is shared between the question and its evidence documents. For `unanswerable` items, every manifest document counts. A question shorter than 5 tokens cannot leak. One line per item and document, with the first shared run as the hint: `leakage: question shares 'a pod is the smallest' with kubernetes-pods.md`. `golden_answer` is not checked; the reviewer checks it.
10. **Chunker round-trip check**, as a library function in a new module, `analytics.roundtrip`, run by lint and by a pytest:
    - **Configs** (owner decision 2): `[lint] recipe_configs` in `analytics.toml` lists recipe config files, relative to the folder of `analytics.toml`. Today the list is `["../../deploy/config.compose.toml"]`, and slice 1c adds recipe B's file. Each file's `[rag]` table gives `chunk_size` and `chunk_overlap` (integers, `0 <= overlap < size`). The numbers are never copied into analytics.
    - **Split**: each cited document's extracted text is split once per config with `rag.ingest.chunking.split(text, extension, size, overlap)`. rag is imported lazily through one boundary function, as `analytics.extractor` does. Only documents cited by some passage are split.
    - **Placement** (owner decision 4, amended by plan PD1, 2026-12-17): each chunk is an exact substring of the extracted text, so it is found with `text.find(chunk, previous char start + 1)`. Its token start is the count of normalized tokens in the text before that position (kept incrementally). The chunk's normalized tokens must equal the document tokens at that index, within ±2 tokens, with a cut first or last token allowed (a hyphenated line break cut by the split). Its span is `[start, start + len)`. A chunk with no tokens is skipped. Any other chunk that cannot be placed is a hard error naming the document, config and chunk index. It is investigated, never loosened.
    - **Check**: for every occurrence of the passage (from `containment.occurrences`), the overlapping chunks are those whose span intersects the occurrence's token span. Their coverage (`matcher.coverage` over `prepare_chunk` of each) must be 1.0 when `chunk_overlap >= full_coverage_min_overlap` (50 characters, Decision 13; it is 150 today), and at least τ (`[matcher] tau`) otherwise. Every occurrence must pass.
    - **Message**: `evidence[0]: round-trip deploy/config.compose.toml (1000/150): coverage 0.91 over chunks 4-5, needs 1.0`.
11. **Output** (Decisions 15, 16, 17):
    - Each problem is one line on stderr (as `corpus verify` does), `FILE:LINE ID MESSAGE`, using `golden.Problem`'s text with the file name in front (`golden.drafts.jsonl:12 k8s-003 evidence[0]: not contained ...`). Lines are sorted by file (golden first), then line, then rule order. Problems that have no item (corpus, setup) have no prefix.
    - Blank lines are ignored and do not affect the golden version.
    - A golden file with 0 items (and no problems) exits 0 with `warning: golden.jsonl has 0 items` on stderr.
    - On exit 0, stdout ends with a summary of the golden file only: counts by `type`, by `provenance` and by document (the manifest path; `unanswerable` items count under `(no evidence)`; an item with passages in two documents counts once in each), then `golden_version <64 hex>`. When `--drafts` was given, one more line: `drafts: N items, clean`. The drafts never affect the version.
    - On exit 1, stderr ends with `N problems in M items`.
12. **`[lint]` config table** in `analytics.toml`, loaded by `analytics.config` with the same strictness as `[matcher]`: every problem at once, no defaults, unknown keys rejected.
    ```toml
    [lint]
    min_passage_tokens = 15
    max_passage_tokens = 80
    leakage_ngram = 5
    full_coverage_min_overlap = 50
    recipe_configs = ["../../deploy/config.compose.toml"]
    ```
    Validation: integers (not bool); `3 <= min_passage_tokens <= max_passage_tokens` (3 is `matcher.N`); `leakage_ngram >= 1`; `full_coverage_min_overlap >= 0`; `recipe_configs` is a non-empty list of unique, non-empty strings.
13. **Committed empty golden file** (owner decision 3): this feature commits an empty `evals/golden.jsonl`, so lint and the spike work before feature 6. Feature 6's brief changes to match (see Dependencies).
14. **Round-trip pytest** (`tests/test_golden_roundtrip.py`): it loads the committed `evals/golden.jsonl` with `golden.load_golden`, verifies the real corpus, and runs `analytics.roundtrip` for every config in `recipe_configs`. It asserts no problems. On 0 items it passes without skipping. It runs in `make test-analytics`.
15. **Pure-result core.** `lint(...) -> LintResult(problems, warnings, summary)` does the work; `cmd_lint` only resolves paths, orders setup, formats and picks the exit code, as `corpus.py` does. `analytics.matcher` stays free of `rag` and I/O.

### Nice-to-have

- `--quiet`: suppress the summary on success (for the spike script).
- Colour for problem lines on a TTY. (Feature 6's `show` does the coloured context; lint stays plain.)

### Out of scope

- `show`, the authoring README and the review checklist (feature 6).
- Any golden item, including spike passages (#10a and features 6–11).
- Waivers or per-rule switches (Decision 18).
- The cross-document duplicate-passage warning, a text cache, `multi_doc` items and the difficulty probe (Decision 21, v2).
- Checking `golden_answer` against the evidence, and checking that an `unanswerable` question is on a corpus topic: the reviewer does both (Decision 10).
- τ tuning (Decision 11, slice 1b).
- Machine-readable output (`--json`), auto-fix, and `golden promote` or `stats` commands.
- Any change to `rag-service`, `evals/corpus/`, `evals/questions.jsonl`, `evals/leakage.py`, `evals/run_eval.py`, protos, center or web.

---

## Data Model

No database. Files:

| File | Change |
|---|---|
| `evals/golden.jsonl` | New, committed empty (0 bytes). |
| `services/analytics/analytics.toml` | New `[lint]` table (requirement 12). |
| `evals/golden.drafts.jsonl` | Not committed by this feature. Lint reads it only with `--drafts`. |

## API Changes

No HTTP, gRPC or event changes. New CLI command and Python API:

```text
analytics golden lint [--golden PATH] [--drafts [PATH]] [--corpus PATH] [--manifest PATH] [--config PATH]
  exit 0  clean (warnings allowed); summary + golden_version on stdout
  exit 1  corpus or item problems; one line each on stderr
  exit 2  usage or setup error; message on stderr
```

```python
# analytics.config
@dataclass(frozen=True)
class LintConfig:
    min_passage_tokens: int
    max_passage_tokens: int
    leakage_ngram: int
    full_coverage_min_overlap: int
    recipe_configs: tuple[Path, ...]   # resolved against the analytics.toml folder

# analytics.roundtrip
@dataclass(frozen=True)
class ChunkConfig:
    source: str        # display name, e.g. "deploy/config.compose.toml"
    size: int
    overlap: int

def load_chunk_configs(paths: Sequence[Path]) -> list[ChunkConfig]          # SetupError on any bad file
def roundtrip_problems(passage: Passage, occurrences: Sequence[int], doc_tokens: Sequence[str],
                       chunks: Sequence[PlacedChunk], config: ChunkConfig, tau: float,
                       full_coverage_min_overlap: int) -> list[str]
def place_chunks(doc_tokens: Sequence[str], chunk_texts: Sequence[str]) -> list[PlacedChunk]  # raises on unplaceable

# analytics.lint
def lint(golden: Path, drafts: Path | None, paths: CorpusPaths, config: Config, progress: Progress) -> LintResult
def cmd_lint(args: argparse.Namespace) -> int
```

Example run with problems (illustrative):

```text
$ uv run analytics golden lint --drafts
[1/4] jekyll-and-hyde.txt
...
golden.drafts.jsonl:3 k8s-001 evidence[0]: 9 tokens, minimum 15
golden.drafts.jsonl:5 k8s-002 evidence[0]: not contained (coverage 0.93): matched 7 tokens, expected 'pods', found 'pod'
golden.drafts.jsonl:5 k8s-002 leakage: question shares 'a pod is the smallest' with kubernetes-pods.md
golden.drafts.jsonl:8 rust-004 id also in golden.jsonl:2 (move the item, do not copy it)
4 problems in 3 items
$ echo $?
1
```

Clean run:

```text
$ uv run analytics golden lint
type: single_fact 3, multi_sentence 1, unanswerable 1
provenance: human 5
document: kubernetes-pods.md 2, rust-ownership.md 2, (no evidence) 1
golden_version 3f1c...e9a0
```

## UI Changes

None. CLI only.

---

## Edge Cases

1. **Corpus drift.** The manifest is missing (exit 2); a byte, parser or `text_sha256` difference, or an unlisted corpus file (exit 1, no items checked).
2. **Malformed line among good ones.** That line is reported, and the other items are fully checked.
3. **Schema problem.** The item is reported once by the loader and skipped by the type, passage and leakage rules, so one mistake does not produce a cascade of lines.
4. **Copy instead of move.** The same id is in both files: reported on the drafts line. A `provenance: draft` item left in the golden file: reported by the loader's draft gate.
5. **Same question, different punctuation or case** across files: equal after normalization, so a duplicate.
6. **Unknown `doc_hash`.** Reported once per passage; no containment, round-trip or leakage check against a document that does not exist.
7. **Passage occurs twice in its document.** Containment passes; every occurrence must pass the round-trip.
8. **Passage at the very start or end of a document**, where only one chunk holds it, or where the last chunk is short.
9. **Passage across a chunk boundary.** With overlap ≥ 50 characters, the union must reach 1.0. With smaller overlap, it must reach ≥ τ, because a boundary that leaves 1–2 tokens on one side loses their 3-gram.
10. **Passage longer than a chunk** (a small `chunk_size` config): the union of all chunks it touches is scored.
11. **Chunk that cannot be placed**, for example a hyphenated line break cut by the split. Edge tokens may be dropped; anything else is a hard error naming the document, config and chunk index.
12. **Whitespace differences.** An author who joins Jekyll's hard-wrapped lines with spaces still passes containment and the round-trip, because both work on tokens.
13. **Code tokens.** `String::from` normalizes to `string`, `from`; a passage copied from a code block still passes when its tokens are contiguous.
14. **Short question.** A question under 5 tokens cannot leak.
15. **`unanswerable` leakage across all 4 documents.** Common 5-word runs from the 163 KB Jekyll text can produce false positives. This is a hard error with no waiver (Decision 18); the hint shows the run so the author can rephrase.
16. **Empty files.** An empty golden file exits 0 with a warning. An empty drafts file is fine and has no warning.
17. **Bad config.** A recipe config with `chunk_overlap >= chunk_size`, a missing `[rag]` table or a non-integer value exits 2 before any extraction.
18. **NIST.** A split word ("Cur rent") fails containment with a hint at that token; a page header inside a passage contains but should be rejected in review (lint cannot tell).

---

## Testing Criteria

Proposed test-case list (section 0.4). The owner approves it before any test code is written. Tests are seen failing first and never weakened. Unless a test says otherwise, fixtures are a tiny corpus of `.md` and `.txt` files in `tmp_path` (real extractor, no PDF), with a manifest built by `corpus.build_manifest`, and items from the existing `golden_helpers`.

### Config (`tests/test_config.py`)

- **C1** A valid `[lint]` table loads into `LintConfig`, with `recipe_configs` resolved against the `analytics.toml` folder.
- **C2** Every validation failure is reported at once: missing table, unknown key, missing key, bool or float for an integer, `min > max`, `min < 3`, `leakage_ngram < 1`, negative overlap threshold, an empty, non-list or duplicate `recipe_configs`.
- **C3** The committed `analytics.toml` loads, and its `recipe_configs` point at existing files.

### Chunk configs (`tests/test_roundtrip.py`)

- **R1** `load_chunk_configs` reads `chunk_size` and `chunk_overlap` from `[rag]`, and the committed list gives `1000/150` from `deploy/config.compose.toml`.
- **R2** Missing file, not TOML, no `[rag]`, missing key, non-integer, `overlap >= size` and negative overlap each raise `SetupError` naming the file.

### Placement and round-trip (`tests/test_roundtrip.py`)

- **X1** `place_chunks` on real `split` output for a markdown and a text fixture places every chunk in order, and the spans cover every document token.
- **X2** Repeated text: two identical paragraphs place in order (the second chunk is not placed on the first occurrence). The character anchor starts at the previous chunk's start + 1.
- **X3** A chunk whose edge token was cut through a hyphenated line break is placed after the edge is dropped; a chunk with a foreign token in the middle raises, naming the document, config and chunk index.
- **X4** A passage inside one chunk gives coverage 1.0 and no problem.
- **X5** A passage across a boundary with overlap ≥ 50 characters reaches 1.0 over the two chunks.
- **X6** With overlap 0, a boundary that leaves 1 token on one side gives coverage below 1.0. It passes when coverage is ≥ τ and fails when coverage is < τ, and the message names the config, the chunks and the coverage.
- **X7** A passage longer than `chunk_size` (small config) is scored over every chunk it touches.
- **X8** A passage at document start and one at document end.
- **X9** A passage that occurs twice: one occurrence passes and the other fails, so the passage fails.
- **X10** Only cited documents are split (a counting stub around `split`), once per config.

### Lint rules (`tests/test_lint.py`)

- **T1** Type rules: `unanswerable` with evidence; `single_fact` and `multi_sentence` with none; `multi_doc` with one passage, and with two passages from the same document. Each is one problem. A valid `multi_doc` with two documents passes.
- **T2** Unknown `doc_hash`: one problem, and no containment, round-trip or leakage line for that passage.
- **T3** Length: 14 and 81 tokens fail; 15 and 80 pass. The limits come from config (changing them changes the result).
- **T4** Containment: a passage with one changed token fails with the hint (`matched N tokens, expected 'x', found 'y'`). A passage made of the document's 3-grams but not contiguous fails (coverage 1.0, not contained). A first token missing from the document gives the `not in document` hint. A whitespace-joined copy of wrapped lines passes.
- **T5** Leakage: an answerable question sharing 5 tokens with its own evidence document fails, with the run and the document in the hint. Sharing 5 tokens with an uncited document passes. An `unanswerable` question sharing 5 tokens with any document fails. A 4-token shared run passes. A question under 5 tokens passes.
- **T6** Rule order: a passage that fails length shows no containment line; one that fails containment shows no round-trip line.
- **T7** Round-trip inside lint: a contained passage that fails the round-trip (overlap-0 config with τ high) is reported as a lint problem and exits 1.

### Files and cross-file rules (`tests/test_lint.py`)

- **F1** An id in both files is reported once, on the drafts line, naming the golden line.
- **F2** Duplicate questions after normalization: within one file and across files. The later one is reported and names the first.
- **F3** `provenance: draft` passes in drafts and fails in the golden file. Without `--drafts`, an existing drafts file is not read (a broken drafts file does not change the result).
- **F4** A malformed JSON line is reported, and a rule problem on another line in the same file is also reported.
- **F5** A schema-invalid item gives only its loader problems (no type, length or leakage lines).

### CLI and output (`tests/test_lint_cmd.py`)

- **O1** A clean fixture set: exit 0, the summary counts by type, provenance and document, and `golden_version` equal to `golden.golden_version` of the golden items. A drafts file changes neither the counts nor the version and adds the `drafts: N items, clean` line.
- **O2** Problem lines go to stderr in the format `FILE:LINE ID MESSAGE`, sorted by file, line, then rule order, and stderr ends with `N problems in M items`. stdout is empty. Exit 1.
- **O3** An empty golden file: exit 0 with the 0-items warning. Blank lines in the golden file change neither the result nor the version.
- **O4** Corpus gate: a changed corpus byte gives the verify problem, no item lines, and exit 1. README drift gives a warning and exit 0.
- **O5** Exit 2, each with one stderr message: golden file missing; `--drafts` given and the file missing; BOM; bad `[lint]` config; bad recipe config; manifest missing; `golden` group missing (patched `require_reference_extractor`).
- **O6** Each document is extracted once per run (a counting stub on `extractor.extract`), with `--drafts` and two items per document.
- **O7** `--drafts` with no value resolves to `evals/golden.drafts.jsonl` under the eval root; default paths work from the repo root and from `services/analytics`.

### Committed golden set (`tests/test_golden_roundtrip.py`)

- **G1** The committed `evals/golden.jsonl` loads, the real corpus verifies, and `roundtrip` reports no problem for any config in `recipe_configs`. It passes on 0 items without skipping.
- **G2** `uv run analytics golden lint` on the real repo exits 0 (empty golden file, 0-items warning).

### Purity and make

- **U1** Importing `analytics.matcher` and `analytics.roundtrip` in a subprocess does not load `rag`. `rag` loads only when `split` or extraction is called.
- **K1** `make test-analytics` runs everything above green, together with the existing tests.

---

## Dependencies

- Feature 2: `corpus.verify_corpus` (`texts_by_path`), `resolve_corpus_paths`, the manifest and `extractor`.
- Feature 3: `matcher.normalize`, `prepare_passage`, `prepare_chunk`, `coverage`, `containment`, `N`, and `config.load_config` (extended with `[lint]`).
- Feature 4: `golden.parse_golden`, `read_golden_text`, `golden_version`, `Problem`, `ItemType` and `Provenance`.
- `rag-service` (the `golden` dependency group): `rag.ingest.chunking.split`, read only, with no change to rag-service.
- `deploy/config.compose.toml` `[rag]` table, read only.
- Python 3.13 standard library (`tomllib`). No new packages.
- **Epic edit (owner decision 3), done 2026-12-17:** the feature 5 and feature 6 briefs and Decision 17 now say feature 5 commits the empty `evals/golden.jsonl`.
- `MATCHER_VERSION` is unchanged: lint adds no normalization or coverage logic to the matcher.

## Decisions (Q&A 2026-12-17)

1. **Round-trip runs in lint too.** The check is a library function (`analytics.roundtrip`). Lint runs it on every passage, drafts included, as a hard error. A pytest runs it on the committed golden file. This lets authors and spike #10a see chunk-boundary failures before an item is moved. It extends Decision 13, which named only the pytest.
2. **Chunk configs come from the recipe config files.** `[lint] recipe_configs` lists them, and lint reads `[rag] chunk_size` and `chunk_overlap` from each, so the numbers are never copied. Slice 1c adds recipe B's file.
3. **Feature 5 commits the empty `evals/golden.jsonl`**, moved from feature 6, so the spike can run lint before feature 6.
4. **Overlapping chunks are found by token alignment.** Chunks are placed by character anchor plus a token check (plan PD1; a token search alone mis-placed the rust heading chunk in the spike). Overlap is a span intersection with the passage occurrence, which ignores whitespace as containment does. An unplaceable chunk is a hard error.

Agent defaults (owner may veto at plan or gate review):

5. **Every occurrence of a repeated passage must pass the round-trip**, because retrieval may return either occurrence.
6. **The `[lint]` keys are config**, not constants: lengths (Decision 9 says "as configuration"), `leakage_ngram` and `full_coverage_min_overlap`. They affect lint only, so `MATCHER_VERSION` is not bumped when they change.
7. **`recipe_configs` paths are relative to the `analytics.toml` folder**, so lint works from any working directory.
8. **One problem line per failed rule**, with a passage's rules short-circuiting in order (length, then containment, then round-trip), and one leakage line per item and document showing the first shared run. This avoids cascades.
9. **Question uniqueness and id uniqueness span both files**, and the later line (drafts after golden) is the one reported.
10. **The summary counts and version are for the golden file only.** Drafts get one `drafts: N items, clean` line.
11. **Streams match `corpus verify`.** Problems, warnings, progress and setup errors go to stderr; only the success summary goes to stdout, so `lint > summary.txt` captures just the result.
