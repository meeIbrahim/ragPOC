"""Run executor: worker thread, wake, poll, stop (epic 3 #7, spec D4-D6, R4; plan PD9).

Every wait is bounded; every started executor is stopped by the fixture."""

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
    executor = started(env.executor())
    time.sleep(0.2)  # the worker is now waiting on its 30 s poll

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
    started(env.executor())
    time.sleep(0.2)

    env.enqueue()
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
