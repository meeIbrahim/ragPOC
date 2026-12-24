import itertools

import pytest
from store.store_helpers import identity, row, run_in

import analytics.store.repository as repository
from analytics.store import IllegalTransition, RunStatus, Store
from analytics.store.models import LEGAL_EDGES

# T1


def test_full_path_sets_the_side_columns(store, clock):
    run_id = run_in(store, RunStatus.PREPARING)
    indexed_at = clock.advance(60)
    assert store.transition(run_id, RunStatus.PREPARING, RunStatus.COLLECTING)
    clock.advance(10)
    assert store.transition(run_id, RunStatus.COLLECTING, RunStatus.SCORING)
    done_at = clock.advance(1)
    assert store.transition(run_id, RunStatus.SCORING, RunStatus.COMPLETE)
    run = store.get_run(run_id)
    assert run.status is RunStatus.COMPLETE
    assert run.all_indexed_at == indexed_at
    assert run.finished_at == done_at
    assert run.failure_reason is None


def test_incomplete_stores_its_reason(store):
    run_id = run_in(store, RunStatus.SCORING)
    assert store.transition(run_id, RunStatus.SCORING, RunStatus.INCOMPLETE, failure_reason="2/25 queries errored")
    run = store.get_run(run_id)
    assert run.status is RunStatus.INCOMPLETE
    assert run.failure_reason == "2/25 queries errored"
    assert run.finished_at is not None


# T2


def test_stale_transition_returns_false_and_keeps_the_newer_state(store):
    run_id = run_in(store, RunStatus.COLLECTING)
    before = row(store, run_id)
    assert store.transition(run_id, RunStatus.PREPARING, RunStatus.FAILED, failure_reason="stale") is False
    assert row(store, run_id) == before


def test_transition_of_an_unknown_run_returns_false(store):
    assert store.transition(999, RunStatus.PREPARING, RunStatus.COLLECTING) is False


# T3


ILLEGAL = [
    (old, new)
    for old, new in itertools.product(RunStatus, RunStatus)
    if (old, new) not in LEGAL_EDGES
]


@pytest.mark.parametrize(("old", "new"), ILLEGAL, ids=[f"{o.value}->{n.value}" for o, n in ILLEGAL])
def test_illegal_edges_raise_before_any_sql(tmp_path, monkeypatch, old, new):
    def no_sql(path):
        raise AssertionError("illegal transition reached the database")

    monkeypatch.setattr(repository, "connect", no_sql)
    store = Store(tmp_path / "never.db")
    reason = "x" if new in (RunStatus.FAILED, RunStatus.INCOMPLETE) else None
    with pytest.raises(IllegalTransition, match=f"{old.value} -> {new.value}"):
        store.transition(1, old, new, failure_reason=reason)


def test_queued_to_preparing_goes_through_promote_only(store):
    run = store.enqueue(identity("A")).run
    with pytest.raises(IllegalTransition, match="promote_oldest"):
        store.transition(run.id, RunStatus.QUEUED, RunStatus.PREPARING)
    assert store.get_run(run.id).status is RunStatus.QUEUED


# T4


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (RunStatus.PREPARING, RunStatus.FAILED),
        (RunStatus.SCORING, RunStatus.INCOMPLETE),
        (RunStatus.SCORING, RunStatus.FAILED),
    ],
)
def test_failure_targets_require_a_reason(store, old, new):
    with pytest.raises(ValueError, match="failure_reason"):
        store.transition(1, old, new)
    with pytest.raises(ValueError, match="failure_reason"):
        store.transition(1, old, new, failure_reason="")


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (RunStatus.PREPARING, RunStatus.COLLECTING),
        (RunStatus.COLLECTING, RunStatus.SCORING),
        (RunStatus.SCORING, RunStatus.COMPLETE),
    ],
)
def test_other_targets_forbid_a_reason(store, old, new):
    with pytest.raises(ValueError, match="failure_reason"):
        store.transition(1, old, new, failure_reason="boom")


# T5


def test_preparing_to_failed_sets_reason_and_finished_but_not_all_indexed(store, clock):
    run_id = run_in(store, RunStatus.PREPARING)
    at = clock.advance(420)
    assert store.transition(
        run_id, RunStatus.PREPARING, RunStatus.FAILED, failure_reason="readiness timeout after 7 min"
    )
    run = store.get_run(run_id)
    assert run.status is RunStatus.FAILED
    assert run.failure_reason == "readiness timeout after 7 min"
    assert run.finished_at == at
    assert run.all_indexed_at is None


def test_collecting_to_failed(store):
    run_id = run_in(store, RunStatus.COLLECTING)
    assert store.transition(
        run_id, RunStatus.COLLECTING, RunStatus.FAILED, failure_reason="recipe unreachable during COLLECTING"
    )
    assert store.get_run(run_id).status is RunStatus.FAILED


# epic 3 #7 S1 (D2)


def test_scoring_to_failed_sets_reason_and_finished(store, clock):
    run_id = run_in(store, RunStatus.SCORING)
    at = clock.advance(5)
    assert store.transition(
        run_id, RunStatus.SCORING, RunStatus.FAILED, failure_reason="golden set changed since enqueue: v1 -> v2"
    )
    run = store.get_run(run_id)
    assert run.status is RunStatus.FAILED
    assert run.failure_reason == "golden set changed since enqueue: v1 -> v2"
    assert run.finished_at == at


# R1


def test_set_progress_stores_counts_and_moves_the_timer_on_progress(store, clock):
    run_id = run_in(store, RunStatus.PREPARING)
    first = clock.advance(10)
    assert store.set_progress(run_id, 2, 4)
    run = store.get_run(run_id)
    assert (run.progress_indexed, run.progress_total, run.progress_changed_at) == (2, 4, first)
    second = clock.advance(10)
    assert store.set_progress(run_id, 3, 4)
    run = store.get_run(run_id)
    assert (run.progress_indexed, run.progress_changed_at) == (3, second)


def test_first_progress_report_of_zero_records_counts_and_keeps_the_promote_time(store, clock):
    run_id = run_in(store, RunStatus.PREPARING)
    promoted_at = store.get_run(run_id).progress_changed_at
    clock.advance(10)
    assert store.set_progress(run_id, 0, 4)
    run = store.get_run(run_id)
    assert (run.progress_indexed, run.progress_total, run.progress_changed_at) == (0, 4, promoted_at)


# R2


def test_mark_first_xadd_keeps_the_first_time(store, clock):
    run_id = run_in(store, RunStatus.PREPARING)
    first = clock.advance(1)
    assert store.mark_first_xadd(run_id)
    clock.advance(300)
    assert store.mark_first_xadd(run_id)
    assert store.get_run(run_id).first_xadd_at == first


# R3 (Decision 18)


def test_poll_without_progress_does_not_move_the_timer(store, clock):
    run_id = run_in(store, RunStatus.PREPARING)
    at = clock.advance(10)
    assert store.set_progress(run_id, 2, 4)
    clock.advance(200)
    assert store.set_progress(run_id, 2, 4)
    assert store.get_run(run_id).progress_changed_at == at


# R4


@pytest.mark.parametrize(
    "status",
    [RunStatus.QUEUED, RunStatus.COLLECTING, RunStatus.SCORING, RunStatus.COMPLETE, RunStatus.FAILED],
)
def test_preparing_only_writes_return_false_elsewhere(store, status):
    run_id = run_in(store, status)
    before = row(store, run_id)
    assert store.set_progress(run_id, 1, 4) is False
    assert store.record_fingerprint(run_id, "fp-1") is False
    assert store.mark_first_xadd(run_id) is False
    assert row(store, run_id) == before


@pytest.mark.parametrize(("indexed", "total"), [(5, 4), (-1, 4), (0, -1)])
def test_set_progress_rejects_impossible_counts(store, indexed, total):
    with pytest.raises(ValueError, match="progress"):
        store.set_progress(1, indexed, total)


def test_record_fingerprint_on_preparing(store):
    run_id = run_in(store, RunStatus.PREPARING)
    assert store.record_fingerprint(run_id, "fp-abc")
    assert store.get_run(run_id).fingerprint == "fp-abc"


# R5


def test_timers_progress_and_fingerprint_survive_a_restart(store, clock):
    run_id = run_in(store, RunStatus.PREPARING)
    clock.advance(5)
    store.record_fingerprint(run_id, "fp-abc")
    store.mark_first_xadd(run_id)
    clock.advance(5)
    store.set_progress(run_id, 1, 4)
    before = store.get_run(run_id)
    reopened = Store(store.path, now=clock)
    assert reopened.migrate() == 3
    after = reopened.get_run(run_id)
    assert after == before
    assert (after.fingerprint, after.progress_indexed, after.progress_total) == ("fp-abc", 1, 4)
    assert after.preparing_started_at is not None and after.first_xadd_at is not None


def test_a_lower_indexed_count_neither_lowers_progress_nor_counts_as_progress_later(store, clock):
    run_id = run_in(store, RunStatus.PREPARING)
    at = clock.advance(10)
    assert store.set_progress(run_id, 3, 4)
    clock.advance(10)
    assert store.set_progress(run_id, 2, 4)
    clock.advance(10)
    assert store.set_progress(run_id, 3, 4)
    run = store.get_run(run_id)
    assert (run.progress_indexed, run.progress_changed_at) == (3, at)


def test_a_naive_clock_is_refused_on_write(tmp_path):
    from datetime import datetime

    naive = Store(tmp_path / "n.db", now=lambda: datetime(2026, 1, 1))
    with pytest.raises(ValueError, match="UTC"):
        naive.migrate()
    with pytest.raises(ValueError, match="UTC"):
        naive.enqueue(identity("A"))


def test_a_total_below_the_stored_high_water_is_a_value_error(store):
    run_id = run_in(store, RunStatus.PREPARING)
    assert store.set_progress(run_id, 3, 4)
    with pytest.raises(ValueError, match="progress"):
        store.set_progress(run_id, 2, 2)
    run = store.get_run(run_id)
    assert (run.progress_indexed, run.progress_total) == (3, 4)
