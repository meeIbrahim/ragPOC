# rag_eval architecture docs

As of 2026-12-31, branch `rag_eval` (HEAD `a6a9402`). This folder describes what is **built** for the evaluation feature: slices 1a to 1d and golden set v1. Where code and specs disagree, these docs follow the code, and each doc lists the differences.

- Behaviour source of truth: `docs/rag-eval-prd.md` (rev 3.1).
- Pre-eval baseline: `docs/architecture.md`, `docs/design-decisions.md`.

## Reading order

| # | Doc | Covers |
|---|---|---|
| 1 | [system-overview.md](system-overview.md) | JTBD, glossary, context, containers and ports, recipe A vs B, end-to-end flow, slice delivery map, what's not built, locked decisions, how to run |
| 2 | [recipe-contract-and-golden-set.md](recipe-contract-and-golden-set.md) | gRPC `Retrieve` / `IndexStatus`, event contracts, `user` / `eval` namespaces, Qdrant collection naming + alias, config fingerprint, golden set schema / lint / freeze / manifest |
| 3 | [analytics-service.md](analytics-service.md) | Module map, SQLite store schema, run state machine, eval run pipeline (readiness, ingest, collect, score, compare + McNemar), HTTP API, config, crash windows, tests |
| 4 | [eval-web-ui.md](eval-web-ui.md) | Request path via center `/eval` proxy, screens, component tree, API client, polling, tests, acceptance |

## Diagram index

Sources are D2 (`diagrams/*.d2`); SVGs sit next to them.

| Area | Diagram | Type |
|---|---|---|
| System | [system-context](diagrams/system-context.svg) | C4 context |
| System | [system-containers](diagrams/system-containers.svg) | Compose containers, ports, stores |
| System | [system-eval-flow](diagrams/system-eval-flow.svg) | Sequence: one eval run end to end |
| System | [system-slices](diagrams/system-slices.svg) | Delivery roadmap |
| System | [system-before-after](diagrams/system-before-after.svg) | `main` baseline vs `rag_eval` additions |
| Contract | [contract-grpc](diagrams/contract-grpc.svg) | gRPC services and messages |
| Contract | [contract-namespaces](diagrams/contract-namespaces.svg) | Document flow, `user` vs `eval` |
| Contract | [contract-collections](diagrams/contract-collections.svg) | Collection naming, fingerprint, alias |
| Contract | [contract-retrieve-sequence](diagrams/contract-retrieve-sequence.svg) | Sequence: `Retrieve` / `IndexStatus` |
| Golden | [golden-pipeline](diagrams/golden-pipeline.svg) | Authoring, lint, freeze, manifest |
| Analytics | [analytics-components](diagrams/analytics-components.svg) | Internal components + external deps |
| Analytics | [analytics-erd](diagrams/analytics-erd.svg) | Store tables |
| Analytics | [analytics-run-states](diagrams/analytics-run-states.svg) | Run state machine |
| Analytics | [analytics-run-sequence](diagrams/analytics-run-sequence.svg) | Sequence: one run across services |
| Analytics | [analytics-scoring](diagrams/analytics-scoring.svg) | Scoring, compare, McNemar |
| UI | [ui-request-path](diagrams/ui-request-path.svg) | Browser, center proxy, analytics |
| UI | [ui-screen-map](diagrams/ui-screen-map.svg) | Navigation |
| UI | [ui-component-tree](diagrams/ui-component-tree.svg) | React components |
| UI | [ui-run-control-sequence](diagrams/ui-run-control-sequence.svg) | Sequence: trigger and poll a run |
| UI | [ui-compare-flow](diagrams/ui-compare-flow.svg) | Two runs to deltas, flips, McNemar |

## Rendering

From the repo root, with d2 0.10.x:

```sh
for f in docs/rag-eval/diagrams/*.d2; do d2 --layout=elk "$f" "${f%.d2}.svg"; done
```

Sequence diagrams print a warning that `shape: sequence_diagram` is a legacy name that D2 1.0 removes. They still render on 0.10.x.

## Notable code-vs-spec differences

The detail is in each doc's last section. The most important ones:

- The analytics store is **SQLite**. There is no outbox table: the `QUEUED` run row is the outbox. Fencing uses status-guarded `UPDATE`s plus the `one_active_run` unique index, with no claim token.
- `SCORING -> FAILED` is a run transition in code (`services/analytics/src/analytics/store/models.py:35`) but is missing from PRD §8.
- Readiness timings differ by source. The PRD says 10 min / 45 min, the spike and epic amendment say 5 / 7 min, and compose config sets 300 s / 480 s.
- The 100-hash cap is config (`[rag].max_document_ids`), not part of the proto.
- The recipe registry file is `<prefix>-<fingerprint>.db`. PRD §6.5 says it is named after the collection.
- The SPA has no web container; it is built into the center image. The root `README.md` omits ports 8090 (analytics) and 50052 (recipe B).
- Code gaps no spec covers: INCOMPLETE runs are never re-scored after a scorer bump. A crash during the initial send wave is repaired only by the stall resend.
