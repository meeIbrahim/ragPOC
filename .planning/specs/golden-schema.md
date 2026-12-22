# Spec: golden-schema

**Created**: 2026-12-17
**Status**: draft (Gate 1 passed; test-case list awaits owner approval)
**Author**: Muhammad Ibrahim
**Epic**: rag-eval-golden-set (feature 4)
**Size**: S (1 d)
**PRD**: `docs/rag-eval-prd.md` rev 3.1 (6.6 golden set item, 7.4 comparison identity, 0.4)
**Depends on**: feature 1 `analytics-scaffold` (done)
**Blocks**: feature 5 (`lint` reads both files through this loader and prints the golden version); feature 6 (`show` looks items up by id); slice 1b (reads the golden set and stores the golden version on every run)
**Carries epic decisions**: 1 (schema only; the `multi_doc` rule stays in lint), 6, 7, 17, 21

---

## Problem

The golden set has no schema in code. Without one, a typo such as `provenence`, a wrong `type` value or a duplicated JSON key goes unnoticed: Python's `json` silently keeps the last of two equal keys, so an item can mean something other than what its author sees. Slice 1b also needs a stable identity for the set it scored. Comparisons (PRD 7.4) refuse runs with different golden versions, so that identity must change on every content change and on nothing else (whitespace, line order, blank lines).

## Goal

A module `analytics.golden` that:

- defines the golden item exactly as PRD 6.6 states, with unknown fields rejected;
- parses JSONL strictly and reports every problem at once with line number and item id, so lint can keep checking the other lines;
- offers a strict loader for slice 1b that raises on any problem;
- computes the golden version as the SHA-256 of the canonical JSON of the items sorted by id.

It has no `rag` import and no matcher dependency, so slice 1b's image (built without the `golden` dependency group) can use it.

## User Stories

- As an author, when I mistype a field name, an enum value or repeat a key, I get one line per problem with the line number and id, and the other items are still checked.
- As the `lint` command (feature 5), I call `parse_golden` on the golden file and, with `allow_draft=True`, on the drafts file. I get clean items, their line numbers and a problem list, and I add my own rules (type rules, manifest membership, coverage, leakage, cross-file ids) on top.
- As slice 1b, I call `load_golden(path)` and get either a clean set with its `golden_version` or a `SetupError` that lists every problem, so a run never starts on a broken set.
- As the owner comparing two runs, I trust that the same golden version means the same items, and that reformatting or reordering lines does not invalidate a frozen set.

---

## Requirements

### Must-have

1. **Module and purity.** `services/analytics/src/analytics/golden.py`. Standard library only (`json`, `hashlib`, `re`, `dataclasses`, `enum`). No `rag` import and no `analytics.matcher` import. `import analytics.golden` in a fresh subprocess leaves `rag` out of `sys.modules`. The only I/O is reading the file in `load_golden` and `read_golden_text`.

2. **Model** (frozen dataclasses, field order as PRD 6.6):
   - `ItemType(StrEnum)`: `single_fact`, `multi_sentence`, `multi_doc`, `unanswerable`.
   - `Provenance(StrEnum)`: `human`, `synthetic_reviewed`, `draft`. `draft` is accepted only when the caller allows it (requirement 5).
   - `Evidence(doc_hash: str, text: str)`.
   - `GoldenItem(id: str, question: str, golden_answer: str, type: ItemType, evidence: tuple[Evidence, ...], tags: tuple[str, ...], provenance: Provenance)`.

3. **Field rules** (all seven fields are required on every item; owner decision 3):
   - The line is a JSON object. Unknown fields are a problem (each one named). Missing fields are a problem (each one named).
   - `id`: a string matching `^[a-z0-9]+(-[a-z0-9]+)*$`, at most 64 characters (owner decision 6). Example: `k8s-003`.
   - `question`, `golden_answer`: strings that are not empty and not whitespace-only. Stored exactly as written (no stripping), so the version reflects the real text.
   - `type`: one of the four `ItemType` values.
   - `evidence`: a list (possibly empty; `unanswerable` items write `[]`). Each element is an object with exactly `doc_hash` and `text`: unknown or missing keys are problems. `doc_hash` is 64 lowercase hex characters. `text` is a non-empty, non-whitespace-only string, stored exactly as written (it must stay verbatim for containment).
   - `tags`: a list (possibly empty) of non-empty strings with no duplicates.
   - `provenance`: `human` or `synthetic_reviewed`; also `draft` when allowed.
   - A JSON `true` or a number is never accepted where a string is expected.
   - Problem paths name the field, e.g. `evidence[1].doc_hash`, `tags[0]`.

4. **Parsing** (`parse_golden(text: str, *, allow_draft: bool = False) -> GoldenParse`):
   - Lines split on `\n` only (a trailing `\r` is JSON whitespace), so LF and CRLF give the same result. Not `str.splitlines()`: it also splits on U+2028, U+0085 and form feeds that can sit raw inside a verbatim passage (test P10). Line numbers are 1-based physical lines.
   - Blank and whitespace-only lines are skipped and never reported (Decision 17).
   - Each other line is parsed with `json.loads(..., object_pairs_hook=...)`; a duplicate key anywhere on the line (top level or inside an evidence object) is a problem. Invalid JSON is one problem for that line; the other lines are still checked.
   - An item with any problem is left out of `items`. Every problem on a line is reported, not just the first.
   - Duplicate `id` within one text: the first item is kept; each later one is a problem naming the first line (`duplicate id k8s-003, first on line 4`). Cross-file uniqueness is lint's (feature 5).
   - `GoldenParse` (frozen): `items: tuple[GoldenItem, ...]` in file order, `lines: Mapping[str, int]` (id to line number, for clean items), `problems: tuple[Problem, ...]` sorted by line, then by the order found.
   - `Problem` (frozen): `line: int`, `item_id: str | None` (the id when the line has a string `id`, even an invalid one, else `None`), `message: str`. `str(problem)` gives `"{line} {id or '-'} {message}"`; lint adds the file name in front.

5. **Draft gate** (Decision 6, owner decision 5): with `allow_draft=False`, `provenance: draft` is a problem: `provenance 'draft' is only allowed in the drafts file`. Lint passes `allow_draft=True` for the drafts file only. `load_golden` never allows it.

6. **Reading files.**
   - `read_golden_text(path: Path) -> str`: a missing path, a directory or an unreadable file raises `SetupError` (missing golden file exits 2, Decision 17). Bytes are decoded as strict UTF-8; invalid UTF-8 or a leading BOM raises `SetupError` naming the file (owner decision 7). Lint uses this, then `parse_golden`.
   - `load_golden(path: Path) -> GoldenSet`: `read_golden_text`, then `parse_golden(allow_draft=False)`. Any problem raises `GoldenError(SetupError)` whose `problems` hold every `Problem` and whose message lists them one per line, each prefixed with the file name. A clean file gives `GoldenSet(items, golden_version)`.
   - An empty file, or one with only blank lines, gives 0 items and no problem. Lint turns that into a warning (feature 5).

7. **Golden version** (`golden_version(items: Iterable[GoldenItem]) -> str`, owner decision 4):
   - Items sorted by `id`; each item rendered as a dict with all seven fields, enum values as their strings, `evidence` and `tags` as lists in the order written.
   - `json.dumps(sorted_items, sort_keys=True, separators=(",", ":"), ensure_ascii=True)`, encoded as ASCII, SHA-256, full 64-character lowercase hex (the same form as `corpus_hash`).
   - Unchanged by: blank lines, whitespace between JSON tokens, key order within a line, line order, LF vs CRLF, and `é` vs `é` escaping in the source.
   - Changed by: any change to any field value, including tag order, evidence order, `provenance`, and Unicode normalization form of a string (NFC vs NFD are different content).
   - Zero items give the SHA-256 of `[]`.
   - Duplicate ids raise `ValueError` (the order would be ambiguous). `parse_golden` never produces them.

8. **File name constants** in `analytics.paths`: `GOLDEN_NAME = "golden.jsonl"`, `DRAFTS_NAME = "golden.drafts.jsonl"`, both under `evals/` (Decision 7). Path resolution and the `--golden`/`--drafts` flags are feature 5's.

9. **Make.** New tests run in the existing `make test-analytics` target. No new target, no new dependency.

### Nice-to-have

- `render_item(item) -> str`: one compact JSONL line in field order, for feature 6 or a future `promote`. Not used by anything in this feature.
- A short "Golden set schema" section in `services/analytics/README.md`: the fields, the rules and what changes the golden version.

### Out of scope

- Type rules (`unanswerable` has no evidence, others have at least one passage, `multi_doc` cites at least two documents), `doc_hash` membership in the manifest, coverage and containment, passage length 15–80, the leakage gate, question uniqueness after normalization, cross-file id uniqueness, lint output and counts (feature 5).
- The `lint`, `show` and any `golden` CLI command (features 5 and 6). This feature adds no CLI.
- Committing `evals/golden.jsonl` (feature 6) and `evals/golden.drafts.jsonl`.
- `multi_doc` items (v2, Decision 21); all-of evidence groups (rev 4, Decision 1).
- Writing or rewriting golden files.
- Unicode normalization of stored strings. The version hashes content exactly as written.

---

## Data Model

No database tables or migrations. The on-disk format is JSONL, one item per line:

```json
{"id": "k8s-003", "question": "What happens to a Pod's containers when the Pod is deleted?", "golden_answer": "They are terminated after a grace period.", "type": "single_fact", "evidence": [{"doc_hash": "3f1c…64 hex…", "text": "verbatim passage copied from `analytics corpus text`"}], "tags": ["pods", "lifecycle"], "provenance": "human"}
{"id": "k8s-010", "question": "Which Pod field sets the node's CPU architecture?", "golden_answer": "The Kubernetes Pods page does not state this.", "type": "unanswerable", "evidence": [], "tags": ["pods"], "provenance": "human"}
```

The golden version is computed, never stored in the file (Decision 7).

## API Changes

No HTTP, gRPC, event or CLI changes. New Python API, imported by feature 5, feature 6 and slice 1b:

```python
from analytics.golden import (
    GoldenItem, Evidence, ItemType, Provenance, Problem, GoldenParse, GoldenSet, GoldenError,
    parse_golden, read_golden_text, load_golden, golden_version,
)

# lint (feature 5)
golden = parse_golden(read_golden_text(golden_path))
drafts = parse_golden(read_golden_text(drafts_path), allow_draft=True)
for p in golden.problems:
    print(f"golden.jsonl:{p}")                      # golden.jsonl:12 k8s-003 evidence[0].doc_hash: must be 64 lowercase hex characters
version = golden_version(golden.items)               # printed on success, golden file only

# slice 1b
gs = load_golden(golden_path)                        # raises GoldenError (exit 2) on any problem
run.golden_version = gs.golden_version
```

## UI Changes

None.

---

## Edge Cases

1. **Duplicate key.** `{"id": "a-1", ..., "type": "single_fact", "type": "unanswerable"}` is a problem (`duplicate key 'type'`), also inside an evidence object. Plain `json` would keep `unanswerable` silently.
2. **Several problems on one line.** An unknown field, a bad enum and a bad `doc_hash` on the same line give three problems, not one.
3. **Malformed line among good ones.** A truncated JSON line gives one problem; every other line is still parsed and clean items are returned.
4. **Invalid `id`.** `K8S_003` or an empty id is a problem; the problem still carries the raw id string so lint's output names it. A non-string id gives `item_id = None`.
5. **Duplicate id in one file.** The first is kept, the later one is reported with the first line number. Cross-file duplicates are lint's.
6. **`provenance: draft` in the golden file.** A problem unless `allow_draft=True`.
7. **Type mismatch.** `"tags": "pods"`, `"evidence": {}`, `"question": 42`, `"id": true` are each a problem.
8. **Whitespace-only strings.** `"question": "   "` or an evidence `text` of `"\n"` is a problem. Leading or trailing spaces in a non-empty string are kept as written.
9. **Empty and blank-only files.** 0 items, no problem, version = SHA-256 of `[]`. A missing file is a `SetupError`.
10. **Encoding.** A BOM or invalid UTF-8 is a `SetupError` for the whole file. `é` escapes and literal `é` give the same version.
11. **Reformatting.** Pretty-printing within a line, reordering keys, reordering lines, adding blank lines or switching to CRLF does not change the version. Swapping two tags or two evidence passages does.
12. **Top-level array or scalar on a line.** `[1, 2]` or `"text"` is a problem (`line must be a JSON object`).

---

## Testing Criteria

Proposed test-case list (section 0.4). The owner approves it before any test code is written. Tests are seen failing first and never weakened. Fixtures are small handmade JSONL strings, built from a helper that returns one valid item dict; no `rag`, no corpus files.

### Model and field rules (`tests/test_golden_parse.py`)

- **S1** A valid item of each of the four types parses into the expected `GoldenItem`, with enums, tuples and strings exactly as written.
- **S2** Each missing field (7 cases) and an unknown field are reported by name; an item missing two fields and carrying one unknown field gives three problems.
- **S3** `id` rules: `k8s-003` and `a1` pass; `K8S-003`, `k8s_003`, `-a`, `a-`, `a--b`, `""`, a 65-character id and a non-string id each give a problem (edge 4).
- **S4** `question` and `golden_answer`: empty, whitespace-only, number, `null` and `true` each give a problem; `"  x "` is accepted and kept with its spaces (edge 8).
- **S5** `type` and `provenance`: an unknown value, a wrong case (`Human`) and a non-string each give a problem.
- **S6** `evidence`: not a list; an element that is not an object; missing `doc_hash` or `text`; an extra key; a `doc_hash` with uppercase, 63 characters or non-hex; an empty or whitespace-only `text`. Each problem path names the index (`evidence[1].doc_hash`) (edge 7).
- **S7** `evidence: []` is accepted for every type (type rules are lint's); a missing `evidence` key is a problem (owner decision 3).
- **S8** `tags`: not a list, a non-string element, an empty string and a duplicate tag each give a problem; `[]` is accepted.

### Parsing behaviour (`tests/test_golden_parse.py`)

- **P1** Duplicate key at the top level and inside an evidence object: each is a problem (edge 1).
- **P2** One line with three different problems gives three problems for that line (edge 2).
- **P3** Line numbers: with blank lines and a malformed JSON line in the middle, problems carry the right 1-based physical line numbers, the clean items are returned and `lines` maps their ids to the right lines (edge 3).
- **P4** A line holding `[1, 2]`, a string or `null` gives `line must be a JSON object` (edge 12).
- **P5** Duplicate id within one text: the first item is kept, the second is reported with the first line number (edge 5).
- **P6** `provenance: draft` is a problem by default and accepted with `allow_draft=True` (edge 6).
- **P7** Blank lines, whitespace-only lines and CRLF line endings produce no problem and the same items as LF.
- **P8** `str(Problem)` gives `"{line} {id} {message}"`, and `-` in place of the id when the line has no string id.
- **P9** Problems are sorted by line.

### Files (`tests/test_golden_load.py`)

- **F1** `read_golden_text`: a missing path, a directory, invalid UTF-8 and a leading BOM each raise `SetupError` naming the file (edges 9, 10).
- **F2** `load_golden` on a clean file returns all items and the same version as `golden_version(parse_golden(text).items)`.
- **F3** `load_golden` on a file with problems raises `GoldenError`; its `problems` hold all of them and its message has one line per problem with the file name in front.
- **F4** `load_golden` rejects `provenance: draft`.
- **F5** An empty file and a blank-only file load as 0 items with the version of `[]`.

### Golden version (`tests/test_golden_version.py`)

- **V1** The version of a fixed two-item fixture equals a hard-coded hex string (pins the canonical form).
- **V2** Unchanged by line order, key order within a line, extra whitespace, blank lines, CRLF, and `é` vs `é` in the source (edge 11).
- **V3** Changed by: one character in `question`, `golden_answer` or an evidence `text`; a different `type` or `provenance`; swapping two tags; swapping two evidence passages; NFC vs NFD of the same word.
- **V4** Zero items give `sha256(b"[]").hexdigest()`.
- **V5** Duplicate ids passed directly to `golden_version` raise `ValueError`.

### Purity

- **U1** `import analytics.golden` in a subprocess leaves `rag` and `analytics.matcher` out of `sys.modules`.

### Make

- **K1** `make test-analytics` runs all of the above green, together with the existing tests.

---

## Dependencies

- Feature 1: the `services/analytics` package, pytest setup, `SetupError` and `make test-analytics`.
- Python 3.13 standard library only. No new packages.
- No change to `rag-service`, `evals/`, protos, center or web. No dependency on features 2 or 3: `doc_hash` format is checked here, manifest membership in feature 5.

## Decisions (Q&A 2026-12-17)

1. **Two entry points.** `parse_golden` collects items and problems (lint); `load_golden` raises `GoldenError`, a `SetupError` listing every problem (slice 1b).
2. **Rule split.** The loader checks schema: fields, types, enums, `id` format, 64-hex `doc_hash`, non-empty strings, duplicate keys and ids unique within one file. Lint keeps type rules, manifest membership, coverage, containment, length, leakage, cross-file ids and question uniqueness.
3. **All seven fields are required.** `unanswerable` items write `"evidence": []` and a `golden_answer` saying the corpus does not state it. `tags` may be `[]`. No defaults.
4. **Golden version hashes content as written**: items sorted by id, canonical JSON with sorted keys, compact separators and ASCII escapes; tag and evidence order count. Full 64-hex SHA-256.
5. **Draft gate as a flag**: `allow_draft=False` by default; lint sets it for the drafts file only; `load_golden` never does.
6. **Id format**: lowercase slug `^[a-z0-9]+(-[a-z0-9]+)*$`, at most 64 characters.
7. **Encoding**: invalid UTF-8 or a BOM is a `SetupError` for the whole file (exit 2).

Agent defaults (owner may veto at plan or gate review):

8. **Strings stored as written.** No stripping, no Unicode normalization: evidence must stay verbatim, and the version must reflect the bytes the author reviewed.
9. **First duplicate id wins.** The later line is reported against the first, so the author fixes the copy, not the original.
10. **Problem text format** `"{line} {id or '-'} {message}"`, where `message` starts with the field path when there is one (`evidence[0].doc_hash: must be 64 lowercase hex characters`); lint prefixes the file name, giving the `golden.drafts.jsonl:12 k8s-003 evidence[0]: ...` form in the feature 5 brief.
11. **File name constants only** in `analytics.paths`; path resolution belongs to lint.
