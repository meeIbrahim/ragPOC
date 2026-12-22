# Plan: Corpus manifest and extracted-text tool

**Spec**: .planning/specs/corpus-manifest.md
**Epic**: rag-eval-golden-set (feature 2)
**Created**: 2026-12-17
**Status**: draft (gate review round 1 folded in)
**Size**: S (1–1.25 day)

---

## Setup and conventions

- **Stack:** Python only: `services/analytics`, plus `evals/corpus/README.md` (table only) and the new `evals/corpus-manifest.json`. No change to `services/rag-service`, Go, protos, events, center or web.
- **Branch:** `feature/eval-corpus-manifest` in worktree `.worktrees/eval-corpus-manifest`, from `rag_eval` `ef1da28`. Merge back into `rag_eval`.
- **`.planning` gotcha:** only `.planning/epics/*` and `evidence-matcher-and-lint.md` are tracked; this spec and plan are untracked, so the worktree does not have them. Read and edit them at the main checkout's absolute path (`/Users/ibrahim/Projects/ragPOC/.planning/...`). Never `ln -s` `.planning` and never `git add .planning` from the worktree.
- **Gate T comes first.** No test code until Ibrahim approves the spec's test-case list (C, H, E incl. E6b, V incl. V5b, T, P, R1–R12, K), this plan's additions (D1–D3, X1), the 4 rules the spec added while writing and the gate-review round 1 rules (task 0).
- **Red first.** Every new test is run and seen failing for the expected reason before the code exists. A missing module counts as red only for the first test of a new module.
- **Every commit is green** on the analytics suite. Chain test and commit with `&&`.
- **Mutation hygiene:** copy a file to `/tmp` before mutating it and restore from the copy. Use `PYTHONDONTWRITEBYTECODE=1`.
- **Import boundary:** `paths`, `manifest`, `readme_table` and `corpus` never import `rag` at module top. Only `extractor` touches `rag`, lazily inside functions, after `require_reference_extractor()`.
- **Monkeypatch at the use site:** commands call `extractor.extract(...)` and `extractor.reference_parser_version()` through the module attribute, so tests patch `analytics.extractor.<name>` once and every command sees it.
- **Exit codes:** setup problems raise `SetupError` (the existing CLI handler prints them and returns 2). Input problems are collected into a list, printed to stderr, and the command returns 1. Setup checks run before input checks, which gives the spec's "2 wins over 1" (requirement 10) by ordering.

## Architecture

### Components

| Component | Type | Purpose |
|-----------|------|---------|
| `analytics.errors` | Pure module | `SetupError` moves here (review LOW 13); `analytics.extractor` re-exports it so `cli.py` and existing tests keep working. Pure modules import it from here, never from `extractor`. |
| `analytics.paths` | Pure module | `find_eval_root(start) -> Path \| None` walks up to the first ancestor that has `evals/corpus/`. `resolve_corpus_paths(corpus, manifest, cwd) -> CorpusPaths` applies the flags or defaults and raises `SetupError` for: not found; `--corpus` not a directory; `--manifest` inside the corpus directory. Reused by features 5 and 6. |
| `analytics.manifest` | Pure module (no `rag`) | `Document` and `Manifest` frozen dataclasses. `parse_manifest(text)` and `load_manifest(path)` are strict and raise `ManifestError(SetupError)` with every problem listed (malformed or missing → exit 2). `render(manifest) -> str` gives the pretty file form. `canonical_json(manifest)` and `corpus_hash(manifest)`. `diff(old, new) -> list[str]` gives the spec's lines. `write_atomic(path, manifest)` writes a temp file in the same directory, then `os.replace`. `Manifest.by_path()` and `by_hash()`. `make_manifest(parser_version, documents)` sorts documents by `path`; the loader and `build_manifest` use it, so a hand-reordered file equals a fresh build (R12). The loader also rejects impossible `path` values and duplicate `doc_hash`, and maps I/O and decode errors (directory, unreadable, non-UTF-8) to `ManifestError`. This is the 1b import surface. |
| `analytics.readme_table` | Pure module | `parse_readme(text) -> (rows: dict[name, Row], problems: list[str])`. `read_readme(path)` maps a missing or non-UTF-8 file to the "README table not found…" problem. |
| `analytics.extractor` | `rag` boundary (extend) | Keeps `SetupError` and `require_reference_extractor()`. Adds `ExtractionFailed(reason, detail)`, `extract(name, data) -> str` (wraps `parser_for(name).parse(data)`, maps `PermanentError.reason`, adds `EMPTY_TEXT` when `not text.strip()`), `is_supported(name) -> bool`, `text_bytes(text) -> bytes` (UTF-8; a `UnicodeEncodeError` becomes `ExtractionFailed(CORRUPT_FILE)`) and `reference_parser_version()` (calls `rag.core.fingerprint.parser_version()`; `PackageNotFoundError` becomes `SetupError`). |
| `analytics.corpus` | Command logic | `corpus_files(dir)` (the `run_eval.py` rule), `doc_hash(bytes)`, `text_sha256(text)`. `build_manifest(paths, progress) -> (Manifest \| None, problems)`. `check_document(entry, corpus_dir, parser_version) -> (text \| None, problems)` reads and extracts once; it reports "not deterministic" only when `doc_hash` and parser version both match. `verify_corpus(paths, progress) -> VerifyResult(problems, warnings, texts_by_path)` (README drift → warnings, via `readme_table`), reused by feature 5. `cmd_manifest`, `cmd_verify` and `cmd_text` only order the checks, call these and format; they return an exit code. Per-file `OSError` → problem line. |
| `analytics.cli` | CLI (extend) | Registers `manifest [--update]`, `verify` and `text PATH` under the existing `corpus` group, each with `--corpus` and `--manifest`. Dispatch is unchanged. |

Dependency direction: `cli → corpus → {paths, manifest, readme_table, extractor}`, and `extractor → rag` (lazy only). `manifest` and `readme_table` import nothing from `analytics` except `SetupError`.

`ManifestError` subclasses `SetupError` so the existing `except SetupError` in `main` maps it to exit 2 with no new handler. Its message holds every problem, one per line.

**Check order** (spec req 6, 7, 8, 10): golden guard → `reference_parser_version()` → path resolution → documents present (`manifest` only; `verify` reports a gone file as exit 1) → load manifest (existing or required) → for `text`, extension check before manifest membership → README → read and extract. All exit-2 conditions are found before the slow extraction, so exit 2 always wins.

**CLI wiring:** `build_parser` currently discards `_group(...)`'s return value; task 7 keeps the `corpus` group parser and calls `add_subparsers(dest="corpus_command")` on it. Each subcommand's `set_defaults(func=...)` overrides the group's `no_subcommand`, so a bare `corpus` still exits 2.

### New files

| File | Location | Purpose |
|------|----------|---------|
| `errors.py` | `services/analytics/src/analytics/` | `SetupError` (moved from `extractor.py`, re-exported there) |
| `paths.py` | `services/analytics/src/analytics/` | Root locator and path resolution |
| `manifest.py` | `services/analytics/src/analytics/` | Manifest model, strict loader, render, canonical JSON, `corpus_hash`, diff, atomic write |
| `readme_table.py` | `services/analytics/src/analytics/` | README table parser |
| `corpus.py` | `services/analytics/src/analytics/` | Corpus file rule, build, check, the three commands |
| `conftest.py` | `services/analytics/tests/` | `make_corpus(tmp_path, files, rows)` fixture, `readme_for(rows)`, session-scoped `tiny_pdf` built in `tmp_path_factory` from a hand-written one-page PDF (Helvetica, a `BT … Tj ET` content stream via pypdf generic objects); the fixture asserts `parse()` returns non-empty text, so it never depends on `evals/corpus`. `run_cli` fixture |
| `test_paths.py` | `services/analytics/tests/` | P1–P3 |
| `test_manifest.py` | `services/analytics/tests/` | H1–H5, D1–D3, E12, R3, R5 (loader level), R11 |
| `test_readme_table.py` | `services/analytics/tests/` | E3, E4 (unit level) |
| `test_corpus_build.py` | `services/analytics/tests/` | E2, E5, E10, R4 at function level |
| `test_corpus_manifest_cmd.py` | `services/analytics/tests/` | C1, C2, E1, E3/E4 via CLI, E6, E6b, E7–E9, E11 (manifest), X1, R1, R2 (manifest), R5, R6, R7, R12 |
| `test_corpus_verify_cmd.py` | `services/analytics/tests/` | C3, V1–V8, V5b, E11 (verify), R2 (verify) |
| `test_corpus_text_cmd.py` | `services/analytics/tests/` | C4, C5, T1–T4, E11 (text), R6 (text), R8, R9, R10 (symlink) |
| `test_real_corpus.py` | `services/analytics/tests/` | C6, C7 |
| `corpus-manifest.json` | `evals/` | Generated by `analytics corpus manifest` and committed (requirement 11) |

### Files to change

| File | What changes | Why |
|------|-------------|-----|
| `services/analytics/src/analytics/extractor.py` | Re-export `SetupError` from `analytics.errors` (task 1a); add `ExtractionFailed`, `extract`, `is_supported`, `text_bytes`, `reference_parser_version` (lazy `rag` imports) | Requirement 5, review LOW 13 |
| `services/analytics/src/analytics/cli.py` | Register the 3 subcommands under `corpus` | Requirements 6–8 |
| `services/analytics/tests/test_extractor.py` | Tests for `extract`: md, txt with a BOM, PDF equal to `parser_for`, unsupported, corrupt, empty | Requirement 5, E5 |
| `services/analytics/README.md` | The three commands, `--update`, path defaults | Nice-to-have |
| `evals/corpus/README.md` | Table becomes `File \| Title \| Source URL \| Licence` (owner approves the hunk) | Requirement 1, Decision 20 |
| `.planning/epics/rag-eval-golden-set.md` (main checkout) | Row 2: plan column, then `done` on merge | Bookkeeping |

No `Makefile` change: `make test-analytics` already runs the whole suite.

## Tasks

### Phase 0: Gate T

| # | Task | Files |
|---|------|-------|
| 0 | Ibrahim approves the spec's test-case list (including E6b, V5b, R1–R12), this plan's D1–D3 and X1, the spec's 4 "added while writing" rules and its gate-review round 1 rules. Create the worktree and branch from `rag_eval` `ef1da28`; `uv sync` in `services/analytics`; baseline `make test-analytics` green. | — |

### Phase 1: Pure core (depends on Phase 0)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 1a | `analytics.errors`: move `SetupError` there; `extractor.py` re-exports it. No new test: the existing suite (S10, S11) stays green and covers it. | `src/analytics/errors.py`, `src/analytics/extractor.py` | existing suite |
| 1b | `analytics.paths`: `find_eval_root`, `resolve_corpus_paths` (resolved paths, `is_relative_to`, missing manifest parent → 2), `CorpusPaths`. Mutation: return `cwd / "evals/corpus"` without walking up; P1 (run from `services/analytics`) must fail. | `src/analytics/paths.py`, `tests/test_paths.py` | P1, P2, P3, R10 (manifest parent) |
| 2 | `analytics.manifest` model and strict loader, `render`, `canonical_json`, `corpus_hash`. Loader rejects impossible paths and duplicate `doc_hash`, maps I/O errors to `ManifestError`; `by_path`, `by_hash`. H1 builds `Manifest` objects directly. H5 imports only `analytics.manifest` and `analytics.paths` here. Mutations: drop the sort by `path` in canonical → H1 red; drop `object_pairs_hook` → H4 (duplicate key) red. | `src/analytics/manifest.py`, `tests/test_manifest.py` | H1, H2, H3, H4, H5, R3, R5 (loader), R11 |
| 3 | `manifest.diff` and `write_atomic`. Mutation: write in place instead of temp + `os.replace` → E12 red. | `src/analytics/manifest.py`, `tests/test_manifest.py` | D1, D2, D3, E12 |
| 4 | `analytics.readme_table`. Extend H5 to import it. Mutation: return on the first problem → the E3 "all reported together" assertion red. | `src/analytics/readme_table.py`, `tests/test_readme_table.py`, `tests/test_manifest.py` (H5 line) | E3, E4 (unit), H5 |

### Phase 2: Extraction boundary (depends on Phase 0; parallel with Phase 1)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 5 | `extractor.extract`, `ExtractionFailed`, `is_supported`, `text_bytes`, `reference_parser_version`, plus the self-contained `tiny_pdf` fixture. Unit tests for a surrogate in `text_bytes` and `PackageNotFoundError` → `SetupError`. Mutation: drop the `strip()` empty check → the `EMPTY_TEXT` test red. Re-run H5 to confirm `import analytics.manifest` still leaves `rag` out of `sys.modules`. | `src/analytics/extractor.py`, `tests/test_extractor.py`, `tests/conftest.py` | Extraction units, E5 (unit), H5 |

### Phase 3: Commands (depends on Phases 1 and 2)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 6 | `corpus.corpus_files`, `doc_hash`, `text_sha256`, `build_manifest` (README rows ↔ files both ways, extraction failures, progress callback), plus `make_corpus` in conftest. Duplicate bytes → "same bytes as". Per-file `OSError` → problem line. Add the `run_cli` fixture. Mutation: stop skipping dotfiles → E10 red. | `src/analytics/corpus.py`, `tests/test_corpus_build.py`, `tests/conftest.py` | E2, E5, E10, R4 |
| 7 | `cmd_manifest` in the fixed check order (E1 raises `SetupError`), existing-manifest states (`old == new` means unchanged), `--update`, malformed replace, output lines; keep the `corpus` group parser and add the `manifest` subcommand in `cli.py`. Mutations: write even when the content differs without `--update` → E6 red; run extraction before loading the existing manifest → R2 red. | `src/analytics/corpus.py`, `src/analytics/cli.py`, `tests/test_corpus_manifest_cmd.py` | C1, C2, E1, E3, E4, E6, E6b, E7, E8, E9, E11, X1, R1, R2, R5, R6, R7, R12 |
| 8 | `check_document` (returns `(text, problems)`; "not deterministic" only when `doc_hash` and parser version match), `verify_corpus` → `VerifyResult` including README-drift warnings via `readme_table` (missing or broken README → warning), `cmd_verify` (formatting only) and the `verify` subcommand. Mutation: report "extraction not deterministic" without checking that the parser version matches → V5b red; without checking `doc_hash` → V2 red. | `src/analytics/corpus.py`, `src/analytics/cli.py`, `tests/test_corpus_verify_cmd.py` | C3, V1–V8, V5b, E11, R2 (verify) |
| 9 | `cmd_text` and the `text` subcommand (no separator → name; else resolve and require the corpus dir as parent; extension check before manifest membership; one `check_document` call whose text is printed via `text_bytes` to `sys.stdout.buffer`; `BrokenPipeError` ends quietly with exit 0). Mutations: skip `check_document` → T3 red; call `extract` again for output → R9 red. | `src/analytics/corpus.py`, `src/analytics/cli.py`, `tests/test_corpus_text_cmd.py` | C4, C5, T1–T4, E11, R6, R8, R9, R10 |

### Phase 4: Real corpus and docs (depends on Phase 3)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 10 | Restructure the `evals/corpus/README.md` table (show Ibrahim the hunk first; he approves the titles and URLs). Add C7. Check `make eval`'s README skip still holds (only the file name matters). | `evals/corpus/README.md`, `tests/test_real_corpus.py` | C7 |
| 11 | From the worktree: `cd services/analytics && uv run analytics corpus manifest`. Read the written file (4 documents, parser version string). Add C6. Run `make test-analytics` from the repo root. Commit the manifest and test together. | `evals/corpus-manifest.json`, `tests/test_real_corpus.py` | C6, K1 |
| 12 | `services/analytics/README.md`: the three commands, path defaults, when to use `--update` (it changes `corpus_hash`), and the rule to copy evidence only from `corpus text`. | `services/analytics/README.md` | — |
| 13 | Review: `/spartan:gate-review` (or the `phase-reviewer` agent) over the branch diff. Fix findings in new commits. Ibrahim then chooses delivery (local `--no-ff` merge into `rag_eval` is the pattern so far). Epic row 2 → `done` via the main checkout. | — | full suite |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---------------|-------|-----|
| A | 1b, 2, 4, 5 (after 1a) | Separate modules and test files; all need only Phase 0 |
| B | 8, 9 | Separate subcommands, after 7 adds the shared `check_document` scaffolding to `corpus.py` (they touch the same 2 source files, so run them in order if one person builds) |
| C | 12 | Docs, any time after 9 |

| Sequential | Depends on | Why |
|-----------|-----------|-----|
| Tasks 1b, 2, 4 | Task 1a | Import `SetupError` from `analytics.errors` |
| Task 3 | Task 2 | Extends `manifest.py` |
| Task 6 | Tasks 1b, 2, 4, 5 | Uses paths, model, README parser and extractor |
| Task 7 | Tasks 3, 6 | Needs `diff`, `write_atomic` and `build_manifest` |
| Task 8, 9 | Task 7 | Need the CLI wiring pattern and `build_manifest` |
| Task 10 | Task 9 | The real README must parse with the finished parser |
| Task 11 | Task 10 | The manifest reads the restructured README |
| Task 13 | Tasks 11, 12 | Review the complete branch |

One person builds 0 → 13 in order; the groups only show what could move.

## Testing plan

No database, API or UI in this feature. All tests are unit or CLI-level in `services/analytics/tests`, with no infra. CLI tests call `cli.main([...])` through a `run_cli` fixture in `conftest.py` (added in task 6, same logic as `test_cli.py`'s `run_main`; `test_cli.py` is left unchanged so task 6 stays at 3 files). Fixture corpora live in `tmp_path`, and every command test passes `--corpus` and `--manifest` explicitly, except P1 and P2.

| Test | Spec link | Kind | How |
|------|-----------|------|-----|
| P1–P3 | Req 9, edges 11, 12 | Unit | Build `tmp/root/evals/corpus` and `tmp/root/services/analytics`; call `resolve_corpus_paths(None, None, cwd=...)`. P2 uses a `tmp` tree with no `evals/` |
| H1–H4 | Req 4, decision 3, edge 4 | Unit | H1 builds `Manifest` objects with reordered documents directly (so the canonical sort is what's tested); H2–H4 use `parse_manifest` on hand-written JSON strings. H3 compares against `hashlib.sha256(b'{"documents":[{...}],"parser_version":"p"}')` written out literally |
| H5 | Req 4, edge 1 | Process | Subprocess: `import analytics.errors, analytics.manifest, analytics.paths, sys; assert "rag" not in sys.modules`; task 4 adds `analytics.readme_table` |
| **D1** (plan) | Req 6 diff | Unit | `diff` lines come out in a fixed order: added, removed and changed by `path`, then `parser_version`, then `corpus_hash` last |
| **D2** (plan) | Req 6 diff | Unit | `changed X:` lists field names in sorted order and never prints a hash value |
| **D3** (plan) | Req 6 | Unit | `diff(m, m)` is empty; parametrized over every field (`doc_hash`, `text_sha256`, `title`, `source_url`, `license`, `parser_version`): changing that one field gives a non-empty diff naming it, and `old != new` |
| E12 | Req 4, edge 9 | Unit | Monkeypatch `os.replace` to raise; old bytes intact; no `*.tmp` sibling left |
| E3, E4 | Req 2, decision 5 | Unit + CLI | Parser units; then one CLI run each, checking exit 1, "nothing written" and the message on stderr |
| Extraction units, E5 | Req 5, decision 4 | Unit | `.md` and a BOM `.txt` decode; `tiny_pdf` text equals `parser_for("x.pdf").parse(bytes)`; `.docx` → `UNSUPPORTED_TYPE`; `b"%PDF-garbage"` → `CORRUPT_FILE`; `"  \n"` → `EMPTY_TEXT` |
| E2, E10, R4 | Req 3, 6, decisions 4, 5, edges 5, 6, 8 | Unit | `build_manifest` on `make_corpus` variants; returns `None` plus the problem list |
| E1 | Req 6 | CLI | Only `README.md` → exit 2, manifest path absent |
| C1, C2 | Req 6, 11 | CLI | Exit 0. File bytes equal `render(...)`. `parser_version` equals the real `parser_version()`. Second run: "manifest unchanged", file bytes, `st_mtime_ns` and `st_ino` unchanged |
| **X1** (plan) | Req 10 | CLI | On `manifest`, progress lines (`[1/2] …`) go only to stderr; stdout holds only the `wrote …` and `corpus_hash:` lines |
| R1, R2 | Req 6, 7, 10 | CLI | R1: E2 and E5 through the CLI, manifest absent or byte-identical. R2: malformed manifest + unlisted file → 2; `verify` with missing manifest + changed file → 2 |
| R5–R10 | Req 4, 5, 8, 9 | CLI | R5 points `--manifest` at a directory and at `b"\xff"`; R6 patches `extract` to return `"\ud800"`; R7 patches `rag.core.fingerprint.parser_version` to raise `PackageNotFoundError`; R8 patches `sys.stdout` with a buffer whose `write` raises `BrokenPipeError`; R9 counts `extract` calls; R10 uses `os.symlink` to a file outside the corpus |
| E6–E9, E6b | Req 6, decision 7, edge 2 | CLI | Mutate a fixture file or monkeypatch `analytics.extractor.reference_parser_version`; check diff lines, exit code and file bytes before and after |
| E11 | Edge 1 | CLI | Monkeypatch `importlib.util.find_spec` to return `None`; each of the 3 subcommands → 2 with `uv sync --group golden` |
| C3, V1–V8, V5b | Req 7, decision 8, edges 2, 3, 7 | CLI | V2 asserts no "not deterministic" line. V5 patches `reference_parser_version`; V5b patches it and `extract`, asserting the version message present and "not deterministic" absent. V6 patches `analytics.extractor.extract` to append `"x"` and asserts "extraction not deterministic" and no `doc_hash` message. V7 edits or deletes the fixture README: warning on stderr, exit 0 |
| C4, C5, T1–T4 | Req 8, decision 6, edge 10 | CLI | `capsysbinary` for exact stdout bytes. T3 and T4 assert `stdout == b""` |
| C6 | Req 11, edge 2 | Integration | `monkeypatch.chdir(Path(__file__).parents[1])` (so the result does not depend on where pytest was started), then `main(["corpus", "verify"])` with default paths → 0. Takes a few seconds (NIST extraction) |
| C7 | Req 1, 2 | Integration | `parse_readme` on the real README → 4 rows, no problems, names equal `corpus_files()` |
| K1 | Req 11 | Make | `make test-analytics` from the repo root, then `make test` |

Every spec edge case maps to a test: 1 → E11, H5, R7; 2 → E8, V5, V5b, T4; 3 → V6; 4 → H1, H4; 5 → E5; 6 → E2; 7 → V7; 8 → E10; 9 → E12; 10 → T1, T2; 11 → P1, P2; 12 → P3.

## Gate 2

- [x] Follows existing patterns: `argparse` subcommands under the scaffold's `corpus` group, with `main(argv) -> int` and `SetupError` → exit 2. The `src/` layout and pytest are as in feature 1. The `corpus_files` rule is mirrored from `run_eval.py`, and the canonical JSON rules from `rag.core.fingerprint`.
- [x] Layering: `cli → corpus → pure modules + extractor → rag` (lazy). Pure modules never import `rag`, and H5 enforces that.
- [x] All new files are listed with locations, and all changed files are listed (including the epic row and the corpus README).
- [x] Tasks are small, one commit each, at most 3 files (task 6 touches `conftest.py` as its third file).
- [x] Dependencies and parallel groups are marked.
- [x] Tests are planned for every spec requirement and edge case; the plan adds D1–D3 and X1.
- N/A: data layer, HTTP API and UI tests (no such layers). The "data" here is the manifest file, covered by H, D and E12.

## Done when

- The spec's C, H, E, V, T, P and K cases and the plan's D1–D3 and X1 pass. Each listed mutation turned its test red and was restored.
- `evals/corpus-manifest.json` is committed. `uv run analytics corpus verify` exits 0 on the branch, and `make test` passes from the repo root.
- The `evals/corpus/README.md` table is restructured with owner-approved wording, and no corpus document's bytes changed (`git diff --stat evals/corpus` shows only `README.md`).
- Epic row 2 shows the spec and plan; its status moves to `done` on merge into `rag_eval`.
