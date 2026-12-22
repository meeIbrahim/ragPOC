# Plan: Phase 2 — Hardening and Test Backfill

**Spec**: .planning/specs/phase-2.md
**Epic**: RAG POC (`docs/rag-poc-prd.md`)
**Created**: 2026-11-03
**Status**: draft (amended by `/spartan:think`, 2026-11-06: two PRs, see "Delivery split")

Stack: the Go center service (`services/center`, `go test -race`), the compose e2e (`scripts/e2e.sh`, `services/center/e2e`, `e2e` build tag), and an audit of the Python tests. There is no Kotlin or Next.js, so the spartan layering maps to Go's: handlers → `upload.Service` → consumer-side `Store`/`Blob` interfaces → `store/sqlite` and the MinIO adapter. Workers (`hashing`, `outbox`) call only their own `Store`/`Blob`/`Producer` interfaces. The tests follow that layering: real SQLite below the interfaces, hand-written fakes above them.

**Workspace:**
- **PR 1:** fast-forward local `main` to `origin/main` (`10f0f7b`). Create worktree `.worktrees/phase-2-regression` on branch `feature/phase-2-regression-tests`.
- **PR 2:** after PR 1 merges, create worktree `.worktrees/phase-2-faults` on branch `feature/phase-2-fault-e2e` from the updated `main`.
- Symlink `.planning` into each worktree as in Phase 1, and never `git add` it.

## Delivery split (`/spartan:think`, 2026-11-06)

Regression safety is the only must-have. The failure e2e is a should-have, delivered as a second PR.

| PR | Tasks | Gate |
|---|---|---|
| **PR 1: regression tests** (must) | 1, 2, 2b, 7–12, 13–15, 16–17, 18–20, 21a, 22, 28, 29a, 30a | `make test` green with no containers; mutation check recorded; review PASS |
| **PR 2: fault e2e** (should) | 3, 5a, 5b, 6, 21b, 23–27, 29b, 30b | `make e2e` (Phase 0) unchanged and green; `make e2e-faults` green; review PASS |

**Conventions for every PR 1 test task:**
- **Outcome fakes.** Fakes keep in-memory row state (status, retries, `claimed_by`), and tests assert the end state. Call order is asserted only where order is the contract: publish before `MarkPublished`, and no write after a lost claim. Pre-mortem #1.
- **Invariant messages.** Every guard or claim test's failure message names the rule that broke. For example: `both claimers won: ClaimOutboxMessage must be fenced on status=PENDING`, not only `got 2, want 1`. That way an agent fixes the code, not the test.

**Fake ownership after the split:**
- Task 14 creates `hashing/fakes_test.go` and task 16 creates `outbox/fakes_test.go`, both in PR 1.
- Tasks 5a and 5b (PR 2) extend those fakes instead of creating them.

---

## Architecture

### Components

| Component | Type | Purpose |
|---|---|---|
| `now func() time.Time` on `sqlite.Store`, `sqlite.OutboxStore`, `hashing.Worker`/`Sweeper`, `outbox.Worker`/`Sweeper`, `upload.Service` | Testability seam | R1, D3. Default `time.Now().UTC()`; the same pattern as `status.Handler` |
| `config.HashingConfig`, `config.OutboxConfig` under `GoConfig` | Config | R2, D5. `[go.hashing]`, `[go.outbox]`; required; `job_timeout < stale_threshold` |
| `hashing.Config.HangAfterClaim`, `outbox.Config.HangAfterPublish` | Fault hook | R3, D6, A1. Block on the run ctx with the claim held |
| `parseFault(string) (fault, error)` in `cmd/api` | Bootstrap | R3. Maps `CENTER_FAULT` to the two bools; unknown value → error; set value → one WARN |
| `export_test.go` in `store/sqlite` | Test seam | Lets the external `sqlite_test` package set `now` (it must stay external: `testutil` imports `store/sqlite`) |
| Per-package fakes (`fakes_test.go`) | Test doubles | A4. Call recording plus injectable errors for `hashing.Store`/`Blob`, `outbox.Store`/`Producer`, `upload.Store`/`Blob` |
| `TestPhase2` in `e2e/faults_test.go` | e2e | R8. One subtest per step (`<scenario>_arrange`, `<scenario>_verify`), state passed by a unique filename |
| `run_fault` in `scripts/e2e.sh` | e2e driver | R8. Redis stop and `up --wait`, `docker kill`, center re-create (`--force-recreate --wait`) with or without `CENTER_FAULT`, `RestartCount` check |

### New Files

| File | Location | Purpose |
|---|---|---|
| `export_test.go` | `services/center/internal/store/sqlite/` | `func SetNow(s *Store, now func() time.Time)` (sets `Store` and its `OutboxStore`) |
| `intent_store_test.go` | `internal/store/sqlite/` | R4 intents |
| `store_test.go` | `internal/store/sqlite/` | R4 `StartIngestion` (incl. concurrent), `GetDocumentByHash` |
| `outbox_store_test.go` | `internal/store/sqlite/` | R4 outbox |
| `migrations_test.go` | `internal/store/sqlite/` | R4 up/down, CHECK constraints |
| `hasher_test.go` | `internal/hashing/` | `Sum256` vectors, large reader |
| `fakes_test.go` | `internal/hashing/`, `internal/outbox/`, `internal/upload/` (package `upload`) | Fakes |
| `worker_test.go` | `internal/hashing/`, `internal/outbox/` | R5 workers and the R3 hook |
| `sweeper_test.go` | `internal/hashing/`, `internal/outbox/` | R5 sweepers, `DefaultConfig` invariant, worker ids |
| `service_test.go` | `internal/upload/` (package `upload`, internal) | R6 service |
| `routes_test.go` | `internal/upload/` (package `upload_test`) | R6 router |
| `producer_integration_test.go` | `internal/events/redis/` (`integration` tag) | R7 producer |
| `redis_test.go` | `internal/events/redis/` | R7 `NewClient` ping failure (unreachable port, no Redis needed) |
| `intent_test.go` | `internal/domain/` | R7 `IntentState` round-trip |
| `key_test.go` | `internal/storage/minio/` | R7 sharding and the panic contract (D4) |
| `main_test.go` | `services/center/cmd/api/` | R3 `parseFault` |
| `clock_test.go`, `testdata/bad.go.txt` | `services/center/internal/archtest/` | R10 clock scan (PR 1, task 2b) |
| `faults_test.go` | `services/center/e2e/` | R8 `TestPhase2` |

### Files to Change

| File | What Changes | Why |
|---|---|---|
| `internal/store/sqlite/store.go` | `now` field; `NewStore` sets it on `Store` and `OutboxStore`; `StartIngestion` uses it | R1 |
| `internal/store/sqlite/outbox_store.go` | `now` field; `ClaimOutboxMessage` uses it | R1 |
| `internal/hashing/worker.go` | `now` on `Worker`/`Sweeper`; `HangAfterClaim` in `Config` and in `process` | R1, R3 |
| `internal/outbox/worker.go` | `now` on `Worker`/`Sweeper`; `HangAfterPublish` in `Config` and in `processMessage` | R1, R3 |
| `internal/upload/service.go` | `now` field on `Service` (3 call sites) | R1 |
| `internal/config/config.go` | `HashingConfig`, `OutboxConfig`, `Validate` rules | R2 |
| `internal/config/config_test.go` | Parse and reject tests for the new keys; `TestE2EConfigUsesShortTimings` covers them | R2, R7 |
| `config.toml` | `[go.hashing]`, `[go.outbox]` (today's defaults); fix the `[ingestion]` comment | R2 |
| `deploy/config.compose.toml`, `config.faults.toml`, `config.faults-blackhole.toml` | Same keys, today's defaults | R2 |
| `deploy/config.e2e.toml` | Same keys, short values (see below) | R2, R8 |
| `cmd/api/main.go` | Build both `Config`s from `cfg.Go`; `parseFault(os.Getenv("CENTER_FAULT"))` | R2, R3 |
| `internal/testutil/sqlite.go` | Export a `MigrationFiles(t, "up"|"down")` helper (today's `migrationFiles` handles up only) | R4 migrations test |
| `internal/upload/handlers_test.go` | Confirm and poll handler tests (existing `POST /upload` tests unchanged) | R6 |
| `e2e/helpers_test.go` | Split `upload` into `createIntent`/`putBytes`/`confirm` (keep `upload` as their composition); `intentByFilename`; `outboxRow`; `ingestEntriesFor(hash)` via `XRANGE`; a DB-only scenario for steps that run while Redis is down | R8 |
| `docker-compose.e2e.yml` | `center.environment.CENTER_FAULT: ${CENTER_FAULT:-}` (empty means no fault) | R8 |
| `scripts/e2e.sh` | `--faults` mode with `FAULT_SCENARIOS` plus `run_fault`; per-run `E2E_RUN_ID`; per-scenario restore; summary rows. The default mode is unchanged | R8 |
| `Makefile` | `e2e-faults` target (PR 2); N1 `test-integration` if cheap | R8, N1 |

### e2e timings (`deploy/config.e2e.toml`)

| Table | interval | batch_size | job_timeout | max_retries | recovery_interval | stale_threshold |
|---|---|---|---|---|---|---|
| `[go.hashing]` | 1s | 20 | 3s | 3 | 1s | 10s |
| `[go.outbox]` | 2s | 100 | 3s | 12 | 1s | 10s |

- **Outage budget.** `main.go` runs 2 outbox workers, each on its own 2s ticker, and both retry the same PENDING row. So the row takes 0.5 to 1 attempt per second, and `max_retries=12` gives 12 to 24s before `BLOCKED`. That covers the time between `redis_outage_short` arrange exiting at `retries >= 1` and Redis being healthy again: about 3 to 6s for `compose run` teardown plus `up --wait redis`. `redis_outage_long` waits up to 60s for `BLOCKED`.
- **Stale threshold is 10s, not 5s.** The hung process keeps its own sweepers running. With 5s, a slow arrange lets the sweeper recover the held claim before the kill. For the outbox, the second hooked worker would then publish a third entry. Each kill arrange also asserts the claim is younger than `stale_threshold / 2` before it exits (task 25).
- **Phase 0.** Phase 0 scenarios only get faster (outbox interval 5s → 2s), and no Phase 0 assertion depends on it. Task 27 re-runs them all to confirm.

---

## Tasks

Each task is one commit unless marked. Tests run with `go test -race ./...` from `services/center` after every task.

### Phase 1: Seams (R1, R2, R3)

| # | Task | Files | Test |
|---|---|---|---|
| 1 | Inject `now` into the store: field on `Store` and `OutboxStore`, set by `NewStore`; `SetNow` test export | `store.go`, `outbox_store.go`, `export_test.go` | Existing tests pass; one new test: `ClaimOutboxMessage` stamps `claimed_at` = injected time |
| 2 | Inject `now` into workers, sweepers and the upload service | `hashing/worker.go`, `outbox/worker.go`, `upload/service.go` | These packages have no tests yet, so the gate is `go build ./... && go vet ./...` plus `grep -rn 'time.Now()' internal --include='*.go' \| grep -v _test` showing only the default funcs. The exact-cutoff tests in tasks 15, 17 and 18 are what prove the seam |
| 3 | **One task, one commit, 7 files** (required keys break the deploy configs in between): `HashingConfig`/`OutboxConfig` structs; `Validate` rules (> 0, `job_timeout < stale_threshold`); `validTOML` in `config_test.go` gains the keys; the keys go in `config.toml` and all 4 deploy configs (e2e values from the timings table); the `[ingestion]` "MaxRetries in code" comment is fixed in the 4 files that carry it | `config.go`, `config_test.go`, `config.toml`, `deploy/config.compose.toml`, `config.faults.toml`, `config.faults-blackhole.toml`, `config.e2e.toml` | Missing key, zero value and `job_timeout >= stale_threshold` each rejected; `TestLoadRealConfig` (no unknown keys), `TestDeployConfigsLoad`, `TestE2EConfigUsesShortTimings` extended to the new keys |
| 4 | (merged into task 3) | — | — |
| 5a | (PR 2) Hash fault hook, test first: `HangAfterClaim` in `hashing.Config`; in `process`, after the claim and before `hashAndRecord`, log one WARN, block on the run ctx, return with no release. Extends the hashing fakes from task 14 | `hashing/worker.go`, `hashing/fakes_test.go`, `hashing/worker_test.go` | Red first: with the flag set, no `ReleaseIntentClaim`/`MarkIntentFailed`/`StartIngestion` call until run ctx cancel, even past `JobTimeout`; flag unset changes nothing |
| 5b | Outbox fault hook, test first: `HangAfterPublish` in `outbox.Config`; after a successful publish and before `MarkPublished`, same shape. Extends the outbox fakes from task 16 | `outbox/worker.go`, `outbox/fakes_test.go`, `outbox/worker_test.go` | Red first: one publish, then neither `MarkPublished` nor `ReleaseClaim` until cancel |
| 6 | `main.go`: build both `Config`s from `cfg.Go.Hashing`/`cfg.Go.Outbox`; `parseFault` maps `""`, `hash-hang`, `outbox-hang-after-publish`; unknown → `run()` error; set → WARN | `cmd/api/main.go`, `cmd/api/main_test.go` | `parseFault` table test incl. unknown value naming the value; `go build ./...`; dev `docker compose up center` starts with unchanged timings |

**Added by `/spartan:think` (PR 1, right after task 2):**

| # | Task | Files | Test |
|---|---|---|---|
| 2b | Clock scan test (R10): parse every non-test `.go` file under `cmd/` and `internal/` with `go/parser`. Fail on any `time.Now`, `time.Since` or `time.Until` reference that is not the value of a composite-literal key `now` or an assignment to a `.now` field, so both `now: time.Now` (`status/worker.go`) and `now: func() time.Time { return time.Now().UTC() }` pass. The message names the file:line and the rule | `internal/archtest/clock_test.go`, `internal/archtest/testdata/bad.go.txt` | Red first: the rule fails on the testdata fixture (bare `time.Now()`, `time.Since`); passes on the real tree after task 2; a reverted task 2 site fails it |

### Phase 2: Store tests (R4) (depends on task 1)

| # | Task | Files | Test |
|---|---|---|---|
| 7 | Intent state transitions: `UpdateIntentToUploaded` (wins once, 0 when `UPLOADED`, 0 past `expires_at`), `UpdateIntentToExpired`, `GetIntentsForHashing` (only `UPLOADED`, ordered, limit) | `intent_store_test.go` | as listed |
| 8 | Intent claims: `UpdateIntentToHashing` single winner (N goroutines), `MarkIntentFailed`/`ReleaseIntentClaim` fenced plus retries plus `FAILED` at max, `RecoverStaleIntents` (stale only, demote or `FAILED`, fresh claims untouched) | `intent_store_test.go` | as listed; `now` via `SetNow` for cutoffs |
| 9 | `StartIngestion`: new hash; existing hash (no doc, no outbox, intent linked); lost claim rolls back all; two intents with one hash concurrently → 1 doc, 1 outbox, both `HASHED` (edge 5); `GetDocumentByHash` found and `nil, nil` | `store_test.go`, `testutil/sqlite.go` (only if a seed helper is needed) | as listed |
| 10 | Outbox: `FetchCandidates`, `ClaimOutboxMessage` single winner, `MarkPublished` fenced (stale worker 0 rows after re-claim, edge 7), `ReleaseClaim` (retries, `BLOCKED` at max, fenced), `MarkBlocked` fenced, `RecoverStaleOutbox` | `outbox_store_test.go` | as listed |
| 11 | Migrations: all up, then all down in reverse, then up again; CHECK constraints reject a bad status on each table | `migrations_test.go`, `testutil/sqlite.go` | as listed |
| 12 | Mutation check (**no commit**): drop each `claimed_by`/status guard in turn and confirm a task 8 or 10 test fails; revert. Record the results in Build notes | — | Every guard is killed by at least one test |

### Phase 3: Worker tests (R5) (depends on task 2; parallel with Phase 2)

Build task 14's hashing fakes first and check their shape against the outcome-fake convention before copying it for the outbox (task 16). This de-risks pre-mortem #1.

| # | Task | Files | Test |
|---|---|---|---|
| 13 | `Sum256` vectors (empty, `"abc"`, a 10 MB reader) | `hashing/hasher_test.go` | as listed |
| 14 | Hash `pass` and `process`: fetch error, claim error continues, claim lost skipped, ctx cancelled mid-batch; success; missing temp path or object → `markFailed`; transient error → `releaseClaim`; `ErrLostClaim` leaves the row alone; job timeout still releases using the worker ctx | `hashing/worker_test.go`, `hashing/fakes_test.go` | as listed, with no fall-through after any failure |
| 15 | Hash `Sweeper.Run`: cutoff = injected `now - StaleThreshold` exactly; error logged and loop continues; stops on cancel. `DefaultConfig` invariant; `NewWorkerID` unique | `hashing/sweeper_test.go` | as listed |
| 16 | Outbox `processMessage` every branch (design 4.2) plus `publishMessage` mapping (`Attempts = document.Retries`, `BucketPath`, `SchemaVersion`, `CreatedAt` = injected now) | `outbox/fakes_test.go`, `outbox/worker_test.go` | as listed |
| 17 | Outbox `pass`, `Sweeper.Run`, `DefaultConfig` invariant, `NewWorkerId` contains `/outbox/` | `outbox/worker_test.go`, `outbox/sweeper_test.go` | as listed |

### Phase 4: Upload tests (R6) (depends on task 2; parallel with Phases 2, 3)

| # | Task | Files | Test |
|---|---|---|---|
| 18 | `CreateIntent` (presign/repo errors, fields, `expires_at = now + 2h`); `ConfirmUpload` (first `UPLOADED`, idempotent repeats, expired, failed, not found, lazy-expire branch and its 0-row recursion) | `upload/fakes_test.go`, `upload/service_test.go` | as listed |
| 19 | `GetUploadStatus`: `WAITING` past expiry → `EXPIRED`; hashed → document status (each of `PROCESSING`/`INDEXED`/`FAILED`); `HASHING`/`HASHED` without hash → `PROCESSING`; unknown state → `ErrIntentUnknown`; hash set but document missing | `upload/service_test.go` | as listed |
| 20 | Handlers: confirm 202, each sentinel → status code, 404; poll 200 with `Cache-Control: no-store`, 404, 500. Router: bare `POST /upload` (no redirect), `/upload/{id}` prefix stripping | `upload/handlers_test.go`, `upload/routes_test.go` | as listed |

### Phase 5: Small packages (R7) (parallel with Phases 2-4)

| # | Task | Files | Test |
|---|---|---|---|
| 21a | (PR 1) `NewClient` ping failure (unreachable port) returns an error. The close is not observable from outside (`rdb` is private), so it is not asserted | `events/redis/redis_test.go` | Runs in `make test`, no Redis |
| 21b | (PR 2) Producer (`integration`): stream and `MAXLEN` from config, `event_type` and JSON `payload` round-trip, error wrapping (closed client), returns the id | `events/redis/producer_integration_test.go` | `go test -tags integration ./internal/events/redis/` against a running Redis |
| 22 | `IntentState` round-trip and unknown → `IntentUnknown`; `IngestionObjectKey` sharding and the asserted panic with its contract comment | `domain/intent_test.go`, `storage/minio/key_test.go` | as listed |

### Phase 6: Failure e2e (R8, PR 2) (depends on tasks 3, 6)

The fault scenarios run under a new `make e2e-faults`. `make e2e` stays the Phase 0 set, so a timing flake here never turns the stable e2e red (pre-mortem #4).

| # | Task | Files | Test |
|---|---|---|---|
| 23 | e2e plumbing: split `upload` into `createIntent`/`putBytes`/`confirm`, which **return errors** (no `t.Fatalf` from the concurrent confirm goroutines); `intentByFilename`, `outboxRow`, `ingestEntriesFor` (`XRANGE`, filtered by hash, read-only); a DB-only scenario helper (`newScenario`/`newRedis` fatally ping Redis). Fault scenarios never call `resetStreams`. Compose passes `CENTER_FAULT` | `e2e/helpers_test.go`, `docker-compose.e2e.yml` | `go vet -tags e2e ./e2e` locally (the package only builds in the image); Phase 0 `make e2e SCENARIOS=indexed` still passes |
| 24 | `TestPhase2`: `duplicate_upload_concurrent` (one step, confirms through channels); `redis_outage_short_arrange`/`_verify`; `redis_outage_long_arrange` (waits up to 60s for `BLOCKED`)/`_verify`. Arrange steps never touch Redis | `e2e/faults_test.go` | Run in task 26 |
| 25 | `TestPhase2`: `hash_kill_mid_claim_arrange`/`_verify` (arrange asserts `HASHING` is held and `claimed_at` is younger than `stale_threshold / 2` just before it exits, edge 1); `outbox_kill_after_publish_arrange`/`_verify` (arrange waits for outbox `CLAIMED` plus one ingest entry plus doc `INDEXED`, and asserts the same claim age). Verify waits up to 30s (stale 10s plus a sweep) | `e2e/faults_test.go` | Run in task 26 |
| 26 | `scripts/e2e.sh`: `FAULT_SCENARIOS` and `run_fault <name>`. Steps: (1) re-create `rag-consumer` with `RAG_STUB_MODE=indexed`; (2) when needed, re-create center with `CENTER_FAULT=<v>` set **inline on that one command** via `up -d --force-recreate --wait --no-deps center` (never `export` it); (3) `stop redis` or not; (4) run arrange; (5) `kill -s SIGKILL center` or `up -d --wait --no-deps redis` (`start` has no health wait); (6) re-create center **without** the fault via `up -d --force-recreate --wait --no-deps center`, **only while Redis is up** (`NewClient` pings, so a center started with Redis down exits 1), then check its log has no fault WARN (edge 10); (7) run verify. Steps 2, 5 (kill) and 6 apply **only to the two kill scenarios**. The outage scenarios never re-create center: a re-created container resets `RestartCount` to 0. So `redis_outage_long` compares center `RestartCount` before and after, untouched (A3). Fault mode: `scripts/e2e.sh --faults` (shared stack setup, cleanup and summary) runs only `FAULT_SCENARIOS`; without the flag it runs only the Phase 0 list, exactly as today. **Per-scenario restore, pass or fail:** Redis is brought up with `up -d --wait`, and center is re-created without the fault if a kill scenario changed it, so one failed scenario never poisons the next. The unknown-name check covers the list of the selected mode. `Makefile` gains `e2e-faults: ./scripts/e2e.sh --faults $(SCENARIOS)` | `scripts/e2e.sh`, `Makefile` | `make e2e-faults SCENARIOS=<each>` passes; a forced arrange failure leaves Redis up and center fault-free for the next scenario |
| 27 | Full `make e2e` (Phase 0 only, unchanged) and full `make e2e-faults`. Fix what breaks (D2: one commit per bug, with its test) | as needed | Both summaries all PASS |

### Phase 7: Audit and acceptance (depends on all)

| # | Task | Files | Test |
|---|---|---|---|
| 28 | R9 audit (**no commit** unless a gap): map each R9 bullet to its existing Python test, add a test only for an unmapped bullet; `uv run pytest` and `-m integration` pass | `services/rag-service/tests/*` only if a gap exists | Mapping recorded in Build notes |
| 29a | PR 1 acceptance: `make test` with Docker stopped; `go test -race -count=50 -run 'Concurrent\|SingleWinner' ./internal/store/sqlite/`; the 2b scan test; `make e2e` (Phase 0) still green; N2 coverage numbers; task 12 mutation results present | — | PR 1 Testing Criteria ticked in Build notes |
| 29b | PR 2 acceptance: `make test`; `make e2e`; `make e2e-faults`; dev `docker compose up` smoke (upload → `INDEXED` with the default timings from TOML); `go test -tags integration ./internal/events/redis/`; N1 `make test-integration` if cheap | `Makefile` (N1 only) | PR 2 Testing Criteria ticked in Build notes |
| 30a, 30b | Review per PR (Gate 3.5, `/spartan:gate-review`): fix rounds as commits | as needed | Reviewer PASS |

### Parallel vs Sequential

| Parallel Group | Tasks | Why |
|---|---|---|
| A | 7-11, 13-17, 18-20, 21-22 | Disjoint packages and test files once the seams (1, 2, 5) exist |
| B | 23 with Phases 2-5 | e2e helpers touch only `e2e/` and the compose override |

| Sequential | Depends On | Why |
|---|---|---|
| 2 | 1 | Same seam pattern; keep one shape |
| 3 | — | One commit with all 7 files: required keys break the deploy configs in between |
| 6 | 3, 5a, 5b | Maps config and env to both `Config`s |
| 2b | 2 | The real tree passes the scan only once every site uses `now` |
| 5a, 5b | 14, 16 | Extend the fakes those tasks create (PR 2 after PR 1) |
| 16, 17 | 14 | Copy the reviewed fake shape |
| PR 2 (all) | PR 1 merged | Built from the updated `main` |
| 7-11 | 1 | Need `SetNow` |
| 12 | 8, 10 | Mutates the guards those tests cover |
| 24, 25 | 23 | Need the split helpers |
| 26 | 6, 24, 25 | Drives `CENTER_FAULT` and the steps; adds `make e2e-faults` |
| 27 | 26 | Full run |
| 28-30 | all | Acceptance and review |

---

## Testing Plan

### Data layer (real SQLite via `testutil.NewSQLite`, `-race`)
Tasks 7-11: every intent, document and outbox method; each claim and fence query; concurrent single-winner claims; concurrent `StartIngestion` (edge 5); stale fenced writes after a re-claim (edge 7); migrations up/down/CHECK; the task 12 mutation check. Cutoffs and expiry use the injected clock (edge 8).

### Business logic (fakes, no I/O)
Tasks 13-19: every branch of the hash and outbox workers, the sweepers' exact cutoffs, the job-timeout release with the worker ctx, the R3 hooks holding their claims, and the upload service's states and lazy-expire recursion. `parseFault` (task 6) and the config rules (task 3).

### API / integration
- Task 20: handlers and router via `httptest`.
- Task 21: the producer against a real Redis (`integration` tag).
- Tasks 24-27: five failure scenarios against the real compose stack, plus every Phase 0 scenario.

### UI
None.

### Spec edge case map

| Edge | Covered by |
|---|---|
| 1 Job timeout releases before kill | Tasks 5a, 5b (run ctx plus hook tests), 25 (arrange asserts the claim is held and young) |
| 2 SIGTERM vs SIGKILL | Task 26 (`kill -s SIGKILL`) |
| 3 Outage longer than retry budget | e2e timings table; tasks 24, 26 (short and long) |
| 4 Other components lose Redis | Verify polls with `eventually`; A3 `RestartCount` check (task 26) |
| 5 Concurrent duplicate upload | Tasks 9 (unit), 24 (e2e) |
| 6 Duplicate ingest event absorbed | Task 25 verify (2 entries, doc `INDEXED`, `retries = 0`). The stub is stateless and re-emits `INDEXED`; Go's CAS plus the `PROCESSING` guard make it a no-op |
| 7 Stale fenced write | Tasks 8, 10, 12 |
| 8 Clock injected in one place only | Task 2b scan test (permanent, in `make test`) |
| 9 Override missing the new keys | Task 3 (required keys, deploy configs load) |
| 10 Fault env leaks | Task 26 (re-create without the fault, check log) |

---

## Risks

| Risk | Mitigation |
|---|---|
| `docker kill` with `restart: unless-stopped` may let Docker restart the center with `CENTER_FAULT` still set | Task 26 re-creates the center with `--force-recreate` right after the kill; verify in task 26 which happens and record it |
| A stopped Redis makes go-redis wait on dial timeouts, so a publish takes longer than the outbox `job_timeout=3s` | A compose-stopped service has no DNS entry, so the dial should fail fast. If it does not, raise the e2e `job_timeout` (still < `stale_threshold`) and record it |
| The Python consumer crash-loops while Redis is down and is still restarting when verify starts | Verify polls the final state with `eventually` (the consumer has no healthcheck to wait on) |
| The short-outage window races the retry budget | Budget 12 to 24s (2 workers, `max_retries=12`) against 3 to 6s of teardown plus `up --wait redis`; arrange exits at `retries >= 1`; verify asserts `retries < max_retries` |
| Mutation runs lie through stale build caches (Phase 0 lesson, Python) | Go has no bytecode cache issue, but run `go test -count=1` for mutation runs |
| A center started while Redis is down exits 1 (`NewClient` pings) | Task 26 only re-creates center while Redis is up; the outage scenarios stop Redis after center is healthy |
| The hung process's own sweepers recover the held claim before the kill (more entries, higher `retries`) | `stale_threshold=10s`, and each kill arrange asserts claim age `< stale_threshold / 2` before exiting |
| Existing Phase 0 timings were tuned for an outbox interval of 5s | Task 27 runs the full Phase 0 set; if one breaks, fix the assertion or the e2e value, not production defaults |

---

## Gate 2

**Architecture**
- [x] Follows existing patterns: the `now` seam copies `status.Handler`; config keys copy `[go.status_consumer]` and its `Validate` style; the fault hook copies `RAG_STUB_MODE`; e2e steps copy the Phase 0 script/test split
- [x] Each layer calls only the layer below: no new production dependencies; tests fake at the consumer-side interfaces
- [x] Components in the right directories: tests sit next to their package; e2e in `services/center/e2e`

**Task breakdown**
- [x] All files to change listed
- [x] All new files listed with locations
- [x] Each task small (max 3 files, except task 3: 7 files, of which 5 are mechanical TOML additions that must land in one commit)
- [x] Dependencies clear
- [x] Parallel vs sequential marked

**Testing**
- [x] Data layer tests planned (Phase 2)
- [x] Business logic tests planned (Phases 3, 4)
- [x] API/integration tests planned (tasks 20, 21, Phase 6)
- [x] UI tests: n/a
- [x] Every spec edge case mapped (table above)

---

## Build notes: PR 1 (2026-11-06)

Branch `feature/phase-2-regression-tests`, worktree `.worktrees/phase-2-regression`, from `origin/main` `10f0f7b`.

**Commits:**

| Commit | What |
|---|---|
| `8734adc` | Clock seam in the stores, workers, sweepers and upload service (tasks 1, 2), plus the `internal/archtest` scan test (2b) |
| `c0c1868` | Store SQL tests (tasks 7–11) and the `testutil.MigrationFiles` up/down helper |
| `0d0f927` | Hash worker and sweeper tests (tasks 13–15) |
| `c619d05` | Outbox worker and sweeper tests (tasks 16, 17) |
| `49c2578` | D2 fix: the upload poll reports `EXPIRED` at exactly `expires_at` (the gate already refused there) |
| `78f404c` | D2 fix: the upload poll errors on an intent linked to a missing document, instead of returning `200 {"status": ""}` |
| `f9091e4` | Upload confirm and poll handler tests, router reachability (task 20) |
| `7bb0224` | `NewClient` startup failure, `IntentState` names, the `IngestionObjectKey` contract (tasks 21a, 22) |

**Task 12 mutation check:**
- 30 guard mutations in `intent_store.go`, `outbox_store.go` and `store.go` (`X = ?` → `(X = ? OR 1=1)`, `<` → `<=`, `>=` → `>`, dropped `ON CONFLICT`, `created == 1` → `>= 0`). All are killed.
- The first run left 5 survivors. All were status fences next to a `claimed_by` fence: `ReleaseIntentClaim`, `ReleaseClaim`, `MarkBlocked`, `RecoverStaleOutbox`, `StartIngestion`. Every move out of a claimed state clears `claimed_by`, so those status fences are defence in depth. Tests now seed the state they guard against directly.
- The harness is `/tmp/ragpoc_p2_mut/mutate.py` (not committed). It backs each file up and restores it from the copy.

**Spot mutations on the workers (all killed):**
- Release via the expired `jobCtx` (hash and outbox).
- A nil document released instead of blocked.
- A release after a `MarkPublished` error.
- `Attempts` taken from the outbox retries instead of the document retries.

The first `jobCtx` mutation survived, because the fakes ignored `ctx`. Every fake method now returns `ctx.Err()` first, like `ExecContext`. Lesson for PR 2 fakes: a fake must honour its context.

**Concurrency:** `go test -race -count=50 -run 'OneWinner|Concurrent' ./internal/store/sqlite/` passes.

**N2 coverage** (`-cover`, information only): `store/sqlite` 71.6% (most of the gap is error-wrapping branches), `hashing` 90.8%, `outbox` 87.1%, `upload` 89.1%.

**R9 audit (task 28):** every bullet maps to an existing test, so no new Python code.
- SQLite table: `test_sqlite_manager.py:60,71,80`.
- Collection: `test_qdrant_migration.py:27,37,43,52`; distance `test_foundation_hardening.py:68-81`.
- Payload index: `test_qdrant_migration.py:89,104,112`.
- `main` order and exit codes: `test_qdrant_migration.py:120`, `test_foundation_hardening.py:102-121`.
- Pytest: 736 passed, 24 deselected.

**Observations (not bugs):**
- `StartIngestion` leaves `claimed_by`/`claimed_at` set on a `HASHED` intent, while `MarkIntentFailed` and `ReleaseIntentClaim` clear them. It's harmless, because nothing reads a claim outside `HASHING`. The hash fake mirrors the SQL.
- The worker "no fall-through after failure" is enforced by the SQL fences rather than by call order. With outcome fakes, a fall-through into `MarkPublished` after a release is a no-op. That is acceptable under D10.

**Deviations from the plan:**
- The confirm and poll handler tests are in a new `upload/handlers_status_test.go` (internal package, reuses the service fake) instead of `handlers_test.go`.
- `make test` ran with Docker up. The default Go build tags and the pytest markers exclude every infra test by construction, and no default test dials anything except a closed local port (`redis_test.go`).

**Process slip:** during task 2b I ran `git checkout internal/hashing/worker.go` to undo a one-line mutation. That reset the whole file and wiped its uncommitted task 2 edits. I re-applied the edits, and the scan test and build confirmed the result. All later mutation runs use file copies.

**Review round 1 (NEEDS CHANGES, 1 MEDIUM and 7 LOW)**, fixed in "address review round 1":
- **MEDIUM.** `TestPass…WhenCancelled` (hash and outbox) could not fail. The ctx-honouring claim fakes already skip a cancelled claim, so deleting the `ctx.Err()` guard in `pass` left the outcome unchanged.
  - Correction: "all killed" above covered only the 30 store guards and the listed worker spot mutations. The `pass` cancel guard was never mutated.
  - Fix: the claim fakes count attempts, and the tests assert exactly 1. Re-mutated (guard deleted on a copy): both tests are now red, and the source is restored.
  - Lesson: with ctx-honouring fakes, a "stops when cancelled" test needs an attempt counter. Order is the contract here.
- Also fixed:
  - The blob fakes honour ctx.
  - The `Recover*` fakes say they only record their arguments.
  - The clock scan only allows `time.Now` or a func literal as a `now` value. `now: time.Now()` and an immediately called func literal are now violations (fixture lines 18 and 19).
  - The CHECK-constraint test has a positive control.
  - The 10 MiB hash test is renamed.
  - The intent-state round trip fails loudly when a new state is added.
  - The status handler asserts that a 500 does not leak the hash.
- Kept as is: the copy-pasted sweeper helpers (one per package; the reviewer agrees) and the D11 wording on the HTTP mapping tests (optional per the reviewer).
- Hygiene note from the review: `49c2578` carries the whole new upload test files, so red-first is only visible from the build log, not from history.
- First `make e2e` did not run: Docker Hub timed out on `golang:1.26` metadata, which is not cached locally. The script's trap cleaned up. A retry is pending.

**Review round 2: PASS** (reviewer ran `go test -race -count=3 ./...`). One optional nit is left: fixture violation 6 ends in `.Local` only so that the called func literal parses as a `.now =` value.

**Phase 0 `make e2e` retry: all 8 scenarios PASS.** It ran on the production code of `78f404c`. The round 1 commit `10df94e` is test-only (the reviewer confirmed no production diff), so the result holds for HEAD. The trap cleaned up and no containers are left.

---

## Build notes: PR 2 (2026-11-06)

PR 1 merged as `7fa5333`. Branch `feature/phase-2-fault-e2e`, worktree `.worktrees/phase-2-faults`, from `origin/main` `7fa5333`. The PR 1 worktree is removed.

**Commits:**

| Commit | What |
|---|---|
| `605fbdc` | Task 3: `[go.hashing]` and `[go.outbox]` keys are required and validated (`stale_threshold > job_timeout`, > 0, `schema_version >= 1`), in all 5 TOMLs, with the `[ingestion]` comment fixed. `OutboxConfig` embeds `WorkerConfig`, and BurntSushi decodes the embedded struct. |
| `321ddcc` | Tasks 5a and 5b: `HangAfterClaim` and `HangAfterPublish`, tests first. The block is on the run ctx and holds past `JobTimeout`. |
| `4afea22` | Task 6: `main.go` builds both configs from TOML. `parseFault` rejects an unknown value by name, and a set value logs a WARN. `DefaultConfig()` is now test-only. |
| `06e6e06` | Task 21b: producer integration tests (stream, payload round trip, approximate MAXLEN upper bound, error wrapping). Verified with a verbose run against a throwaway Redis: all ran, none skipped. |
| `c066ab3` | Task 23: upload steps that return errors, `intentByFilename`, intent and outbox readers, `newDBScenario` (no Redis), `CENTER_FAULT` and `E2E_RUN_ID` passthrough. |
| `4bb57f0` | Tasks 24–26: `TestPhase2` (5 scenarios, arrange and verify split), `scripts/e2e.sh --faults` with a per-scenario restore, `make e2e-faults`. |
| `40b4b5d` | N1: `make test-integration`. It defaults `REDIS_ADDR`, `REDIS_URL` and `QDRANT_URL`. MinIO credentials are deliberately not in the Makefile: the user exports `MINIO_*` to run that one test. |

**Results:**
- `make e2e-faults`: 5/5 PASS twice in a row.
  - Durations: `duplicate_upload_concurrent` 3–4s, `redis_outage_short` 9s, `redis_outage_long` 36s, `hash_kill_mid_claim` 17s, `outbox_kill_after_publish` 18s.
  - Center `RestartCount` during the long outage: 0 → 0.
  - Each run cleaned up fully, with 0 `ragpoc-e2e` containers left.
- `make e2e` (Phase 0): 8/8 PASS, unchanged.
- `make test`: Go race suite green, pytest 736 passed and 24 deselected.
- `make test-integration` against an isolated `ragpoc-p2-smoke` infra: Go green, Python 21 passed and 1 skipped (MinIO, no credentials set).
- Dev compose smoke (`ragpoc-p2-smoke`, `deploy/config.compose.toml` default timings, stub consumer): upload → `INDEXED` in about 6s, no fault WARN in the center log. Torn down afterwards (`down -v`, the two `p2smoke` images, the worktree `qdrant_data/` it created).

**Observations:**
- `docker compose kill -s SIGKILL center` followed by `up --force-recreate --wait` worked every time. The restart-policy race from the Risks table never showed: the re-create replaced the container.
- Presigned URLs carry `minio:9000`, so a host-side smoke needs `curl --resolve minio:9000:127.0.0.1` (the signature covers the Host header).

**Deviation:**
- A user-denied command (it read the credential lines of `config.toml`) changed the N1 design. The target no longer derives the MinIO keys.

**PR 2 review round 1 (NEEDS CHANGES, 2 MEDIUM and 5 LOW)**, fixed in "fix(e2e): address review round 1":
- **MEDIUM:** `logs | grep -q` under `pipefail` can exit with SIGPIPE (141) and read as "no fault". `center_has_fault` now reads the logs into a variable first. Lesson: in these scripts, never pipe into `grep -q` under pipefail.
- **MEDIUM:** a `CENTER_FAULT` or `E2E_RUN_ID` exported in the developer's shell would leak into the compose interpolation. The script now unsets both at the start.
- **LOW, budget:** e2e outbox `max_retries` 12 → 20, a 20–40s outage budget. This supersedes the 12 in the e2e timings table above; the long outage still waits 60s for `BLOCKED`.
- **LOW, duplicate test:** the duplicate e2e comment now says the race is not guaranteed there. The store test pins it deterministically.
- **LOW, defaults:** `TestRepoConfigKeepsTheWorkerDefaults` ties `config.toml` to `DefaultConfig()`.
- **LOW, reject cases:** added the missing ones (hashing `job_timeout`; outbox `interval`, `batch_size`, `recovery_interval`).
- **Not done:** `--wait` on the `rag-consumer` re-create. The consumer has no healthcheck, and the verify steps poll with `eventually`.

**PR 2 review round 2: PASS.** The comment nit is fixed. Re-run after the fixes: `make e2e-faults` 5/5 (started with a stray `CENTER_FAULT=hash-hang` in the environment, which the `unset` neutralised), `make e2e` 8/8. Cleanup was complete.
