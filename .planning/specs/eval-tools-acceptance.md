# Spec: Tools `--namespace`, `run_eval` on `eval`, slice 1a acceptance

**Created**: 2026-12-17
**Status**: done (merge 368700f)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-recipe-contracts`, feature 9 (last feature of the epic)
**Source**: `docs/rag-eval-prd.md` rev 3.1: section 11 slice 1a ("`rag.tools.ingest_file` gains `--namespace`" and its *Accept* line), section 10 row "Same bytes ingested as `user` and `eval`" (e2e part), S17 (center side, e2e proof); epic decisions 13, 14, 15
**Size**: M (2–3 days)

---

## Problem

Features 1–8 made the recipe namespace-aware, but nothing a developer runs can produce an `eval` document. `rag.tools.ingest_file` always publishes ingest events without `namespace` (so `user`), and its `--wait` matches a status event on `hash` alone, so a concurrent ingest of the same bytes in the other namespace can end the wait with the wrong result. `reset_index` only clears `user`. `evals/run_eval.py` still ingests the eval corpus into the `user` index, mixing test documents with real ones. Slice 1a also has no end-to-end proof of its acceptance line: an `eval` ingest is retrievable with `Retrieve` top 10, stays separate from `user`, and leaves center's documents untouched.

## Goal

- `ingest_file --namespace eval <file>` indexes the file into the `eval` collection and registry namespace only, and `--wait` reports the status of that namespace's ingest.
- `reset_index --namespace {user,eval}` clears exactly one namespace; there is no default, so a mistyped command cannot clear `user`.
- `make eval` ingests and queries the eval corpus in `namespace=eval` and never writes to `user`.
- Two new automated tests prove the slice 1a acceptance line, and `make e2e` stays green.

## User stories

1. As a developer, I run `ingest_file --namespace eval corpus/x.pdf --wait 120` and get exit 0 only when the `eval` ingest of that file is `INDEXED`, even if the same file is being ingested as `user` at the same time.
2. As a developer, I run `make reset_index ARGS="--namespace eval --yes"` to start the eval index over, and my `user` documents stay searchable.
3. As a developer, I run `make eval` and the eval corpus no longer shows up as sources in the web UI's answers.
4. As the epic owner, I see one integration test and one compose scenario that together show the slice 1a acceptance line, so slice 1b (analytics) can start on a proven recipe contract.

## Decisions

- **D1 (Ibrahim, 2026-12-17). Acceptance is split across two tests; no Ollama is needed for either.** The compose e2e runs the stub consumer, which parses, embeds and indexes nothing, so it cannot show `Retrieve` results.
  - **Recipe side:** a `pytest -m integration` test over real Redis, MinIO, Qdrant and SQLite. It runs the real consumer loop and ingest service with `FakeEmbedder`, publishes with `ingest_file.run`, and calls `Retrieve` and `IndexStatus` on an in-process gRPC server (same pattern as `test_retrieve_integration.py`).
  - **Center side:** a new stub-mode scenario `eval_namespace` in `make e2e`. It proves that eval status events leave center's documents, outbox and `updated_at` unchanged (S17).
- **D2 (approved at Gate T, 2026-12-17). `run_eval.py` keeps `k = [rag].top_k`** so its report and pass bar mean the same as before. It checks `top_k <= max_k` at start and exits 2 if not, which closes the gap noted after feature 8. Recall@10 with `k = 10` is slice 1b's job (analytics), not this harness's.
- **D3 (approved at Gate T, 2026-12-17; the dev stack's stale rows were removed by hand the same day). The eval corpus rows left in `user` by earlier `make eval` runs are not deleted by any tool in this feature.** `reset_index --namespace user` would also delete real user documents. The developer README gets a short note on how to remove them by hand if wanted (re-ingest from center after a `user` reset, dev only).

## Requirements

### Must have

**`ingest_file`**

1. New option `--namespace {user,eval}`, default `user`. `run()` takes a `namespace: Namespace` argument with no default, so every caller (including `run_eval.py`) states it.
2. The ingest event carries `"namespace": "<value>"` always, also for `user` (matches center's explicit `"namespace":"user"`, epic decision 6). It still passes `IngestEvent.parse` before anything is uploaded or published.
3. `--wait` matches a status event only when both `hash` and `namespace` match. A status event without `namespace` counts as `user` (old producer, same rule as the schema). Events for the same hash in the other namespace are skipped, not printed.
4. The printed first line stays the bare hash (scripts read it). Exit codes are unchanged: 0, 1, 2, 3.
5. The MinIO key is unchanged (`aa/bb/<hash>`): both namespaces read the same object.

**`reset_index`**

6. `--namespace {user,eval}` is required (epic decision 15). Missing or invalid value: argparse usage error, exit 2, nothing read or deleted.
7. `run()` takes the namespace, and clears only that namespace's registry rows and that namespace's collection. Order stays rows first, then points.
8. Every message names the namespace and the collection, e.g. `would delete 12 points from 'pdf-fixed-c988179ffe06-eval' and 3 eval indexed_documents rows`.
9. The module docstring and the `Makefile` comment show the new form, e.g. `make reset_index ARGS="--namespace eval --yes"`.
10. Failure records for that namespace are also cleared, so a reset index never reports an old `FAILED` for a hash that is no longer ingested. `SqliteIndexRegistry.clear(namespace)` already deletes from both `indexed_documents` and `ingest_failures`; a test pins that `reset_index` relies on it.

**`evals/run_eval.py`** (epic decision 14)

11. `ingest_corpus` checks the `eval` collection exists (`check_collection` with `collection_name(config.rag, Namespace.EVAL)`), skips files already indexed with `registry.exists(hash, Namespace.EVAL)`, and calls `ingest_file.run(..., namespace=Namespace.EVAL)`.
12. `evaluate` calls `retrieve(..., k=config.rag.top_k, namespace=Namespace.EVAL, min_score=0.0)`.
13. Before any ingest, `top_k > max_k` exits 2 with a message naming both keys (D2).
14. The docstring drops "The corpus still goes into the `user` collection" and says the corpus lives in `eval`.
15. Retire note in the docstring: the harness is removed when slice 1b's analytics reaches parity (decision 14).

**Recipe-side integration test** (D1)

16. New `tests/test_eval_namespace_integration.py`, marked `integration`, skipped unless `REDIS_URL`, `QDRANT_URL` and MinIO env vars are set (same rules as the other integration tests; runs under `make test-integration`).
17. Isolation: unique stream and status stream names, unique collection prefix, a temp registry file; collections created as `make run_migrations` would; all removed at the end.
18. Flow, with `FakeEmbedder` and the real `StreamConsumer` + `IngestService` running in a thread:
    1. `ingest_file.run(file, namespace=eval, wait=…)` → exit 0, status event has `namespace=eval`.
    2. `IndexStatus(eval, [hash])` → `INDEXED`; `IndexStatus(user, [hash])` → `NOT_INDEXED`.
    3. `Retrieve(query, k=10, namespace=eval, min_score=0)` → at least one hit with the file's hash; `Retrieve` on `user` → no hit with that hash.
    4. `ingest_file.run(same file, namespace=user, wait=…)` → exit 0 (not short-circuited by the `eval` row).
    5. Both namespaces report `INDEXED`; both collections hold points for the hash; the registry has two rows.
    6. `reset_index.run` for `eval` with `yes=True` → `eval` collection empty, `IndexStatus(eval)` `NOT_INDEXED`; `user` points, row and `Retrieve(user)` hit unchanged.

**Center-side compose scenario** (D1)

19. New subtest `eval_namespace` in `TestPhase0`, stub mode `indexed`, added to `SCENARIOS` in `scripts/e2e.sh`.
20. Flow:
    1. Upload a unique file through center; wait for `INDEXED`. Record the document row, outbox count (1) and `updated_at`.
    2. XADD an ingest event for the same hash with `"namespace":"eval"`, `attempts=0`, to the ingest stream (the Go test writes it directly; MinIO already holds the object).
    3. XADD an ingest event with `"namespace":"eval"` for a second hash center has never seen.
    4. Wait until the stub has published an `INDEXED` status event with `namespace=eval` for both hashes, then settle center's status group.
    5. Assert: first document still `INDEXED` with `retries=0`, outbox count 1, `updated_at` unchanged; no document or intent row for the second hash.
21. The `statusEvent` helper gains a `Namespace` field so the wait in step 4 can tell the two namespaces apart.

**Docs**

22. `services/rag-service` README (or wherever the tools are documented) shows `--namespace` for both tools and the D3 note.
23. Epic file: feature 9 marked done after build; the epic's "Next step" line points at slice 1b.

### Nice to have

- `ingest_file --wait` prints which namespace it is waiting on in the timeout message.
- `make eval` prints the `eval` collection name at start.

### Out of scope

- Any analytics code, golden-set work, Recall@10 reporting (slice 1b, other epics).
- A compose e2e with the real consumer and Ollama (rejected in D1).
- Cleaning eval corpus rows out of `user` (D3).
- An "all namespaces" mode for `reset_index` (decision 15 forbids it).
- Parser-bump re-ingest tooling for `user` (decision 13; slice 3).
- Any center code change beyond the e2e test and helper.

## Data model

No schema change. Registry rows and failure rows are already keyed on `(hash, namespace)` (feature 5). Ingest event: the existing optional `namespace` field is now always set by `ingest_file`.

## API changes

None to gRPC or HTTP. CLI changes only:

```text
python -m rag.tools.ingest_file <path> [--config PATH] [--wait SECONDS] [--namespace {user,eval}]   # default user
python -m rag.tools.reset_index --namespace {user,eval} [--config PATH] [--yes]                       # namespace required
```

Ingest event published by `ingest_file --namespace eval`:

```json
{"id":"…","hash":"<sha256>","filename":"x.pdf","bucket_path":"ab/cd/<sha256>","size":1234,
 "attempts":0,"created_at":"2026-12-17T10:00:00Z","schema_version":1,"namespace":"eval"}
```

## UI changes

None.

## Edge cases

1. **Same hash, both namespaces in flight.** `ingest_file --namespace eval --wait` sees a `user` status event for the same hash first: it skips it and keeps waiting for the `eval` one.
2. **Status event from an old producer (no `namespace`).** Matches only a `--namespace user` wait.
3. **`reset_index` with no `--namespace`.** Usage error, exit 2; no registry or Qdrant call.
4. **`reset_index --namespace eval` while `user` has rows and points.** `user` rows, failure records, points and search results are unchanged (unit test and integration step 18.6).
5. **`eval` collection missing** (no `make run_migrations` since feature 6). `run_eval.py` exits 2 at the collection check, before uploading anything. `ingest_file` itself does not check; the consumer already refuses to start without both collections.
6. **Bytes already `INDEXED` as `user`.** An `eval` ingest still indexes them (no cross-namespace short-circuit); covered by integration steps 18.1–18.5 in reverse order.
7. **Eval status event for a hash center never saw.** Center acks it and creates no row (scenario step 20.5).
8. **`top_k > max_k`** in the config `run_eval.py` reads: exit 2 before any ingest (D2).
9. **Invalid `--namespace` value** (`--namespace Eval`, `--namespace all`): argparse error, exit 2.
10. **Crash in `reset_index` between rows and points:** unchanged behaviour; points without rows are replaced on re-ingest, now per namespace.

## Testing criteria

### Happy path

- `test_ingest_file.py`: the event carries `namespace` for both values and passes `IngestEvent.parse`; `--wait` returns 0 on an `INDEXED` status event with the matching namespace.
- `test_reset_index.py`: `--namespace eval --yes` clears only `eval` rows, `eval` failure records and the `eval` collection.
- `test_eval_run.py`: `ingest_corpus` and `evaluate` use `Namespace.EVAL` (fakes record the namespace of every call).
- Integration test, steps 18.1–18.6.
- Compose scenario `eval_namespace`, steps 20.1–20.5; full `make e2e` green.

### Edge cases

- `--wait` skips a same-hash status event of the other namespace, then returns on the right one (edge 1).
- `--wait --namespace user` accepts a status event with no `namespace`; `--namespace eval` does not (edge 2).
- `reset_index` without `--namespace` and with an invalid value: exit 2, fakes record zero calls (edges 3, 9).
- `reset_index --namespace eval` with `user` data present: `user` untouched (edge 4).
- `run_eval` with a missing `eval` collection and with `top_k > max_k`: exit 2, nothing published (edges 5, 8).
- Compose: unknown-hash eval event creates no center row (edge 7).

## Dependencies

- Features 1–8 merged in `rag_eval` (`071528c`): namespace in events, center eval skip (feature 3), registry and failure table on `(hash, namespace)`, collections per namespace, consumer routing, `Retrieve` and `IndexStatus`.
- Stub consumer echoes `namespace` in status events (feature 7, `stream_consumer.py`).
- `make test-integration` infra: dev Redis and Qdrant, throwaway MinIO.
- Owner step still open from feature 8: recreate the dev `rag-server` container with the `rag_db:/data` mount. Not needed by the tests above; needed before manual checks against the dev stack.
- Branch: `feature/eval-tools-acceptance` from `rag_eval`, merged back into `rag_eval`.
