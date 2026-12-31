# Spec: Recipe B compose profile and multi-recipe config

**Created**: 2026-12-29
**Status**: done (merge 6e79b29)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-retrieval-e2e`, feature 10
**Source**: epic brief #10, Decisions 10, 16, 1, 13, 19, 22; epic risks "Slice 1a must land first" (S17) and "Shared host Ollama"; PRD rev 3.1 S2, S6, S17, S19, S20, S21, section 10 row "Two recipes ingest the same document", section 11 slice 1c; #9 spec D2 (analytics depends on infrastructure only, so B needs no new dependency rule) and A3 (K2 drift guard)
**Size**: M (1–1.5 days)

---

## Problem

Slice 1b can evaluate one recipe, but the job to be done is to compare two recipes on the same golden set. Only recipe A exists in compose. There is no second consumer and server with their own config, stream and index, and analytics knows only one recipe. Until a second recipe can be indexed and evaluated, #11 (compare) has nothing to compare.

## Goal

- `make stack-b` starts recipe B next to the full stack. It has its own `rag-migrate-b`, `rag-consumer-b` and `rag-server-b`, its own config (`chunk_size = 500`, `chunk_overlap = 75`), ingest stream, consumer group, registry volume and fingerprint-named Qdrant collections. Its server listens on `127.0.0.1:50052`.
- Analytics lists both recipes. `GET /recipes` shows A and B reachable with different fingerprints.
- One committed acceptance script indexes the eval corpus into B through analytics only and gets a `COMPLETE` run on B. It then shows the two recipes did not touch each other's points, that B's `user` collection stayed empty, and that center did not change. This meets the slice 1c criterion for #10 and gives #11 a `COMPLETE` run on each recipe.

## User stories

1. As the eval owner, I run `GROQ_API_KEY="$GROQ" make stack-b` and get recipe A, recipe B and analytics, all healthy. Then `POST /runs {"recipe":"B"}` indexes the eval corpus into B and ends `COMPLETE`.
2. As the eval owner, I read `GET /recipes` and see A and B with different fingerprints, so a run on B cannot silently be a run on A.
3. As a user of the app, I upload documents as before. Recipe B never sees them, because center only publishes to recipe A's stream, and B's eval status events never change my documents (S17).
4. As the eval owner, I run plain `make stack` and get only recipe A, as today. `make down` and `make demo-reset` stop and clean recipe B too, so it never outlives the stack.

---

## Owner decisions (Q&A 2026-12-29)

- **D1 — Scope: brief plus a COMPLETE run on B.** In scope: the compose profile, `deploy/config.recipe-b.toml`, both recipes in both analytics configs, the two brief tests, and a live acceptance where a run on B reaches `COMPLETE` through analytics only. Out of scope: a host dev loop for recipe B (no `run_worker_b` / `run_server_b`).
- **D2 — B is opt-in.** `make stack` is unchanged and starts recipe A only. A new `make stack-b` starts the `app` and `recipe-b` profiles. `make down` and `scripts/demo-reset.sh` always pass `--profile recipe-b` as well. `rag-server-b` gets `GROQ_API_KEY` from the shell exactly like `rag-server`, because the server refuses to start without it. Retrieve itself makes no Groq call.
- **D3 — "Two recipes ingest the same document" is a live acceptance check.** Analytics indexes the corpus into A and into B. The script then reads Qdrant over REST and checks three things: A's eval point count did not change while B indexed, B's eval point count equals the sum of B's registry `chunk_count`, and the two collection names differ. Unit tests also check that the two configs give different fingerprints and collection names. No new rag-service integration test.

**Agent defaults (open for owner veto):**

- **A1 — Recipe B config.** `deploy/config.recipe-b.toml` is a full copy of `deploy/config.compose.toml`. Only these values differ:
  - `[rag].chunk_size = 500`, `[rag].chunk_overlap = 75` (Decisions 10, 16).
  - `[rag].collection_prefix = "recipe-b"`, so its collections read `recipe-b-<fingerprint>-{user,eval}`. The fingerprint alone already keeps the names apart. The prefix makes them readable and keeps B away from the legacy `pdf-fixed` alias logic.
  - `[redis].stream = "ingest.docs.recipe-b"`, `[redis].consumer_group = "rag-recipe-b"` (Decision 10).
  - `[rag_grpc].host = "rag-server-b"`. Python does not read it (only center does), but it documents where the server lives.

  Everything else is equal, including `[redis].status_stream = "ingest.status"` (B's eval status events go to the shared stream, and center skips them by S17), `embedding_model`, `embedding_dim`, `query_instruction`, `min_score`, `max_k` and `[rag.consumer]`. `[sqlite].dir` stays `/data/rag`, because B gets its own volume (A2). The `[go*]` tables are copied as well, so the drift guard (R1) is a plain equality after masking.
- **A2 — Compose services under `profiles: ["recipe-b"]`.** They mirror recipe A's three services:
  - `rag-migrate-b`: same image and build as `rag-migrate`. It mounts `./deploy/config.recipe-b.toml:/config/config.toml:ro` and `rag_db_b:/data`, and depends on `qdrant` being healthy.
  - `rag-consumer-b`: like `rag-consumer`, with B's config and `rag_db_b`. It has **no** `RAG_STUB_MODE` (B is never stubbed), and it keeps `init: true`, `extra_hosts` and `restart: unless-stopped`. It depends on `rag-migrate-b` completing and `redis` being healthy.
  - `rag-server-b`: like `rag-server`, with B's config and `rag_db_b`, `GROQ_API_KEY: ${GROQ_API_KEY:-}`, `ports: ["127.0.0.1:50052:50051"]`, and the same healthcheck on 50051 inside the container. It depends on `rag-migrate-b` completing.
  - A new named volume `rag_db_b`.
  - The profile is `recipe-b` only, not `app`. B needs only the infrastructure services (which have no profile), not center or analytics.
- **A3 — Analytics configs list both recipes.** A second `[[recipes]]` entry: `name = "B"`, `stream = "ingest.docs.recipe-b"`, `stream_max_len = 324000`. The endpoint is `rag-server-b:50051` in `deploy/analytics.compose.toml` and `localhost:50052` in `services/analytics/analytics.toml`. K2 already masks recipe endpoints, so the drift guard needs no new mask. Recipe A stays first.
- **A4 — Lint checks both chunkers.** `[lint].recipe_configs` lists both recipe configs: `["../../deploy/config.compose.toml", "../../deploy/config.recipe-b.toml"]` on the host, and `["config.compose.toml", "config.recipe-b.toml"]` in the compose copy (K2 masks this key). Probe on 2026-12-29: `analytics golden lint` against a 500/75 copy of the config passes clean on golden v1, with the same `golden_version`.
- **A5 — The loader rejects recipes that share a stream or an endpoint.** This is a small change to `analytics.config`. Two `[[recipes]]` entries with the same `stream` would send B's ingest events to A's consumer, and B's readiness would then time out after 7 min. Two entries with the same `endpoint` would evaluate one recipe under two names. Both become load problems that name both recipes, like the existing duplicate-name check.
- **A6 — Makefile.**
  - `stack-b`: the same `GIT_SHA` rule as `stack`, then `docker compose --profile app --profile recipe-b up -d --build`, and it prints the compose project and the sha.
  - `down`: `docker compose --profile app --profile recipe-b down`.
  - `stack` is unchanged.
- **A7 — `scripts/demo-reset.sh`** passes `--profile app --profile recipe-b` to `down -v`, so B's containers stop first and `rag_db_b` is deleted with the other volumes. The volume listing already filters on the project label, so `rag_db_b` shows up in the confirmation list without any change.
- **A8 — e2e override.** `docker-compose.e2e.yml` gets `rag-server-b: { ports: !reset [] }`, like analytics in #9 A5. `scripts/e2e.sh` never enables `recipe-b`, but a full `up` with the profile must not clash with the dev stack's port 50052.
- **A9 — Acceptance script `scripts/acceptance/recipe_b.py`.** It uses the stdlib only and reuses `slice_1b.py`'s helpers (`urllib_http`, `wait_terminal`, `compare_metrics`, `default_compose_project`, `golden_item_count`) by import. It is not part of `make test`. Flags: `--base-url` (default `http://127.0.0.1:8090`), `--qdrant-url` (default `http://127.0.0.1:6333`), `--center-url` (default `http://127.0.0.1:8080`), `--compose-project`, `--skip-reset`, `--deadline-s` (default 1800) and `--out`. Steps:
  1. **Preflight.** `GET /healthz` returns `200`. `GET /recipes` shows A and B `reachable: true` with non-null, **different** fingerprints. Neither recipe has a `QUEUED` or active run. Any failure exits 2 without changing anything.
  2. **Reset B's eval index** (unless `--skip-reset`): `docker compose -p <project> exec -T rag-consumer-b python -m rag.tools.reset_index --namespace eval --yes`. It runs in the container, because B's registry lives in `rag_db_b` (#0 gotcha). Recipe A is not reset.
  3. **Center snapshot.** Read center's document list (the existing list endpoint, which the plan names) and record the count and statuses.
  4. `POST /runs {"recipe":"A"}` and wait for `COMPLETE`. It may already be indexed (Decision 13: `time_to_index_s` null). Then read A's eval point count from Qdrant (`<A prefix>-<A fingerprint>-eval`). The prefixes come from the two recipe configs, parsed with `tomllib`.
  5. `POST /runs {"recipe":"B"}` returns `202 PREPARING`. Wait for `COMPLETE`. After a reset, `time_to_index_s` must be non-null (B indexed from scratch, through analytics only).
  6. **No point overwrites (D3).** A's eval point count equals step 4's value. B's eval collection exists, its name differs from A's, and its point count equals the sum of `chunk_count` over B's `eval` registry rows. Those rows are read with `docker compose exec -T rag-consumer-b python -c ...` on the registry file. B's eval collection holds points for every manifest hash (a Qdrant count with a payload filter per hash).
  7. **Eval-only by construction.** B's `user` collection has 0 points. Center's document list equals step 3's snapshot (S17: B's eval status events changed nothing).
  8. **Comparable pair for #11.** A's and B's runs share `golden_version`, `corpus_hash` and `k`. Their fingerprints differ. Each has one record per golden item, and the item count comes from `evals/golden.jsonl`.

  It prints one PASS/FAIL line per check, and B's metrics and `time_to_index_s` at the end. It exits 0 when all checks pass, 1 on any FAIL, and 2 on preflight or setup problems. It never deletes analytics runs. Helper tests go in `scripts/acceptance/test_recipe_b.py` and run the same way as #9's (`cd services/analytics && uv run pytest ../../scripts/acceptance`).
- **A10 — Docs.** The `docker-compose.yml` header lists the `recipe-b` profile and `make stack-b`. The analytics README "Running in compose" section gets a recipe B paragraph: start, port 50052, eval-only, and the acceptance command. After acceptance passes, the epic's row 10 and the first slice 1c success criterion are updated.

---

## Requirements

### Must have

- `deploy/config.recipe-b.toml` (A1).
- The `rag-migrate-b`, `rag-consumer-b` and `rag-server-b` services under the `recipe-b` profile, plus the `rag_db_b` volume (A2).
- Recipe B in `deploy/analytics.compose.toml` and `services/analytics/analytics.toml` (A3). Both recipe configs in `[lint].recipe_configs` (A4).
- The loader rejects a duplicate recipe stream or endpoint (A5), with tests first.
- `make stack-b`, plus `make down` and `demo-reset` covering `recipe-b` (D2, A6, A7). The e2e override entry (A8).
- `scripts/acceptance/recipe_b.py` with helper tests (A9).
- **The acceptance run passes** against `make stack-b` with host Ollama. Its output, B's metrics and B's time to index go in the plan's build notes.
- Docs (A10).

### Nice to have

- A `make acceptance-b` target that wraps the script.
- `GET /recipes` lists the recipes in config order (A, then B). If #8 already does this, the acceptance only asserts it.

### Out of scope

- `GET /compare`, flips and McNemar (#11). This feature only leaves a `COMPLETE` run on each recipe.
- A host dev loop for recipe B (D1).
- Per-recipe readiness timeouts or progress windows. `[run]` stays global (edge 4).
- Running Ollama in compose (B5), a compose e2e scenario for analytics (v2), retiring a recipe (Q3).
- The owner's open #11 question on Hit@5 significance with golden v1 (from #0).
- Any change to rag-service code. If acceptance finds a bug, the fix is a separate commit on this branch, recorded in the build notes.

---

## Data Model

No schema change in analytics or rag-service. A new named volume `rag_db_b` holds B's registry (`/data/rag/recipe-b-<fingerprint>.db`, created by `rag-migrate-b`). New Qdrant collections `recipe-b-<fingerprint>-user` and `recipe-b-<fingerprint>-eval` (S21) live in the shared Qdrant data folder. `make demo-reset` removes both (A7). A new Redis stream `ingest.docs.recipe-b` with consumer group `rag-recipe-b` is created by B's consumer (`xgroup_create(id="0", mkstream=True)`). The consumer reads from id 0, so an XADD from analytics that lands before the group exists is still delivered.

## API Changes

None. The #8 API is unchanged. `GET /recipes` now returns B as a configured recipe. `POST /runs {"recipe":"B"}` is accepted where it returned `404` before.

## UI Changes

None (slice 1d).

---

## Edge Cases

1. **`make stack` without B, analytics lists B.** `GET /recipes` shows B `reachable: false`. `POST /runs {"recipe":"B"}` creates a run that fails in PREPARING with the #4 unreachable reason. That is today's #8/#4 behaviour. Acceptance preflight exits 2 and names B.
2. **No Groq key.** Neither `rag-server` nor `rag-server-b` starts. Both recipes show as unreachable, and preflight exits 2.
3. **Misconfigured shared stream.** Both recipes on `ingest.docs` would let A's consumer take B's ingest events while analytics waits on B. The loader refuses the config at start (A5). R2 pins B's stream in the file.
4. **B indexes slower than the global readiness timeout (420 s).** With 500/75, B has about twice as many chunks, but about the same number of embedded characters as A (size / (size − overlap) is about 1.18 for both). The #0 spike timed only A (252.9 s, slowest gap 150.5 s). If B's run ends `FAILED` "readiness timeout", acceptance FAILs at step 5 and prints the reason. The owner then raises `readiness_timeout_s` / `progress_window_s` in both analytics configs (Decision 1 rule: 1.5× the slowest recipe's corpus time). If B's `time_to_index_s` is above 280 s (two thirds of the timeout), the build notes flag it.
5. **Ollama shared with a user upload during B's indexing.** This is the same risk as #9 edge 10: re-run on an idle stack. One active run at a time (S19) keeps A and B runs from overlapping.
6. **`make stack` after `make stack-b`.** `up` with only `app` leaves B's containers running. That is harmless, because they are eval-only. The README says to run `make down` first for an A-only stack.
7. **Same document in both recipes.** Point ids are `uuid5(hash:chunk_index)`, so A and B produce the same ids for chunk 0 of a document. They land in different collections, so nothing is overwritten. Acceptance step 6 proves it.
8. **B's `user` collection.** The migration creates both namespaces for every recipe, so B's `user` collection exists and must stay empty. Center never publishes to `ingest.docs.recipe-b` (step 7).
9. **Status events from B.** They carry `namespace = eval` on the shared `ingest.status`. Center XACKs them without touching the DB (S17, merged). A center document list that changes during step 5 FAILs step 7.
10. **Fingerprints collide.** This would happen if B's file drifts back to 1000/150. R3 fails, and acceptance preflight exits 2 ("same fingerprint"). This is the misconfiguration #11's `same_fingerprint` flag also catches (Decision 22).
11. **Port 50052 in use on the host.** `make stack-b` fails at publish and says so. Only B is affected; `make stack` still works.
12. **Stale B registry rows after a Qdrant wipe without `demo-reset`.** `rag-migrate-b` refuses to start, with the existing "collection missing, registry has rows" error and its `reset_index` hint. Nothing new is needed.

---

## Testing Criteria

Test IDs for owner approval. **C** = config loader (pytest, `make test-analytics`). **K** = compose analytics config, extending #9's K tests. **R** = recipe B config (pytest in analytics; R3 and R4 need the `golden` group, like the extractor tests). **H** = acceptance helpers (pytest, `scripts/acceptance`). **B** = image and compose checks (run during build, recorded in notes). **L** = live acceptance.

### Config loader (A5)

- **C1** Two recipes with the same `stream` → load fails, and the problem names both recipes and the stream.
- **C2** Two recipes with the same `endpoint` → load fails, and the problem names both recipes and the endpoint.
- **C3** Two recipes with distinct names, streams and endpoints load, in file order.

### Compose analytics config (A3, A4)

- **K1 (updated)** `deploy/analytics.compose.toml` loads with recipes `[("A", "rag-server:50051"), ("B", "rag-server-b:50051")]`.
- **K2 (unchanged)** The drift guard still passes with B added to both files.
- **K3 (updated)** Each recipe's `stream` and `stream_max_len` equal `[redis].stream` and `[redis].stream_max_len` in that recipe's own config: A ↔ `config.compose.toml`, B ↔ `config.recipe-b.toml`.
- **K5** The host `analytics.toml` lists A at `localhost:50051` and B at `localhost:50052`, and both files list both recipe configs in `[lint].recipe_configs`.

### Recipe B config (A1)

- **R1 (drift guard)** Parsed with `tomllib`, `config.recipe-b.toml` equals `config.compose.toml` once the A1 keys are masked. A `[rag]` or `[rag.consumer]` edit to one file alone fails the test.
- **R2** B's values: `chunk_size = 500`, `chunk_overlap = 75`, `collection_prefix = "recipe-b"`, `stream = "ingest.docs.recipe-b"`, `consumer_group = "rag-recipe-b"`. `status_stream` equals A's. B's stream and group differ from A's.
- **R3** Computed with `rag.core.fingerprint` from both files: the fingerprints differ, all four collection names (A/B × user/eval) are distinct, and B's fingerprint is not `LEGACY_FINGERPRINT`.
- **R4** `analytics golden lint` on the real golden v1 and corpus with the host `analytics.toml` (both recipe configs) exits 0 (A4).

### Acceptance helpers (A9)

- **H1** `collection_name(prefix, fingerprint, namespace)` builds `<prefix>-<fingerprint>-<namespace>`, matching rag-service's rule.
- **H2** Preflight: B unreachable, equal fingerprints, a null fingerprint, or an active or queued run on either recipe each exit 2 with a message naming the cause (fake HTTP).
- **H3** The point check reports "A changed" when A's count differs, "B mismatch" when B's count differs from the registry sum, and passes when both match.
- **H4** The center snapshot comparison reports an added, removed or status-changed document, and passes on equal lists.
- **H5** Exit codes: a preflight failure → 2, any FAIL → 1, all PASS → 0 (step runner with fake HTTP and fake exec).

### Compose (B, recorded in build notes)

- **B1** `docker compose --profile app --profile recipe-b config -q` passes. With `-f docker-compose.e2e.yml`, `rag-server-b` has no published ports.
- **B2** `make stack-b` brings all services up healthy. `rag-migrate-b` logs that it created `recipe-b-<fp>-user` and `recipe-b-<fp>-eval`.
- **B3** `make stack` alone starts no `*-b` container, and `GET /recipes` shows A reachable and B `reachable: false`.
- **B4** `make down` after `make stack-b` leaves no container of the project running.

### Live acceptance (L, needs `make stack-b` + host Ollama)

- **L1** `scripts/acceptance/recipe_b.py` exits 0, and every A9 step prints PASS. The build notes record the output, both run ids, B's metrics and B's `time_to_index_s`.
- **L2** A re-run with `--skip-reset` passes. B's run is "already indexed", and its metrics are identical to L1's B run (B is deterministic, like A in #0/#9).

---

## Dependencies

- **Code:** #2 (recipe list in config), #4 (readiness), #7 (executor), #8 (`GET /recipes`, `POST /runs`), #9 (analytics in compose, `slice_1b.py` helpers, K tests).
- **Recipe contracts epic:** S17 merged (center skips `namespace = eval` status events, `services/center/internal/status/handler.go`), which is the epic's gate on #10. S21 (per-fingerprint, per-namespace collections and registry), merged.
- **Infra:** Docker with compose ≥ 2.24 (`!reset`). Host Ollama with `qwen3-embedding:4b`. `GROQ_API_KEY` in the shell for both servers to start.
- **Consumers:** #11's acceptance uses the `COMPLETE` A and B runs this feature leaves, or a fresh pair from `make stack-b`.
