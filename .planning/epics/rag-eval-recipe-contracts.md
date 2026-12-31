# Epic: rag-eval-recipe-contracts

**Created**: 2026-12-16
**Status**: done (features 1-9 merged into rag_eval, last 368700f)
**Owner**: Muhammad Ibrahim
**Source**: `docs/rag-eval-prd.md` rev 3.1, slice 1a ("Recipe contracts")

> Updated 2026-12-16: all open questions decided; see the Decisions section. PRD now rev 3.1.

---

## Why

Analytics (slice 1b) must index the eval corpus into a recipe and query it with explicit `k` and `min_score`, without touching user documents and without calling the LLM. Today the recipe has one fixed collection (`pdf-fixed`), a registry keyed on `hash` only, no failure record, no `Retrieve` or `IndexStatus` RPC, and center would apply an eval status event to a user document with the same hash. This epic adds the `user` / `eval` namespace end to end (events, Python registry and collections, gRPC contract, center), the config fingerprint, and the two new RPCs, so slice 1b can be built on a stable contract.

PRD items in scope: S16 (recipe side only), S17, S18, S21, S22, S23, S24; challenges C1 to C3; sections 6.3, 6.4, 6.5; the slice 1a rows of section 10.

---

## Success Criteria

From the slice 1a acceptance line (PRD section 11):

- [x] `rag.tools.ingest_file --namespace eval <file>` indexes the file into the recipe's eval collection (`<prefix>-<fingerprint>-eval`), and `IndexStatus(eval, [hash])` reports `INDEXED` while `IndexStatus(user, [hash])` reports `NOT_INDEXED`.
- [x] `Retrieve(query, k=10, namespace=eval, min_score=0)` returns the top 10 hits (rank from 1, best first, with `text`, `doc_hash`, `score`), makes no LLM call, and rejects `k < 1` or `k > max_k` with `INVALID_ARGUMENT`.
- [ ] The existing e2e suite (`make e2e`, and `make e2e-faults`) stays green, with existing user documents still found through the `pdf-fixed` alias (no re-index). *Open (2026-12-31): e2e and e2e-faults green during #7 and #8, but the real-data `pdf-fixed` alias check (collection-namespace task 11) was never run and no `make e2e-faults` run is recorded after #9.*
- [ ] Every slice 1a row in PRD section 10 has at least one test that was seen failing before the code that makes it pass (PRD section 0, item 4). *Open (2026-12-31): every row maps to a test (Notes), but the red step is only claimed in the plans' TDD records; owner to accept or not.*
- [x] Center XACKs `namespace=eval` status events without touching its DB, and `/ask` sends `namespace=user` to the default recipe.

---

## Features

| # | Feature | Status | Spec | Plan | Depends On | Effort |
|---|---------|--------|------|------|------------|--------|
| 1 | Recipe contract proto: spec and codegen | done (49af546) | `.planning/specs/recipe-contract-proto.md` | `.planning/plans/recipe-contract-proto.md` | — | S (1 d) |
| 2 | Event `namespace`: schemas, fixtures, Go and Python codecs | done (f75c52b) | `.planning/specs/event-namespace.md` | `.planning/plans/event-namespace.md` | — | S (1 d) |
| 3 | Center: skip eval status events, `/ask` sends `namespace=user` | done (cf7229b) | `.planning/specs/center-eval-skip.md` | `.planning/plans/center-eval-skip.md` | #1, #2 | S (1 d) |
| 4 | Config fingerprint and `CHUNKER_VERSION` | done (74167aa) | `.planning/specs/config-fingerprint.md` | `.planning/plans/config-fingerprint.md` | — | S (1 d) |
| 5 | Python registry on `(hash, namespace)`, failure record, `pdf-fixed.db` migration | done (d4afef3) | `.planning/specs/registry-namespace.md` | `.planning/plans/registry-namespace.md` | #2, #4 | M (2 d) |
| 6 | Collections per namespace, `pdf-fixed` alias, startup check | done (c55290d) | `.planning/specs/collection-namespace.md` | `.planning/plans/collection-namespace.md` | #4, #5 | M (2 d) |
| 7 | Consumer namespace routing and failure-record writes | done (b99e9d4) | `.planning/specs/consumer-namespace.md` | `.planning/plans/consumer-namespace.md` | #2, #5, #6 | M (2 d) |
| 8 | `Retrieve` and `IndexStatus` handlers, `max_k`, `namespace` on `Ask*` | done (071528c) | `.planning/specs/retrieve-index-status.md` | `.planning/plans/retrieve-index-status.md` | #1, #5, #6 | M (2–3 d) |
| 9 | Tools (`ingest_file --namespace`, `reset_index`, old eval) and slice 1a e2e acceptance | done (368700f) | `.planning/specs/eval-tools-acceptance.md` | `.planning/plans/eval-tools-acceptance.md` | #3, #7, #8 | S (1–2 d) |

Effort: S = about 1 day, M = 2–3 days. Total about 13–15 days.

Suggested order for one developer: 1 (spec and codegen), 2, 4, 3, 5, 6, 7, 8, 9. Features 2 and 4 do not depend on #1 and can run alongside it.

### Gates

- **Gate P (proto design review, PRD 6.4):** passed as a design decision on 2026-12-16 (decisions 1–4 below). Feature 1's spec still carries the full `.proto` diff. Features 3 (the `/ask` part) and 8 are no longer blocked on design decisions; they wait only on feature 1's spec and codegen.
- **Gate T (test-case list, PRD section 0 item 4):** process approved by Ibrahim on 2026-12-16, unchanged. Every feature spec carries its test-case list, including the section 10 rows it owns (table below). Ibrahim approves the list before test code is written. Tests are seen failing first and are never weakened to get green.
- **Design discipline (PRD section 0 item 5):** every spec that adds a write path (features 5, 6, 7) states where a process can die, what state it leaves and what repairs it.

---

## Feature Briefs

### Feature 1: Recipe contract proto: spec and codegen

Add to `protos/rag/v1/rag.proto`, additively: `rpc Retrieve(RetrieveRequest) returns (RetrieveResponse)` with `query`, `k`, `namespace`, `min_score` in and `hits[] {rank, text, doc_hash, score}` out; `rpc IndexStatus(IndexStatusRequest) returns (IndexStatusResponse)` with `namespace`, `hashes[]` in and `fingerprint`, `documents[] {hash, status, attempts, reason, retryable}` out; and `namespace` on `AskRequest` and `AskStreamRequest` (new field numbers only, no renumbering). Gate P settled the representation questions on 2026-12-16 (namespace enum, status enum, `min_score` semantics, cap on `hashes`; decisions 1–4). The spec records them with the full `.proto` diff. Then run `make grpc-generate` for Python (`src/generated`) and Go (`center/internal/gen/ragv1`); the new RPCs return `UNIMPLEMENTED` until feature 8. Tests: `buf lint` passes, a backward-compatibility check against `main` (`buf breaking`) passes, and the existing Go and Python suites still compile and pass.

### Feature 2: Event `namespace`: schemas, fixtures, Go and Python codecs

Add optional `namespace` (`user | eval`, missing = `user`) to `contracts/events/ingest_event.schema.json` and `status_event.schema.json`, with fixtures for both namespaces and invalid fixtures for an unknown value. Python `IngestEvent` parses it (default `user`) and `StatusEvent` echoes it; Go `DecodeStatus` reads it (default `user`) and `StreamIngestionEvent` gains the field. The fixture tests on both sides (`tests/test_contracts.py`, `internal/events/fixtures_test.go`) list every fixture exhaustively, so the new files must be added to both lists. Tests: an old fixture without `namespace` still decodes as `user` on both sides.

### Feature 3: Center: skip eval status events, `/ask` sends `namespace=user`

High-risk correctness fix (S17). In `internal/status/handler.go`, after decode and before any store call, a `namespace=eval` event is logged and acked without calling `ApplyIndexed` or `ApplyFailed`. Without it, an eval `INDEXED` event for a hash that matches a `PROCESSING` user document at the same attempt marks the user document `INDEXED`, and an eval retryable `FAILED` inserts a phantom user outbox row. Second part (after feature 1's codegen): `internal/ragclient` sets `namespace=user` on every `AskStreamRequest` (S18). This must ship **before** anything can produce eval status events (feature 9's `ingest_file --namespace eval`, and slice 1b). Tests: the two section 10 center rows plus a store-spy test that the eval path makes zero store calls for both `INDEXED` and `FAILED`.

### Feature 4: Config fingerprint and `CHUNKER_VERSION`

A pure function computing the recipe fingerprint (PRD 6.5): canonical JSON (sorted keys, no whitespace) of `chunk_size`, `chunk_overlap`, `embedding_model`, `embedding_dim`, `query_instruction`, a `CHUNKER_VERSION` constant and the parser version; sha256 truncated to 12 hex characters. `k`, `top_k` and `min_score` are excluded (S22). A golden test pins the chunk output of a fixed input (pdf, md, txt) and fails unless `CHUNKER_VERSION` is bumped with it. The spec also records the fingerprint today's `config.toml` produces, because feature 6's alias depends on it, and states how a parser-version bump is rolled out for the default recipe.

### Feature 5: Python registry on `(hash, namespace)`, failure record, `pdf-fixed.db` migration

Rebuild `indexed_documents` with primary key `(hash, namespace)`; `exists`, `register`, `count` and `clear` take a namespace. Add a failure table keyed on `(hash, namespace)` with `attempts`, `reason`, `retryable`, `failed_at`; an upsert ignores a failure whose `attempts` is lower than the recorded one, and a later success leaves the failure row in place (readers apply "`INDEXED` wins"). Use the DB file layout from decision 8 (today `<db_dir>/<collection>.db`, next `<db_dir>/<prefix>-<fingerprint>.db`) and add an idempotent migration that moves existing `pdf-fixed.db` rows to `namespace=user` in one transaction. Crash windows to cover in the spec: migration dies midway (rerun is safe), failure write fails (no publish, entry stays pending).

### Feature 6: Collections per namespace, `pdf-fixed` alias, startup check

Collection names become `<prefix>-<fingerprint>-<namespace>`, created with `embedding_dim` and the `hash` payload index at startup by both processes and by `make run_migrations` (decision 10, PRD 6.5); creation tolerates "already exists" because the consumer and the server can race. A one-off alias step points the default recipe's `user` name at the existing `pdf-fixed` collection, so no user document is re-indexed (S21). Startup in both processes refuses to start if the `user` name resolves to no collection while the registry has `user` rows. Fresh installs (e2e, demo) have no `pdf-fixed` and need no alias; the spec covers both paths. Tests: the two "same bytes" / "two recipes" rows of section 10 at the adapter level (no point overwrite across collections, even with the deterministic `uuid5(hash:chunk_index)` ids).

### Feature 7: Consumer namespace routing and failure-record writes

`StreamConsumer` and `IngestService` pick the collection and the registry namespace from the event's `namespace`; the `exists` short-circuit becomes per namespace, so the same bytes in `user` and `eval` are both indexed. The consumer writes the failure record **before** publishing a `FAILED` status event, for job failures and for `POISON_MESSAGE`, and echoes `namespace` in every status event. If the failure write fails, nothing is published and the entry stays pending for reclaim (PRD section 10: "records a failure, dies before publishing"). Tests: same bytes in both namespaces, failure-then-publish order, a late failure for an older attempt is ignored, poison writes a non-retryable record.

### Feature 8: `Retrieve` and `IndexStatus` handlers, `max_k`, `namespace` on `Ask*`

Implement `Retrieve` on `RagEngineServicer` over `QueryService.retrieve` with an explicit `k` and `min_score` and no LLM call; add `[rag].max_k` (validated `>= 10`); `k < 1` or `k > max_k` → `INVALID_ARGUMENT`. Implement `IndexStatus`: per hash `INDEXED` (registry row), else `FAILED` with `attempts`, `reason`, `retryable` from the failure record, else `NOT_INDEXED`; it returns the recipe's fingerprint, and an empty `hashes` list is the reachability probe. `Ask` and `AskStream` honour `namespace` (empty = `user`); an unknown namespace is `INVALID_ARGUMENT`. Tests: the "`k > max_k`" row, `INDEXED` wins over a recorded failure, probe returns the fingerprint, Ask with no namespace still searches the `user` collection, negative `min_score` → `INVALID_ARGUMENT`, more than 100 `hashes` → `INVALID_ARGUMENT`.

### Feature 9: Tools and slice 1a e2e acceptance

`rag.tools.ingest_file` gains `--namespace {user,eval}` (default `user`), writes it into the ingest event, and its `--wait` matches the status event on `hash` and `namespace`. `reset_index` takes a namespace so a reset of `eval` cannot clear `user`. The old harness `evals/run_eval.py` is adapted to the new wiring (decision 14). An e2e scenario covers the acceptance line: ingest a file as `eval`, `Retrieve` top 10 with `min_score=0`, the same file as `user` stays separately indexed, and center's documents are untouched by the eval event.

---

## Section 10 failure rows mapped to features

Each row becomes at least one test (PRD section 0). Rows listed under slices 1b–1c that test recipe-side behaviour are included here, because the recipe code lands in this epic; analytics-side tests for them stay in `rag-eval-retrieval-e2e`.

| Section 10 row | Feature | Test (outline) |
|---|---|---|
| Eval status event reaches center | 3 | `namespace=eval` `INDEXED` and retryable `FAILED` against a `PROCESSING` user doc with the same hash and attempts: entry acked, zero store calls, user doc and outbox unchanged |
| Status event without `namespace` (old producer) | 2, 3 | Old fixture decodes as `user`; handler takes the normal CAS path |
| Same bytes ingested as `user` and `eval` | 5, 7, 9 | Two registry rows, two collections, each namespace reports `INDEXED`; e2e in #9 |
| Two recipes ingest the same document | 4, 6 | Two fingerprints give two collection names; upserting the same hash in both leaves both point sets intact |
| `Retrieve` with `k > max_k` | 8 | `k = max_k + 1` and `k = 0` → `INVALID_ARGUMENT`; `k = max_k` succeeds |
| Recipe records a failure, dies before publishing (1b row, recipe side) | 7 | Publisher that fails after the failure write: record present, entry unacked; `IndexStatus` reports `FAILED` |
| Late failure for an older attempt (1b row, recipe side) | 5 | Upsert `attempts=2`, then `attempts=1`: record keeps 2 |
| Non-retryable failure, `CORRUPT_FILE` / `POISON_MESSAGE` (1b row, recipe side) | 7, 8 | Record with `retryable=false`; `IndexStatus` returns it |

---

## Risks

- **Eval event corrupts user state (S17).** Until feature 3 ships, any eval status event can flip a user document or create a phantom outbox row. Mitigation: feature 3 lands before feature 9 enables `--namespace eval`; nothing else produces eval events in this epic.
- **Old consumer, new event.** Both schemas allow additional properties, so a Python consumer without feature 7 would ignore `namespace` and index an eval document into the user collection. Mitigation: deploy Python before any eval producer; slice 1b's analytics checks the fingerprint via `IndexStatus`, which an old recipe does not implement (`UNIMPLEMENTED`).
- **Alias fingerprint mismatch.** The alias holds only if the fingerprint computed for today's config is the one the alias was created for. Any change to the fingerprint inputs (including the parser version) before the alias step points `user` at a new, empty collection and user search silently returns nothing. Mitigation: feature 4 pins today's value in a test; feature 6's startup check refuses to start when `user` rows exist but the `user` name resolves to nothing.
- **Registry rebuild loses rows.** Changing the primary key needs a table rebuild in SQLite. Mitigation: one transaction, row count check before commit, idempotent rerun, a test on a copy of a populated DB.
- **Proto work delays the critical path.** Features 3 (part 2) and 8 wait on feature 1. Gate P passed on 2026-12-16, so the remaining wait is the spec and codegen. Mitigation: start feature 1 on day 1; features 2, 4, 5, 6 do not depend on it.
- **Two producers per ingest stream (C1 cost).** From slice 1b, analytics and center both XADD to the default recipe's stream. This epic only makes the recipe ready for it; center's outbox logic is unchanged, apart from feature 2's Go codec writing `"namespace":"user"` into every ingest event it publishes (decision 6).
- **Shared `config.toml`.** Recipe B (slice 1c) needs its own `[rag]` values and stream. Keep the new keys (`max_k`, collection prefix) per-recipe so slice 1c does not need another contract change.

---

## Decisions (formerly open questions)

Ibrahim decided all of these on 2026-12-16, as recommended. Questions marked (Gate P) were the proto design review; feature 1's spec records them with the `.proto` diff.

1. **(Gate P) Namespace type in the proto.** **Decided (Ibrahim, 2026-12-16):** an enum `Namespace { NAMESPACE_UNSPECIFIED = 0; NAMESPACE_USER = 1; NAMESPACE_EVAL = 2; }` with `UNSPECIFIED` treated as `user`. It satisfies `buf lint` STANDARD, keeps "empty = user" from PRD 6.4, and rejects typos at the type level. Events keep the strings `user` / `eval`.
2. **(Gate P) `IndexStatus` document status.** **Decided (Ibrahim, 2026-12-16):** enum with `UNSPECIFIED = 0` never sent, plus `INDEXED`, `FAILED`, `NOT_INDEXED`; `reason` as the same string values as the status event's `reason` enum, so Python does not translate.
3. **(Gate P) `min_score` in `Retrieve`.** **Decided (Ibrahim, 2026-12-16):** plain `float`, applied as given; `0` means no threshold. `Retrieve` never falls back to `[rag].min_score`, so a run's parameters are fully explicit (S22). Negative values → `INVALID_ARGUMENT`.
4. **(Gate P) Cap on `IndexStatus.hashes`.** **Decided (Ibrahim, 2026-12-16):** reuse `[rag].max_document_ids` (100) and return `INVALID_ARGUMENT` above it. The slice 1 corpus has 4 documents, so analytics never hits it.
5. **Unknown `namespace` value in a status event at center.** **Decided (Ibrahim, 2026-12-16):** the schema enum makes it invalid; `DecodeStatus` rejects it and the handler logs and acks it like any other invalid event. It is never applied as `user`.
6. **Does center write `namespace` into the ingest events it publishes?** **Decided (Ibrahim, 2026-12-16):** yes, always `"namespace":"user"` explicitly. It makes intent visible in the stream and in the Go-generated fixtures, and an old Python consumer ignores it.
7. **"Default recipe" in center config (S18) for slice 1a.** **Decided (Ibrahim, 2026-12-16):** the existing `[rag_grpc]` target is the default recipe; no new config key until slice 2 brings the registry.
8. **Registry DB file layout (PRD 6.5).** **Decided (Ibrahim, 2026-12-16):** one file per recipe, `<db_dir>/<prefix>-<fingerprint>.db`, holding both namespaces and the failure table. A fingerprint change then starts with an empty registry, which matches its new, empty collections. The migration copies rows from `<db_dir>/pdf-fixed.db` (if present) into the default recipe's file as `namespace=user`, with `INSERT OR IGNORE`, and leaves the old file in place for rollback. **Amended (Ibrahim, 2026-12-16, feature 5 spec D1):** the copy runs only when the live fingerprint is `c988179ffe06`, and only once per registry file. Otherwise a rerun would fill a new or just-reset index's registry with old rows, and every document would be skipped.
9. **Collection prefix config key.** **Decided (Ibrahim, 2026-12-16):** rename `[rag].collection` to `[rag].collection_prefix` and fail config validation with a clear message if the old key is still set (the config reader already warns on unknown keys). For the default recipe the prefix stays `pdf-fixed`, so names read `pdf-fixed-<fp>-user`. Now in PRD 6.5.
10. **When are collections created?** PRD rev 3 said "on first use". **Decided (Ibrahim, 2026-12-16):** both processes ensure both namespace collections (and the `hash` payload index) at startup, tolerating "already exists"; `make run_migrations` does the same. This removes the create race from the request path and keeps `check_collection`'s fail-fast behaviour. Now in PRD 6.5. **Amended (Ibrahim, 2026-12-16, feature 6 spec D1):** only `make run_migrations` creates collections and the alias; the consumer and the server check that both names exist and refuse to start otherwise. The server cannot read the registry, so it could replace a lost `user` collection with an empty one.
11. **Alias on a fresh install.** **Decided (Ibrahim, 2026-12-16):** the alias step runs only when a legacy `pdf-fixed` collection exists and the `user` name does not; otherwise the `user` collection is created directly. The startup check (user rows but no resolvable `user` name) covers the dangerous case. **Proposed amendment (feature 6 spec A1, open for veto):** the alias is also pinned to fingerprint `c988179ffe06`; otherwise a `chunk_size` change would alias the new index to the old chunks.
12. **Parser version in the fingerprint.** **Decided (Ibrahim, 2026-12-16):** include the installed versions of `pypdf` and `langchain-text-splitters` (via `importlib.metadata`), not the `rag-service` package version, which would create a new index on every release. Pin both to exact versions in `pyproject.toml` so a lockfile refresh cannot change the fingerprint by accident. Feature 4 defines one canonical serialization of this string (for example `pypdf==<v>;langchain-text-splitters==<v>`); the golden-set epic stores exactly that string in its corpus manifest (its decision 5).
13. **Rolling out a parser bump for the default recipe (PRD 6.5).** A bump changes the fingerprint, so the `user` collection becomes a new, empty one, and before slice 3 center has no way to re-publish every user document. **Decided (Ibrahim, 2026-12-16):** in slices 1a–2, a parser bump for the default recipe is a manual, documented step: create the new collection, re-ingest user documents with `ingest_file --namespace user` from the ingestion bucket, then switch. Until that tool exists, do not bump. Slice 3's backfill replaces this.
14. **Old retrieval harness `evals/run_eval.py`.** It calls `wiring.registry` and `wiring.query_service`, whose signatures change. **Decided (Ibrahim, 2026-12-16):** adapt it to ingest and query in `namespace=eval`, so it stops writing the eval corpus into the user index; retire it when slice 1b's analytics reaches parity.
15. **`reset_index` scope.** **Decided (Ibrahim, 2026-12-16):** `--namespace {user,eval}` is required (no "all" default), so a dev reset of the eval index cannot clear user documents.

---

## Related epics

- **`rag-eval-retrieval-e2e`** (slices 1b + 1c: analytics core, recipe B, compare) **depends on this epic.** It needs `Retrieve`, `IndexStatus`, the failure record, eval collections and center's eval skip.
- **`rag-eval-golden-set`** runs **in parallel**. It shares only the reference extractor (`rag.adapters.parsers`) and the parser version recorded in the corpus manifest; decision 12 sets which version it records.
- The rev 1 harness epics, specs and plans were removed on 2026-12-16 and are not used here.

---

## Notes

- Center work in this epic is limited to features 2 (Go codec), 3 and the codegen in 1. No center DB migration is needed; `document_store`, `upload_intent` and the outbox tables are unchanged (C1). The only change to what center publishes is the explicit `"namespace":"user"` field (feature 2, decision 6).
- Every spec for this epic starts from PRD rev 3.1 and cites the S-, C- and section numbers it implements.
- Next step: epic complete (features 1–9 merged into `rag_eval`). Start slice 1b: `rag-eval-golden-set` / `rag-eval-retrieval-e2e` epics.
