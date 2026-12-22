import threading

import pytest
from store.store_helpers import identity, row, run_in

from analytics.store import CancelResult, RunStatus, Store

# P1


def test_promote_oldest_takes_the_lowest_id_and_starts_the_timers(store, clock):
    first = store.enqueue(identity("A")).run
    store.enqueue(identity("B"))
    at = clock.advance(30)
    promoted = store.promote_oldest()
    assert promoted is not None
    assert promoted.id == first.id
    assert promoted.status is RunStatus.PREPARING
    assert promoted.preparing_started_at == at
    assert promoted.progress_changed_at == at
    assert promoted.created_at == first.created_at
    assert store.get_run(promoted.id) == promoted


# P2


@pytest.mark.parametrize("active", [RunStatus.PREPARING, RunStatus.COLLECTING, RunStatus.SCORING])
def test_promote_with_an_active_run_returns_none_and_changes_nothing(store, active):
    run_in(store, active, "A")
    queued = store.enqueue(identity("B")).run
    assert store.promote_oldest() is None
    assert store.get_run(queued.id) == queued


def test_promote_after_the_active_run_ends_takes_the_next(store):
    active = run_in(store, RunStatus.SCORING, "A")
    queued = store.enqueue(identity("B")).run
    assert store.promote_oldest() is None
    assert store.transition(active, RunStatus.SCORING, RunStatus.COMPLETE)
    promoted = store.promote_oldest()
    assert promoted is not None and promoted.id == queued.id


# P3


def test_promote_with_nothing_queued_returns_none(store):
    assert store.promote_oldest() is None
    run_in(store, RunStatus.COMPLETE, "A")
    assert store.promote_oldest() is None


# P4 (PD8)


def test_two_threads_promoting_at_once_never_activate_two_runs(tmp_path, clock):
    path = tmp_path / "race.db"
    setup = Store(path, now=clock)
    setup.migrate()
    for iteration in range(50):
        a = setup.enqueue(identity(f"A{iteration}")).run.id
        b = setup.enqueue(identity(f"B{iteration}")).run.id
        barrier = threading.Barrier(2)
        results = []

        def worker():
            mine = Store(path, now=clock)
            barrier.wait()
            results.append(mine.promote_oldest())

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        winners = [r for r in results if r is not None]
        assert len(winners) == 1, f"iteration {iteration}: {results}"
        assert winners[0].id == a
        assert setup.get_run(b).status is RunStatus.QUEUED
        assert setup.transition(a, RunStatus.PREPARING, RunStatus.FAILED, failure_reason="next iteration")
        assert setup.cancel(b) is CancelResult.REMOVED


# C1


def test_cancel_removes_a_queued_run_and_its_id_is_not_reused(store):
    run = store.enqueue(identity("A")).run
    assert store.cancel(run.id) is CancelResult.REMOVED
    assert row(store, run.id) is None
    assert store.get_run(run.id) is None
    again = store.enqueue(identity("A")).run
    assert again.id > run.id


# C2


@pytest.mark.parametrize(
    "status",
    [
        RunStatus.PREPARING,
        RunStatus.COLLECTING,
        RunStatus.SCORING,
        RunStatus.COMPLETE,
        RunStatus.INCOMPLETE,
        RunStatus.FAILED,
    ],
)
def test_cancel_of_an_active_or_terminal_run_is_not_queued(store, status):
    run_id = run_in(store, status, "A")
    before = row(store, run_id)
    assert store.cancel(run_id) is CancelResult.NOT_QUEUED
    assert row(store, run_id) == before


# C3


def test_cancel_of_an_unknown_or_already_cancelled_run_is_not_found(store):
    assert store.cancel(999) is CancelResult.NOT_FOUND
    run = store.enqueue(identity("A")).run
    assert store.cancel(run.id) is CancelResult.REMOVED
    assert store.cancel(run.id) is CancelResult.NOT_FOUND


# C4


def test_cancel_after_a_promote_won_is_not_queued(store):
    run = store.enqueue(identity("A")).run
    assert store.promote_oldest() is not None
    assert store.cancel(run.id) is CancelResult.NOT_QUEUED
    assert store.get_run(run.id).status is RunStatus.PREPARING
