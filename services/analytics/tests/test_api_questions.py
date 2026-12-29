"""epic 3 #8 over HTTP: GET /runs/{id}/questions (spec P1-P5, A9)."""

import logging

from api_fakes import client_for, drive, make_deps
from executor_fakes import make_env, write_golden
from store.store_helpers import raw

from analytics.score import Scorer
from analytics.store import RunStatus


def questions(env, run_id):
    with client_for(make_deps(env)) as client:
        return client.get(f"/runs/{run_id}/questions")


def test_p1_complete_run_in_golden_order_with_contexts_and_scores(tmp_path):
    env = make_env(tmp_path, n_items=3)
    # golden order deliberately differs from id order, so a missing sort fails the test
    env.golden = write_golden(env.paths.golden, ["q-003", "q-001", "q-002"])
    run = drive(env, RunStatus.COLLECTING)
    # replace one record's contexts with real stored hits
    conn = raw(env.store)
    conn.execute(
        "UPDATE record SET contexts_json = ? WHERE run_id = ? AND question_id = ?",
        (
            '[{"rank":1,"text":"chunk","doc_hash":"ab","score":0.71}]',
            run.id,
            env.ids[0],
        ),
    )
    conn.close()
    env.store.transition(run.id, RunStatus.COLLECTING, RunStatus.SCORING)
    Scorer(env.store, env.config.matcher.tau).score(
        env.store.get_run(run.id), env.golden.items
    )
    env.store.transition(run.id, RunStatus.SCORING, RunStatus.COMPLETE)
    body = questions(env, run.id).json()
    assert (body["run_id"], body["metrics_status"], body["golden_available"]) == (
        run.id,
        "current",
        True,
    )
    assert [q["id"] for q in body["questions"]] == ["q-003", "q-001", "q-002"]
    first = next(q for q in body["questions"] if q["id"] == env.ids[0])
    assert first["question"] == "question q-001?"
    assert first["type"] == "single_fact"
    assert first["contexts"] == [
        {"rank": 1, "text": "chunk", "doc_hash": "ab", "score": 0.71}
    ]
    assert set(first["scores"]["hit"]) == {"1", "3", "5", "10"}
    assert set(first["scores"]["coverage"]) == {"1", "3", "5", "10"}
    assert {"first_hit_rank", "rr"} <= set(first["scores"])


def test_p2_errored_and_unanswerable_entries(tmp_path):
    env = make_env(tmp_path, n_items=3, unanswerable=["q-003"])
    run = drive(env, RunStatus.INCOMPLETE, errors=["q-002"])
    entries = {q["id"]: q for q in questions(env, run.id).json()["questions"]}
    errored = entries["q-002"]
    assert errored["contexts"] is None and errored["scores"] is None
    assert errored["error"].startswith("recipe A error: INVALID_ARGUMENT")
    unanswerable = entries["q-003"]
    assert unanswerable["contexts"] == [] and unanswerable["scores"] is None
    assert entries["q-001"]["scores"] is not None


def test_p3_golden_set_changed_gives_id_order_without_question_text(tmp_path):
    env = make_env(tmp_path, n_items=3)
    run = drive(env, RunStatus.COMPLETE)
    write_golden(env.paths.golden, ["q-003", "q-001", "q-002"], tag=" v2")
    body = questions(env, run.id).json()
    assert body["golden_available"] is False
    assert [q["id"] for q in body["questions"]] == ["q-001", "q-002", "q-003"]
    assert all(q["question"] is None and q["type"] is None for q in body["questions"])


def test_p4_stale_metrics_give_no_per_question_scores(tmp_path):
    env = make_env(tmp_path)
    run = drive(env, RunStatus.INCOMPLETE, errors=[env.ids[0]], score=False)
    conn = raw(env.store)
    conn.execute(
        "INSERT INTO score (run_id, scorer_version, question_id, metrics_json, created_at) VALUES (?, ?, ?, ?, ?)",
        (run.id, "s1-m1-tau0.7", env.ids[1], "{}", "2026-12-29T00:00:00.000000Z"),
    )
    conn.close()
    body = questions(env, run.id).json()
    assert body["metrics_status"] == "stale"
    assert body["questions"] and all(q["scores"] is None for q in body["questions"])


def test_p5_queued_run_is_empty_and_unknown_run_is_404(tmp_path):
    env = make_env(tmp_path)
    drive(env, RunStatus.COLLECTING, "C")
    queued = env.enqueue("A")
    response = questions(env, queued.id)
    assert response.status_code == 200
    assert response.json()["questions"] == []
    assert questions(env, 999).status_code == 404


def test_malformed_stored_contexts_are_500_and_logged(tmp_path, caplog):
    env = make_env(tmp_path)
    run = drive(env, RunStatus.COMPLETE)
    conn = raw(env.store)
    conn.execute(
        "UPDATE record SET contexts_json = 'not json' WHERE run_id = ?", (run.id,)
    )
    conn.close()
    with caplog.at_level(logging.ERROR, logger="analytics.api.app"):
        response = questions(env, run.id)
    assert response.status_code == 500
    assert response.json()["detail"].startswith(
        f"stored records unreadable for run {run.id}: "
    )
    assert any(
        r.levelno == logging.ERROR and f"run {run.id}" in r.getMessage()
        for r in caplog.records
    )
