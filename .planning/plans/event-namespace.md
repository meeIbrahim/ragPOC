# Plan: Event `namespace` (schemas, fixtures, Go and Python codecs)

**Spec**: .planning/specs/event-namespace.md
**Epic**: rag-eval-recipe-contracts (feature 2)
**Created**: 2026-12-16
**Status**: done (merge f75c52b)
**Size**: S (about 1 day)

---

## Setup and conventions

- **Stack:** an event-contract change across Go (center) and Python (rag-service). JSON schemas plus shared fixtures are the contract. There are no controller, manager or repository layers.
- **Branch:** `feature/eval-event-namespace` in worktree `.worktrees/eval-event-namespace`, from `rag_eval` `49af546` (the feature 1 merge). `rag_eval` is the trunk: branch from it, merge back into it.
- **`.planning` gotcha:** `.planning` is a tracked directory on `rag_eval`, so the worktree has a real `.planning`. The untracked spec and plan exist only in the main checkout. Edit them through main-checkout paths. Never `ln -s` into the worktree, and never `git add .planning` from the worktree.
- **Gate T comes first.** No test code until Ibrahim approves the spec's T1–T13 and A1–A4, plus this plan's P1–P4 (task 0).
- **Red first.** Every task writes its tests, runs them, sees them fail for the expected reason, and only then writes the code or fixture. Paste the red output into the build notes. Never weaken a test to get green.
- **Every commit is green on both suites.** The fixtures are shared and both suites count them, so the task order below keeps Go and Python passing after every commit. That is why fixture edits travel with the codec that makes them pass.
- **Mutation hygiene:** copy a file before mutating it and restore from the copy (never `git checkout <file>`). Run Python with `PYTHONDONTWRITEBYTECODE=1`.
- **No stack needed.** `make test` runs on the host. The integration round trip (T12, second half) is optional and needs Redis.

## Architecture

### Components

| Component | Type | Purpose |
|-----------|------|---------|
| `ingest_event.schema.json`, `status_event.schema.json` | Contract (JSON Schema) | Optional `namespace` enum `user`/`eval` (spec req. 1) |
| `events.Namespace` + `DecodeStatus` | Go codec | Typed namespace; decode it as absent → user, invalid → reject, `null` included (req. 6, 8) |
| `events.StreamIngestionEvent.Namespace` | Go codec | Always marshalled, with no `omitempty` (req. 7) |
| `outbox.Worker` | Go producer | Publishes `NamespaceUser` (req. 9, decision 6) |
| `status_event.Namespace`, `IngestEvent`, `StatusEvent` | Python codec | Parse with default user and strict rejection; status events always write `namespace` (req. 2–5) |
| Fixtures | Contract data | 4 updated status fixtures, 3 regenerated ingest fixtures, 3 new valid status fixtures, 4 new invalid status fixtures, 1 Go-generated eval ingest fixture and 1 hand-written legacy ingest fixture (req. 10–13) |

### New files (all under `contracts/events/fixtures/`)

| File | Source | Purpose |
|------|--------|---------|
| `ingest_event_eval.json` | Go generator (`-update`) | Eval ingest bytes, exactly as `encoding/json` emits them |
| `ingest_event_no_namespace.json` | Hand-written: a byte copy of today's `ingest_event.json`, taken **before** task 3 regenerates it | Old producer, ingest side |
| `status_indexed_eval.json` | Hand-written | Eval INDEXED, attempts 0 (feature 3 uses it) |
| `status_failed_eval.json` | Hand-written | Eval FAILED, retryable, `DEPENDENCY_UNAVAILABLE`, attempts 1 (feature 3's phantom-outbox case) |
| `status_indexed_no_namespace.json` | Hand-written: a byte copy of today's `status_indexed.json`, taken **before** task 5 edits it | Old producer, status side |
| `invalid/status_namespace_unknown.json` | Hand-written | `"prod"` |
| `invalid/status_namespace_empty.json` | Hand-written | `""` |
| `invalid/status_namespace_null.json` | Hand-written | `null` |
| `invalid/status_namespace_wrong_type.json` | Hand-written | `1` |

**Task 0a saves both legacy byte copies to `/tmp/event-namespace-legacy/`**, so later tasks never reconstruct them from memory.

### Files to change

| File | What changes | Spec |
|------|--------------|------|
| `contracts/events/ingest_event.schema.json` | `namespace` property | req. 1 |
| `contracts/events/status_event.schema.json` | `namespace` property | req. 1 |
| `services/center/internal/events/status.go` | `Namespace` type, constants, `knownNamespaces`, a presence-aware namespace read in `DecodeStatus`, a doc comment on the null exception | req. 6, 8; edge cases 3, 4 |
| `services/center/internal/events/status_test.go` | Inline-payload decode tests for every row of the spec's decode table | T7, T8 (unit level) |
| `services/center/internal/events/models.go` | `Namespace Namespace \`json:"namespace"\`` after `Attempts` | req. 7; A2 |
| `services/center/internal/events/models_test.go` | Generator sets `NamespaceUser` on the 3 bases and adds the eval fixture; a namespace guard before `-update`; `TestIngestEventFieldNames` expects 9 keys; legacy ingest decode test | T9, T10, T11 |
| `services/center/internal/events/fixtures_test.go` | `namespace` column, 3 new valid files, 4 new invalid files | T7, T8 |
| `services/center/internal/outbox/worker.go` | `Namespace: events.NamespaceUser` | req. 9 |
| `services/center/internal/outbox/worker_test.go` | Assert `published[i].Namespace == events.NamespaceUser` | T12 |
| `services/center/internal/events/redis/producer_integration_test.go` | Set `Namespace` on the round-tripped event | T12 (integration, optional run) |
| `services/rag-service/src/rag/transport/status_event.py` | `Namespace` StrEnum; `IngestEvent.namespace` + parse; `StatusEvent.namespace` + coercion + factory kwargs; `to_dict` writes it after `attempts`; docstring line | req. 2–5; A4 |
| `services/rag-service/tests/test_contracts.py` | T1–T6a; counts 3→5 and 4→7; `LEGACY_FIXTURES` set and its test; the `rebuild` helper passes `namespace` | T1–T6a |
| 4 existing status fixtures | Add `"namespace":"user"` after `"attempts"` | req. 12 |
| 3 existing ingest fixtures | Regenerated with `"namespace":"user"` | req. 10 |

Checked and unchanged on purpose. These read `ingest_event.json` or status fixtures, and they keep passing because Python ignores nothing new and the Go decoder reads `user`:
- `center/internal/status/handler_test.go`
- `tests/support.py`
- `test_stream_consumer.py`
- `test_redis_integration.py`
- `test_review_round2.py`
- `test_review_round3.py` (its text `replace` targets integer and string fields that the new key does not touch)
- `test_status_event_validation.py`

`ingest_file.py` is unchanged too (feature 9).

### Decoder shape (Go, req. 8)

`fieldReader.raw` folds `null` into "absent", so namespace cannot use `d.str`. Read the raw map directly:

```go
func (r *fieldReader) namespace() Namespace {
	v, ok := r.fields["namespace"]
	if !ok {
		return NamespaceUser
	}
	if string(v) == "null" {
		r.failf(`namespace must be "user" or "eval", got null`)
		return ""
	}
	var s string
	if err := json.Unmarshal(v, &s); err != nil {
		r.fail("namespace", err) // `field "namespace": ...`
		return ""
	}
	if _, known := knownNamespaces[Namespace(s)]; !known {
		r.failf("unknown namespace %q", clipString(s))
		return ""
	}
	return Namespace(s)
}
```

`failf` and `clipString` are small helpers if no existing ones fit. The final names are for the builder to pick.

---

## Tasks

One commit per task unless marked otherwise.

### Phase 0: Gate and baseline

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 0 | **Stop: Gate T.** Ibrahim approves spec T1–T13, A1–A4 and plan P1–P4. | none | Approval recorded in the build notes |
| 0a | Create the worktree and branch from `rag_eval` `49af546`. Copy today's `ingest_event.json` and `status_indexed.json` to `/tmp/event-namespace-legacy/`. Run the `make test` baseline. No commit. | none | `make test` green; both copies saved |

### Phase 1: Schemas (depends on Phase 0)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 1 | Write T1 (enum `{user, eval}` in both schemas, not required; equal to the Python enum, so the test defines the expected set inline until task 4 adds `Namespace`) and T3 (the ingest schema rejects `"prod"`, `"USER"`, `""`, `null`, `1`, `true`). See them red (`KeyError: 'namespace'`, and accepted mutations because `additionalProperties`). Add the property to both schemas. | 2 schemas, `test_contracts.py` | T1, T3 green; Go untouched |

### Phase 2: Go codec (depends on Phase 1)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 2 | `DecodeStatus` namespace. Write inline-payload tests in `status_test.go`: absent → user; `"user"`; `"eval"`; `"prod"`, `"USER"` and `""` → `unknown namespace`; `null` → `got null`; `1` → `field "namespace"`; each wraps `ErrInvalidStatusEvent`. See them red (compile error on `ev.Namespace`, then wrong values). Implement the type, constants, set and reader. | `status.go`, `status_test.go` | `go test ./internal/events` green. Existing fixtures still decode (they have no namespace yet, so they read user) |
| 3 | Ingest struct field. Change the generator in `models_test.go`: the 3 bases get `NamespaceUser`; add a guard that `"namespace":"<ns>"` is in the marshalled bytes before `-update` writes; `TestIngestEventFieldNames` expects 9 keys. See red (compile error, then the 8-key count). Add the struct field, then run `go test ./internal/events -update` **after** the guard is green on the marshalled bytes. | `models.go`, `models_test.go`, 3 regenerated ingest fixtures | T9 (user part) and T10 green. Python suite still green: it ignores the new key and the counts are unchanged. Run `uv run pytest tests/test_contracts.py` to confirm |
| 4 | Outbox publishes user. Assert `Namespace == events.NamespaceUser` on the fake producer's `published` events in an existing publish test. See red (empty namespace). Set the field in `worker.go`. Also set `Namespace` in `producer_integration_test.go` (build tag `integration`, compile-checked by `go vet -tags integration ./...`). | `worker.go`, `worker_test.go`, `producer_integration_test.go` | T12 (unit) green; `go vet -tags integration ./internal/events/redis/` clean |

**Deviation (open for veto, P4):** task 3 commits 5 files. Three are generator output and cannot be committed apart from the struct change without a stale-fixture commit.

### Phase 3: Python codec (depends on Phase 2)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 5 | `Namespace` enum and both events. Write T5 (parse rejects the T3 mutations, matching `namespace`), T6 (status defaults, factories, constructor rejection, schema-valid output for both namespaces), and the parse half of T4 for the regenerated fixtures (→ `USER`). Change T1 to compare against `Namespace`. Change `rebuild` to pass `namespace`. See red (`ImportError: Namespace`). Implement in `status_event.py`. The round-trip test then fails on the 4 status fixtures that lack the key: add `"namespace":"user"` to those 4 (after `attempts`). Go still green, because it now reads `user` explicitly. | `status_event.py`, `test_contracts.py`, 4 status fixtures | T1, T4 (partial), T5, T6 green; `go test ./internal/events` green |

**Deviation (P4):** 6 files, of which 4 are one-line fixture edits forced by "always write namespace". Without them the commit is red.

### Phase 4: New fixtures and exhaustive lists (depends on Phase 3)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 6 | Status fixtures. Extend Go `TestValidStatusFixtures` (`namespace` column; the 4 user files → user; 2 eval files → eval; legacy → user) and `TestInvalidStatusFixtures` (4 new files with their messages). In Python: valid count 4 → 7, the `LEGACY_FIXTURES = {"status_indexed_no_namespace.json"}` exclusion in both round-trip tests, and the legacy test (no `namespace` key, schema accepts, file is in the glob). See red on both sides (missing files, counts). Add the 3 valid fixtures (legacy copied from `/tmp/event-namespace-legacy/status_indexed.json`) and the 4 invalid ones. | 7 fixture files, `fixtures_test.go`, `test_contracts.py` | T2 (status), T6a, T7, T8 green |
| 7 | Ingest fixtures. Go: add `ingest_event_eval.json` (base + `NamespaceEval`) to the generator; add a legacy test that unmarshals `ingest_event_no_namespace.json` into `StreamIngestionEvent`, expects an empty `Namespace`, and asserts the file is not in `ingestFixtures()`. Python: ingest count 3 → 5, plus the rest of T4 (eval → `EVAL`, legacy → `USER`). See red. Copy the legacy file from `/tmp/event-namespace-legacy/ingest_event.json`, then run `go test ./internal/events -update` to write the eval fixture. | 2 fixture files, `models_test.go`, `test_contracts.py` | T2 (ingest), T4, T9 (eval part), T11 green |

**Deviation (P4):** task 6 has 9 files, 7 of them fixtures, each a few lines of JSON. Both suites list fixtures exhaustively, so a file and its list entries must land together.

### Phase 5: Acceptance, review, delivery (depends on Phase 4)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 8 | Full acceptance. No commit unless a fix is needed. Optional: `make test-integration` if Redis is up (`producer_integration_test` round trip with namespace). | none | **T13:** `make test` green (`proto-check`, Go `-race`, Python, web) |
| 9 | Review: one `phase-reviewer` round on the branch diff against the spec. Fix findings test-first and re-run `make test`. | fixes only | Review PASS |
| 10 | Delivery: local `--no-ff` merge into `rag_eval` (trunk) after the owner confirms. Update the epic row (feature 2 → done), the build notes and memory. | `.planning` (main checkout) | Owner's choice recorded |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|----------------|-------|-----|
| none in this feature | — | Shared fixtures and both exhaustive lists. Parallel edits would make commits red |

| Sequential | Depends on | Why |
|------------|------------|-----|
| 0a | 0 | No work before Gate T |
| 1 | 0a | Schemas define what the fixtures must satisfy |
| 2 | 1 | The decoder is independent of fixtures. It goes first so later fixture edits have a reader |
| 3 | 2 | Same package. The `Namespace` type comes from task 2 |
| 4 | 3 | Needs the struct field |
| 5 | 4 | Python always-write forces the status fixture edits. Go must already read `namespace` so it stays green |
| 6 | 5 | Round-trip tests need the Python factory `namespace` kwarg |
| 7 | 3, 5 | Needs the Go generator field and the Python parse |
| 8–10 | 7 | Acceptance on the finished change |

**Epic-level parallelism:** feature 4 (fingerprint) touches none of these files and can run alongside this feature in its own worktree.

---

## Testing plan (traced to the spec)

| Layer | Tests | Spec item / edge case |
|-------|-------|------------------------|
| Data layer | None (no DB) | — |
| Contract (schema) | T1 enum, T2 fixtures accepted/rejected, T3 ingest mutations | req. 1; edge cases 2, 3, 4 |
| Codec logic (Python) | T4 parse values, T5 rejects, T6 status serialization, T6a round trip and legacy set | req. 2–5, 15; edge cases 1, 2, 8 |
| Codec logic (Go) | Task 2 inline decode table, T7 valid fixtures, T8 invalid fixtures with messages | req. 6, 8, 14; edge cases 1, 3, 4 |
| Producer / integration | T9 byte-exact generator plus guard, T10 9 keys, T11 legacy ingest, T12 outbox (unit) plus producer round trip (integration, optional) | req. 7, 9–11 |
| Regression | T13 `make test`; existing handler, consumer and review-round tests read the regenerated fixtures unchanged | edge case 6 |
| Not tested here | Duplicate-key behaviour (edge case 5, existing behaviour); the consumer window (edge case 7, feature 7) | — |
| UI | Not applicable | — |

---

## Defaults (open for veto)

| # | Default | Why |
|---|---------|-----|
| P1 | Branch from `rag_eval` `49af546`; deliver by local `--no-ff` merge into `rag_eval` | `rag_eval` is the eval trunk; same as feature 1 |
| P2 | Tests live in existing files (`status_test.go`, `models_test.go`, `fixtures_test.go`, `worker_test.go`, `test_contracts.py`); no new test files | Each file already owns that layer |
| P3 | The integration run in task 8 is optional | Needs Redis. The unit test plus `go vet -tags integration` cover compile and logic |
| P4 | Tasks 3, 5 and 6 exceed 3 files | Generated output or shared fixtures must land with the code and lists that make them pass (see Deviations) |

## Gate 2 checklist

**Architecture**
- [x] Follows existing patterns: typed string enums like `Outcome` and `FailureReason`; the Go-generated ingest fixtures keep using `-update`; hand-written status fixtures; the Python `StrEnum` plus `_coerce`
- [x] Layering: only the producer (`outbox.Worker`) and the codecs change; the handler and consumer are untouched (features 3 and 7)
- [x] Files stay in their existing directories

**Task breakdown**
- [x] Every file to change is listed (14 code and test files plus 7 existing fixtures)
- [x] All 9 new fixture files are listed with locations and sources
- [x] Tasks are small; the 3 over-limit tasks are flagged (P4)
- [x] Dependencies are clear (sequential table)
- [x] Parallel vs sequential is marked

**Testing**
- [x] Data layer: not applicable
- [x] Logic: Go and Python codec tests
- [x] Integration: generator byte-exactness, outbox unit, optional Redis round trip, full `make test`
- [x] UI: not applicable
- [x] Spec edge cases 1–8 are mapped (two marked as not tested here, with the reason)

---

## Build notes

### 2026-12-16 build

- **Task 0 (Gate T).** Owner ran `/spartan:build` after the plan. Taken as approval of T1–T13, A1–A4 and P1–P4, following the feature 1 precedent; not confirmed explicitly.
- **Task 0a.** Worktree `.worktrees/eval-event-namespace` from `rag_eval` `49af546`. Baseline `make test` green: Go all ok, 750 Python, 240 web.
- **Tasks 1–7**, each seen red first: `eb7ac65` schemas, `e7ff7d6` Go decoder, `50099fa` ingest struct and regenerated fixtures, `93762ab` outbox, `5eb6a09` Python codec, `691bc8f` status fixtures, `79b6f1c` ingest fixtures.
  - Task 4's first red was a missing import in the test, not the behaviour. Fixed, re-run red without the field (`namespace = ""; want "user"`), and the unpushed commit was amended.
  - Both legacy fixtures are byte-identical to the `49af546` versions.
- **Task 8.** T13: `make test` green, 799 Python, 240 web. The Redis round trip was compile-checked with `go vet -tags integration`, not run.
- **Task 9 (review).** Round 1 PASS, 0 HIGH. All 4 findings fixed in `96527cc`: `namespace` added to `docs/rag-poc-prd.md` 4.1 and 4.2 and to the `docs/architecture.md` diagram, `clip` takes a string, smaller struct diff. `make test` green again.
- **Task 10 (delivery).** Owner approved a local `--no-ff` merge into `rag_eval`: `f75c52b`, not pushed. `make test` on `rag_eval` in the main checkout green (799 Python, 240 web). Worktree kept.

