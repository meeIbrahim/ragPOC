import sqlite3

import pytest
from store.store_helpers import START, identity, raw, run_in

from analytics.store import RunStatus, Store, StoreError
from analytics.store.repository import ENQUEUE_ATTEMPTS


def queued_count(store, recipe_name="A"):
    conn = raw(store)
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM run WHERE recipe_name = ? AND status = 'QUEUED'", (recipe_name,)
        ).fetchone()[0]
    finally:
        conn.close()


def test_store_migrate_returns_the_schema_version(tmp_path, clock):
    assert Store(tmp_path / "x.db", now=clock).migrate() == 3


# E1


def test_enqueue_on_an_empty_store_creates_a_queued_run(store):
    result = store.enqueue(identity("A"))
    assert result.created is True
    run = result.run
    assert run.id == 1
    assert run.status is RunStatus.QUEUED
    assert (run.recipe_name, run.endpoint, run.golden_version, run.k) == ("A", "rag-server-a:50051", "v1", 10)
    assert run.created_at == START
    assert run.fingerprint is None and run.failure_reason is None
    assert run.preparing_started_at is None and run.progress_changed_at is None
    assert run.first_xadd_at is None and run.all_indexed_at is None and run.finished_at is None
    assert store.get_run(run.id) == run


# E2


def test_second_enqueue_returns_the_existing_queued_run(store, clock):
    first = store.enqueue(identity("A")).run
    clock.advance(5)
    second = store.enqueue(identity("A"))
    assert second.created is False
    assert second.run == first
    assert queued_count(store) == 1


def test_enqueue_for_another_recipe_queues_a_second_run(store):
    store.enqueue(identity("A"))
    other = store.enqueue(identity("B"))
    assert other.created is True and other.run.id == 2


# E3


def test_enqueue_with_a_different_identity_returns_the_existing_run_unchanged(store):
    first = store.enqueue(identity("A", golden_version="v1")).run
    again = store.enqueue(identity("A", golden_version="v2", corpus_hash="d" * 64))
    assert again.created is False
    assert again.run == first
    assert store.get_run(first.id).golden_version == "v1"


def test_enqueue_after_the_queued_run_was_promoted_queues_a_new_one(store):
    first = run_in(store, RunStatus.PREPARING, "A")
    again = store.enqueue(identity("A"))
    assert again.created is True and again.run.id != first


# E4


def test_queued_row_promoted_between_conflict_and_select_retries_the_insert(store, monkeypatch):
    first = store.enqueue(identity("A")).run
    original = Store._select_queued
    calls = []

    def promote_then_select(self, conn, recipe_name):
        if not calls:
            conn.execute(
                "UPDATE run SET status = 'PREPARING', preparing_started_at = created_at,"
                " progress_changed_at = created_at WHERE id = ?",
                (first.id,),
            )
        calls.append(recipe_name)
        return original(self, conn, recipe_name)

    monkeypatch.setattr(Store, "_select_queued", promote_then_select)
    result = store.enqueue(identity("A"))
    assert calls == ["A"]
    assert result.created is True
    assert result.run.id != first.id and result.run.status is RunStatus.QUEUED
    assert queued_count(store) == 1


# E5


def test_sub_race_on_every_attempt_gives_up_after_the_cap(store, monkeypatch):
    store.enqueue(identity("A"))
    calls = []

    def never_found(self, conn, recipe_name):
        calls.append(recipe_name)
        return None

    monkeypatch.setattr(Store, "_select_queued", never_found)
    with pytest.raises(StoreError, match="enqueue"):
        store.enqueue(identity("A"))
    assert ENQUEUE_ATTEMPTS == 3
    assert len(calls) == 3
    assert queued_count(store) == 1


# E6


def test_a_check_violation_is_not_treated_as_already_queued(store):
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        store.enqueue(identity("A", k=0))
    assert queued_count(store) == 0


def test_enqueue_commits_so_another_connection_sees_the_row(store):
    run = store.enqueue(identity("A")).run
    assert Store(store.path).get_run(run.id) == run
