# Plan: Kubernetes golden items

**Spec**: .planning/specs/golden-items-k8s.md
**Epic**: rag-eval-golden-set (feature 7)
**Created**: 2026-12-18
**Status**: done (merge 3d1af71)

---

## Summary

This is a data-only feature: there is no code, no schema change and no UI. The agent triages draft questions k801–k810 and drafts 4 Kubernetes items. It gets them clean under lint and hands the owner one review packet. Accepted items move into `evals/golden.jsonl`. Everything lands in one commit on `feature/eval-golden-k8s`, which merges into `rag_eval` locally with `--no-ff` once the owner gives the go.

- **Stack:** Python `services/analytics` CLI (uv) plus JSONL data. The Kotlin and Next.js stacks don't apply.
- **Branch / worktree:** `feature/eval-golden-k8s` in `.worktrees/eval-golden-k8s`, from `rag_eval` `3af8c2c` (spec decision 4).
- **`.planning` gotcha** (carried over from `golden-authoring`): the spec and plan are untracked, so they aren't in the worktree. Read and edit them at `/Users/ibrahim/Projects/ragPOC/.planning/...`. Never `git add .planning` from the worktree, and never symlink it.
- **Commands** run from the worktree root as `uv run --project services/analytics analytics ...`.

## Plan decisions

- **PD1. Pick sections before drafting.** The agent chooses 4 target sections first, then drafts. This makes the spread rule (spec decision 3) a constraint from the start rather than a check at the end. The candidate sections are those that k801–k810 point to: `What is a Pod?` (k801, k802), `Using Pods` / `Workload resources` (k805), `Pod OS` (k810), `Pod templates` (k806), `Storage in Pods` (k807), `Pod networking` (k803, k804) and `Container probes` (k809). `Static Pods` (k808) is excluded.
- **PD2. The `multi_sentence` item comes from a prose run of 2–3 sentences.** `Pod networking` (shared IP and network namespace, then localhost between containers) and `Storage in Pods` are the likely sources. The agent confirms this against the `corpus text` output; this isn't fixed in advance.
- **PD3. The review packet is a chat message, not a file.** Nothing is committed for the packet. The triage table and the verdicts are copied into this plan's Build notes.
- **PD4. One commit for the data, separate from `.planning`.** The worktree commit touches only `evals/golden.jsonl` and `evals/golden.drafts.jsonl`, plus `evals/golden.README.md` if N2 applies. The spec, plan and epic row stay untracked in the main checkout, as for every earlier feature.

---

## Components

| Component | Type | Purpose |
|-----------|------|---------|
| Triage table | Review artifact (chat + Build notes) | Verdict per k801–k810 (R1, N1) |
| 4 draft items | JSONL data, `golden.drafts.jsonl` | Items under lint (R2–R4) |
| Review packet | Chat message | JSON line, `show` output, section, checklist pre-check per item (R5) |
| Accepted items | JSONL data, `golden.jsonl` | Moved items, `synthetic_reviewed` (R7) |

No new code components. Existing tools used: `analytics corpus text`, `analytics golden lint [--drafts]`, `analytics golden show`, `make test-analytics` (includes `test_golden_roundtrip.py`).

## New files

None.

## Files to change

| File | What changes | Why |
|------|-------------|-----|
| `evals/golden.drafts.jsonl` | Gets 4 drafts, then is emptied back to 0 bytes | R2, R7 |
| `evals/golden.jsonl` | Gets the accepted items appended (4 if all are accepted) | R7 |
| `evals/golden.README.md` | Only if N2 applies: checklist line tuned, with the owner's approval | N2 |
| `.planning/specs/golden-items-k8s.md` (main checkout) | Status set to built; nothing else unless a decision changes | — |
| `.planning/plans/golden-items-k8s.md` (main checkout) | Build notes: triage table, verdicts, commits, counts | R1, PD3 |
| `.planning/epics/rag-eval-golden-set.md` (main checkout) | Row 7 set to done, plan `golden-items-k8s` | R9 |

---

## Tasks

### Phase 0: Setup

| # | Task | Files | Check |
|---|------|-------|-------|
| 0 | Create worktree `.worktrees/eval-golden-k8s` on a new branch `feature/eval-golden-k8s` from `rag_eval` (`3af8c2c`). Run `uv sync --group golden` in `services/analytics`. Baseline: `make test-analytics` passes, `analytics golden lint` exits 0 on the 4 seeds, and `golden.drafts.jsonl` is 0 bytes. | — | baseline green |

### Phase 1: Triage and selection (depends on 0)

| # | Task | Files | Check |
|---|------|-------|-------|
| 1 | Run `analytics corpus text kubernetes-pods.md`. Read the sections behind k801–k810. Give each draft question a verdict (keep / rewrite / drop / covered-by-seed) with a one-line reason, and an N1 note for near-miss `unanswerable` candidates. | — | R1, E5, E6 |
| 2 | Pick 4 target sections (PD1): one passage each, 15–80 tokens, prose only (no code fence, YAML or shortcode), no static-Pod or container-count topic. Choose which one is `multi_sentence` (PD2). | — | R3, decision 3, E6, T6, T7 |

### Phase 2: Draft and lint (depends on 1)

| # | Task | Files | Check |
|---|------|-------|-------|
| 3 | Write the 4 drafts: `k8s-` slug ids, `doc_hash` from the manifest, tags `["kubernetes", <topic>]`, `provenance: draft`. Evidence is copied byte for byte from the `corpus text` output. Questions are paraphrased away from distinctive terms. Golden answers restate the evidence, nothing more (E7). | `evals/golden.drafts.jsonl` | R2, R3, E4, E7 |
| 4 | Loop `analytics golden lint --drafts` until it exits 0. On leakage, rephrase (E1). On containment, re-copy or shorten. On an id clash, rename (E8). No waivers and no config changes. | `evals/golden.drafts.jsonl` | R4, T1, E1, E8 |
| 5 | Run `analytics golden show ID \| cat` per item and confirm count = 1 (E2). The round-trip check for the drafts comes from `lint --drafts` in task 4, which runs `analytics.roundtrip` on drafts too (`golden-lint` owner decision 1). `test_golden_roundtrip.py` reads only the repo's `evals/golden.jsonl` (checked 2026-12-18), so its pytest pass on the new items comes at task 8. | — | T2, E2, E3 |

### Phase 3: Review (depends on 5, owner stop)

| # | Task | Files | Check |
|---|------|-------|-------|
| 6 | Hand over the review packet: the triage table, then for each item the JSON line, the `show` output with `>>> <<<` markers, the section, and a pre-check of each README checklist line with any doubts. **Stop until the owner gives a verdict.** | — | R5, T6, T7 |
| 7 | Apply the verdicts. Rewrites are edited and re-linted (task 4). Each rejection gets one replacement from an unused section, in a second packet. A second rejection is recorded as a shortfall for feature 11. | `evals/golden.drafts.jsonl` | R6, T8 |

### Phase 4: Move, verify, commit (depends on 7)

| # | Task | Files | Check |
|---|------|-------|-------|
| 8 | Move (not copy) the accepted lines into `golden.jsonl` and set `provenance: synthetic_reviewed`. Truncate the drafts file to 0 bytes. Run `analytics golden lint`: it must exit 0, and the counts must show Kubernetes with 5 answerable + 1 unanswerable and 8 items in total. Run `make test-analytics`, which must pass (round-trip over every compose chunk config). Run `git diff --stat rag_eval`: only `evals/` files. Commit `feat(evals): 4 reviewed Kubernetes items in the golden set`. | `evals/golden.jsonl`, `evals/golden.drafts.jsonl` (+ `evals/golden.README.md` if N2) | R7, R8, T3, T4, T5 |
| 9 | Write the Build notes in this plan: triage table, verdicts, commit, lint counts, golden version. **Stop: ask the owner for the go on the local `--no-ff` merge into `rag_eval`.** After the merge, run `make test-analytics` on `rag_eval`, set epic row 7 to done, and update memory. Keep the worktree and branch; ask before removing them. | main-checkout `.planning` files | R9 |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---------------|-------|-----|
| — | — | Every task depends on the one before; the work is one linear authoring loop |

| Sequential | Depends on | Why |
|-----------|-----------|-----|
| 1 | 0 | needs the synced `golden` group for `corpus text` |
| 3 | 1, 2 | drafts follow the triage and the chosen sections |
| 6 | 4, 5 | the packet is built only from lint-clean drafts |
| 8 | 7 | only accepted items move |
| 9 merge | 8 + owner go | the merge is outward-facing on the trunk |

---

## Testing plan

There is no new test code. Verification uses the existing tools; each check is tied to a spec item.

| Check | How | Spec |
|-------|-----|------|
| Drafts lint-clean | `golden lint --drafts` exit 0 | T1, R4 |
| Passage unique, right section | `golden show ID \| cat`, count = 1 | T2, E2, T7 |
| Golden file clean + counts | `golden lint` exit 0; Kubernetes 5 answerable + 1 unanswerable; 8 total; ≥1 Kubernetes `multi_sentence` | T3, R8 |
| Chunker round-trip | `make test-analytics` (`test_golden_roundtrip.py`, every compose chunk config) | T4, E3 |
| Scope of diff | `git diff --stat rag_eval` lists only `evals/` files; drafts file is 0 bytes | T5, R7 |
| No code / YAML / shortcode, spread | Manual, in the packet's pre-check | T6, T7, E4, E6 |
| Rejections handled | Build notes list a replacement or a shortfall | T8, R6 |

The data, logic, API and UI test layers in Gate 2 don't apply: this feature has no code, no API and no UI. The existing `test_golden_roundtrip.py` and lint already act as the data-layer tests, and they run on the new items.

---

## Gate 2

- [x] Follows existing patterns: same flow as `golden-authoring` Part 2 (seeds); trunk is `rag_eval`
- [x] Layering: n/a (no code)
- [x] All files to change are listed; no new files
- [x] Each task is small; dependencies and the linear order are marked
- [x] Data checks planned (lint, round-trip); logic/API/UI n/a with the reason stated
- [x] Spec edge cases E1–E8 map to tasks 1–5 and 7
- [x] Owner stops: task 6 (review) and task 9 (merge)

---

## Build notes

**Built 2026-12-18**, branch `feature/eval-golden-k8s`, commit `a8a8650` (1 commit, `evals/golden.jsonl` only).

Triage: k801 drop (reserve), k802 drop (reserve), k803+k804 merged -> `k8s-pod-network-address` (multi_sentence), k805 drop (reserve), k806 -> `k8s-pod-template-change`, k807 -> `k8s-pod-volume-restart`, k808 covered by seed, k809 drop (reserve), k810 -> `k8s-pod-os-field`. N1 near-miss ideas for F11: probe period/timeout values, Pod maximum lifetime.

Verdicts: owner accepted all 4 as drafted (no rewrites, no replacements, no shortfall).

Results: `golden lint` exit 0; 8 items (5 single_fact, 2 multi_sentence, 1 unanswerable); Kubernetes 5 answerable + 1 unanswerable; golden_version `932cfd3b...ff210`; `make test-analytics` 604 passed; drafts file 0 bytes; diff vs rag_eval = `evals/golden.jsonl` only. First draft lint was clean (no leakage rewrites). Merge into rag_eval pending owner go.
