# Spec: go-grpc-client

**Created**: 2026-11-12
**Status**: done (merge 55797cb)
**Author**: Muhammad Ibrahim
**Epic**: phase-3-query-and-ui (feature 1)
**Size**: S

---

## Problem

Go cannot query the RAG service. Today the only way to ask a question is `grpcurl` against the Python `rag.server`. Feature 4 (`POST /ask` over SSE) needs a Go client for `RagEngineService.AskStream` that streams answers and reports failures as Go errors, without leaking gRPC types into the HTTP layer.

## Goal

Feature 4 can write `for msg, err := range client.AskStream(ctx, query, hashes)` and get the sources, then answer deltas, then either the end or one domain error. Stopping the loop, cancelling `ctx`, or reaching `[go.ask].deadline` cancels the gRPC call, so Python stops reading from Groq.

## User Stories

- As the Go `POST /ask` handler (feature 4), I stream an answer from `rag.server` for a question and a list of content hashes. I receive `ErrInvalidQuery` or `ErrRAGUnavailable` instead of gRPC status codes, so I can map them to `event: error` without importing gRPC.
- As the owner, I regenerate the Python and Go stubs with one `make grpc-generate`, and nothing has to be installed beyond Go and uv.

---

## Decisions (spec session 2026-11-12)

| # | Decision | Choice |
|---|---|---|
| D1 | Deadline on an ask | New required `[go.ask].deadline` bounds the whole stream (example `"3m"`). Validation requires it to exceed `[rag].call_timeout`, which keeps its Python meaning: the bound on each external call. This refines PRD Phase 3 wording "`[rag].call_timeout` per call". |
| D2 | Stub generation | `buf`, `protoc-gen-go` and `protoc-gen-go-grpc` pinned as `tool` dependencies in a separate modfile `services/center/tools/go.mod` (amended 2026-11-12 at plan time: keeps buf's dependency tree out of the service module and Docker `go mod download`); `make grpc-generate` also writes Go stubs to `services/center/internal/gen/ragv1/`; output committed. `go_package` set through buf managed mode; `rag.proto` unchanged. |
| D3 | Client shape | A single Go iterator: `AskStream(ctx, query string, hashes []string) iter.Seq2[Message, error]`. Feature 4 rejects an empty question with HTTP 400 before calling, so no error has to surface before SSE headers. |
| D4 | Startup | Lazy connect (`grpc.NewClient`, no startup ping, no compose `depends_on`). Ingest never depends on `rag-server`. |
| D5 | Tests | Unit tests over an in-process `bufconn` fake, plus one real-wire integration test (empty query gives `ErrInvalidQuery`, no Groq call). |

---

## Requirements

### Must Have

- **R1 Stubs.** Go stubs for `rag.v1` generated into `services/center/internal/gen/ragv1/` and committed. `make grpc-generate` produces both Python and Go stubs. Tools run through `go tool -modfile=tools/go.mod` with versions pinned there. Regenerating on a clean tree produces no diff.
- **R2 Config.**
  - `RAGGRPCConfig` gains `Host string` (`toml:"host"`), required (non-empty).
  - `GoConfig` gains `Ask AskConfig` (`toml:"ask"`) with `Deadline Duration` (`toml:"deadline"`), required, `> 0` and `> [rag].call_timeout`.
  - Every config file gets the keys: `config.toml` (`host="localhost"`), `deploy/config.compose.toml` and `deploy/config.e2e.toml` (`host="rag-server"`), and any other `deploy/*.toml` the Go loader reads. These files hold credentials, so the owner approves or makes these edits.
- **R3 Client package** `internal/ragclient` (adapter, like `internal/storage/minio`):
  - `New(cfg) (*Client, error)` dials `host:port` with `grpc.NewClient`, insecure credentials (plaintext, compose binds it to 127.0.0.1, PRD L8), and never blocks or pings.
  - `Close() error` closes the connection.
  - `AskStream(ctx, query, hashes) iter.Seq2[Message, error]`, where `Message{Sources []domain.Source; Delta string}` and `domain.Source{Hash, Filename, Snippet string; Score float32}`.
  - Sends `AskStreamRequest{query, document_ids: hashes}`. `user_id` and `chat_history` stay empty (PRD L8, L9).
  - Messages pass through in order: message 1's `context_used` becomes `Sources` (may be empty), and each later message's `answer` becomes `Delta`. The client does not re-check PRD L16 ordering; Python owns that contract.
  - The call runs under `context.WithTimeout(ctx, deadline)` with `defer cancel()`. Stopping the loop early, cancelling `ctx`, or hitting the deadline cancels the RPC.
  - At most one error is yielded, always as the last item, and nothing follows it.
- **R4 Error mapping** (new sentinels in `internal/domain/errors.go`):
  - `INVALID_ARGUMENT` gives `ErrInvalidQuery`, wrapping the server message (empty query, query too long, too many `document_ids`).
  - `UNAVAILABLE`, `RESOURCE_EXHAUSTED` (Python worker pool full), `DEADLINE_EXCEEDED`, and connection failures give `ErrRAGUnavailable`.
  - `ctx` cancelled by the caller gives `context.Canceled` (not `ErrRAGUnavailable`), so feature 4 can tell "client left" from "service down".
  - Any other code gives a wrapped error that is neither sentinel (feature 4 treats it as internal).
- **R5 Wiring.** `cmd/api/main.go` builds the client at startup and closes it on shutdown, after the HTTP server stops. Nothing calls it until feature 4.
- **R6 Tests.** See Testing Criteria.

### Nice to Have

- A `slog` line per ask: hash count, outcome (done, sentinel, cancelled) and duration. No question text and no snippets in logs (third-party and demo data).

### Out of Scope

- Any HTTP endpoint (feature 4), SSE mapping, upload id to hash mapping.
- Unary `Ask` (the UI only streams).
- TLS, auth, per-user scoping (PRD L8, B8).
- Retries: an ask is not idempotent in cost (Groq), and the user can resend.
- Keepalive tuning, client-side load balancing, health checks.
- Changes to `rag.proto` or the Python server.

---

## Data Model

No database change.

## Config Changes

```toml
[rag_grpc]
host="localhost"        # new, required. `rag-server` in compose and e2e configs
port=50051

[go.ask]                # new section
deadline="3m"           # required; bounds a whole AskStream; must exceed [rag].call_timeout
```

## API Changes

None (internal Go API only):

```go
package ragclient

// Amended at build (2026-11-15): Message is an alias of domain.AnswerPart (same two fields),
// so the ask package can name the stream type without importing this adapter.
type Message = domain.AnswerPart

func New(cfg config.Config) (*Client, error)
func (c *Client) AskStream(ctx context.Context, query string, hashes []string) iter.Seq2[Message, error]
func (c *Client) Close() error
```

## UI Changes

None.

---

## Edge Cases

| # | Case | Expected |
|---|---|---|
| E1 | `rag-server` not running at startup | Go starts; ingest works; first ask yields `ErrRAGUnavailable`. |
| E2 | `rag-server` restarts between asks | gRPC reconnects on the next call; no Go restart needed. |
| E3 | Caller breaks the loop after the sources | The RPC is cancelled; Python logs "answer stream ended early". |
| E4 | Caller's `ctx` cancelled mid-stream (browser closed) | The iterator yields `context.Canceled` once (or ends if the caller already stopped) and the RPC is cancelled. |
| E5 | Stream runs past `[go.ask].deadline` | `ErrRAGUnavailable`; the RPC is cancelled. |
| E6 | Python worker pool full | `RESOURCE_EXHAUSTED` gives `ErrRAGUnavailable`. |
| E7 | Empty `hashes` | Sent as empty `document_ids`: search everything (PRD 4.4). |
| E8 | Nothing relevant found | Message 1 with empty `Sources`, then the "nothing relevant" answer as deltas. Not an error. |
| E9 | Stream ends after message 1 with no deltas | Iterator ends without error; feature 4 decides what to show. |
| E10 | Python error after some deltas (Groq drops) | Deltas already yielded stay; then one `ErrRAGUnavailable`. |
| E11 | `[go.ask].deadline <= [rag].call_timeout` or `host` empty | Config load fails at startup with a message naming the key. |

---

## Testing Criteria

### Unit (`internal/ragclient`, `bufconn` fake `RagEngineService`)
- Happy path: the fake sends sources then 3 deltas; the iterator yields one `Message` with `Sources` (fields mapped: hash, filename, snippet, score), then 3 `Delta`s, then ends with no error.
- The fake receives exactly the query and hashes passed in; empty hashes arrive as empty `document_ids`.
- Error mapping: the fake returns each of `INVALID_ARGUMENT`, `UNAVAILABLE`, `RESOURCE_EXHAUSTED`, `DEADLINE_EXCEEDED`, `INTERNAL`; assert `errors.Is` against the right sentinel (or neither for `INTERNAL`), yielded once and last.
- Error after deltas (E10): deltas first, then `ErrRAGUnavailable`.
- Early break (E3): the fake observes its stream context cancelled.
- Caller cancel (E4): yields `context.Canceled`, not `ErrRAGUnavailable`.
- Deadline (E5): small deadline, the fake blocks; yields `ErrRAGUnavailable` and the fake sees cancellation.
- Unreachable address (E1): a closed port yields `ErrRAGUnavailable`.
- Failure messages name the invariant (Phase 2 convention).

### Config (`internal/config`)
- Loads `host` and `deadline`; rejects empty `host`, missing `deadline`, and `deadline <= call_timeout` (E11).

### Integration (`make test-integration`, build tag as existing)
- Dial a real Python `rag.server` (any `GROQ_API_KEY` value); empty query yields `ErrInvalidQuery`. No Groq call.

### Regression
- `go test ./...`, `make e2e` and `make e2e-faults` still pass.
- `archtest` clock scan still passes (the client uses `context.WithTimeout`, no clock reads).
- `make grpc-generate` on a clean tree leaves no diff.

---

## Dependencies

- `rag.proto` as merged (PRD 4.4); Python `rag.server` (Phase 1).
- New Go modules: `google.golang.org/grpc`, `google.golang.org/protobuf`; tools `github.com/bufbuild/buf/cmd/buf`, `protoc-gen-go`, `protoc-gen-go-grpc`.
- Blocks epic feature 4 (Ask over SSE).

## Notes

- PRD follow-up: Phase 3 "`[rag].call_timeout` per call" becomes "`[go.ask].deadline` per ask"; add `[go.ask]` to section 4.5.
- Python validates the query before any Groq call (`QueryService.ask_stream`), which the integration test relies on.
- Python also rejects too many `document_ids` (`max_document_ids`) with `INVALID_ARGUMENT`; feature 4 should cap selections or show the message.
