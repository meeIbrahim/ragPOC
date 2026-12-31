# Plan: Determinism and timing spike

**Spec**: .planning/specs/eval-spike.md
**Epic**: `rag-eval-retrieval-e2e`, feature 0
**Created**: 2026-12-22
**Status**: done (merge 7b43429)
**Branch**: `feature/eval-spike` from `rag_eval`, worktree `.worktrees/eval-spike`; local `--no-ff` merge on the owner's go

---

## Stack

Python 3.13 scripts outside both service packages. Neither Kotlin nor Next.js applies; the spec's layout table decides where code goes. Two uv environments are borrowed, none is changed:

- **rag-service env** (`uv run --project services/rag-service python scripts/spikes/eval-e2e/<script>.py`): has `generated.rag_pb2[_grpc]`, `rag.core.config_reader`, `rag.tools.ingest_file`, `redis`, `grpcio`.
- **analytics env** (`uv run --project services/analytics …`): has `analytics.matcher`, `analytics.golden`, pytest.

`spikelib.py` is stdlib only so both envs import it; each script's own directory is on `sys.path` when run as a script, and pytest's default `prepend` import mode adds the test file's directory.

## Facts checked while planning (2026-12-22)

- The rag image sets `RAG_CONFIG=/config/config.toml` (`services/rag-service/Dockerfile`), so `docker compose exec rag-consumer python -m rag.tools.reset_index --namespace eval --yes` reads the compose config and the `/data/rag` registry.
- `ollama stop <model>` exists (host Ollama 0.40.24).
- Every `evals/corpus-manifest.json` `doc_hash` equals the sha256 of its file's bytes, the same hash `ingest_file.run` publishes.
- Host `config.toml` points MinIO at `localhost:9000` and uses the same bucket, stream, group and status stream as `deploy/config.compose.toml`; `[rag]` sections identical.
- `rag.tools.ingest_file.run(path, config, minio, redis_client, wait, namespace)` and `connect(config)` are importable; `run` prints the digest and returns 0.
- **Gotcha:** the Makefile derives `COMPOSE_PROJECT_NAME` from the directory name. From the worktree it would be `eval-spike`, not the stack's `ragpoc`, and `docker compose exec` would find no container (PD4).

## Plan decisions

- **PD1. In-process publishing.** `index_rounds.py` calls `ingest_file.connect` and `ingest_file.run(..., wait=None, namespace=Namespace.EVAL)` with `config_reader.load()` (host `config.toml`) instead of a subprocess per file. Hashes come from the manifest; preflight checks each file's sha256 equals its `doc_hash` (exit 2 otherwise).
- **PD2. gRPC target** `--target`, default `localhost:50051`; channel built once per script; `IndexStatus` and `Retrieve` via `generated.rag_pb2_grpc.RagEngineServiceStub`. `Retrieve` deadline `--deadline`, default 120 s (spec; pass 3's first call loads the model cold; the README gives the cold retry procedure). The preflight probe retries `IndexStatus(eval, [])` every 2 s for up to 60 s before exit 2, so a just-restarted `rag-server` is not mistaken for a dead one.
- **PD3. Live-consumer check** (spec preflight, E11): `XINFO CONSUMERS ingest.docs rag-pdf-fixed` on the Redis client from `connect`; count entries with `idle` < 60 000 ms; exactly one, else exit 2 listing name and idle of each. Stale consumers from old container restarts stay in the group with large `idle`, so they do not count. The consumer blocks on `XREADGROUP` for 2 s (`read_block`), so an idle live consumer stays far below 60 s; one busy on a long document (NIST) is not reading and can exceed it. The exit message says so and the README says to wait until the consumer is idle before a round or pass. Same client, `XINFO GROUPS ingest.docs`: `rag-pdf-fixed` must show `pending = 0` and `lag = 0` (Redis 7.4 reports `lag`), else exit 2 (spec E12); a null `lag` exits 2 too, with a message to check the stream by hand.
- **PD4. Compose project explicit.** `docker compose` subprocesses get `-p` from `--compose-project`, default `$COMPOSE_PROJECT_NAME` if set, else `ragpoc`, plus `-f <repo>/docker-compose.yml`. Preflight runs `docker compose -p … ps --status running rag-consumer rag-server` and exits 2 if either is missing.
- **PD5. Helpers split by environment** (gate review finding 1). `common.py`, stdlib only, imported by every script: `git_sha()` (`git rev-parse --short HEAD` + `-dirty`), `utc_now()` (ISO 8601 `Z`), `write_json_atomic()` (temp file + rename, so E1 never leaves a partial file), `environment()` (PD8). `recipe.py`, rag-service env, imported only by `index_rounds.py` and `collect.py`: channel and stubs, `index_status`, `retrieve`, preflight (PD2–PD4). `diff_passes.py` (stdlib) and `score.py` (analytics env) never import `recipe.py`, which needs grpc, redis and `generated`. Neither helper module is unit-tested (I/O); both are proven by the run.
- **PD6. `score.py` aggregation stays one-liners** (mean of booleans, mean of `1/rank`) over matcher calls; it is not in the approved test list, so it is checked by hand on 2 items during task 10 and the hand check is written in the notes.
- **PD7. `results/` layout:** `index-round-1.json`, `index-round-2.json`, `pass-0.json` (after round 1, other index build), `pass-1.json`, `pass-2.json`, `pass-3.json`, `determinism.json` (written only by `diff_passes.py`), `metrics-equal.json` (written only by `score.py`), `ceiling.json`, `per-question.json`. One writer per file, so `--force` never lets one script clobber another's output. Scripts refuse to overwrite an existing results file unless `--force`.
- **PD8. Environment capture** for the notes: `ollama --version`, `ollama list` (model ID/digest for `qwen3-embedding:4b`), `uname -m`, fingerprint, git sha. Written into each results JSON by `common.environment()` (fingerprint passed in by the caller) so the notes copy them. Only these fields: no `Config` object, compose rendering or environment dump is ever serialized, because the configs and `docker compose config` carry the local MinIO and Redis credentials.

## Components

| Component | Type | Purpose |
|---|---|---|
| `spikelib` | pure module (stdlib) | Pass diff + verdict, gap and default derivation, `file_sha256` |
| `common` | I/O helper module (stdlib) | git sha, UTC time, atomic JSON write, env capture |
| `recipe` | I/O helper module (rag-service env) | gRPC calls, preflight |
| `index_rounds` | CLI (rag-service env) | One cold or warm index round (D3) |
| `collect` | CLI (rag-service env) | One `Retrieve` pass over all 25 questions |
| `diff_passes` | CLI (stdlib) | Passes 2 and 3 vs pass 1 |
| `score` | CLI (analytics env) | Ceiling metrics, per-question dump, τ sensitivity (D4) |

## File locations

| File | Location | Purpose |
|---|---|---|
| `spikelib.py` | `scripts/spikes/eval-e2e/` | Pure functions |
| `test_spikelib.py` | `scripts/spikes/eval-e2e/` | V1–V7, G1–G4, H1 |
| `common.py` | `scripts/spikes/eval-e2e/` | Stdlib I/O helpers (PD5) |
| `recipe.py` | `scripts/spikes/eval-e2e/` | gRPC and Redis helpers (PD5) |
| `index_rounds.py` | `scripts/spikes/eval-e2e/` | Index round CLI |
| `collect.py` | `scripts/spikes/eval-e2e/` | Retrieve pass CLI |
| `diff_passes.py` | `scripts/spikes/eval-e2e/` | Determinism CLI |
| `score.py` | `scripts/spikes/eval-e2e/` | Ceiling CLI |
| `README.md` | `scripts/spikes/eval-e2e/` | Preconditions, run order, commands |
| `results/*.json` | `scripts/spikes/eval-e2e/results/` | Run outputs (PD7) |
| `eval-e2e-spike.md` | `docs/spikes/` | Notes with results and consequences |

## Files to change

| File | What changes | Why |
|---|---|---|
| `.planning/epics/rag-eval-retrieval-e2e.md` | Row 0 → planned, then done with merge sha | Epic tracking (owner allowed direct edits) |

No service code, Makefile, proto or config changes (spec out of scope).

## Function contracts (`spikelib.py`)

- `Hit = (doc_hash: str, text: str, score: float)`; a pass's question result is `list[Hit]` in rank order.
- `classify(base: list[Hit], other: list[Hit], eps: float = 1e-6) -> Verdict` where `Verdict` is a `StrEnum` `identical | ties_only | drift`; ordering `identical < ties_only < drift`.
- `run_verdict(verdicts: Iterable[Verdict]) -> Verdict`: worst wins; empty input raises `ValueError`.
- `Round = (start: float, indexed_at: dict[str, float | None], failed: bool)`; times in seconds. `start` is the first XADD time, matching PRD 7.2's time to index ("from first XADD to all `INDEXED`").
- `largest_gap(round) -> float` and `total(round) -> float`; both raise `InvalidRound` if `failed` or any hash lacks an `INDEXED` time.
- `progress_window(rounds) -> float` = 2 × max `largest_gap` over the rounds; `readiness_timeout(rounds) -> float` = 1.5 × max `total`. Both raise `InvalidRound` if any round is invalid and `ValueError` on no rounds (gate review finding 4).
- `file_sha256(path) -> str`.

`ties_only` rule (spec): same multiset of `(doc_hash, text)`, each item's score within `eps` of its partner, and every position where the order differs lies inside a run of base scores equal within `eps`.

## Tasks

TDD for tasks 1–2: write the approved tests first, see them fail, then implement.

### Phase 1: Pure functions (sequential)

| # | Task | Files | Test |
|---|---|---|---|
| 1 | Verdicts: `Verdict`, `classify`, `run_verdict` | `spikelib.py`, `test_spikelib.py` | V1–V7 |
| 2 | Derivation: `Round`, `InvalidRound`, `largest_gap`, `total`, `progress_window`, `readiness_timeout`, `file_sha256` | `spikelib.py`, `test_spikelib.py` | G1–G4, H1 |

### Phase 2: Scripts (depends on Phase 1)

| # | Task | Files | Test |
|---|---|---|---|
| 3 | Helpers (PD2–PD5, PD8) | `common.py`, `recipe.py` | Smoke: `--help` of each script; preflight against the live stack in task 9 |
| 4 | Index round CLI: preflight, in-container reset, E2 check (all 4 `NOT_INDEXED`), `ollama stop` on round 1 (E7), PD1 publish, 2 s poll, E3/E4 handling, output per spec | `index_rounds.py` | Live run (task 9) |
| 5 | Retrieve pass CLI: 25 questions, file order, `golden_sha256`, E1 all-or-nothing | `collect.py` | Live run (task 9) |
| 6 | Determinism CLI: passes 0, 2, 3 vs 1; `classify` per question, `run_verdict`, max \|Δscore\|, rank/set change count, E5 fingerprint check, E9 foreign hashes, E10 short counts | `diff_passes.py` | Live run (task 9) |
| 7 | Ceiling CLI: E6 check, `load_golden`, matcher calls on every pass, aggregates, τ table, near-cut count from pass 1, `metrics_equal` per pass → `metrics-equal.json` | `score.py` | Live run + PD6 hand check |
| 8 | README: preconditions (compose stack up, no host worker or server, no user traffic, PD4 project), exact commands in run order, output meanings | `README.md` | Read-through |

After task 3, tasks 4–7 can be written in parallel: 4 and 5 import `spikelib`, `common`, `recipe`; 6 imports `spikelib`, `common`; 7 imports `spikelib` (E6 uses `file_sha256`), `common` and `analytics`.

### Phase 3: Run and write up (depends on Phase 2; needs the owner's stack)

| # | Task | Files | Test |
|---|---|---|---|
| 9 | **Owner step:** `GROQ_API_KEY="$GROQ" make stack` from the main checkout (project `ragpoc`). Then run round 1, pass 0, round 2, pass 1, pass 2, `ollama stop qwen3-embedding:4b` + `docker compose -p ragpoc restart rag-server`, pass 3 | `results/index-round-{1,2}.json`, `results/pass-{0,1,2,3}.json` | Every script exits 0; rounds valid; fingerprint equal throughout |
| 10 | `diff_passes.py`, `score.py`; PD6 hand check on 2 items | `results/determinism.json`, `results/metrics-equal.json`, `results/ceiling.json`, `results/per-question.json` | Exit 0; hand check matches |
| 11 | Notes file: environment, three result tables, a consequence line each for #4, #5, #9, #11; epic row 0 → done | `docs/spikes/eval-e2e-spike.md`, `.planning/epics/rag-eval-retrieval-e2e.md` | Owner reads and accepts |

Round 1 resets `eval`: it deletes only recipe A's `eval` collection points and `eval` registry rows; `user` documents are untouched (spec D5). Rounds take up to 90 min each (E4 cap).

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---|---|---|
| A | 4, 5, 6, 7 | Separate files; each depends only on `spikelib`, `common` and (4, 5) `recipe` |
| B | 8 | Docs only; can be written alongside A |

| Sequential | Depends on | Why |
|---|---|---|
| 2 | 1 | Same two files |
| 3 | 2 | `recipe` preflight uses `file_sha256` |
| 9 | 3–8 | Needs every script |
| 10 | 9 | Needs pass files |
| 11 | 10 | Needs all results |

## Testing plan

| Spec item | Covered by |
|---|---|
| Verdict rules (`identical`, `ties_only`, `drift`, worst wins, short lists) | V1–V7, task 1 |
| Window and timeout derivation, invalid round, same-poll gap | G1–G4, task 2 |
| File hash | H1, task 2 |
| E1 unreachable, no partial file | `write_json_atomic` + exit 2 path in tasks 4/5; exercised by running `collect.py` once with the stack stopped before task 9 |
| E2 leftover `INDEXED` after reset | task 4 check; seen live if reset misfires |
| E3 `FAILED`, E4 cap | task 4; G3 proves derivation refuses such a round |
| E5 fingerprint change | task 6 (and recorded by tasks 4/5) |
| E6 golden edited | task 7 sha check |
| E7 model not loaded | task 4 handles non-zero `ollama stop` with "not running" text as cold |
| E8 user traffic | README and notes precondition |
| E9 foreign `doc_hash`, E10 short list | task 6 report; V7 for the short-list verdict |
| E11 second consumer | PD3 preflight; exercised live in task 9 |
| E12 backlog on `ingest.docs` | PD3 `XINFO GROUPS` check; exercised live in task 9 |
| Window across rounds | G2 (extended at gate review, awaits owner approval) |
| Ceiling aggregates | PD6 hand check in task 10 |

No data-layer, API or UI tests: the spike has no store, no endpoints and no UI (spec Data Model, API, UI = none).

Commands: `cd services/analytics && uv run pytest ../../scripts/spikes/eval-e2e` for V/G/H. `make test` is unaffected and must stay green (no service code touched).
