"""epic 3 #8 over HTTP: POST /runs, POST /runs/{id}/cancel, /healthz (spec T1-T9, C1-C3)."""

import pytest
from api_fakes import SHA, FakeExecutor, client_for, drafts_path, drive, make_deps
from executor_fakes import make_env

from analytics.store import RunStatus


def post_run(client, recipe="A"):
    return client.post("/runs", json={"recipe": recipe})


def test_healthz(tmp_path):
    with client_for(make_deps(make_env(tmp_path))) as client:
        response = client.get("/healthz")
    assert (response.status_code, response.json()) == (200, {"status": "ok"})


def test_t1_trigger_on_an_empty_store_answers_202_preparing(tmp_path):
    env = make_env(tmp_path)
    executor = FakeExecutor()
    with client_for(make_deps(env, executor)) as client:
        response = post_run(client)
    assert response.status_code == 202
    body = response.json()
    assert (body["status"], body["created"], body["queue_position"]) == (
        "PREPARING",
        True,
        None,
    )
    assert body["preparing_started_at"] is not None
    assert executor.wakes == 1


def test_t2_triggers_while_a_run_is_active_are_queued_in_order(tmp_path):
    env = make_env(tmp_path)
    env.add_recipe("B", "localhost:50052")
    drive(env, RunStatus.COLLECTING, "C")
    with client_for(make_deps(env)) as client:
        a = post_run(client, "A").json()
        b = post_run(client, "B").json()
    assert (a["status"], a["queue_position"]) == ("QUEUED", 1)
    assert (b["status"], b["queue_position"]) == ("QUEUED", 2)


def test_t3_a_second_trigger_for_a_queued_recipe_returns_the_same_run(tmp_path):
    env = make_env(tmp_path)
    drive(env, RunStatus.COLLECTING, "C")
    with client_for(make_deps(env)) as client:
        first = post_run(client)
        second = post_run(client)
    assert (first.status_code, second.status_code) == (202, 202)
    assert second.json()["id"] == first.json()["id"]
    assert (first.json()["created"], second.json()["created"]) == (True, False)
    assert len(env.store.queued_runs()) == 1


def test_t4_unknown_recipe_is_404_and_writes_nothing(tmp_path):
    env = make_env(tmp_path)
    executor = FakeExecutor()
    with client_for(make_deps(env, executor)) as client:
        response = post_run(client, "Z")
    assert (response.status_code, response.json()) == (
        404,
        {"detail": "recipe not configured: Z"},
    )
    assert env.store.list_runs() == []
    assert executor.wakes == 0


def test_t5_invalid_golden_set_is_409(tmp_path):
    env = make_env(tmp_path)
    env.paths.golden.write_text('{"id": "x"}\n', encoding="utf-8")
    executor = FakeExecutor()
    with client_for(make_deps(env, executor)) as client:
        response = post_run(client)
    assert response.status_code == 409
    assert response.json()["detail"].startswith("golden set invalid: ")
    assert env.store.list_runs() == []
    assert executor.wakes == 0


def test_t6_drafts_present_is_409_and_an_empty_drafts_file_is_fine(tmp_path):
    env = make_env(tmp_path)
    drafts_path(env).write_text("one\ntwo\n", encoding="utf-8")
    executor = FakeExecutor()
    with client_for(make_deps(env, executor)) as client:
        refused = post_run(client)
        assert executor.wakes == 0
        assert env.store.list_runs() == []
        drafts_path(env).write_text(" \n", encoding="utf-8")
        accepted = post_run(client)
    assert (refused.status_code, refused.json()) == (
        409,
        {"detail": "golden set invalid: drafts file holds 2 items"},
    )
    assert accepted.status_code == 202


def test_t7_invalid_manifest_is_409(tmp_path):
    env = make_env(tmp_path)
    env.paths.manifest.write_text("[]", encoding="utf-8")
    executor = FakeExecutor()
    with client_for(make_deps(env, executor)) as client:
        response = post_run(client)
    assert response.status_code == 409
    assert response.json()["detail"].startswith("corpus manifest invalid: ")
    assert env.store.list_runs() == []
    assert executor.wakes == 0


def test_t8_identity_on_the_row(tmp_path):
    env = make_env(tmp_path)
    with client_for(make_deps(env)) as client:
        body = post_run(client).json()
    assert body["endpoint"] == env.config.recipe("A").endpoint
    assert body["golden_version"] == env.golden.golden_version
    assert body["corpus_hash"] == env.corpus_hash
    assert body["k"] == env.config.run.k
    assert body["analytics_sha"] == SHA
    assert body["recipe"] == "A"


@pytest.mark.parametrize(
    "kwargs", [{}, {"json": {}}, {"json": {"recipe": ""}}, {"json": {"recipe": 5}}]
)
def test_t9_missing_or_empty_recipe_is_422(tmp_path, kwargs):
    env = make_env(tmp_path)
    with client_for(make_deps(env)) as client:
        response = client.post("/runs", **kwargs)
    assert response.status_code == 422
    assert env.store.list_runs() == []


def test_c1_cancel_of_a_queued_run(tmp_path):
    env = make_env(tmp_path)
    drive(env, RunStatus.COLLECTING, "C")
    queued = env.enqueue("A")
    with client_for(make_deps(env)) as client:
        response = client.post(f"/runs/{queued.id}/cancel")
        after = client.get(f"/runs/{queued.id}")
    assert (response.status_code, response.json()) == (
        200,
        {"id": queued.id, "cancelled": True},
    )
    assert after.status_code == 404


@pytest.mark.parametrize("status", [RunStatus.PREPARING, RunStatus.COMPLETE])
def test_c2_cancel_of_an_active_or_terminal_run_is_409(tmp_path, status):
    env = make_env(tmp_path)
    run = drive(env, status)
    with client_for(make_deps(env)) as client:
        response = client.post(f"/runs/{run.id}/cancel")
    assert response.status_code == 409
    assert response.json() == {
        "detail": f"run {run.id} is {status.value}; only QUEUED runs can be cancelled"
    }


@pytest.mark.parametrize("run_id", ["0", "99999999999999999999"])
def test_c3_cancel_of_an_out_of_range_id_is_404(tmp_path, run_id):
    env = make_env(tmp_path)
    with client_for(make_deps(env)) as client:
        response = client.post(f"/runs/{run_id}/cancel")
    assert (response.status_code, response.json()) == (
        404,
        {"detail": f"run {run_id} not found"},
    )


def test_c3_cancel_of_an_unknown_run_and_a_second_cancel_are_404(tmp_path):
    env = make_env(tmp_path)
    drive(env, RunStatus.COLLECTING, "C")
    queued = env.enqueue("A")
    with client_for(make_deps(env)) as client:
        assert client.post(f"/runs/{queued.id}/cancel").status_code == 200
        second = client.post(f"/runs/{queued.id}/cancel")
        unknown = client.post("/runs/999/cancel")
    assert (second.status_code, second.json()) == (
        404,
        {"detail": f"run {queued.id} not found"},
    )
    assert unknown.status_code == 404
