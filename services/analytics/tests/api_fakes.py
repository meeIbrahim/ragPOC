"""Helpers for the API tests (epic 3 #8, plan PD13). A plain module, not a conftest (#1 gotcha).

Builds on executor_fakes.make_env: a migrated store on a temp file, golden and manifest files, and
EvalPaths pointing at them. The drafts file is `<tmp>/golden.drafts.jsonl` (next to the golden file).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Mapping, Sequence
from contextlib import contextmanager

from executor_fakes import Env, write_records
from fastapi.testclient import TestClient

from analytics.api.app import ApiDeps, create_app
from analytics.api.service import EvalService
from analytics.paths import DRAFTS_NAME
from analytics.recipe_client import RecipeError
from analytics.score import Scorer, Scored
from analytics.store import Run, RunStatus

SHA = "sha-test"


class FakeExecutor:
    """Records start / wake / stop. `events` is shared with a recorder so tests can check order."""

    def __init__(
        self, events: list[str] | None = None, stop_result: bool = True
    ) -> None:
        self.events = events if events is not None else []
        self.stop_result = stop_result
        self.wakes = 0
        self.stop_timeouts: list[float | None] = []

    def start(self) -> None:
        self.events.append("executor.start")

    def wake(self) -> None:
        self.wakes += 1

    def stop(self, timeout: float | None = None) -> bool:
        self.events.append("executor.stop")
        self.stop_timeouts.append(timeout)
        return self.stop_result


class FakeProber:
    def __init__(
        self,
        fingerprint: str | None = "fp-live",
        error: RecipeError | None = None,
        delay_s: float = 0,
    ) -> None:
        self.fingerprint, self.error, self.delay_s = fingerprint, error, delay_s
        self.closed = 0
        self.calls = 0

    def probe(self) -> str:
        self.calls += 1
        if self.delay_s:
            time.sleep(self.delay_s)
        if self.error is not None:
            raise self.error
        assert self.fingerprint is not None
        return self.fingerprint

    def close(self) -> None:
        self.closed += 1


def drafts_path(env: Env):
    return env.paths.golden.parent / DRAFTS_NAME


def make_service(env: Env, executor: FakeExecutor | None = None) -> EvalService:
    return EvalService(
        env.store, env.config, env.paths, executor or FakeExecutor(), SHA
    )


def make_deps(
    env: Env,
    executor: FakeExecutor | None = None,
    probers: Mapping[str, FakeProber] | None = None,
    rescore=None,
) -> ApiDeps:
    opened = (
        dict(probers)
        if probers is not None
        else {r.name: FakeProber() for r in env.config.recipes}
    )
    return ApiDeps(
        store=env.store,
        config=env.config,
        paths=env.paths,
        executor=executor or FakeExecutor(),
        analytics_sha=SHA,
        open_probers=lambda config: opened,
        rescore=rescore or (lambda: None),
    )


@contextmanager
def client_for(deps: ApiDeps):
    with TestClient(create_app(deps)) as client:
        yield client


def drive(
    env: Env,
    status: RunStatus,
    recipe: str = "A",
    errors: Sequence[str] = (),
    score: bool = True,
) -> Run:
    """A run of `recipe` taken to `status` with every golden item recorded (errors for `errors`)
    and, from SCORING on, scored by the real Scorer under the env's tau."""
    run = env.enqueue(recipe)
    if status is RunStatus.QUEUED:
        return run
    promoted = env.store.promote_oldest()
    assert promoted is not None and promoted.id == run.id, (
        "another run is queued or active"
    )
    if status is RunStatus.PREPARING:
        return promoted
    if status is RunStatus.FAILED:
        assert env.store.transition(
            run.id, RunStatus.PREPARING, RunStatus.FAILED, failure_reason="boom"
        )
        return current(env, run)
    assert env.store.transition(run.id, RunStatus.PREPARING, RunStatus.COLLECTING)
    write_records(env.store, current(env, run), env.ids, errors)
    if status is RunStatus.COLLECTING:
        return current(env, run)
    assert env.store.transition(run.id, RunStatus.COLLECTING, RunStatus.SCORING)
    if score:
        assert isinstance(
            Scorer(env.store, env.config.matcher.tau).score(
                current(env, run), env.golden.items
            ),
            Scored,
        )
    if status is RunStatus.SCORING:
        return current(env, run)
    if status is RunStatus.COMPLETE:
        assert env.store.transition(run.id, RunStatus.SCORING, RunStatus.COMPLETE)
    else:
        assert env.store.transition(
            run.id, RunStatus.SCORING, status, failure_reason=f"{len(errors)} errored"
        )
    return current(env, run)


def current(env: Env, run: Run) -> Run:
    found = env.store.get_run(run.id)
    assert found is not None
    return found


def in_threads(n: int, target) -> list:
    """Run target() in n threads released together; returns results in thread order."""
    barrier = threading.Barrier(n)
    results: list = [None] * n

    def work(index: int) -> None:
        barrier.wait()
        results[index] = target()

    threads = [threading.Thread(target=work, args=(i,)) for i in range(n)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    return results
