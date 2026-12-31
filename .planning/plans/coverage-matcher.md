# Plan: Normalization and coverage matcher

**Spec**: .planning/specs/coverage-matcher.md
**Epic**: rag-eval-golden-set (feature 3)
**Created**: 2026-12-17
**Status**: done (merge 11c1206)
**Size**: M (1.5–2 d)

---

## Setup and conventions

- **Stack:** Python only, in `services/analytics`. No change to `services/rag-service`, `evals/`, Go, protos, events, center or web.
- **Branch:** `feature/eval-coverage-matcher` in worktree `.worktrees/eval-coverage-matcher`, from `rag_eval` `4b46889`. Merge back into `rag_eval`.
- **`.planning` gotcha:** this spec and plan are untracked, so the worktree does not have them. Read and edit them at the main checkout's absolute path (`/Users/ibrahim/Projects/ragPOC/.planning/...`). Never `ln -s` `.planning` and never `git add .planning` from the worktree.
- **Gate T comes first.** No test code until Ibrahim approves the spec's test-case list (M1–M20, C1–C8, K1–K4, P1–P2), the spec's agent defaults 5–8 and this plan's additions (Z1, and dropping `covered_mask`) (task 0).
- **Red first.** Every new test is run and seen failing for the expected reason before the code exists. A missing module counts as red only for the first test of a new module.
- **Every commit is green** on the analytics suite. Chain test and commit with `&&`.
- **Mutation hygiene:** copy a file to `/tmp` before mutating it and restore from the copy. Use `PYTHONDONTWRITEBYTECODE=1`.
- **Import boundary:** `analytics.matcher` imports only the standard library. `analytics.config` imports `tomllib` and `analytics.errors`. Neither imports `rag`; P1 enforces it for the matcher.
- **Exit codes:** `analytics.config` raises `SetupError` (the existing CLI handler maps it to 2). The matcher raises `ValueError` for caller errors; it never prints.

## Architecture

### Components

| Component | Type | Purpose |
|-----------|------|---------|
| `normalize` | Pure function | NFKC, casefold, NFKC, drop U+00AD, rejoin line-break hyphens, `\w+` tokens (spec req 3) |
| `grams` | Pure function | Set of contiguous `N`-token tuples (req 4) |
| `Passage`, `prepare_passage` | Frozen dataclass + constructor | Normalized passage tokens; `ValueError` under `N` tokens (req 4) |
| `Chunk`, `prepare_chunk` | Frozen dataclass + constructor | One chunk's 3-gram set, formed per chunk (req 4) |
| `coverage` | Pure function | Covered positions / passage tokens over the union of chunk 3-grams (req 5) |
| `coverage_at_k`, `best_coverage_at_k`, `hit_at_k`, `first_hit_rank` | Pure functions | Ranked-list scoring, any-one rule, argument validation (req 6) |
| `Containment`, `containment` | Frozen dataclass + function | Contiguous occurrences plus longest-prefix hint data (req 7) |
| `MatcherConfig`, `Config`, `load_config`, `default_config_path` | Config loader | Strict `[matcher] tau` from `analytics.toml` → `SetupError` (req 8) |

Layering: `matcher` (stdlib only) ← used by feature 5 and slice 1b. `config` (stdlib + `analytics.errors`) is separate; the matcher never calls it.

### New files

| File | Location | Purpose |
|------|----------|---------|
| `matcher.py` | `services/analytics/src/analytics/` | Everything in the Components table except config |
| `config.py` | `services/analytics/src/analytics/` | `load_config`, `default_config_path`, `Config`, `MatcherConfig` |
| `analytics.toml` | `services/analytics/` | `[matcher] tau = 0.8` |
| `test_normalize.py` | `services/analytics/tests/` | M1–M6, P1 |
| `test_matcher.py` | `services/analytics/tests/` | M7–M20 |
| `test_containment.py` | `services/analytics/tests/` | C1–C8, Z1 |
| `test_config.py` | `services/analytics/tests/` | K1–K3 |
| `test_matcher_version.py` | `services/analytics/tests/` | P2 (version pin) |

### Files to change

| File | What changes | Why |
|------|-------------|-----|
| `services/analytics/README.md` | Add a "Matcher" section: normalization steps, the 3-gram rule, τ in `analytics.toml`, when to bump `MATCHER_VERSION` | Spec nice-to-have; F5 and 1b authors read it |
| `.planning/epics/rag-eval-golden-set.md` | Row 3: plan `coverage-matcher`; status `done` on merge | Epic tracking (main checkout only) |

No change to `pyproject.toml` (no new dependencies) or the `Makefile` (`make test-analytics` already runs every test file).

## Tasks

### Phase 0: Gate T

| # | Task | Files |
|---|------|-------|
| 0 | Ibrahim approves the spec's test-case list, the spec's agent defaults 5–8, plan test Z1 and dropping `covered_mask` (plan decision PD1 below). Create the worktree and branch from `rag_eval` `4b46889`; `uv sync` in `services/analytics`; baseline `make test-analytics` green. | — |

### Phase 1: Normalization (depends on Phase 0)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 1 | `matcher.py` with `N`, `MATCHER_VERSION` and `normalize`. Before writing M3, run a throwaway script (in `/tmp`, not committed) that scans all code points for a string where `NFKC(casefold(NFKC(x))) != casefold(NFKC(x))`. Use a found example in M3. If none exists in Python 3.13's Unicode data, drop the second NFKC, tell Ibrahim, and record that in the spec's decision 6 (no dead step). Mutations: remove the line-break rejoin → M4 red; remove the second NFKC → M3 red (only if an example was found); tokenize with `[a-z0-9]+` → M5 red. | `src/analytics/matcher.py`, `tests/test_normalize.py` | M1–M6, P1 |

### Phase 2: Coverage (depends on Phase 1)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 2 | `grams`, `Passage`/`prepare_passage`, `Chunk`/`prepare_chunk`, `coverage`. Fixture for M9: a 20-token passage, and a chunk made of its words reordered into other sentences, padded to about 2,000 characters; assert below 0.8 (compute the real value and note it in the test comment). Mutations: build 3-grams over the concatenated chunk tokens → M11 red; token-set coverage (`len(set(p) & chunk_tokens) / len(p)`) → M9 red; count covered 3-grams instead of positions → M11's `(len - 1) / len` assertion red. | `src/analytics/matcher.py`, `tests/test_matcher.py` | M7–M13 |
| 3 | `coverage_at_k`, `best_coverage_at_k`, `hit_at_k`, `first_hit_rank`, with the `ValueError` rules for `k <= 0`, empty `passages` and τ outside (0, 1]. `first_hit_rank` loops k = 1..len and returns the first hit (at most 10 chunks in 1b, so no incremental union is needed). Mutations: mean instead of max → M19 red; `>` instead of `>=` → M20 red; slice `chunks[k:]` off by one → M16 red. | `src/analytics/matcher.py`, `tests/test_matcher.py` | M14–M20 |

### Phase 3: Containment (depends on Phase 1; parallel with Phase 2)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 4 | `Containment` and `containment`. Scan only document positions whose token equals the passage's first token; for each, extend while tokens match; record full matches and the longest prefix (first on ties). Mutations: return `contained` when `coverage` against the whole document is 1.0 → C4 red; keep the latest instead of the first longest prefix → C7 red. Add Z1 (needs the `golden` group, already default). | `src/analytics/matcher.py`, `tests/test_containment.py` | C1–C8, Z1 |

### Phase 4: Config (depends on Phase 0; parallel with Phases 1–3)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 5 | `config.py` and `analytics.toml`. `default_config_path()` = `Path(__file__).resolve().parents[2] / "analytics.toml"` (`src/analytics/config.py` → `services/analytics`). Collect every problem, then raise one `SetupError` listing them. `isinstance(tau, bool)` is rejected before the number check. Mutations: ignore unknown keys → K2 red; accept `bool` → K2 red; return on the first problem → K2's "several problems listed" assertion red. | `src/analytics/config.py`, `analytics.toml`, `tests/test_config.py` | K1–K3 |

### Phase 5: Version pin, docs, review (depends on Phases 2–4)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 6 | Version pin test. A fixed list of inputs (from M1–M5, M8, M9, M11, C3, C8) is run through `normalize`, `coverage` and `containment`; the results are serialized as canonical JSON (`sort_keys=True`, compact separators) and hashed. `PINNED = {"1": "<sha256>"}`. The test fails when `PINNED.get(MATCHER_VERSION)` differs, and its message says "matcher behaviour changed: bump MATCHER_VERSION and add a PINNED entry". Mutation: stop removing U+00AD → P2 red. | `tests/test_matcher_version.py` | P2 |
| 7 | `services/analytics/README.md` "Matcher" section. Run `make test-analytics` from the repo root, then `make test`. | `services/analytics/README.md` | K4 |
| 8 | Review: `/spartan:gate-review` (or the `phase-reviewer` agent) over the branch diff. Fix findings in new commits. Ibrahim then chooses delivery (a local `--no-ff` merge into `rag_eval` is the pattern so far). Epic row 3 → plan filled in and `done`, via the main checkout. | — | full suite |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---------------|-------|-----|
| A | 1, 5 | Separate modules and test files |
| B | 2–3, 4 | Both need only `normalize` and `prepare_passage`; 4 adds a separate test file. They share `matcher.py`, so one builder runs them in order |

| Sequential | Depends on | Why |
|-----------|-----------|-----|
| Task 2 | Task 1 | Uses `normalize` |
| Task 3 | Task 2 | Uses `coverage` and `Chunk` |
| Task 4 | Task 2 | Uses `Passage` (C4 also uses `coverage`) |
| Task 6 | Tasks 3, 4 | Pins the output of every behaviour |
| Task 7 | Tasks 5, 6 | Documents the finished API and config |
| Task 8 | Task 7 | Reviews the complete branch |

One person builds 0 → 8 in order; the groups only show what could move.

## Testing plan

No database, HTTP API or UI in this feature. All tests are unit tests in `services/analytics/tests` with no infra, except Z1 (reads the real corpus through the reference extractor, as `test_real_corpus.py` already does).

| Test | Spec link | Kind | How |
|------|-----------|------|-----|
| M1–M6 | Req 3, edges 3–6 | Unit | Parametrized pairs `(input, expected tokens)`; M3 includes the idempotence check |
| P1 | Req 1 | Process | Subprocess: `import analytics.matcher, sys; assert "rag" not in sys.modules` |
| M7–M13 | Req 4, 5, edges 1, 2, 7, 8 | Unit | Handmade passages and chunks; exact float asserts where the value is a simple fraction, `< 0.8` for M9 |
| M14–M20 | Req 6, edges 9, 10 | Unit | Ranked lists of 1–5 chunks; M18 permutes chunks after rank k with a fixed list of permutations (no randomness) |
| C1–C8 | Req 7, edges 4, 11, 12 | Unit | Token lists built with `normalize`; assert every `Containment` field |
| **Z1** (plan) | Req 7, decision 3 | Integration | For each of the 4 corpus documents: extract with `analytics.extractor`, `normalize`, take tokens `[100:130]` as a passage, and assert that `containment` finds it at an index ≤ 100 and that `coverage` over the whole document (one `Chunk`) is 1.0. Catches a normalization that breaks on real text (PDF, Gutenberg) and checks containment speed on the 160 KB Jekyll text |
| K1–K3 | Req 8, edge 13 | Unit | Real `analytics.toml` for K1; `tmp_path` files for K2 and K3; `pytest.raises(SetupError)` and check every expected problem is in the message |
| P2 | Req 9 | Unit | Hash pin, as in task 6 |
| K4 | Req 10 | Make | `make test-analytics` from the repo root, then `make test` |

Every spec edge case maps to a test: 1 → M9; 2 → M8, M11; 3 → M1–M3; 4 → M4, C8; 5 → M5; 6 → M5; 7 → M12; 8 → M13; 9 → M14, M17; 10 → M15, M19; 11 → C2; 12 → C5; 13 → K2.

## Plan decisions (for Gate T)

- **PD1. `covered_mask` is not built.** It's a spec nice-to-have with no caller in features 4–6. `coverage` is written so that a mask can be extracted later without a behaviour change, and the P2 pin would confirm that.
- **PD2. Z1 is added.** It's the only check that normalization and containment behave on the real extracted text, and it runs in the existing suite.

## Gate 2

- [x] Follows existing patterns: `src/` layout, pytest, `SetupError` → exit 2 and frozen dataclasses as in `analytics.manifest`; config parsed with the standard library like the manifest's strict loader.
- [x] Layering: `matcher` is stdlib-only and has no callers in this feature; `config` is separate. P1 enforces the `rag` boundary.
- [x] All new files are listed with locations; all changed files are listed (README, epic row).
- [x] Tasks are small, one commit each, at most 3 files.
- [x] Dependencies and parallel groups are marked.
- [x] Tests are planned for every spec requirement and edge case; the plan adds Z1.
- N/A: data layer, HTTP API and UI tests (no such layers).

## Done when

- The spec's M1–M20, C1–C8, K1–K4 and P1–P2 and the plan's Z1 pass. Each listed mutation turned its test red and was restored.
- `make test` passes from the repo root on the branch.
- `analytics.toml` is committed with `tau = 0.8`, and `MATCHER_VERSION == "1"` is pinned in `PINNED`.
- Epic row 3 shows the spec and plan; its status moves to `done` on merge into `rag_eval`.
