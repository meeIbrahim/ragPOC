"""summarize (epic 3 #6): spec tests M1-M6. Pure: hand-built rows and records, no store."""

import dataclasses
import json
import statistics
from datetime import timedelta

import pytest
from store.store_helpers import START

from analytics.recipe_client import RecipeCallError, RecipeUnreachable
from analytics.score import ScoreDataError, question_scores, summarize
from analytics.store import Record, Run, RunStatus, ScoreRow


def make_run(k: int = 10, **overrides) -> Run:
    values = dict(
        id=7,
        recipe_name="A",
        endpoint="e",
        golden_version="v1",
        corpus_hash="c",
        analytics_sha="s",
        k=k,
        fingerprint="fp",
        status=RunStatus.COMPLETE,
        failure_reason=None,
        progress_indexed=4,
        progress_total=4,
        created_at=START,
        preparing_started_at=START,
        progress_changed_at=START,
        first_xadd_at=None,
        all_indexed_at=None,
        finished_at=START,
    )
    values.update(overrides)
    return Run(**values)


def row(
    qid: str, hit: dict, coverage: dict, rr: float, first: int | None = None
) -> ScoreRow:
    metrics = {
        "coverage": {str(k): v for k, v in coverage.items()},
        "first_hit_rank": first,
        "hit": {str(k): v for k, v in hit.items()},
        "rr": rr,
    }
    return ScoreRow(qid, json.dumps(metrics, sort_keys=True, separators=(",", ":")))


def record(qid: str, latency_ms: float = 10.0, error: str | None = None) -> Record:
    return Record(
        run_id=7,
        question_id=qid,
        contexts_json=None if error else "[]",
        latency_ms=latency_ms,
        error=error,
        created_at=START,
        updated_at=START,
    )


ALL = {1: 1, 3: 1, 5: 1, 10: 1}
NONE = {1: 0, 3: 0, 5: 0, 10: 0}
ROWS = [
    row("q1", ALL, {1: 1.0, 3: 1.0, 5: 1.0, 10: 1.0}, 1.0, 1),
    row("q2", {1: 0, 3: 1, 5: 1, 10: 1}, {1: 0.2, 3: 0.9, 5: 1.0, 10: 1.0}, 1 / 3, 3),
    row("q3", NONE, {1: 0.0, 3: 0.1, 5: 0.1, 10: 0.4}, 0, None),
]


def test_m1_recall_mrr_and_mean_coverage():
    m = summarize(make_run(), ROWS, [record("q1"), record("q2"), record("q3")])
    assert m.ks == (1, 3, 5, 10)
    assert m.scored == 3
    assert m.recall == pytest.approx({1: 1 / 3, 3: 2 / 3, 5: 2 / 3, 10: 2 / 3})
    assert m.mrr == pytest.approx((1 + 1 / 3 + 0) / 3)
    assert m.mean_coverage == pytest.approx(
        {1: 1.2 / 3, 3: 2.0 / 3, 5: 2.1 / 3, 10: 2.4 / 3}
    )


def test_m2_nothing_scored_gives_none_not_zero():
    down = str(RecipeUnreachable("A", "UNAVAILABLE", "down"))
    m = summarize(make_run(), [], [record("q1", error=down)])
    assert m.scored == 0
    assert m.recall is None and m.mrr is None and m.mean_coverage is None
    assert m.ks == (1, 3, 5, 10)


def test_m3_errored_timeouts_and_excluded_counts():
    timeout = str(RecipeUnreachable("A", "DEADLINE_EXCEEDED", "slow"))
    down = str(RecipeUnreachable("A", "UNAVAILABLE", "down"))
    invalid = str(RecipeCallError("A", "INVALID_ARGUMENT", "bad"))
    records = [
        record("q1"),
        record("q2"),
        record("q3"),
        record("q4", error=timeout),
        record("q5", error=down),
        record("q6", error=invalid),
        record("u1"),
        record("u2"),
    ]
    m = summarize(make_run(), ROWS, records)
    assert (m.scored, m.errored, m.timeouts, m.excluded) == (3, 3, 1, 2)


def test_m4_latency_percentiles_over_error_free_records():
    latencies = [12.0, 40.0, 7.0, 100.0, 25.0]
    records = [record(f"q{i}", latency_ms=v) for i, v in enumerate(latencies)]
    records.append(
        record("u1", latency_ms=55.0)
    )  # unanswerable: still a query, still counted
    records.append(
        record(
            "e1", latency_ms=75000.0, error="recipe A unreachable: DEADLINE_EXCEEDED: x"
        )
    )
    m = summarize(make_run(), [], records)
    q = statistics.quantiles(latencies + [55.0], n=100, method="inclusive")
    assert m.latency_p50_ms == q[49]
    assert m.latency_p95_ms == q[94]
    assert m.latency_p50_ms == 32.5


def test_m4_one_or_zero_latencies():
    one = summarize(make_run(), [], [record("q1", latency_ms=9.5)])
    assert one.latency_p50_ms == one.latency_p95_ms == 9.5
    none = summarize(make_run(), [], [record("q1", error="boom")])
    assert none.latency_p50_ms is None and none.latency_p95_ms is None


def test_m5_time_to_index():
    run = make_run(first_xadd_at=START, all_indexed_at=START + timedelta(seconds=252.9))
    assert summarize(run, [], []).time_to_index_s == pytest.approx(252.9)
    assert (
        summarize(make_run(), [], []).time_to_index_s is None
    )  # already indexed (Decision 13)
    assert (
        summarize(dataclasses.replace(run, all_indexed_at=None), [], []).time_to_index_s
        is None
    )


def test_m6_rows_with_other_ks_are_rejected():
    short = row("q4", {1: 1, 3: 1, 5: 1}, {1: 1.0, 3: 1.0, 5: 1.0}, 1.0, 1)
    with pytest.raises(ScoreDataError, match="q4"):
        summarize(make_run(), ROWS + [short], [])


def test_m6_corrupt_metrics_json_is_rejected():
    with pytest.raises(ScoreDataError, match="q9"):
        summarize(make_run(), [ScoreRow("q9", "not json")], [])


def test_run_k_5_reports_three_ks():
    rows = [row("q1", {1: 1, 3: 1, 5: 1}, {1: 1.0, 3: 1.0, 5: 1.0}, 1.0, 1)]
    m = summarize(make_run(k=5), rows, [record("q1")])
    assert m.ks == (1, 3, 5)
    assert m.recall == {1: 1.0, 3: 1.0, 5: 1.0}


# --- epic 3 #8, PD5: one row parsed for the per-question view ---


def test_question_scores_returns_the_row_metrics_with_str_k_keys():
    assert question_scores(make_run(), ROWS[1]) == {
        "coverage": {"1": 0.2, "3": 0.9, "5": 1.0, "10": 1.0},
        "first_hit_rank": 3,
        "hit": {"1": 0, "3": 1, "5": 1, "10": 1},
        "rr": 1 / 3,
    }


def test_question_scores_rejects_rows_summarize_rejects():
    short = row("q4", {1: 1, 3: 1, 5: 1}, {1: 1.0, 3: 1.0, 5: 1.0}, 1.0, 1)
    with pytest.raises(ScoreDataError, match="run 7 question q4"):
        question_scores(make_run(), short)
    with pytest.raises(ScoreDataError, match="run 7 question q9"):
        question_scores(make_run(), ScoreRow("q9", "not json"))
