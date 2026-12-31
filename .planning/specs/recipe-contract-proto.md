# Spec: Recipe contract proto (spec and codegen)

**Created**: 2026-12-16
**Status**: done (merge 49af546)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-recipe-contracts`, feature 1
**Source**: `docs/rag-eval-prd.md` rev 3.1: S6, S23, S24 (contract side), section 6.4 (Gate P decisions)
**Size**: S (about 1 day)

---

## Problem

Analytics (slice 1b) has to query a recipe with an explicit `k` and `min_score` and no LLM call, and has to ask a recipe which eval documents it has indexed. `RagEngineService` today offers only `Ask` and `AskStream`. Both call Groq, use a fixed `top_k = 5` and a fixed `min_score`, and search one collection with no namespace. Features 3 and 8 of the epic, and all of slice 1b, are written against a contract that does not exist yet.

## Goal

`protos/rag/v1/rag.proto` carries the slice 1a contract exactly as approved at Gate P:

- `Retrieve` and `IndexStatus` RPCs.
- A `Namespace` enum.
- `namespace` on `AskRequest` and `AskStreamRequest`.

The Python and Go stubs are regenerated and committed. The new RPCs return `UNIMPLEMENTED` until feature 8. A new `make proto-check` (lint plus a backward-compatibility check against `main`) runs inside `make test`, so later proto changes stay checked.

Measurable:

- `make proto-check` exits 0, and `make test` (which now runs it first) is green.
- A deliberate breaking edit (renumbering a field) makes `make proto-check` fail. This is seen once and recorded in the build notes.
- Calling `Retrieve` or `IndexStatus` on a running `rag.server` returns `UNIMPLEMENTED`. `Ask` and `AskStream` behave as before.

## User stories

- As the **analytics service** (slice 1b), I want a stable `Retrieve` / `IndexStatus` contract with generated stubs, so I can be built and tested against it before the recipe implements it.
- As a **feature 3 / feature 8 developer**, I want the `namespace` field and both RPCs in the generated code, so center can send `namespace=user` and the recipe can implement the handlers without another proto change.
- As **Ibrahim, the maintainer**, I want `make test` to fail on a breaking proto change, so a later slice (the slice 2 registry RPCs) cannot silently renumber or retype a field that a running center or analytics depends on.

---

## Requirements

### Must have

- **M1.** Add the proto diff below to `protos/rag/v1/rag.proto`. It is additive only: no existing field, message, RPC or field number changes.
- **M2.** `Namespace` enum with `NAMESPACE_UNSPECIFIED = 0`, `NAMESPACE_USER = 1`, `NAMESPACE_EVAL = 2`. `UNSPECIFIED` means `user`, and the doc comment says so (Gate P decision 1).
- **M3.** `namespace` is added to `AskRequest` and `AskStreamRequest` as field 5 on both.
- **M4.** `Retrieve(RetrieveRequest) returns (RetrieveResponse)`:
  - Request: `query`, `k`, `namespace`, `min_score`.
  - Response: `hits[] {rank, text, doc_hash, score}`.
  - Doc comments state: best first, rank from 1, no LLM call, `min_score` applied as given with `0` meaning no threshold and no fallback to `[rag].min_score`, and which inputs are `INVALID_ARGUMENT` (Gate P decision 3).
- **M5.** `IndexStatus(IndexStatusRequest) returns (IndexStatusResponse)`:
  - Request: `namespace`, `hashes[]`.
  - Response: `fingerprint` and `documents[] {hash, status, attempts, reason, retryable}`.
  - Status enum: `UNSPECIFIED` (never sent), `INDEXED`, `FAILED`, `NOT_INDEXED` (Gate P decision 2).
  - `reason` is a string that holds the status event's `reason` values.
  - Doc comments state the `hashes` cap (`[rag].max_document_ids`, Gate P decision 4), the empty-list probe and "`INDEXED` wins".
- **M6.** Run `make grpc-generate` and commit the regenerated `services/rag-service/src/generated/rag_pb2{,_grpc}.py`, `rag_pb2.pyi` and `services/center/internal/gen/ragv1/rag{,_grpc}.pb.go`. The `from generated import` rewrite still applies.
- **M7.** No hand-written handler code. `RagEngineServicer` inherits `UNIMPLEMENTED` for the new RPCs from the generated base class. The Go test fake already embeds `UnimplementedRagEngineServiceServer`.
- **M8.** New `make proto-check` target, also listed in `.PHONY`:
  - `buf lint` on `protos/` with the existing STANDARD rules.
  - `buf breaking` against the local `main` branch, `subdir=protos`.
  - It runs buf through `go tool` from `services/center/tools`, as `grpc-generate` does.
  - It works from a linked worktree, where `.git` is a file. It resolves the repository with `git rev-parse --git-common-dir` rather than a fixed `.git` path.
- **M9.** `make test` runs `proto-check` before the Go, Python and web suites.
- **M10.** The existing Go (`go test -race ./...`) and Python (`uv run pytest`) suites compile and pass unchanged.

### Nice to have

- **N1.** One line in `docs/architecture.md` (or wherever the recipe contract is described) that names the two new RPCs and says they return `UNIMPLEMENTED` until slice 1a feature 8. Skip it if no such section exists.

### Out of scope

- Handlers and all validation: `k` range, `max_k`, negative `min_score`, the `hashes` cap and unknown enum values. These are feature 8.
- Center setting `namespace=user` on `AskStreamRequest` (feature 3), and event `namespace` in the JSON schemas (feature 2).
- The fingerprint value and how it is computed (feature 4). This feature only adds the `fingerprint` string field.
- The registry RPCs (`Register`, `Heartbeat`), which are slice 2.
- Cleaning up the second `buf.yaml` at the repo root (`path: .`, no lint section). `proto-check` targets `protos/` explicitly, so it does not depend on that file. This is noted as a follow-up.
- CI. The repo has none, and `make test` is the gate.

---

## API changes: full `.proto` diff

Only additions are shown. Every existing line stays as it is.

```proto
service RagEngineService {
  rpc Ask (AskRequest) returns (AskResponse);
  rpc AskStream (AskStreamRequest) returns (stream AskStreamResponse);

  // Top-k chunks for a query, best first, with no LLM call (PRD S23, 6.4). INVALID_ARGUMENT for an
  // empty query, k outside [1, [rag].max_k], a negative min_score or an unknown namespace.
  rpc Retrieve (RetrieveRequest) returns (RetrieveResponse);

  // Index state of the given hashes in one namespace, plus the recipe's config fingerprint
  // (PRD S24, 6.4). An empty hashes list returns only the fingerprint: the reachability probe.
  // INVALID_ARGUMENT above [rag].max_document_ids hashes or for an unknown namespace.
  rpc IndexStatus (IndexStatusRequest) returns (IndexStatusResponse);
}

// Which index a call targets (PRD S6). Ingest and status events carry the strings "user" / "eval".
enum Namespace {
  // Treated as NAMESPACE_USER, so callers built before the field existed keep their behaviour.
  NAMESPACE_UNSPECIFIED = 0;
  NAMESPACE_USER = 1;
  NAMESPACE_EVAL = 2;
}

message AskRequest {
  // ... fields 1-4 unchanged ...
  // Index to search. Unspecified searches the user namespace.
  Namespace namespace = 5;
}

message AskStreamRequest {
  // ... fields 1-4 unchanged ...
  // Index to search. Unspecified searches the user namespace.
  Namespace namespace = 5;
}

message RetrieveRequest {
  string query = 1;
  // Number of hits wanted, from 1 to [rag].max_k.
  int32 k = 2;
  Namespace namespace = 3;
  // Hits scoring below this are dropped; 0 means no threshold. Applied as given: never replaced
  // by [rag].min_score, so a run's parameters are fully explicit (PRD S22).
  float min_score = 4;
}

message RetrieveResponse {
  // Best first; at most k, fewer when the index or min_score leaves fewer.
  repeated RetrieveHit hits = 1;
}

message RetrieveHit {
  // 1-based position in hits.
  int32 rank = 1;
  // The chunk text.
  string text = 2;
  // Content hash of the document the chunk came from.
  string doc_hash = 3;
  float score = 4;
}

message IndexStatusRequest {
  Namespace namespace = 1;
  // Content hashes to report on, at most [rag].max_document_ids.
  repeated string hashes = 2;
}

message IndexStatusResponse {
  // The recipe's config fingerprint (PRD 6.5).
  string fingerprint = 1;
  // One entry per requested hash, in request order (duplicates included).
  repeated DocumentState documents = 2;
}

enum DocumentStatus {
  // Never sent.
  DOCUMENT_STATUS_UNSPECIFIED = 0;
  // A registry row exists for (hash, namespace). Wins over any recorded failure.
  DOCUMENT_STATUS_INDEXED = 1;
  // The last attempt failed; attempts, reason and retryable are set.
  DOCUMENT_STATUS_FAILED = 2;
  // Neither: never received, still processing, or the event was lost.
  DOCUMENT_STATUS_NOT_INDEXED = 3;
}

message DocumentState {
  string hash = 1;
  DocumentStatus status = 2;
  // Set only when status is FAILED: the failed attempt's number, as carried in the ingest event.
  int32 attempts = 3;
  // Set only when status is FAILED: a status-event reason value from
  // contracts/events/status_event.schema.json, for example "CORRUPT_FILE".
  string reason = 4;
  // Set only when status is FAILED.
  bool retryable = 5;
}
```

### Request and response examples (proto3 JSON, as `grpcurl` shows them)

```json
// rag.v1.RagEngineService/Retrieve
{ "query": "What does chapter 2 cover?", "k": 10, "namespace": "NAMESPACE_EVAL", "minScore": 0 }
// response
{ "hits": [
  { "rank": 1, "text": "Chapter 2 covers ...", "docHash": "3f1c...e9", "score": 0.61 },
  { "rank": 2, "text": "...", "docHash": "a07b...12", "score": 0.48 }
] }

// rag.v1.RagEngineService/IndexStatus
{ "namespace": "NAMESPACE_EVAL", "hashes": ["3f1c...e9", "a07b...12"] }
// response
{ "fingerprint": "9c2e41b07d3a",
  "documents": [
    { "hash": "3f1c...e9", "status": "DOCUMENT_STATUS_INDEXED" },
    { "hash": "a07b...12", "status": "DOCUMENT_STATUS_FAILED",
      "attempts": 2, "reason": "DEPENDENCY_UNAVAILABLE", "retryable": true }
  ] }

// Probe: empty hashes
{ "namespace": "NAMESPACE_EVAL" }   ->   { "fingerprint": "9c2e41b07d3a" }
```

Until feature 8, both RPCs return `UNIMPLEMENTED`. The fingerprint value above is only an illustration; feature 4 defines it.

### Naming notes

- Names follow `buf lint` STANDARD: enum values carry the enum's prefix, and the zero value ends in `_UNSPECIFIED`.
- The status enum is `DocumentStatus` and the entry message is `DocumentState`. An enum called `IndexStatus` would share its name with the RPC, which reads badly in the generated Python (`rag_pb2.IndexStatus` beside `IndexStatusRequest`).
- Hit fields use the PRD's names (`doc_hash`, `score`, `text`), not `Source`'s (`document_id`, `similarity_score`, `snippet`). `Source` is an `Ask` answer citation. A `RetrieveHit` is a scoring record, and its `text` is the full chunk, not a snippet.

## Data model

None. No database or schema change.

## UI changes

None.

## Build changes

`Makefile` sketch. The plan fixes the exact form.

```make
proto-check:
	cd services/center/tools && go tool buf lint ../../../protos
	cd services/center/tools && go tool buf breaking ../../../protos \
		--against "$$(git rev-parse --path-format=absolute --git-common-dir)#branch=main,subdir=protos"

test: proto-check
	...existing recipe unchanged...
```

---

## Edge cases

1. **A renumbered or retyped field.** For example, `namespace` is made field 4 on one request, or `k` becomes `int64`. `buf breaking` against `main` fails, and `make test` stops before any suite runs. This is the main guard against a running center or analytics silently reading garbage.
2. **An old center sends `AskStreamRequest` without `namespace`.** Feature 3 is not deployed yet. The field decodes as `NAMESPACE_UNSPECIFIED (0)`, which the contract defines as `user`, so user `/ask` behaves exactly as today. A test pins the zero default.
3. **A newer peer sends an enum number this build does not know.** For example `namespace = 7`. proto3 enums are open: Python gets the int `7` and Go gets `Namespace(7)`, with no decode error. The contract comment says unknown namespaces are `INVALID_ARGUMENT`, and feature 8 enforces it. This feature must not add a decode-time check.
4. **Analytics calls `Retrieve` or `IndexStatus` on a recipe without feature 8,** or on an older image. It gets `UNIMPLEMENTED`, not `UNAVAILABLE`, so analytics can tell "old recipe" from "down" (epic risk "Old consumer, new event").
5. **The Python import rewrite after regeneration.** protoc writes `import rag_pb2 as rag__pb2`. The `sed` in `grpc-generate` must still rewrite it to `from generated import`. The existing `test_generated.py` guard covers this, and a regenerated file without the rewrite fails it.
6. **`proto-check` run from a linked worktree.** There `.git` is a file, not a directory, so a fixed `.git#branch=main` input fails. M8 requires resolving the common git dir, and the build verifies the check from a worktree.
7. **No local `main` branch.** For example, a fresh clone of a feature branch only. `buf breaking` fails with a ref-not-found error and `make test` stops. This is accepted, because the owner always has `main` locally. The plan should make the failure message point at `git fetch origin main:main`.
8. **Generator drift.** The committed stubs are regenerated with the pinned tools: `buf`, `protoc-gen-go` and `protoc-gen-go-grpc` from `services/center/tools/go.mod`, and `grpcio-tools` from the uv lock. The diff of generated files should touch only what the new messages need. A version-header-only churn in unrelated files is a sign the wrong tool versions ran.
9. **gRPC reflection.** `rag.server` enables reflection on the service name, and the new methods appear automatically. `grpcurl list` showing `Retrieve` and `IndexStatus` is a cheap live check.

## Testing criteria

Gate T: this list needs Ibrahim's approval before any test code is written. Every test is seen failing before the regenerated stubs make it pass.

### Python (`services/rag-service/tests/test_generated.py` unless noted)

| # | Test | Fails before codegen because |
|---|---|---|
| T1 | The service descriptor has methods `Ask`, `AskStream`, `Retrieve` and `IndexStatus`, with the request and response types above | `Retrieve` and `IndexStatus` are missing |
| T2 | `Namespace` has exactly `NAMESPACE_UNSPECIFIED=0`, `NAMESPACE_USER=1`, `NAMESPACE_EVAL=2` | enum missing |
| T3 | `AskRequest` and `AskStreamRequest` have `namespace` as field number 5 of type `Namespace`, and a request built without it reads `NAMESPACE_UNSPECIFIED` (edge case 2) | field missing |
| T4 | A `RetrieveRequest(query, k=10, namespace=EVAL, min_score=0.0)` and a `RetrieveResponse` with two hits survive `SerializeToString` / `FromString` with every field intact | messages missing |
| T5 | `DocumentStatus` has exactly `UNSPECIFIED=0`, `INDEXED=1`, `FAILED=2`, `NOT_INDEXED=3`, and an `IndexStatusResponse` with one `INDEXED` and one `FAILED` entry (with `attempts`, `reason`, `retryable`) round-trips | messages missing |
| T6 | An unknown enum number (`namespace=7`) on a parsed `RetrieveRequest` survives decode as int 7, with no exception (edge case 3) | message missing |
| T7 | (`test_grpc_server.py`) On an in-process `serve(...)` server, `Retrieve` and `IndexStatus` return `StatusCode.UNIMPLEMENTED`, and an existing `Ask` test still passes (edge case 4) | stub has no such method |

### Go

| # | Test |
|---|---|
| T8 | The existing `internal/ragclient` suite, including `fakeserver_test.go` with its embedded `UnimplementedRagEngineServiceServer`, compiles and passes against the regenerated stubs. No new Go test is added: center uses none of the new symbols until feature 3. |

### Build / contract

| # | Check |
|---|---|
| T9 | `make proto-check` exits 0 on the finished change. |
| T10 | Mutation, seen once and recorded in the build notes: renumber `AskRequest.document_ids` from 4 to 6 in a scratch copy, and `make proto-check` fails with a `buf breaking` field-number error. Then restore from the copy, not with `git checkout`. |
| T11 | `make proto-check` passes from a linked worktree (edge case 6). |
| T12 | `make test` is fully green, with `proto-check` running first. |
| T13 | Live, nice to check: with `rag.server` up, `grpcurl -plaintext localhost:<port> list rag.v1.RagEngineService` shows all four methods. |

## Dependencies

- `buf` 1.74.0 and both Go protoc plugins, already pinned in `services/center/tools/go.mod`.
- `grpcio-tools` in the rag-service uv environment, already used by `make grpc-generate`.
- A local `main` branch, which `buf breaking` uses as its baseline.
- Nothing in the epic. Features 2 and 4 can run alongside this one. Features 3 (the `/ask` part) and 8 wait on this feature's codegen.

## Agent defaults (open for veto)

| # | Default | Why |
|---|---|---|
| A1 | `int32` for `k`, `rank` and `attempts` | Negative `k` arrives as a value feature 8 can reject with a clear `INVALID_ARGUMENT`. `uint32` would make it wrap or vanish. It matches `attempts` in the events (JSON integer). |
| A2 | Enum `DocumentStatus`, entry message `DocumentState`, field `status` | Keeps the PRD's field name `status` and avoids an enum named like the RPC (see Naming notes). |
| A3 | `documents` in request order, one per requested hash, duplicates included | Analytics can zip the response with its request. Dedup would force a map lookup on the client and hide a client bug. |
| A4 | `namespace` is field 5 on both `Ask*` requests | It is the next free number on each. The same number on both keeps the two requests parallel. |
| A5 | No servicer overrides for the new RPCs | The generated base already returns `UNIMPLEMENTED`. A hand-written stub would be code that feature 8 deletes. |
| A6 | `float` for `min_score` and `score` | It matches `Source.similarity_score`. Qdrant cosine scores need no more precision. |

## Gate 1 checklist

- [x] Problem is clearly stated
- [x] Goal is specific and measurable (`proto-check` and `make test` green, mutation seen failing, `UNIMPLEMENTED` live)
- [x] At least one user story
- [x] Requirements split into must, nice and out of scope
- [x] Out-of-scope section exists
- [x] Data model: not applicable (no DB change)
- [x] API: names follow `buf lint` STANDARD; request and response examples included; the JSON is proto3 JSON (camelCase) as `grpcurl` shows it, not the project's snake_case HTTP convention, which does not apply to gRPC
- [x] Edge cases: 9
- [x] Testing criteria for the happy path (T1, T4, T5, T9, T12) and edge cases (T3, T6, T7, T10, T11)
- [x] Dependencies listed
