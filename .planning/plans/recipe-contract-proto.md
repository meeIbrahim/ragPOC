# Plan: Recipe contract proto (spec and codegen)

**Spec**: .planning/specs/recipe-contract-proto.md
**Epic**: rag-eval-recipe-contracts (feature 1)
**Created**: 2026-12-16
**Status**: done (merge 49af546)
**Size**: S (about 1 day)

---

## Setup and conventions

- **Stack:** this is a contract and codegen plan across Go (center) and Python (rag-service). It is not a Kotlin or Next.js plan, so there are no controller, manager or repository layers. The proto is the single source, and both stub sets are generated from it.
- **Branch:** `feature/eval-recipe-contract-proto`, in worktree `.worktrees/eval-recipe-contract-proto`, from `rag_eval` `cc4b233`.
  - `rag_eval` is 5 docs-only commits ahead of `main`. It has no `protos/` or `services/` diff, so `buf breaking` against `main` compares the same baseline proto.
  - A PR to `main` will also carry those 5 docs commits. That is open for veto (see "Defaults" at the end).
- `.planning` is symlinked into the worktree. Never `git add` it.
- **Gate T comes first.** No test code is written until Ibrahim approves the spec's test list T1–T13 and defaults A1–A6 (task 0).
- **Tests are seen failing first.**
  - The proto guard (T10) is seen failing before the proto changes.
  - T1–T7 are seen failing before codegen.
  - None is weakened to get green.
- **Mutation hygiene (from earlier phases):**
  - Copy a file before mutating it and restore it from the copy. Never use `git checkout <file>`.
  - Run Python with `PYTHONDONTWRITEBYTECODE=1` and clear stale `__pycache__` before a mutation run.
- **No stack is needed.** Everything runs on the host except the optional T13 live check.

## Architecture

### Components

| Component | Type | Purpose |
|-----------|------|---------|
| `rag.proto` | Contract (protobuf) | Adds `Retrieve`, `IndexStatus`, `Namespace`, `namespace` on `Ask*`, and the new messages and enums (spec M1–M5) |
| Python stubs | Generated (`grpc_tools.protoc`) | `rag_pb2`, `rag_pb2_grpc`, `rag_pb2.pyi`; the new RPCs come from the base servicer as `UNIMPLEMENTED` (M6, M7) |
| Go stubs | Generated (`buf generate`) | `ragv1` package; `UnimplementedRagEngineServiceServer` gains the new methods (M6, M7) |
| `proto-check` | Make target | `buf lint` plus `buf breaking` against local `main`, worktree-safe, run first in `make test` (M8, M9) |

### New files

None. All tests go into existing test files.

### Files to change

| File | What changes | Why |
|------|--------------|-----|
| `Makefile` | New `proto-check` target in `.PHONY`; `test: proto-check` | M8, M9; edge cases 1, 6, 7 |
| `protos/rag/v1/rag.proto` | The spec's diff, verbatim | M1–M5 |
| `services/rag-service/src/generated/rag_pb2.py` | Regenerated | M6 |
| `services/rag-service/src/generated/rag_pb2.pyi` | Regenerated | M6 |
| `services/rag-service/src/generated/rag_pb2_grpc.py` | Regenerated; the `from generated import` rewrite still applied | M6; edge case 5 |
| `services/center/internal/gen/ragv1/rag.pb.go` | Regenerated | M6 |
| `services/center/internal/gen/ragv1/rag_grpc.pb.go` | Regenerated | M6 |
| `services/rag-service/tests/test_generated.py` | T1–T6 | Spec tests |
| `services/rag-service/tests/test_grpc_server.py` | T7 (`UNIMPLEMENTED` for both new RPCs) | Spec test; edge case 4 |

Unchanged on purpose:
- `grpc_server.py` gets no overrides (A5).
- `fakeserver_test.go` already embeds `Unimplemented...` (T8).
- `docs/architecture.md` has no RPC-list section, so N1 is skipped as the spec allows.

### `proto-check` shape

```make
proto-check:
	@git rev-parse --verify -q main >/dev/null || { echo "proto-check: no local 'main' branch; run: git fetch origin main:main" >&2; exit 1; }
	cd services/center/tools && go tool buf lint ../../../protos
	cd services/center/tools && go tool buf breaking ../../../protos \
		--against "$$(git rev-parse --path-format=absolute --git-common-dir)#branch=main,subdir=protos"
```

- `--git-common-dir` resolves to the main repo's `.git` directory from a linked worktree too (edge case 6).
- If buf rejects that git input, use a fallback: `git archive main protos | tar -x -C $(mktemp -d)`, then pass that directory to `--against`. Record which form shipped in the build notes.

---

## Tasks

Each task is one commit unless marked otherwise.

### Phase 0: Gate and baseline

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 0 | **Stop: Gate T.** Ibrahim approves spec tests T1–T13 and defaults A1–A6, and the branch base (see Defaults). | none | Approval recorded in the build notes |
| 0a | Create the worktree and branch from `rag_eval` `cc4b233`, symlink `.planning`, run the `make test` baseline. No commit. | none | `make test` green before any change |

### Phase 1: The guard (depends on Phase 0)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 1 | Add `proto-check` to `Makefile`, list it in `.PHONY`, make `test` depend on it. | `Makefile` | T9: `make proto-check` exits 0 on the unchanged proto. T10: in a scratch copy, renumber `AskRequest.document_ids` from 4 to 6, see `buf breaking` fail with a field-number error, restore from the copy. T11: this task already runs from a linked worktree. Edge case 7: temporarily run with a non-existent ref name (edit the copy, not the repo) and see the `git fetch origin main:main` message. Record all outputs. |

The guard comes first, so its failing run (T10) happens against a known-good baseline. Then the proto edit in Phase 2 is checked by it.

### Phase 2: Contract and stubs (depends on Phase 1)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 2 | Write T1–T6 in `test_generated.py` and T7 in `test_grpc_server.py`. Run `uv run pytest tests/test_generated.py tests/test_grpc_server.py` and see each new test fail. The expected failures are `AttributeError` or `KeyError` on missing symbols; for T7, `AttributeError` on the stub method. Paste the failing output into the build notes. **No commit:** these tests land with task 3. | `tests/test_generated.py`, `tests/test_grpc_server.py` | Red run seen; existing tests in both files still pass |
| 3 | Apply the spec's proto diff verbatim. Run `make grpc-generate`. Check that the generated diff touches only the new symbols and has no unrelated version-header churn (edge case 8). Run `make proto-check`, then the two Python test files, then `cd services/center && go test -race ./...`. Commit the proto, all 5 generated files and the task 2 tests together. | `rag.proto`, 5 generated files, 2 test files | T1–T7 green; T8 green; T9 still 0 (lint passes on the new names, breaking passes because the change is additive) |

**Deviation (open for veto): task 3 touches 8 files.**
- 5 of them are generator output, so they cannot be committed apart from the proto without leaving a commit where the stubs do not match the proto.
- The 2 test files carry task 2's red tests.
- Earlier plans accepted the same kind of exception (phase-3-ui-backend tasks 3, 4, 7).

### Phase 3: Acceptance (depends on Phase 2)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 4 | Full acceptance. No commit unless a fix is needed. | none | **T12:** `make test` green with `proto-check` first in its output, which also runs the web suite. **T13 (optional):** only if `make up` infra and Ollama are already running: `make run_server` in one shell, then `grpcurl -plaintext localhost:50051 list rag.v1.RagEngineService` shows `Ask`, `AskStream`, `IndexStatus` and `Retrieve`. Otherwise skip it and note "T7 covers `UNIMPLEMENTED` in-process". Record the results in the build notes. |
| 5 | Review: one `phase-reviewer` round on the branch diff against the spec. Fix findings with tests and re-run `make test`. | fixes only | Review PASS |
| 6 | Delivery: update the epic table (feature 1 → built), the build notes and memory. Ask the owner which delivery they want: push only, local `--no-ff` merge, or fold into a slice 1a branch. | `.planning` only (not committed) | Owner's choice recorded |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|----------------|-------|-----|
| none | — | 6 short tasks on one shared `Makefile`, proto and generated stubs; parallelism buys nothing |

| Sequential | Depends on | Why |
|------------|------------|-----|
| 0a | 0 | No work before Gate T |
| 1 | 0a | Needs the worktree; the guard must exist before the proto changes |
| 2 | 1 | Red tests are written against the unchanged stubs |
| 3 | 2 | Codegen turns the red tests green |
| 4 | 3 | Acceptance on the finished change |
| 5, 6 | 4 | Review, then delivery |

**Epic-level parallelism:** features 2 (event `namespace`) and 4 (fingerprint) do not touch these files and can start once task 0 passes.

---

## Testing plan (traced to the spec)

| Layer | Tests | Spec item / edge case |
|-------|-------|------------------------|
| Data layer | None: no DB change | — |
| Contract (message shape) | T1 service methods; T2 `Namespace` values; T3 `namespace` field 5 on both `Ask*` with a zero default; T4 `Retrieve` round-trip; T5 `DocumentStatus` values and `IndexStatusResponse` round-trip; T6 unknown enum number survives decode | M2–M5; edge cases 2, 3 |
| Transport (integration, in-process gRPC) | T7: `Retrieve` and `IndexStatus` return `UNIMPLEMENTED`; existing `Ask` tests unchanged | M7; edge case 4 |
| Go compile and integration | T8: existing `ragclient` suite with the bufconn fake | M10 |
| Build / contract guard | T9 lint and breaking pass; T10 mutation fails; T11 worktree run; missing-`main` message | M8, M9; edge cases 1, 6, 7 |
| Regression | T12 full `make test`; the existing `test_generated.py` import-rewrite test | M10; edge case 5 |
| Live (optional) | T13: `grpcurl list` | edge case 9 |
| Codegen hygiene | Manual diff review in task 3 | edge case 8 |
| UI | Not applicable | — |

---

## Defaults (open for veto)

| # | Default | Why |
|---|---------|-----|
| P1 | Branch from `rag_eval`, not `main` | The epic and spec docs live on `rag_eval`. The code diff is the same from either base. If the owner wants clean PRs, branch from `main` instead; only the `.planning` symlink and docs context change. |
| P2 | One branch for feature 1 only | Small and reviewable. Features 2 and 4 could later share a slice 1a branch, and the owner decides at task 6. |
| P3 | T13 optional | It needs Qdrant, Ollama and a `check_collection` pass just to list methods. T7 already proves the in-process behaviour. |
| P4 | Task 3 has 8 files | Generated output must commit with its proto (see Deviation). |

## Gate 2 checklist

**Architecture**
- [x] Follows the existing pattern: the proto is the single source, stubs are committed, and Python uses `grpc_tools` while Go uses `buf` through `go tool`, as `make grpc-generate` already does
- [x] Layering: no hand-written layers; `RagEngineServicer` and the Go fake inherit `UNIMPLEMENTED`
- [x] Files stay in their current directories; no new files

**Task breakdown**
- [x] Every file to change is listed (9)
- [x] New files: none
- [x] Tasks are small; task 3 exceeds 3 files for generated output, flagged as a deviation (P4)
- [x] Dependencies are clear (sequential table)
- [x] Parallel vs sequential is marked

**Testing**
- [x] Data layer: not applicable (no DB)
- [x] Logic: contract shape tests T1–T6
- [x] Integration: T7 in-process gRPC, T8 Go bufconn suite, T12 full suite
- [x] UI: not applicable
- [x] Spec edge cases 1–9 each map to a test or check (table above)

---

## Build notes

### 2026-12-16 build

- **Task 0 (Gate T).** Owner ran `/spartan:build` after the plan, taken as approval of T1–T13, A1–A6 and P1–P4. P1 was confirmed explicitly: `rag_eval` is the trunk for all eval development, so feature branches start from it and merge back into it.
- **Task 0a.** Worktree `.worktrees/eval-recipe-contract-proto` from `rag_eval` `cc4b233`. Baseline `make test` was green: Go all ok, 741 Python, 240 web.
  - Gotcha: `.planning` is a tracked directory on `rag_eval`, so `ln -s` created a link *inside* it (`.planning/.planning`). That link was removed.
  - The worktree's `.planning` is the tracked copy. Untracked specs and plans live only in the main checkout, so edit `.planning` through main-checkout paths.
- **Task 1** (`d7a3103`): `make proto-check`.
  - The `PROTO_BASE ?= main` variable makes the missing-base path testable.
  - The buf git input with `--git-common-dir` worked from the worktree, so no fallback was needed.
  - T9: exit 0 on the unchanged proto.
  - T10: renumbering `AskRequest.document_ids` from 4 to 6 failed with `Previously present field "4" with name "document_ids" on message "AskRequest" was deleted.` (make Error 100). Restored from `/tmp` copy.
  - T11: every run above was from the linked worktree.
  - Edge case 7: `make proto-check PROTO_BASE=no-such-branch` printed `proto-check: no local 'no-such-branch' branch; run: git fetch origin no-such-branch:no-such-branch` and failed.
- **Task 2:** red run. 8 new tests failed, each on a missing symbol (`KeyError: 'Namespace'`, `AttributeError: ... no attribute 'RetrieveRequest'`, `'RagEngineServiceStub' object has no attribute 'Retrieve'`, ...). The 16 existing tests in the same files passed.
- **Task 3** (`72629b0`): proto diff applied verbatim and `make grpc-generate` run.
  - No version-header churn in the generated Python or Go files, and the import rewrite is intact.
  - `proto-check` exit 0.
  - T1–T7: 24 of 24 tests in both files pass.
  - T8: `go build ./...`, `go vet` and `go test -race ./internal/ragclient` pass.
- **Task 4:**
  - T12: `make test` green with `proto-check` first. Go all ok, 749 Python (741 + 8), 240 web.
  - T13 skipped: the only running `rag-server` is the main checkout's compose image without the new stubs, and a host server would clash on `:50051`. T7 covers `UNIMPLEMENTED` with an in-process server.
- **Task 5 (review).** Round 1 passed with 0 HIGH findings. Every finding was fixed in `e0b03a0`.
  - MEDIUM: added a descriptor test that pins the field numbers of the new messages.
    - Why: `buf breaking` guards only fields already on `main`, so new numbers freeze unguarded.
    - Seen failing by changing `k = 2` to `k = 5`, regenerating, and restoring from copies.
  - LOW: T4 now uses `min_score=0.25`. `0.0` is the proto3 default and is never serialized, so it checked nothing.
  - LOW: the pre-check now verifies `refs/heads/$(PROTO_BASE)`, and the comment says it must be a branch name kept current with `git fetch origin main:main`.
  - After the fixes, `make test` was green: 750 Python, Go all ok, 240 web.
- **Lesson.** A PR that adds proto messages pins their field numbers in a descriptor test.
- **Follow-up.** Clean up the second root `buf.yaml` (`path: .`, no lint section). `proto-check` targets `protos/` explicitly and does not need that file.
- **Not verified:** `proto-check` from the main checkout. That checkout has no target until merge; the command logic is the same from either place.
- **Task 6 (delivery).** The owner chose a local `--no-ff` merge into `rag_eval`, giving `49af546`. Nothing was pushed.
  - `make test` on `rag_eval` in the main checkout was green, with `proto-check` running first. That also verifies `proto-check` from the main checkout.
  - The worktree is kept until the owner says to remove it.
