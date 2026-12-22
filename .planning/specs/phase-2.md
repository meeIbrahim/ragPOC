# Spec: Phase 2 — Hardening and Test Backfill

**Created**: 2026-11-03
**Status**: draft (amended by `/spartan:think`, 2026-11-06: see "Think Session Amendments")
**Author**: Muhammad Ibrahim
**Epic**: RAG POC (`docs/rag-poc-prd.md` is the epic; this spec is its Phase 2, section 7)
**Source of truth**: `docs/rag-poc-prd.md` rev 2. Where this spec and the PRD differ, the PRD wins, except for the decisions in "Decisions Taken in This Spec".
**Inputs**: `.claude/doc/rag-poc-design.md` 3.4, 4.2 and 4.4 (test lists), PRD 6.2 (fixes).
**Builds on**: Phase 1 (PR #2, merged 2026-10-23, `10f0f7b`). Branch `feature/phase-2-hardening` from an up-to-date `main`.

---

## Problem

The Go code that most needs tests has none: the claim and CAS SQL for intents and the outbox, the recovery sweeps, and the hash and outbox workers. The upload service, the confirm and poll handlers, and the Redis producer have no tests either. A regression there does not fail loudly. It shows up later as a document stuck in `PROCESSING`, a duplicate event, or a lost retry. The design doc 4.4 failure modes have never been run against the real stack: a Redis outage during publish, a worker killed while it holds a claim, and concurrent duplicate uploads. So at-least-once delivery (L3) is a claim, not something we have seen hold. Phase 3 is the next change to Go, so this gap gets riskier with every phase.

## Goal

Two halves, in two PRs (amended 2026-11-06, D8):
1. **Regression safety (must, PR 1):**
   - Every design doc 4.2 test that is still missing exists and passes under `go test -race ./...`, in `make test` with no containers.
   - The task 12 mutation check shows each claim and fence guard is pinned by a test.
   - The clock seam is enforced by a scan test (R10).
2. **Proven failure modes (should, PR 2):** a new `make e2e-faults` runs these failure-injection scenarios against the real compose stack:
   - Redis outage, short and long.
   - A hash worker killed mid-claim.
   - An outbox worker killed between publish and mark.
   - A concurrent duplicate upload.

   `make e2e` stays the Phase 0 set and still passes.

Any bug the new tests expose is fixed in this phase, one commit per fix, with the test that found it.

## User Stories

- As the **owner**, I want `make test` and `make e2e` to fail loudly when I break a claim, a sweep, a retry count or a dedupe path, so I can change Go for Phase 3 without fear.
- As a **coding agent** working on Phase 3 or later, I want `make test` to fail with a message that names the broken rule (for example, a claim no longer fenced on its status), with no containers needed, so I fix my change instead of the test before the owner reviews it.

## Current State (verified 2026-11-03)

- PRD 6.2 fixes are **already done**: `main` returns through `run()` (no `log.Fatalf`), the shared errors are in `domain` (`internal/store/sqlite` imports only `domain` and `config`), the unused outbox errors are gone, and the `ID` comment is fixed. Phase 2 adds no 6.2 work.
- Existing Go tests: `config`, `events` (fixtures, models, status), `events/redis` status source (`integration` tag), `status` handler and worker, `store/sqlite/status_store_test.go`, `testutil` (temp SQLite helper), `upload/handlers_test.go` (`POST /upload` only), `e2e` (Phase 0).
- `cmd/api/main.go` already has compile-time assertions for every consumer-side interface (design 4.2 `cmd/api` item: done).
- Hash and outbox timings are hard-coded in `hashing.DefaultConfig()` and `outbox.DefaultConfig()`. Nine production call sites read `time.Now()` directly. `status.Handler` already injects `now func() time.Time`.
- Python reads `[go.*]` tables as foreign (`_FOREIGN_TABLES = {"go"}`), so new `[go.*]` keys need no Python change.

## Requirements

### Must Have

**R1. Injectable clock (no behaviour change).**
Add an unexported `now func() time.Time` field, default `func() time.Time { return time.Now().UTC() }`, to `sqlite.Store`, `hashing.Worker`, `hashing.Sweeper`, `outbox.Worker`, `outbox.Sweeper` and `upload.Service`. This copies the `status.Handler` pattern. Replace the nine direct `time.Now()` calls with it. Tests in the same package set the field. Constructors and interfaces do not change.

**R2. Hash and outbox timings in config.**
- New tables `[go.hashing]` and `[go.outbox]` with keys `interval`, `batch_size`, `job_timeout`, `max_retries`, `recovery_interval`, `stale_threshold`. `[go.outbox]` also gets `schema_version`.
- Values in `config.toml` and `deploy/config.compose.toml` equal today's `DefaultConfig()` values, so the dev and compose behaviour does not change.
- All the keys are required, in the existing `Validate` style: durations and counts must be `> 0`, and `job_timeout < stale_threshold` for each table, so a live claim is never recovered.
- `main.go` builds `hashing.Config` and `outbox.Config` from the loaded config. `DefaultConfig()` stays, for tests only.
- Every config file under `deploy/` gets the keys. `deploy/config.e2e.toml` gets short values (see R8).
- The `[ingestion]` comment "independent of the outbox and hash worker MaxRetries in code" is updated to point at the new keys.

**R3. Fault hook `CENTER_FAULT` (test-only).**
- Env var read once at startup. Values:
  - `hash-hang`: a hash worker blocks after `UpdateIntentToHashing` wins and before reading the object.
  - `outbox-hang-after-publish`: an outbox worker blocks after `PublishIngestionEvent` succeeds and before `MarkPublished`.
- The block waits on the **worker's run context** (process lifetime), not the job timeout context. So the claim stays held until the process dies, and the job timeout cannot release it first.
- An unknown value fails startup with a clear error. A set value logs one WARN at startup naming the fault.
- Unset (production, dev, compose) means no hook runs.
- The hook goes in through the worker `Config` (a field set by `main.go`), not through global state, so unit tests can drive it too.

**R4. `internal/store/sqlite` tests (real SQLite via `testutil`, `-race`).**
All of design 4.2 `internal/store/sqlite`:
- Intents: `UpdateIntentToUploaded`, `UpdateIntentToExpired`, `UpdateIntentToHashing` (concurrent claimers, exactly one wins), `GetIntentsForHashing`, `MarkIntentFailed` / `ReleaseIntentClaim` (fenced, retries, `FAILED` at max), `RecoverStaleIntents`.
- `StartIngestion`: new hash; existing hash (no document row, no outbox row, intent still linked); lost claim rolls back everything; **plus two concurrent `StartIngestion` calls for one hash from two intents give one document row and one outbox row, and both intents end linked**.
- `GetDocumentByHash`: found, and `nil, nil` when missing.
- Outbox: `FetchCandidates`, `ClaimOutboxMessage` (single winner), `MarkPublished` (fenced, stale worker gets 0 rows after a re-claim), `ReleaseClaim`, `MarkBlocked`, `RecoverStaleOutbox`.
- Migrations: `up` then `down` for every migration, and the CHECK constraints reject bad statuses.

**R5. Worker and sweeper tests with fakes (`hashing`, `outbox`).**
All of design 4.2 `internal/hashing` and `internal/outbox`:
- `Sum256` vectors.
- `pass` and `process` / `processMessage`, every branch, with no fall-through after a failure.
- Job timeout expiry still releases the claim using the worker context.
- `publishMessage` field mapping.
- Each `Sweeper.Run` calls recovery with `now - StaleThreshold` (exact, via R1), logs and continues on error, and stops on cancel.
- The `DefaultConfig` invariant `JobTimeout < StaleThreshold`.
- `NewWorkerId` / `NewWorkerID`.
- R3 hook: the worker blocks with the claim held until its run context is cancelled, and only then returns.
- Hand-written fakes with call recording and injectable errors, kept in the test package (no mocking library).

**R6. Upload service, handlers and router tests.**
All of design 4.2 `internal/upload` (service with fakes, handlers with `httptest`), including:
- The lazy-expire branch of `ConfirmUpload` and its recursion when the second update races to 0 rows.
- The `GET /upload/{id}` mapping for every intent and document state.
- `Cache-Control: no-store`.
- The router: bare `POST /upload` with no redirect, and `/upload/{id}` prefix stripping.
- Existing `POST /upload` tests stay as they are.

**R7. Small-package tests.**
- `internal/events/redis` `PublishIngestionEvent` (stream name and `MAXLEN` from config, `event_type` plus JSON `payload` round-trip, error wrapping, returns the entry id) under the existing `integration` tag with real Redis, like `status_source_integration_test.go`.
- `NewClient` ping failure returns an error and closes the client.
- `internal/domain` `IntentState` round-trip.
- `internal/storage/minio` `IngestionObjectKey`: sharding `aa/bb/<hash>`, plus a test that asserts the panic on a hash shorter than 4 characters, with a comment that callers pass 64-hex SHA-256 only. No code change.
- `internal/config`: the R2 keys parse, and each new validation rule rejects a bad value.

**R8. Failure-injection e2e (compose, `make e2e-faults`, PR 2; amended 2026-11-06 from `make e2e`).**
New subtests in `services/center/e2e`, driven by new rows in `scripts/e2e.sh`. Stub consumer mode `indexed` unless stated. `deploy/config.e2e.toml` sets short hash and outbox timings, for example `interval=1s`, `job_timeout=3s`, `stale_threshold=10s`, `recovery_interval=1s`, outbox `max_retries=12`. The plan fixes the exact values and explains the budget.

| Subtest | Steps | Pass when |
|---|---|---|
| `redis_outage_short` | Stop `redis`. Upload and confirm. Wait until the outbox row shows `retries >= 1`. Start `redis`. | Poll reaches `INDEXED`. Outbox row `PUBLISHED`, `0 < retries < max_retries`. One ingest stream entry for the hash. |
| `redis_outage_long` | Stop `redis`. Upload and confirm. Wait for `BLOCKED`. Start `redis`. | Outbox row `BLOCKED` with `retries = max_retries`. Document stays `PROCESSING` (B1, documented). No ingest entry for the hash. The center container never restarted. |
| `hash_kill_mid_claim` | Run center with `CENTER_FAULT=hash-hang`. Upload and confirm. Wait for intent `HASHING`. `docker kill` (SIGKILL) center. Start it without the fault. | Poll reaches `INDEXED`. Intent `retries = 1`. One document row and one outbox row for the hash. |
| `outbox_kill_after_publish` | Run center with `CENTER_FAULT=outbox-hang-after-publish`. Upload and confirm. Wait for outbox `CLAIMED` and one ingest entry. `docker kill` center. Start it without the fault. | Outbox row `PUBLISHED` with `retries = 1`. Two ingest entries for the hash (the duplicate). Document `INDEXED` and `retries = 0` (the duplicate is absorbed: the consumer re-emits `INDEXED`, and Go's CAS makes the second status a no-op). |
| `duplicate_upload_concurrent` | Create two intents. PUT identical bytes to both. Confirm both concurrently. | One document row, one outbox row, both intents `HASHED` with the same hash, both polls reach `INDEXED`. |

- The e2e keeps reading SQLite read-only from the shared named volume. It inspects the ingest stream with a read-only Redis client (`XRANGE`), never `XREADGROUP`.
- The center restart with or without `CENTER_FAULT` is done by `scripts/e2e.sh` (no Docker socket in containers, as in Phase 0).
- All existing Phase 0 scenarios still pass unchanged.

**R9. Python `migration/` tests.**
> Correction (2026-11-03, during `/spartan:plan`): these tests already exist. `tests/test_qdrant_migration.py` covers the collection dim, the size mismatch, the non-positive dim, the hash index and its type, and `main` ordering. `tests/test_sqlite_manager.py` covers the SQLite table, its re-run and the old-schema refusal. `tests/test_foundation_hardening.py` covers distance and `main` exit codes. R9 becomes an audit: map each bullet below to its test and add a test only where a bullet has none.

- `sqlite_create_table_v1`: creates the table and is idempotent on a re-run.
- `qdrant_collection_v1`: creates the collection with `embedding_dim` and cosine distance, a re-run is a no-op, and an existing collection with a different dim fails clearly. Check what the code does today; if it silently passes, that is a found bug (fix it).
- `qdrant_payload_index_v2`: creates the `hash` payload index and is idempotent.
- `main`: runs in order.
- The Qdrant tests run against the real Qdrant container under the existing integration marker style, like `test_qdrant_index.py`. The SQLite tests run in plain pytest.

### Nice to Have

- **N1.** A `make test-integration` target that runs the Go `integration` tag and the Python integration marker, given running containers.
- **N2.** `go test -cover` numbers recorded in the plan build notes for `store/sqlite`, `hashing`, `outbox` and `upload` (information only, no threshold).

### Out of Scope

- Stream-trimming e2e (design 4.4 item 5). It only shows a document stuck in `PROCESSING` until the B2 reconciliation sweep exists.
- CI and lint (B5). Tests run locally through `make test` and `make e2e`.
- Python unit tests beyond `migration/`. The core helpers (`logging_setup`, `minio_client`, `qdrant_manager`) stay untested.
- `IngestionObjectKey` validation or a signature change (D4).
- New features or backlog items: B1 replay, B2 reconciliation, B3 cleanup, B11 heartbeat, Phase 3 proxy.
- Any change to the contracts (PRD section 4) or the locked decisions (section 2).

## Decisions Taken in This Spec

| # | Decision | Why |
|---|---|---|
| D1 | ~~Regression safety and proven failure modes are equal must-haves.~~ Superseded by D8. | Owner, Q1; changed in think 2026-11-06. |
| D2 | Bugs found by new tests are fixed in Phase 2, one commit each, with the test that found it. | Owner, Q3 (left unticked). |
| D3 | Injectable `now` field on stores, workers, sweepers and the service (status handler pattern). | Owner, Q4a. Exact cutoff and expiry asserts, no sleeps. |
| D4 | `IngestionObjectKey` is unchanged; a test documents the panic contract. | Owner, Q4b. Callers only pass Go-computed SHA-256. |
| D5 | Hash and outbox timings move to required `[go.hashing]` / `[go.outbox]` config keys; the failure scenarios join the existing compose e2e. | Owner, Q4c. |
| D6 | Deterministic kills use the `CENTER_FAULT` env hook, which blocks on the run context. | Owner, Q5. Copies the `RAG_STUB_MODE` pattern. |
| D7 | Python backfill covers `migration/` only. | Owner. It is the only untested Python code that changes stored state. |

## Think Session Amendments (2026-11-06)

| # | Decision | Why |
|---|---|---|
| D8 | **Regression safety is the only must-have.** Delivered as PR 1. The failure e2e and its seams (R2, R3, R8) plus the R7 producer integration test are should-have, delivered as PR 2 after PR 1 merges. | Owner. Phase 3 does not touch hashing or outbox recovery timing, or the producer (regret test). |
| D9 | Coding agents are a second user. | Owner. |
| D10 | **Outcome fakes.** Fakes keep in-memory row state, and tests assert the end state. Call order is asserted only where order is the contract (publish before `MarkPublished`, no write after a lost claim). | Pre-mortem: tests that pin call order break on refactors and get "fixed" by agents. |
| D11 | **Invariant messages.** Every guard or claim test's failure message names the rule that broke. | So an agent fixes the code, not the test. |
| D12 | **Clock scan test (R10, PR 1).** `internal/archtest` parses all non-test Go under `cmd/` and `internal/`. It fails on any `time.Now`/`Since`/`Until` that is not the value of a `now` field or key; both `now: time.Now` and `now: func() time.Time {...}` are allowed. It proves itself red on a fixture first. | Owner chose a static check over review. |
| D13 | **`make e2e-faults`** is a separate target (`scripts/e2e.sh --faults`). `make e2e` keeps exactly the Phase 0 set. Each fault scenario restores Redis up and center fault-free, pass or fail. | Owner. A fault-timing flake must never turn the stable e2e red. |
| D14 | The task 12 mutation check is a must-have, not a review nicety. | `SetMaxOpenConns(1)` serializes the "concurrent" tests in SQLite, so only the mutation check proves the guards. |

**R10. Clock scan test (PR 1).** See D12. It runs in `make test`.

**PR split:**

| PR 1 (must) | PR 2 (should) |
|---|---|
| R1, R4, R5, R6, R7 (except the producer test), R10, D2 fixes, R9 audit, N2 | R2, R3, R7 producer integration test, R8 (`make e2e-faults`), N1 |

**Agent defaults (owner may veto):**
- **A1.** The fault hook is a `Config` field, not a package-level variable. Unknown values fail startup.
- **A2.** Kills use `docker kill` (SIGKILL), because SIGTERM would let the worker release its claim on the way out.
- **A3.** The `redis_outage_long` subtest asserts that the center container never restarted (`RestartCount` unchanged). If the center exits while Redis is down, that is a D2 bug.
- **A4.** Fakes are hand-written, per package, in `_test.go` files. No `testify/mock`, no `gomock`.
- **A5.** `outbox_kill_after_publish` asserts exactly two ingest entries via `XRANGE`. Stream `MAXLEN` in the e2e config is large enough that nothing is trimmed.

## Data Model

No schema change. No migration. The tests read existing tables (`upload_intent`, `document_store`, `outbox`) and the existing CHECK constraints.

## Config Changes

```toml
[go.hashing]
interval="2s"
batch_size=20
job_timeout="2m"
max_retries=3
recovery_interval="30s"
# Must exceed job_timeout, so a live claim is never recovered
stale_threshold="5m"

[go.outbox]
interval="5s"
batch_size=100
job_timeout="30s"
max_retries=3
recovery_interval="1m"
# Must exceed job_timeout, so a live claim is never recovered
stale_threshold="30m"
schema_version=1
```

These are today's `DefaultConfig()` values. They go in `config.toml` and every `deploy/*.toml`. `deploy/config.e2e.toml` overrides them with short values (R8).

## API Changes

None. The HTTP routes, the events and gRPC are unchanged. The only new runtime input is the `CENTER_FAULT` env var (R3), which is unset outside the e2e.

## UI Changes

None.

## Edge Cases

1. **Job timeout releases the claim before the kill.** If the R3 hook waited on the job context, `job_timeout` would expire and the worker would release the claim normally, so the kill would test nothing. The hook waits on the run context (R3), and the subtest checks that the claim is still held just before the kill.
2. **SIGTERM instead of SIGKILL.** A graceful stop lets the worker release its claim. The kill must be SIGKILL (A2).
3. **The Redis outage is longer than the retry budget.** With no backoff, the tolerance is about `max_retries × interval`. The short-outage subtest restarts Redis right after the first failed publish (`retries >= 1`), and the long-outage subtest proves the `BLOCKED` path.
4. **Other components while Redis is down.** The Go status consumer and the Python consumer also lose Redis. The Python container may restart under `restart: unless-stopped`. That is fine for the outage subtests, which then wait for the Python consumer to come back. The Go center must keep running (A3).
5. **A concurrent duplicate upload races two hash workers.** Two `StartIngestion` calls for one hash, serialized by the single SQLite writer: the second must see the existing row and not hit a PK error. This is covered in unit tests (R4) and in the e2e (R8). A PK error is a D2 bug.
6. **A duplicate ingest event after the outbox kill.** The e2e stub consumer is stateless and re-emits `INDEXED` with the same `attempts` (the real consumer dedupes on `hash` and re-emits too). Go's CAS on `(hash, retries)` plus the `PROCESSING` guard makes it a no-op. Document `retries` stays 0.
7. **A stale fenced write after a re-claim.** A worker whose claim was recovered and re-claimed calls `MarkPublished` / `ReleaseClaim` / `MarkIntentFailed`. It must get 0 rows and change nothing (R4).
8. **A clock injected in one place only.** If a store method still calls `time.Now()` while the worker uses the injected clock, the cutoff tests get flaky. R1 removes every direct call; a grep in the plan's acceptance step checks for none left outside the defaults.
9. **An e2e override missing the new keys.** The keys are required (R2), so a stale `deploy/*.toml` fails center startup clearly instead of using zero timings.
10. **The fault env var leaks into a later scenario.** `scripts/e2e.sh` re-creates the center container without `CENTER_FAULT` after each fault subtest, and the next subtest checks the startup log has no fault WARN.

## Testing Criteria

**Happy path**
- `make test` (Go `-race` plus pytest) passes, with every R4 to R7 and R9 test present.
- `make e2e` passes all Phase 0 scenarios, unchanged. `make e2e-faults` (PR 2) passes the five R8 subtests.
- `make test` passes with Docker stopped (PR 1).
- Dev `docker compose up` with the updated `config.toml` behaves exactly as before (timings unchanged).

**Edge cases**
- Concurrency tests (`UpdateIntentToHashing`, `ClaimOutboxMessage`, concurrent `StartIngestion`) run 50 iterations under `-race` without a flake.
- Each new `Validate` rule has a failing-config test (missing key, zero value, `job_timeout >= stale_threshold`).
- An unknown `CENTER_FAULT` value fails startup with a message naming the value.
- `redis_outage_long` shows `BLOCKED` and an unchanged `RestartCount` for center.
- `outbox_kill_after_publish` shows two ingest entries and document `retries = 0`.
- Every D2 bug fix lands with the test that failed before the fix.
- **Mutation check** (as in earlier phases): for each R4 claim or fence query, temporarily drop the `claimed_by` / status guard and confirm a test fails. Record the result in the plan build notes; the guard change itself is not committed.

## Dependencies

- Docker plus the compose stack from Phase 0 (MinIO, Redis `7.4`, Qdrant). Ollama and `GROQ_API_KEY` are **not** needed: the e2e uses the stub consumer.
- `internal/testutil.NewSQLite` (Phase 0) for the store tests.
- The `integration` build tag and a running Redis for R7. A running Qdrant for the R9 Qdrant tests.
- `scripts/e2e.sh` and `docker-compose.e2e.yml` (Phase 0), extended for the fault and restart steps.
- No new Go or Python libraries expected. If miniredis turns out to be needed, that is a plan-level decision for the owner.
