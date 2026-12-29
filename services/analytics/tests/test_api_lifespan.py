"""epic 3 #8: start and stop of the app (spec S1-S4, R5; Decision 20; plan PD3, PD4)."""

import dataclasses
import functools
import logging

import pytest
from api_fakes import FakeExecutor, FakeProber, client_for, drive, make_deps
from executor_fakes import make_env
from recipe_fake import FakeRecipe

from analytics.api.service import rescore_on_start
from analytics.config import RecipeConfig
from analytics.recipe_client import clients_from_config
from analytics.score import scorer_version
from analytics.store import RunStatus


def test_s1_rescore_runs_before_the_executor_starts_and_both_before_serving(tmp_path):
    env = make_env(tmp_path)
    events: list[str] = []
    executor = FakeExecutor(events)
    probers = {"A": FakeProber()}
    deps = make_deps(
        env, executor, probers=probers, rescore=lambda: events.append("rescore")
    )
    with client_for(deps) as client:
        assert events == ["rescore", "executor.start"]
        assert client.get("/healthz").status_code == 200
    assert events == ["rescore", "executor.start", "executor.stop"]
    assert executor.stop_timeouts == [env.config.api.shutdown_timeout_s]
    assert probers["A"].closed == 1


def test_s2_invalid_golden_at_start_skips_rescore_and_still_serves(tmp_path, caplog):
    env = make_env(tmp_path)
    env.paths.golden.write_text("not json\n", encoding="utf-8")
    executor = FakeExecutor()
    rescore = functools.partial(
        rescore_on_start, env.store, env.paths.golden, env.config.matcher.tau
    )
    with caplog.at_level(logging.WARNING, logger="analytics.api.service"):
        with client_for(make_deps(env, executor, rescore=rescore)) as client:
            assert client.get("/runs").status_code == 200
    assert "executor.start" in executor.events
    assert any(
        "re-score skipped" in r.getMessage()
        for r in caplog.records
        if r.levelno == logging.WARNING
    )


def test_s3_complete_runs_missing_current_scores_are_rescored_before_the_first_read(
    tmp_path,
):
    env = make_env(tmp_path)
    run = drive(env, RunStatus.COMPLETE, score=False)
    assert env.store.scores(run.id, scorer_version(env.config.matcher.tau)) == []
    rescore = functools.partial(
        rescore_on_start, env.store, env.paths.golden, env.config.matcher.tau
    )
    with client_for(make_deps(env, rescore=rescore)) as client:
        body = client.get(f"/runs/{run.id}").json()
    assert body["metrics_status"] == "current"
    assert body["metrics"]["scored"] == len(env.ids)


def test_s4_executor_still_busy_at_shutdown_logs_a_warning(tmp_path, caplog):
    env = make_env(tmp_path)
    with caplog.at_level(logging.WARNING, logger="analytics.api.app"):
        with client_for(make_deps(env, FakeExecutor(stop_result=False))):
            pass
    assert any(
        r.levelno == logging.WARNING and "resumes on the next start" in r.getMessage()
        for r in caplog.records
    )


def test_s1_a_failure_opening_probers_stops_the_executor(tmp_path):
    env = make_env(tmp_path)
    executor = FakeExecutor()

    def broken(config):
        raise RuntimeError("no channel")

    deps = dataclasses.replace(make_deps(env, executor), open_probers=broken)
    with pytest.raises(RuntimeError, match="no channel"):
        with client_for(deps):
            pass
    assert executor.events == ["executor.start", "executor.stop"]


@pytest.fixture
def fake():
    recipe = FakeRecipe().start()
    yield recipe
    recipe.stop()


def test_r5_real_recipe_clients_probe_the_grpc_fake(tmp_path, fake):
    env = make_env(tmp_path)
    recipe = RecipeConfig(name="A", endpoint=fake.target, stream="s", stream_max_len=10)
    env.config = dataclasses.replace(env.config, recipes=(recipe,))
    deps = dataclasses.replace(make_deps(env), open_probers=clients_from_config)
    with client_for(deps) as client:
        (entry,) = client.get("/recipes").json()["recipes"]
    assert (entry["reachable"], entry["fingerprint"], entry["endpoint"]) == (
        True,
        "fp-a",
        fake.target,
    )
