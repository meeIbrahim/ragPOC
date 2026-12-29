"""epic 3 #8 over HTTP: GET /recipes (spec R1-R4; D4, S20, "Recipe retired")."""

import time

from api_fakes import FakeProber, client_for, drive, make_deps
from executor_fakes import make_env

from analytics.recipe_client import RecipeUnreachable
from analytics.store import RunStatus


def recipes(env, probers):
    with client_for(make_deps(env, probers=probers)) as client:
        return client.get("/recipes").json()["recipes"]


def test_r1_configured_recipes_in_config_order_with_live_fingerprints(tmp_path):
    env = make_env(tmp_path)
    env.add_recipe("B", "localhost:50052")
    complete = drive(env, RunStatus.COMPLETE, "B")
    entries = recipes(env, {"A": FakeProber("fp-a"), "B": FakeProber("fp-b")})
    assert [e["name"] for e in entries] == ["A", "B"]
    a, b = entries
    assert (a["configured"], a["endpoint"], a["reachable"], a["fingerprint"]) == (
        True,
        "localhost:50051",
        True,
        "fp-a",
    )
    assert a["latest_complete_run"] is None
    assert b["latest_complete_run"]["id"] == complete.id


def test_r2_one_unreachable_recipe_does_not_hide_the_other(tmp_path):
    env = make_env(tmp_path)
    env.add_recipe("B", "localhost:50052")
    down = RecipeUnreachable("A", "UNAVAILABLE", "failed to connect")
    a, b = recipes(env, {"A": FakeProber(error=down), "B": FakeProber("fp-b")})
    assert (a["reachable"], a["fingerprint"], a["probe_error"]) == (
        False,
        None,
        str(down),
    )
    assert (b["reachable"], b["fingerprint"], b["probe_error"]) == (True, "fp-b", None)


def test_r3_recipes_are_probed_concurrently(tmp_path):
    env = make_env(tmp_path)
    env.add_recipe("B", "localhost:50052")
    probers = {"A": FakeProber("fp-a", delay_s=1), "B": FakeProber("fp-b", delay_s=1)}
    with client_for(make_deps(env, probers=probers)) as client:
        started = time.monotonic()
        response = client.get("/recipes")
        elapsed = time.monotonic() - started
    assert response.status_code == 200
    assert elapsed < 1.8, elapsed
    assert all(p.calls == 1 for p in probers.values())


def test_r4_retired_recipe_is_listed_and_its_runs_stay_readable(tmp_path):
    env = make_env(tmp_path)
    retired = drive(env, RunStatus.COMPLETE, "old-B")
    probers = {"A": FakeProber("fp-a")}
    with client_for(make_deps(env, probers=probers)) as client:
        entries = client.get("/recipes").json()["recipes"]
        run = client.get(f"/runs/{retired.id}")
        per_question = client.get(f"/runs/{retired.id}/questions")
        listed = client.get("/runs", params={"recipe": "old-B"})
        trigger = client.post("/runs", json={"recipe": "old-B"})
    assert [e["name"] for e in entries] == ["A", "old-B"]
    old = entries[1]
    assert (
        old["configured"],
        old["endpoint"],
        old["reachable"],
        old["fingerprint"],
    ) == (False, None, None, None)
    assert old["latest_complete_run"]["id"] == retired.id
    assert (run.status_code, run.json()["metrics_status"]) == (200, "current")
    assert per_question.status_code == 200
    assert [r["id"] for r in listed.json()["runs"]] == [retired.id]
    assert (trigger.status_code, trigger.json()) == (
        404,
        {"detail": "recipe not configured: old-B"},
    )
