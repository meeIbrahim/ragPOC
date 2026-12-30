"""epic 4 #2 over HTTP: sanitised reasons in run views and error details (spec H5, E1; D2, A8).

POST /runs builds its body with the same run_view as the reads, and a run it returns is QUEUED or
PREPARING (no failure_reason yet), so the run_view unit tests in test_api_views.py cover it.
"""

from api_fakes import client_for, drive, make_deps
from executor_fakes import make_env

from analytics.api.errors import Conflict, StoredDataUnreadable
from analytics.api.service import EvalService
from analytics.store import RunStatus

# make_env's recipe A listens on localhost:50051
REASON = "recipe unreachable: A (UNAVAILABLE): last error: ipv4:172.18.0.5:50051: Connection refused"
CLEAN = "recipe unreachable: A (UNAVAILABLE): last error: A: Connection refused"


def test_h5_failure_reason_is_sanitised_in_run_list_and_detail(tmp_path):
    env = make_env(tmp_path)
    run = drive(env, RunStatus.PREPARING)
    assert env.store.transition(run.id, RunStatus.PREPARING, RunStatus.FAILED, failure_reason=REASON)
    with client_for(make_deps(env)) as client:
        listed = client.get("/runs").json()["runs"]
        detail = client.get(f"/runs/{run.id}").json()
    assert [r["failure_reason"] for r in listed] == [CLEAN]
    assert detail["failure_reason"] == CLEAN


def test_h5_retired_recipe_is_sanitised_with_its_stored_endpoint(tmp_path):
    env = make_env(tmp_path)  # recipe Z is not configured: it only exists in run history (S20)
    run = env.enqueue("Z", endpoint="rag-z:50077")
    assert env.store.promote_oldest() is not None
    assert env.store.transition(
        run.id, RunStatus.PREPARING, RunStatus.FAILED, failure_reason="dial 10.0.0.9:50077 refused"
    )
    with client_for(make_deps(env)) as client:
        assert client.get(f"/runs/{run.id}").json()["failure_reason"] == "dial Z refused"


def test_e1_conflict_detail_is_sanitised_against_configured_recipes(tmp_path, monkeypatch):
    env = make_env(tmp_path)
    run = drive(env, RunStatus.COMPLETE)

    def conflict(self, run_id):
        raise Conflict(f"run {run_id} unusable: probe of rag-x:1 and ipv4:10.1.1.1:50051 failed")

    monkeypatch.setattr(EvalService, "run_detail", conflict)
    with client_for(make_deps(env)) as client:
        response = client.get(f"/runs/{run.id}")
    assert (response.status_code, response.json()) == (
        409,
        {"detail": f"run {run.id} unusable: probe of rag-x:1 and A failed"},
    )


def test_e1_server_error_detail_is_sanitised(tmp_path, monkeypatch):
    env = make_env(tmp_path)
    run = drive(env, RunStatus.COMPLETE)

    def broken(self, run_id):
        raise StoredDataUnreadable("stored scores unreadable: localhost:50051 said no")

    monkeypatch.setattr(EvalService, "questions", broken)
    with client_for(make_deps(env)) as client:
        response = client.get(f"/runs/{run.id}/questions")
    assert (response.status_code, response.json()["detail"]) == (500, "stored scores unreadable: A said no")


def test_e1_detail_with_two_recipes_on_one_port(tmp_path, monkeypatch):
    env = make_env(tmp_path)
    env.add_recipe("B", "localhost:50052")
    env.add_recipe("C", "rag-c:50051")  # shares A's port

    def conflict(self, run_id):
        raise Conflict("rag-c:50051 down; localhost:50052 down; ipv4:10.0.0.7:50051 refused")

    monkeypatch.setattr(EvalService, "run_detail", conflict)
    with client_for(make_deps(env)) as client:
        detail = client.get("/runs/1").json()["detail"]
    assert detail == "C down; B down; recipe endpoint refused"


def test_validation_errors_are_left_alone(tmp_path):
    env = make_env(tmp_path)
    with client_for(make_deps(env)) as client:
        response = client.get("/runs/localhost:50051")
    # FastAPI's 422 echoes the request input, not stored text: not sanitised (plan PD4)
    assert response.status_code == 422
    assert response.json()["detail"][0]["input"] == "localhost:50051"
