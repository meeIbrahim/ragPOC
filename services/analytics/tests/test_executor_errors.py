"""Run executor: unexpected exceptions and a broken store (epic 3 #7, spec E1-E4, D3)."""

import logging
import sqlite3

import pytest
from executor_fakes import collect_writing, make_env, write_records

from analytics.readiness import Ready
from analytics.score import ScoreDataError
from analytics.store import RunStatus


def scoring_run(env):
    run = env.enqueue()
    env.store.promote_oldest()
    env.store.transition(run.id, RunStatus.PREPARING, RunStatus.COLLECTING)
    write_records(env.store, run, env.ids)
    env.store.transition(run.id, RunStatus.COLLECTING, RunStatus.SCORING)
    return run


@pytest.mark.parametrize("stage", ["prepare", "collect", "score"])
def test_e1_an_exception_in_any_stage_fails_the_run_and_the_queue_goes_on(
    tmp_path, caplog, stage
):
    env = make_env(tmp_path)
    env.add_recipe("B", "b:1")
    broken = env.enqueue("A")
    after = env.enqueue("B", endpoint="b:1")
    boom = ValueError("run 1: answerable question q-001 has no record")
    if stage == "prepare":
        env.stages.prepare_script.append(boom)
    elif stage == "collect":
        env.stages.prepare_script.append(Ready())
        env.stages.collect_script.append(boom)
    else:
        env.stages.prepare_script.append(Ready())
        env.stages.collect_script.append(collect_writing(env.store, env.ids))
        env.scorer.script.append(boom)
    env.happy()
    executor = env.executor()

    with caplog.at_level(logging.ERROR, logger="analytics.executor"):
        assert executor.run_once() is True
    done = env.store.get_run(broken.id)
    assert done.status is RunStatus.FAILED
    assert (
        done.failure_reason
        == "analytics error: ValueError: run 1: answerable question q-001 has no record"
    )
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1 and errors[0].exc_info is not None  # traceback logged
    assert env.stages.closed == 1

    assert executor.run_once() is True
    assert env.store.get_run(after.id).status is RunStatus.COMPLETE


def test_e1_a_score_data_error_on_resume_fails_from_scoring(tmp_path):
    env = make_env(tmp_path)
    run = scoring_run(env)
    env.scorer.script.append(
        ScoreDataError("run 1 q-001: contexts_json is not valid JSON")
    )

    env.executor().run_once()
    done = env.store.get_run(run.id)
    assert (done.status, done.failure_reason) == (
        RunStatus.FAILED,
        "analytics error: ScoreDataError: run 1 q-001: contexts_json is not valid JSON",
    )


def test_e2_a_long_error_is_clipped_to_500_characters(tmp_path):
    env = make_env(tmp_path)
    run = env.enqueue()
    env.stages.prepare_script.append(RuntimeError("x" * 2000))

    env.executor().run_once()
    reason = env.store.get_run(run.id).failure_reason
    assert len(reason) == 500
    assert reason.startswith("analytics error: RuntimeError: xxx")


def test_e3_a_failed_write_that_fails_logs_critical_and_the_next_pass_finishes(
    tmp_path, caplog, monkeypatch
):
    env = make_env(tmp_path)
    run = env.enqueue()
    env.stages.prepare_script.append(ValueError("bug"))
    env.happy()
    real_transition = env.store.transition

    def locked(run_id, expected, new, **kwargs):
        if new is RunStatus.FAILED:
            raise sqlite3.OperationalError("database is locked")
        return real_transition(run_id, expected, new, **kwargs)

    monkeypatch.setattr(env.store, "transition", locked)
    executor = env.executor()
    with caplog.at_level(logging.CRITICAL, logger="analytics.executor"):
        assert executor.run_once() is False  # False: the worker backs off one poll
    critical = [r for r in caplog.records if r.levelno == logging.CRITICAL]
    assert [r.getMessage() for r in critical] == [
        "executor pass failed; retrying in 5 s"
    ]
    assert (
        env.store.get_run(run.id).status is RunStatus.PREPARING
    )  # nothing half-written

    monkeypatch.setattr(env.store, "transition", real_transition)
    assert executor.run_once() is True  # resumed: prepare now answers Ready
    assert env.store.get_run(run.id).status is RunStatus.COMPLETE


def test_e4_a_store_failure_outside_a_stage_never_escapes_run_once(
    tmp_path, monkeypatch
):
    env = make_env(tmp_path)

    def broken(*statuses):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(env.store, "runs_in_status", broken)
    assert env.executor().run_once() is False


def test_e4_a_failing_close_is_logged_not_raised(tmp_path, caplog):
    env = make_env(tmp_path)
    run = env.enqueue()
    env.happy()

    def close():
        raise OSError("channel already closed")

    env.stages.close = close
    with caplog.at_level(logging.WARNING, logger="analytics.executor"):
        assert env.executor().run_once() is True
    assert env.store.get_run(run.id).status is RunStatus.COMPLETE
    assert f"run {run.id}: closing the recipe stages failed" in [
        r.getMessage() for r in caplog.records
    ]


def test_e4_an_unknown_outcome_fails_the_run(tmp_path):
    env = make_env(tmp_path)
    run = env.enqueue()
    env.stages.prepare_script.append("not an outcome")

    env.executor().run_once()
    done = env.store.get_run(run.id)
    assert done.status is RunStatus.FAILED
    assert done.failure_reason.startswith(
        "analytics error: TypeError: unexpected PREPARING outcome"
    )
