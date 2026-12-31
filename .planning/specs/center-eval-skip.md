# Spec: Center skips eval status events, `/ask` sends `namespace=user`

**Created**: 2026-12-16
**Status**: done (merge cf7229b)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-recipe-contracts`, feature 3
**Source**: `docs/rag-eval-prd.md` rev 3.1: S17, S18, sections 6.3 and 6.4, section 10 rows "Eval status event reaches center" and "Status event without `namespace`"; epic decisions 5 and 7
**Size**: S

---

## Problem

Center applies every valid status event to `document_store`, matching on `(hash, retries)` and `status = PROCESSING`. It ignores the namespace. If an eval document has the same bytes as a user document that is still `PROCESSING` at the same attempt number, the eval event changes the user document:

| Eval event | What center does to the user document today |
|---|---|
| `INDEXED` | Marks it `INDEXED`, although the user index may not contain it |
| `FAILED`, retryable, attempts left | Bumps `retries` and inserts an outbox row for a retry nobody needs. The real user event for the old attempt is then stale and is dropped |
| `FAILED`, permanent or out of attempts | Marks it `FAILED` with the eval run's reason |

Nothing produces eval events yet. Feature 9 and slice 1b will, so this has to ship first.

Separately, center's `/ask` sends no namespace. The contract reads that as `user`, so the result is correct, but only by default. S18 requires center to state it.

## Goal

- An eval status event is acknowledged and causes **zero** store calls, whatever its status.
- User events, and events with no `namespace`, behave exactly as today.
- Every `AskStreamRequest` from center carries `NAMESPACE_USER`.

Measured by: `make test` and `make e2e` green, with T1–T7 below in place and shown to fail as described there.

## User stories

- As a **user who uploaded a document**, I want its status to reflect only my own document's indexing, so that an evaluation run on the same file cannot mark it ready or failed.
- As someone **running an evaluation**, I want my eval events acknowledged by center, so that they do not pile up as pending entries on the shared status stream.
- As an **operator**, I want each skipped event logged with its hash and attempt, so that I can tell "skipped on purpose" from "lost".
- As a **user asking a question**, I want answers only from user documents, so that golden-set files never appear as sources.

---

## Requirements

### Must have

**Status handler (`internal/status/handler.go`)**

1. After `DecodeStatus` succeeds and before any store call, an event whose namespace is not `user` is logged and acknowledged (`Handle` returns `true`).
2. The condition is `ev.Namespace != events.NamespaceUser`, not `== NamespaceEval`. Only `user` may reach the store, so a namespace added to the decoder later is skipped until someone handles it here.
3. The skip is one `INFO` line with entry id, hash, attempts, status and namespace. Hash stays clipped, as in the other log lines.
4. The skip does not depend on store health. It makes no `ApplyIndexed`, `ApplyFailed` or `Ping` call.
5. The `user` path does not change: same store arguments, same entry timeout, same ack rules.

**Ask client (`internal/ragclient/client.go`)**

6. `AskStream` sets `Namespace: ragv1.Namespace_NAMESPACE_USER` on every request, with or without document hashes.
7. The namespace is fixed inside `ragclient`. `AskStream`'s Go signature does not change, so no caller can ask for `eval`.
8. The comment on `New` says that `[rag_grpc]` is the default recipe (decision 7). No config key is added.

**Docs**

9. `docs/architecture.md`: the ingestion diagram shows eval events being acknowledged with no DB write, and the Ask diagram shows `namespace=user` on `AskStream`.

### Nice to have

- None.

### Out of scope

- Decoding or validating `namespace`. Feature 2 did it, including rejecting null, empty and unknown values (decision 5).
- The recipe honouring `namespace` on `Ask*` (feature 8). Until then the recipe ignores the field and searches its only collection.
- Any eval event producer (feature 9, slice 1b), and an e2e with a real one (feature 9).
- Storing, counting or showing eval status in center. Analytics reads readiness from `IndexStatus` (S16, S24).
- Choosing among recipes, or a "default recipe" config key (slice 2).
- Repairing user documents already changed by an eval event. No eval producer has existed, so there are none.

---

## Data model

No change. No migration.

## API changes

None to HTTP, the `.proto` or the event schemas. One existing gRPC field is now set:

```text
AskStreamRequest { query: "...", document_ids: [...], namespace: NAMESPACE_USER }
```

## UI changes

None.

---

## Crash and failure windows

The skip adds no write path. It removes one for eval events.

| Process dies | State left | Repair |
|---|---|---|
| After the skip, before `XACK` | Entry pending, DB untouched | The recovery pass reclaims it and skips it again. Skipping is idempotent |
| `XACK` fails | Same | Same. `Worker.ack` already logs it |

## Edge cases

1. **Same hash, same attempt, user document `PROCESSING`.** The case this spec exists for. The user document and outbox do not change, and the user's own event still applies afterwards.
2. **No `namespace` (old producer).** Decodes as `user` and takes the normal path.
3. **Null, empty or unknown `namespace`.** `DecodeStatus` rejects it. The entry is logged as invalid and acknowledged, and is never applied as `user`.
4. **Store down when an eval event arrives.** The handler acknowledges it without the store. If the worker is already paused on an earlier user event, the eval event waits behind it, as any event does.
5. **Eval and user events in one batch.** Each entry is judged alone. A skipped entry does not affect its neighbours.
6. **Consumer group recreated at ID 0.** Old eval events are replayed and skipped again.
7. **Eval entry past the poison threshold.** The worker drops it before the handler runs. Either way it is acknowledged with no DB write.
8. **Center rolled back to a build without this change after eval producers exist.** The old build applies eval events to user documents. Stop eval ingestion before such a rollback.
9. **New center, old recipe.** A recipe built before the proto field ignores it and answers as today.

---

## Testing criteria (Gate T list: needs owner approval before test code)

### Status handler (`internal/status/handler_test.go`)

- **T1.** Store spy: `status_indexed_eval.json` and `status_failed_eval.json` are each acknowledged with zero `ApplyIndexed`, `ApplyFailed` and `Ping` calls. The spy returns an error from every method, so a call would also lose the ack.
- **T2.** Real SQLite (`testutil.NewSQLite`), section 10 row "Eval status event reaches center". A user document is `PROCESSING` with the event's hash and attempt. After each eval event below, the entry is acknowledged, and the `document_store` row (including `updated_at`) and the outbox are unchanged:
  - `INDEXED`
  - `FAILED`, retryable, attempts left
  - `FAILED`, permanent (inline payload; there is no such fixture)
- **T3.** Real SQLite: after the skipped eval `INDEXED`, the matching **user** `INDEXED` event marks the document `INDEXED`. The skip does not consume the user's transition.
- **T4.** Section 10 row "Status event without `namespace`": `status_indexed_no_namespace.json` makes exactly one `ApplyIndexed` call, with the fixture's hash and attempt.
- **T5.** The skip logs one line containing the entry id, hash, attempts, status and `namespace=eval`.

### Ask client (`internal/ragclient/client_test.go`)

- **T6.** The request the fake server receives has `NAMESPACE_USER`, with a document selection and without one. Extends `TestAskStreamSendsQueryAndHashes`.

### Build

- **T7.** `make test` and `make e2e` green. The existing user-path handler tests pass without edits.

### How each test is seen failing (PRD section 0, item 4)

- T1, T2, T3, T5 and T6 fail against today's code. T3 must assert the state after the eval event as well as after the user event, because the final state alone is already `INDEXED` today.
- T4 passes today, because it guards existing behaviour. It is shown to fail by temporarily making the handler skip every event, then restoring the condition.

## Dependencies

- Feature 1 (`NAMESPACE_USER` in the generated Go code): done, 49af546.
- Feature 2 (`StatusEvent.Namespace`, eval and legacy fixtures): done, f75c52b.
- Blocks: feature 9. Must be deployed before any eval producer, including slice 1b's analytics.

## Agent defaults (open for veto)

- **A1.** Skip everything that is not `user`, rather than only `eval` (requirement 2).
- **A2.** Log the skip at `INFO`, the level used for stale events. Volume is a few events per run with the 4-document corpus.
- **A3.** The namespace is a constant in `ragclient`, not a parameter or a config key.
- **A4.** T2 and T3 use the real SQLite store as well as the T1 spy. The spy proves no call is made; the real store proves the user's row and outbox are safe, which is what section 10 asks for.
- **A5.** No new contract fixture. The permanent eval failure is an inline payload in T2.
- **A6.** No e2e here. Feature 9 covers it with a real eval ingest.

---

## Gate 1 checklist

**Completeness**
- [x] Problem is clearly stated
- [x] Goal is specific and measurable
- [x] At least one user story (4)
- [x] Requirements split into must-have, nice-to-have (none) and out of scope
- [x] Out of scope section exists

**Data model**: not applicable, no change.

**API design**: no new endpoint; the one changed request is shown.

**Quality**
- [x] Edge cases listed (9)
- [x] Testing criteria for the happy path (T1, T6)
- [x] Testing criteria for edge cases (T2, T3, T4)
- [x] Dependencies listed
