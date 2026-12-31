# Plan: Center skips eval status events, `/ask` sends `namespace=user`

**Spec**: .planning/specs/center-eval-skip.md
**Epic**: rag-eval-recipe-contracts (feature 3)
**Created**: 2026-12-16
**Status**: done (merge cf7229b)
**Size**: S

---

## Setup and conventions

- **Stack:** Go only (`services/center`), plus `docs/architecture.md`. No Python, proto, event schema, migration, config or UI change.
- **Branch:** `feature/eval-center-skip` in worktree `.worktrees/eval-center-skip`, from `rag_eval` `74167aa`. Merge back into `rag_eval`.
- **`.planning` gotcha:** it is tracked on `rag_eval`, so the worktree has a real one. Edit specs and plans through the main checkout. Never `ln -s` it and never `git add .planning` from the worktree.
- **Gate T comes first.** No test code until Ibrahim approves the spec's T1–T7 and A1–A6 and this plan's P1–P4 (task 0).
- **Red first.** Run each new test and see it fail on its own assertion. A compile error is not a valid red.
- **Every commit is green** on `go test -race ./...`. Chain test and commit with `&&`, so a red run cannot be committed.
- **Mutation hygiene:** copy a file to `/tmp` before mutating it, restore from the copy, then check that `git diff` shows only the intended change.

## Architecture

### Components

| Component | Type | Purpose |
|-----------|------|---------|
| `status.Handler.Handle` | Event handler | Acks a non-`user` event before any store call (req. 1–5) |
| `ragclient.Client.AskStream` | gRPC client | Sets `NAMESPACE_USER` on every request (req. 6, 7) |

**Placement of the skip:** directly after `log = log.With("hash", ...)` and before the store context is created. The log line then already carries entry id, hash, attempts and status, and only `namespace` is added.

```go
// Only user events may reach the store: an eval event for a hash that matches a PROCESSING user
// document at the same attempt would change that document (PRD S17).
if ev.Namespace != events.NamespaceUser {
	log.Info("skipping status event outside the user namespace", "namespace", ev.Namespace)
	return true
}
```

```go
&ragv1.AskStreamRequest{Query: query, DocumentIds: hashes, Namespace: ragv1.Namespace_NAMESPACE_USER}
```

**Layering:** unchanged. The handler already imports `events`, and `ragclient` already imports `ragv1`. The worker, the store and the `Store` interface are not touched.

### New files

| File | Location | Purpose |
|------|----------|---------|
| `handler_sqlite_test.go` | `services/center/internal/status/` | T2 and T3, against a migrated SQLite database |

No import cycle: `testutil` and `store/sqlite` do not import `status`.

### Files to change

| File | What changes | Why |
|------|--------------|-----|
| `services/center/internal/status/handler.go` | The skip; one sentence in `Handle`'s comment | req. 1–5 |
| `services/center/internal/status/handler_test.go` | T1, T4, T5; `fakeStore` counts `Ping` calls | T1, T4, T5 |
| `services/center/internal/ragclient/client.go` | `Namespace` on the request; comments on `AskStream` and `New` | req. 6–8 |
| `services/center/internal/ragclient/client_test.go` | Namespace assertion in `TestAskStreamSendsQueryAndHashes` | T6 |
| `docs/architecture.md` | Ingestion and Ask sequence diagrams | req. 9 |

---

## Tasks

One commit per task unless marked otherwise.

### Phase 0: Gate and baseline

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 0 | **Stop: Gate T.** Ibrahim approves spec T1–T7, A1–A6 and plan P1–P4. | none | Approval recorded in the build notes |
| 0a | Create the worktree and branch from `rag_eval`. Run the `make test` baseline. No commit. | none | Green |

### Phase 1: Code (depends on Phase 0)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 1 | Handler skip. Write T1, T2, T3, T5 and see each fail. Write T4, which passes. Add the skip. | `handler.go`, `handler_test.go`, `handler_sqlite_test.go` | T1–T5 green; existing handler tests pass unedited |
| 1a | Prove the guards. Mutate, run, restore: (a) skip every event: T4 fails; (b) move the skip below the `switch`: T1 and T2 fail. No commit. | none | Each mutation fails the named tests |
| 2 | Ask namespace. Extend the request test (T6) and see it fail with `NAMESPACE_UNSPECIFIED`. Set the field and update the comments. | `client.go`, `client_test.go` | T6 green for both subtests |

Notes for task 1:
- **T1:** the spy returns an error from all three methods (`err` and `pingErr`), so any store call also loses the ack.
- **T2:** one subtest per event, each with its own database. Seed `document_store` with the fixture hash, `PROCESSING`, `retries` equal to the event's `attempts` (0 for `INDEXED`, 1 for the retryable `FAILED`, 0 for the permanent one) and an old `updated_at`. `maxAttempts` is 3, so the retryable case really would queue a retry today. Compare the full row before and after, and the outbox row count (0).
- **T2 expected red:** `INDEXED` changes the status; retryable `FAILED` bumps `retries` and adds an outbox row; permanent `FAILED` sets the status and `failure_reason`.
- **T3:** assert `PROCESSING` after the eval event, then `INDEXED` after `status_indexed.json`. The first assertion is the red one.
- **T5:** capture the log with a text handler and assert on the single line's fields, not on the whole message.

### Phase 2: Docs (depends on Phase 1)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 3 | Ingestion diagram: an `alt` branch "namespace is not user: log, no DB write", with the existing branches for user events. Ask diagram: `AskStream(question, document_ids, namespace=user)`. | `docs/architecture.md` | Both Mermaid blocks render |

### Phase 3: Acceptance, review, delivery (depends on Phase 2)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 4 | `make test`, then `make e2e`. The e2e uses its own compose project (`ragpoc-e2e`) and removes only that project's containers and volumes. | none | **T7** green |
| 5 | Review: one `phase-reviewer` round on the branch diff. Fix findings test-first and re-run `make test`. | fixes only | Review PASS |
| 6 | Delivery: local `--no-ff` merge into `rag_eval` after the owner confirms. Update the epic row, build notes and memory. | `.planning` (main checkout) | Owner's choice recorded |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|----------------|-------|-----|
| A | 1 (with 1a) and 2 | Different packages, no shared files. Too small to be worth splitting |

| Sequential | Depends on | Why |
|------------|------------|-----|
| 1, 2 | 0a | Baseline first |
| 3 | 1, 2 | Documents the finished behaviour |
| 4–6 | 3 | Acceptance on the finished change |

**Epic-level parallelism:** feature 5 (Python registry) shares no files with this one.

---

## Testing plan (traced to the spec)

| Layer | Tests | Spec item / edge case |
|-------|-------|------------------------|
| Data layer | T2, T3 on real SQLite. No store code changes | req. 1; edge case 1; section 10 "Eval status event reaches center" |
| Logic: handler | T1 zero store calls, T5 log line | req. 1–4; edge cases 4, 6 |
| Logic: user path | T4, plus the existing handler tests unedited | req. 5; edge case 2; section 10 "Status event without `namespace`" |
| API: gRPC client | T6 through the in-memory fake server | req. 6, 7 |
| Build and e2e | T7 | Regression on the whole user path |
| Covered by existing tests | Edge case 3 (`TestHandleDiscardsInvalidFixtures` includes the invalid namespace fixtures), 5 and 7 (worker tests: each entry handled alone, poison drop) | — |
| Not tested | Edge cases 8 (rollback, an operator rule) and 9 (protobuf ignores unknown fields) | — |
| UI | Not applicable | — |

---

## Defaults (open for veto)

| # | Default | Why |
|---|---------|-----|
| P1 | Branch from `rag_eval`; local `--no-ff` merge | Same as features 1, 2 and 4 |
| P2 | The SQLite tests go in their own file | Keeps `handler_test.go` free of database setup |
| P3 | `make e2e` runs, `make e2e-faults` does not | The fault paths (outbox, worker, Redis) are not touched. Feature 9 runs both for the epic's acceptance |
| P4 | `docs/architecture.d2` and `.pdf` are left alone | They are untracked files in the main checkout and not part of this spec |

## Gate 2 checklist

**Architecture**
- [x] Follows existing patterns: early ack in `Handle`, fixture-driven tests, `testutil.NewSQLite`, bufconn fake server
- [x] Layering unchanged; no new dependency in production code
- [x] Files sit in existing directories

**Task breakdown**
- [x] All files to change are listed (5)
- [x] All new files are listed with locations (1)
- [x] Each task has at most 3 files and one commit
- [x] Dependencies are clear
- [x] Parallel vs sequential is marked

**Testing**
- [x] Data layer tests planned (T2, T3)
- [x] Logic tests planned (T1, T4, T5)
- [x] API/integration tests planned (T6, T7)
- [x] UI: not applicable
- [x] Spec edge cases 1–9 are mapped; the two not tested have a reason

---

## Build notes

2026-12-16: Gate T approved (all). Built in worktree `.worktrees/eval-center-skip`, 4 commits (last `7e0f64b`), merged `--no-ff` into `rag_eval` as cf7229b, not pushed. `make test` green on the merge (830 Python, 240 web, all Go packages). `make e2e` passed 13/13 on `7e0f64b`; the first attempt stopped on a Docker Hub timeout before any scenario ran. `make e2e-faults` not run (P3). Review: one phase-reviewer round, PASS; its one LOW finding (package comment) is fixed.
