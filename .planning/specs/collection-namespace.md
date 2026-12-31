# Spec: Collections per namespace, `pdf-fixed` alias, startup check

**Created**: 2026-12-16
**Status**: done (merge c55290d)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-recipe-contracts`, feature 6
**Source**: `docs/rag-eval-prd.md` rev 3.1: S2, S21, C3, section 6.5 (collections, prefix config, alias), section 10 rows "Same bytes ingested as `user` and `eval`" and "Two recipes ingest the same document"; epic decisions 9, 10 and 11, with 10 and 11 amended below
**Size**: M (2 days)

---

## Problem

Every point goes into one Qdrant collection, `pdf-fixed`, whatever its namespace or index config. Point ids are `uuid5(hash:chunk_index)`, so eval documents would appear in user searches, and two recipes indexing the same file would overwrite each other's points (C3). Since feature 5 the registry is separate per fingerprint but the collection is not, so a changed `chunk_size` mixes two chunkings in one collection.

## Goal

- Each `(fingerprint, namespace)` has its own collection: `<prefix>-<fingerprint>-<namespace>`.
- Today's user documents stay searchable under the new `user` name, with no re-index.
- No process runs against a missing collection, and lost user vectors are reported instead of being replaced by an empty collection.
- User ingestion and search behave as they do today.

Measured by: `make test`, `make test-integration` and `make e2e` green, with T1–T22 below, each seen failing before the code that makes it pass. On the dev stack, the `user` name reports the same point count as `pdf-fixed` (83 on 2026-12-16).

## User stories

- As a **user with indexed documents**, I want them to stay searchable after the upgrade, so that I do not upload them again.
- As a **user who asks questions**, I want eval documents kept in another collection, so that they never appear in my answers.
- As someone **comparing two recipes**, I want each to have its own points, so that indexing one cannot change the other's scores.
- As an **operator who lost the Qdrant data**, I want the service to stop and say so, so that I do not run with searches that silently find nothing.
- As an **operator changing `chunk_size`**, I want `make run_migrations` and a re-ingest to be enough, so that I do not have to clear old points first.

---

## Decisions

- **D1 (Ibrahim, 2026-12-16; amends epic decision 10 and PRD 6.5). Only `make run_migrations` creates collections and the alias.** Decision 10 had the consumer and the server create them at startup too. The server cannot read the registry, so after a lost collection it would create an empty `user` collection; the consumer's check would then pass and user searches would find nothing. The same early creation would also block the alias, because Qdrant refuses an alias whose name is already a collection. The consumer already needs the migration to have run (feature 5), so creating at startup gains nothing.

---

## Requirements

### Must have

**Config**

1. `[rag].collection` becomes `[rag].collection_prefix` in the Python and Go config readers and in every config file: `config.toml` and `deploy/config.{compose,e2e,faults,faults-blackhole}.toml`. The value stays `pdf-fixed`.
2. If the old key is present, both readers reject the config, even when the new key is also set. The message says to rename `rag.collection` to `rag.collection_prefix`.
3. The fingerprint does not change. The prefix is not one of its inputs.

**Names**

4. One pure function, `collection_name(rag, namespace)`, returns `<index_name>-<namespace>`. For the default recipe: `pdf-fixed-c988179ffe06-user` and `pdf-fixed-c988179ffe06-eval`. The migration, wiring, startup checks and tools all use it.
5. `wiring.index(config, namespace)` takes the namespace with no default, so a caller that forgets it fails at once.

**Migration**

6. The collection step runs after the registry step and handles `user`, then `eval`. For each name, the first matching row applies:

| # | State | Action |
|---|---|---|
| a | The name resolves (collection or alias) | Validate its vectors as today (size, cosine, one unnamed dense vector). Change nothing |
| b | Namespace is `user`, the fingerprint is `c988179ffe06`, and a collection named `<prefix>` exists | Validate that collection, then create the alias `user` name → `<prefix>` |
| c | The registry has rows for the namespace | Fail. Create nothing for this namespace |
| d | Otherwise | Create the collection with today's settings (`embedding_dim`, cosine, same HNSW values) |

7. The message for 6c names the missing collection and the row count, and gives both repairs: restore the Qdrant data, or clear the rows with `make reset_index ARGS=--yes`, run `make run_migrations` again and re-ingest.
8. The legacy fingerprint is one shared constant, used by the registry copy and the alias. It still describes the old index and never follows the config.
9. If creating a collection or alias fails because another run just created it, the migration validates what exists and carries on. Any other error fails the migration.
10. The payload index step ensures the keyword index on `hash` for both names. Through the alias, this checks the index on `pdf-fixed`.
11. In row a, if the `user` name is a real collection while `<prefix>` also exists and the fingerprint is the legacy one, log a `WARNING` that names both. Do not change either (edge case 8).
12. One `INFO` line per namespace reports the result: exists, aliased to `<prefix>`, or created.

**Startup**

13. The real-mode consumer and the server check that **both** names resolve, and create nothing. A missing name exits with code 2 and says to run `make run_migrations`. Qdrant being unreachable still exits with code 1.
14. This covers the PRD's check ("`user` rows but the `user` name resolves to nothing"): a missing name is refused whether or not there are rows. The server therefore needs no registry access.
15. Stub mode still starts without Qdrant.

**Callers: behaviour unchanged**

16. `IngestService`, `QueryService`, `reset_index` and `evals/run_eval.py` use the `user` collection. The consumer must **not** route by `event.namespace` yet (feature 7).
17. `reset_index` still clears the rows when the collection is missing. Requirement 7's repair depends on it.
18. `run_eval` checks the `user` collection before it ingests, and exits with code 2 if it is missing. Otherwise it would wait a full job timeout for a consumer that refused to start.

**Documentation**

19. The rag-service README covers the new names, the upgrade, rollback, recovery from lost Qdrant data (including the compose command), and these two warnings: deleting `pdf-fixed` deletes the user vectors **and** the alias, and old fingerprints' collections are not cleaned up.
20. The README's re-index procedure becomes: change the config, run `make run_migrations`, re-ingest. The `check_embedding_dim` message and the `reset_index` and `run_eval` docstrings no longer say to drop the collection or reset first.
21. PRD 6.5 and the architecture docs are updated to match D1 and the new names.

### Nice to have

- None.

### Out of scope

- Routing by event namespace, and writing failures before publishing (feature 7).
- `Retrieve`, `IndexStatus`, and choosing the collection from a request's namespace (feature 8).
- `reset_index --namespace`, and moving the old eval to `eval` (feature 9). Corpus documents that `make eval` already indexed stay in the `user` collection.
- Copying or renaming `pdf-fixed`. It stays the physical `user` collection.
- Deleting collections of old fingerprints.
- Detecting a collection that exists but has lost some or all of its points.
- Re-indexing user documents after a fingerprint change (epic decision 13).

---

## Data model

No SQLite change. Qdrant for the default recipe, after the migration:

| Name | Upgraded install | Fresh install |
|---|---|---|
| `pdf-fixed` | Existing collection, unchanged | Does not exist |
| `pdf-fixed-c988179ffe06-user` | Alias → `pdf-fixed` | Collection |
| `pdf-fixed-c988179ffe06-eval` | Collection, empty | Collection, empty |

Point ids and payloads do not change. The same id can now exist in several collections without conflict.

## API changes

No RPC, event or HTTP change. The only operator-facing change is the config key:

```toml
[rag]
collection_prefix="pdf-fixed"   # was: collection="pdf-fixed"
```

## UI changes

None.

---

## Verified Qdrant behaviour

Tested on 2026-12-16 against a throwaway `qdrant/qdrant:v1.19.0`, the version pinned in compose:

| Operation | Result |
|---|---|
| `exists`, `get`, create payload index and delete points through an alias | Work, and act on the target |
| Create the same alias again | Succeeds |
| Create a collection whose name is an alias | Refused, "Alias with the same name already exists" |
| Create an alias whose name is a collection | Refused, "Collection ... already exists" |
| Create an alias to a missing collection | Refused, "Not found" |
| Delete the target collection | Its alias is deleted too |

The dev Qdrant was only read. It holds one collection, `pdf-fixed` (83 points, 2560 dims, cosine, keyword index on `hash`), and no aliases.

---

## Crash windows (PRD section 0, item 5)

| Process dies | State left | Repair |
|---|---|---|
| After the registry commits, before the `user` name exists | Rows copied, no `user` name. Both processes refuse to start | Run the migration again; row b creates the alias |
| After `user`, before `eval` | No `eval` name. Both processes refuse to start | Run the migration again |
| After a collection is created, before its payload index | Both names resolve, so the processes can start. Results are correct; filters on `hash` are unindexed | Run the migration again |
| In ingest | Unchanged from today | Redelivery |

**Rollback:** check out the old code and its config files. It uses `pdf-fixed` directly, so the points of documents indexed through the alias are still searchable. The registry part of the rollback is described in the feature 5 spec. On an install that never had `pdf-fixed`, the old code creates an empty one and documents must be re-ingested.

## Edge cases

1. **Changed `chunk_size` while `pdf-fixed` exists.** The fingerprint is not the legacy one, so no alias is made and new, empty collections are created. An alias here would serve the old chunks as the new index.
2. **Same bytes in `user` and `eval`.** Same point ids, two collections. Deleting by hash in one leaves the other.
3. **Qdrant data lost, registry intact.** The migration fails (6c), and both processes refuse to start.
4. **`reset_index`, then `run_migrations`, after a loss.** There are no rows any more, so an empty collection is created. Documents are re-ingested.
5. **`pdf-fixed` deleted by hand after the upgrade.** Its alias goes with it. Same as case 3.
6. **Two migrations at once.** Both validate and finish (requirement 9).
7. **The registry was migrated by feature 5, but this migration has not run.** Both processes exit with code 2 and name `make run_migrations`.
8. **Fresh install, rollback, upgrade again.** The old code created a `pdf-fixed` beside the real `user` collection. The alias cannot be made. The migration warns and keeps the `user` collection.
9. **`pdf-fixed` has the wrong vector size or distance.** The migration fails with today's message and creates no alias.
10. **`reset_index` runs after feature 5's migration but before this one.** It finds no `user` collection, clears the rows and leaves the points in `pdf-fixed`. The alias then makes them searchable again. They match the index config, and a re-ingest replaces them.
11. **A stale config file with the old key.** Center, the consumer, the server and the tools all refuse to start and name the new key.
12. **`eval` rows without an `eval` collection.** The migration fails as for `user`, but `reset_index` cannot clear `eval` rows until feature 9. Nothing writes `eval` rows before feature 7.

---

## Testing criteria (Gate T list: needs owner approval before test code)

Every test is seen failing before the code that makes it pass (PRD section 0, item 4). Those marked **(I)** run against a real Qdrant in `make test-integration`, with a unique prefix per run, and delete what they create.

### Config and names

- **T1.** Python: the new key loads. The old key alone, and both keys together, are rejected with a message naming `rag.collection_prefix`.
- **T2.** Go: the same three cases.
- **T3.** Every committed config file loads in both readers, and the default fingerprint is still `c988179ffe06`.
- **T4.** `collection_name` gives the two default names. Another `chunk_size` changes both.

### Migration

- **T5 (I).** Legacy collection with points and the pinned fingerprint: the `user` name returns the same points, the target is unchanged, and `eval` is a separate empty collection.
- **T6 (I).** Fresh install: two real collections, each with the keyword index on `hash`, and no alias.
- **T7 (I).** Run twice, for both T5 and T6: no change and no error.
- **T8.** Another fingerprint with the legacy collection present: no alias, two new collections.
- **T9.** `user` rows, no `user` name and no legacy collection: fails, names the collection, the row count and both repairs, and creates nothing for `user`.
- **T10.** After T9, `reset_index --yes` and another run succeed.
- **T11.** `eval` rows without an `eval` collection: fails.
- **T12.** A legacy collection with the wrong size or distance: fails, and no alias is created.
- **T13.** Creation reports "already exists" because another run won: validates and succeeds. Any other creation error fails.
- **T14.** The alias step fails once: the registry is migrated and there is no `user` name. The next run completes.
- **T15.** Real `user` collection and a legacy collection both present: one warning naming both, nothing changed.

### Isolation (section 10 rows, adapter level)

- **T16 (I).** Upsert one hash into `user` and `eval` with different text: each search returns its own text, and deleting the hash in `eval` leaves `user` intact (row "Same bytes").
- **T17 (I).** Upsert one hash under two fingerprints: both point sets stay intact (row "Two recipes").

### Startup and callers

- **T18.** Consumer: either name missing exits 2, names `make run_migrations` and creates nothing. Qdrant unreachable exits 1. Stub mode makes no Qdrant call.
- **T19.** Server: the same cases, apart from stub mode.
- **T20.** `IngestService` given an `eval` event still writes to the `user` collection. This pins requirement 16; feature 7 replaces the test.
- **T21.** `reset_index` clears only the `user` collection and leaves points in `eval`.
- **T22.** `run_eval` without the `user` collection exits 2 before it publishes anything.

### Build

- `make test`, `make test-integration`, `make e2e` and `make e2e-faults` green.
- By hand, on a copy of the dev Qdrant data: the `user` name reports the same point count as `pdf-fixed`, and one known question returns the same hits before and after.

## Dependencies

- Feature 4 (fingerprint, done in 74167aa) and feature 5 (registry, done in d4afef3).
- Blocks features 7 and 8.

## Agent defaults (open for veto)

- **A1 (amends epic decision 11).** The alias is created only when the fingerprint is `c988179ffe06`. Decision 11 named only "a legacy `pdf-fixed` collection exists and the `user` name does not", which would also match after a `chunk_size` change (edge case 1). This is the same rule as feature 5's D1.
- **A2.** The migration fails on rows without a collection (6c) for `eval` as well as `user`.
- **A3.** The old config key is an error even when the new key is also set, because a leftover key suggests a half-edited file.
- **A4.** Edge case 8 gets a warning and not a failure, because the `user` collection and its registry still match each other.
- **A5.** `run_eval` gets the collection check (requirement 18), although the epic does not list it.

## To verify at build time

- `qdrant-client` 1.19.0 behaves as the REST calls above did, and which exception it raises for "already exists".
- The live fingerprint printed by the rebuilt container is `c988179ffe06`, before the migration runs on the dev stack.

---

## Gate 1 checklist

**Completeness**
- [x] Problem is clearly stated
- [x] Goal is specific and measurable
- [x] At least one user story (5)
- [x] Requirements split into must-have, nice-to-have (none) and out of scope
- [x] Out of scope section exists

**Data model**
- [x] No new tables. Collection names, vector settings and the payload index are defined
- [x] Delete strategy: old collections are kept; stated in out of scope and the README requirement

**API design**: no endpoints; the config key change is shown.

**Quality**
- [x] Edge cases listed (12)
- [x] Testing criteria for the happy path (T4–T7, T16, T17)
- [x] Testing criteria for edge cases (T8–T15, T18–T22)
- [x] Dependencies listed
