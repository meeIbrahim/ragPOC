"""Score every pass with the golden-set matcher. Pass 1 gives the ceiling (spec D4); the other passes
are scored only to decide `metrics_equal`. Writes results/ceiling.json, results/per-question.json
and results/metrics-equal.json (sole writer of all three).

    uv run --project services/analytics python scripts/spikes/eval-e2e/score.py
"""

from __future__ import annotations

import argparse
import sys
from typing import Any

from analytics.golden import GoldenItem, ItemType, load_golden
from analytics.matcher import (
    MATCHER_VERSION,
    best_coverage_at_k,
    first_hit_rank,
    hit_at_k,
    prepare_chunk,
    prepare_passage,
)
from common import GOLDEN_PATH, EXIT_OK, fail, read_json, results_path, utc_now, write_json_atomic
from spikelib import file_sha256

KS = (1, 3, 5, 10)
TAU = 0.8
TAU_SENSITIVITY = (0.6, 0.7, 0.8, 0.9)
NEAR_CUT = (0.7, 0.9)  # [low, high) band of best coverage@5 around TAU
CEILING_PASS = 1
PASSES = (0, 1, 2, 3)


def _score_question(item: GoldenItem, hit_texts: list[str]) -> dict[str, Any]:
    passages = [prepare_passage(e.text) for e in item.evidence]
    chunks = [prepare_chunk(t) for t in hit_texts]
    rank = first_hit_rank(passages, chunks, TAU)
    return {
        "id": item.id,
        "type": item.type.value,
        "best_coverage_at_k": {str(k): best_coverage_at_k(passages, chunks, k) for k in KS},
        "hit_at_k": {str(k): hit_at_k(passages, chunks, k, TAU) for k in KS},
        "hit_at_5_by_tau": {str(t): hit_at_k(passages, chunks, 5, t) for t in TAU_SENSITIVITY},
        "first_hit_rank": rank,
    }


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def _aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    low, high = NEAR_CUT
    return {
        "answerable_items": len(rows),
        "hit_at_k": {str(k): _mean([r["hit_at_k"][str(k)] for r in rows]) for k in KS},
        "mrr_at_10": _mean([1 / r["first_hit_rank"] if r["first_hit_rank"] else 0.0 for r in rows]),
        "mean_best_coverage_at_k": {str(k): _mean([r["best_coverage_at_k"][str(k)] for r in rows]) for k in KS},
        "hit_at_5_by_tau": {str(t): _mean([r["hit_at_5_by_tau"][str(t)] for r in rows]) for t in TAU_SENSITIVITY},
        "near_cut_count": sum(1 for r in rows if low <= r["best_coverage_at_k"]["5"] < high),
    }


def _score_pass(pass_: dict[str, Any], answerable: list[GoldenItem]) -> list[dict[str, Any]]:
    by_id = {q["id"]: q for q in pass_["questions"]}
    missing = [item.id for item in answerable if item.id not in by_id]
    if missing:
        fail(f"pass {pass_['pass']} lacks golden items {missing}")
    rows = []
    for item in answerable:
        hits = sorted(by_id[item.id]["hits"], key=lambda h: h["rank"])
        rows.append(_score_question(item, [h["text"] for h in hits]))
    return rows


def _comparable(rows: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return [(r["id"], tuple(r["hit_at_k"].items()), r["first_hit_rank"]) for r in rows]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--force", action="store_true", help="overwrite existing results files")
    args = parser.parse_args(argv)

    golden_sha256 = file_sha256(GOLDEN_PATH)
    passes = {n: read_json(p) for n in PASSES if (p := results_path(f"pass-{n}.json")).exists()}
    if CEILING_PASS not in passes:
        fail(f"pass-{CEILING_PASS}.json is required")
    for n, pass_ in passes.items():
        if pass_["golden_sha256"] != golden_sha256:
            fail(f"evals/golden.jsonl changed since pass {n} was collected (E6)")

    golden = load_golden(GOLDEN_PATH)
    answerable = [item for item in golden.items if item.type is not ItemType.UNANSWERABLE]
    scored = {n: _score_pass(p, answerable) for n, p in passes.items()}
    aggregates = {n: _aggregate(rows) for n, rows in scored.items()}
    meta = {"created_at": utc_now(), "golden_version": golden.golden_version, "matcher_version": MATCHER_VERSION,
            "tau": TAU, "ks": list(KS), "unanswerable_excluded": len(golden.items) - len(answerable)}

    outputs = [results_path(n) for n in ("ceiling.json", "per-question.json", "metrics-equal.json")]
    existing = [p.name for p in outputs if p.exists()]
    if existing and not args.force:
        fail(f"{', '.join(existing)} exist; pass --force to overwrite")  # checked before any write

    base_rows, base_agg = scored[CEILING_PASS], aggregates[CEILING_PASS]
    write_json_atomic(results_path("ceiling.json"), {**meta, "pass": CEILING_PASS, **base_agg}, force=args.force)
    write_json_atomic(results_path("per-question.json"), {**meta, "pass": CEILING_PASS, "questions": base_rows},
                      force=args.force)
    write_json_atomic(results_path("metrics-equal.json"), {**meta, "base_pass": CEILING_PASS, "passes": [{
        "pass": n,
        "metrics_equal": aggregates[n] == base_agg and _comparable(scored[n]) == _comparable(base_rows),
        "aggregates": aggregates[n],
    } for n in sorted(scored) if n != CEILING_PASS]}, force=args.force)

    print(f"pass {CEILING_PASS}: Hit@5 {base_agg['hit_at_k']['5']:.3f}, MRR@10 {base_agg['mrr_at_10']:.3f}, "
          f"{base_agg['near_cut_count']} near the cut, over {base_agg['answerable_items']} answerable items")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
