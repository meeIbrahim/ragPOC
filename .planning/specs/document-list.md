# Spec: document-list

**Created**: 2026-11-16
**Status**: done (merge a6e1f68)
**Author**: Muhammad Ibrahim
**Epic**: phase-3-query-and-ui (feature 3)
**Size**: S

---

## Problem

The browser has no way to find out which documents exist. It knows only the uploads it started in the current tab, and it loses them on refresh. Duplicate uploads are separate `upload_intent` rows that share one content hash, so a naive list would show the same document twice. The UI (feature 7) needs one call that lists every document once, with its status and failure reason, without ever exposing a content hash (L21).

## Goal

`GET /documents` against compose returns every received document once, newest first: an `id` usable as an upload id in `POST /ask`, every `upload_ids` that map to it, `filename`, `status`, `failure_reason` when `FAILED`, and `created_at`. A duplicate upload adds its id to an existing entry instead of adding a new entry. The response is capped by config and says when it was cut.

## User Stories

- As a demo presenter, I open or refresh the page and see every document once, with its current status, so I can choose which ones to ask about.
- As a demo presenter, I upload a file I uploaded before. The list still shows one document, and the UI can tell that my new upload id belongs to it.
- As a demo presenter, a failed document stays visible with its reason, so I can explain it instead of it silently disappearing.

---

## Decisions (spec session 2026-11-16)

PRD Phase 3 open question settled here: which upload id represents a merged document (D1).

| # | Decision | Choice |
|---|---|---|
| D1 | Id of a merged document | `id` = the oldest upload id linked to the hash (stable when duplicates arrive). `upload_ids` = every upload id linked to the hash, oldest first. No hash in the response. |
| D2 | Uploads without a document | `UPLOADED` and `HASHING` intents appear as their own entries with status `PROCESSING`. Intent-level `FAILED` appears with status `FAILED` and `failure_reason` `UPLOAD_FAILED` (feature 2, D1). `WAITING` (browser PUT in flight, tracked by the tab) and `EXPIRED` (abandoned) are hidden. |
| D3 | Size | No paging. Entries are capped by a new required key `[go.documents].max_entries`. When more entries exist, the response has `truncated: true`. |

Agent defaults (owner may veto):

| # | Default | Reason |
|---|---|---|
| A1 | `filename` = `document_store.file_name` for hashed entries, `upload_intent.file_name` for pending ones | The document's name is the one in the chunk payload, so it matches the sources shown in answers. |
| A2 | `created_at` = the oldest linked upload's `created_at` (same row as `id`); pending entries use their own | Sort key and id come from the same upload, so an entry never jumps when a duplicate arrives. |
| A3 | Order `created_at DESC, id DESC` | Newest first (PRD 4.6), and the `id` tie-break keeps order stable. |
| A4 | Response is an object `{"documents": [...], "truncated": bool}`, not a bare array | Room for fields later without breaking the UI. |
| A5 | One SQL query (hashed part grouped by `hash`, `UNION ALL` the pending part), `ORDER BY` and `LIMIT max_entries + 1` | One consistent snapshot; the extra row detects truncation. |
| A6 | New package `internal/documents` (handler plus a consumer-side `Lister` interface); `sqlite.Store.ListDocuments` implements it | Same shape as `internal/ask`. |
| A7 | No new index | `upload_intent` scans are trivial at demo scale. |
| A8 | `Cache-Control: no-store` | The UI polls it, like `GET /upload/{id}`. |
| A9 | `max_entries` = 500 in every config file; validated `> 0` at startup | Matches the existing required `[go.*]` keys. Edits to `deploy/*.toml` need the owner's approval (they hold credentials): show hunks only. |

---

## Requirements

### Must Have

1. `GET /documents` mounted in `internal/httpapi/routes.go`, returning `200` with the shape in API Changes.
2. Hashed entries: one per `document_store.hash` that has at least one linked `upload_intent`; `id`, `upload_ids`, `created_at` per D1 and A2; `status` = `document_store.status`; `failure_reason` per feature 2 (omitted unless `FAILED`, omitted when `NULL`).
3. Pending entries per D2: `upload_ids` = `[id]`; `status` `PROCESSING` or `FAILED`; `failure_reason` `UPLOAD_FAILED` on `FAILED`.
4. Cap and `truncated` per D3 and A5.
5. Config: `[go.documents].max_entries` in `GoConfig`, required and `> 0`, added to `config.toml` and `deploy/config.{e2e,faults,faults-blackhole,compose}.toml`.
6. Store errors give `500` with a plain-text body and an ERROR log, like the upload handlers.
7. Tests listed under Testing Criteria.

### Nice to Have

- None. Keep it S.

### Out of Scope

- Paging, filters, search and sorting options.
- Hiding, deleting or retrying documents (B1, B3).
- Exposing hashes, sizes, retry counts or `updated_at` (B2 may add `updated_at` later).
- Showing `WAITING` or `EXPIRED` uploads (D2).
- Push updates (SSE or websocket) for the list; the UI polls.
- Any UI work (feature 7).
- PRD edits beyond a one-line 4.6 note for `upload_ids` and `truncated`, made only with the owner's approval.

---

## Data Model

No schema change. Reads `upload_intent` and `document_store`. Needs feature 2's `document_store.failure_reason` column (migration `0004`).

## API Changes

`GET /documents`, no parameters. `200`, `Content-Type: application/json`, `Cache-Control: no-store`.

```json
{
  "documents": [
    {
      "id": "2b7e0c1a-...",
      "upload_ids": ["2b7e0c1a-..."],
      "filename": "big.pdf",
      "status": "PROCESSING",
      "created_at": "2026-11-16T09:20:11Z"
    },
    {
      "id": "8f1c44d2-...",
      "upload_ids": ["8f1c44d2-...", "c03a9e77-..."],
      "filename": "kubernetes-pods.md",
      "status": "INDEXED",
      "created_at": "2026-11-16T09:12:03Z"
    },
    {
      "id": "5d90aa13-...",
      "upload_ids": ["5d90aa13-..."],
      "filename": "scan.pdf",
      "status": "FAILED",
      "failure_reason": "EMPTY_TEXT",
      "created_at": "2026-11-16T09:05:40Z"
    }
  ],
  "truncated": false
}
```

Empty system: `{"documents": [], "truncated": false}` (an empty array, never `null`).

`status` is always one of `PROCESSING`, `INDEXED`, `FAILED`. Every `id` and `upload_ids` member is valid in `POST /ask` `document_ids` and in `GET /upload/{id}`.

## UI Changes

None in this feature. Feature 7 consumes it.

---

## Edge Cases

1. **Empty system.** `documents` is `[]`, not `null`.
2. **Duplicate upload while the first is still processing.** One entry; its `upload_ids` gains the new id once the hash worker links it.
3. **Duplicate upload before its hashing finishes.** It shows as its own `PROCESSING` entry, then merges into the existing entry when hashed. The UI matches it by `upload_ids` (D1).
4. **Duplicate upload of a `FAILED` document.** Still one `FAILED` entry with the original reason (B1: never re-queued).
5. **Duplicate with a different filename.** One entry with `document_store.file_name` (A1).
6. **Hash failure.** The intent shows as `FAILED` with `UPLOAD_FAILED` and no document.
7. **Upload never PUT, or PUT but never confirmed.** It stays `WAITING` and then becomes `EXPIRED`, so it is never listed.
8. **More entries than `max_entries`.** The newest `max_entries` are returned with `truncated: true`; exactly `max_entries` gives `truncated: false`.
9. **Pre-migration `FAILED` document (`NULL` reason).** `FAILED` without `failure_reason` (feature 2, A4).
10. **Concurrent hashing during the request.** A single query sees one snapshot, so an intent appears either as pending or merged, never both.
11. **Equal `created_at`.** Order is decided by `id` (A3), so it is stable across polls.

## Testing Criteria

### Store (`internal/store/sqlite`, temp-file SQLite, `-race`)
- One hashed document with one upload: the entry fields match the rows.
- Two uploads of one hash: one entry; `id` = the older upload; `upload_ids` oldest first; `created_at` = the older upload's.
- `UPLOADED` and `HASHING` intents: `PROCESSING` entries. An intent `FAILED`: `FAILED` with `UPLOAD_FAILED`. `WAITING` and `EXPIRED`: absent.
- A `FAILED` document with a reason, and one with `NULL`.
- Order: newest first; equal `created_at` ordered by `id`.
- Cap: `max_entries` - 1, `max_entries` and `max_entries` + 1 entries give the right length and `truncated`.
- Empty DB returns an empty, non-nil slice.

### Handler (`internal/documents`, `httptest`, fake `Lister`)
- `200` body shape. Check the raw JSON: `failure_reason` is absent unless `FAILED`, `documents` is `[]` when empty, and no `hash` key appears anywhere.
- `Cache-Control: no-store`.
- A store error gives `500` and logs.
- Only `GET` is routed (`POST /documents` is `405`).

### Config
- Missing or `<= 0` `[go.documents].max_entries` fails startup validation.

### e2e (`make e2e`)
- After the existing scenarios: `GET /documents` lists the indexed, failed-permanent and failed-retryable uploads once each with the right status and `failure_reason`, and no `hash` field.
- A duplicate upload of the indexed scenario's content: still one entry, and its `upload_ids` contains both ids.

### Regression
- `make test`, `make e2e` and `make e2e-faults` pass.

## Dependencies

- Feature 2 (`failure-reason`): the `failure_reason` column, `domain.ReasonUploadFailed`, and the field rules.
- Builds on `main` `55797cb` (the `POST /ask` routing in `internal/httpapi/routes.go`).
- Feature 7 (Web UI) consumes this endpoint.

## Notes

- `ResolveUploads` (`internal/store/sqlite/ask_store.go`) already maps any upload id to its hash, so every `upload_ids` member works in `POST /ask`.
- Plan idea: features 2, 3 and 5 share one plan and one PR.
