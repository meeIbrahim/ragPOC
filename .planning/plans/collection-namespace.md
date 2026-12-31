# Plan: Collections per namespace, `pdf-fixed` alias, startup check

**Spec**: .planning/specs/collection-namespace.md
**Epic**: rag-eval-recipe-contracts (feature 6)
**Created**: 2026-12-16
**Status**: done (merge c55290d)
**Size**: M

---

## Setup and conventions

- **Stack:** Python (`services/rag-service`, `evals/run_eval.py`), plus the Go config reader in `services/center`. No proto, event, HTTP, SQLite schema or UI change.
- **Branch:** `feature/eval-collection-namespace` in worktree `.worktrees/eval-collection-namespace`, from `rag_eval` `d4afef3`. Merge back into `rag_eval`.
- **`.planning`:** edit specs and plans through the main checkout only. Never `git add .planning` from the worktree.
- **Gate T comes first.** No test code until Ibrahim approves the spec's T1–T22 and A1–A5 and this plan's P1–P7 (task 0).
- **Red first.** See each new test fail for the expected reason. A missing import is not a valid red.
- **Every commit is green** on the suites it touches. Chain test and commit with `&&`.
- **Mutation hygiene:** copy a file to `/tmp` before mutating it and restore from the copy. Run Python with `PYTHONDONTWRITEBYTECODE=1`.
- **Live data:** `QDRANT_URL` defaults to the dev Qdrant. Run the integration tests against a throwaway `qdrant/qdrant:v1.19.0` container instead (P5). Do not run the stack or `make run_migrations` on the dev data from the branch.

## Architecture

### Components

| Component | Type | Purpose |
|-----------|------|---------|
| `fingerprint.collection_name(rag, namespace)` | Pure function | `<index_name>-<namespace>`, the one place the name is built (req. 4) |
| `fingerprint.LEGACY_FINGERPRINT` | Constant | Moved from `sqlite_registry_v2`; shared by the registry copy and the alias (req. 8) |
| `qdrant_collection_v1.ensure_collections(rag, client, count_rows)` | Migration step | Rows a–d of the spec's table, per namespace (req. 6, 7, 9, 11, 12) |
| `QdrantPayloadIndex` | Migration step | Same check as today, for both names (req. 10) |
| `startup.check_collections(rag, index_for)` | Startup check | Calls `check_collection` for both names (req. 13, 14) |
| `wiring.index(config, namespace)` | Wiring | `QdrantIndex` on the right name, no default (req. 5) |

**Layering:** unchanged. Entry points and tools call `wiring` and `startup`; services see only ports; only the adapter and the migration use the Qdrant client. `startup` must not import `wiring` (`wiring` imports `startup`), so `check_collections` receives `index_for` as an argument.

### New files

| File | Location | Purpose |
|------|----------|---------|
| `test_collection_namespace.py` | `services/rag-service/tests/` | T5–T17, unit and integration |

### Files to change

| File | What changes | Why |
|------|--------------|-----|
| `config.toml`, `deploy/config.{compose,e2e,faults,faults-blackhole}.toml` | Key renamed | req. 1 |
| `src/rag/core/config_reader.py` | `collection_prefix`; the old key is a problem | req. 1, 2 |
| `services/center/internal/config/config.go` | Same | req. 1, 2 |
| `src/rag/core/fingerprint.py` | `collection_name`, `LEGACY_FINGERPRINT` | req. 4, 8 |
| `src/migration/sqlite_registry_v2.py` | Imports the constant; `collection_prefix` | req. 1, 8 |
| `src/migration/qdrant_collection_v1.py` | `ensure_collections` | req. 6–9, 11, 12 |
| `src/migration/qdrant_payload_index_v2.py` | Both names | req. 10 |
| `src/rag/core/wiring.py` | `index` takes a namespace; both services pass `USER` | req. 5, 16 |
| `src/rag/core/startup.py` | `check_collections`; corrected `check_embedding_dim` message | req. 13, 20 |
| `src/rag/consumer.py`, `src/rag/server.py` | Call `check_collections` | req. 13 |
| `src/rag/tools/reset_index.py`, `evals/run_eval.py` | `USER` collection; `run_eval` checks it; docstrings | req. 16–18, 20 |
| `tests/fakes.py` | `FakeQdrantServer` | T7–T15 |
| `tests/support.py` | Key renamed; `default_rag()` moves here from `test_sqlite_migration.py` | Shared by both migration tests |
| Existing tests: config reader, config hardening, fingerprint, startup, both entry points, reset, eval, ingest service, sqlite migration, qdrant migration, foundation hardening, review round 2; Go `config_test.go` | Key, names and signatures | T1–T4, T18–T22 |
| `services/rag-service/README.md`, root `README.md`, `docs/architecture.md`, `docs/rag-eval-prd.md` | Names, upgrade, recovery, re-index, D1 | req. 19–21 |

Paths without a root are under `services/rag-service/`.

### Migration flow

```python
def ensure_collections(rag, client, count_rows) -> None:
    for namespace in Namespace:                       # user, then eval
        name = collection_name(rag, namespace)
        legacy = (namespace is Namespace.USER
                  and config_fingerprint(rag) == LEGACY_FINGERPRINT
                  and client.collection_exists(rag.collection_prefix))
        if client.collection_exists(name):            # a
            validate(client, name); warn_if_not_the_alias(...)
        elif legacy:                                  # b
            validate(client, rag.collection_prefix); create(alias)
        elif rows := count_rows(namespace):           # c
            raise RuntimeError(...)                   # name, row count, both repairs
        else:                                         # d
            create(collection)
```

- `create(...)` catches `UnexpectedResponse` with status 400 or 409 only. If the name resolves afterwards, it validates and carries on; otherwise it raises the original error.
- `count_rows` is `SqliteIndexRegistry.count`. The class builds it from the config; `SqliteRegistry` runs first in `MIGRATIONS`, so the tables exist. It is called only in row c, so it is not needed when the names already exist.
- `QdrantCollection.run()` keeps today's `embedding_dim > 0` check, then calls this function.
- Row a's warning reads `client.get_aliases()`.

**Probed with `qdrant-client` 1.19.0 and server 1.19.0 (2026-12-16, throwaway container).** This closes the spec's first "verify at build time" item.

| Question | Result |
|---|---|
| Create an existing collection | `UnexpectedResponse`, status 409 |
| Create a collection whose name is an alias | `UnexpectedResponse`, status **400** |
| Create an alias whose name is a collection | `UnexpectedResponse`, status 409 |
| Create an alias to a missing collection | `UnexpectedResponse`, status 404 |
| `exists`, `get_collection`, `payload_schema`, `count`, `query_points` through an alias | Work |
| Four clients each creating the same 20 collections | One success per name; all 60 losers got 409, and the name existed right after |
| Does `QdrantClient(":memory:")` behave the same? | **No.** It allows an alias over a real collection, still reports the alias after its target is dropped, and raises `ValueError` |

So unit tests do not use `:memory:`. `FakeQdrantServer` is a small hand-written fake that follows the server's results above, and the **(I)** tests check the same flows on a real server.

---

## Tasks

One commit per task unless marked otherwise.

### Phase 0: Gate and baseline

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 0 | **Stop: Gate T.** Ibrahim approves spec T1–T22, A1–A5 and plan P1–P7. | none | Approval recorded in the build notes |
| 0a | Create the worktree and branch. Run `make test`. No commit. | none | Green; record the Python test count (854 expected) |

### Phase 1: Config and names (depends on Phase 0)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 1 | **Rename the key everywhere.** Write T1, T2 and T3, then rename in both readers, the five config files and every use of `rag.collection`. Nothing else changes: the collection is still `pdf-fixed`. | `config_reader.py`, `config.go`, five `.toml`, mechanical uses; tests | T1–T3 green; Go and Python suites green. Over the 3-file limit, see P3 |
| 2 | `collection_name` and the move of `LEGACY_FINGERPRINT`. Write T4. Red: a stub that returns `index_name`. | `fingerprint.py`, `sqlite_registry_v2.py`, `test_fingerprint.py` | T4 green; registry migration tests unchanged and green |

Notes for task 1:
- Go: `md.IsDefined("rag", "collection")` in `Load`, reported together with `Validate`'s problems. The key is no longer modelled, so it would otherwise only be listed as unknown.
- Python: the check goes into `_Reader.problems`, so it is listed with every other problem.
- T3 is mostly covered by the existing deploy-config tests. Add the assertion that `config.toml` and `config.compose.toml` still give `c988179ffe06`, if it is not there already.

### Phase 2: Migration (depends on Phase 1)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 3 | `FakeQdrantServer` and `ensure_collections`. Write T8, T9, T11–T15 and the unit forms of T5–T7, then implement. Red: today's single-collection behaviour. | `qdrant_collection_v1.py`, `fakes.py`, `test_collection_namespace.py`; `support.py` and existing migration tests adjusted | Green |
| 4 | Payload index on both names. Add the index assertions to the unit forms of T5–T7. | `qdrant_payload_index_v2.py`, `test_qdrant_migration.py`, `test_collection_namespace.py` | Green |
| 5 | T5, T6 and T7 as integration tests through the two migration classes, then T16 and T17 with `QdrantIndex`. | `test_collection_namespace.py` | Green against the throwaway container |
| 5a | Mutations, no commit: (a) remove the fingerprint condition; (b) remove row c; (c) validate the legacy collection after creating the alias; (d) do not re-check after a 409; (e) accept any error as "already exists"; (f) handle `user` only. | none | (a) fails T8, (b) T9 and T11, (c) T12, (d) and (e) T13, (f) T6 |

Notes for Phase 2:
- The shared test config does **not** have the pinned fingerprint. Tests of row b use `default_rag()` with a unique `collection_prefix`. The prefix is not a fingerprint input, so the real constant is tested. Their vectors have 2560 dimensions.
- The integration tests delete by their own prefix in a `finally` block: collections first, which also removes the alias.
- T16 and T17 pass as soon as the names differ. Their proof is a mutation: give both indexes the same name and see each fail.
- After this phase a fresh install has no `pdf-fixed`, but the services still look for it. That ends with task 6.

### Phase 3: Services and tools (depends on Phase 2)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 6 | **Switch the services.** `wiring.index(config, namespace)`, `check_collections`, both entry points, both tools. Write T18–T21 and the wiring assertion that both services get the `user` name. | `wiring.py`, `startup.py`, `consumer.py`, `server.py`, `reset_index.py`, `run_eval.py`; their tests | Green. Over the 3-file limit, see P4 |
| 6a | `run_eval` checks the `user` collection after the registry and before it connects. Write T22. | `run_eval.py`, `test_eval_run.py` | T22 green |
| 6b | T10: the full repair (failed migration, `reset_index --yes`, migration) over the fake and a real SQLite file. | `test_collection_namespace.py` | Green |
| 6c | Mutations, no commit: (a) check only `user` at startup; (b) route ingest by `event.namespace`; (c) `reset_index` uses the `eval` collection. | none | (a) fails T18 and T19, (b) T20, (c) T21 |
| 7 | Messages and docstrings: `check_embedding_dim`, `reset_index`, `run_eval`. Change `test_a_dimension_mismatch_names_both_sizes_and_the_fix` first: no "drop", no `reset_index`, and `run_migrations` then re-ingest. | `startup.py`, `reset_index.py`, `run_eval.py`, `test_startup.py` | Green |

T20 pins that behaviour does **not** change, so it has no natural red. Mutation 6c(b) is its proof. `IngestService` takes one index today, so T20 checks that `wiring.ingest_service` gives it the `user` name and that an `eval` event writes there.

### Phase 4: Documentation (depends on Phase 3)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 8 | rag-service README: names, upgrade, rollback, recovery, the shorter re-index steps and the two warnings. Root README: the `run_migrations` line. | two READMEs | Follow the re-index steps and the recovery steps against the throwaway container and a temp `sqlite.dir` |
| 9 | PRD 6.5 (collections and alias bullets: D1, A1) and `docs/architecture.md`. | `docs/rag-eval-prd.md`, `docs/architecture.md` | No text still says that the consumer or server creates collections |

The compose recovery command to document, after checking it works:

```sh
docker compose --profile app run --rm rag-migrate python -m rag.tools.reset_index --yes
docker compose --profile app run --rm rag-migrate
```

`rag-migrate` is used because it has the registry volume and depends only on Qdrant. `rag-consumer` depends on a successful `rag-migrate`, which is the step that failed.

### Phase 5: Acceptance, review, delivery (depends on Phase 4)

| # | Task | Files | Test / check |
|---|------|-------|--------------|
| 10 | Build the rag image and print `config_fingerprint` from it with `deploy/config.compose.toml`. | none | `c988179ffe06` |
| 11 | **Owner step: dry run on a copy of the dev data.** With the owner's go-ahead, stop the dev Qdrant and consumer briefly, copy `qdrant_data`, and start them again. Copy the registry volume's files too. Run both migrations against a throwaway Qdrant on the copy. | none | The `user` name and `pdf-fixed` both report the source's point count (83 on 2026-12-16). One known question returns the same hits before and after (host Ollama, no Groq call) |
| 12 | `make test`, `make test-integration` (P5), `make e2e`, `make e2e-faults`. | none | All green |
| 13 | Review: one `phase-reviewer` round on the branch diff. Fix findings test-first. | fixes only | Review PASS |
| 14 | Delivery: local `--no-ff` merge into `rag_eval` after the owner confirms. Update the epic row, build notes and memory. | `.planning` (main checkout) | Owner's choice recorded |

The live migration is not a task. It runs when the owner next runs `make run_migrations` or `make stack` on the merged code.

### Parallel vs sequential

| Parallel group | Tasks | Why |
|----------------|-------|-----|
| A | 8, 9 | No shared files |

| Sequential | Depends on | Why |
|------------|------------|-----|
| 2 | 1 | Uses `collection_prefix` |
| 3 | 2 | Uses `collection_name` and the constant |
| 4, 5 | 3 | Same test file; the index needs both collections |
| 6 | 4 | The services need both names to exist |
| 6a, 6b, 7 | 6 | Same files |
| 8, 9 | 7 | They describe the finished behaviour |
| 10–14 | 8, 9 | Acceptance on the finished change |

**Epic-level parallelism:** none. Features 7 and 8 wait for this one.

---

## Testing plan (traced to the spec)

| Layer | Tests | Spec item / edge case |
|-------|-------|------------------------|
| Config and names | T1–T4 | req. 1–4; edge case 11 |
| Data: migration, unit | T5–T15 | req. 6–12; edge cases 1, 3, 4, 6, 8, 9, 12 |
| Data: migration, real Qdrant | T5–T7 | req. 6, 10; goal "no re-index" |
| Data: isolation, real Qdrant | T16, T17 | S21; edge case 2; the two section 10 rows |
| Logic: ingest service | T20, plus the existing suite | req. 16 |
| Entry points and tools | T18, T19, T21, T22 | req. 5, 13–18; edge case 7 |
| System | `make e2e`, `make e2e-faults` (fresh install path, stub consumer) | Goal: behaviour unchanged |
| By hand | Task 11 (upgrade path on real data) | Goal: 83 points, same hits |
| Not tested | Edge case 5 (target deleted by hand) and 10 (`reset_index` before the migration) | 5 is the same state as T9, and the alias removal was probed. 10 is documented and harmless |
| UI | Not applicable | — |

`make e2e` never has a `pdf-fixed` collection, so only T5, T7 and task 11 cover the alias.

---

## Defaults (open for veto)

| # | Default | Why |
|---|---------|-----|
| P1 | Branch from `rag_eval`; local `--no-ff` merge | Same as features 1–5 |
| P2 | Edit the two Qdrant migration modules in place, with no new version | They are idempotent "ensure" steps with no stored version, unlike the registry |
| P3 | Task 1 is one commit across Go, Python and five config files | Go and Python read the same files, so a partial rename breaks one of them |
| P4 | Task 6 is one commit with six source files | `wiring.index` gets a required argument, which breaks every caller at once |
| P5 | Integration tests run against a throwaway container with `QDRANT_URL` set, not the dev Qdrant | The tests create and delete collections. The `Makefile` default stays as it is |
| P6 | `docs/architecture.d2` and its PDF are not updated | They are untracked files in your checkout (same as feature 5) |
| P7 | `docs/rag-poc-prd.md` keeps the old key | It records the first version (same as feature 5) |

## Risks

- **The alias points at the wrong index.** It is correct only if `pdf-fixed` was built with the pinned config. Tasks 10 and 11 check the live fingerprint and hits before the merge.
- **Personal config files with the old key stop working.** This is intended (req. 2). The error names the new key.
- **The fake drifts from the real server.** Task 5 runs the main flows on both.

## Gate 2 checklist

**Architecture**
- [x] Follows existing patterns: pure name function, migration classes, `startup.py` checks, `wiring`
- [x] Each layer calls only the layer below it
- [x] Files sit in existing directories

**Task breakdown**
- [x] All files to change are listed
- [x] All new files are listed with locations (1)
- [x] Tasks are small; the two over-limit tasks are flagged (P3, P4)
- [x] Dependencies are clear
- [x] Parallel vs sequential is marked

**Testing**
- [x] Data layer tests planned (T5–T17)
- [x] Logic tests planned (T4, T20)
- [x] Integration: entry points and tools (T18, T19, T21, T22), real Qdrant, `make e2e`
- [x] UI: not applicable
- [x] Spec edge cases 1–12 are mapped; the two not tested have a reason

## Build notes

- 2026-12-16: Gate T approved (T1-T22, A1-A5, P1-P7 unchanged). Branch `feature/eval-collection-namespace` from rag_eval d4afef3, commits 45b79b9 to 69bee7d. Baseline 854 py tests, final 900.
- Task 5a and 6c mutations all caught; one (e: accept any error as "already exists") survived at first, so a test was added for a 500/403 when the name exists by then. T10 and T20 have no natural red (composition and pinning tests).
- Task 8: recovery steps (lost collections, `reset_index --yes`, migrate again) run on a throwaway Qdrant and a temp `sqlite.dir`. The compose commands were not run on the dev stack.
- Task 10: rebuilt rag image prints `c988179ffe06` and `pdf-fixed-c988179ffe06-user` with `deploy/config.compose.toml`.
- Task 11 (dev-data dry run) NOT done: the stop/copy of the dev containers was denied. Merged without it at the owner's request. Before running `make run_migrations` on the dev stack, check that `pdf-fixed` (83 points) is still reachable through the `user` alias afterwards.
- `make e2e` and `make e2e-faults` green. Python Qdrant integration tests green on a throwaway container; Redis and MinIO integration skipped (untouched).
- Review round 1: NEEDS CHANGES, LOW only (stale config comments, fault doc, server docstring); fixed in 69bee7d.
- Merged --no-ff into rag_eval as c55290d (not pushed); py and Go config tests green there. Worktree kept.
- Live Qdrant and registry are unchanged until `make run_migrations` runs on the new code. The old config key `rag.collection` now fails every service: rename it in any personal config.
