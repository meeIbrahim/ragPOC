"""Comparing two COMPLETE runs (epic 3 #11): exact McNemar on Hit@5 and the compare body.

Pure: no store, no clock, no I/O. EvalService.compare checks that the two runs may be compared
(status, golden version, corpus hash, k, current scorer version) and loads their rows; this module
trusts its caller on those checks (plan PD2).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from analytics.golden import GoldenItem
from analytics.score import (
    RunMetrics,
    ScoreDataError,
    question_scores,
    run_ks,
    summarize,
)
from analytics.store import Record, Run, ScoreRow
from analytics.store.models import format_ts

# PRD 7.4: the one k a p-value is claimed for; other ks show flips without a claim (spec A4).
PRIMARY_K = 5


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value on the discordant counts b and c (spec A2, PRD 7.4).

    It is the exact binomial test of b against n = b + c at p = 0.5, so it equals
    scipy.stats.binomtest(b, n, 0.5).pvalue. Integer arithmetic and one correctly rounded division
    give the nearest float to the exact value."""
    for count in (b, c):
        if not isinstance(count, int) or isinstance(count, bool):
            raise ValueError(f"McNemar counts must be int, got {count!r}")
        if count < 0:
            raise ValueError(f"McNemar counts must be non-negative, got {count}")
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(b, c) + 1))
    return min(1.0, (2 * tail) / 2**n)


@dataclass(frozen=True)
class Side:
    """One run with its rows under the current scorer version and all of its records."""

    run: Run
    rows: Sequence[ScoreRow]
    records: Sequence[Record]


class QuestionSetMismatch(ScoreDataError):
    """Two COMPLETE runs on one golden version always score the same questions: a data bug."""

    def __init__(self, only_a: int, only_b: int) -> None:
        super().__init__(only_a, only_b)
        self.only_a = only_a
        self.only_b = only_b

    def __str__(self) -> str:
        return f"scored question sets differ ({self.only_a} only in a, {self.only_b} only in b)"


def build_comparison(
    a: Side,
    b: Side,
    *,
    scorer_version: str,
    items: Mapping[str, GoldenItem] | None,
) -> dict[str, Any]:
    """The GET /compare body (spec "API Changes"). `items` is the on-disk golden set in file order
    when it is the runs' golden version, else None: flips are then in question id order and carry
    no question text (D1, A3, PD4)."""
    ids_a = {row.question_id for row in a.rows}
    ids_b = {row.question_id for row in b.rows}
    if ids_a != ids_b:
        raise QuestionSetMismatch(len(ids_a - ids_b), len(ids_b - ids_a))
    metrics_a = summarize(a.run, a.rows, a.records)
    metrics_b = summarize(b.run, b.rows, b.records)
    scores_a = {row.question_id: question_scores(a.run, row) for row in a.rows}
    scores_b = {row.question_id: question_scores(b.run, row) for row in b.rows}
    order = _question_order(ids_a, items)
    ks = run_ks(a.run.k)
    flips = {str(k): _flips(k, order, scores_a, scores_b, items) for k in ks}
    primary = flips.get(str(PRIMARY_K))
    mcnemar = None
    if primary is not None:
        mcnemar = {
            "k": PRIMARY_K,
            "n_questions": len(ids_a),
            "a_only": primary["a_only_count"],
            "b_only": primary["b_only_count"],
            "discordant": primary["a_only_count"] + primary["b_only_count"],
            "p_value": mcnemar_exact(primary["a_only_count"], primary["b_only_count"]),
        }
    return {
        "a": _identity(a.run),
        "b": _identity(b.run),
        "golden_version": a.run.golden_version,
        "corpus_hash": a.run.corpus_hash,
        "k": a.run.k,
        "scorer_version": scorer_version,
        "same_fingerprint": a.run.fingerprint is not None
        and a.run.fingerprint == b.run.fingerprint,
        "n_questions": len(ids_a),
        "metrics": _metrics(ks, metrics_a, metrics_b),
        "flips": flips,
        "mcnemar": mcnemar,
        "mcnemar_absent_reason": None
        if mcnemar is not None
        else f"primary k {PRIMARY_K} not scored at k = {a.run.k}",
    }


def _identity(run: Run) -> dict[str, Any]:
    return {
        "id": run.id,
        "recipe": run.recipe_name,
        "fingerprint": run.fingerprint,
        "analytics_sha": run.analytics_sha,
        "finished_at": None if run.finished_at is None else format_ts(run.finished_at),
    }


def _question_order(ids: set[str], items: Mapping[str, GoldenItem] | None) -> list[str]:
    if items is None:
        return sorted(ids)
    position = {item_id: index for index, item_id in enumerate(items)}
    return sorted(ids, key=lambda qid: (position.get(qid, len(position)), qid))


def _flips(
    k: int,
    order: Sequence[str],
    scores_a: Mapping[str, Mapping[str, Any]],
    scores_b: Mapping[str, Mapping[str, Any]],
    items: Mapping[str, GoldenItem] | None,
) -> dict[str, Any]:
    key = str(k)
    a_only: list[dict[str, Any]] = []
    b_only: list[dict[str, Any]] = []
    for qid in order:
        hit_a, hit_b = scores_a[qid]["hit"][key], scores_b[qid]["hit"][key]
        if hit_a == hit_b:
            continue
        item = None if items is None else items.get(qid)
        entry = {
            "id": qid,
            "question": None if item is None else item.question,
            "a_first_hit_rank": scores_a[qid]["first_hit_rank"],
            "b_first_hit_rank": scores_b[qid]["first_hit_rank"],
        }
        (a_only if hit_a else b_only).append(entry)
    return {
        "a_only_count": len(a_only),
        "b_only_count": len(b_only),
        "a_only": a_only,
        "b_only": b_only,
    }


def _pair(a: float | None, b: float | None) -> dict[str, float | None]:
    # D3: delta = b - a, null when either side is null (time to index on an "already indexed" run).
    return {"a": a, "b": b, "delta": None if a is None or b is None else b - a}


def _per_k(
    ks: Sequence[int], a: Mapping[int, float] | None, b: Mapping[int, float] | None
) -> dict[str, dict[str, float | None]]:
    return {
        str(k): _pair(None if a is None else a[k], None if b is None else b[k])
        for k in ks
    }


def _metrics(ks: Sequence[int], a: RunMetrics, b: RunMetrics) -> dict[str, Any]:
    # Same keys as the run view's metrics (api.views.metrics_view), built from RunMetrics so this
    # module does not depend on the API package.
    return {
        "recall_at": _per_k(ks, a.recall, b.recall),
        "mrr": _pair(a.mrr, b.mrr),
        "mean_coverage_at": _per_k(ks, a.mean_coverage, b.mean_coverage),
        "latency_p50_ms": _pair(a.latency_p50_ms, b.latency_p50_ms),
        "latency_p95_ms": _pair(a.latency_p95_ms, b.latency_p95_ms),
        "time_to_index_s": _pair(a.time_to_index_s, b.time_to_index_s),
    }
