"""Run executor: worker thread, wake, poll, stop (epic 3 #7, spec D4-D6, R4; plan PD9).

Every wait is bounded; every started executor is stopped by the fixture."""

import sqlite3
import threading
import time

import pytest
from executor_fakes import collect_writing, make_config, make_env

from analytics.readiness import Ready, Stopped
from analytics.score import Scored
from analytics.store import RunStatus

CAP_S = 5.0


@pytest.fixture
def started():
    executors = []

    def start(executor):
        executor.start()
        executors.append(executor)
        return executor

    yield start
    for executor in executors:
        assert executor.stop(timeout=CAP_S)


def signal_idle(executor) -> threading.Event:
    """Set once a pass of the worker found nothing to do, so the test knows it is waiting."""
    idle = threading.Event()
    real = executor.run_once

    def run_once():
        drove = real()
        if not drove:
            idle.set()
        return drove

    executor.run_once = run_once
    return idle


def scored_then_signal(signal: threading.Event):
    def step(run):
        signal.set()
        return Scored(scored=1, errored=0, excluded=0)

    return step


def script_one_run(env, done: threading.Event):
    env.stages.prepare_script.append(Ready())
    env.stages.collect_script.append(collect_writing(env.store, env.ids))
    env.scorer.script.append(scored_then_signal(done))


def test_d4_wake_starts_a_queued_run_long_before_the_poll(tmp_path, started):
    env = make_env(tmp_path)
    env.config = make_config(dispatch_poll_s=30)
    done = threading.Event()
    script_one_run(env, done)
    executor = env.executor()
    idle = signal_idle(executor)
    started(executor)
    assert idle.wait(
        CAP_S
    )  # the first pass found nothing: the worker now waits on its 30 s poll

    begin = time.monotonic()
    run = env.enqueue()
    executor.wake()
    assert done.wait(CAP_S)
    assert time.monotonic() - begin < CAP_S
    assert executor.stop(timeout=CAP_S)
    assert env.store.get_run(run.id).status is RunStatus.COMPLETE


def test_d5_a_row_inserted_without_wake_is_picked_up_by_the_poll(tmp_path, started):
    env = make_env(tmp_path)
    env.config = make_config(dispatch_poll_s=1)
    done = threading.Event()
    script_one_run(env, done)
    executor = env.executor()
    idle = signal_idle(executor)
    started(executor)
    assert idle.wait(CAP_S)

    env.enqueue()  # no wake()
    assert done.wait(CAP_S)


def test_d5b_a_run_queued_before_start_runs_on_the_first_pass(tmp_path, started):
    env = make_env(tmp_path)
    env.config = make_config(dispatch_poll_s=30)
    done = threading.Event()
    script_one_run(env, done)
    env.enqueue()
    started(env.executor())
    assert done.wait(CAP_S)


def test_d6_lifecycle(tmp_path):
    env = make_env(tmp_path)
    executor = env.executor()
    executor.wake()  # before start: harmless
    assert executor.stop(timeout=CAP_S) is True  # never started
    executor = env.executor()
    executor.start()
    with pytest.raises(RuntimeError, match="already started"):
        executor.start()
    assert executor.stop(timeout=CAP_S) is True
    assert not any(
        t.name == "run-executor" and t.is_alive() for t in threading.enumerate()
    )


def test_r4_stop_mid_stage_leaves_the_run_and_a_new_executor_resumes_it(tmp_path):
    env = make_env(tmp_path)
    env.config = make_config(dispatch_poll_s=30)
    run = env.enqueue()
    entered = threading.Event()

    def blocks_until_stop(r):
        entered.set()
        # the real stages wait on the stop signal between polls; this one does the same
        assert env.stages.stop.wait(CAP_S)
        return Stopped()

    env.stages.prepare_script.append(blocks_until_stop)
    executor = env.executor()
    executor.start()
    assert entered.wait(CAP_S)
    assert executor.stop(timeout=CAP_S) is True
    assert env.store.get_run(run.id).status is RunStatus.PREPARING

    env.happy()
    assert env.executor().run_once() is True
    assert env.store.get_run(run.id).status is RunStatus.COMPLETE


def test_r4b_a_stopped_executor_drives_nothing_more(tmp_path):
    env = make_env(tmp_path)
    executor = env.executor()
    executor.stop(timeout=CAP_S)
    env.enqueue()
    assert executor.run_once() is False
    assert env.stages.calls == []


def test_e3_thread_backs_off_after_a_store_failure_and_finishes_the_run(
    tmp_path, started, monkeypatch
):
    # E3/E4 through the worker: the FAILED write fails once, the pass returns False, the worker waits
    # one dispatch_poll_s and the next pass resumes and finishes the run; the thread never dies.
    env = make_env(tmp_path)
    env.config = make_config(dispatch_poll_s=1)
    run = env.enqueue()
    # the pass whose FAILED write fails, then the resumed pass, both hit the bug
    env.stages.prepare_script.extend([ValueError("bug"), ValueError("bug")])
    real_transition = env.store.transition
    failures = []

    def locked_once(run_id, expected, new, **kwargs):
        if new is RunStatus.FAILED and not failures:
            failures.append(time.monotonic())
            raise sqlite3.OperationalError("database is locked")
        return real_transition(run_id, expected, new, **kwargs)

    monkeypatch.setattr(env.store, "transition", locked_once)
    executor = started(env.executor())

    deadline = time.monotonic() + CAP_S
    while (
        env.store.get_run(run.id).status is not RunStatus.FAILED
        and time.monotonic() < deadline
    ):
        time.sleep(0.05)
    done = env.store.get_run(run.id)
    assert (done.status, done.failure_reason) == (
        RunStatus.FAILED,
        "analytics error: ValueError: bug",
    )
    assert time.monotonic() - failures[0] >= 0.9  # it waited one poll before retrying
    assert any(t.name == "run-executor" and t.is_alive() for t in threading.enumerate())
    assert executor.stop(timeout=CAP_S)
