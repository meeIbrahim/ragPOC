# Spec: failure-reason

**Created**: 2026-11-16
**Status**: done (merge a6e1f68)
**Author**: Muhammad Ibrahim
**Epic**: phase-3-query-and-ui (feature 2)
**Size**: S

---

## Problem

When ingest fails, the user sees only `FAILED`. Python sends a precise reason in the status event (`UNSUPPORTED_TYPE`, `EMPTY_TEXT`, `CORRUPT_FILE`, `JOB_TIMEOUT`, `POISON_MESSAGE`, ...), but Go only logs it (`internal/status/handler.go`) and `document_store` has no column for it. Without the reason, the UI (feature 7) can't say what went wrong or whether another file would work.

## Goal

`GET /upload/{id}` returns `"failure_reason": "<CODE>"` whenever `status` is `FAILED`, for both document failures (the code Python sent) and upload failures in hashing (`UPLOAD_FAILED`). `make e2e` proves it for the stub's failure modes. Feature 3 (`GET /documents`) reuses the stored column and the same field.

## User Stories

- As a demo presenter, I upload a scanned PDF and see "No text could be extracted", so I know to try another file instead of waiting.
- As a demo presenter, when a document fails after its retries ran out, I can tell a temporary dependency problem (`DEPENDENCY_UNAVAILABLE`, `JOB_TIMEOUT`) from a bad file (`CORRUPT_FILE`, `UNSUPPORTED_TYPE`).

---

## Decisions (spec session 2026-11-16)

| # | Decision | Choice |
|---|---|---|
| D1 | Upload failed in hashing (intent `FAILED`, no document row) | Return a Go-only reason `UPLOAD_FAILED`, derived in code from the intent state. No new `upload_intent` column; the hash worker is unchanged. |
| D2 | When `ApplyFailed` writes the reason | Only in the branch that moves the document to `FAILED` (not retryable, or attempts exhausted). A `PROCESSING` or `INDEXED` document always has `NULL`. `FAILED` is terminal, so the value is never cleared. |
| D3 | JSON shape | `failure_reason` holds the code string, `omitempty`, present only when `status` is `FAILED` (same style as `uploaded_at`). The UI maps codes to readable text. No Go-side message. |

Agent defaults (owner may veto):

| # | Default | Reason |
|---|---|---|
| A1 | No `CHECK` constraint on `failure_reason` | Go already rejects unknown reasons at decode (`events.knownReasons`). A `CHECK` in SQLite would need a table rebuild for every new reason. |
| A2 | `ApplyFailed` gains a `reason string` parameter; the status handler passes `string(ev.Reason)` | Keeps `store/sqlite` free of the `events` package (PRD 6.1 import rule). |
| A3 | `UPLOAD_FAILED` is a constant in `domain` | The upload service and feature 3 both need it. |
| A4 | A `FAILED` document with a `NULL` reason (rows from before migration `0004`) omits the field | No backfill: dev data only, and the UI already needs a generic fallback for unknown codes. |

---

## Requirements

### Must Have

1. Migration `0004_add_document_failure_reason`: up `ALTER TABLE document_store ADD COLUMN failure_reason TEXT;`, down drops the column. Applied by `make go_migrate` and the existing test DB helper.
2. `ApplyFailed(ctx, hash, attempts, retryable, reason, maxAttempts, now)`: the terminal branch sets `failure_reason = ?` in the same `UPDATE` as `status = 'FAILED'`. The retry branch is unchanged (does not touch the column). CAS guards are unchanged.
3. `internal/status` handler passes the event reason through. Interface in `handler.go` and fakes updated.
4. `domain.Document` gains `FailureReason *string`; `GetDocumentByHash` reads it.
5. `UploadStatusResponse` gains `FailureReason string \`json:"failure_reason,omitempty"\``. `Service.GetUploadStatus` returns it:
   - linked document `FAILED`: the stored reason (empty if `NULL`, so omitted, per A4);
   - intent `FAILED`: `domain.ReasonUploadFailed` (`"UPLOAD_FAILED"`);
   - every other status: empty.
6. `domain.ReasonUploadFailed = "UPLOAD_FAILED"`.
7. Unit tests and e2e assertions listed under Testing Criteria.

### Nice to Have

- None. Keep it S.

### Out of Scope

- Storing `detail`. It stays log-only (PRD 4.2).
- A reason for retried, non-terminal failures (D2), and per-attempt failure history.
- A precise upload-level reason (object missing vs storage down). That would need a column on `upload_intent` (rejected in D1).
- Readable messages in Go (D3). The UI owns the wording (feature 7).
- `GET /documents` (feature 3) and re-queueing failed documents (B1).
- PRD edits: section 4.6 already says `GET /upload/{id}` gains `failure_reason`. Add `UPLOAD_FAILED` to PRD 4.6 as a one-line follow-up with the owner's approval.

---

## Data Model

```sql
-- 0004_add_document_failure_reason.up.sql
ALTER TABLE document_store ADD COLUMN failure_reason TEXT;

-- 0004_add_document_failure_reason.down.sql
ALTER TABLE document_store DROP COLUMN failure_reason;
```

Nullable, no default, no index (never filtered on). Values: the PRD 4.2 reason codes. `UPLOAD_FAILED` is never stored; it is derived from `upload_intent`. The project's SQLite schema keeps its own conventions (`hash` PK, no soft delete); the global Postgres/Kotlin schema rules don't apply here.

## API Changes

`GET /upload/{id}`, unchanged except the new field:

```json
{"id":"8f1c...","filename":"scan.pdf","status":"FAILED","uploaded_at":"2026-11-16T09:12:03Z","failure_reason":"EMPTY_TEXT"}
```

```json
{"id":"8f1c...","filename":"notes.md","status":"INDEXED","uploaded_at":"2026-11-16T09:12:03Z"}
```

Upload that failed in hashing:

```json
{"id":"2b7e...","filename":"big.pdf","status":"FAILED","uploaded_at":"2026-11-16T09:12:03Z","failure_reason":"UPLOAD_FAILED"}
```

Possible values: `UNSUPPORTED_TYPE`, `EMPTY_TEXT`, `CORRUPT_FILE`, `DEPENDENCY_UNAVAILABLE`, `JOB_TIMEOUT`, `POISON_MESSAGE`, `INTERNAL`, `UPLOAD_FAILED`. Clients must tolerate an unknown code and a `FAILED` status without the field.

## UI Changes

None in this feature. Feature 7 maps the codes to text.

---

## Edge Cases

1. **Retryable failure under `max_attempts`.** The document stays `PROCESSING`, so the column stays `NULL` and the field is omitted.
2. **Retryable failure on the last attempt.** The document becomes `FAILED` with that event's reason (for example `INTERNAL` or `DEPENDENCY_UNAVAILABLE`), not the reason of an earlier attempt.
3. **Stale or duplicate `FAILED` event (CAS 0 rows).** Nothing is written; an existing reason is never overwritten.
4. **`FAILED` after `INDEXED`.** The CAS guard discards it; the document stays `INDEXED` with a `NULL` reason.
5. **Poison in the recovery pass.** Python sends `POISON_MESSAGE retryable=false`; it is stored like any other reason.
6. **Intent `FAILED` in hashing.** No document row; the reason comes from D1 (`UPLOAD_FAILED`).
7. **Intent `EXPIRED`, `WAITING`, `UPLOADED`, `HASHING`, `HASHED`.** No reason.
8. **Duplicate upload of a `FAILED` hash.** The second upload links to the same document and shows the same status and reason (B1: never re-queued).
9. **Pre-migration `FAILED` row with `NULL` reason.** `status` is `FAILED`, the field is omitted (A4).
10. **Unknown reason in an event.** Already discarded and acked at decode, so it is never stored.

## Testing Criteria

### Store (`internal/store/sqlite`, temp-file SQLite, `-race`)
- The terminal non-retryable path stores the reason; `GetDocumentByHash` returns it.
- The exhausted retryable path stores the final event's reason.
- The retry path leaves `failure_reason` `NULL` and inserts the outbox row as before.
- A stale CAS (wrong `retries`, or status not `PROCESSING`) writes nothing and keeps an existing reason.
- The migration applies up and down on a DB with existing rows.

### Status handler (`internal/status`)
- A `FAILED` event passes `ev.Reason` to `ApplyFailed` (fake store records the argument).

### Upload service and handler (`internal/upload`)
- Linked document `FAILED` with a reason: the response has `failure_reason`.
- Linked document `FAILED` with `NULL`: the field is absent from the JSON.
- Intent `FAILED`: `failure_reason` is `UPLOAD_FAILED`.
- `PROCESSING`, `INDEXED`, `EXPIRED`, `WAITING`: the field is absent from the JSON (check the raw body, not the struct).

### e2e (`make e2e`)
- `failed_permanent`: the poll shows `failure_reason=CORRUPT_FILE` (stub `failed-permanent`).
- `failed_retryable`: after `retries=2`, `failure_reason=INTERNAL` (stub `failed-retryable`).
- `crash`: the poisoned document shows `failure_reason=POISON_MESSAGE`.
- `indexed`: no `failure_reason` field.

### Regression
- `make test` (Go and `uv run pytest`), `make e2e`, `make e2e-faults` pass.
- Existing `ApplyFailed` concurrency and mutation tests still pass with the new parameter.

## Dependencies

- None new. Builds on merged Phase 3 ask work on `main` (`55797cb`).
- Feature 3 (`GET /documents`) depends on this column and on D3's field shape.

## Notes

- The stub's reasons come from `services/rag-service/src/rag/ingest/stub.py` (`failed-permanent` = `CORRUPT_FILE`, `failed-retryable` = `INTERNAL`).
- Plan idea: specs 2, 3 and 5 share one plan and one PR (like features 1 and 4).
