# Plan: `lint` CLI and chunker round-trip check

**Spec**: .planning/specs/golden-lint.md
**Epic**: rag-eval-golden-set (feature 5)
**Created**: 2026-12-17
**Status**: done (built and reviewed on feature/eval-golden-lint; merge pending)
**Size**: M (2.5–3 d)

---

## Setup and conventions

- **Stack:** Python only, in `services/analytics`, plus one new empty file `evals/golden.jsonl`. No change to `services/rag-service`, `evals/corpus/`, `deploy/`, Go, protos, center or web.
- **Branch:** `feature/eval-golden-lint` in worktree `.worktrees/eval-golden-lint`, from `rag_eval` `55c7b09`. Merge back into `rag_eval`.
- **`.planning` gotcha:** spec and plan are untracked, so the worktree does not have them. Read and edit them at the main checkout's absolute path (`/Users/ibrahim/Projects/ragPOC/.planning/...`). Never `ln -s` `.planning` and never `git add .planning` from the worktree.
- **Gate T comes first.** No test code until Ibrahim approves the spec's test-case list (C1–C3, R1–R2, X1–X10, T1–T7, F1–F5, O1–O7, G1–G2, U1, K1), the spec's agent defaults 5–11 and this plan's PD1–PD8 (task 0).
- **Red first.** Every new test is run and seen failing for the expected reason before the code exists. A missing module counts as red only for the first test of a new module.
- **Every commit is green** on the analytics suite. Chain test and commit with `&&`.
- **Mutation hygiene:** copy a file to `/tmp` before mutating it and restore from the copy (never `git checkout <file>`). Use `PYTHONDONTWRITEBYTECODE=1`.
- **Import boundary:** `analytics.matcher` stays free of `rag` and I/O. `analytics.roundtrip` and `analytics.lint` import `rag` only inside functions, through one boundary function each (as `analytics.extractor` does). U1 checks this.
- **Exit codes:** setup problems raise `SetupError` (the existing CLI handler maps it to 2). Item and corpus problems are data in `LintResult`; `cmd_lint` maps them to 1. Nothing else is caught.
- **Pattern to follow:** `analytics.corpus` (pure-result function plus a thin `cmd_*`, `_err`/`_progress` on stderr, `_setup` with a fixed exit-2 order) and `analytics.config` (strict loader that reports every problem at once).

## Spike result (2026-12-17, throwaway, `/tmp/golden-lint-spike/`)

The real corpus was split with `rag.ingest.chunking.split` for configs 1000/150, 2000/300, 1000/0, 500/40, 300/0 and 200/0, and each placement rule was tried on the result:

| Placement rule | Result |
|---|---|
| Token search from the previous chunk's start (the spec's wording) | Wrong silently: in `rust-ownership.md` the heading chunk "The `String` Type" matched the tail of the previous chunk ("introducing the `String` type"), so 3 tokens were reported in no chunk. |
| Token search inside the window `[previous start + 1, previous end]` | Fails outright on 4 markdown cases, for the same reason (the earliest match inside the window is the wrong one). |
| Character anchor: `text.find(chunk, previous char start + 1)`, then token index `len(normalize(text[:start]))` | Correct for all markdown and text cases. Fails on 3 NIST cases, where the split cuts a hyphenated line break (`infor-\n`) and the prefix count is off by one. |
| **Character anchor, then token check within ±2 of that index, with a cut edge token allowed (PD1)** | **All 24 cases (4 documents × 6 configs) placed.** NIST needs the edge-token tolerance in 4 cases; the real config 1000/150 needs none. About 0.5 s for the whole corpus at 1000/150. |

Other facts from the spike:
- Every chunk is an exact substring of the extracted text.
- At 200/0, one `kubernetes-pods.md` token falls in no chunk. A passage over it correctly fails the round-trip. So X1 asserts full token coverage only on fixtures, not on the real corpus (PD6).
- `kubernetes-pods.md` is 44 chunks at 1000/150 (the epic says about 30). The saturation risk in the epic still holds.

## Architecture

### Components

| Component | Type | Purpose |
|-----------|------|---------|
| `LintConfig` | frozen dataclass in `analytics.config` | The `[lint]` table, strictly validated (spec req 12) |
| `ChunkConfig`, `load_chunk_configs` | `analytics.roundtrip` | Read `[rag] chunk_size`/`chunk_overlap` from each recipe config (spec req 10, owner decision 2) |
| `split_document` | `analytics.roundtrip`, rag boundary | The one place that imports `rag.ingest.chunking.split` (lazily) |
| `PlacedChunk`, `place_chunks` | `analytics.roundtrip` | Character anchor plus token check (PD1); `SetupError` is wrong here, so it raises `PlacementError` (a plain exception turned into a problem line by lint) |
| `roundtrip_problems` | `analytics.roundtrip` | Coverage over the chunks that overlap each occurrence; 1.0 or ≥ τ by overlap (spec req 10, agent default 5) |
| `lint`, `LintResult` | `analytics.lint` | Pure result: corpus gate, schema, cross-file, type, membership, per-passage rules, leakage, round-trip, summary (spec reqs 3–11, 15) |
| `cmd_lint` | `analytics.lint` | Exit-2 setup order, formatting, exit code (spec reqs 1, 2, 11) |
| `golden lint` subcommand | `analytics.cli` | Flags `--golden`, `--drafts [PATH]`, `--corpus`, `--manifest`, `--config` |

### New files

| File | Location | Purpose |
|------|----------|---------|
| `roundtrip.py` | `services/analytics/src/analytics/` | Chunk configs, placement, round-trip check |
| `lint.py` | `services/analytics/src/analytics/` | Lint rules, `lint()`, `cmd_lint` |
| `test_roundtrip.py` | `services/analytics/tests/` | R1–R2, X1–X9, U1 |
| `test_lint.py` | `services/analytics/tests/` | T1–T7, F1–F5, X10 |
| `test_lint_cmd.py` | `services/analytics/tests/` | O1–O7 |
| `test_golden_roundtrip.py` | `services/analytics/tests/` | G1–G2 on the real repo |
| `golden.jsonl` | `evals/` | Empty, committed (owner decision 3) |

### Files to change

| File | What changes | Why |
|------|-------------|-----|
| `services/analytics/src/analytics/config.py` | `LintConfig`; `Config.lint`; `[lint]` validation; `recipe_configs` resolved against the toml's folder | Spec req 12, agent default 7 |
| `services/analytics/analytics.toml` | `[lint]` table with the five keys | Spec req 12 |
| `services/analytics/tests/test_config.py` | C1–C3; existing fixtures gain a valid `[lint]` table (PD2) | Missing `[lint]` is now an error |
| `services/analytics/tests/golden_helpers.py` | `lint_corpus` helper (tiny corpus + manifest + golden/drafts files + a `[lint]` config pointing at a tmp recipe config) | Shared by `test_lint.py` and `test_lint_cmd.py` |
| `services/analytics/src/analytics/cli.py` | `golden lint` subparser | Spec req 1 |
| `services/analytics/README.md` | "Lint" section: command, rules, exit codes, `[lint]` keys, the round-trip and how slice 1c adds a recipe config | Docs |

## Tasks

### Phase 0: Gate T

| # | Task | Files | Tests |
|---|------|-------|-------|
| 0 | Ibrahim approves the spec's test-case list, agent defaults 5–11 and PD1–PD8. On approval of PD1, amend the spec: requirement 10's "Placement" bullet and X2/X3 (main checkout path). Create the worktree and branch from `rag_eval` `55c7b09`; `uv sync` in `services/analytics`; baseline `make test-analytics` green. | spec only | — |

### Phase 1: Config (depends on Phase 0)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 1 | `LintConfig` and `[lint]` loading in `load_config`: every problem at once, ints not bool, `3 <= min <= max`, `leakage_ngram >= 1`, `full_coverage_min_overlap >= 0`, `recipe_configs` a non-empty list of unique non-empty strings, resolved against `path.parent`. Add the `[lint]` table to `analytics.toml`. Update the existing config fixtures (PD2). Mutations: accept `true` for an int → C2 red; resolve against cwd → C1 red; drop the duplicate check → C2 red. | `config.py`, `analytics.toml`, `tests/test_config.py` | C1–C3 |

### Phase 2: Round-trip library (depends on Phase 1; tasks 2→3→4 sequential, same module)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 2 | `ChunkConfig`, `load_chunk_configs` (each file via `tomllib`; `[rag]` ints; `0 <= overlap < size`; `SetupError` naming the file, every problem at once; `source` = the path as written in `recipe_configs`), and `split_document(text, name, config)` with the lazy `rag` import. U1 subprocess check. Mutations: allow `overlap == size` → R2 red; import `rag` at module top → U1 red. | `roundtrip.py`, `tests/test_roundtrip.py` | R1, R2, U1 |
| 3 | `place_chunks(text, doc_tokens, chunk_texts) -> list[PlacedChunk]` per PD1: `text.find(chunk, last_start + 1)`; prefix token count kept incrementally (PD7); exact match within ±2 tokens, then a cut-edge match (first or last token differs, interior equal); token-less chunks skipped; anything else raises `PlacementError(chunk index, reason)`. `PlacedChunk` holds `start`, `end`, `index` and the prepared `matcher.Chunk`. Mutations: search from 0 instead of `last_start + 1` → X2 red; drop the edge tolerance → X3 (cut edge) red; widen to ±10 → X3 (foreign token) still red, so also check that the window is the reason X3 raises (assert the message). | `roundtrip.py`, `tests/test_roundtrip.py` | X1–X3 |
| 4 | `roundtrip_problems(passage, occurrences, placed, config, tau, full_coverage_min_overlap) -> list[str]`: for each occurrence `[o, o + len)`, take the chunks whose span intersects it; `matcher.coverage` over their `Chunk`s; the threshold is 1.0 if `overlap >= full_coverage_min_overlap`, else τ; message per spec req 10 naming the config, the chunk range and the coverage. Every occurrence must pass (agent default 5). Mutations: `>` instead of `>=` for the overlap threshold → X5 or X6 boundary case red; check only the first occurrence → X9 red; intersect with `<=` (touching spans count) → X4 red (a passage ending at a chunk end pulls in the next chunk). | `roundtrip.py`, `tests/test_roundtrip.py` | X4–X9 |

### Phase 3: Lint rules (depends on Phase 2; tasks 5→8 sequential, same module)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 5 | `lint()` skeleton and `LintResult(problems, warnings, summary)`. Corpus gate through `corpus.verify_corpus` (problems → stop). Parse the golden file (`allow_draft=False`) and drafts (`True`) with `read_golden_text` + `parse_golden`. Cross-file id and normalized-question uniqueness (later line reported). Type rules. Manifest membership. Problems held as `(file order, line, rule order, text)`, sorted at the end. The `lint_corpus` helper in `golden_helpers.py`. Mutations: compare raw questions → F2 red; report the golden line instead of the drafts line → F1 red; `allow_draft=True` for golden → F3 red. | `lint.py`, `tests/test_lint.py`, `tests/golden_helpers.py` | T1, T2, F1–F5 |
| 6 | Per-passage length and containment with the hint (spec req 8.1–8.2): `matcher.prepare_passage` only after the length check passes; containment on the document's tokens (normalized once per document per run); the `not in document` variant when `matched_prefix == 0`; short-circuit order. Mutations: drop the containment check, keep coverage → T4 scattered-3-gram case red; length from constants not config → T3 config case red. | `lint.py`, `tests/test_lint.py` | T3, T4, T6 (length and containment part) |
| 7 | Leakage gate: `leakage_ngram`-token runs of the question against each cited document (answerable) or every manifest document (`unanswerable`); document n-gram sets built once per document per run; one line per item and document, with the first shared run in question order. Mutations: compare against all documents for answerable items → T5 (uncited document) red; n = 4 → T5 (4-token run) red. | `lint.py`, `tests/test_lint.py` | T5 |
| 8 | Wire the round-trip into lint: chunk configs loaded once; `split_document` + `place_chunks` once per cited document per config, cached in the run (PD7); a `PlacementError` becomes one problem line for that document and config, and passages in that document skip the round-trip; the round-trip runs only for contained passages. Mutations: split every manifest document → X10 red; run the round-trip on uncontained passages → T6 red. | `lint.py`, `tests/test_lint.py` | T6 (round-trip part), T7, X10 |

### Phase 4: CLI and output (depends on Phase 3)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 9 | `cmd_lint` and the `golden lint` subparser. Exit-2 order (PD5). Default paths (PD3). Output per spec req 11: problems sorted on stderr, `N problems in M items`, verify warnings and the 0-items warning on stderr, success summary on stdout (type, provenance, document, `golden_version`, and `drafts: N items, clean`). Mutations: print the summary on exit 1 → O2 red; include drafts in `golden_version` → O1 red; read drafts without `--drafts` → F3/O7 red. | `lint.py`, `cli.py`, `tests/test_lint_cmd.py` | O1–O7 |

### Phase 5: Committed golden set, docs, review (depends on Phase 4)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 10 | Commit the empty `evals/golden.jsonl` (0 bytes). `test_golden_roundtrip.py`: G1 (load, verify the real corpus, run the round-trip for every `recipe_configs` entry, no problems, no skip on 0 items) and G2 (`golden lint` on the repo exits 0 with the 0-items warning, run from `services/analytics` and from the repo root). Mutation: make G1 `pytest.skip` on 0 items → the "no skip" assertion red. | `evals/golden.jsonl`, `tests/test_golden_roundtrip.py` | G1, G2 |
| 11 | README "Lint" section. Run `make test-analytics` from the repo root, then `make test`. Run the real CLI once with a scratch drafts file (one good and one bad Kubernetes item) to see the hints, then delete the scratch file. | `services/analytics/README.md` | K1 |
| 12 | Review: `/spartan:gate-review` (or the `phase-reviewer` agent) over the branch diff. Fix findings in new commits. Ibrahim chooses delivery (local `--no-ff` merge into `rag_eval` so far). Epic row 5 → plan filled in and `done`, via the main checkout. | — | full suite |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---------------|-------|-----|
| — | — | None worth splitting: tasks 2–4 share `roundtrip.py`, and tasks 5–9 share `lint.py`. Task 10's file and test could be written in parallel with Phase 3, but G2 needs the CLI, so it stays after task 9. |

| Sequential | Depends on | Why |
|-----------|-----------|-----|
| 1 | 0 | Gate T approval, worktree |
| 2 | 1 | Reads `LintConfig.recipe_configs` |
| 3 | 2 | Places `split_document` output |
| 4 | 3 | Needs `PlacedChunk` |
| 5 | 1 | Needs `LintConfig`; independent of the round-trip until task 8 |
| 6, 7 | 5 | Extend `lint()` |
| 8 | 4, 7 | Wires the round-trip into `lint()` |
| 9 | 8 | Formats the full `LintResult` |
| 10 | 9 | G2 runs the CLI |
| 11, 12 | 10 | Docs and review over the finished branch |

Task 5 may start right after task 1 if tasks 2–4 are slow; it touches no round-trip code.

## Testing plan

| Layer | Tests | Spec trace |
|---|---|---|
| Config | C1–C3, R1–R2 | Reqs 10 (configs), 12; edge 17 |
| Round-trip library | X1–X9, U1 | Req 10; edges 7–11; agent default 5; PD1 |
| Lint rules | T1–T7, F1–F5, X10 | Reqs 3–9; edges 2–6, 12–15 |
| CLI and output | O1–O7 | Reqs 1, 2, 11; edges 1, 16 |
| Committed data | G1–G2 | Reqs 13, 14 |
| Make | K1 | Goal |

Fixtures: tiny `.md` and `.txt` corpora in `tmp_path` built with `make_corpus` and `corpus manifest`, a tmp recipe config with a chosen `chunk_size`/`chunk_overlap` (small sizes so boundaries are easy to place), and items from `golden_helpers.item(...)` with real `doc_hash` values from the tmp manifest. No PDF fixture is needed: the NIST cut-edge case (X3) is a handmade text whose split cuts through `infor-\nmation`. Only G1–G2 touch the real corpus.

Edge-case coverage: 1 → O4, O5; 2 → F4; 3 → F5; 4 → F1, F3; 5 → F2; 6 → T2; 7 → X9; 8 → X8; 9 → X5, X6; 10 → X7; 11 → X3; 12 → T4; 13 → T4 (code-token passage); 14 → T5; 15 → T5; 16 → O3; 17 → R2, O5; 18 → T4 (split word gives the hint).

## Plan decisions (for Gate T)

- **PD1 Placement = character anchor plus token check.** This implements owner decision 4 (chunks as token spans, overlap by span intersection, passages matched on tokens, so whitespace is ignored). Chunks are found with `text.find(chunk, last_start + 1)`, because each chunk is an exact substring and the character position resolves repeated text that a token search cannot (spike: the rust heading case). The token index is then checked within ±2, and a cut edge token is allowed. Anything else raises. The spec's requirement 10 "Placement" bullet and X2/X3 are amended to say this at task 0.
- **PD2 `[lint]` is required** in `analytics.toml`. A missing table is a setup error, the same as `[matcher]`. Existing config-test fixtures gain the table. Slice 1b's image can pass its own config file.
- **PD3 Default paths.** `--golden` and `--drafts` (no value) resolve to `corpus_dir.parent / GOLDEN_NAME` or `DRAFTS_NAME`, next to the manifest, as `resolve_corpus_paths` does for the manifest. Given paths resolve against the cwd.
- **PD4 Module split.** `roundtrip.py` is its own module, because G1 and slice 1b reuse it without lint. `lint.py` holds rules, `lint()` and `cmd_lint`, as `corpus.py` does. No separate leakage module: one caller, about 30 lines.
- **PD5 Exit-2 order**, all before any extraction: `require_reference_extractor`, `load_config`, `load_chunk_configs`, `resolve_corpus_paths`, read the golden file, read the drafts file (if `--drafts`), then `verify_corpus` (which loads the manifest first and raises `ManifestError` before extracting).
- **PD6 Real-corpus coverage.** Tests never assert that every real token lies in some chunk. The spike found one that does not at 200/0, and a passage over it should fail.
- **PD7 Work once per run.** Each document is extracted once (verify), normalized once, and its n-gram set built once. Each cited document is split and placed once per config. The prefix token count in `place_chunks` is incremental, not recomputed from 0 per chunk (the spike's O(n²) version took 2.9 s on Jekyll at 200/0).
- **PD8 `PlacementError` is a problem, not a setup error.** It names the document, config and chunk index; that document's passages skip the round-trip, and lint exits 1. It is not exit 2, because the corpus, config and golden file are all valid; the chunker and the matcher disagree, and that must be investigated (Decision 13).

## Gate 2

**Architecture:**
- [x] Follows existing patterns (`corpus.py` pure result + thin `cmd_*`; `config.py` strict loader; lazy `rag` boundary like `extractor.py`)
- [x] Layering: `cli` → `lint` → `roundtrip`, `corpus`, `golden`, `matcher`; `matcher` and `golden` import no `rag` and no I/O beyond what they had
- [x] Components in `services/analytics/src/analytics/` and tests in `services/analytics/tests/`

**Task breakdown:**
- [x] All files to change listed (6)
- [x] All new files listed with locations (7)
- [x] Each task at most 3 files, one commit
- [x] Dependencies explicit
- [x] Parallel vs sequential marked

**Testing:**
- [x] Data layer: config and recipe-config loading (C, R); committed data (G)
- [x] Business logic: placement, round-trip and every lint rule (X, T, F)
- [x] Integration: CLI exit codes, output and streams (O), the real repo (G2), make (K1)
- [x] UI: not applicable (CLI only)
- [x] Every spec edge case mapped to a test (table above)

## Done when

- Tasks 0–12 are done, with every test in the approved list green and each listed mutation seen red.
- `uv run analytics golden lint` exits 0 on the repo, and `make test` is green.
- Review passes, Ibrahim has chosen delivery, and epic row 5 is `done`.
