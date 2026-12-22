# Plan: Golden item schema, loader and golden version

**Spec**: .planning/specs/golden-schema.md
**Epic**: rag-eval-golden-set (feature 4)
**Created**: 2026-12-17
**Status**: built, review PASS (2 rounds), merged into rag_eval
**Size**: S (1 d)

---

## Setup and conventions

- **Stack:** Python only, in `services/analytics`. No change to `services/rag-service`, `evals/`, Go, protos, events, center or web.
- **Branch:** `feature/eval-golden-schema` in worktree `.worktrees/eval-golden-schema`, from `rag_eval` `11c1206`. Merge back into `rag_eval`.
- **`.planning` gotcha:** this spec and plan are untracked, so the worktree does not have them. Read and edit them at the main checkout's absolute path (`/Users/ibrahim/Projects/ragPOC/.planning/...`). Never `ln -s` `.planning` and never `git add .planning` from the worktree.
- **Gate T comes first.** No test code until Ibrahim approves the spec's test-case list (S1–S8, P1–P9, F1–F5, V1–V5, U1, K1), the spec's agent defaults 8–11 and this plan's decisions PD1–PD4 (task 0).
- **Red first.** Every new test is run and seen failing for the expected reason before the code exists. A missing module counts as red only for the first test of a new module.
- **Every commit is green** on the analytics suite. Chain test and commit with `&&`.
- **Mutation hygiene:** copy a file to `/tmp` before mutating it and restore from the copy. Use `PYTHONDONTWRITEBYTECODE=1`.
- **Import boundary:** `analytics.golden` imports only the standard library and `analytics.errors`. U1 enforces no `rag` and no `analytics.matcher`.
- **Exit codes:** `read_golden_text` and `load_golden` raise `SetupError` / `GoldenError(SetupError)` (the existing CLI handler maps them to 2). `golden_version` raises `ValueError` for caller errors. Nothing prints.
- **Pattern to follow:** `analytics.manifest` (strict loader that collects every problem, `object_pairs_hook` for duplicate keys, frozen dataclasses, canonical JSON with `sort_keys=True, separators=(",", ":"), ensure_ascii=True`). Reuse its style; do not import from it (different domain, no shared helper worth extracting for one caller).

## Architecture

### Components

| Component | Type | Purpose |
|-----------|------|---------|
| `ItemType`, `Provenance` | `StrEnum` | PRD 6.6 enums; `draft` gated by caller (spec req 2, 5) |
| `Evidence`, `GoldenItem` | Frozen dataclasses | The item model, field order as PRD 6.6 (req 2) |
| `Problem` | Frozen dataclass | `line`, `item_id`, `message`; `__str__` = `"{line} {id or '-'} {message}"` (req 4) |
| `GoldenParse` | Frozen dataclass | `items`, `lines` (id → line), `problems` (req 4) |
| `parse_golden` | Pure function | Line-by-line strict parse, collects every problem (req 3, 4, 5) |
| `_item` (private) | Pure function | Validates one decoded object, returns `GoldenItem` or `None` and appends problems (req 3) |
| `read_golden_text` | File reader | Strict UTF-8, BOM and missing/dir/unreadable → `SetupError` (req 6) |
| `GoldenSet`, `GoldenError`, `load_golden` | Dataclass, error, loader | Strict path for slice 1b (req 6) |
| `golden_version` | Pure function | SHA-256 of canonical JSON of items sorted by id (req 7) |
| `GOLDEN_NAME`, `DRAFTS_NAME` | Constants in `analytics.paths` | File names under `evals/` (req 8) |

Layering: `golden` (stdlib + `errors`) ← used later by feature 5 (lint), feature 6 (`show`) and slice 1b. No caller in this feature.

### New files

| File | Location | Purpose |
|------|----------|---------|
| `golden.py` | `services/analytics/src/analytics/` | Everything in the Components table except the path constants |
| `test_golden_parse.py` | `services/analytics/tests/` | S1–S8, P1–P9 |
| `test_golden_load.py` | `services/analytics/tests/` | F1–F5, U1 |
| `test_golden_version.py` | `services/analytics/tests/` | V1–V5 |

### Files to change

| File | What changes | Why |
|------|-------------|-----|
| `services/analytics/src/analytics/paths.py` | Add `GOLDEN_NAME = "golden.jsonl"`, `DRAFTS_NAME = "golden.drafts.jsonl"` | Spec req 8 |
| `services/analytics/tests/test_paths.py` | One assertion on the two constants | Pins req 8 |
| `services/analytics/README.md` | Add a "Golden set schema" section after "Matcher": fields and rules, `draft` gate, what changes the golden version | Spec nice-to-have; F5, F6 and 1b authors read it |
| `.planning/epics/rag-eval-golden-set.md` | Row 4: plan `golden-schema`; status `done` on merge | Epic tracking (main checkout only) |

No change to `pyproject.toml` (no new dependencies) or the `Makefile` (`make test-analytics` already runs every test file).

## Tasks

### Phase 0: Gate T

| # | Task | Files |
|---|------|-------|
| 0 | Ibrahim approves the spec's test-case list, agent defaults 8–11 and PD1–PD4. Create the worktree and branch from `rag_eval` `11c1206`; `uv sync` in `services/analytics`; baseline `make test-analytics` green. | — |

### Phase 1: Model and field rules

| # | Task | Files | Tests |
|---|------|-------|-------|
| 1 | `golden.py` with the enums, `Evidence`, `GoldenItem`, `Problem`, `GoldenParse`, and a first `parse_golden` that handles one valid line per type, plus field presence and unknown fields. Test helper `item(**overrides) -> dict` and `line(d) -> str` live at the top of `test_golden_parse.py`. Mutation: drop the unknown-field check → S2 red. | `src/analytics/golden.py`, `tests/test_golden_parse.py` | S1, S2 |
| 2 | Per-field rules: `id` regex and length, non-empty strings (bool and numbers rejected), enums, `evidence` shape and 64-hex `doc_hash`, `tags` list/non-empty/unique. All problems on a line collected. Mutations: `isinstance(x, str)` check removed for `question` → S4 red; `re.match` instead of `re.fullmatch` for `id` → S3 (`a-` or 65-char case) red; accept `Human` via `.lower()` → S5 red; allow duplicate tags → S8 red. | `src/analytics/golden.py`, `tests/test_golden_parse.py` | S3–S8 |

### Phase 2: Parsing behaviour (depends on Phase 1)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 3 | Line handling: `split("\n")` (not `splitlines()`, see P10), skip blank and whitespace-only lines, duplicate keys via `object_pairs_hook` (top level and evidence objects), invalid JSON per line, non-object lines, duplicate ids within the text (PD2), the `allow_draft` gate, problem sorting and `Problem.__str__`. Mutations: plain `json.loads` → P1 red; stop on the first problem of a line → P2 red; keep the later duplicate id → P5 red. | `src/analytics/golden.py`, `tests/test_golden_parse.py` | P1–P9 |

### Phase 3: Files and version (depends on Phase 2; tasks 4 and 5 parallel)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 4 | `read_golden_text`, `GoldenSet`, `GoldenError`, `load_golden`. Read bytes, reject a leading `b"\xef\xbb\xbf"`, decode with `"utf-8"` strict (`UnicodeDecodeError` → `SetupError`). `GoldenError.problems` and a message with `{file name}:{problem}` per line. U1 as a subprocess check. Mutations: decode with `"utf-8-sig"` → F1 BOM case red; `allow_draft=True` in `load_golden` → F4 red. | `src/analytics/golden.py`, `tests/test_golden_load.py` | F1–F5, U1 |
| 5 | `golden_version`. Item dict built explicitly per field (enum `.value`, lists from tuples), sorted by `id`, canonical JSON, SHA-256 hex. V1's pinned hex is computed once from the implementation, then checked by hand against `hashlib.sha256(<literal canonical string>)` written out in the test, so the pin is not just "whatever the code says". Mutations: drop the sort by `id` → V2 red; sort tags before hashing → V3 red; default `separators` → V1 red. (`ensure_ascii=False` is not a useful mutation for V2: `json.loads` decodes `é` and `é` to the same string either way. It changes the hash, so V1 catches it.) | `src/analytics/golden.py`, `tests/test_golden_version.py` | V1–V5 |

### Phase 4: Paths, docs, review (depends on Phase 3)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 6 | `GOLDEN_NAME`, `DRAFTS_NAME` in `paths.py`; one assertion in `test_paths.py`. README "Golden set schema" section. Run `make test-analytics` from the repo root, then `make test`. | `src/analytics/paths.py`, `tests/test_paths.py`, `README.md` | K1 |
| 7 | Review: `/spartan:gate-review` (or the `phase-reviewer` agent) over the branch diff. Fix findings in new commits. Ibrahim chooses delivery (local `--no-ff` merge into `rag_eval` so far). Epic row 4 → plan filled in and `done`, via the main checkout. | — | full suite |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---------------|-------|-----|
| A | 4, 5 | Separate test files; both only need `GoldenItem` and `parse_golden`. They share `golden.py`, so one builder runs them in order |
| B | 6 (paths part) | Independent of `golden.py`; could go any time after task 0 |

| Sequential | Depends on | Why |
|-----------|-----------|-----|
| Task 2 | Task 1 | Extends the item validator |
| Task 3 | Task 2 | Line handling wraps the validator |
| Task 4 | Task 3 | `load_golden` calls `parse_golden` |
| Task 5 | Task 3 | V2 builds items through `parse_golden` |
| Task 6 | Tasks 4, 5 | README documents the finished API |
| Task 7 | Task 6 | Reviews the complete branch |

One person builds 0 → 7 in order; the groups only show what could move.

## Testing plan

No database, HTTP API or UI in this feature. All tests are unit tests in `services/analytics/tests` with no infra and no corpus files.

| Test | Spec link | Kind | How |
|------|-----------|------|-----|
| S1–S8 | Req 2, 3, edges 4, 7, 8 | Unit | `item(**overrides)` helper builds a valid dict; each case overrides or deletes one field; parametrized; assert the exact problem path appears |
| P1–P9 | Req 4, 5, edges 1–3, 5, 6, 12 | Unit | Multi-line texts built from `line(item(...))`; P1 duplicate keys written as raw strings (a dict cannot hold them) |
| F1–F5 | Req 6, edges 9, 10 | Unit | `tmp_path` files written as bytes (BOM, `b"\xff"`), a directory, a missing path |
| U1 | Req 1 | Process | Subprocess: `import analytics.golden, sys; assert "rag" not in sys.modules and "analytics.matcher" not in sys.modules` |
| V1–V5 | Req 7, edge 11 | Unit | V1 pinned hex; V2 rewrites the same items with shuffled lines, reordered keys (`json.dumps` of a reversed dict), `indent`-free extra spaces, blank lines, CRLF and `é`; V3 one change per case; V4 literal `sha256(b"[]")`; V5 two `GoldenItem`s with one id |
| K1 | Req 9 | Make | `make test-analytics` from the repo root, then `make test` |

Every spec edge case maps to a test: 1 → P1; 2 → P2; 3 → P3; 4 → S3, P8; 5 → P5; 6 → P6, F4; 7 → S6, S8; 8 → S4, S6; 9 → F1, F5, V4; 10 → F1, V2; 11 → V2, V3; 12 → P4.

## Plan decisions (for Gate T)

- **PD1. `render_item` is not built.** Spec nice-to-have with no caller in features 4–6. Feature 6 or a later `promote` adds it with a round-trip test.
- **PD2. Duplicate id detection uses any line with a string `id`, even one that has other problems.** Otherwise fixing an unrelated problem on the first line would suddenly reveal a duplicate on a later one, and the author would see problems appear one round at a time. The first such line owns the id; a later line with the same id is reported, and it is left out of `items` even if it is otherwise clean.
- **PD3. JSON `NaN`/`Infinity` constants are not special-cased.** No schema field is numeric, so any number is already a type problem.
- **PD4. No shared helper with `manifest.py`.** The duplicate-key hook is six lines; extracting it for two callers with different error types adds coupling for no gain. Revisit if a third strict loader appears.

## Gate 2

- [x] Follows existing patterns: `src/` layout, pytest, `SetupError` → exit 2, frozen dataclasses, strict collect-all loader and canonical JSON as in `analytics.manifest`.
- [x] Layering: `golden` is stdlib + `errors` only, with no callers in this feature. U1 enforces the `rag` and matcher boundary.
- [x] All new files are listed with locations; all changed files are listed (`paths.py`, `test_paths.py`, README, epic row).
- [x] Tasks are small, one commit each, at most 3 files.
- [x] Dependencies and parallel groups are marked.
- [x] Tests are planned for every spec requirement and every edge case (map above).
- N/A: data layer, HTTP API and UI tests (no such layers).

## Done when

- The spec's S1–S8, P1–P9, F1–F5, V1–V5, U1 and K1 pass. Each listed mutation turned its test red and was restored.
- `make test` passes from the repo root on the branch.
- Epic row 4 shows the spec and plan; its status moves to `done` on merge into `rag_eval`.
