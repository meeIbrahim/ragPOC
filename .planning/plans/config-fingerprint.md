# Plan: Config fingerprint and `CHUNKER_VERSION`

**Spec**: .planning/specs/config-fingerprint.md
**Epic**: rag-eval-recipe-contracts (feature 4)
**Created**: 2026-12-16
**Status**: done (merge 74167aa)
**Size**: S (about 1 day)

---

## Setup and conventions

- **Stack:** Python only (`services/rag-service`). No Go, proto, event, database or UI change.
- **Branch:** `feature/eval-config-fingerprint` in worktree `.worktrees/eval-config-fingerprint`, from `rag_eval` `f75c52b`. Merge back into `rag_eval`.
- **`.planning` gotcha:** it is tracked on `rag_eval`, so the worktree has a real one. Edit specs and plans through the main checkout. Never `ln -s` it and never `git add .planning` from the worktree.
- **Gate T comes first.** No test code until Ibrahim approves the spec's T1–T13 and A1–A5 and this plan's P1–P5 (task 0).
- **Red first.** Run each new test and see it fail for the expected reason. A missing import in the test is not a valid red.
- **Every commit is green** on the Python suite. Chain test and commit with `&&`, so a red run cannot be committed.
- **Mutation hygiene:** copy a file to `/tmp` before mutating it and restore from the copy. Run Python with `PYTHONDONTWRITEBYTECODE=1`.
- **Pinned literals are independent.** Expected hashes in tests come from hashing a hand-written JSON literal with `shasum -a 256`, never from printing the code's own output.

## Architecture

### Components

| Component | Type | Purpose |
|-----------|------|---------|
| `chunking.CHUNKER_VERSION` | Constant | Version of our parse and split code (req. 1) |
| `rag.core.fingerprint` | Pure module | `parser_version`, `fingerprint_inputs`, `config_fingerprint` (req. 3–7) |
| `startup.log_fingerprint` | Startup helper | One `INFO` line, shared by both processes (req. 8) |
| `tests/golden/update_chunks.py` | Test tool | Builds the current chunks; refuses an unversioned change (req. 11) |
| `tests/golden/chunks.json` | Golden data | Expected chunk text plus the two versions (req. 9) |

**Dependencies:** `core.fingerprint` imports `ingest.chunking` (for the constant) and the `RagConfig` type. `core.wiring` already imports from `ingest`, so this adds no new direction, and `ingest` does not import `core`. The module reads `chunking.CHUNKER_VERSION` through the module object, so a test can patch it in one place.

### New files

| File | Location | Purpose |
|------|----------|---------|
| `fingerprint.py` | `services/rag-service/src/rag/core/` | The fingerprint and the parser version string |
| `test_fingerprint.py` | `services/rag-service/tests/` | T1–T9 |
| `test_chunk_golden.py` | `services/rag-service/tests/` | T10, T11 |
| `update_chunks.py`, `chunks.json` | `services/rag-service/tests/golden/` | Regeneration script and golden data |
| `golden.pdf`, `golden.md`, `golden.txt` | `services/rag-service/tests/fixtures/` | Inputs large enough for at least 3 chunks each; the PDF has 2 pages |

### Files to change

| File | What changes | Why |
|------|--------------|-----|
| `services/rag-service/pyproject.toml` | Exact pins for `pypdf` and `langchain-text-splitters`, with the rollout comment | req. 2, 12 |
| `services/rag-service/uv.lock` | Requirement specifiers only; no resolved version changes | req. 2 (the image builds with `--frozen`) |
| `services/rag-service/src/rag/ingest/chunking.py` | `CHUNKER_VERSION = 1` and its comment | req. 1, 12 |
| `services/rag-service/src/rag/core/startup.py` | `log_fingerprint(rag, logger)` | req. 8 |
| `services/rag-service/src/rag/server.py` | Call it after `warn_unknown_keys`, before `wiring.llm` | req. 8 |
| `services/rag-service/src/rag/consumer.py` | Call it as the first line of `_real_processor`, so stub mode never reaches it | req. 8 |
| `services/rag-service/tests/test_server_entrypoint.py`, `test_consumer_entrypoint.py` | T12 | T12 |
| `services/rag-service/tests/fixtures/make_fixtures.py` | `_pdf` accepts several pages; writes `golden.pdf` | req. 9 |
| `.gitattributes` | `-text` for `golden.md` and `golden.txt`, `binary` for `golden.pdf` | Chunk text depends on line endings |

### Log line

```
index fingerprint c988179ffe06 {"chunk_overlap":150,...}
```

The JSON is the same canonical string that is hashed, so an operator can check the value with `shasum`. It holds no secrets: the 7 inputs are model, sizes, instruction and versions.

### Golden file shape

```json
{"chunker_version": 1, "parser_version": "pypdf==...;langchain-text-splitters==...", "chunk_size": 200, "chunk_overlap": 40,
 "chunks": {"golden.md": ["..."], "golden.pdf": ["..."], "golden.txt": ["..."]}}
```

It is written with `indent=2`, so a diff shows one chunk per line. Sizing was checked on sample text: 200/40 gives 3 or more chunks from about 500 characters.

---

## Tasks

One commit per task unless marked otherwise.

### Phase 0: Gate and baseline

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 0 | **Stop: Gate T.** Ibrahim approves spec T1–T13, A1–A5 and plan P1–P5. | none | Approval recorded in the build notes |
| 0a | Create the worktree and branch from `rag_eval`. Run the `make test` baseline. No commit. | none | Green: Go all ok, 799 Python, 240 web |

### Phase 1: Versions and fingerprint (depends on Phase 0)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 1 | Exact pins. Write T9 (read `pyproject.toml` with `tomllib`; both packages use `==`; pins equal the installed versions). Red: today's specifiers are `>=`. Set the pins and the rollout comment, then run `uv lock`. | `pyproject.toml`, `uv.lock`, `test_fingerprint.py` | T9 green. `uv lock --check` passes. The `uv.lock` diff changes no `version =` line |
| 2 | Fingerprint module. Write T1–T8. Red: first `ModuleNotFoundError`, then wrong values against a stub that returns `""`. Add `CHUNKER_VERSION` and implement the module. | `chunking.py`, `fingerprint.py`, `test_fingerprint.py` | T1–T8 green; T1 is `c988179ffe06` |

Notes for task 2:
- T1 builds its `RagConfig` with `dataclasses.replace` from literals, so it does not depend on any config file. T6 covers the files.
- T4 walks `dataclasses.fields(RagConfig)`. Each field must be in the index set or in an explicit "query or runtime only" set. Each field in the second set is replaced with a sentinel object, which would fail to serialize if it were ever read.
- T3 patches the `version` lookup for one package at a time.

### Phase 2: Golden chunks (depends on task 2)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 3 | Golden inputs. Extend `_pdf` to several pages and check that the existing one-page outputs stay byte-identical. Write the three inputs. The md has headings at two levels, and paragraphs run longer than one chunk. | `make_fixtures.py`, 3 inputs, `.gitattributes` | `text.pdf` and `scanned.pdf` unchanged; `golden.pdf` parses to 2 pages. If a rerun changes `encrypted.pdf`, restore it from a copy |
| 4 | Script and golden test. Write T11 against a temp directory (refuses when chunks changed under the same versions and leaves the file untouched; writes when either version changed; writes when no file exists) and T10. Red: no script, then no `chunks.json`. Implement, generate, and **read the generated chunks** before committing. | `update_chunks.py`, `chunks.json`, `test_chunk_golden.py` | T10, T11 green |
| 4a | Prove T10 detects real changes. Mutate, run, restore: (a) the PDF page join `"\n"` → `"\n\n"`; (b) drop the `.md` branch in `split`; (c) bump `CHUNKER_VERSION` alone. No commit. | none | Each mutation fails T10, with a message naming the fix |

### Phase 3: Startup log (depends on task 2)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 5 | Server. Write T12 (server): the line has the fingerprint and all 7 inputs on a normal start, when the collection is missing, and when `GROQ_API_KEY` is unset. Red: no such line. Add `log_fingerprint` and the call. | `startup.py`, `server.py`, `test_server_entrypoint.py` | T12 (server) green |
| 6 | Consumer. Write T12 (consumer): logged in real mode, also when the collection is missing; not logged in stub mode. Red, then add the call. | `consumer.py`, `test_consumer_entrypoint.py` | T12 (consumer) green |

The stub-mode test passes before the code exists. Prove it by moving the call to `main()` temporarily and seeing it fail.

### Phase 4: Acceptance, review, delivery (depends on Phases 2 and 3)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 7 | Full acceptance: `make test`. Build the rag image (`docker build services/rag-service`) and print `parser_version()` from it, since the container is what the alias will depend on. | none | **T13** green. The image prints `pypdf==6.16.2;langchain-text-splitters==1.1.2` |
| 8 | Review: one `phase-reviewer` round on the branch diff. Fix findings test-first and re-run `make test`. | fixes only | Review PASS |
| 9 | Delivery: local `--no-ff` merge into `rag_eval` after the owner confirms. Update the epic row, build notes and memory. | `.planning` (main checkout) | Owner's choice recorded |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|----------------|-------|-----|
| A | Phase 2 (3, 4, 4a) and Phase 3 (5, 6) | No shared files. One developer can run them in order; nothing is gained by splitting a one-day feature |

| Sequential | Depends on | Why |
|------------|------------|-----|
| 1 | 0a | Baseline first |
| 2 | 1 | Same test file; T8 relies on the pinned versions |
| 4 | 2, 3 | Needs both version values and the inputs |
| 6 | 5 | Uses `log_fingerprint` |
| 7–9 | 4a, 6 | Acceptance on the finished change |

**Epic-level parallelism:** feature 3 (center only) shares no files with this one.

---

## Testing plan (traced to the spec)

| Layer | Tests | Spec item / edge case |
|-------|-------|------------------------|
| Data layer | None (no DB) | — |
| Logic: fingerprint | T1 pin, T2 and T3 sensitive inputs, T4 insensitive fields, T5 format and non-ASCII, T7 two recipes | req. 4–7; edge cases 4, 6, 7, 10 |
| Config and versions | T6 all config files, T8 version string, T9 exact pins | req. 2, 3; edge case 2 |
| Golden | T10 reproduces, T11 refusal, task 4a mutations | req. 9–11; edge case 3 |
| Process entry points | T12 server and consumer | req. 8; edge case 9 (the existing dimension-check tests still apply) |
| Build | T13, plus the image check in task 7 | — |
| Not tested | Edge case 1 (git history, checked in the spec), 5 (known gap), 8 (uncaught by design) | — |
| UI | Not applicable | — |

---

## Defaults (open for veto)

| # | Default | Why |
|---|---------|-----|
| P1 | Branch from `rag_eval`; local `--no-ff` merge | Same as features 1 and 2 |
| P2 | `log_fingerprint` lives in `startup.py`, not `fingerprint.py` | Keeps the fingerprint module pure |
| P3 | Golden inputs are new files, not `evals/corpus` or the demo PDF | Small readable diffs; the eval corpus can change for its own reasons |
| P4 | Tasks 3 and 4 hold generated or data files with their code; task 3 has 5 files | Inputs and their attributes must land together |
| P5 | Task 7 builds the image locally; it starts no service and leaves the running stack alone | Confirms the container's versions without touching live data |

## Gate 2 checklist

**Architecture**
- [x] Follows existing patterns: pure module in `core`, startup helpers in `startup.py`, fixtures from `make_fixtures.py`, entry-point tests with fakes
- [x] Layering: no new import direction; adapters untouched
- [x] Files sit in existing directories (plus `tests/golden/`)

**Task breakdown**
- [x] All files to change are listed (10)
- [x] All new files are listed with locations (8)
- [x] Tasks are small; the over-limit task is flagged (P4)
- [x] Dependencies are clear
- [x] Parallel vs sequential is marked

**Testing**
- [x] Data layer: not applicable
- [x] Logic tests planned (T1–T11)
- [x] Integration: entry-point tests (T12), image check
- [x] UI: not applicable
- [x] Spec edge cases 1–10 are mapped; the three not tested have a reason

---

## Build notes

2026-12-16: Gate T approved (all). Built in worktree `.worktrees/eval-config-fingerprint`, 7 commits, merged `--no-ff` into `rag_eval` as 74167aa. `make test` green; rag image prints `pypdf==6.16.2;langchain-text-splitters==1.1.2`. Review: one phase-reviewer round, PASS; fixed 2 of 3 LOW nits (skipped pinning a literal for the non-ASCII T5 case).
