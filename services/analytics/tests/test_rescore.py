"""rescore_complete_runs (epic 3 #6, Decision 8): spec tests R1-R6."""

import logging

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
from store.store_helpers import run_in

from analytics.golden import GoldenSet, golden_version
from analytics.score import RescoreReport, Scorer, rescore_complete_runs, scorer_version
from analytics.store import RunStatus, ScoreRow

ITEMS = (answerable("q1", words("a")), answerable("q2", words("b")))
GOLDEN = GoldenSet(ITEMS, golden_version(ITEMS))
RECORDS = {"q1": ctx(words("a")), "q2": ctx(filler("2"))}
OLD = "s0-m1-tau0.8"


@pytest.fixture
def store(tmp_path):
    return make_store(tmp_path)


def complete_run(store, records=RECORDS, items=ITEMS):
    return run_with_records(store, items, records, status=RunStatus.COMPLETE)


def test_r1_complete_run_on_the_current_golden_set_is_rescored(store):
    run = complete_run(store)
    assert store.upsert_scores(run.id, OLD, [ScoreRow("q1", '{"old":1}')])
    report = rescore_complete_runs(store, GOLDEN, TAU)
    assert report == RescoreReport(rescored=[run.id], skipped=[], failed=[])
    assert [r.question_id for r in store.scores(run.id, scorer_version(TAU))] == [
        "q1",
        "q2",
    ]
    assert store.scores(run.id, OLD) == [ScoreRow("q1", '{"old":1}')]


def test_r2_run_on_another_golden_version_is_skipped_and_logged(store, caplog):
    other = (answerable("q1", words("z")),)
    run = complete_run(store, records={"q1": ctx(words("z"))}, items=other)
    with caplog.at_level(logging.WARNING, logger="analytics.score"):
        report = rescore_complete_runs(store, GOLDEN, TAU)
    assert report == RescoreReport(rescored=[], skipped=[run.id], failed=[])
    assert store.scores(run.id, scorer_version(TAU)) == []
    warned = [
        r.getMessage()
        for r in caplog.records
        if r.levelno == logging.WARNING and r.name == "analytics.score"
    ]
    assert len(warned) == 1 and f"run {run.id}" in warned[0] and "golden" in warned[0]


def test_r3_incomplete_failed_and_current_runs_are_not_touched(store):
    incomplete = run_with_records(store, ITEMS, RECORDS, status=RunStatus.INCOMPLETE)
    failed = run_in(store, RunStatus.FAILED)
    current = complete_run(store)
    Scorer(store, TAU).score(current, ITEMS)
    before = store.scores(current.id, scorer_version(TAU))
    assert rescore_complete_runs(store, GOLDEN, TAU) == RescoreReport(
        rescored=[], skipped=[], failed=[]
    )
    assert store.scores(incomplete.id, scorer_version(TAU)) == []
    assert store.scores(failed, scorer_version(TAU)) == []
    assert store.scores(current.id, scorer_version(TAU)) == before


def test_r4_corrupt_run_fails_alone_and_the_loop_goes_on(store, caplog):
    broken = complete_run(store, records={"q1": "not json", "q2": ctx(filler("2"))})
    good = complete_run(store)
    with caplog.at_level(logging.ERROR, logger="analytics.score"):
        report = rescore_complete_runs(store, GOLDEN, TAU)
    assert report == RescoreReport(rescored=[good.id], skipped=[], failed=[broken.id])
    errors = [
        r
        for r in caplog.records
        if r.levelno == logging.ERROR and r.name == "analytics.score"
    ]
    assert (
        len(errors) == 1
        and f"run {broken.id}" in errors[0].getMessage()
        and errors[0].exc_info
    )


def test_r5_tau_change_rescores_every_eligible_run(store):
    first, second = complete_run(store), complete_run(store)
    assert rescore_complete_runs(store, GOLDEN, TAU).rescored == [first.id, second.id]
    assert rescore_complete_runs(store, GOLDEN, 0.7) == RescoreReport(
        rescored=[first.id, second.id], skipped=[], failed=[]
    )
    assert len(store.scores(first.id, scorer_version(0.7))) == 2
    assert rescore_complete_runs(store, GOLDEN, 0.7) == RescoreReport(
        rescored=[], skipped=[], failed=[]
    )


def test_r6_empty_store(store):
    assert rescore_complete_runs(store, GOLDEN, TAU) == RescoreReport(
        rescored=[], skipped=[], failed=[]
    )


def test_rescore_logs_no_question_or_evidence_text(store, caplog):
    complete_run(store)
    complete_run(
        store, records={"q1": ctx(words("z"))}, items=(answerable("q1", words("z")),)
    )
    with caplog.at_level(logging.DEBUG, logger="analytics.score"):
        rescore_complete_runs(store, GOLDEN, TAU)
    lines = [r.getMessage() for r in caplog.records if r.name == "analytics.score"]
    assert lines
    for line in lines:
        assert "secret question" not in line and "a0 a1 a2" not in line
