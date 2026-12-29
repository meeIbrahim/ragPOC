"""epic 3 #11 over HTTP: GET /compare (spec V1-V11; A5, A6, A8, D2).

Driven runs record "[]" contexts, so every question misses; tests that need a flip rewrite one
score row in SQL (upsert_scores is fenced to SCORING).
"""

from __future__ import annotations

import logging

import pytest
from api_fakes import client_for, drive, make_deps
from executor_fakes import make_env
from store.store_helpers import raw

from analytics.api.views import metrics_view
from analytics.score import metrics_json, run_ks, scorer_version, summarize
from analytics.store import RunStatus

MAX = 2**63 - 1


def get(env, path):
    with client_for(make_deps(env)) as client:
        return client.get(path)


def sql(env, statement, params=()):
    conn = raw(env.store)
    try:
        conn.execute(statement, params)
    finally:
        conn.close()


def counts(env) -> dict[str, int]:
    conn = raw(env.store)
    try:
        return {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("run", "record", "score")
        }
    finally:
        conn.close()


def hit_row(first: int, k: int = 10) -> str:
    ks = run_ks(k)
    return metrics_json(
        {
            "coverage": {str(n): float(first <= n) for n in ks},
            "first_hit_rank": first,
            "hit": {str(n): int(first <= n) for n in ks},
            "rr": 1 / first,
        }
    )


def two_complete(env, recipe_a="A", recipe_b="B"):
    a = drive(env, RunStatus.COMPLETE, recipe_a)
    b = drive(env, RunStatus.COMPLETE, recipe_b)
    return a, b


# --- V1: the body ---


def test_v1_two_comparable_runs_give_the_full_shape(tmp_path):
    env = make_env(tmp_path, n_items=4, unanswerable=["q-004"])
    a, b = two_complete(env)
    # A finds q-002 at rank 4: A only at k = 5 and 10.
    sql(
        env,
        "UPDATE score SET metrics_json = ? WHERE run_id = ? AND question_id = 'q-002'",
        (hit_row(4), a.id),
    )
    response = get(env, f"/compare?a={a.id}&b={b.id}")
    assert response.status_code == 200
    body = response.json()
    version = scorer_version(env.config.matcher.tau)
    assert body["scorer_version"] == version
    assert (body["a"]["id"], body["a"]["recipe"]) == (a.id, "A")
    assert (body["b"]["id"], body["b"]["recipe"]) == (b.id, "B")
    assert body["golden_version"] == a.golden_version
    assert body["corpus_hash"] == a.corpus_hash
    assert body["k"] == 10
    assert body["n_questions"] == 3  # q-004 is unanswerable: no score row
    assert set(body["flips"]) == {"1", "3", "5", "10"}
    assert set(body["metrics"]["recall_at"]) == {"1", "3", "5", "10"}
    assert body["flips"]["5"]["a_only"] == [
        {
            "id": "q-002",
            "question": "question q-002?",
            "a_first_hit_rank": 4,
            "b_first_hit_rank": None,
        }
    ]
    assert body["flips"]["3"]["a_only"] == []
    assert body["mcnemar"] == {
        "k": 5,
        "n_questions": 3,
        "a_only": 1,
        "b_only": 0,
        "discordant": 1,
        "p_value": 1.0,
    }
    assert body["mcnemar_absent_reason"] is None
    # Every value is what GET /runs/{id} shows for that run.
    for name, run in (("a", a), ("b", b)):
        view = metrics_view(
            summarize(run, env.store.scores(run.id, version), env.store.records(run.id))
        )
        # Review round 1: compare builds its pairs from RunMetrics, so pin the key set to the run view.
        assert set(body["metrics"]) == set(view) - {
            "scored",
            "errored",
            "timeouts",
            "excluded",
        }
        assert body["metrics"]["mrr"][name] == view["mrr"]
        assert {k: v[name] for k, v in body["metrics"]["recall_at"].items()} == view[
            "recall_at"
        ]


# --- V2: ids ---


@pytest.mark.parametrize("query", ["", "?a=1", "?b=1", "?a=abc&b=1", "?a=1&b=1.5"])
def test_v2_missing_or_non_integer_ids_are_422(tmp_path, query):
    env = make_env(tmp_path)
    assert get(env, f"/compare{query}").status_code == 422


@pytest.mark.parametrize("bad", [0, -1, MAX + 1, 999])
def test_v2_invalid_or_unknown_ids_are_404(tmp_path, bad):
    env = make_env(tmp_path)
    a, _ = two_complete(env)
    response = get(env, f"/compare?a={a.id}&b={bad}")
    assert response.status_code == 404
    assert response.json() == {"detail": f"run {bad} not found"}


def test_v2_both_unknown_names_a(tmp_path):
    env = make_env(tmp_path)
    response = get(env, "/compare?a=7&b=8")
    assert (response.status_code, response.json()) == (
        404,
        {"detail": "run 7 not found"},
    )


# --- V3: status ---


@pytest.mark.parametrize(
    "status",
    [RunStatus.QUEUED, RunStatus.PREPARING, RunStatus.INCOMPLETE, RunStatus.FAILED],
)
def test_v3_a_run_that_is_not_complete_is_409_naming_its_status(tmp_path, status):
    env = make_env(tmp_path)
    done = drive(env, RunStatus.COMPLETE, "A")
    other = drive(env, status, "B", errors=[env.ids[0]])
    expected = f"run {other.id} is {status.value}; only COMPLETE runs are compared"
    for query in (f"a={other.id}&b={done.id}", f"a={done.id}&b={other.id}"):
        response = get(env, f"/compare?{query}")
        assert (response.status_code, response.json()) == (409, {"detail": expected})


def test_v3_both_not_complete_names_a(tmp_path):
    env = make_env(tmp_path)
    failed = drive(env, RunStatus.FAILED, "A")
    queued = drive(env, RunStatus.QUEUED, "B")
    response = get(env, f"/compare?a={queued.id}&b={failed.id}")
    assert response.status_code == 409
    assert response.json()["detail"] == (
        f"run {queued.id} is QUEUED; only COMPLETE runs are compared"
    )


# --- V4: pair fields ---


def test_v4_golden_version_differs(tmp_path):
    env = make_env(tmp_path)
    a, b = two_complete(env)
    sql(env, "UPDATE run SET golden_version = 'g-other' WHERE id = ?", (b.id,))
    response = get(env, f"/compare?a={a.id}&b={b.id}")
    assert response.status_code == 409
    assert response.json()["detail"] == (
        f"runs are not comparable: golden_version differs ({a.golden_version} vs g-other)"
    )


def test_v4_corpus_hash_and_k_differ_named_in_order(tmp_path):
    env = make_env(tmp_path)
    a, b = two_complete(env)
    sql(env, "UPDATE run SET k = 5, corpus_hash = 'c-other' WHERE id = ?", (a.id,))
    response = get(env, f"/compare?a={a.id}&b={b.id}")
    assert response.status_code == 409
    assert response.json()["detail"] == (
        f"runs are not comparable: corpus_hash differs (c-other vs {b.corpus_hash}); "
        "k differs (5 vs 10)"
    )


# --- V5: stale scores (D2) ---


def test_v5_rows_only_under_an_older_scorer_version_is_409(tmp_path):
    env = make_env(tmp_path)
    a = drive(env, RunStatus.COMPLETE, "A")
    b = drive(env, RunStatus.COMPLETE, "B", score=False)
    sql(
        env,
        "INSERT INTO score (run_id, scorer_version, question_id, metrics_json, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (b.id, "s1-m1-tau0.7", env.ids[0], hit_row(1), "2026-12-29T00:00:00.000000Z"),
    )
    version = scorer_version(env.config.matcher.tau)
    assert version == "s1-m1-tau0.8"
    for query in (f"a={a.id}&b={b.id}", f"a={b.id}&b={a.id}"):
        response = get(env, f"/compare?{query}")
        assert response.status_code == 409
        assert response.json()["detail"] == (
            f"run {b.id} has no scores under the current scorer version {version}"
        )


# --- V6: unreadable stored scores ---


def test_v6_scored_question_sets_differ_is_500_and_logged(tmp_path, caplog):
    env = make_env(tmp_path)
    a, b = two_complete(env)
    sql(
        env,
        "DELETE FROM score WHERE run_id = ? AND question_id = ?",
        (b.id, env.ids[0]),
    )
    with caplog.at_level(logging.ERROR, logger="analytics.api.app"):
        response = get(env, f"/compare?a={a.id}&b={b.id}")
    detail = (
        f"stored scores unreadable for runs {a.id}, {b.id}: "
        "scored question sets differ (1 only in a, 0 only in b)"
    )
    assert (response.status_code, response.json()) == (500, {"detail": detail})
    assert any(
        r.levelno == logging.ERROR and detail in r.getMessage() for r in caplog.records
    )


def test_v6_malformed_metrics_json_is_500_naming_the_run(tmp_path, caplog):
    env = make_env(tmp_path)
    a, b = two_complete(env)
    sql(env, "UPDATE score SET metrics_json = 'not json' WHERE run_id = ?", (b.id,))
    with caplog.at_level(logging.ERROR, logger="analytics.api.app"):
        response = get(env, f"/compare?a={a.id}&b={b.id}")
    assert response.status_code == 500
    detail = response.json()["detail"]
    assert detail.startswith(f"stored scores unreadable for runs {a.id}, {b.id}: ")
    assert f"run {b.id} question" in detail
    assert any(
        r.levelno == logging.ERROR and f"run {b.id} question" in r.getMessage()
        for r in caplog.records
    )


# --- V7-V9: allowed pairs ---


def test_v7_self_compare(tmp_path):
    env = make_env(tmp_path)
    a = drive(env, RunStatus.COMPLETE, "A")
    sql(env, "UPDATE run SET fingerprint = 'fp-a' WHERE id = ?", (a.id,))
    body = get(env, f"/compare?a={a.id}&b={a.id}").json()
    assert body["same_fingerprint"] is True
    assert body["mcnemar"]["p_value"] == 1.0
    assert all(
        f["a_only_count"] == f["b_only_count"] == 0 for f in body["flips"].values()
    )
    assert all(v["delta"] == 0.0 for v in body["metrics"]["recall_at"].values())
    assert body["metrics"]["mrr"]["delta"] == 0.0


def test_v8_same_recipe_and_retired_recipe_compare(tmp_path):
    env = make_env(tmp_path)
    assert "Z" not in {r.name for r in env.config.recipes}
    a1, a2 = two_complete(env, "A", "A")
    assert get(env, f"/compare?a={a1.id}&b={a2.id}").status_code == 200
    retired = drive(env, RunStatus.COMPLETE, "Z")
    response = get(env, f"/compare?a={a1.id}&b={retired.id}")
    assert response.status_code == 200
    assert response.json()["b"]["recipe"] == "Z"


def test_v9_different_analytics_sha_compares_and_shows_both(tmp_path):
    env = make_env(tmp_path)
    a, b = two_complete(env)
    sql(env, "UPDATE run SET analytics_sha = 'other-sha' WHERE id = ?", (b.id,))
    body = get(env, f"/compare?a={a.id}&b={b.id}").json()
    assert (body["a"]["analytics_sha"], body["b"]["analytics_sha"]) == (
        a.analytics_sha,
        "other-sha",
    )
    assert a.analytics_sha != "other-sha"


# --- V10, V11 ---


def test_v10_route_in_openapi_with_required_integer_ids(tmp_path):
    env = make_env(tmp_path)
    spec = get(env, "/openapi.json").json()
    params = {p["name"]: p for p in spec["paths"]["/compare"]["get"]["parameters"]}
    assert set(params) == {"a", "b"}
    for param in params.values():
        assert param["in"] == "query"
        assert param["required"] is True
        assert param["schema"]["type"] == "integer"


def test_v11_compare_writes_nothing(tmp_path):
    env = make_env(tmp_path)
    a, b = two_complete(env)
    before = counts(env)
    with client_for(make_deps(env)) as client:
        assert client.get(f"/compare?a={a.id}&b={b.id}").status_code == 200
        assert client.get(f"/compare?a={a.id}&b={a.id}").status_code == 200
        assert client.get(f"/compare?a={a.id}&b=999").status_code == 404
    assert counts(env) == before
    assert before["score"] > 0


@pytest.mark.parametrize(
    "first_hit_rank", ["missing", "'2'", "true"]
)
def test_v6_row_without_a_usable_first_hit_rank_is_500_naming_the_run(
    tmp_path, caplog, first_hit_rank
):
    # Review round 1: a flip reads first_hit_rank, which the shared row check did not cover.
    env = make_env(tmp_path)
    a, b = two_complete(env)
    expression = (
        "json_remove(metrics_json, '$.first_hit_rank')"
        if first_hit_rank == "missing"
        else f"json_set(metrics_json, '$.first_hit_rank', json({first_hit_rank!r}))"
        if first_hit_rank == "true"
        else f"json_set(metrics_json, '$.first_hit_rank', {first_hit_rank})"
    )
    sql(
        env,
        f"UPDATE score SET metrics_json = {expression} WHERE run_id = ? AND question_id = ?",
        (a.id, env.ids[0]),
    )
    # Make that question a flip, so the builder reads its rank.
    sql(
        env,
        "UPDATE score SET metrics_json = json_set(metrics_json, '$.hit.\"5\"', 1) "
        "WHERE run_id = ? AND question_id = ?",
        (a.id, env.ids[0]),
    )
    with caplog.at_level(logging.ERROR, logger="analytics.api.app"):
        response = get(env, f"/compare?a={a.id}&b={b.id}")
    assert response.status_code == 500
    detail = response.json()["detail"]
    assert detail == (
        f"stored scores unreadable for runs {a.id}, {b.id}: "
        f"run {a.id} question {env.ids[0]}: metrics_json has no integer or null first_hit_rank"
    )
    assert any(
        r.levelno == logging.ERROR and detail in r.getMessage() for r in caplog.records
    )
