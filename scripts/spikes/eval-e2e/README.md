# Eval determinism and timing spike

Measures three things epic `rag-eval-retrieval-e2e` builds on (spec `.planning/specs/eval-spike.md`):

1. **Index time** per corpus document, cold and warm, to set the readiness progress window and timeout (#4).
2. **Determinism**: do repeated `Retrieve` passes on an unchanged recipe A give the same ranks and metrics (#5, #9)?
3. **Ceiling**: recipe A's Hit@k, MRR@10 and coverage on the golden set (#11).

Results go to `results/`, the write-up to `docs/spikes/eval-e2e-spike.md`. Not part of `make test`.

## Preconditions

- The compose stack runs from the **main checkout**: `GROQ_API_KEY="$GROQ" make stack`. Its compose project is
  named after the checkout directory (`ragpoc`). From a worktree, pass `--compose-project ragpoc` (or set
  `COMPOSE_PROJECT_NAME`), because the Makefile would otherwise name the project after the worktree.
- No host `make run_worker` or `make run_server`: a second consumer on `rag-pdf-fixed` makes preflight exit 2.
- Host Ollama is running, with `qwen3-embedding:4b` pulled.
- **No user activity** on recipe A during the run (uploads, Ask): it shares Ollama and the ingest stream, and the
  scripts cannot detect it. Every timing carries this caveat.
- The consumer is idle and `ingest.docs` has no backlog. Preflight checks both and exits 2 otherwise; if the
  consumer is busy on a long document, wait and re-run.

Round 1 and round 2 **reset recipe A's `eval` namespace** (`reset_index --namespace eval` inside `rag-consumer`).
`user` documents are not touched. Each round can take up to 90 min.

## Run order

From the repository root (or the worktree root). `rs` and `an` run Python in the two borrowed uv
environments. They are functions, not variables: zsh does not word-split a variable, so storing the
`uv run` command in one and expanding it fails there.

```sh
rs() { uv run --project services/rag-service python "$@"; }
an() { uv run --project services/analytics python "$@"; }
S=scripts/spikes/eval-e2e

rs $S/index_rounds.py --round 1        # cold: ollama stop, reset, publish 4 files, poll
rs $S/collect.py --pass 0              # retrieval on the first index build
rs $S/index_rounds.py --round 2        # warm: reset, publish, poll; leaves the corpus indexed
rs $S/collect.py --pass 1
rs $S/collect.py --pass 2              # right after pass 1
ollama stop qwen3-embedding:4b
docker compose -p ragpoc restart rag-server
rs $S/collect.py --pass 3              # model reloaded, server restarted
python3 $S/diff_passes.py               # passes 0, 2, 3 vs 1
an $S/score.py                         # every pass; ceiling from pass 1
```

**Pass 3 retry:** if a call hits the deadline (`--deadline`, default 120 s) the pass writes nothing. Run
`ollama stop` and restart `rag-server` again before re-running pass 3, so the re-run is cold too.

Scripts refuse to overwrite a results file; add `--force` to redo a step. Each results file has one writer.

## Outputs

| File | Written by | What to read |
|---|---|---|
| `index-round-{1,2}.json` | `index_rounds.py` | `valid`, `total_s`, `largest_gap_s`, per-document `indexed_after_s` and `final_state` |
| `pass-{0,1,2,3}.json` | `collect.py` | Per question: hits (`rank`, `doc_hash`, `text`, `score`), `latency_ms` |
| `determinism.json` | `diff_passes.py` | Per compared pass: `verdict` (`identical` / `ties_only` / `drift`), `max_abs_score_delta`, `questions_rank_or_set_changed`, `fingerprint_equal`, `foreign_doc_hash_hits` |
| `metrics-equal.json` | `score.py` | Per pass: `metrics_equal` vs pass 1. This, not the verdict, decides #9: score jitter with the same ranks leaves metrics identical |
| `ceiling.json` | `score.py` | Hit@{1,3,5,10}, MRR@10, mean best coverage@k at τ = 0.8, Hit@5 by τ, `near_cut_count` |
| `per-question.json` | `score.py` | Per answerable item: best coverage@k, hit@k, first hit rank |

Derived readiness defaults: progress window = 2 × the larger `largest_gap_s` of the two valid rounds; timeout =
1.5 × the larger `total_s` (`spikelib.progress_window`, `spikelib.readiness_timeout`).

## Files

`spikelib.py` (pure, tested), `common.py` (stdlib I/O), `recipe.py` (gRPC, Redis, compose; rag-service env only),
the four CLIs above, `test_spikelib.py`. Tests:

```sh
cd services/analytics && uv run pytest ../../scripts/spikes/eval-e2e
```
