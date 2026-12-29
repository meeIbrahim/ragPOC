"""The compare body builder (epic 3 #11, spec A3, A4, D1, D3, plan PD2, PD4, PD5): B1-B8.

Pure fixtures: Run, Record and ScoreRow values built in memory, no store. Each score row is derived
from a first-hit rank, so hit, rr and coverage agree the way the real scorer writes them.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from analytics.compare import (
    QuestionSetMismatch,
    Side,
    build_comparison,
    mcnemar_exact,
)
from analytics.golden import GoldenItem, ItemType, Provenance
from analytics.score import ScoreDataError, metrics_json, run_ks, summarize
from analytics.store import Record, Run, RunStatus, ScoreRow

VERSION = "s1-m1-tau0.8"
T0 = datetime(2026, 12, 29, 10, 0, 0, 123456, tzinfo=UTC)


def make_run(
    run_id: int,
    recipe: str = "A",
    fingerprint: str | None = "fp-a",
    k: int = 10,
    sha: str = "sha-1",
    indexed_s: float | None = None,
) -> Run:
    first = T0 if indexed_s is not None else None
    return Run(
        id=run_id,
        recipe_name=recipe,
        endpoint=f"{recipe.lower()}:50051",
        golden_version="g1",
        corpus_hash="c1",
        analytics_sha=sha,
        k=k,
        fingerprint=fingerprint,
        status=RunStatus.COMPLETE,
        failure_reason=None,
        progress_indexed=None,
        progress_total=None,
        created_at=T0,
        preparing_started_at=T0,
        progress_changed_at=None,
        first_xadd_at=first,
        all_indexed_at=None if first is None else first + timedelta(seconds=indexed_s),
        finished_at=T0 + timedelta(minutes=run_id),
    )


def row(question_id: str, first: int | None, k: int = 10) -> ScoreRow:
    ks = run_ks(k)
    hit = {str(n): int(first is not None and first <= n) for n in ks}
    return ScoreRow(
        question_id,
        metrics_json(
            {
                "coverage": {str(n): float(hit[str(n)]) * 0.9 for n in ks},
                "first_hit_rank": first,
                "hit": hit,
                "rr": 1 / first if first is not None else 0,
            }
        ),
    )


def rec(run_id: int, question_id: str, latency: float) -> Record:
    return Record(run_id, question_id, "[]", latency, None, T0, T0)


def side(run: Run, firsts: Mapping[str, int | None], latency: float = 10.0) -> Side:
    ids = list(firsts)
    return Side(
        run=run,
        rows=[row(qid, firsts[qid], run.k) for qid in ids],
        records=[rec(run.id, qid, latency + i) for i, qid in enumerate(ids)],
    )


def item(item_id: str) -> GoldenItem:
    return GoldenItem(
        id=item_id,
        question=f"what is {item_id}?",
        golden_answer="answer",
        type=ItemType.SINGLE_FACT,
        evidence=(),
        tags=(),
        provenance=Provenance.HUMAN,
    )


def golden(*ids: str) -> dict[str, GoldenItem]:
    return {i: item(i) for i in ids}


# q1: A 1, B 4  -> A only at 1 and 3
# q2: A None, B 2 -> B only at 3, 5, 10
# q3: A 2, B 2  -> concordant
# q4: A 5, B None -> A only at 5, 10
# q5: A None, B None -> concordant misses
# q6: A 1, B 7 -> A only at 1, 3, 5
FIRSTS_A = {"q1": 1, "q2": None, "q3": 2, "q4": 5, "q5": None, "q6": 1}
FIRSTS_B = {"q1": 4, "q2": 2, "q3": 2, "q4": None, "q5": None, "q6": 7}
EXPECTED = {
    "1": (["q1", "q6"], []),
    "3": (["q1", "q6"], ["q2"]),
    "5": (["q4", "q6"], ["q2"]),
    "10": (["q4"], ["q2"]),
}


def build(a: Side, b: Side, items=None):
    return build_comparison(a, b, scorer_version=VERSION, items=items)


def ids(entries) -> list[str]:
    return [entry["id"] for entry in entries]


def test_b1_flips_per_k_match_hits_and_recall_difference():
    a = side(make_run(1, "A"), FIRSTS_A)
    b = side(make_run(2, "B", "fp-b"), FIRSTS_B)
    body = build(a, b)
    assert set(body["flips"]) == {"1", "3", "5", "10"}
    n = body["n_questions"]
    assert n == 6
    for k, (a_only, b_only) in EXPECTED.items():
        flips = body["flips"][k]
        assert ids(flips["a_only"]) == a_only, k
        assert ids(flips["b_only"]) == b_only, k
        assert flips["a_only_count"] == len(a_only)
        assert flips["b_only_count"] == len(b_only)
        recall = body["metrics"]["recall_at"][k]
        assert flips["a_only_count"] - flips["b_only_count"] == pytest.approx(
            n * (recall["a"] - recall["b"])
        )


def test_b2_flip_entries_carry_question_and_both_ranks():
    a = side(make_run(1, "A"), FIRSTS_A)
    b = side(make_run(2, "B", "fp-b"), FIRSTS_B)
    body = build(a, b, golden(*FIRSTS_A))
    assert body["flips"]["5"]["a_only"] == [
        {
            "id": "q4",
            "question": "what is q4?",
            "a_first_hit_rank": 5,
            "b_first_hit_rank": None,
        },
        {
            "id": "q6",
            "question": "what is q6?",
            "a_first_hit_rank": 1,
            "b_first_hit_rank": 7,
        },
    ]
    assert body["flips"]["5"]["b_only"] == [
        {
            "id": "q2",
            "question": "what is q2?",
            "a_first_hit_rank": None,
            "b_first_hit_rank": 2,
        },
    ]


def test_b3_golden_order_when_items_given_else_id_order_without_text():
    # Golden file order is not id order: q6 comes first.
    order = ("q6", "q4", "q1", "q2", "q3", "q5")
    a = side(make_run(1, "A"), FIRSTS_A)
    b = side(make_run(2, "B", "fp-b"), FIRSTS_B)
    with_items = build(a, b, golden(*order))
    assert ids(with_items["flips"]["5"]["a_only"]) == ["q6", "q4"]
    assert ids(with_items["flips"]["1"]["a_only"]) == ["q6", "q1"]
    without = build(a, b, None)
    assert ids(without["flips"]["5"]["a_only"]) == ["q4", "q6"]
    assert ids(without["flips"]["1"]["a_only"]) == ["q1", "q6"]
    assert all(
        entry["question"] is None
        for flips in without["flips"].values()
        for entry in flips["a_only"] + flips["b_only"]
    )


def test_b4_metric_values_equal_summarize_and_delta_is_b_minus_a():
    a = side(make_run(1, "A", indexed_s=250.5), FIRSTS_A, latency=10.0)
    b = side(make_run(2, "B", "fp-b"), FIRSTS_B, latency=30.0)
    metrics = build(a, b)["metrics"]
    ma = summarize(a.run, a.rows, a.records)
    mb = summarize(b.run, b.rows, b.records)
    for k in ma.ks:
        key = str(k)
        assert metrics["recall_at"][key] == {
            "a": ma.recall[k],
            "b": mb.recall[k],
            "delta": mb.recall[k] - ma.recall[k],
        }
        assert metrics["mean_coverage_at"][key] == {
            "a": ma.mean_coverage[k],
            "b": mb.mean_coverage[k],
            "delta": mb.mean_coverage[k] - ma.mean_coverage[k],
        }
    assert metrics["mrr"] == {"a": ma.mrr, "b": mb.mrr, "delta": mb.mrr - ma.mrr}
    assert metrics["latency_p50_ms"] == {
        "a": ma.latency_p50_ms,
        "b": mb.latency_p50_ms,
        "delta": mb.latency_p50_ms - ma.latency_p50_ms,
    }
    assert metrics["latency_p50_ms"]["delta"] == pytest.approx(20.0)
    assert metrics["latency_p95_ms"]["delta"] == pytest.approx(20.0)
    # B found everything indexed (Decision 13): a null side gives a null delta.
    assert metrics["time_to_index_s"] == {"a": 250.5, "b": None, "delta": None}
    assert set(metrics) == {
        "recall_at",
        "mrr",
        "mean_coverage_at",
        "latency_p50_ms",
        "latency_p95_ms",
        "time_to_index_s",
    }


def test_b5_mcnemar_block_uses_k5_flips_and_scored_count():
    a = side(make_run(1, "A"), FIRSTS_A)
    b = side(make_run(2, "B", "fp-b"), FIRSTS_B)
    body = build(a, b)
    assert body["mcnemar"] == {
        "k": 5,
        "n_questions": 6,
        "a_only": 2,
        "b_only": 1,
        "discordant": 3,
        "p_value": mcnemar_exact(2, 1),
    }
    assert body["mcnemar_absent_reason"] is None


def test_b5_lopsided_k5_counts_give_the_reference_p_value():
    firsts_a = {f"q{i}": 1 for i in range(8)}
    firsts_b = {f"q{i}": (None if i < 6 else 1) for i in range(8)}
    body = build(side(make_run(1), firsts_a), side(make_run(2, "B", "fp-b"), firsts_b))
    assert body["mcnemar"]["a_only"] == 6
    assert body["mcnemar"]["b_only"] == 0
    assert body["mcnemar"]["p_value"] == 0.03125


def test_b6_k_below_five_has_no_mcnemar_and_says_why():
    firsts_a = {"q1": 1, "q2": None}
    firsts_b = {"q1": None, "q2": 3}
    body = build(
        side(make_run(1, k=3), firsts_a), side(make_run(2, "B", "fp-b", k=3), firsts_b)
    )
    assert set(body["flips"]) == {"1", "3"}
    assert set(body["metrics"]["recall_at"]) == {"1", "3"}
    assert body["mcnemar"] is None
    assert body["mcnemar_absent_reason"] == "primary k 5 not scored at k = 3"


def test_b7_self_compare_is_all_zero_and_p_one():
    a = side(make_run(1, indexed_s=200.0), FIRSTS_A)
    body = build(a, a, golden(*FIRSTS_A))
    metrics = body["metrics"]
    for key in ("recall_at", "mean_coverage_at"):
        assert all(value["delta"] == 0.0 for value in metrics[key].values())
    for key in ("mrr", "latency_p50_ms", "latency_p95_ms", "time_to_index_s"):
        assert metrics[key]["delta"] == 0.0, key
    for flips in body["flips"].values():
        assert flips == {
            "a_only_count": 0,
            "b_only_count": 0,
            "a_only": [],
            "b_only": [],
        }
    assert body["mcnemar"]["p_value"] == 1.0
    assert body["mcnemar"]["discordant"] == 0
    assert body["same_fingerprint"] is True


@pytest.mark.parametrize(
    ("fp_a", "fp_b", "same"),
    [
        ("fp-x", "fp-x", True),
        ("fp-x", "fp-y", False),
        (None, None, False),
        ("fp-x", None, False),
    ],
)
def test_b8_same_fingerprint_only_for_equal_non_null(fp_a, fp_b, same):
    a = side(make_run(1, fingerprint=fp_a), FIRSTS_A)
    b = side(make_run(2, "B", fingerprint=fp_b), FIRSTS_B)
    assert build(a, b)["same_fingerprint"] is same


def test_identity_and_pair_fields():
    a = side(make_run(1, "A", sha="sha-1"), FIRSTS_A)
    b = side(make_run(2, "B", "fp-b", sha="sha-2"), FIRSTS_B)
    body = build(a, b)
    assert body["a"] == {
        "id": 1,
        "recipe": "A",
        "fingerprint": "fp-a",
        "analytics_sha": "sha-1",
        "finished_at": "2026-12-29T10:01:00.123456Z",
    }
    assert body["b"]["id"] == 2 and body["b"]["analytics_sha"] == "sha-2"
    assert body["golden_version"] == "g1"
    assert body["corpus_hash"] == "c1"
    assert body["k"] == 10
    assert body["scorer_version"] == VERSION
    assert list(body) == [
        "a",
        "b",
        "golden_version",
        "corpus_hash",
        "k",
        "scorer_version",
        "same_fingerprint",
        "n_questions",
        "metrics",
        "flips",
        "mcnemar",
        "mcnemar_absent_reason",
    ]


def test_question_set_mismatch_names_counts():
    a = side(make_run(1), {"q1": 1, "q2": 1, "q3": 1})
    b = side(make_run(2, "B", "fp-b"), {"q1": 1, "q4": 1})
    with pytest.raises(QuestionSetMismatch) as raised:
        build(a, b)
    assert (raised.value.only_a, raised.value.only_b) == (2, 1)
    assert isinstance(raised.value, ScoreDataError)


def test_malformed_row_raises_score_data_error_naming_the_run():
    a = side(make_run(1), FIRSTS_A)
    broken = replace(a, rows=[ScoreRow("q1", "{not json"), *a.rows[1:]])
    with pytest.raises(ScoreDataError, match="run 1 question q1"):
        build(broken, side(make_run(2, "B", "fp-b"), FIRSTS_B))
