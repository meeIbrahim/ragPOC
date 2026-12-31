# Plan: Recipe B compose profile and multi-recipe config

**Spec**: .planning/specs/eval-recipe-b.md
**Epic**: `rag-eval-retrieval-e2e`, feature 10
**Created**: 2026-12-29
**Status**: done (merge 6e79b29)
**Branch**: `feature/eval-recipe-b` from `rag_eval` (`73ddafd`), worktree `.worktrees/eval-recipe-b`

Running `/spartan:plan` is taken as the owner's approval of the spec's test list (C/K/R/H/B/L) and agent defaults A1–A10, the same as for #9.

---

## Stack

Neither Kotlin nor Next.js. This is compose and TOML config, one small Python change in `services/analytics` (uv, Python 3.13, pytest), and a stdlib Python acceptance script. The global Micronaut/React rules do not apply. Repo conventions apply: TDD for code, `-W error`, and tests listed in the spec.

## Facts checked while planning (2026-12-29)

- **F1** `analytics.config._load_recipes` (`config.py:380`) checks for duplicate names only. A5 adds stream and endpoint checks there.
- **F2** `GET /recipes` already lists configured recipes in config order (`api/service.py:223`). The spec's nice-to-have needs no code; acceptance asserts A then B.
- **F3** Spec R4 is already covered by `tests/test_golden_roundtrip.py` G1 (it round-trips every `config.lint.recipe_configs` entry over the real corpus) and G2 (`golden lint` exits 0 from both folders). Once task 4 adds B's config to `recipe_configs`, those two tests check B. No new test. The 500/75 probe already passed (spec A4).
- **F4** rag-service: `config_reader.load(path)` loads any file. `fingerprint.config_fingerprint`, `collection_name` and `LEGACY_FINGERPRINT` are importable when the `golden` group is installed. Analytics tests skip on `HAS_RAG = importlib.util.find_spec("rag") is not None` (`test_ingest_driver.py:45`).
- **F5** The registry file is `<sqlite.dir>/<index_name>.db` (`SQLiteManager`), so B's file is `/data/rag/recipe-b-<fpB>.db` in `rag_db_b`. Rows live in `indexed_documents(hash, namespace, …, chunk_count)`.
- **F6** The Qdrant payload key is `hash` (`qdrant_index.py:21`), and `rag-migrate` creates a keyword index on it, so a count with a `match` filter is cheap.
- **F7** Center `GET /documents` returns `{"documents": [{id, upload_ids, filename, status, failure_reason?, created_at}], "truncated": bool}`, capped at `[go.documents].max_entries = 500`.
- **F8** `slice_1b.py` exposes `urllib_http`, `wait_terminal`, `compare_metrics`, `default_compose_project`, `golden_item_count`, `TERMINAL`, `ACTIVE`, the exit codes, `SetupProblem`, `CheckFailed`, `StepTimeout` and `Result`. Its `run_cmd` seam returns only the exit code. `test_slice_1b.py` imports it as a top-level module (`from slice_1b import …`), because pytest puts the test file's folder on `sys.path`. A script run as `python scripts/acceptance/recipe_b.py` gets the same folder on `sys.path`.
- **F9** The B consumer creates its group with `xgroup_create(id="0", mkstream=True)` (`stream_consumer.py:166`). The manifest's hash key is `documents[].doc_hash`.
- **F10** Docker Compose v5.2.0 on the host (≥ 2.24, so `!reset` works).

## Plan decisions

- **PD1 — Live checks run in the worktree as project `eval-recipe-b`.** This is the #9 PD1 procedure. The owner stops `ragpoc` with `make down` from the main checkout (volumes and bind folders kept). Then `GROQ_API_KEY="$GROQ" make stack-b` runs in the worktree, which gives fresh volumes and empty bind folders, so A and B both index from scratch. Afterwards the owner runs `make demo-reset` in the worktree (typed "reset") and restarts `ragpoc` from the main checkout. Never run `make stack*` from the worktree under project `ragpoc`.
- **PD2 — `recipe_b.py` reuses `slice_1b.py` by import** (F8) and adds no copy of its helpers. It has four seams:
  - `analytics: Http`, `qdrant: Http` and `center: Http`: three `urllib_http` instances on the three base URLs.
  - `capture(argv) -> (returncode, stdout)`: a new seam, because the registry read needs stdout. It runs with `cwd = REPO`.
  - `clock` / `sleep`.

  H tests pass fakes for all of them.
- **PD3 — Collection names and prefixes.** The script reads `[rag].collection_prefix` from `deploy/config.compose.toml` (A) and `deploy/config.recipe-b.toml` (B) with `tomllib`, and takes the fingerprints from `GET /recipes`. `collection_name(prefix, fp, ns)` returns `f"{prefix}-{fp}-{ns}"`, mirroring `rag.core.fingerprint.collection_name`. H1 pins the format, and R3 checks the rag side.
- **PD4 — Registry read.** The script runs `docker compose -p <project> exec -T rag-consumer-b python -c <SNIPPET> /data/rag/recipe-b-<fpB>.db`. The snippet opens the file with `sqlite3.connect("file:…?mode=ro", uri=True)`, selects `hash, chunk_count FROM indexed_documents WHERE namespace = 'eval'`, and prints JSON `{hash: chunk_count}`. `mode=ro` is safe with the consumer writing (WAL, and the volume is read-write, as for rag-server). A non-zero exit or bad JSON → FAIL at step 6, with the stderr tail.
- **PD5 — Qdrant counts.** `POST /collections/<name>/points/count` with `{"exact": true}`, plus `{"filter": {"must": [{"key": "hash", "match": {"value": h}}]}}` per manifest hash. A `404` means a missing collection → FAIL. Counts are read from `result.count`.
- **PD6 — Center snapshot.** `{id: (status, failure_reason)}` from `GET /documents`. A `truncated: true` answer → SetupProblem (exit 2), because a partial list cannot prove "unchanged". On the fresh worktree stack the list is empty, which is a valid snapshot. A non-empty one is better evidence, so task 9 uploads one user document first (owner step, optional).
- **PD7 — Order is sequential, not queued.** Trigger A, wait for `COMPLETE`, read A's eval count. Then trigger B (expect `202 PREPARING`), wait for `COMPLETE`, and re-read. The queue was proven in #9. Sequential order makes the "A unchanged while B indexed" window exact.
- **PD8 — A5 messages.** `recipes[1].stream 'ingest.docs' is already used by recipe 'A'` and `recipes[1].endpoint 'x:1' is already used by recipe 'A'`. Both checks run only on values that parsed. Each check is added once per later duplicate, so a third copy names the first recipe again. Load then fails like any other problem.
- **PD9 — R1 masks this key list:** `rag.chunk_size`, `rag.chunk_overlap`, `rag.collection_prefix`, `redis.stream`, `redis.consumer_group`, `rag_grpc.host`. Both files are parsed with `tomllib`, the masked keys are removed from each, and the rest must be equal. A mutation test edits `[rag.consumer].job_timeout` in a copy, like K2's.
- **PD10 — L2 baseline.** `recipe_b.py --baseline <L1 out.json>` compares this B run with the B run view in that file using `compare_metrics`, and adds check 9 "B identical to baseline". Without the flag, check 9 is skipped and nothing is printed for it. H5 covers the flag.
- **PD11 — The B checks are run and recorded, not automated** (as in #9 PD10). B1 in task 5, B2–B4 in tasks 9 and 11.
- **PD12 — Nice-to-have `make acceptance-b`** is built only if tasks 1–8 finish inside the M estimate. Otherwise it is left out and noted.

---

## Components

| Component | Type | Purpose |
|-----------|------|---------|
| `deploy/config.recipe-b.toml` | Recipe config | Recipe B: 500/75, prefix `recipe-b`, own stream and group (A1) |
| `rag-migrate-b`, `rag-consumer-b`, `rag-server-b`, `rag_db_b` | Compose services + volume, profile `recipe-b` | Recipe B processes (A2) |
| `_load_recipes` stream/endpoint checks | Config loader (analytics) | Refuse misrouted recipes (A5) |
| Recipe B `[[recipes]]` entries | Analytics config | Analytics drives B (A3, A4) |
| `make stack-b`, `make down`, `demo-reset.sh` | Make / shell | Opt-in start, full stop and clean (D2, A6, A7) |
| `scripts/acceptance/recipe_b.py` | Acceptance script | Live B run + isolation checks (A9) |

## File locations (new)

| File | Location | Purpose |
|------|----------|---------|
| `config.recipe-b.toml` | `deploy/` | Recipe B config |
| `test_recipe_b_config.py` | `services/analytics/tests/` | R1–R3 |
| `recipe_b.py` | `scripts/acceptance/` | Acceptance script |
| `test_recipe_b.py` | `scripts/acceptance/` | H1–H5 |

## Files to change

| File | What changes | Why |
|------|-------------|-----|
| `services/analytics/src/analytics/config.py` | Duplicate stream/endpoint problems in `_load_recipes` | A5 |
| `services/analytics/tests/test_config.py` | C1–C3 | A5 |
| `deploy/analytics.compose.toml` | Recipe B entry; `recipe_configs` adds `config.recipe-b.toml` | A3, A4 |
| `services/analytics/analytics.toml` | Recipe B at `localhost:50052`; `recipe_configs` adds `../../deploy/config.recipe-b.toml` | A3, A4 |
| `services/analytics/tests/test_compose_config.py` | K1 and K3 updated, K5 new | A3, A4 |
| `docker-compose.yml` | Three `*-b` services, `rag_db_b`, header comment | A2, A10 |
| `docker-compose.e2e.yml` | `rag-server-b: { ports: !reset [] }` | A8 |
| `Makefile` | `stack-b` target (+ `.PHONY`); `down` adds `--profile recipe-b` | D2, A6 |
| `scripts/demo-reset.sh` | `down -v` adds `--profile recipe-b`; final hint names `make stack-b` | A7 |
| `services/analytics/README.md` | Recipe B paragraph in "Running in compose" | A10 |
| `.planning/epics/rag-eval-retrieval-e2e.md` | Row 10 and the first slice 1c criterion (after acceptance) | A10 |

---

## Tasks

### Phase 0: Setup

| # | Task | Files |
|---|------|-------|
| 0 | Create branch `feature/eval-recipe-b` from `rag_eval` in worktree `.worktrees/eval-recipe-b`. In the worktree, `cd services/analytics && uv sync` (golden group included), and confirm the baseline `uv run pytest -W error` and `uv run pytest ../../scripts/acceptance` are green. | — |

### Phase 1: Config, loader, helpers (depends on 0; tasks 1, 2 and 3 run in parallel)

| # | Task | Files |
|---|------|-------|
| 1 | **A5 loader checks (TDD).** Write C1–C3 red, then add the stream and endpoint duplicate checks to `_load_recipes` (PD8). | `services/analytics/src/analytics/config.py`, `services/analytics/tests/test_config.py` |
| 2 | **Recipe B config (TDD).** Write R1 (with mutation), R2 and R3 (skipif not `HAS_RAG`, F4) red, then create `deploy/config.recipe-b.toml` as a copy of `config.compose.toml` with the A1 values and a header comment naming #10 and the masked keys. | `deploy/config.recipe-b.toml`, `services/analytics/tests/test_recipe_b_config.py` |
| 3 | **Acceptance pure helpers (TDD).** H1–H4 red, then in `recipe_b.py`: `collection_name`, `preflight_problems(recipes_view, runs_by_recipe)`, `point_check(a_before, a_after, b_count, registry)`, `center_diff(before, after)`, and `REGISTRY_SNIPPET` (PD4). | `scripts/acceptance/recipe_b.py`, `scripts/acceptance/test_recipe_b.py` |

### Phase 2: Wiring and runner (depends on Phase 1)

| # | Task | Files | Depends on |
|---|------|-------|-----------|
| 4 | **Analytics configs list B (TDD).** Update K1 and K3 and add K5 red, then add the B entries and the `recipe_configs` lines to both files. Run the full analytics suite, so G1/G2 cover R4 (F3) and K2 still passes. | `deploy/analytics.compose.toml`, `services/analytics/analytics.toml`, `services/analytics/tests/test_compose_config.py` | 1, 2 |
| 5 | **Compose.** Add the three `*-b` services and `rag_db_b` (A2), the e2e override (A8) and the header comment. Run B1: `docker compose --profile app --profile recipe-b config -q`, and with `-f docker-compose.e2e.yml` check that `rag-server-b` has no ports. | `docker-compose.yml`, `docker-compose.e2e.yml` | 2 |
| 6 | **Makefile and reset.** Add `stack-b` (same target-specific `GIT_SHA` rule as `stack`, echo line, `--profile app --profile recipe-b up -d --build`), `--profile recipe-b` on `down`, and the `demo-reset.sh` `down -v` profiles and hint. Check with `make -n stack-b` and `make -n down` (never `make -p`: it runs the target, #9 gotcha). | `Makefile`, `scripts/demo-reset.sh` | 5 |
| 7 | **Step runner and CLI (TDD).** H5 red (exit codes, `--baseline` PD10), then `run_acceptance_b(...)` steps 1–8 (A9, PD5–PD7) and `main()` with `--base-url`, `--qdrant-url`, `--center-url`, `--compose-project`, `--skip-reset`, `--deadline-s`, `--out` and `--baseline`. | `scripts/acceptance/recipe_b.py`, `scripts/acceptance/test_recipe_b.py` | 3 |
| 8 | **Docs.** README recipe B paragraph: `make stack-b`, port 50052, eval-only, `make down` before an A-only stack (edge 6), the acceptance command, and the worktree project note (PD1). | `services/analytics/README.md` | 4–7 |

### Phase 3: Live (depends on Phase 2; owner steps marked)

| # | Task | Files |
|---|------|-------|
| 9 | **Owner:** `make down` in the main checkout. **Agent, in the worktree:** `GROQ_API_KEY="$GROQ" make stack`, then run B3 (no `*-b` container; `GET /recipes` shows A reachable and B unreachable). Then `GROQ_API_KEY="$GROQ" make stack-b` and run B2 (all healthy; `rag-migrate-b` log names `recipe-b-<fp>-{user,eval}`). Optional owner step: upload one user document through center (PD6). | — |
| 10 | **L1:** `python scripts/acceptance/recipe_b.py --compose-project eval-recipe-b --out /tmp/recipe-b-l1.json`, which must exit 0. **L2:** `… --skip-reset --baseline /tmp/recipe-b-l1.json`, which must exit 0. Record in the build notes: the output, run ids, B's metrics and B's `time_to_index_s`, flagged if above 280 s (edge 4). | plan build notes |
| 11 | **B4:** `make down` in the worktree; `docker compose -p eval-recipe-b ps -a` shows no running container. **Owner:** `make demo-reset` in the worktree, then `GROQ_API_KEY="$GROQ" make stack` in the main checkout. Update epic row 10 and the slice 1c criterion after merge. | `.planning/epics/rag-eval-retrieval-e2e.md` |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---------------|-------|-----|
| A | 1, 2, 3 | Separate files, no shared output |
| B | 5 and 7 (after their deps) | Compose vs script, independent |

| Sequential | Depends on | Why |
|-----------|-----------|-----|
| 4 | 1, 2 | The loader must accept two recipes; K3 reads B's config |
| 5 | 2 | Compose mounts `config.recipe-b.toml` |
| 6 | 5 | `make -n` output names the profile the services use |
| 7 | 3 | The runner uses the helpers |
| 8 | 4–7 | Documents final names and commands |
| 9–11 | 1–8 | Live stack needs everything |

Commits: one per task, 1 to 8 (task 0 makes none), plus build notes with task 10.

---

## Testing plan (spec IDs → tasks)

| Spec ID | Kind | Task | Note |
|---------|------|------|------|
| C1, C2, C3 | Loader unit | 1 | Business logic: misrouting refused (edge 3) |
| R1, R2 | Config file | 2 | Drift guard + pinned B values (edges 3, 10) |
| R3 | Config + rag | 2 | Different fingerprints and 4 distinct names; skips without golden group (edges 7, 10) |
| R4 | Real corpus | 4 | Existing G1/G2 over both chunkers (F3) |
| K1, K3, K5 (K2 unchanged) | Config file | 4 | Both recipes, streams match each recipe's own config |
| H1–H4 | Script unit | 3 | Names, preflight (edges 1, 2, 10), point check (edge 7), center diff (edge 9) |
| H5 | Script unit | 7 | Exit codes, `--baseline` |
| B1 | Compose | 5 | Config valid, e2e has no port (edge 11 isolation) |
| B2, B3 | Live compose | 9 | Opt-in profile (D2, edge 1, edge 6) |
| B4 | Live compose | 11 | `make down` covers B (D2) |
| L1 | Live | 10 | Story 1–3: B COMPLETE via analytics only, no overwrites, B `user` empty, center unchanged |
| L2 | Live | 10 | B deterministic across sessions |

Data layer: no schema change. The registry read (PD4) and Qdrant counts (PD5) are verified live in L1, and their parsing in H3. There is no UI.

Edge → test: 1 → B3, H2; 2 → H2; 3 → C1, R2; 4 → L1 (records `time_to_index_s`, FAIL reason printed); 5 → noted (re-run on an idle stack); 6 → README + B3; 7 → H3, L1; 8 → L1 step 7; 9 → H4, L1 step 7; 10 → R3, H2; 11 → B1 (manual, recorded); 12 → existing rag-migrate behaviour, no new test.

---

## Gate 2

**Architecture**
- [x] Follows existing patterns: B mirrors A's three services. The script follows `slice_1b.py` (seams, exit codes, PASS/FAIL lines). Config tests follow K1–K4.
- [x] Layering: the loader change stays in `analytics.config`, and no runtime module gains a rag import (R3 is test-only, skipped without the golden group).
- [x] Files in the right places: `deploy/` for configs, `scripts/acceptance/` for the script, `services/analytics/tests/` for config tests.

**Task breakdown**
- [x] All changed files listed (11).
- [x] All new files listed with locations (4).
- [x] Each task ≤ 3 files, one commit.
- [x] Dependencies explicit.
- [x] Parallel and sequential marked.

**Testing**
- [x] Data layer: no schema; registry and Qdrant reads covered by H3 + L1.
- [x] Business logic: C1–C3, R1–R3, H1–H5.
- [x] Integration: B1–B4, L1, L2.
- [x] UI: n/a.
- [x] Every spec edge case mapped (above).

Gate 2 passed. Not gate-reviewed.

---

## Build notes

Built 2026-12-29 in worktree `.worktrees/eval-recipe-b`, branch `feature/eval-recipe-b` from `73ddafd`: commits `e93b962` (task 1), `96232d0` (2), `8bb5f1b` (3), `0e9f263` (4), `bb1ac7e` (5), `54a6dbe` (6), `95d843c` (7), `0fcaf72` (8), `a43c981` (review round 1). Not merged.

**Tests:** analytics 1263 passed, acceptance 104 passed, both under `-W error`. R3 ran (golden group installed), not skipped.

**Deviations**
- Task 4 touched a 4th file: `tests/test_roundtrip.py` `test_r1_committed_list_gives_compose_1000_150` pinned the committed `recipe_configs` to recipe A only. A4 makes it list both chunkers, so the test now expects `(1000, 150)` and `(500, 75)`.
- Review round 1 swapped A9 steps 2 and 3: the center snapshot is now step 2 and the B reset step 3, so a center problem exits 2 before B's index is touched. `--skip-reset` prints `SKIP 3`.
- PD8 message now names both recipes: `recipe 'B' (recipes[1]).stream 'ingest.docs' is already used by recipe 'A'`.
- The registry folder comes from B's `[sqlite].dir` (tomllib), not a hardcoded `/data/rag`.
- `capture` seam returns `(returncode, stdout)`; stderr goes straight to the terminal (PD2).
- PD6 optional upload not done: center's list was empty in both passes (a valid snapshot, weaker evidence).
- PD12 `make acceptance-b` not built.

**Review:** round 1 PASS with 4 LOW. Fixed: reset-before-snapshot order, message naming both recipes, hardcoded registry dir, README flags and step 9. Left: `_Steps` has many positional params (same pattern as slice_1b).

**Live (compose project `eval-recipe-b`, host Ollama, the ragpoc stack was not running)**
- B1: `docker compose --profile app --profile recipe-b config -q` OK. With `-f docker-compose.e2e.yml`, `rag-server-b` has no ports.
- B3: `make stack` started no `*-b` container. `GET /recipes`: A reachable `c988179ffe06`; B `reachable: false` ("errors resolving rag-server-b:50051").
- B2: `make stack-b` all healthy. `rag-migrate-b` created `recipe-b-18285e2cd920-user` and `-eval` with the `hash` payload index.
- L1 (`/tmp/recipe-b-l1.json`, run on the pre-review step order): exit 0, checks 1-8 PASS. A run 1: time_to_index 255.8 s, 357 eval points, Recall@5 18/21, MRR 0.617 (= spike and #9). B run 2: time_to_index **280.8 s**, 710 eval points = registry sum over 4 documents, every manifest hash present, B `user` empty, center 0 documents unchanged, same golden/corpus/k, 25 records each. B metrics: Recall@1 5/21 (0.238), @3 14/21, @5 18/21 (0.857), @10 19/21; MRR 0.466; p50 205 ms, p95 237 ms.
- L2 (`--skip-reset --baseline`, new step order): exit 0, checks 1-9 PASS. A run 3 and B run 4 already indexed (time_to_index null); B metrics identical to run 2.
- B4: `make down` in the worktree left 0 running containers (the `*-b` ones included). Volumes kept, so runs 1-4 stay in `eval-recipe-b_analytics_db` for #11.
- **Edge 4 flag:** B's 280.8 s is just above two thirds of the 420 s readiness timeout (280 s). With Decision 1's rule (1.5 × slowest recipe) the timeout would be about 421 s, so 420 s is at the limit. Owner decision: raise `readiness_timeout_s` (and maybe `progress_window_s`) in both analytics configs, or accept.
- Observation for #11: A and B tie on Hit@5 (18/21 each), and A leads on Hit@1 (10 vs 5) and MRR.

**Still owed (task 11):** owner `make demo-reset` in the worktree (typed "reset"), then `GROQ_API_KEY="$GROQ" make stack` in the main checkout. Epic row 10 and the first slice 1c criterion after merge.
