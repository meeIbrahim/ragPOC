# Plan: Unanswerable items, mix check, freeze v1

**Spec**: .planning/specs/golden-freeze-v1.md
**Epic**: rag-eval-golden-set (feature 11)
**Created**: 2026-12-18
**Status**: done (merge 2524af8)

---

## Summary

Data and docs only, no code (spec decision 3). The agent drafts 3 `unanswerable` near-miss items (Rust, Jekyll, NIST), each with an absence proof over all 4 documents. The owner reviews one packet. Accepted items move into `evals/golden.jsonl` (22 → 25). The frozen `golden_version`, `corpus_hash` and counts go into `evals/golden.README.md`. Everything is committed on `feature/eval-golden-freeze` and merged into `rag_eval` with a local `--no-ff` merge on the owner's go.

Stack detection: no Gradle, no Next.js. This repo uses the Python `analytics` package under `services/analytics` (uv). No code changes, so no layers apply.

---

## Plan decisions

- **PD1. Absence search by script, two passes.** A throwaway script in `/tmp/f11/` (not in the repo) reads the `analytics corpus text` output of all 4 documents. For each term it reports per-document hit counts and line numbers:
  - Pass 1: a case-insensitive regex on the text as extracted.
  - Pass 2: the same search on a despaced copy (all whitespace removed from both the text and the term). This catches PDF split words (`s imilar` exists at NIST line 586) and terms that cross an inline page header.

  Run it from a directory other than `/tmp/f11` with `python3 -I` (corpus text is data). The output goes into the packet verbatim (spec A5, E1, E5).
- **PD2. Candidate shortlist from the spike (2026-12-18, `corpus text` grep).**
  - Rust, primary: the `String` capacity growth factor. Lines 271–288 explain length vs capacity and say "fine to ignore the capacity". No growth, doubling or reallocation-factor wording. Reserve: a different `String` internals fact the chapter skips (to be found in task 2).
  - Jekyll, primary: the chemical name of the salt. "salt" occurs at lines 1628, 1817, 1829, 2079 and 2550, always as "white salt", "crystalline salt" or "a particular salt", and never named. Reserve: another fact the text touches without stating (to be found in task 2). The existing answerable `jekyll-impure-salt` stays separate, because it asks about the impurity, not the name.
  - NIST, primary: the year CSF 1.1 (or 1.0) was released. The doc names "CSF 1.1" at lines 580 and 586 but gives no year (the grep for `2014` and `2018` finds nothing; confirm with the despaced pass). Reserve: whether an organization can be certified against the CSF (no `certif` hit). Rejected: how often to update Profiles, because "updated regularly" (line 108) is close enough to an answer (spec E4).
- **PD3. Closest-passage rule.** For each item the packet quotes the 1–3 lines that come closest to answering, with line numbers. This shows the document is on-topic (spec E3) and why it falls short (spec E4).
- **PD4. Golden answer and ids.** Use the form "The <document name> does not state <fact>." (spec A3). Document names match `k8s-max-containers`'s style ("The Pods page", so "The Rust ownership chapter", "Jekyll and Hyde", "The NIST CSF 2.0 document"). Ids: `rust-string-growth-factor`, `jekyll-salt-chemical-name`, `nist-csf-1-1-release-year`, renamed if the candidate changes. Tags: `["rust", "string"]`, `["jekyll", "potion"]`, `["nist", "versions"]`.
- **PD5. The README freeze section is written in the worktree, not on the trunk.** `golden_version` is a hash of the items only, so the worktree value equals the post-merge value when `golden.jsonl` is identical (rag_eval has had no other golden commits since `1a2d2d9`; check at merge time). The README goes in a second commit on the branch. After the merge, re-run lint and `corpus verify` on `rag_eval` and check both values character for character (spec E8). If they differ, fix on `rag_eval` before marking done.
- **PD6. The review packet is a chat message, not a file.** Verdicts and the absence-search summary are copied into this plan's Build notes.
- **PD7. Commits touch `evals/` only.** Commit 1 is the items (`evals/golden.jsonl`; the drafts file starts and ends at 0 bytes). Commit 2 is the freeze (`evals/golden.README.md`). The spec, plan and epic row stay untracked in the main checkout, as in F7–F10.

---

## Components

| Component | Type | Purpose |
|-----------|------|---------|
| Absence-search script | Throwaway Python in `/tmp/f11/` | PD1 two-pass search, packet evidence |
| 3 draft items | JSONL data, `golden.drafts.jsonl` | Items under lint |
| Review packet | Chat message | Owner review (spec decision 4) |
| Frozen section | Markdown, `golden.README.md` | Version, hash, counts (spec Must have) |

## New files

None in the repo. Scratch files go in `/tmp/f11/` only.

## Files to change

| File | What changes | Why |
|------|-------------|-----|
| `evals/golden.drafts.jsonl` | 3 drafts, then truncated to 0 bytes | README workflow |
| `evals/golden.jsonl` | +3 `unanswerable` lines, `synthetic_reviewed` | Spec decision 1 |
| `evals/golden.README.md` | Fill "Frozen golden version": version, corpus_hash, date, counts by type/document/provenance, the single_fact note, the reserve list (nice to have) | Spec freeze requirements, decision 2 |
| `.planning/epics/rag-eval-golden-set.md` (main checkout, untracked) | Row 11 → planned, later done | Epic tracking |

---

## Tasks

### Phase 0: Setup

| # | Task | Files | Covers |
|---|------|-------|--------|
| 0 | Create worktree `.worktrees/eval-golden-freeze` on a new branch `feature/eval-golden-freeze` from `rag_eval` (`1a2d2d9` or later). Run `uv sync --group golden` in `services/analytics`. Baseline: `make test-analytics` passes (604), `analytics golden lint` exits 0 with 22 items, `golden.drafts.jsonl` is 0 bytes, and `analytics corpus verify` prints `corpus ok (4 documents)` and `corpus_hash fe11986c…0dd2`. On a mismatch, stop (spec E7). | — | baseline, E7 |

### Phase 1: Search and select (depends on 0)

| # | Task | Files | Covers |
|---|------|-------|--------|
| 1 | Dump `corpus text` for all 4 documents into `/tmp/f11/`. Write the PD1 script. | — (scratch) | A5, E5 |
| 2 | For each PD2 primary and reserve, pick 3–6 terms with synonyms (e.g. Rust: `capacity`, `grow`, `double`, `realloc`, `factor`, `amortiz`). Run both passes over all 4 documents. Drop any candidate with a passage that answers it or lets a reader infer the answer (E1, E4). Find replacements on the same document if needed. Record the closest passage (PD3). | — | E1, E3, E4, E5, A1, A2 |

### Phase 2: Draft and lint (depends on 2)

| # | Task | Files | Covers |
|---|------|-------|--------|
| 3 | Write 3 drafts (PD4): `type: unanswerable`, `evidence: []`, `provenance: draft`. Write each question in plain words, without copying document phrasing. | `evals/golden.drafts.jsonl` | A3, A4, A6 |
| 4 | Loop `analytics golden lint --drafts` until it exits 0. On leakage, rephrase using the mismatch hint (E2). On an id clash, rename (E9). No waivers and no config changes. | `evals/golden.drafts.jsonl` | E2, E9 |
| 5 | Run `analytics golden show ID \| cat` per item. Each must print "no evidence (reviewer checks the topic)". | — | happy path |

### Phase 3: Review (depends on 5, owner stop)

| # | Task | Files | Covers |
|---|------|-------|--------|
| 6 | Hand over the packet. Per item: the JSON line, the terms and both-pass hit counts for all 4 documents, the closest passage with line numbers, why it falls short, the lint result, the `show` output, and a pre-check of the README `unanswerable` checklist line. Also list 1 reserve per document (nice to have). **Stop until the owner gives a verdict.** | — | decision 4 |
| 7 | Apply the verdicts. Rewrites are re-linted (task 4). A rejection is replaced by the reserve in a second packet. If the owner stops short, at least 1 accepted item still meets the floor of 2. Record the actual counts (E6). | `evals/golden.drafts.jsonl` | E6 |

### Phase 4: Move, freeze, commit (depends on 7)

| # | Task | Files | Covers |
|---|------|-------|--------|
| 8 | Move (not copy) the accepted lines into `golden.jsonl` and set `provenance: synthetic_reviewed`. Truncate the drafts file to 0 bytes. Run `analytics golden lint`: exit 0, summary `single_fact 15, multi_sentence 6, unanswerable 4`, `synthetic_reviewed 25`, `(no evidence) 4`, every document at its floor. Run `make test-analytics` (604, pass). Commit `feat(evals): 3 reviewed unanswerable near-miss items in the golden set`. | `evals/golden.jsonl`, `evals/golden.drafts.jsonl` | mix check, E9 |
| 9 | Fill the README "Frozen golden version" section from the task 8 lint output and `corpus verify`: full `golden_version`, full `corpus_hash`, date 2026-12-18, counts by type, document and provenance, the note that single_fact is 15 against a soft target of 16–20, and the unused reserve list. Run `git diff --stat rag_eval`: only `evals/golden.jsonl`, `evals/golden.drafts.jsonl` (if it was ever non-empty in git, otherwise absent) and `evals/golden.README.md`. Check that `evals/corpus` and the manifest are unchanged. Commit `docs(evals): freeze golden set v1`. | `evals/golden.README.md` | freeze, decision 2, PD5, PD7 |
| 10 | Write the Build notes here. **Stop: ask the owner for the go on the local `--no-ff` merge into `rag_eval`.** After the merge: run `analytics golden lint` and `analytics corpus verify` on `rag_eval`, check both values against the README character for character (PD5, E8), and run `make test-analytics`. Set epic row 11 to done and update memory. Keep the worktree and branch, and ask before removing them. Do not push. | main-checkout `.planning` files | E8, out of scope (no push) |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---------------|-------|-----|
| A | the per-document searches inside task 2 | independent documents |

| Sequential | Depends on | Why |
|-----------|-----------|-----|
| 1 | 0 | needs the synced `golden` group (pypdf) for `corpus text` |
| 3 | 2 | drafts only for candidates that pass the absence search |
| 6 | 4, 5 | the packet is built only from lint-clean drafts |
| 8 | 7 | only accepted items move |
| 9 | 8 | the version comes from the final `golden.jsonl` |
| 10 merge | 9 + owner go | the merge is outward-facing on the trunk |

---

## Testing plan

No code, so no unit tests are added (spec decision 3). Verification uses the existing tools:

| Check | Tool | Spec item |
|-------|------|-----------|
| Drafts schema, leakage vs all docs, no id clash | `golden lint --drafts` (task 4) | happy path, E2, E9 |
| "no evidence" print per new id | `golden show` (task 5) | happy path |
| Absence over all 4 docs, including split words | PD1 script, both passes (task 2) | E1, E4, E5 |
| On-topic near miss | closest passage in the packet (PD3) | E3 |
| Mix and floors | `golden lint` summary (task 8) | mix check |
| Round-trip and full suite, still 604 | `make test-analytics` (tasks 8, 10) | happy path |
| Corpus unchanged, hash matches manifest | `corpus verify` and `git diff` (tasks 0, 9, 10) | E7 |
| README version and hash equal tool output on `rag_eval` | task 10 comparison | E8 |
| Counts match the final file after any rejection | task 7 and task 9 | E6 |

Data-layer, API and UI tests: not applicable (no code, API or UI).

---

## Gate 2

- [x] Follows existing patterns: same worktree, packet and merge flow as F7–F10, and the README workflow.
- [x] Layers: not applicable (no code).
- [x] All files to change listed. No new repo files (scratch stays in `/tmp`).
- [x] Each task is small and touches at most 2 files, with one commit per data change (tasks 8, 9).
- [x] Dependencies and parallel vs sequential marked.
- [x] Every edge case E1–E9 maps to a task or check.
- [x] Every task traces to a spec requirement. Nothing beyond the spec, and no code or test change.

---

## Build notes

Built 2026-12-22 in `.worktrees/eval-golden-freeze` on branch `feature/eval-golden-freeze`, starting from rag_eval `1a2d2d9`.

- **Baseline.** 604 tests passed. Lint passed with 22 items. `corpus_hash` was `fe11986c…0dd2`. The drafts file was 0 bytes.
- **Absence search.** All three PD2 primaries held on both passes over all 4 documents. The despaced pass gave two false positives across word boundaries: NIST line 658 ("are allocated" became `reallocated`) and Jekyll line 1254 ("was altered" became `salt`). Phosphorus (Jekyll line 1820) belongs to the tincture, not the salt.
- **Drafts.** All 3 drafts passed `golden lint --drafts` on the first try, with no leakage. `show` printed "no evidence" for each.
- **Verdicts.** The owner accepted all 3 items unchanged: `rust-string-growth-factor`, `jekyll-salt-chemical-name` and `nist-csf-1-1-release-year`.
- **Reserves (absence verified, unused).**
  - Rust: the starting capacity of `String::new()`.
  - Jekyll: what the salt cost.
  - NIST: whether an organization can be certified against the CSF.
- **Commits.**
  - `6d45683`: the items. The golden set now has 25 items: single_fact 15, multi_sentence 6, unanswerable 4. `golden_version` is `8aee0f40…55ad`.
  - `233bcbb`: the README freeze section.
  - `1b95312`: the review round 1 fix.
- **Review.** Round 1 returned NEEDS CHANGES. The guard test `test_golden_readme.py::test_placeholders_for_later_features_are_marked` requires the literal "feature 11" in the frozen section, and the rewritten section had dropped it. The fix went into the README, not the test, per spec decision 3. Round 2 passed: 604 tests passed, and the README values match the tool output.
- **Freeze date.** The actual date, 2026-12-22, replaces the planned date of 2026-12-18.
