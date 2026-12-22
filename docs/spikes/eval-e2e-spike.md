# Spike: eval determinism and timing (epic `rag-eval-retrieval-e2e`, feature 0)

**Run**: 2026-12-22, compose stack (`ragpoc`), recipe A
**Spec**: `.planning/specs/eval-spike.md` · **Scripts and raw results**: `scripts/spikes/eval-e2e/`

## Environment

| Item | Value |
|---|---|
| Machine | Darwin arm64 (M4) |
| Ollama | 0.40.24, host |
| Embedding model | `qwen3-embedding:4b`, ID `df5bd2e3c74c` |
| Recipe A fingerprint | `c988179ffe06` (unchanged across every round and pass) |
| Git sha of the scripts | `6b15a74` |
| Golden set | v1, `golden_version` `8aee0f40…55ad`, 25 items (21 answerable, 4 unanswerable) |
| Matcher | `MATCHER_VERSION` 1, τ = 0.8 |

Preconditions held as far as the scripts can check: one live consumer, no backlog on `ingest.docs`, corpus hashes equal to the manifest. No user activity on recipe A was intended during the run; the scripts cannot verify it.

**Run note.** A shell mistake (zsh does not word-split `$RS`) skipped the scripts of one batch but ran its `ollama stop` and `rag-server` restart before round 2. The model was reloaded with one embed call before round 2 started, so round 2 began warm as planned. No results file came from the failed batch.

## 1. Index time

Four documents published back to back; the consumer processes them one at a time, in publish order. Times from the first publish.

| Document | Size | Round 1, cold | Round 2, warm |
|---|---|---|---|
| `jekyll-and-hyde.txt` | 163 KB | 138.5 s | 150.5 s |
| `kubernetes-pods.md` | 26 KB | 160.6 s | 172.6 s |
| `nist-csf-2.0.pdf` | 1.5 MB | 212.8 s | 228.8 s |
| `rust-ownership.md` | 25 KB | 234.8 s | 252.9 s |
| **Total** | | **234.8 s** | **252.9 s** |
| **Largest gap** | | 138.5 s (first document) | 150.5 s (first document) |

- The slowest document is Jekyll (about 2.5 min), not the NIST PDF (about 55 s). Jekyll's plain text yields the most chunks.
- The warm round was about 8% slower than the cold one, so loading the model is not a visible part of the time. "Cold" here means the model was unloaded; its weights stay in the OS page cache.
- Derived (`spikelib`): **progress window = 2 × 150.5 s = 301 s (about 5 min)**; **readiness timeout = 1.5 × 252.9 s = 379 s (about 6.3 min)**.

## 2. Determinism

All passes call `Retrieve(k = 10, eval, min_score = 0)` sequentially in golden file order.

| Pass vs pass 1 | What differs | Verdict | Max \|Δscore\| | Questions reordered | `metrics_equal` |
|---|---|---|---|---|---|
| Pass 0 | other index build (after round 1) | identical | 0 | 0 | true |
| Pass 2 | back to back | identical | 0 | 0 | true |
| Pass 3 | `ollama stop` + `rag-server` restart | identical | 0 | 0 | true |

No foreign `doc_hash` in any hit, no short hit lists (all 25 questions returned 10 hits). Scores are bit-identical, not just within 1e-6.

| Pass | Latency p50 | p95 | First call |
|---|---|---|---|
| 0 | 198 ms | 203 ms | 225 ms |
| 1 | 202 ms | 208 ms | 227 ms |
| 2 | 206 ms | 210 ms | 228 ms |
| 3 (model reloaded) | 209 ms | 227 ms | 238 ms |

## 3. Ceiling (pass 1, 21 answerable items, τ = 0.8)

| k | 1 | 3 | 5 | 10 |
|---|---|---|---|---|
| Hit@k | 0.476 (10/21) | 0.714 (15/21) | **0.857 (18/21)** | 0.952 (20/21) |
| Mean best coverage@k | 0.500 | 0.740 | 0.881 | 0.955 |

MRR@10 = 0.617.

| τ | 0.6 | 0.7 | 0.8 | 0.9 |
|---|---|---|---|---|
| Hit@5 | 0.857 | 0.857 | 0.857 | 0.857 |

Items with best coverage@5 in [0.7, 0.9): **0**. Coverage is bimodal on this set (an evidence passage is either in a retrieved chunk or not), so τ does not move Hit@5 anywhere in 0.6–0.9.

Misses at k = 5: `k8s-pod-template-change` (first hit at rank 8), `rust-copy-eligible-types` (rank 8), `jekyll-impure-salt` (not in the top 10; coverage@10 = 0.06).

**Hand check (plan PD6):** for `k8s-static-pod-restart` and `k8s-pod-template-change`, the normalized evidence text appears verbatim in the hits at ranks 3 and 8, equal to the matcher's first-hit ranks; MRR@10 and Hit@5 recomputed by hand from `per-question.json` match `ceiling.json`.

## Consequences

- **#4 (readiness loop):** Decision 1's starting values (10 min window, 45 min timeout) are about 2× and 7× too generous. Proposed defaults: **progress window 5 min, readiness timeout 7 min** (379 s rounded up). Both assume one idle consumer and nothing queued ahead; a user upload queued before the eval documents, or recipe B indexing on the same Ollama, lengthens them. The owner sets the final values in the epic.
- **#5 (collect):** no tie-break needed. Keep collecting sequentially in golden file order: concurrent `Retrieve` calls were not tested.
- **#9 (acceptance):** the criterion "two runs on an unchanged recipe A give identical retrieval metrics" stands as written. Ranks and scores were identical even across an index rebuild and a model reload.
- **#11 (compare):** recipe A hits 18/21 at k = 5, so recipe B can win at most 3 Hit@5 flips. The best exact McNemar p for B winning is then 0.25 (b = 3, c = 0): **with golden set v1, B can never be shown significantly better than A on Hit@5; it can only be shown worse** (6 or more losses). At k = 1 there is room (11 misses), but PRD 7.4 makes Hit@5 the only k with a claim. Options for the owner (not decided here): accept it as the honest result, grow the golden set (v2), or revisit the primary k.
- **Q9 (τ tuning):** τ is not sensitive on this set (0 items near the cut, Hit@5 flat over 0.6–0.9). 0.8 can stay.
- **Retrieve deadline:** the 120 s default in the spike is far above any observed call (≤ 238 ms, including the first call after a model reload).
