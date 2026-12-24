"""Scorer.score (epic 3 #6): spec tests S, W, G and V1."""

import json
import logging
import sqlite3

import pytest
from score_fakes import (
    TAU,
    answerable,
    ctx,
    ctx_ranked,
    filler,
    make_store,
    run_with_records,
    unanswerable,
    words,
)
from store.store_helpers import identity

from analytics.matcher import best_coverage_at_k, prepare_chunk, prepare_passage
from analytics.readiness import Abandoned
from analytics.recipe_client import RecipeCallError, RecipeUnreachable
from analytics.score import KS, ScoreDataError, Scored, Scorer, scorer_version
from analytics.store import RunStatus, ScoreRow, Store

VERSION = scorer_version(TAU)
EV_A = words("a")
EV_B = words("b")


@pytest.fixture
def store(tmp_path):
    return make_store(tmp_path)


def score_one(store, item, contexts, k=10):
    run = run_with_records(store, [item], {item.id: contexts}, k=k)
    outcome = Scorer(store, TAU).score(run, [item])
    assert outcome == Scored(scored=1, errored=0, excluded=0)
    [row] = store.scores(run.id, VERSION)
    return json.loads(row.metrics_json)


# --- per-question scoring --------------------------------------------------------------------


def test_s1_evidence_at_rank_3(store):
    chunks = [
        filler("1"),
        filler("2"),
        f"before {EV_A} after",
        filler("4"),
        filler("5"),
    ]
    m = score_one(store, answerable("q1", EV_A), ctx(*chunks))
    assert m["hit"] == {"1": 0, "3": 1, "5": 1, "10": 1}
    assert m["first_hit_rank"] == 3
    assert m["rr"] == 1 / 3
    passage, prepared = [prepare_passage(EV_A)], [prepare_chunk(c) for c in chunks]
    assert m["coverage"] == {
        str(k): best_coverage_at_k(passage, prepared, k) for k in KS
    }
    assert m["coverage"]["1"] == 0.0 and m["coverage"]["3"] == 1.0


def test_s2_any_one_evidence_passage_counts(store):
    m = score_one(store, answerable("q1", EV_A, EV_B), ctx(f"x {EV_B} y", filler("2")))
    assert m["hit"] == {"1": 1, "3": 1, "5": 1, "10": 1}
    assert m["first_hit_rank"] == 1
    assert m["rr"] == 1.0


def test_s3_split_evidence_counts_through_the_union(store):
    tokens = EV_A.split()
    first, second = " ".join(tokens[:6]), " ".join(tokens[6:])
    chunks = [filler("1"), first, filler("3"), second, filler("5")]
    m = score_one(store, answerable("q1", EV_A), ctx(*chunks))
    assert m["hit"] == {"1": 0, "3": 0, "5": 1, "10": 1}
    assert m["coverage"]["3"] == 0.5
    assert m["first_hit_rank"] == 4


def test_s4_zero_hits(store):
    m = score_one(store, answerable("q1", EV_A), "[]")
    assert m == {
        "coverage": {"1": 0.0, "3": 0.0, "5": 0.0, "10": 0.0},
        "first_hit_rank": None,
        "hit": {"1": 0, "3": 0, "5": 0, "10": 0},
        "rr": 0,
    }


def test_s5_fewer_hits_than_k(store):
    chunks = [filler("1"), filler("2"), filler("3"), f"{EV_A}"]
    m = score_one(store, answerable("q1", EV_A), ctx(*chunks))
    assert m["hit"] == {"1": 0, "3": 0, "5": 1, "10": 1}
    assert m["coverage"]["5"] == m["coverage"]["10"] == 1.0
    assert m["first_hit_rank"] == 4


def test_s6_chunks_are_sorted_by_rank(store):
    contexts = ctx_ranked([(3, filler("3")), (1, EV_A), (2, filler("2"))])
    m = score_one(store, answerable("q1", EV_A), contexts)
    assert m["first_hit_rank"] == 1


def test_s7_errored_and_unanswerable_get_no_row(store):
    items = [answerable("q1", EV_A), answerable("q2", EV_B), unanswerable("q3")]
    error = RecipeCallError("A", "INVALID_ARGUMENT", "bad")
    run = run_with_records(
        store, items, {"q1": ctx(EV_A), "q2": error, "q3": ctx(filler("x"))}
    )
    assert Scorer(store, TAU).score(run, items) == Scored(
        scored=1, errored=1, excluded=1
    )
    assert [row.question_id for row in store.scores(run.id, VERSION)] == ["q1"]


def test_s8_rows_are_compact_sorted_and_reproducible(tmp_path):
    items = [answerable("q1", EV_A), answerable("q2", EV_B)]
    records = {"q1": ctx(filler("1"), EV_A), "q2": ctx(filler("2"))}
    rows = []
    for name in ("one.db", "two.db"):
        store = make_store(tmp_path, name)
        run = run_with_records(store, items, records)
        Scorer(store, TAU).score(run, items)
        rows.append([row.metrics_json for row in store.scores(run.id, VERSION)])
    assert rows[0] == rows[1]
    for text in rows[0]:
        assert text == json.dumps(
            json.loads(text), sort_keys=True, separators=(",", ":")
        )


def test_s9_ks_stop_at_run_k(store):
    m = score_one(store, answerable("q1", EV_A), ctx(filler("1"), EV_A), k=5)
    assert set(m["hit"]) == set(m["coverage"]) == {"1", "3", "5"}


# --- writes and outcomes ---------------------------------------------------------------------


def test_w1_scoring_twice_is_harmless(store):
    items = [answerable("q1", EV_A), answerable("q2", EV_B)]
    run = run_with_records(store, items, {"q1": ctx(EV_A), "q2": ctx(filler("2"))})
    scorer = Scorer(store, TAU)
    scorer.score(run, items)
    first = store.scores(run.id, VERSION)
    assert scorer.score(run, items) == Scored(scored=2, errored=0, excluded=0)
    assert store.scores(run.id, VERSION) == first


def test_w2_other_scorer_versions_are_left_alone(store):
    item = answerable("q1", EV_A)
    run = run_with_records(store, [item], {"q1": ctx(EV_A)})
    assert store.upsert_scores(run.id, "s0-m1-tau0.8", [ScoreRow("q1", '{"old":1}')])
    Scorer(store, TAU).score(run, [item])
    assert store.scores(run.id, "s0-m1-tau0.8") == [ScoreRow("q1", '{"old":1}')]
    assert len(store.scores(run.id, VERSION)) == 1


def test_w3_run_moved_by_another_writer_is_abandoned(store):
    item = answerable("q1", EV_A)
    run = run_with_records(store, [item], {"q1": ctx(EV_A)})
    assert store.transition(
        run.id, RunStatus.SCORING, RunStatus.INCOMPLETE, failure_reason="other writer"
    )
    assert Scorer(store, TAU).score(run, [item]) == Abandoned()
    assert store.scores(run.id, VERSION) == []


class FailingStore(Store):
    """Turns the second row into a NOT NULL violation, so SQLite inserts the first row and then
    fails inside executemany: only the store's transaction can remove the first row again."""

    def upsert_scores(self, run_id, scorer_version, rows):
        rows = list(rows)
        broken = [rows[0], ScoreRow(rows[1].question_id, None), *rows[2:]]
        return super().upsert_scores(run_id, scorer_version, broken)


def test_w4_all_rows_or_none(tmp_path):
    store = FailingStore(tmp_path / "analytics.db")
    store.migrate()
    items = [answerable("q1", EV_A), answerable("q2", EV_B)]
    run = run_with_records(store, items, {"q1": ctx(EV_A), "q2": ctx(EV_B)})
    with pytest.raises(sqlite3.IntegrityError, match="NOT NULL"):
        Scorer(store, TAU).score(run, items)
    assert store.scores(run.id, VERSION) == []


def test_w5_every_answerable_record_errored(store):
    items = [answerable("q1", EV_A), answerable("q2", EV_B), unanswerable("q3")]
    down = RecipeUnreachable("A", "UNAVAILABLE", "down")
    run = run_with_records(store, items, {"q1": down, "q2": down, "q3": down})
    assert Scorer(store, TAU).score(run, items) == Scored(
        scored=0, errored=3, excluded=0
    )
    assert store.scores(run.id, VERSION) == []


# --- input guards ----------------------------------------------------------------------------


def test_g1_run_must_be_scoring_or_complete(store):
    item = answerable("q1", EV_A)
    run_id = store.enqueue(identity()).run.id
    store.promote_oldest()
    store.transition(run_id, RunStatus.PREPARING, RunStatus.COLLECTING)
    with pytest.raises(ValueError, match="COLLECTING"):
        Scorer(store, TAU).score(store.get_run(run_id), [item])


def test_g1_complete_run_is_accepted(store):
    item = answerable("q1", EV_A)
    run = run_with_records(store, [item], {"q1": ctx(EV_A)}, status=RunStatus.COMPLETE)
    assert Scorer(store, TAU).score(run, [item]) == Scored(
        scored=1, errored=0, excluded=0
    )


def test_g2_empty_duplicate_or_mismatched_items(store):
    items = [answerable("q1", EV_A)]
    run = run_with_records(store, items, {"q1": ctx(EV_A)})
    scorer = Scorer(store, TAU)
    with pytest.raises(ValueError, match="empty"):
        scorer.score(run, [])
    with pytest.raises(ValueError, match="duplicate"):
        scorer.score(run, items + items)
    with pytest.raises(ValueError, match="golden version"):
        scorer.score(run, [answerable("q1", EV_B)])


def test_g3_needs_an_answerable_item(store):
    items = [unanswerable("q1")]
    run = run_with_records(store, items, {"q1": ctx(filler("1"))})
    with pytest.raises(ValueError, match="answerable"):
        Scorer(store, TAU).score(run, items)


def test_g4_answerable_item_without_a_record(store):
    items = [answerable("q1", EV_A), answerable("q2", EV_B)]
    run = run_with_records(store, items, {"q1": ctx(EV_A)})
    with pytest.raises(ValueError, match="q2"):
        Scorer(store, TAU).score(run, items)


@pytest.mark.parametrize(
    "contexts",
    [
        "not json",
        ctx_ranked([(1, EV_A), (3, filler("3"))]),
        '{"rank": 1}',
        '[{"rank": 1}]',
        '[{"rank": "1", "text": "a b c"}]',
        '[{"rank": true, "text": "a b c"}]',
    ],
)
def test_g5_corrupt_contexts(store, contexts):
    item = answerable("q1", EV_A)
    run = run_with_records(store, [item], {"q1": contexts})
    with pytest.raises(ScoreDataError, match=rf"run {run.id}.*q1"):
        Scorer(store, TAU).score(run, [item])
    assert store.scores(run.id, VERSION) == []


def test_g6_records_of_other_questions_are_ignored(store):
    item = answerable("q1", EV_A)
    run = run_with_records(store, [item], {"q1": ctx(EV_A), "zz": "not json"})
    assert Scorer(store, TAU).score(run, [item]) == Scored(
        scored=1, errored=0, excluded=0
    )
    assert [row.question_id for row in store.scores(run.id, VERSION)] == ["q1"]


# --- version ---------------------------------------------------------------------------------


def test_v1_scorer_version_names_every_input():
    assert scorer_version(0.8) == "s1-m1-tau0.8"
    assert scorer_version(0.75) == "s1-m1-tau0.75"
    assert scorer_version(1.0) == "s1-m1-tau1.0"


# --- logging (A12) ---------------------------------------------------------------------------


def test_logs_one_info_line_and_no_question_or_evidence_text(store, caplog):
    items = [answerable("q1", EV_A), unanswerable("q2")]
    run = run_with_records(store, items, {"q1": ctx(EV_A), "q2": ctx(filler("2"))})
    with caplog.at_level(logging.DEBUG, logger="analytics.score"):
        Scorer(store, TAU).score(run, items)
    lines = [r.getMessage() for r in caplog.records if r.name == "analytics.score"]
    info = [
        r.getMessage()
        for r in caplog.records
        if r.name == "analytics.score" and r.levelno == logging.INFO
    ]
    assert len(info) == 1
    assert f"run {run.id}" in info[0] and VERSION in info[0] and "scored 1" in info[0]
    assert lines
    for line in lines:
        assert "secret question" not in line and "a0 a1 a2" not in line
