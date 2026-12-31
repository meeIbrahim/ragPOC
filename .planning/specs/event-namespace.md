# Spec: Event `namespace` (schemas, fixtures, Go and Python codecs)

**Created**: 2026-12-16
**Status**: done (merge f75c52b)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-recipe-contracts`, feature 2
**Source**: `docs/rag-eval-prd.md` rev 3.1: S6, S11, section 6.3 (ingest and status events), section 10 row "Status event without `namespace` (old producer)"; epic decisions 5 and 6
**Size**: S (about 1 day)

---

## Problem

The ingest event (center to recipe) and the status event (recipe to center) say nothing about which index a document belongs to. Slice 1a adds an `eval` namespace next to today's implicit `user` one. Without a namespace field on the wire, the recipe cannot route an eval document to its own collection (feature 7). Center also cannot tell an eval status event from a user one, so it cannot skip it (feature 3, S17). The contract change has to land first, on both sides, with fixtures, because the Go and Python suites test against the same files.

## Goal

- Both event schemas accept an optional `namespace` (`user` or `eval`). A missing field means `user`, so every event produced today stays valid and keeps its meaning.
- Python `IngestEvent.parse` returns the namespace (default `user`). Python `StatusEvent` carries one (default `user`) and always writes it.
- Go `DecodeStatus` returns the namespace (default `user`). Go `StreamIngestionEvent` carries one, and center's outbox worker always publishes `"namespace":"user"` (decision 6).
- Every invalid namespace value (unknown string, `""`, `null`, wrong type) is rejected by the schema, by Go and by Python. None of them is ever read as `user`.
- The fixture tests on both sides list the new fixtures explicitly, and an old fixture without `namespace` still decodes as `user` on both sides.

Measured by: `make test` green, with the T-list below added and each test seen failing before the code that makes it pass.

## User stories

- As **center's status handler** (feature 3), I want `DecodeStatus` to give me a typed namespace, so that I can ack `eval` events without touching `document_store`.
- As the **recipe's stream consumer** (feature 7), I want `IngestEvent.namespace`, so that I can pick the collection and registry namespace, and I want `StatusEvent(namespace=...)`, so that I can echo it.
- As **`ingest_file` and analytics** (feature 9, slice 1b), I want a schema and fixtures that define an eval ingest event, so that what I publish is what the recipe parses.
- As an **operator running an old producer** during a rolling deploy, I want events without `namespace` to keep working as `user`, so that a partial deploy does not drop or misroute events.

---

## Requirements

### Must have

**Schemas (`contracts/events/`)**

1. `ingest_event.schema.json` and `status_event.schema.json` gain the property `"namespace": {"enum": ["user", "eval"]}`, with a description: "Index namespace. Missing means user. Center always writes user (decision 6). The status event echoes the ingest event's value." It is not added to `required`. `additionalProperties` stays `true`. `schema_version` stays `1`: the change is additive, and a missing field has a defined meaning.

**Python (`services/rag-service/src/rag/transport/status_event.py`)**

2. A new `class Namespace(StrEnum)` with `USER = "user"` and `EVAL = "eval"`, next to `Status` and `Reason`.
3. `IngestEvent` gains `namespace: Namespace`. `parse` sets it like this: key absent → `Namespace.USER`. Key present → it must be a string in the enum; otherwise `InvalidEventError` with a message naming `namespace`. That covers `null`, `""`, `"prod"`, `"USER"`, `1` and `true`. Python stays the strict side, as the module docstring says.
4. `StatusEvent` gains `namespace: Namespace = Namespace.USER`. `__post_init__` coerces a plain string through `_coerce`, as it does for `reason`; an unknown value raises `InvalidEventError`. `indexed()` and `failed()` take a keyword-only `namespace` argument (default `Namespace.USER`).
5. `StatusEvent.to_dict()` **always** writes `"namespace"`, `"user"` included. It goes right after `"attempts"`.

**Go (`services/center/internal/events/`)**

6. `type Namespace string` with `NamespaceUser Namespace = "user"` and `NamespaceEval Namespace = "eval"`, plus a `knownNamespaces` set, following the `Outcome` and `FailureReason` pattern.
7. `StreamIngestionEvent` gains `Namespace Namespace \`json:"namespace"\``, without `omitempty`, placed after `Attempts`.
8. `StatusEvent` gains `Namespace Namespace`. `DecodeStatus` sets it like this: key absent → `NamespaceUser`. Key present with a value that is `null`, not a string, `""` or not in `knownNamespaces` → an error wrapping `ErrInvalidStatusEvent`. **This is a deliberate exception** to the decoder's "null counts as absent" rule: reading a broken eval event as `user` is exactly the S17 corruption. The doc comment on `DecodeStatus` says so. Error texts:
   - `null`: `namespace must be "user" or "eval", got null`
   - `""` or another unknown string: `unknown namespace "<value>"` (clipped)
   - wrong type: the existing `field "namespace": ...` type error
9. `outbox.Worker` sets `Namespace: events.NamespaceUser` on every `StreamIngestionEvent` it publishes (decision 6).

**Fixtures (`contracts/events/fixtures/`)**

10. Go-generated ingest fixtures (`go test ./internal/events -update`):
    - `ingest_event.json`, `ingest_event_millis.json` and `ingest_event_whole_second.json` are regenerated. They now contain `"namespace":"user"`.
    - New `ingest_event_eval.json`: the `ingest_event.json` base with `Namespace: NamespaceEval`, generated from the struct. Center never publishes it; it pins the bytes `encoding/json` would emit.
11. New hand-written legacy fixture `ingest_event_no_namespace.json`: byte-for-byte today's `ingest_event.json`, with no `namespace` key. It is **not** in Go's generator list (Go cannot emit it any more). A Go test decodes it into `StreamIngestionEvent` and checks that `Namespace` is empty. Center never consumes ingest events, so Go assigns no default here.
12. Valid status fixtures (hand-written):
    - `status_indexed.json`, `status_failed_retryable.json`, `status_failed_permanent.json` and `status_failed_poison.json` gain `"namespace":"user"`.
    - New `status_indexed_eval.json`: INDEXED, `eval`, attempts 0. Same hash as the user fixtures; feature 3 uses it.
    - New `status_failed_eval.json`: FAILED, `eval`, retryable `true`, `DEPENDENCY_UNAVAILABLE`, attempts 1 (the phantom-outbox case, S17).
    - New `status_indexed_no_namespace.json`: byte-for-byte today's `status_indexed.json` (old producer).
13. Invalid status fixtures (`invalid/`):
    - `status_namespace_unknown.json` (`"prod"`)
    - `status_namespace_empty.json` (`""`)
    - `status_namespace_null.json` (`null`)
    - `status_namespace_wrong_type.json` (`1`)

**Tests that list fixtures exhaustively**

14. Go `TestValidStatusFixtures` gains a `namespace` column and the 3 new files. `TestInvalidStatusFixtures` gains the 4 new files with their expected reasons. `TestIngestEventFieldNames` expects 9 keys including `namespace`.
15. Python `test_fixture_sets_are_not_empty`: ingest count 3 → 5, valid status count 4 → 7. The serializer round-trip tests (`test_serializer_output_equals_the_fixture` and the normalising variant) skip the files in an explicit `LEGACY_FIXTURES = {"status_indexed_no_namespace.json"}` set. A separate test asserts that each legacy file has no `namespace` key, that the schema accepts it, and that it decodes as `user`. That way the exclusion cannot quietly grow.

### Nice to have

- `test_schema_enums_match_the_python_enums` also pins `Namespace` against both schemas' `namespace.enum`, and asserts the two schemas list the same values.

### Out of scope

- The consumer using the namespace: collection and registry routing, and echoing `event.namespace` into status events (feature 7). Until then the consumer parses `namespace` but builds every `StatusEvent` with the default `user`.
- Center's eval skip in `internal/status/handler.go` (feature 3). This spec only gives the handler `ev.Namespace`.
- `rag.tools.ingest_file --namespace` and its `--wait` match on namespace (feature 9). `ingest_file` keeps publishing without a `namespace` key, which still means `user`.
- The proto `Namespace` enum and its mapping to the event strings (features 1 and 8).
- `service_id` on events (slice 2 and 3).
- Bumping `schema_version`.

---

## Data model

None. No DB table changes on either side (epic notes: no center migration in this epic).

## API changes: event contract

Ingest event, as center publishes it after this change (Go field order):

```json
{"id":"9b2c0f1e-0000-4000-8000-0000000000a1","hash":"ba78…15ad","filename":"report.pdf","bucket_path":"ba/78/ba78…15ad","size":1048576,"attempts":0,"namespace":"user","created_at":"2026-10-14T10:00:00.123456789Z","schema_version":1}
```

Eval ingest event (`ingest_event_eval.json`): the same, with `"namespace":"eval"`.

Status event, as Python produces it:

```json
{"id":"5c1e7d2a-0000-4000-8000-0000000000b1","hash":"ba78…15ad","status":"INDEXED","attempts":0,"namespace":"eval","chunk_count":12,"created_at":"2026-10-14T10:00:05.123456Z","schema_version":1}
```

| Payload `namespace` | Schema | Python `IngestEvent.parse` | Go `DecodeStatus` |
|---|---|---|---|
| absent | valid | `USER` | `NamespaceUser` |
| `"user"` | valid | `USER` | `NamespaceUser` |
| `"eval"` | valid | `EVAL` | `NamespaceEval` |
| `"prod"`, `"USER"`, `""` | invalid | `InvalidEventError` | invalid, log and ack |
| `null` | invalid | `InvalidEventError` | invalid, log and ack (exception to null-as-absent) |
| `1`, `true`, `{}` | invalid | `InvalidEventError` | invalid, log and ack |

Field naming: snake_case JSON and lowercase string values, matching the PRD's `user | eval` and epic decision 1 ("events keep the strings").

## UI changes

None.

---

## Edge cases

1. **Old producer, no `namespace`.** Center before this change, or `ingest_file` until feature 9. The payload decodes as `user` on both sides (legacy fixtures, PRD section 10 row).
2. **Case variant `"USER"` or `"Eval"`.** Rejected, not normalised. One canonical spelling keeps the schema, Go and Python in agreement.
3. **`null` namespace on a status event.** Rejected in Go, against the decoder's general rule. Treating it as `user` would apply a possibly-eval event to a user document (S17).
4. **Empty string.** Go's `fieldReader.str` returns `""` for both absent and `""`. The decoder must check key presence itself, or `""` would silently become `user`. T7 covers this.
5. **Duplicate `namespace` key in one JSON object.** Go's `encoding/json` and Python's `json` both keep the last value, so the two sides agree. No special handling; this matches every other field today.
6. **Deploy order.** Feature 2 alone creates no eval producer. A new Python consumer that receives an old event reads `user`. An old Go decoder that receives a new status event ignores the unknown field, so behaviour is unchanged for `user`. An old Python consumer that receives a new center event ignores `namespace` (`additionalProperties: true`), which is correct for `user`. The eval risk ("old consumer indexes eval into user") is the epic's, and is mitigated by features 3 and 7 shipping before feature 9.
7. **Consumer between feature 2 and feature 7.** It parses an eval namespace but replies `namespace=user`. No eval producer exists in that window, so this cannot be hit. Feature 7's spec removes it.
8. **Serializer round-trip and legacy fixtures.** Python always writes `namespace`, so it cannot reproduce a legacy fixture. The exclusion is an explicit named set with its own test (requirement 15), not a glob tweak.

---

## Testing criteria (Gate T list: needs owner approval before test code)

Every test is seen failing before the code that makes it pass (PRD section 0, item 4).

### Contract and schema (Python, `tests/test_contracts.py`)

- **T1.** Both schemas declare `namespace` with enum exactly `{"user", "eval"}`, not in `required`, and equal to `{n.value for n in Namespace}`.
- **T2.** The schema accepts every ingest fixture (now 5) and every valid status fixture (now 7). It rejects every invalid status fixture, including the 4 new namespace ones.
- **T3.** The ingest schema rejects the mutations `namespace` ∈ {`"prod"`, `"USER"`, `""`, `null`, `1`, `true`}.

### Python codec

- **T4.** `IngestEvent.parse`: `ingest_event_eval.json` → `EVAL`; the 3 regenerated Go fixtures → `USER`; `ingest_event_no_namespace.json` → `USER` (section 10 row, Python side).
- **T5.** `IngestEvent.parse` raises `InvalidEventError` matching `namespace` for each mutation in T3.
- **T6.** `StatusEvent`:
  - the default is `user`, and `to_dict()` contains `"namespace":"user"`
  - `indexed(..., namespace="eval")` and `failed(..., namespace=Namespace.EVAL)` write `"eval"`
  - an unknown namespace in the constructor or a factory raises `InvalidEventError`
  - the output validates against the schema for both namespaces
- **T6a.** The serializer round-trip reproduces all 6 non-legacy status fixtures (the rebuild helper passes `namespace`). The legacy-set test asserts each legacy file has no `namespace` key, passes the schema, and is in the glob, so the count stays 7.

### Go (`internal/events`)

- **T7.** `TestValidStatusFixtures`: the 4 updated user fixtures → `NamespaceUser`; the 2 eval fixtures → `NamespaceEval`; `status_indexed_no_namespace.json` → `NamespaceUser` (section 10 row, Go side). The table and glob counts match (7).
- **T8.** `TestInvalidStatusFixtures`: each of the 4 new files is rejected with its own message: `unknown namespace "prod"`, `unknown namespace ""`, `namespace must be "user" or "eval", got null`, `field "namespace"`.
- **T9.** `TestIngestEventFixtures`:
  - the 3 regenerated fixtures and the new `ingest_event_eval.json` match `json.Marshal` byte for byte
  - each fixture's `namespace` matches the struct's after a round trip
  - a guard checks that `"namespace":"user"` (or `"eval"`) is in the marshalled bytes before `-update` writes
- **T10.** `TestIngestEventFieldNames`: 9 keys, including `namespace`.
- **T11.** The legacy ingest fixture unmarshals into `StreamIngestionEvent` with an empty `Namespace`, and is not in the generator list (so `-update` cannot rewrite it).

### Go (`internal/outbox`)

- **T12.** The outbox worker publishes `Namespace == events.NamespaceUser` (assert on the fake producer's captured event). The `producer_integration_test` round trip includes the field.

### Build

- **T13.** `make test` green (Go plus Python, and `proto-check` first, unchanged).

## Dependencies

- None blocking. Feature 1 is merged, but this feature does not use the proto.
- Blocks: feature 3 (needs `StatusEvent.Namespace` and the eval fixtures), feature 5 (uses `Namespace`), feature 7 (needs `IngestEvent.namespace` and `StatusEvent(namespace=...)`), feature 9.
- Tools: `go test ./internal/events -update` to regenerate the Go-owned ingest fixtures; `jsonschema` (already a test dependency).

## Agent defaults (open for veto)

- **A1.** File names for the new fixtures as listed in requirements 10–13.
- **A2.** `namespace` sits after `attempts` in both Go's struct order and Python's `to_dict()` order.
- **A3.** Invalid ingest-namespace cases live as parametrized Python mutations (T3, T5), not as files under `invalid/`. That glob feeds every file to `DecodeStatus`, and Go never decodes ingest events.
- **A4.** `Namespace` lives in `rag.transport.status_event` beside `Reason`, which adapters already import from there. Feature 5 may move both to a neutral module if the layering bothers it.

---

## Gate 1 checklist

**Completeness**
- [x] Problem is clearly stated
- [x] Goal is specific and measurable (`make test` green with T1–T13, each seen failing first)
- [x] At least one user story (4)
- [x] Requirements split into must-have, nice-to-have and out of scope
- [x] Out of scope section exists

**Data model**: not applicable (no tables).

**API design** (event contract)
- [x] Field naming matches the project convention (snake_case JSON, lowercase values per epic decision 1)
- [x] Payload examples included, plus a decode table for every input class
- [x] Backward compatible: optional field, `additionalProperties` unchanged, `schema_version` unchanged

**Quality**
- [x] Edge cases listed (8)
- [x] Testing criteria for the happy path (T4, T6, T7, T9, T12)
- [x] Testing criteria for edge cases (T3, T5, T8, T11, legacy fixtures)
- [x] Dependencies listed
