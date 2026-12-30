"""GET /runs/{id}/questions over HTTP: epic 3 #8 (spec P1-P5, A9) and epic 4 #2 (eval-ui-api
spec Q1-Q5: titles, matched spans, excluded)."""

import json
import logging

from api_fakes import client_for, drive, make_deps
from executor_fakes import make_env, manifest_documents, write_golden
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
        # epic 4 #2: "ab" is not in the manifest, and "chunk" shares no 3-gram with the evidence
        {"rank": 1, "text": "chunk", "doc_hash": "ab", "score": 0.71, "title": None, "matched_spans": []}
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


# --- epic 4 #2 (eval-ui-api spec Q1-Q5) ---

# golden_helpers.item's evidence text for every answerable item
EVIDENCE = "containers are terminated"
DOC0 = manifest_documents(2)[0]
MATCHING = "When the Pod is deleted, its containers are terminated after a grace period."
OTHER = "Nothing in this chunk is shared with the evidence."


def contexts_json(*contexts: tuple[str, str]) -> str:
    return json.dumps(
        [
            {"rank": rank, "text": text, "doc_hash": doc_hash, "score": 0.5}
            for rank, (text, doc_hash) in enumerate(contexts, start=1)
        ]
    )


def run_with_contexts(env, contexts: dict[str, str], status=RunStatus.COMPLETE, errors=()):
    """A run with the given records' contexts replaced, scored, then taken to `status`."""
    run = drive(env, RunStatus.COLLECTING, errors=errors)
    conn = raw(env.store)
    for question_id, stored in contexts.items():
        conn.execute(
            "UPDATE record SET contexts_json = ? WHERE run_id = ? AND question_id = ?",
            (stored, run.id, question_id),
        )
    conn.close()
    assert env.store.transition(run.id, RunStatus.COLLECTING, RunStatus.SCORING)
    Scorer(env.store, env.config.matcher.tau).score(env.store.get_run(run.id), env.golden.items)
    assert env.store.transition(
        run.id, RunStatus.SCORING, status, failure_reason=None if status is RunStatus.COMPLETE else "x"
    )
    return run


def entries(env, run_id):
    response = questions(env, run_id)
    assert response.status_code == 200
    return {q["id"]: q for q in response.json()["questions"]}


def test_q1_contexts_carry_titles_and_matched_spans(tmp_path):
    env = make_env(tmp_path)
    run = run_with_contexts(
        env, {env.ids[0]: contexts_json((MATCHING, DOC0.doc_hash), (OTHER, "ff" * 32))}
    )
    first, second = entries(env, run.id)[env.ids[0]]["contexts"]
    start = MATCHING.index(EVIDENCE)
    assert (first["title"], first["matched_spans"]) == (DOC0.title, [[start, start + len(EVIDENCE)]])
    assert (second["title"], second["matched_spans"]) == (None, [])
    assert {"rank", "text", "doc_hash", "score"} <= set(first)


def test_q2_golden_set_changed_gives_null_spans_but_keeps_titles(tmp_path):
    env = make_env(tmp_path)
    run = run_with_contexts(env, {env.ids[0]: contexts_json((MATCHING, DOC0.doc_hash))})
    write_golden(env.paths.golden, env.ids, tag=" v2")
    body = questions(env, run.id).json()
    assert body["golden_available"] is False
    (context,) = next(q for q in body["questions"] if q["id"] == env.ids[0])["contexts"]
    assert (context["title"], context["matched_spans"]) == (DOC0.title, None)


def test_q3_unreadable_manifest_gives_null_titles(tmp_path):
    env = make_env(tmp_path)
    run = run_with_contexts(env, {env.ids[0]: contexts_json((MATCHING, DOC0.doc_hash))})
    env.paths.manifest.write_text("{not json", encoding="utf-8")
    (context,) = entries(env, run.id)[env.ids[0]]["contexts"]
    assert context["title"] is None
    assert context["matched_spans"]  # spans need only the golden set


def test_q4_excluded_when_scores_are_current(tmp_path):
    env = make_env(tmp_path, n_items=3, unanswerable=["q-003"])
    run = run_with_contexts(env, {}, status=RunStatus.INCOMPLETE, errors=["q-002"])
    got = entries(env, run.id)
    assert (got["q-001"]["excluded"], got["q-002"]["excluded"], got["q-003"]["excluded"]) == (
        False,  # scored
        False,  # errored
        True,  # unanswerable: no error and no score row
    )


def test_q4_excluded_is_null_when_scores_are_not_current(tmp_path):
    env = make_env(tmp_path, n_items=3, unanswerable=["q-003"])
    stale = drive(env, RunStatus.INCOMPLETE, errors=["q-002"], score=False)
    conn = raw(env.store)
    conn.execute(
        "INSERT INTO score (run_id, scorer_version, question_id, metrics_json, created_at) VALUES (?, ?, ?, ?, ?)",
        (stale.id, "s1-m1-tau0.7", "q-001", "{}", "2026-12-29T00:00:00.000000Z"),
    )
    conn.close()
    assert {q["excluded"] for q in entries(env, stale.id).values()} == {None}
    unscored = drive(env, RunStatus.COMPLETE, score=False)
    assert {q["excluded"] for q in entries(env, unscored.id).values()} == {None}


def test_q4_excluded_needs_no_golden_set(tmp_path):
    env = make_env(tmp_path, n_items=3, unanswerable=["q-003"])
    run = run_with_contexts(env, {})
    env.paths.golden.write_text("{broken\n", encoding="utf-8")
    assert entries(env, run.id)["q-003"]["excluded"] is True


def test_q5_unanswerable_item_has_null_spans_on_every_context(tmp_path):
    env = make_env(tmp_path, n_items=3, unanswerable=["q-003"])
    run = run_with_contexts(
        env, {"q-003": contexts_json((MATCHING, DOC0.doc_hash), (OTHER, DOC0.doc_hash))}
    )
    contexts = entries(env, run.id)["q-003"]["contexts"]
    assert [c["matched_spans"] for c in contexts] == [None, None]
    assert [c["title"] for c in contexts] == [DOC0.title, DOC0.title]


def test_context_without_string_text_gets_null_spans(tmp_path):
    env = make_env(tmp_path)
    stored = json.dumps([{"rank": 1, "text": None, "doc_hash": DOC0.doc_hash, "score": 0.5}])
    run = drive(env, RunStatus.COLLECTING)
    conn = raw(env.store)
    conn.execute(
        "UPDATE record SET contexts_json = ? WHERE run_id = ? AND question_id = ?",
        (stored, run.id, env.ids[0]),
    )
    conn.close()
    (context,) = entries(env, run.id)[env.ids[0]]["contexts"]
    assert context["matched_spans"] is None


def test_per_question_error_is_sanitised_with_the_runs_endpoint(tmp_path):
    # owner decision 2026-12-30, review round 1: make_env's runs store localhost:50051
    env = make_env(tmp_path)
    run = drive(env, RunStatus.INCOMPLETE, errors=[env.ids[0]])
    conn = raw(env.store)
    conn.execute(
        "UPDATE record SET error = ? WHERE run_id = ? AND question_id = ?",
        ("recipe A error: UNAVAILABLE: ipv4:10.0.0.3:50051: refused", run.id, env.ids[0]),
    )
    conn.close()
    assert entries(env, run.id)[env.ids[0]]["error"] == "recipe A error: UNAVAILABLE: A: refused"
