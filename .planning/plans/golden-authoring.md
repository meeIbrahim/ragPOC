# Plan: Authoring workflow, `show` and seed items

**Spec**: .planning/specs/golden-authoring.md
**Epic**: rag-eval-golden-set (feature 6)
**Created**: 2026-12-17
**Status**: done (merge f00ad74)
**Size**: M (Part 1 about 1 d; Part 2 about 0.5 d plus Ibrahim's review)

---

## Setup and conventions

- **Stack:** Python only, in `services/analytics`, plus new `evals/golden.README.md` and (Part 2) changes to `evals/golden.jsonl` and `evals/golden.drafts.jsonl`. No change to `services/rag-service`, `evals/corpus/`, `deploy/`, Go, protos, center or web.
- **Two branches (PD8).**
  - Part 1: `feature/eval-golden-authoring` in worktree `.worktrees/eval-golden-authoring`, from `rag_eval` `023f242`. It merges into `rag_eval` after review, so spike #10a can use `show`.
  - Part 2: `feature/eval-golden-seeds` from `rag_eval` after Part 1 merges **and** #10a has run (spec decision 1).
- **`.planning` gotcha:** spec and plan are untracked, so the worktree does not have them. Read and edit them at the main checkout's absolute path (`/Users/ibrahim/Projects/ragPOC/.planning/...`). Never `ln -s` `.planning` and never `git add .planning` from the worktree.
- **Gate T comes first.** No test code until Ibrahim approves the spec's test-case list (N1–N5, S1–S9, H1–H9, D1–D5, C1–C2, K1–K4), the spec's agent defaults A1–A9 and this plan's PD1–PD9 (task 0).
- **Red first.** Every new test is run and seen failing for the expected reason before the code exists. A missing module counts as red only for the first test of a new module.
- **Every commit is green** on the analytics suite. Chain test and commit with `&&`.
- **Mutation hygiene:** copy a file to `/tmp` before mutating it and restore from the copy (never `git checkout <file>`). Use `PYTHONDONTWRITEBYTECODE=1`.
- **Import boundary:** `analytics.matcher` stays free of `rag` and I/O. `analytics.show` reaches `rag` only through `analytics.extractor` and `analytics.corpus`. The existing U1 subprocess check is extended to `analytics.show`.
- **Matcher snapshot:** `normalize` is not touched, so `test_matcher_version.py`'s pinned hash and `MATCHER_VERSION = "1"` stay as they are. If that test goes red, the change is wrong.
- **Exit codes:** setup problems raise `SetupError` (the CLI maps it to 2). Item problems are data in `ShowResult`; `cmd_show` maps them to 1.
- **Pattern to follow:** `analytics.lint` and `analytics.corpus` (a pure-result function plus a thin `cmd_*`, `_err` on stderr, a fixed exit-2 order).

## Spike result (2026-12-17, throwaway, `/tmp/golden-authoring-spike/spans.py`)

PD1's span normalizer, run against `matcher.normalize`:

| Input | Tokens equal | Spans increasing | Time |
|---|---|---|---|
| `jekyll-and-hyde.txt` (29,144 tokens) | yes | yes | 0.046 s |
| `kubernetes-pods.md` (3,798) | yes | yes | 0.006 s |
| `nist-csf-2.0.pdf` (9,843) | yes | yes | 0.015 s |
| `rust-ownership.md` (4,420) | yes | yes | 0.006 s |
| `ﬁnd the ﬁle`, `Ｆｕｌｌ`, `Straße`, `e`+U+0301, `Cur-\nrent`, `infor‐\n  mation`, soft hyphen, CRLF | yes | — | — |

The spans for `ﬁle`, `Cur-\nrent` and `infor‐\n  mation` cover the original characters exactly, including the line break.

## Plan decisions (approved at task 0)

- **PD1 `normalize_spans` algorithm.**
  1. Split the text into whitespace and non-whitespace pieces. NFKC never composes across whitespace, so each piece can be normalized on its own.
  2. ASCII pieces and whitespace map character by character (casefold).
  3. A non-ASCII piece maps character by character when the per-character NFKC/casefold/NFKC output joins to the whole piece's output. Otherwise every output character maps to the whole piece; combining marks hit this case.
  4. Soft hyphens are dropped.
  5. `_LINE_BREAK_HYPHEN` runs on the normalized string, and matched characters are dropped together with their map entries.
  6. `\w+` finds the tokens. A token's span runs from its first character's origin start to its last character's origin end.

  **Guard:** the function compares its token list with `normalize(text)` and raises `RuntimeError("normalize_spans disagrees with normalize")` on a mismatch, which is never silent. The extra `normalize` call costs under 0.05 s per document. It reuses `matcher`'s private regexes; it adds no second copy.
- **PD2 Module `analytics.show`.** It holds the pure functions `find_item`, `locate`, `render_context` and `show_item` (returns `ShowResult`), and `cmd_show`. It takes no `Config`: show has no tunables beyond the module constant `CONTEXT_CHARS = 300` (A1).
- **PD3 Drift check reuses `corpus.check_document` and `corpus.parser_version_problem`.** `check_document` already does one read and one extraction per cited document, compares bytes and `text_sha256`, and returns the text only when nothing differs. Any problem raises `SetupError` listing the problems, then "corpus drift, run `analytics corpus verify`" (exit 2). Uncited documents are never read (D3).
- **PD4 Parsing.**
  - Both files go through `read_golden_text` + `parse_golden(allow_draft=True)`.
  - A `draft` item from the golden file gets a stderr warning (A4).
  - An id that appears only in `Problem.item_id` (its line failed the schema) gives exit 1 with `<file>:<line> <id> fails the schema, run lint`.
  - A duplicate id inside one file: `parse_golden` keeps the first and records a problem on the later line. `show` shows the first and warns "duplicate id on line N, run lint".
- **PD5 Highlight.**
  - Colour is on when `sys.stdout.isatty()` and `NO_COLOR` is unset or empty (no-color.org).
  - The pure renderer takes `color: bool`. Colour wraps the passage in reverse video (`\x1b[7m` … `\x1b[0m`); no colour uses `>>>` … `<<<`.
- **PD6 Context.**
  - Take `CONTEXT_CHARS` before the start and after the end.
  - Widen each cut outward to the next whitespace, with a hard limit of `CONTEXT_CHARS` extra so a long run with no spaces cannot print the whole document.
  - Prefix `…` when the context does not reach the document start, and suffix `…` when it does not reach the end.
  - Newlines inside the context are printed as they are, and continuation lines are indented to line up under the first.
- **PD7 Occurrences.** `locate` returns one `(start, end)` per `matcher.containment` occurrence, in document order. Overlapping occurrences are rendered as separate blocks and never merged.
- **PD8 Separate Part 2 branch.** Part 1 merges first, so #10a can use `show`. The seeds land on their own branch once #10a is done.
- **PD9 K2 and K4 are one-off checks, not committed tests.** "Exactly 4 items" and "drafts empty" stop being true as soon as feature 7 adds items. Their output is recorded in this plan's build notes. K3 needs no new test, because the existing G1 in `test_golden_roundtrip.py` already runs the round-trip on the real golden file and does not skip on 0 items.

## Architecture

### Components

| Component | Type | Purpose |
|-----------|------|---------|
| `normalize_spans` | function in `analytics.matcher` | Tokens equal to `normalize`, each with its span in the original text (spec R6, PD1) |
| `find_item` | `analytics.show`, pure | Look up an id in both parses: matches with file and line, warnings, schema failure, close ids (R1, A3–A5, A7, PD4) |
| `locate` | `analytics.show`, pure | Passage → list of `(start, end)` through `prepare_passage` + `containment` + spans (decision 2, PD7) |
| `render_context` | `analytics.show`, pure | Context window, `…`, highlight, indentation (A1, A2, PD5, PD6) |
| `show_item`, `ShowResult` | `analytics.show` | Drift check on cited documents (PD3), one extraction per document, rendered lines, `not_contained` flag |
| `cmd_show` | `analytics.show` | Exit-2 setup order, stdout/stderr, exit code (A6, A9) |
| `golden show` subcommand | `analytics.cli` | `ID`, `--golden`, `--drafts`, `--corpus`, `--manifest` |

### New files

| File | Location | Purpose |
|------|----------|---------|
| `show.py` | `services/analytics/src/analytics/` | Everything in `show` |
| `test_normalize_spans.py` | `services/analytics/tests/` | N1–N5 |
| `test_show.py` | `services/analytics/tests/` | H1–H9, S1–S5, S7–S9 (library level) |
| `test_show_cmd.py` | `services/analytics/tests/` | D1–D5, C1–C2, S6, CLI-level H7/H8 |
| `test_golden_readme.py` | `services/analytics/tests/` | K1 |
| `golden.README.md` | `evals/` | Workflow, checklist, guardrail, placeholders (R8) |
| `golden.drafts.jsonl` | `evals/` | Part 2 only. Created, used, then left empty (R12) |

### Files to change

| File | What changes | Why |
|------|-------------|-----|
| `services/analytics/src/analytics/matcher.py` | Add `normalize_spans`; export it | R6 |
| `services/analytics/src/analytics/cli.py` | `golden show` subparser | R1 |
| `services/analytics/tests/test_roundtrip.py` (U1) | Add `analytics.show` to the import-boundary subprocess check | Import boundary |
| `services/analytics/tests/golden_helpers.py` | `show_corpus` helper: a tiny corpus, manifest, golden and drafts files (reuses `lint_corpus` where it fits) | Shared by `test_show*.py` |
| `services/analytics/README.md` | Short "Show" section, link to `evals/golden.README.md` | R9 |
| `evals/golden.jsonl` | Part 2: 4 seed items | R11 |

## Tasks

### Part 1

#### Phase 0: Gate T

| # | Task | Files | Tests |
|---|------|-------|-------|
| 0 | Ibrahim approves the spec's test-case list, A1–A9 and PD1–PD9. On approval, amend the spec if a PD changes a requirement (main checkout path). Create the worktree and branch from `rag_eval` `023f242`; `uv sync --group golden` in `services/analytics`; baseline `make test-analytics` green. | spec only | — |

#### Phase 1: Spans (depends on Phase 0)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 1 | `normalize_spans` per PD1, with its guard. Mutations: always take the per-character path (skip the join check) → the N2 combining-mark case red; drop the map entries of hyphen-rejoined characters → N4 red; map a token's end from its last character's *start* → N5 red. Confirm that `test_matcher_version.py` stays green unchanged. | `matcher.py`, `tests/test_normalize_spans.py` | N1–N5 |

#### Phase 2: Show library (depends on Phase 1; tasks 2→4 sequential, same module)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 2 | `locate(passage_text, text, spans) -> list[tuple[int, int]]` and `render_context(text, start, end, color) -> list[str]` (PD5, PD6, PD7). Mutations: take only the first occurrence → H3 red; return the raw `str.find` position → H2 red; always add `…` → H5 red; ignore `color` → H6 red. | `show.py`, `tests/test_show.py` | H1–H6, H9 |
| 3 | `find_item(golden_parse, drafts_parse, item_id)` → matches `(file, line, item)`, warnings, schema failure, close ids (PD4, A5, A7). Plus the `show_corpus` helper. Mutations: search only the golden file → S2 red; `parse_golden(allow_draft=False)` for golden → S7 red; drop `difflib` → S4 red. | `show.py`, `tests/test_show.py`, `tests/golden_helpers.py` | S1–S5, S7–S9 |
| 4 | `show_item(paths, item_id, color) -> ShowResult`: load manifest; drift-check only the cited documents (PD3); one extraction per document; render the header (R2), each `evidence[i]` (R3), the "no evidence" line (R4), and "not contained, run lint" (R5). Mutations: check every manifest document → D3 red; extract per passage instead of per document → C2 red. | `show.py`, `tests/test_show.py` | H7, H8, D3, C2 (library level) |

#### Phase 3: CLI (depends on Phase 2)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 5 | `cmd_show` and the `golden show` subparser. Exit-2 order: `require_reference_extractor` → `reference_parser_version` → paths (manifest not a directory) → manifest load → golden file read (missing → 2) → drafts read (missing → empty) → lookup (1) → drift on cited documents (2). Output: rendered lines on stdout, warnings on stderr, exit per A6. Extend the U1 boundary test to `analytics.show`. Mutations: treat a missing drafts file as an error → S5 red at CLI level; exit 0 when a passage is not contained → H7 red. | `show.py`, `cli.py`, `tests/test_show_cmd.py` | C1, D1, D2, D4, D5, S6, H7/H8 at CLI |

#### Phase 4: Docs, smoke, review (depends on Phase 3)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 6 | `evals/golden.README.md` per R8, and the K1 test that reads its headings and keywords. A short "Show" section in `services/analytics/README.md`. | `evals/golden.README.md`, `tests/test_golden_readme.py`, `services/analytics/README.md` | K1 |
| 7 | Smoke run on the real repo with a scratch drafts file in `/tmp` (`--drafts /tmp/...`), never under `evals/`. It holds one Kubernetes passage joined across a line break, one Rust passage that appears twice, one passage that is not contained, and one `unanswerable` item. Run `show` piped and on a TTY. Record the output in the build notes, then delete the scratch file. Run `make test-analytics`, then `make test`. | — | smoke |
| 8 | Review: `/spartan:gate-review` (or the `phase-reviewer` agent) over the branch diff. Fix findings in new commits. Ibrahim chooses delivery (so far: a local `--no-ff` merge into `rag_eval`). | — | full suite |

### Part 2 (after Part 1 merges and spike #10a has run)

| # | Task | Files | Tests |
|---|------|-------|-------|
| 9 | Branch `feature/eval-golden-seeds` from `rag_eval`. The agent drafts 4 seeds into `evals/golden.drafts.jsonl` (`provenance: draft`), working from `analytics corpus text` and, where a question fits, `evals/questions.jsonl`. The seeds are 2 `single_fact` (one Kubernetes, one Rust), 1 `multi_sentence` (Kubernetes or Rust) and 1 `unanswerable` (on a Kubernetes or Rust topic). Before handing them over, the agent checks each one against the README checklist. `lint --drafts` must exit 0; rephrase on leakage, never loosen anything. | `evals/golden.drafts.jsonl` | lint |
| 10 | **Stop: Ibrahim reviews each seed with `show`.** Rejected seeds are rewritten or replaced and reviewed again, until 4 are accepted. | — | review |
| 11 | Move (not copy) the accepted seeds into `evals/golden.jsonl` with `provenance: synthetic_reviewed`, and empty the drafts file. Run `lint` (exit 0) and record the counts and `golden_version` (K2), the empty drafts file (K4) and `make test-analytics` green, which includes G1 (K3). Commit. | `evals/golden.jsonl`, `evals/golden.drafts.jsonl` | K2–K4 |
| 12 | Review over the Part 2 diff. Ibrahim chooses delivery. Then, from the main checkout, set epic row 6 to `done` with plan `golden-authoring`. | — | full suite |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---------------|-------|-----|
| A | 6 alongside 2–5 | The README and K1 touch no code. Only the "Show" README section waits for the CLI's final flags. |
| B | Spike #10a alongside Part 1 | #10a needs only lint. It can use `show` once task 5 lands. |

| Sequential | Depends on | Why |
|-----------|-----------|-----|
| 1 | 0 | Gate T approval, worktree |
| 2 | 1 | `locate` needs `normalize_spans` |
| 3, 4 | 2 | Same module; `show_item` uses `locate` and `render_context` |
| 4 | 3 | `show_item` uses `find_item` |
| 5 | 4 | Wraps `show_item` |
| 7, 8 | 5, 6 | Smoke and review over the finished Part 1 |
| 9 | 8 merged, #10a done | Spec decision 1 |
| 10 → 11 → 12 | in order | Review before move, move before freeze checks |

## Testing plan

| Layer | Tests | Spec trace |
|-------|-------|------------|
| Pure library: spans | N1–N5 | R6, edge cases 1–3 |
| Pure library: locate and render | H1–H6, H9 | Decision 2, R3, A1, A2, edge cases 4–6 |
| Pure library: lookup | S1–S5, S7–S9 | R1, A3–A5, A7, edge cases 8–11 |
| Library with corpus I/O | H7, H8, D3, C2 | R4, R5, decision 5, A9, edge case 7 |
| CLI (`main([...])` in process, capsys) | C1, D1, D2, D4, D5, S6 | A6, edge cases 12–15 |
| Docs | K1 | R8 |
| Real repo | smoke (task 7), K2–K4 (task 11), existing G1/G2 | R10–R13, edge case 16 |

There is no data layer, HTTP API or UI here, so those Gate 2 rows do not apply.

## Gate 2

- [x] Follows the existing analytics pattern (pure result plus thin `cmd_*`, `SetupError` → 2, problems → 1).
- [x] Layering: `matcher` (pure) ← `show` → `corpus`/`extractor` (the only `rag` boundary).
- [x] All new and changed files listed.
- [x] Tasks touch at most 3 files, with one commit each.
- [x] Dependencies and parallel groups marked.
- [x] Every spec test id is mapped to a task. Every edge case 1–16 is mapped to a test.
- [x] Not applicable: data layer, HTTP API, UI.

## Build notes

- 2026-12-17 Part 1 built (tasks 0-8) in `.worktrees/eval-golden-authoring`, branch `feature/eval-golden-authoring` from `023f242`. Gate T approved by owner. 604 analytics tests, `make test` green.
- Deviations: `locate(passage_text, spans)` (no `text` arg); `load_sources` helper added; `show_item` takes sources plus manifest, not paths. Tests use the existing `lint_env` fixture, so no `show_corpus` helper.
- Review round 1 NEEDS CHANGES (1 MEDIUM: overlapping spans for decomposed accents beside punctuation; LOWs). Fixed with cluster-wise mapping, lone CR handling, stronger H9. Round 2 PASS.
- Known LOW, not fixed: one source char folding to 2+ tokens (e.g. `½`) gives those tokens the same span. Harmless for `show`. Path resolution is duplicated with `lint.cmd_lint` (defer).
- Smoke on the real corpus: joined passage, repeated passage (2 occurrences), not contained (exit 1), unanswerable, unknown id (exit 1), TTY colour: all as specified.
- Part 1 delivered: local `--no-ff` merge into `rag_eval` as `f00ad74` (owner choice).
- 2026-12-18 spike #10a ran: 5 throwaway NIST passages all passed `lint --drafts`. Page headers sit inline and table cells interleave, which lint does not catch. NIST floor set to 4 (prose, one page, no tables), recorded in `evals/golden.README.md`.
- Part 2 (tasks 9-12) built in `.worktrees/eval-golden-seeds`, branch `feature/eval-golden-seeds`. 4 seeds drafted by the agent, accepted by owner after `golden show`, moved (not copied) into `evals/golden.jsonl` as `synthetic_reviewed`; drafts file emptied.
- K2/K4: counts `single_fact` 2, `multi_sentence` 1, `unanswerable` 1; documents kubernetes-pods.md 1, rust-ownership.md 2, no evidence 1. `lint` exit 0. `golden_version` `3b4cf889fe847333c125d106d866716105e383bc8b648227ba1a51e9f68374a9` (not frozen; feature 11 freezes). K3 is the existing G1 round-trip test, green.
- Deviation: `test_g2_golden_lint_on_the_real_repo...` renamed and changed to expect a non-empty set (no "0 items" warning).
- Review of Part 2: PASS, 2 LOW on `k8s-static-pod-restart`. Answer wording fixed ("on the node" removed). Question still mentions the control plane, which the passage does not; left as accepted.
- Delivery of Part 2: `--no-ff` merges into `rag_eval` as `edfd159`, then `3af8c2c` (answer fix). 604 analytics tests pass. Nothing pushed.
