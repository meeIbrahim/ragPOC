# Spec: ask-sse

**Created**: 2026-11-12
**Status**: done (merge 55797cb)
**Author**: Muhammad Ibrahim
**Epic**: phase-3-query-and-ui (feature 4)
**Size**: M

---

## Problem

The browser cannot ask questions. Only `grpcurl` reaches the Python RAG service, and it speaks gRPC with content hashes, which the browser must never see. The UI (feature 7) needs one same-origin HTTP endpoint that takes a question and the user's selected documents and streams back the sources first, then the answer, then a clear end or error.

## Goal

`curl -N -X POST /ask` against compose streams `event: sources`, then `event: delta`s, then `event: done`. Bad input gets HTTP 400 before any stream starts. Every failure after the stream starts ends it with one `event: error`. A closed connection or a Go shutdown cancels the gRPC call, so Groq stops generating.

## User Stories

- As a demo user, I type a question, optionally limited to the documents I selected. I see the sources first, then the answer streaming in.
- As a demo user, when I select only documents that are not indexed yet, I get the standard "nothing relevant" answer, not an answer drawn from other documents.
- As a demo user, when Python, Groq or Ollama is down, or the server shuts down, I get an error event the UI can show as a retry state, not a hung or broken page.

---

## Decisions (spec session 2026-11-12)

PRD Phase 3 open questions settled here: client disconnect (cancels the gRPC call, no event since the client is gone), querying a `PROCESSING` document (D1), whether Go is a dumb pipe (yes, except the selection step in D1 and validation in D4).

| # | Decision | Choice |
|---|---|---|
| D1 | Which selected ids reach Python | Go resolves upload ids to hashes and sends only `INDEXED` hashes. Unknown upload id gives 400. A non-empty selection with no `INDEXED` document never calls Python: Go streams `sources: []`, one delta with the nothing-relevant text, then `done`. Reason: an empty `document_ids` means "search everything" (PRD 4.4). |
| D1a | Nothing-relevant text | Go constant copied from Python `NO_RELEVANT_ANSWER` (`services/rag-service/src/rag/query/service.py`); a Go test fails if they differ. |
| D2 | Shutdown | End open streams at once: a `server.RegisterOnShutdown` hook cancels a shared ask context; each stream sends `event: error` (`UNAVAILABLE`, "server shutting down") and returns; the gRPC call is cancelled. |
| D3 | Source payload | `filename`, `snippet`, `score` only. No hash, no upload id (can be added later as a new field). |
| D4 | Validation | All input checks in Go, before SSE headers, each giving 400. Limits from existing `[rag].max_query_chars` and `[rag].max_document_ids`. Python still validates as a second line. |
| D5 | Proof | Unit tests, three e2e checks in `make e2e` (no Groq needed), and a manual runbook for the Groq-backed checks. |

---

## Requirements

### Must Have

- **R1 Endpoint** `POST /ask` (PRD 4.6), registered in `internal/httpapi/routes.go`.
- **R2 Request**, JSON, `snake_case`:
  ```json
  { "question": "What is the refund window?", "upload_ids": ["3f1c...", "9a2e..."] }
  ```
  `upload_ids` is optional; absent or empty means "all documents".
- **R3 Validation before headers** (D4). Each gives HTTP 400 with a plain-text body, matching the existing `upload` handlers (`http.Error`):
  - Body over 64 KB (`http.MaxBytesReader`), invalid JSON, or unknown fields (`DisallowUnknownFields`).
  - `question` empty or whitespace only.
  - `question` longer than `[rag].max_query_chars`, counted with `utf8.RuneCountInString`.
  - More than `[rag].max_document_ids` entries in `upload_ids` (counted before dedupe).
  - Any `upload_id` that does not exist in `upload_intent`: body names the first unknown id.
  - A store error during resolution gives 500 (`internal error`), no stream.
- **R4 Resolution** (D1). One store query maps the upload ids to `(hash, document status)` through `upload_intent.hash` and `document_store`.
  - Keep a hash only if its document is `INDEXED`; dedupe hashes.
  - Ids without a hash yet (`WAITING`, `UPLOADED`, `HASHING`), `EXPIRED`/`FAILED` intents, and `PROCESSING`/`FAILED` documents are dropped silently.
  - Selection non-empty and zero hashes kept: short-circuit stream (R6), no gRPC call.
  - Selection empty: call with empty `document_ids` (search all).
- **R5 Stream** (`Content-Type: text/event-stream`, `Cache-Control: no-cache`, flush after each event). Every `data:` is one line of JSON:
  ```
  event: sources
  data: {"sources":[{"filename":"refunds.pdf","snippet":"Refunds are accepted within 30 days...","score":0.71}]}

  event: delta
  data: {"text":"Refunds are accepted "}

  event: done
  data: {}
  ```
  - Message 1 from the feature 1 iterator becomes `sources` (possibly `[]`); each later message becomes `delta`. An empty delta text is skipped.
  - The iterator ending without error sends `done`.
- **R6 Short-circuit** (D1, D1a): `sources` with `[]`, one `delta` with `NO_RELEVANT_ANSWER`, `done`.
- **R7 Errors after headers** send one `event: error` and end the stream; nothing follows it:
  ```
  event: error
  data: {"code":"UNAVAILABLE","message":"the answer service is unavailable, try again"}
  ```
  | Cause | `code` |
  |---|---|
  | `ErrRAGUnavailable` (Python, Groq, Ollama, Qdrant down; `[go.ask].deadline`; worker pool full) | `UNAVAILABLE` |
  | Shutdown (D2) | `UNAVAILABLE` (message "server shutting down") |
  | `ErrInvalidQuery` (Python rejects what Go let through) | `INVALID_ARGUMENT` |
  | Anything else | `INTERNAL` (generic message; details only in the log) |
  Messages are fixed strings; Python error text never reaches the browser.
- **R8 Disconnect.** The request context is the iterator's parent context, so a closed connection cancels the gRPC call. On `context.Canceled` from the client, write nothing and return.
- **R9 Shutdown** (D2). `cmd/api/main.go` creates an ask context cancelled by `server.RegisterOnShutdown`. Each stream watches both contexts; on shutdown it sends the R7 error and returns, so `server.Shutdown` finishes well within its 10 s.
- **R10 Layering.** New package `internal/ask` (like `internal/upload`): `Handlers` (HTTP, SSE writing) and `Service` (validation, resolution, call). It defines its own small interfaces: `Store` (resolve ids) and `Asker` (the feature 1 `AskStream`). The SQLite store gets the resolve method. Hashes never leave Go.
- **R11 Config.** Go parses `[rag].max_query_chars` and `[rag].max_document_ids` (existing keys, already required by Python); validation requires both `>= 1`.
- **R12 Logs.** One `slog` line per ask: selected id count, hashes sent, short-circuit yes/no, outcome (`done`, error code, `client_gone`, `shutdown`), duration. Never the question, snippets or answer text.

### Nice to Have

- `X-Accel-Buffering: no` header, in case a proxy is added in front later.

### Out of Scope

- UI code (feature 7), `GET /documents` (feature 3), static serving (feature 5).
- An upload id or any document reference in sources (D3).
- Multi-turn (B6), auth (B8), rate limiting, retries, SSE keepalive comments, `Last-Event-ID` resume.
- Changing Python or `rag.proto`.

---

## Data Model

No schema change. One new read query on existing tables:

```sql
SELECT ui.uuid, ui.hash, ds.status
FROM upload_intent ui
LEFT JOIN document_store ds ON ds.hash = ui.hash
WHERE ui.uuid IN (?, ...);
```

Ids missing from the result are unknown (400). `ds.status = 'INDEXED'` hashes are kept.

## API Changes

`POST /ask`: request R2, success stream R5, short-circuit R6, errors R3 (400/500 before headers) and R7 (in-stream). PRD 4.6 already fixes the surface.

## UI Changes

None in this feature. Feature 7 consumes the stream with `fetch` + a stream reader (`EventSource` only supports `GET`).

---

## Edge Cases

| # | Case | Expected |
|---|---|---|
| E1 | Question is `"   "` | 400 before headers; Python not called. |
| E2 | Question one rune over `max_query_chars`, multi-byte text | 400; counted in runes, not bytes. |
| E3 | `upload_ids` has an unknown id | 400 naming it. |
| E4 | All selected documents `PROCESSING` or `FAILED`, or not hashed yet | Short-circuit stream; Python not called; never a search over all documents. |
| E5 | Two selected uploads share one hash (duplicate) | One hash sent. |
| E6 | Mix of `INDEXED` and `PROCESSING` | Only the `INDEXED` hash is sent; answer from that document only. |
| E7 | Nothing relevant in `INDEXED` documents | Python's own `sources: []` + nothing-relevant deltas + `done`. |
| E8 | `rag-server` down | Headers already sent; `event: error` `UNAVAILABLE`. |
| E9 | Groq drops after some deltas | Deltas stay; then `event: error` `UNAVAILABLE`. |
| E10 | Browser tab closed mid-answer | gRPC call cancelled (Python logs "answer stream ended early"); Go writes nothing more; log outcome `client_gone`. |
| E11 | Go receives SIGTERM with 2 open streams | Both get `event: error` "server shutting down"; shutdown finishes in under 10 s. |
| E12 | Ask runs past `[go.ask].deadline` | `event: error` `UNAVAILABLE`. |
| E13 | Python returns `INVALID_ARGUMENT` despite Go's checks (limits drift) | `event: error` `INVALID_ARGUMENT`. |
| E14 | Python's `NO_RELEVANT_ANSWER` text changes | The drift test fails. |

---

## Testing Criteria

### Unit (`internal/ask`, `httptest`, fake `Asker`, fake `Store`)
- Happy path: fake yields sources + 3 deltas; body is exactly `sources`, 3 `delta`, `done`, valid JSON each; headers set; no hash in the body.
- Each R3 check gives 400 and the fake `Asker` is never called (E1, E2, E3, bad JSON, unknown field, oversized body, too many ids).
- Resolution: only `INDEXED` hashes passed, deduped (E5, E6); empty selection passes empty hashes.
- Short-circuit (E4): exact R6 body; `Asker` not called.
- Error mapping: `ErrRAGUnavailable`, `ErrInvalidQuery`, other error each give one `event: error` with the R7 code, last in the body (E8, E9, E13).
- Disconnect (E10): cancelling the request context cancels the context the fake `Asker` received; nothing written after.
- Shutdown (E11): cancelling the shared ask context gives `event: error` "server shutting down" and the fake's context is cancelled.
- Drift (E14): reads the Python file and compares `NO_RELEVANT_ANSWER`.
- Store: the resolve query against SQLite returns the right `(hash, status)` and marks unknown ids (existing store test setup).
- Failure messages name the invariant (Phase 2 convention).

### Config
- Parses `max_query_chars` and `max_document_ids`; rejects values `< 1`.

### e2e (`make e2e`, no Groq)
- Empty question gives 400.
- Selecting a `FAILED` document (existing unsupported-type or stub-fail scenario) gives the short-circuit stream.
- With `rag-server` not running, an ask over all documents gives `event: error` `UNAVAILABLE`.

### Manual runbook (`services/center/docs/phase3-ask.md`, needs Groq, public documents only)
- `curl -N` streams `sources`, `delta`s, `done`.
- Filtering by `upload_ids` limits the sources.
- Closing `curl` mid-answer shows "answer stream ended early" in the Python logs.
- Groq unreachable (bad key or network) and Ollama stopped each give `event: error` `UNAVAILABLE`.

### Regression
- `go test ./...`, `make e2e`, `make e2e-faults` pass; `archtest` clock scan passes.

---

## Dependencies

- Feature 1 (`go-grpc-client`): `ragclient.AskStream`, `ErrInvalidQuery`, `ErrRAGUnavailable`, `[go.ask].deadline`, compose wiring.
- Existing tables `upload_intent`, `document_store`; existing `[rag].max_query_chars`, `[rag].max_document_ids`.
- Feeds feature 7 (Web UI). Independent of features 2, 3 and 5.

## Notes

- Third-party data: questions and retrieved chunks go to Groq. The runbook and demos use public or synthetic documents only (PRD Phase 4).
- No `WriteTimeout` is set on the server today; keep it that way, or streams get cut. Feature 5 must not add one.
