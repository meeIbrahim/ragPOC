"""ranx parity (epic 3 #6, E4): Recall@k and MRR equal ranx on fixtures where each evidence passage
sits in exactly one chunk. Spec tests P1, P2; plan PD6, PD7."""

import warnings

import pytest
from score_fakes import (
    TAU,
    answerable,
    ctx,
    filler,
    make_store,
    run_with_records,
    words,
)

from analytics.score import KS, Scorer, scorer_version, summarize

with warnings.catch_warnings():
    # ranx 0.3.21's data_structures/report.py has an invalid escape ("\c"). Python warns while
    # compiling it, and under -W error that is a SyntaxError on every import until a .pyc exists.
    # Scoped to this import only; a pyproject filter cannot help because the command line wins.
    warnings.simplefilter("ignore", SyntaxWarning)
    from ranx import Qrels, Run, evaluate

# numba warns about an internal uint64 -> int64 cast inside ranx's metrics; not our code.
pytestmark = pytest.mark.filterwarnings("ignore:unsafe cast from uint64 to int64")


def build(cases: dict[str, tuple[int, int | None]]):
    """cases: question id -> (number of chunks, rank of the evidence chunk or None)."""
    items, records, qrels, ranx_run = [], {}, {}, {}
    for qid, (count, rank) in cases.items():
        evidence = words(f"e{qid}")
        chunks = [
            evidence if i == rank else filler(f"{qid}x{i}") for i in range(1, count + 1)
        ]
        items.append(answerable(qid, evidence))
        records[qid] = ctx(*chunks)
        qrels[qid] = {f"{qid}-r{rank}" if rank is not None else f"{qid}-missing": 1}
        ranx_run[qid] = {f"{qid}-r{i}": 1.0 - i / 100 for i in range(1, count + 1)}
    return items, records, Qrels(qrels), Run(ranx_run)


def check(tmp_path, cases):
    items, records, qrels, ranx_run = build(cases)
    store = make_store(tmp_path)
    run = run_with_records(store, items, records)
    Scorer(store, TAU).score(run, items)
    ours = summarize(
        run, store.scores(run.id, scorer_version(TAU)), store.records(run.id)
    )
    metrics = [f"{name}@{k}" for k in KS for name in ("hit_rate", "recall")] + [
        "mrr@10"
    ]
    reference = evaluate(qrels, ranx_run, metrics)
    assert ours.scored == len(cases)
    for k in KS:
        assert ours.recall[k] == pytest.approx(
            float(reference[f"hit_rate@{k}"]), abs=1e-12
        )
        assert ours.recall[k] == pytest.approx(
            float(reference[f"recall@{k}"]), abs=1e-12
        )
    assert ours.mrr == pytest.approx(float(reference["mrr@10"]), abs=1e-12)
    return ours


def test_p1_ten_hits_first_hit_at_1_2_3_5_10_and_none(tmp_path):
    ours = check(
        tmp_path,
        {
            "q1": (10, 1),
            "q2": (10, 2),
            "q3": (10, 3),
            "q4": (10, 5),
            "q5": (10, 10),
            "q6": (10, None),
        },
    )
    # guard against a vacuous pass: the fixture must spread over every k
    assert ours.recall == pytest.approx({1: 1 / 6, 3: 3 / 6, 5: 4 / 6, 10: 5 / 6})


def test_p2_fewer_hits_than_k(tmp_path):
    ours = check(
        tmp_path,
        {
            "q1": (4, 4),
            "q2": (2, None),
            "q3": (1, 1),
            "q4": (6, 6),
            "q5": (0, None),
            "q6": (10, 7),
        },
    )
    assert ours.recall == pytest.approx({1: 1 / 6, 3: 1 / 6, 5: 2 / 6, 10: 4 / 6})
