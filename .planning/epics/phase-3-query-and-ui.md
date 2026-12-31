# Epic: phase-3-query-and-ui

**Created**: 2026-11-12
**Status**: done (features 1-8)
**Owner**: Muhammad Ibrahim

---

## Why

Turn the POC into something a person can use end to end in a browser: upload a document, watch it get indexed, ask questions, and see a streamed answer with cited sources. Today the backend covers ingest only, and querying needs `grpcurl` against the Python server. This epic adds the Go HTTP query proxy and the other APIs a UI needs (PRD Phase 3), then a polished single-screen web UI on top (new PRD Phase 4). Audience: demos to the team and clients, so it must look credible.

---

## Success Criteria

- [ ] In a browser, a user uploads a `.pdf`, `.txt` or `.md` file and sees its status change live from uploading to processing to `INDEXED`, or to `FAILED` with a readable reason. *Open (2026-12-31): INDEXED path passed in the browser demo (`docs/demo.md`); no recorded browser run of a server-side `FAILED` row with its reason (reason text is only unit-tested).*
- [x] The user sees a list of documents (duplicates merged into one entry) and asks a question about all of them or a selected subset. The answer streams in token by token, with sources (filename and snippet) shown first.
- [x] The whole system runs with one `docker compose up` (UI served by Go, Go, Python, infra; Ollama stays on the host). A scripted demo runs without errors, including a duplicate upload, an unsupported type, and a question with nothing relevant.
- [x] The new backend code has Go tests, and `make e2e` and `make e2e-faults` still pass.

Constraints: laptop width only (no mobile), single user (no auth, PRD L8), polished UI with few moving parts.

---

## Features

| # | Feature | Status | Spec | Plan | Depends On |
|---|---------|--------|------|------|------------|
| 1 | Go gRPC client | done (merge `55797cb`) | `specs/go-grpc-client.md` | `plans/phase-3-ask.md` | — |
| 2 | Failure reason | done (merge `a6e1f68`) | `specs/failure-reason.md` | `plans/phase-3-ui-backend.md` | — |
| 3 | Document list | done (merge `a6e1f68`) | `specs/document-list.md` | `plans/phase-3-ui-backend.md` | #2 |
| 4 | Ask over SSE | done (merge `55797cb`) | `specs/ask-sse.md` | `plans/phase-3-ask.md` | #1 |
| 5 | Browser readiness | done (merge `a6e1f68`) | `specs/browser-readiness.md` | `plans/phase-3-ui-backend.md` | — |
| 6 | UI design | done (approved 2026-11-17, amended 2026-11-19) | `design/screens/web-ui.md` | — | — |
| 7 | Web UI | done (merge `24eb9f0`) | `specs/web-ui.md` | `plans/phase-4-web-ui.md` | #2, #3, #4, #5, #6 |
| 8 | Compose and demo | done (merge `24eb9f0`) | `specs/compose-demo.md` | `plans/phase-4-web-ui.md` | #7 |

PRD mapping: features 1-5 are Phase 3 (backend the UI needs); features 6-8 are Phase 4 (UI).

---

## Feature Briefs

### Feature 1: Go gRPC client (S)
Generate Go stubs from `protos/rag/v1/rag.proto` and add a `[rag_grpc].host` key (today only `port` exists). Add a thin client that dials the Python `rag.server` and applies `[rag].call_timeout`. Wire it in compose to the `rag-server` service.

### Feature 2: Failure reason (S)
`document_store` has no reason column, so the Python failure reason (`UNSUPPORTED_TYPE`, `EMPTY_TEXT`, `JOB_TIMEOUT`, `POISON_MESSAGE`, ...) is dropped. Migration `0004` adds `failure_reason`, `ApplyFailed` stores it, and `GET /upload/{id}` returns it so the UI can show a readable message.

### Feature 3: Document list (S)
`GET /documents` returns the documents for the UI, newest first: id, filename, status, failure reason and created time. Duplicate uploads merge into one entry per content hash. The spec decides which upload id represents a merged document and how intents not hashed yet (no hash) appear, for example as their own pending rows until hashing links them.

### Feature 4: Ask over SSE (M)
`POST /ask` calls `AskStream` and maps message 1 to `event: sources` and the rest to `event: delta` (PRD L16). The UI sends upload ids and Go maps them to content hashes, so hashes never reach the browser. A client disconnect cancels the gRPC call (and therefore the Groq generation), and shutdown drains or ends open streams cleanly. The spec settles the PRD's three open questions: client-disconnect behaviour, querying a `PROCESSING` document, and whether Go is a dumb pipe.

### Feature 5: Browser readiness (S)
Go serves the built SPA's static files from the same origin, so Go needs no CORS. The file bytes still go browser to MinIO through the presigned PUT (decision: keep the current upload design). Add a `[minio]` public URL used only for presigning, so the URL works from the browser inside compose, and verify MinIO CORS allows the UI origin.

### Feature 6: UI design (S)
Run `/spartan:ux prototype`: design tokens, a one-screen laptop layout with a documents panel and an ask panel, and every state (empty, loading, uploading, processing, failed, nothing relevant, `UNAVAILABLE` with retry). Must look credible for client demos without many moving parts.

### Feature 7: Web UI (M)
Vite + React + TypeScript SPA built to static files. Documents panel: upload, live status by polling, select documents. Ask panel: question box, sources shown first, answer streamed from SSE. Follows the feature 6 tokens.

### Feature 8: Compose and demo (S)
Build the SPA into the Go image (or a build stage) so `docker compose up` serves everything. Add a demo script covering the happy path and the edge cases (duplicate, unsupported type, nothing relevant). `make e2e` and `make e2e-faults` stay green.

---

## Risks

- **Presigned URL host in compose.** Go signs with `[minio].url` (`minio:9000` in compose), which the browser can't resolve, and the host is part of the signature. Feature 5 must solve this; it is the most likely demo breaker.
- **Indexing speed.** About 1.5 chunks/s with `qwen3-embedding:4b` on the M4 laptop, so a 30-page PDF takes minutes. Demos need small files or pre-indexed documents, and Ollama must run on the demo laptop.
- **Client disconnect and shutdown.** A closed tab must cancel the gRPC call so Groq stops generating; shutdown waits only 10s, so open streams get cut.
- **Third-party data.** Question text and retrieved chunks go to Groq. Demo only public or synthetic documents, never client data; anything else needs approval under Emumba's ISMS.
- **Groq limits.** The free tier can rate-limit mid-demo; the UI needs a clear retry state for `UNAVAILABLE`.

---

## Notes

- Decisions from the epic session (2026-11-12): audience is team and client demos; laptop only; single user; Vite + React + TS SPA served by Go from the same origin; the browser calls Go for the API and SSE, while file bytes keep going straight to MinIO through the presigned PUT; duplicate uploads merge in the document list.
- PRD rev 3 (`docs/rag-poc-prd.md`, approved 2026-11-12) carries this epic: Phase 3 rewritten, Phase 4 (UI) added, L20 and L21, section 4.6 HTTP API.
- The local `main` was 10 commits behind `origin/main` at writing; fast-forward before building.
