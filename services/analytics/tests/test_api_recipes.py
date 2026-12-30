"""GET /recipes over HTTP: epic 3 #8 (spec R1-R4; D4, S20, "Recipe retired") and epic 4 #2
(eval-ui-api spec R1-R6 as test_ui_r*: golden version, active run, latest metrics, sanitising)."""

import time

import pytest

from api_fakes import FakeProber, client_for, drive, make_deps
from executor_fakes import make_env
from store.store_helpers import raw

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


# --- epic 4 #2 (eval-ui-api) ---


def body(env, probers=None):
    with client_for(make_deps(env, probers=probers)) as client:
        response = client.get("/recipes")
    assert response.status_code == 200
    return response.json()


def test_ui_r1_current_golden_version_is_top_level(tmp_path):
    env = make_env(tmp_path)
    got = body(env)
    assert got["current_golden_version"] == env.golden.golden_version
    assert [e["name"] for e in got["recipes"]] == ["A"]


def test_ui_r1_broken_golden_file_gives_null_version(tmp_path):
    env = make_env(tmp_path)
    env.paths.golden.write_text("{not json\n", encoding="utf-8")
    got = body(env)
    assert got["current_golden_version"] is None
    assert [e["name"] for e in got["recipes"]] == ["A"]


def test_ui_r2_latest_complete_run_has_identity_and_current_metrics(tmp_path):
    env = make_env(tmp_path)
    run = drive(env, RunStatus.COMPLETE)
    with client_for(make_deps(env)) as client:
        latest = client.get("/recipes").json()["recipes"][0]["latest_complete_run"]
        detail = client.get(f"/runs/{run.id}").json()
    assert latest["id"] == run.id
    assert (latest["golden_version"], latest["corpus_hash"], latest["k"]) == (
        run.golden_version,
        run.corpus_hash,
        run.k,
    )
    assert latest["metrics_status"] == "current"
    assert latest["metrics"] == detail["metrics"]
    assert latest["metrics"] is not None


def test_ui_r3_latest_complete_run_with_only_stale_scores_has_no_metrics(tmp_path):
    env = make_env(tmp_path)
    drive(env, RunStatus.COMPLETE)  # older, scored under the current version
    newer = drive(env, RunStatus.COMPLETE, score=False)
    conn = raw(env.store)  # upsert_scores is fenced to SCORING
    conn.execute(
        "INSERT INTO score (run_id, scorer_version, question_id, metrics_json, created_at) VALUES (?, ?, ?, ?, ?)",
        (newer.id, "s1-m1-tau0.7", env.ids[0], "{}", "2026-12-29T00:00:00.000000Z"),
    )
    conn.close()
    latest = body(env)["recipes"][0]["latest_complete_run"]
    # D3: the latest COMPLETE run, never an older one with current scores
    assert latest["id"] == newer.id
    assert (latest["metrics_status"], latest["metrics"]) == ("stale", None)


def test_ui_r3_latest_complete_run_without_scores_is_none(tmp_path):
    env = make_env(tmp_path)
    drive(env, RunStatus.COMPLETE, score=False)
    latest = body(env)["recipes"][0]["latest_complete_run"]
    assert (latest["metrics_status"], latest["metrics"]) == ("none", None)


def test_ui_r4_no_active_run_is_null(tmp_path):
    env = make_env(tmp_path)
    drive(env, RunStatus.COMPLETE)
    assert body(env)["recipes"][0]["active_run"] is None


def test_ui_r4_queued_only_shows_the_queued_run_with_position(tmp_path):
    env = make_env(tmp_path)
    env.add_recipe("B", "localhost:50052")
    first = env.enqueue("B")
    queued = env.enqueue("A")
    entries = body(env)["recipes"]
    assert entries[0]["active_run"] == {"id": queued.id, "status": "QUEUED", "queue_position": 2}
    assert entries[1]["active_run"] == {"id": first.id, "status": "QUEUED", "queue_position": 1}


@pytest.mark.parametrize("status", [RunStatus.PREPARING, RunStatus.COLLECTING, RunStatus.SCORING])
def test_ui_r4_active_run_wins_over_a_queued_one(tmp_path, status):
    env = make_env(tmp_path)
    active = drive(env, status)
    env.enqueue("A")
    assert body(env)["recipes"][0]["active_run"] == {
        "id": active.id,
        "status": status.value,
        "queue_position": None,
    }


def test_ui_r5_probe_error_with_a_resolved_address_is_sanitised(tmp_path):
    env = make_env(tmp_path)  # recipe A: localhost:50051
    down = RecipeUnreachable(
        "A", "UNAVAILABLE", "failed to connect to all addresses; last error: ipv4:172.18.0.5:50051: refused"
    )
    entry = body(env, {"A": FakeProber(error=down)})["recipes"][0]
    assert entry["probe_error"] == str(down).replace("ipv4:172.18.0.5:50051", "A")
    assert "172.18.0.5" not in entry["probe_error"]


def test_ui_r6_retired_recipe_has_metrics_and_no_active_run(tmp_path):
    env = make_env(tmp_path)
    retired = drive(env, RunStatus.COMPLETE, "old-B")
    entries = body(env, {"A": FakeProber("fp-a")})["recipes"]
    old = entries[1]
    assert old["name"] == "old-B"
    assert old["active_run"] is None
    assert old["latest_complete_run"]["id"] == retired.id
    assert old["latest_complete_run"]["metrics_status"] == "current"
    assert old["latest_complete_run"]["metrics"]["recall_at"] is not None
