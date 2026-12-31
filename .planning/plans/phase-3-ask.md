# Plan: Phase 3 ask path (Go gRPC client + Ask over SSE)

**Spec**: .planning/specs/go-grpc-client.md, .planning/specs/ask-sse.md
**Epic**: phase-3-query-and-ui (features 1 and 4)
**Created**: 2026-11-12
**Status**: done (merge 55797cb)

Stack: Go center service (`services/center`, `go test -race`), the compose e2e (`scripts/e2e.sh`, `services/center/e2e`, `e2e` tag), the `integration` tag. No Kotlin or Next.js; the spartan layering maps to Go's existing one: `ask.Handlers` → `ask.Service` → consumer-side `Store`/`Asker` interfaces → `store/sqlite` and the `ragclient` adapter (same shape as `upload` → `storage/minio`).

**Workspace and delivery:**
- One PR, `feature/phase-3-ask`, worktree `.worktrees/phase-3-ask` from `origin/main` (`957fac0`). Symlink `.planning` into it; never `git add` it.
- The uncommitted PRD rev 3 on `main` moves into this branch as task 0 (with the `[go.ask]` follow-up), so `main` stays clean.
- Feature 1 lands first (phases 1-3) and is usable alone; feature 4 builds on it (phases 4-7).

**Conventions (from Phase 2):**
- Tests first for every logic task (red, then green), outcome fakes, and failure messages that name the invariant, e.g. `selection had no INDEXED document but Asker was called: an empty document_ids searches everything`.
- `deploy/*.toml` and `config.toml` hold credentials: the owner approves each edit to them (task 3), and the agent never prints them.

---

## Architecture

### Components

| Component | Type | Purpose | Spec |
|---|---|---|---|
| `ragv1` stubs | Generated code | Go types + client for `rag.v1.RagEngineService` | F1 R1 |
| `ragclient.Client` | Adapter (like `storage/minio`) | Lazy dial; `AskStream` iterator; deadline; status-code → sentinel mapping | F1 R3, R4 |
| `domain.ErrInvalidQuery`, `domain.ErrRAGUnavailable`, `domain.Source`, `domain.UploadRef` | Domain | Shared sentinels and types; no gRPC import above the adapter | F1 R4, F4 R4 |
| `sqlite.Store.ResolveUploads` | Repository method | One join query: upload id → (hash, document status) | F4 R4 |
| `ask.Service` | Business logic | Validation (D4), resolution and `INDEXED` filter (D1), short-circuit decision | F4 R3, R4, R6 |
| `ask.Handlers` + SSE writer | HTTP | Decode, 400s, SSE events, error mapping, disconnect, shutdown, log line | F4 R5, R7-R9, R12 |
| Config | Config | `[rag_grpc].host`, `[go.ask].deadline`, Go parses `[rag].max_query_chars`, `[rag].max_document_ids` | F1 R2, F4 R11 |

Layer rule: `ask` imports `domain` only (plus its own interfaces). Only `ragclient` imports `google.golang.org/grpc` and `ragv1`; only `store/sqlite` runs SQL. `cmd/api/main.go` wires them.

### New files

| File | Location | Purpose |
|---|---|---|
| `go.mod`, `go.sum` | `services/center/tools/` | Separate tool modfile pinning `buf`, `protoc-gen-go`, `protoc-gen-go-grpc` (see Deviation) |
| `buf.yaml`, `buf.gen.yaml` | `protos/` | buf module + managed-mode `go_package` (`center-service/internal/gen/ragv1`); `rag.proto` untouched |
| `rag.pb.go`, `rag_grpc.pb.go` | `services/center/internal/gen/ragv1/` | Generated, committed |
| `source.go` | `services/center/internal/domain/` | `Source`, `UploadRef` |
| `client.go` | `services/center/internal/ragclient/` | The adapter |
| `client_test.go`, `fakeserver_test.go` | `services/center/internal/ragclient/` | `bufconn` unit tests |
| `client_integration_test.go` | `services/center/internal/ragclient/` | `integration` tag, real `rag.server` |
| `ask_store.go`, `ask_store_test.go` | `services/center/internal/store/sqlite/` | `ResolveUploads` |
| `service.go`, `service_test.go`, `fakes_test.go` | `services/center/internal/ask/` | Validation, resolution |
| `noanswer.go`, `noanswer_test.go` | `services/center/internal/ask/` | `NoRelevantAnswer` const + drift test (D1a) |
| `sse.go`, `sse_test.go` | `services/center/internal/ask/` | Event writer (JSON one-line `data:`, flush) |
| `handlers.go`, `handlers_test.go` | `services/center/internal/ask/` | `POST /ask` |
| `ask_test.go` | `services/center/e2e/` | Three no-Groq e2e subtests |
| `phase3-ask.md` | `services/center/docs/` | Manual runbook (Groq-backed checks) |

### Files to change

| File | What changes | Why |
|---|---|---|
| `docs/rag-poc-prd.md` | Commit rev 3; add `[go.ask].deadline` to 4.5; Phase 3 "`call_timeout` per call" → "`[go.ask].deadline` per ask" | F1 D1 note |
| `Makefile` | `grpc-generate` also runs `go tool -modfile=tools/go.mod buf generate`; `test-integration` adds the `ragclient` package with `RAG_GRPC_ADDR` | F1 R1, R6 |
| `services/center/go.mod`, `go.sum` | `google.golang.org/grpc`, `google.golang.org/protobuf` | F1 |
| `services/center/internal/config/config.go`, `config_test.go` | New fields + validation | F1 R2, F4 R11 |
| `config.toml`, `deploy/config.compose.toml`, `deploy/config.e2e.toml` | `[rag_grpc].host`, `[go.ask].deadline` (owner-approved) | F1 R2 |
| `services/center/internal/domain/errors.go` | Two sentinels | F1 R4 |
| `services/center/internal/httpapi/routes.go` | `POST /ask` | F4 R1 |
| `services/center/cmd/api/main.go` | Build/close the client; ask shutdown context via `server.RegisterOnShutdown`; pass limits | F1 R5, F4 R9 |
| `services/center/e2e/e2e_test.go` | Register the three ask subtests in `TestPhase0` | F4 D5 |
| `scripts/e2e.sh` | Three `SCENARIOS` entries | F4 D5 |

### Deviation from the spec (accepted by the owner, 2026-11-12)

F1 D2 says the tools are pinned "in `services/center/go.mod`". `buf` pulls a large dependency tree, and the Dockerfile runs `go mod download` on `go.mod`, so every image build would download it. The plan pins the tools in a separate modfile, `services/center/tools/go.mod`, run as `go tool -modfile=tools/go.mod buf ...`. Same "install nothing" result, and the service module and images stay lean.

---

## Tasks

Each task is one commit (message prefix in brackets). Max 3 files except where noted.

### Phase 0: workspace

| # | Task | Files | Verify |
|---|---|---|---|
| 0 | Create the worktree and `.planning` symlink. Commit PRD rev 3 plus the `[go.ask]` follow-up. [docs] | `docs/rag-poc-prd.md` | Copy the PRD into the worktree, commit, compare (`cmp`) with the main checkout's copy, then `git stash` it on `main` (not `git checkout`); `git diff origin/main` in the worktree shows only the PRD |

### Phase 1: stubs (F1 R1)

| # | Task | Files | Verify |
|---|---|---|---|
| 1 | Tool modfile with `go get -tool -modfile=tools/go.mod` for buf, protoc-gen-go, protoc-gen-go-grpc (pinned versions); `protos/buf.yaml` + `buf.gen.yaml` (managed mode, local plugins via `go tool`); Makefile Go step. [build] | `services/center/tools/go.mod` (+`go.sum`), `protos/buf.gen.yaml` (+`buf.yaml`), `Makefile` | `make grpc-generate` runs with nothing installed beyond Go and uv; Python stubs unchanged (`git diff services/rag-service/src/generated` empty) |
| 2 | Generate and commit the Go stubs; add grpc/protobuf to the service `go.mod`. [build] | `internal/gen/ragv1/*.pb.go`, `go.mod`, `go.sum` | `go build ./...`; second `make grpc-generate` leaves no diff |

### Phase 2: config (F1 R2, F4 R11)

| # | Task | Files | Verify |
|---|---|---|---|
| 3 | **Owner-approved.** Add `host` to `[rag_grpc]` (`localhost` / `rag-server`) and `[go.ask] deadline="3m"` to the three config files. Go only records unknown keys (`md.Undecoded()`), so this lands before the code safely. Show the owner the exact diff hunk per file, never the whole file. [config] | `config.toml`, `deploy/config.compose.toml`, `deploy/config.e2e.toml` | `go test ./internal/config` still green |
| 4 | Tests first, then fields: `RAGGRPCConfig.Host`, `GoConfig.Ask.Deadline`, `RAGConfig.MaxQueryChars`, `RAGConfig.MaxDocumentIDs`; `Validate` rejects empty host, missing/zero deadline, `deadline <= call_timeout`, limits `< 1`. Existing tests that load the real files assert the new values. [config] | `internal/config/config.go`, `config_test.go` | `go test ./internal/config`; `UnknownKeys` no longer lists the four keys |

### Phase 3: gRPC client (F1 R3-R6)

| # | Task | Files | Verify |
|---|---|---|---|
| 5 | Domain: `ErrInvalidQuery`, `ErrRAGUnavailable`; `Source{Hash, Filename, Snippet, Score}`; `UploadRef{UploadID, Hash, DocStatus}`. [domain] | `internal/domain/errors.go`, `internal/domain/source.go` | `go build ./...` |
| 6 | Red: `bufconn` fake `RagEngineService` (scripted messages, scripted status, records request and observes its stream ctx) and the unit tests from the F1 spec (happy path + field mapping, request pass-through, 5 status codes, error after deltas, early break, caller cancel → `context.Canceled`, deadline, unreachable address). Client has a test-only dial option for `bufconn`. [test] | `internal/ragclient/fakeserver_test.go`, `client_test.go` | Tests compile against a stub `client.go` and fail |
| 7 | Green: `New` (lazy `grpc.NewClient`, insecure creds), `Close`, `AskStream` iterator (`context.WithTimeout` + `defer cancel`, error yielded once and last, nothing after a `false` from `yield`), status mapping. [feat] | `internal/ragclient/client.go` | `go test -race ./internal/ragclient`; `archtest` passes |
| 8 | Integration test (`integration` tag, skips when `RAG_GRPC_ADDR` unset): empty query → `ErrInvalidQuery`. Makefile `test-integration` adds it. [test] | `internal/ragclient/client_integration_test.go`, `Makefile` | `make test-integration` with a local `rag.server` (any `GROQ_API_KEY`) passes; no Groq call in the Python log |

### Phase 4: resolution query (F4 R4)

| # | Task | Files | Verify |
|---|---|---|---|
| 9 | Red, then green: `ResolveUploads(ctx, ids) ([]domain.UploadRef, error)`, the spec's `LEFT JOIN` query; ids absent from the result are not returned (caller treats them as unknown). Empty `ids` returns nothing without a query. Tests on real SQLite (`testutil`): hashed + `INDEXED`, hashed + `PROCESSING`, not hashed, unknown, two uploads with one hash. [feat] | `internal/store/sqlite/ask_store.go`, `ask_store_test.go` | `go test -race ./internal/store/sqlite` |

### Phase 5: ask service (F4 R3, R4, R6, D1a)

| # | Task | Files | Verify |
|---|---|---|---|
| 10 | `NoRelevantAnswer` const + drift test reading `../../../rag-service/src/rag/query/service.py` and matching `NO_RELEVANT_ANSWER = "..."` (fails, not skips, if the file or line is missing). [feat] | `internal/ask/noanswer.go`, `noanswer_test.go` | Test passes; editing the Python string locally makes it fail (then restore from a copy, never `git checkout`) |
| 11 | Red, then green: `Service.Prepare(ctx, question, uploadIDs) (Plan, error)` returning either `ShortCircuit` or the deduped `INDEXED` hashes; typed validation errors (`ErrBadRequest` wrapping a user-facing message) for every R3 rule; store error → internal. Fake store with row state. Edge cases E1-E6. [feat] | `internal/ask/service.go`, `service_test.go`, `fakes_test.go` | `go test -race ./internal/ask` |

### Phase 6: HTTP + SSE (F4 R1, R5, R7-R9, R12)

| # | Task | Files | Verify |
|---|---|---|---|
| 12 | SSE writer: `event:` + one-line JSON `data:` + blank line, flush each event; headers `text/event-stream`, `no-cache`, `X-Accel-Buffering: no`. Tests: exact bytes, JSON with newlines in text stays one line. [feat] | `internal/ask/sse.go`, `sse_test.go` | `go test ./internal/ask` |
| 13 | Red, then green: `Handlers.Ask` with `MaxBytesReader(64 KB)` + `DisallowUnknownFields`, 400/500 before headers, then the stream: message 1 → `sources` (`filename`, `snippet`, `score` only), later → `delta` (skip empty), end → `done`; R7 error mapping with fixed messages; short-circuit body R6; disconnect (`context.Canceled` from the request ctx) writes nothing; shutdown ctx → `UNAVAILABLE` "server shutting down"; one `slog` line without question/snippet/answer text. Fake `Asker` records its ctx. Edge cases E7-E13. [feat] | `internal/ask/handlers.go`, `handlers_test.go` (+ `fakes_test.go`) | `go test -race ./internal/ask`; assert no hash string appears in any response body |
| 14 | Wire: route `POST /ask`; `main.go` builds `ragclient` (close after `server.Serve` returns), an ask context cancelled in `server.RegisterOnShutdown`, passes limits from config. A main test checks shutdown with an open stream returns well under 10 s (fake asker that blocks until ctx ends). [feat] | `internal/httpapi/routes.go`, `cmd/api/main.go`, `cmd/api/main_test.go` | `go test -race ./...`; local run: `curl -X POST /ask` with `{}` gives 400 |

### Phase 7: proof (F4 D5, F1/F4 regression)

| # | Task | Files | Verify |
|---|---|---|---|
| 15 | e2e subtests in `TestPhase0`, script entries: `indexed ask_validation` (empty question → 400; unknown id → 400), `failed-permanent ask_short_circuit` (upload, wait `FAILED`, ask with its id → exact R6 stream), `indexed ask_unavailable` (no `rag-server` in e2e, ask over all → `event: error` `UNAVAILABLE` within `[go.ask].deadline`). [test] | `e2e/ask_test.go`, `e2e/e2e_test.go`, `scripts/e2e.sh` | `make e2e` 11/11; `make e2e SCENARIOS="ask_validation ask_short_circuit ask_unavailable"` |
| 16 | Runbook with exact commands (compose, `GROQ_API_KEY="$GROQ"` inline, public docs only): stream with `curl -N`, filter by `upload_ids`, disconnect shows "answer stream ended early" in Python logs, Groq unreachable and Ollama stopped → `UNAVAILABLE`, SIGTERM with an open stream. Run it once; record results in Build notes. [docs] | `services/center/docs/phase3-ask.md` | All runbook checks pass live |
| 17 | Acceptance: `go test -race ./...`, `make e2e`, `make e2e-faults`, `make test-integration`, regenerate stubs → no diff; review rounds (phase-reviewer) until PASS; push; owner opens the PR. No commit unless review fixes. | — | All green, recorded in Build notes |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---|---|---|
| A | 1-2, 3-4, 5 | Stubs, config and domain touch separate files |
| B | 9, 10, 12 | Store query, drift const and SSE writer are independent once 5 is done |

| Sequential | Depends on | Why |
|---|---|---|
| 4 | 3 | Real-file config tests need the keys present |
| 6-7 | 2, 4, 5 | Client needs stubs, config and sentinels |
| 8 | 7 | Uses the client |
| 11 | 9, 10 | Service uses `ResolveUploads` shape and the const |
| 13 | 7 (via interface only), 11, 12 | Handler streams via `Asker` and writes with `sse` |
| 14 | 7, 13 | Wiring needs both real pieces |
| 15-16 | 14 | Need the running endpoint |
| 17 | all | Final gate |

Being one agent in one worktree, run sequentially in task order; the groups only show what may reorder.

---

## Testing plan (traced to spec)

| Layer | Tests | Spec |
|---|---|---|
| Data | `ResolveUploads`: INDEXED, PROCESSING, unhashed, unknown, duplicate hash (task 9) | F4 R4, E4-E6 |
| Config | New keys loaded; each rejection (task 4) | F1 R2, E11; F4 R11 |
| Adapter | bufconn: mapping, pass-through, 5 codes, error after deltas, early break, caller cancel, deadline, unreachable (task 6); real wire empty query (task 8) | F1 R3, R4, E1-E10 |
| Business logic | Every R3 rule, INDEXED filter, dedupe, short-circuit, store error (task 11); drift (task 10) | F4 R3, R4, R6, E1-E6, E14 |
| HTTP | Exact stream bytes, error codes, no hash leak, disconnect, shutdown, log line (tasks 12-14) | F4 R5, R7-R9, R12, E7-E13 |
| e2e | validation, short-circuit, unavailable (task 15) | F4 D5, E1, E3, E4, E8 |
| Manual | Groq-backed checks (task 16) | F4 Goal, E9, E10, E11 |
| Regression | `make e2e`, `make e2e-faults`, `archtest`, stub regen no diff (task 17) | Both specs |

UI tests: not applicable (no UI in these features).

---

## Risks

- **buf managed mode + local plugins through `go tool`.** If buf v2's `local:` list form does not work with `go tool`, fall back to `go build -modfile=tools/go.mod -o bin/` for the two plugins and point `local:` at the binaries. Decide in task 1, record in Build notes.
- **gRPC DNS in e2e.** `rag-server` is not started in e2e, so the dial target does not resolve. With default (non wait-for-ready) calls this fails fast with `UNAVAILABLE`; task 15 asserts it arrives well within the deadline.
- **Drift test path.** It reads a file outside the Go module; it runs on the host only (the e2e image compiles only `./e2e`).
- **Shutdown ordering.** `RegisterOnShutdown` hooks run in their own goroutine; the main test (task 14) proves streams end before `Shutdown`'s 10 s.

## Build notes

Built 2026-11-15 in `.worktrees/phase-3-ask` on `feature/phase-3-ask` (from `957fac0`).

**Deviations**
- Tasks 3+4 are one commit (`1599e81`), and so are tasks 6+7 (`efe4d68`). The config tests reject unmodelled keys and red-only commits would break bisect, so every commit stays green.
- Task 3 touched 5 files, not 3: `deploy/config.faults.toml` and `config.faults-blackhole.toml` are Go-loaded too (owner-approved).
- `ragclient.Message` is an alias of the new `domain.AnswerPart`, so `ask` imports `domain` only (spec F1 R3 / API Changes to amend).
- `httpapi.NewRouter` takes `askHandler http.HandlerFunc` (review round 1).
- Risk 1 resolved: buf v2 `local: ["go", "tool", ...]` works when buf runs from `services/center/tools` (`cd tools && go tool buf generate ../../../protos --template ...`); `out` is relative to that dir. Pins: buf v1.74.0 (v1.75 needs an unreleased protobuf), protoc-gen-go v1.36.12, protoc-gen-go-grpc v1.6.2; service module grpc v1.80.0.

**Results**
- `go test -race ./...` green; archtest green; stub regen leaves no diff.
- `make e2e` 11/11 (ask_unavailable 3 s); `make e2e-faults` 5/5.
- `make test-integration`: real-wire `TestAskStreamRealServerRejectsEmptyQuery` PASS against a live rag.server (throwaway project `ragpoc-p3int`, no Groq call).
- Runbook `services/center/docs/phase3-ask.md`: all 6 checks PASS live (project `ragpoc-p3ask`, public corpus only); results table in the doc.
- Mutations killed: caller-cancel mapping, RPC cancel on break (needed a 1 h deadline in the test first: the 5 s deadline was masking it), RESOURCE_EXHAUSTED, ignoring yield=false, hash mapping, Python NO_RELEVANT_ANSWER drift, RegisterOnShutdown, handler write-failure stop, empty-stream INTERNAL.
- Review: round 1 PASS with 2 MEDIUM test gaps + LOWs, fixed in `4a4431b`.
- Review round 2 PASS; its one LOW (a context assertion that could not fail) fixed in `8873476`.

**Lessons**
- A Docker credential-helper hang (`error getting credentials - err: signal: terminated`) looks like a registry timeout; a manual `docker pull` by the owner cleared it.
- `rag-server` has no compose healthcheck: `up --wait` returns before it serves, and the first ask after a restart gets `connection refused` (UNAVAILABLE); the next reconnects (E2 holds). Groq streams a long answer in about 1 s, so disconnect/SIGTERM checks need sub-second cutoffs.
- The Ollama app's quit dialog cancels `osascript quit`; use `pkill`.

**Follow-ups (not in this branch)**
- ~~Compose healthcheck for `rag-server`~~ done in `3bd34bd` (python socket probe on 50051; 3 recreate-then-ask rounds reached Python on the first ask; runbook `rag_ready` workaround removed).
- ~~Python config: `rag_grpc.host` known key~~ done (see the next commit after `3bd34bd`). Miss: the plain Python suite (`uv run pytest`) was never run in acceptance, so `test_loads_the_repo_config` was red from `1599e81` until this fix. The deploy-config test now also asserts no unknown keys. Acceptance must run `make test` (Go + Python), not only the Go suites.
- `ResolveUploads` ignores `upload_intent.status`; safe today because EXPIRED/FAILED intents never get a hash.
