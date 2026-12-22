# Plan: Phase 3 UI backend (failure reason, document list, browser readiness)

**Spec**: .planning/specs/failure-reason.md, .planning/specs/document-list.md, .planning/specs/browser-readiness.md
**Epic**: phase-3-query-and-ui (features 2, 3 and 5)
**Created**: 2026-11-16
**Status**: approved (Gate 3.5 plan review: 2 rounds, ACCEPT, 2026-11-16)

Stack: Go center service (`services/center`, `go test -race`), the compose e2e (`scripts/e2e.sh`, `services/center/e2e`, `e2e` tag), and a small Python config change (`services/rag-service`, `uv run pytest`). No Kotlin or Next.js. Layering follows the existing Go shape: handler, then a consumer-side interface, then `store/sqlite` or a `storage/minio` adapter (same as `internal/ask`).

**Workspace and delivery:**
- One PR, `feature/phase-3-ui-backend`, worktree `.worktrees/phase-3-ui-backend` from `origin/main` (`55797cb`). Symlink `.planning` into it; never `git add` it.
- Order: feature 2 (phase 1), then config for all three features in one owner-approved step (phase 2), then feature 3 (phase 3), then feature 5 (phase 4), then proof (phase 5). Feature 3 needs feature 2's column; feature 5 is independent but shares the config step and the router.

**Conventions (from Phases 2 and 3):**
- Tests first for every logic task (red, then green), outcome fakes, and failure messages that name the invariant, e.g. `retried failure wrote failure_reason: only a terminal FAILED may set it`.
- `config.toml`, `deploy/*.toml` and `docker-compose.yml` hold credentials: the owner approves each edit (tasks 7 and 15). Show hunks only; never print credentials.
- Acceptance runs `make test` (Go plus `uv run pytest`), not only the Go suites (Phase 3 ask lesson).

---

## Architecture

### Components

| Component | Type | Purpose | Spec |
|---|---|---|---|
| Migration `0004` | Schema | `document_store.failure_reason TEXT` | F2 R1 |
| `domain.Document.FailureReason`, `domain.ReasonUploadFailed` | Domain | Stored reason; Go-only `UPLOAD_FAILED` | F2 R4, R6 |
| `sqlite.Store.ApplyFailed(..., reason, ...)` | Repository method | Writes the reason on the terminal branch only | F2 R2, D2 |
| `status.Handler` | Consumer | Passes `ev.Reason` through | F2 R3 |
| `upload.Service.GetUploadStatus`, `UploadStatusResponse` | Service + handler | Returns `failure_reason` per F2 R5 | F2 R5, D3 |
| `domain.DocumentEntry`, `sqlite.Store.ListDocuments` | Domain + repository | One query: merged hashed entries plus pending intents, capped | F3 R2-R4, A5 |
| `documents.Handlers` + `Lister` | Handler + consumer-side interface | `GET /documents` JSON, `no-store`, 500 on store error | F3 R1, R6 |
| `config.MinioConfig.PublicURL`, `GoConfig.Documents`, `GoConfig.UI` | Config | New keys plus startup validation | F3 R5, F5 R1 |
| `minio.Client` presign client | Adapter | Second minio-go client from `public_url` with fixed `Region`, used only by `PresignedUploadURL` | F5 R3, A2 |
| `webui.Handler` | Handler | Static files from `static_dir`: index `no-cache`, no listings, 405 for non-GET/HEAD | F5 R5, A5-A7 |
| Python `Config` | Config reader | Models `[minio].public_url` | F5 R6, A8 |

### New files

| File | Location | Purpose |
|---|---|---|
| `0004_add_document_failure_reason.up.sql` / `.down.sql` | `services/center/migrations/` | Add and drop the column |
| `documents_store.go`, `documents_store_test.go` | `services/center/internal/store/sqlite/` | `ListDocuments` and its tests |
| `handlers.go`, `handlers_test.go`, `fakes_test.go` | `services/center/internal/documents/` | `GET /documents` |
| `minio_test.go` | `services/center/internal/storage/minio/` | Presign host test, no network |
| `handler.go`, `handler_test.go` | `services/center/internal/webui/` | Static file handler |
| `routes_test.go` | `services/center/internal/httpapi/` | Route overlap and method checks |
| `documents_test.go` | `services/center/e2e/` | `documents_list` e2e subtest |
| `phase3-browser.md` | `services/center/docs/` | Manual compose runbook (PUT from host, preflight, `GET /`) |

### Files to change

| File | What changes | Why |
|---|---|---|
| `internal/domain/document.go` | `FailureReason *string`, `ReasonUploadFailed`, `DocumentEntry` | F2 R4, R6; F3 |
| `internal/store/sqlite/document_store.go` | `GetDocumentByHash` selects `failure_reason` | F2 R4 |
| `internal/store/sqlite/status_store.go` (+ test) | `reason` parameter, terminal branch sets it | F2 R2 |
| `internal/store/sqlite/migrations_test.go` | `0004` up and down with rows | F2 testing |
| `internal/status/handler.go` (+ test) | Interface and call pass the reason | F2 R3 |
| `internal/upload/service.go`, `handlers.go` (+ tests) | Return and serialize `failure_reason` | F2 R5 |
| `internal/config/config.go` (+ test) | `public_url`, `[go.documents]`, `[go.ui]` and validation | F3 R5, F5 R1 |
| `config.toml`, `deploy/config.{e2e,faults,faults-blackhole,compose}.toml` | New keys (owner approval) | F3 A9, F5 A3, A4 |
| `services/rag-service/src/rag/core/config_reader.py` (+ test) | Model `public_url` | F5 A8 |
| `internal/storage/minio/minio.go` | Presign client | F5 R3 |
| `internal/httpapi/routes.go`, `cmd/api/main.go`, `internal/upload/handlers_test.go` | `NewRouter(Deps)`; mount `/documents` and the static handler; update the test caller | F3 R1, F5 R5 |
| `docker-compose.yml` | `MINIO_API_CORS_ALLOW_ORIGIN` on `minio` (owner approval) | F5 D2 |
| `e2e/helpers_test.go`, `e2e/e2e_test.go`, `scripts/e2e.sh` | Reason assertions; new `documents_list` scenario | F2 and F3 e2e |

### Deviation from the spec (accepted by the owner, 2026-11-16)

1. **Static mount pattern (F5 A5, edge case 6).** `GET /` cannot be registered next to `/upload/`: Go 1.22+ `ServeMux` panics when two patterns overlap and neither is more specific (`GET /` is narrower by method, `/upload/` by path). The plan mounts the static handler at `/` (no method) and returns 405 inside it for anything other than GET and HEAD. Consequence: `GET /ask` and `GET /upload` now return 404 from the static handler instead of the mux's 405. `POST /ask`, `/upload/...` and `GET /documents` are unaffected. When `static_dir` is empty nothing is mounted and today's behaviour is unchanged.
2. **Commit sizes over 3 files.** Task 3 (4 files), task 4 (4 files) and task 7 (7 files) are single commits because a signature or required-key change does not compile or load when split. Gate review round 1 added task 10 (4 files, same reason: the second `NewRouter` caller).

Spec amendments from the gate review (2026-11-16): `browser-readiness.md` A1 (exact `public_url` rules), A4 (`static_dir` optional), A5 and edge case 6 (deviation 1), A6 (dotfiles); recorded in the spec.

---

## Tasks

### Phase 0: workspace

| # | Task | Files |
|---|---|---|
| 0 | Fetch; worktree `.worktrees/phase-3-ui-backend` on new branch `feature/phase-3-ui-backend` from `origin/main` (`55797cb`); symlink `.planning`; `make test` baseline green. No commit. | none |

### Phase 1: failure reason (F2)

| # | Task | Files |
|---|---|---|
| 1 | Migration `0004` up and down. Test: up then down on a DB with rows keeps the data; `failure_reason` is `NULL` for existing rows. The existing `TestMigrationsGoDownAndUpAgain` (`migrations_test.go:41`) must still pass (it runs the new `DROP COLUMN`; modernc v1.18.1 bundles SQLite ≥ 3.35). `ADD COLUMN` has no `IF NOT EXISTS` form, so `0004` up is not idempotent: fine under golang-migrate's version table. | `migrations/0004_...up.sql`, `.down.sql`, `internal/store/sqlite/migrations_test.go` |
| 2 | `Document.FailureReason`, `ReasonUploadFailed`; `GetDocumentByHash` reads the column. Test: set and `NULL` cases round-trip. | `internal/domain/document.go`, `internal/store/sqlite/document_store.go`, `internal/store/sqlite/store_test.go` |
| 3 | `ApplyFailed` gains `reason`; terminal branch sets it; status handler passes `string(ev.Reason)`. Tests first: terminal non-retryable stores it; exhausted retryable stores the final event's reason; retry branch leaves `NULL` and still inserts outbox; stale CAS writes nothing and keeps an existing reason; handler fake records the argument. Existing concurrency tests updated for the new parameter. | `internal/store/sqlite/status_store.go`, `status_store_test.go`, `internal/status/handler.go`, `handler_test.go` |
| 4 | Upload poll returns the reason: `GetUploadStatus` returns status and reason (document `FAILED` gives the stored value, intent `FAILED` gives `UPLOAD_FAILED`, everything else empty); `UploadStatusResponse.FailureReason` with `omitempty`. Tests check the **raw JSON**: present for both `FAILED` kinds, absent for `NULL`, `PROCESSING`, `INDEXED`, `EXPIRED`, `WAITING`; a second upload linked to a `FAILED` hash returns the same reason (F2 edge 8). | `internal/upload/service.go`, `service_test.go`, `handlers.go`, `handlers_status_test.go` |
| 5 | e2e: a `pollUpload` helper returning status and reason; `failed_permanent` expects `CORRUPT_FILE`, `failed_retryable` `INTERNAL`, `slow` `JOB_TIMEOUT` (retryable, exhausted, so stored), `crash` and `hang` `POISON_MESSAGE` (one assertion in the shared `assertPoisonedAfterRestarts`), `indexed` no field. | `e2e/helpers_test.go`, `e2e/e2e_test.go` |

### Phase 2: config for features 3 and 5 (owner approval)

| # | Task | Files |
|---|---|---|
| 6 | Python: model `[minio].public_url`; test it is not in `unknown_keys`. | `services/rag-service/src/rag/core/config_reader.py`, `services/rag-service/tests/test_config_reader.py` |
| 7 | Go config: `MinioConfig.PublicURL` (F5 A1: scheme `http` or `https`, non-empty host, optional port; path empty or `/`; no query, fragment or userinfo), `[go.documents].max_entries` (required, > 0), `[go.ui].static_dir` (optional; absent or `""` = no UI; otherwise an existing directory with `index.html`). Tests first for each valid and invalid case. `config_test.go:158` and `:395` load the real `config.toml` and deploy configs with an unknown-keys check, so the toml edits go in the same commit (owner approves the hunks; the `[minio]` access and secret lines are redacted in what is shown): `public_url` per F5 A3, `max_entries=500`, `static_dir=""` in all five files. | `internal/config/config.go`, `config_test.go`, `config.toml`, `deploy/config.{e2e,faults,faults-blackhole,compose}.toml` |

### Phase 3: document list (F3; depends on phases 1 and 2)

| # | Task | Files |
|---|---|---|
| 8 | `DocumentEntry` and `ListDocuments(ctx, limit) ([]DocumentEntry, truncated bool, error)`. **One statement** (one snapshot, F3 edge 10): a CTE `entries` = hashed part (oldest intent per hash picked with `ROW_NUMBER() OVER (PARTITION BY hash ORDER BY created_at, uuid)`, not `MIN(created_at)`, whose expression loses the declared type modernc needs to scan `time.Time`) `UNION ALL` pending `UPLOADED`/`HASHING` as `PROCESSING` and intent `FAILED` as `UPLOAD_FAILED`, ordered by result aliases `created_at DESC, id DESC`, `LIMIT limit+1`; then join `entries` back to `upload_intent` for one row per linked upload id (hashed entries by `hash`, pending entries by `uuid`, since they have no hash), with the outer `ORDER BY entries.created_at DESC, entries.id DESC, upload_intent.created_at, upload_intent.uuid` so the entry order survives the join, and assemble `upload_ids` in Go. A test asserts a pending entry's `upload_ids` is exactly `[id]`. No `group_concat(... ORDER BY)` (needs SQLite 3.44; modernc v1.18.1 bundles about 3.39). The `uuid` tie-break is used in all three places. Tests first: every F3 store criterion (merge, pending states, hidden `WAITING`/`EXPIRED`, reasons, order with equal `created_at`, cap at `n-1`/`n`/`n+1` with a mix of hashed and pending rows, empty non-nil), and a test that scans `created_at` back as `time.Time`. | `internal/domain/document.go`, `internal/store/sqlite/documents_store.go`, `documents_store_test.go` |
| 9 | `documents.Handlers` with a consumer-side `Lister`. Tests (`httptest`, fake): raw JSON shape, `documents: []` when empty, no `hash` key anywhere, `failure_reason` only on `FAILED`, `Cache-Control: no-store`, `truncated: true` passed through from the store, store error gives 500 plus an ERROR log. | `internal/documents/handlers.go`, `handlers_test.go`, `fakes_test.go` |
| 10 | `NewRouter` takes a `Deps` struct (upload service, ask handler, documents handler, logger, allowed extensions, and later the static handler), so task 14 adds a field without breaking callers. Mount `GET /documents`; wire `max_entries` in `main.go`; update the second caller `internal/upload/handlers_test.go:55`. Router test (static not mounted): `GET /documents` 200, `POST /documents` 405, existing routes unchanged. 4 files (deviation 2). | `internal/httpapi/routes.go`, `routes_test.go`, `cmd/api/main.go`, `internal/upload/handlers_test.go` |
| 11 | e2e: an `assertListed(t, id, status, reason)` helper (finds the entry whose `upload_ids` contains `id`; checks status, `failure_reason`, and no `hash` key in the raw body). New `documents_list` subtest (mode `indexed`): upload, reach `INDEXED`, upload the same content again; one entry, `upload_ids` holds both ids once the duplicate is hashed. Register it in `TestPhase0` and add `"indexed documents_list"` to `scripts/e2e.sh`. Call `assertListed` at the end of `testFailedPermanent` (`CORRUPT_FILE`) and `testFailedRetryable` (`INTERNAL`): stub mode is fixed per scenario, so each is checked in its own run. | `e2e/documents_test.go`, `e2e/e2e_test.go`, `scripts/e2e.sh` |

### Phase 4: browser readiness (F5; depends on phase 2)

| # | Task | Files |
|---|---|---|
| 12 | Presign client: `minio.New` builds a second client from `public_url` (scheme sets `Secure`) with `Region` = `us-east-1` (named constant); `PresignedUploadURL` uses it. Tests first: `url=minio:9000`, `public_url=http://localhost:9000` gives an `upload_url` with host `localhost:9000`; with `public_url=http://10.255.255.1:9` presigning returns in under 1s without error (no dial). | `internal/storage/minio/minio.go`, `minio_test.go` |
| 13 | `webui.Handler(dir)`: `http.FileServer` over a filesystem wrapper that 404s directories without `index.html` (A6) and any path segment starting with `.` (dotfiles); `index.html` gets `Cache-Control: no-cache` (A7); non-GET/HEAD gives 405 with `Allow: GET, HEAD` (deviation 1). Symlinks inside `static_dir` are followed (`http.Dir` behaviour; the directory is our own build output). Tests (`t.TempDir`, a secret file placed beside the directory): index, asset, missing file, directory, dotfile 404, POST 405 with `Allow`; traversal (`/../x`, `/%2e%2e/x`, `/..%2fx`) through the full mux never returns the secret file's bytes (the mux may answer with a 301 to a cleaned path; assert the `Location` stays inside the site). | `internal/webui/handler.go`, `handler_test.go` |
| 14 | `Deps.Static` field; mount the static handler at `/` only when it is set (from `static_dir`). Router tests with it mounted: `GET /documents` 200, `POST /documents` 405 (now from the static handler), `POST /ask` reaches its handler, `/upload/{id}` unaffected, `GET /` serves index, no registration panic. | `internal/httpapi/routes.go`, `routes_test.go`, `cmd/api/main.go` |
| 15 | Compose: `MINIO_API_CORS_ALLOW_ORIGIN=http://localhost:8080` on `minio` (owner approves the hunk; credential lines redacted in what is shown). Verify the variable name against the pinned release with the preflight check in task 16. | `docker-compose.yml` |
| 16 | Runbook `phase3-browser.md`, then run it live against `docker compose up`: PUT from the host with a fresh `upload_url`, confirm, poll to `INDEXED`; preflight from `http://localhost:8080` allowed and from `http://evil.example` not; `GET /` with a temporary `static_dir` override (not committed); `GET /documents` shows the upload. Record the results in Build notes. | `services/center/docs/phase3-browser.md` |

### Phase 5: proof and delivery

| # | Task | Files |
|---|---|---|
| 17 | `make test`, `make e2e` (now 12 subtests), `make e2e-faults` (5/5); fix anything found. Record the results in Build notes. | none, or fixes |
| 18 | Review rounds (Opus reviewer per the earlier phases) until PASS; fix findings in separate commits. | fixes |
| 19 | PRD follow-ups, owner approves the text first: 4.6 `UPLOAD_FAILED`, `upload_ids`, `truncated`; 4.5 `[go.documents]`, `[go.ui]`. | `docs/rag-poc-prd.md` |
| 20 | Push `feature/phase-3-ui-backend`; the owner chooses PR or local merge. | none |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---|---|---|
| A | 1-5 and 6 | Python config is independent of the Go failure-reason work |
| B | 12, 13 | Separate packages; both need only task 7 |
| C | 9 and 12-13 | Handler with a fake needs no store |

| Sequential | Depends on | Why |
|---|---|---|
| 2 | 1 | Column must exist |
| 3, 4 | 2 | Use `FailureReason` and `ReasonUploadFailed` |
| 5 | 3, 4 | e2e checks the full path |
| 8 | 2, 7 | Reads `failure_reason`; cap from config |
| 10 | 8, 9 | Wires both |
| 11 | 10 | Needs the route |
| 12-14 | 7 | Config keys |
| 14 | 10, 13 | Shares `routes.go` and its test |
| 16 | 12, 14, 15 | Needs the whole browser path |
| 17-20 | everything | Proof and delivery |

The build runs single-threaded in task order; the parallel table only marks what could be reordered.

---

## Testing plan (traced to spec)

| Layer | Tests | Spec |
|---|---|---|
| Data | `0004` up and down; `GetDocumentByHash` reason round-trip; `ApplyFailed` terminal, exhausted, retry, stale-CAS cases; `ListDocuments` merge, pending, hidden, reasons, order, cap, empty | F2 testing; F2 edges 1-4, 9; F3 store criteria; F3 edges 1-6, 8-11 |
| Business logic | Status handler passes the reason; `GetUploadStatus` for every intent and document state; config validation for the three new keys | F2 R3, R5, edges 5-7; F3 R5; F5 A1, A4, edges 4-5 |
| HTTP | Poll raw JSON; `GET /documents` raw JSON, headers, 500 path; static handler index, assets, 404s, traversal, 405; router overlap with and without static | F2 D3; F3 handler criteria; F5 edges 6-8 |
| Adapter | Presign host from `public_url`, no network on presign | F5 R3, edges 2-3 |
| Python | `public_url` not in `unknown_keys` | F5 A8 |
| e2e | Reasons in `failed_permanent`, `failed_retryable`, `crash`, `indexed`; `documents_list` merge; in-network PUT through `minio:9000` (existing upload scenarios) | F2 e2e; F3 e2e; F5 edge 1 |
| Manual (live compose) | Host PUT, preflight allow and deny, `GET /`, `GET /documents` | F5 acceptance; edges 9-10 |
| Regression | `make test`, `make e2e`, `make e2e-faults` | All three specs |

## Risks

- **`MINIO_API_CORS_ALLOW_ORIGIN` on the pinned MinIO release.** If the name or behaviour differs, the preflight check in task 16 fails; fall back to checking the release notes, and ask the owner before any MinIO version change.
- **minio-go `Region` and location lookup.** The no-dial test in task 12 proves presigning stays local; if minio-go still dials, stop and report.
- **Mux overlap.** Deviation 1. Task 14's test registers the full route set to catch a panic.
- **`ListDocuments` SQL in SQLite.** Handled in task 8 (window function, join-back rows assembled in Go, `uuid` tie-break). If modernc still loses the `created_at` declared type through the CTE, scan into a string and parse with the driver's layout; the scan test catches it.
- **Docker Hub timeouts** on `golang:1.26` metadata: retry `make e2e` (known gotcha).

## Build notes

Built 2026-11-18 in `.worktrees/phase-3-ui-backend` (branch `feature/phase-3-ui-backend` from `55797cb`), tasks 0-16, one commit per task (tasks 1-3 split as planned).

- **Task 0:** baseline `make test` green (pytest 737).
- **Task 4:** `GetUploadStatus` now returns `(intent, status, reason, err)`; a fourth return kept the existing call sites mechanical.
- **Task 7:** the owner approved the toml hunks (`public_url` per A3, `max_entries=500`, `static_dir=""`). `TestDeployConfigsLoad` now asserts each file's `public_url`.
- **Task 8:** the pending part also lists `HASHED` without a hash as `PROCESSING`, matching the poll's defensive branch (unreachable today). Mutations caught: `LIMIT` off by one, `ROW_NUMBER` order flipped, `HASHED` dropped, join order removed. `created_at` scans as `time.Time` through the CTE (the window function keeps the declared type).
- **Task 12:** red first: the old presign already dialled `minio:9000` for the bucket location; with `Region` set, presigning makes no call (unroutable `public_url`, under 1 s).
- **Task 13:** mutations caught: dotfile check, directory index check, `no-cache`, the 405 guard. `GET /index.html` gives FileServer's 301 to `./`.
- **Task 15:** the owner approved the compose hunk.
- **Task 16:** runbook `services/center/docs/phase3-browser.md`, 5/5 PASS live (compose project `ragpoc-p3browser`, real ingest). MinIO `RELEASE.2025-09-07T16-13-09Z` honours `MINIO_API_CORS_ALLOW_ORIGIN`. Leftover: gitignored `qdrant_data/` and `ingestion_docs/` in the worktree (the owner denied the bundled `rm`).
- **Task 17:** `make test` green (Go all ok, pytest 738); `make e2e` 12/12; `make e2e-faults` 5/5.
- **Task 18:** review took 3 rounds (Opus `phase-reviewer`). Round 1 PASS with one MEDIUM: an invalid `public_url` echoed its userinfo, i.e. the MinIO keys. Fixed in `00a243c` with LOWs 2, 3, 4 and 6; LOW 5 (rename `documents_store.go`) was skipped because the plan names the file. Round 2 NEEDS CHANGES: `url.Redacted()` keeps the username, which for MinIO is the access key. Fixed in `5cb1aa9`: a URL with userinfo is never printed. Round 3 PASS. Each fix's new test fails on the code before it.
- **Task 19:** the owner approved the PRD text; committed as `3f2353c`.
