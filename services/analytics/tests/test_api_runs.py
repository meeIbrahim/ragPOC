"""epic 3 #8 over HTTP: GET /runs, GET /runs/{id} (spec G1-G5, M1-M5; D1, D3)."""

import logging
import re
from dataclasses import replace

import pytest
from api_fakes import client_for, drive, make_deps
from executor_fakes import make_env, write_records
from store.store_helpers import raw

from analytics.api.views import metrics_view
from analytics.score import Scorer, scorer_version, summarize
from analytics.store import RunStatus

TS = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z$")


def get(env, path):
    with client_for(make_deps(env)) as client:
        return client.get(path)


# --- G: run reads ---


def test_g1_a_queued_run(tmp_path):
    env = make_env(tmp_path)
    drive(env, RunStatus.COLLECTING, "C")
    queued = env.enqueue("A")
    body = get(env, f"/runs/{queued.id}").json()
    assert body["status"] == "QUEUED"
    assert body["fingerprint"] is None
    assert body["queue_position"] == 1
    assert (body["metrics_status"], body["metrics"]) == ("none", None)
    assert body["scorer_version"] == scorer_version(env.config.matcher.tau)


def test_g2_progress_and_timestamps(tmp_path):
    env = make_env(tmp_path)
    run = drive(env, RunStatus.PREPARING)
    assert env.store.set_progress(run.id, 3, 4)
    body = get(env, f"/runs/{run.id}").json()
    assert body["progress"] == {"indexed": 3, "total": 4}
    assert TS.match(body["created_at"]) and TS.match(body["preparing_started_at"])


def test_g3_failure_reason_is_sanitised(tmp_path):
    # epic 4 #2 D2 replaces epic 3 #8 D1: the run's port (50051) marks its own address.
    env = make_env(tmp_path)
    run = drive(env, RunStatus.PREPARING)
    reason = "recipe unreachable: A (UNAVAILABLE): failed to connect to all addresses; last error: rag-server:50051"
    assert env.store.transition(
        run.id, RunStatus.PREPARING, RunStatus.FAILED, failure_reason=reason
    )
    assert get(env, f"/runs/{run.id}").json()["failure_reason"] == (
        "recipe unreachable: A (UNAVAILABLE): failed to connect to all addresses; last error: A"
    )


def test_g4_run_list_is_newest_first_filterable_and_carries_no_metrics(tmp_path):
    env = make_env(tmp_path)
    first = drive(env, RunStatus.COMPLETE, "A")
    second = drive(env, RunStatus.FAILED, "C")
    with client_for(make_deps(env)) as client:
        everything = client.get("/runs").json()["runs"]
        only_a = client.get("/runs", params={"recipe": "A"}).json()["runs"]
        none = client.get("/runs", params={"recipe": "nope"})
    assert [r["id"] for r in everything] == [second.id, first.id]
    assert [r["id"] for r in only_a] == [first.id]
    assert (none.status_code, none.json()) == (200, {"runs": []})
    assert all("metrics" not in r and "metrics_status" not in r for r in everything)


@pytest.mark.parametrize(
    "path, status",
    [
        ("/runs/5", 404),
        ("/runs/0", 404),
        ("/runs/-1", 404),
        ("/runs/abc", 422),
        # above SQLite's signed 64-bit INTEGER: must not reach the store (OverflowError)
        ("/runs/99999999999999999999", 404),
        ("/runs/9223372036854775808", 404),
        ("/runs/99999999999999999999/questions", 404),
    ],
)
def test_g5_unknown_and_invalid_ids(tmp_path, path, status):
    response = get(make_env(tmp_path), path)
    assert response.status_code == status
    if status == 404:
        assert response.json()["detail"].startswith("run ")


# --- M: metrics (D3, A10) ---


def test_m1_complete_run_metrics_equal_summarize(tmp_path):
    env = make_env(tmp_path, n_items=4, unanswerable=["q-004"])
    run = drive(env, RunStatus.COMPLETE)
    body = get(env, f"/runs/{run.id}").json()
    version = scorer_version(env.config.matcher.tau)
    expected = metrics_view(
        summarize(run, env.store.scores(run.id, version), env.store.records(run.id))
    )
    assert body["metrics_status"] == "current"
    assert body["metrics"] == expected
    assert set(body["metrics"]) == {
        "scored",
        "errored",
        "timeouts",
        "excluded",
        "recall_at",
        "mrr",
        "mean_coverage_at",
        "latency_p50_ms",
        "latency_p95_ms",
        "time_to_index_s",
    }
    assert body["metrics"]["scored"] == 3
    assert body["metrics"]["excluded"] == 1


def test_m2_incomplete_run_with_rows_only_under_an_older_version_is_stale(tmp_path):
    env = make_env(tmp_path)
    run = drive(env, RunStatus.INCOMPLETE, errors=[env.ids[0]], score=False)
    conn = raw(env.store)  # upsert_scores is fenced to SCORING
    conn.execute(
        "INSERT INTO score (run_id, scorer_version, question_id, metrics_json, created_at) VALUES (?, ?, ?, ?, ?)",
        (run.id, "s1-m1-tau0.7", env.ids[1], "{}", "2026-12-29T00:00:00.000000Z"),
    )
    conn.close()
    body = get(env, f"/runs/{run.id}").json()
    assert (body["metrics_status"], body["metrics"]) == ("stale", None)


def test_m3_complete_without_rows_and_scoring_with_rows_have_none(tmp_path):
    env = make_env(tmp_path)
    unscored = drive(env, RunStatus.COMPLETE, score=False)
    assert get(env, f"/runs/{unscored.id}").json()["metrics_status"] == "none"
    env2 = make_env(tmp_path / "two")
    scoring = drive(env2, RunStatus.SCORING)
    assert get(env2, f"/runs/{scoring.id}").json()["metrics_status"] == "none"


def test_m5_malformed_metrics_json_is_500_naming_the_run(tmp_path, caplog):
    env = make_env(tmp_path)
    run = drive(env, RunStatus.COMPLETE)
    conn = raw(env.store)
    conn.execute(
        "UPDATE score SET metrics_json = 'not json' WHERE run_id = ?", (run.id,)
    )
    conn.close()
    with caplog.at_level(logging.ERROR, logger="analytics.api.app"):
        response = get(env, f"/runs/{run.id}")
    assert response.status_code == 500
    assert response.json()["detail"].startswith(
        f"stored scores unreadable for run {run.id}: "
    )
    assert any(
        r.levelno == logging.ERROR and f"run {run.id}" in r.getMessage()
        for r in caplog.records
    )


# --- epic 4 #2 (eval-ui-api spec H1-H4): history headline metrics ---


def runs(env):
    with client_for(make_deps(env)) as client:
        response = client.get("/runs")
    return response


def test_h1_complete_run_with_current_scores_has_headline_metrics(tmp_path):
    env = make_env(tmp_path)
    run = drive(env, RunStatus.COMPLETE)
    with client_for(make_deps(env)) as client:
        item = client.get("/runs").json()["runs"][0]
        metrics = client.get(f"/runs/{run.id}").json()["metrics"]
    assert item["headline_metrics"] == {
        "recall_at": {"5": metrics["recall_at"]["5"]},
        "mrr": metrics["mrr"],
    }


@pytest.mark.parametrize(
    "status", [RunStatus.QUEUED, RunStatus.PREPARING, RunStatus.FAILED, RunStatus.INCOMPLETE]
)
def test_h2_runs_that_are_not_complete_have_no_headline(tmp_path, status):
    env = make_env(tmp_path)
    drive(env, status, errors=[env.ids[0]] if status is RunStatus.INCOMPLETE else ())
    assert runs(env).json()["runs"][0]["headline_metrics"] is None


def test_h2_complete_run_with_stale_or_no_scores_has_no_headline(tmp_path):
    env = make_env(tmp_path)
    unscored = drive(env, RunStatus.COMPLETE, score=False)
    stale = drive(env, RunStatus.COMPLETE, score=False)
    conn = raw(env.store)  # upsert_scores is fenced to SCORING
    conn.execute(
        "INSERT INTO score (run_id, scorer_version, question_id, metrics_json, created_at) VALUES (?, ?, ?, ?, ?)",
        (stale.id, "s1-m1-tau0.7", env.ids[0], "{}", "2026-12-29T00:00:00.000000Z"),
    )
    conn.close()
    items = {r["id"]: r for r in runs(env).json()["runs"]}
    assert items[unscored.id]["headline_metrics"] is None
    assert items[stale.id]["headline_metrics"] is None


def test_h3_run_with_k_below_5_has_empty_recall_and_an_mrr(tmp_path):
    env = make_env(tmp_path)
    env.config = replace(env.config, run=replace(env.config.run, k=3))
    run = env.enqueue("A", k=3)
    assert env.store.promote_oldest() is not None
    assert env.store.transition(run.id, RunStatus.PREPARING, RunStatus.COLLECTING)
    write_records(env.store, env.store.get_run(run.id), env.ids, ())
    assert env.store.transition(run.id, RunStatus.COLLECTING, RunStatus.SCORING)
    Scorer(env.store, env.config.matcher.tau).score(env.store.get_run(run.id), env.golden.items)
    assert env.store.transition(run.id, RunStatus.SCORING, RunStatus.COMPLETE)
    headline = runs(env).json()["runs"][0]["headline_metrics"]
    assert headline["recall_at"] == {}
    assert isinstance(headline["mrr"], float)


def test_h4_unreadable_stored_scores_fail_the_whole_list(tmp_path):
    env = make_env(tmp_path)
    drive(env, RunStatus.COMPLETE)
    bad = drive(env, RunStatus.COMPLETE)
    conn = raw(env.store)
    conn.execute("UPDATE score SET metrics_json = '{bad' WHERE run_id = ?", (bad.id,))
    conn.close()
    response = runs(env)
    assert response.status_code == 500
    assert response.json()["detail"].startswith(f"stored scores unreadable for run {bad.id}:")
