# Spec: Determinism and timing spike

**Created**: 2026-12-22
**Status**: done (merge 7b43429)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-retrieval-e2e`, feature 0 (runs before #1)
**Source**: epic Decisions 1, 13, 14, 16; PRD rev 3.1 sections 7.1 (coverage, Hit@k, MRR), 8 (readiness), 11 (slice 1b "identical metrics")
**Size**: S (up to 1 day, most of it waiting on indexing)

---

## Problem

Three numbers that epic 3 builds on are unmeasured. The readiness defaults (10 min progress window, 45 min timeout, Decision 1) are guesses, and the NIST PDF is the slowest document on the M4. Nobody has checked whether two `Retrieve` passes on an unchanged recipe A return identical ranks; if they do not, the slice 1b criterion "two runs give identical metrics" fails for reasons outside analytics, and that only shows at #9. Recipe A's Hit@5 on the golden set is unknown; if it is near 1.0, the #11 compare can show few flips.

## Goal

A notes file, `docs/spikes/eval-e2e-spike.md`, that states, from runs against the compose stack:

- per-document time to `INDEXED` for a cold and a warm round, the largest gap between successive `INDEXED` documents (the first gap counted from the first XADD), and the derived progress window (2 × the largest gap over both valid rounds) and readiness timeout (1.5 × the slower round's total), which replace Decision 1's starting values;
- a determinism verdict (`identical`, `ties_only` or `drift`) for pass 2 and for pass 3 (after a model reload and `rag-server` restart), each against pass 1, plus a re-index verdict for pass 0 (collected after round 1, a different index build) against pass 1; with each verdict, the max |Δscore|, the count of rank or set changes, and whether the scored metrics are equal (`metrics_equal`);
- recipe A's Hit@{1,3,5,10}, MRR@10 and mean best coverage@{1,3,5,10} at τ = 0.8, a Hit@5 τ-sensitivity table and the count of items near the cut;
- what each result means for #4, #5, #9 and #11.

Deviation from the epic brief for #0: the brief says "Hit@k and Recall@k". The spike reports Hit@k only; Recall@k with several evidence passages is defined by #6, and with one passage per item it equals Hit@k.

The scripts that produced it are committed and re-runnable.

## User stories

1. As the epic owner, before specing #1, I want measured index times, a determinism verdict and recipe A's baseline metrics, so the #4 defaults, the #5 tie-break and how I read #11 rest on data.
2. As a developer after an Ollama or embedding-model upgrade, I re-run the spike from its README and compare the new numbers with the committed notes.

## Owner decisions (Q&A 2026-12-22)

- **D1. Scripts committed** under `scripts/spikes/eval-e2e/`, notes in `docs/spikes/eval-e2e-spike.md`. Not part of `make test`; no Makefile target.
- **D2. Determinism: 3 passes.** Pass 1 and pass 2 back to back; pass 3 after `ollama stop qwen3-embedding:4b` and a `rag-server` restart (model reloaded, server process new; Qdrant and the OS page cache stay warm). Each pass diffed against pass 1. Gate review added pass 0 (one pass right after round 1) to compare two index builds; it does not change D2's three passes.
- **D3. Index time: two rounds, cold then warm.** Each round: reset `eval`, 4× `ingest_file --namespace eval` back to back without `--wait`, poll `IndexStatus(eval, 4 hashes)` every 2 s, record each hash's first `INDEXED` time. Round 1 starts after `ollama stop` ("cold" means the model is unloaded; its weights may still be in the OS page cache). Progress window = 2 × the largest gap over both valid rounds, a gap being the time from the first XADD or the previous `INDEXED` to the next `INDEXED` (the same clock #4 runs from `preparing_started_at` and `progress_changed_at`, Decision 18); timeout = 1.5 × slower round total. Both assume one idle consumer and no other documents queued (preflight checks this).
- **D4. Ceiling: metrics + per-question dump + τ sensitivity.** Reported from pass 1 (passes 0, 2 and 3 are scored too, only to decide `metrics_equal`), 21 answerable items (4 `unanswerable` collected, not scored). Hit@5 shown at τ ∈ {0.6, 0.7, 0.8, 0.9}; display only, τ tuning stays in Q9.
- **D5. Compose stack** (`make stack`). `reset_index` runs inside the container (`docker compose -p <project> -f <repo>/docker-compose.yml exec -T rag-consumer python -m rag.tools.reset_index --namespace eval --yes`) because the compose registry lives in its volume (`/data/rag`). `ingest_file` runs on the host, called in-process (`rag.tools.ingest_file.run`, not a subprocess) (host `config.toml` and `deploy/config.compose.toml` share `ingestion-bucket`, `ingest.docs`, `rag-pdf-fixed`, `ingest.status`, and identical `[rag]` sections). `IndexStatus` and `Retrieve` go to `localhost:50051`.

## Requirements

### Must have

**Layout** (`scripts/spikes/eval-e2e/`):

| File | Runs in | Does |
|---|---|---|
| `README.md` | — | Preconditions, run order, exact commands, how to read outputs |
| `spikelib.py` | stdlib only | Pure functions: pass diff and verdict, gap and default derivation, file sha256. Imported by the scripts below |
| `common.py` | stdlib only | I/O helpers every script uses: `git_sha`, `utc_now`, `write_json_atomic`, environment capture |
| `recipe.py` | rag-service env | gRPC and Redis helpers: channel, `IndexStatus`, `Retrieve`, preflight. Imported only by `index_rounds.py` and `collect.py` |
| `index_rounds.py --round {1,2}` | rag-service env (`uv run --project services/rag-service`) | One index round (D3) → `results/index-round-N.json` |
| `collect.py --pass {0,1,2,3}` | rag-service env | One `Retrieve` pass over all 25 golden questions → `results/pass-N.json` |
| `diff_passes.py` | stdlib only | Passes 0, 2 and 3 vs pass 1 → `results/determinism.json` |
| `score.py` | analytics env (`uv run --project services/analytics`) | Scores every pass; ceiling from pass 1 (D4) → `results/ceiling.json`, `results/per-question.json`; `metrics_equal` per pass → `results/metrics-equal.json` |
| `test_spikelib.py` | analytics env pytest | Tests for `spikelib.py` (listed below) |

`results/` is committed with the notes so the numbers are inspectable; each JSON carries the run's timestamps (UTC, ISO 8601 `Z`), the recipe fingerprint and the git sha.

**Run order:** round 1 (cold) → pass 0 → round 2 (warm; leaves the corpus indexed) → pass 1 → pass 2 → `ollama stop` + `docker compose restart rag-server` → pass 3 → `diff_passes.py` → `score.py` → write the notes. All passes call `Retrieve` sequentially in golden file order; the notes record that #5 must collect the same way for the determinism result to carry over.

**Preflight** (every `index_rounds.py` and `collect.py` start):
- `IndexStatus(eval, [])` answers within 60 s, polled every 2 s (covers `rag-server` still starting after the pass 3 restart); record the fingerprint.
- Exactly one consumer in group `rag-pdf-fixed` on `ingest.docs` with `idle` under 60 s (`XINFO CONSUMERS`); otherwise exit 2 naming the consumers.
- No backlog: `XINFO GROUPS ingest.docs` shows `pending = 0` and `lag = 0` for `rag-pdf-fixed`; otherwise exit 2 (E12). A null `lag` (Redis cannot compute it after `XDEL`s or with a group created mid-stream) also exits 2, with a message to check the stream by hand; the spike does not guess.
- Corpus hashes come from `evals/corpus-manifest.json`; golden questions from `evals/golden.jsonl` (all 25, plain JSON read).

**`index_rounds.py`:** run the in-container `reset_index` via `docker compose exec`; check `IndexStatus` shows all 4 hashes `NOT_INDEXED` (E2); round 1 calls `ollama stop qwen3-embedding:4b` first (E7); publish the 4 files with `ingest_file.run(..., wait=None, namespace=eval)`, recording when each call returns (its XADD is the last step, after the MinIO put; the first return is the round start); poll every 2 s until all 4 are `INDEXED`, any is `FAILED` (E3) or 90 min pass (E4). Output per hash: path, size, publish time, first `INDEXED` time or final state with `reason`, `retryable`, `attempts`; round total; largest gap; validity.

**`collect.py`:** for each question in file order, `Retrieve(query, k = 10, namespace = eval, min_score = 0)` with a per-call deadline (`--deadline`, default 120 s: pass 3's first call loads the embedding model cold), timed on the client. If pass 3 still fails on the deadline, the README's retry is: `ollama stop` and restart `rag-server` again, then re-run pass 3, so the re-run is cold too. Output: pass number, fingerprint, `golden_sha256` (raw file bytes), per question `id`, `type`, latency, hits (`rank`, `doc_hash`, `text`, `score`), hit count, error. Any gRPC error on a call → exit 2 after writing nothing (E1); a spike pass with holes is not usable.

**`diff_passes.py`:** per question, compare the ordered `(doc_hash, text)` lists and scores with pass 1:
- `identical`: same order, every score within 1e-6.
- `ties_only`: same set, scores within 1e-6, order differs only inside groups of equal score.
- `drift`: anything else (different set, or a score off by more than 1e-6).
Run verdict = worst question verdict. Also reports per compared pass: max |Δscore| over matched hits, count of questions with a rank or set change, fingerprint equal (E5), foreign `doc_hash` count (E9), hit counts below 10 (E10). The #9 consequence rests on `metrics_equal` (from `score.py`) first and the verdict second: score jitter with the same ranks leaves the metrics identical.

**`score.py`:** check `golden_sha256` matches the file (E6); load with `analytics.golden.load_golden` and record `golden_version`; for each answerable item build passages with `matcher.prepare_passage` and chunks with `matcher.prepare_chunk`, then `hit_at_k`, `first_hit_rank`, `best_coverage_at_k` for k ∈ {1, 3, 5, 10} at τ = 0.8 (`MATCHER_VERSION` recorded). Aggregate: Hit@k, MRR@10 (1 / first hit rank within 10, else 0), mean best coverage@k; Hit@5 at τ ∈ {0.6, 0.7, 0.8, 0.9}; count with best coverage@5 in [0.7, 0.9). Every pass file present is scored; `metrics_equal` per pass (vs pass 1, exact equality of the aggregates and of every per-question hit and rank) is written to `results/metrics-equal.json` (its own file: `determinism.json` has one writer, `diff_passes.py`).

**Notes file** (`docs/spikes/eval-e2e-spike.md`): environment (machine, Ollama version, model digest, git sha, fingerprint, "no user activity" precondition, E8), caveats (cold = model unloaded, not a reboot; the timeout assumes one idle consumer with nothing queued ahead, so a user ingest queued before eval lengthens it), the three result tables, and one "Consequence" line each for #4 (new defaults), #5 (tie-break needed or not), #9 (criterion stands or becomes "identical metrics"), #11 (expected flip headroom).

### Nice to have
- `index_rounds.py` prints a one-line progress update per poll that changes state.
- Per-document chunk count in the round output (from `IndexStatus` if exposed, else omitted).

### Out of scope
- Any code in `services/analytics/src` or `services/rag-service/src`; gRPC stubs for analytics (#2).
- Recipe B (#10); τ tuning (Q9); Recall@k with multiple evidence passages (#6 defines it).
- Re-XADD or retry logic (#4); a `make` target; CI.
- Editing the epic's Decision 1 or success criteria: the owner does that from the notes after reading them.

## Data Model

None. No tables, no migrations. Outputs are JSON files under `scripts/spikes/eval-e2e/results/`.

## API Changes

None. Read-only clients of the existing `RagEngineService.IndexStatus` and `Retrieve` (`protos/rag/v1/rag.proto`), plus the existing `ingest_file` and `reset_index` tools.

## UI Changes

None.

## Edge Cases

| # | Case | Handling |
|---|---|---|
| E1 | Stack down or recipe A unreachable | Exit 2 with a message; write no partial JSON |
| E2 | `eval` not clean after the reset | Refuse the round (exit 2) unless all 4 hashes are `NOT_INDEXED`. `reset_index` clears `indexed_documents` and `ingest_failures` for the namespace, so a leftover `INDEXED` or `FAILED` means the reset hit the wrong registry |
| E3 | A document ends `FAILED` in a round | Record hash, `reason`, `retryable`, `attempts`; round marked invalid; no window or timeout derived; no re-XADD |
| E4 | A round does not finish | 90 min hard cap per round; abort, record per-hash state at the cap, round invalid |
| E5 | Fingerprint changes between rounds or passes | Recorded at each start; mismatch makes the affected comparison invalid |
| E6 | Golden set edited between collect and score | `score.py` exits 2 on a `golden_sha256` mismatch |
| E7 | `ollama stop` says the model is not loaded | Treated as already cold; noted in the output |
| E8 | User traffic on recipe A during the spike | Not detectable; the notes state the precondition and the caveat |
| E9 | A hit's `doc_hash` is not in the corpus manifest | Counted and flagged (namespace leak); does not abort |
| E10 | Fewer than 10 hits | Diffed and scored as returned; count recorded |
| E11 | Second consumer on the ingest group (host worker left running) | Preflight exits 2 naming the consumers |
| E12 | Backlog on `ingest.docs` (an old crashed event pending, or user documents not yet delivered) | Preflight exits 2 when the group's `pending` or `lag` is not 0, so a round never times other work |

## Testing Criteria

Only `spikelib.py` is unit-tested; the scripts are thin I/O around it and are proven by the run itself. Run with `cd services/analytics && uv run pytest ../../scripts/spikes/eval-e2e`. **Test list awaits owner approval before test code is written (PRD 0.4).**

### Happy path
- **V1** two equal passes → every question `identical`, run verdict `identical`.
- **V2** two hits with equal score swapped → `ties_only`.
- **G1** first publish at t0, `INDEXED` at t0+30, t0+40, t0+100, t0+400 s → largest gap 300 s, total 400 s.
- **G2** two rounds with totals 400 s and 520 s and largest gaps 300 s and 250 s → timeout 780 s (1.5 × 520), window 600 s (2 × 300, the max over rounds). *Extended at gate review 2026-12-22 to cover the window across rounds; awaits owner approval.*

### Edge cases
- **V3** scores differ by 2e-6 at the same rank → `drift`.
- **V4** one pass has a `doc_hash` the other lacks → `drift`.
- **V5** order differs between hits with different scores → `drift`, not `ties_only`.
- **V6** one question `drift`, the rest `identical` → run verdict `drift` (worst wins).
- **V7** pass with 7 hits vs pass with 7 identical hits → `identical`; the short count is reported.
- **G3** a round with one `FAILED` hash → invalid, derive functions refuse it (no window).
- **G4** all `INDEXED` at the same poll → largest gap equals the time from round start.
- **H1** `file_sha256` of a known byte string equals its known digest.

## Dependencies

- Epic 1 merged (`Retrieve`, `IndexStatus`, `ingest_file --namespace`, `reset_index --namespace`): done, `368700f`.
- Epic 2 merged (`analytics.matcher`, `analytics.golden`, `evals/corpus-manifest.json`, golden v1): done, `2524af8`.
- Compose stack running with host Ollama (`GROQ_API_KEY="$GROQ" make stack`); no host `run_worker` or `run_server`.
- Branch `feature/eval-spike` from `rag_eval` (trunk for eval work); local `--no-ff` merge on the owner's go.
