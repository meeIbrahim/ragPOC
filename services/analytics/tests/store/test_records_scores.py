import json
import sqlite3

import pytest
from store.store_helpers import raw, run_in

from analytics.store import RunStatus, ScoreRow

CONTEXTS = json.dumps([{"rank": 1, "text": "t", "doc_hash": "h", "score": 0.9}])


def count(store, table, run_id):
    conn = raw(store)
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE run_id = ?", (run_id,)).fetchone()[0]
    finally:
        conn.close()


# D1


def test_upsert_record_on_a_collecting_run_writes(store, clock):
    run_id = run_in(store, RunStatus.COLLECTING)
    at = clock.advance(2)
    assert store.upsert_record(run_id, "q-1", contexts_json=CONTEXTS, latency_ms=12.5)
    assert store.upsert_record(run_id, "q-2", error="INVALID_ARGUMENT: empty query", latency_ms=1.0)
    assert store.ok_question_ids(run_id) == {"q-1"}
    records = store.records(run_id)
    assert [r.question_id for r in records] == ["q-1", "q-2"]
    first = records[0]
    assert (first.contexts_json, first.error, first.latency_ms) == (CONTEXTS, None, 12.5)
    assert first.created_at == first.updated_at == at
    assert records[1].contexts_json is None and records[1].error.startswith("INVALID_ARGUMENT")


# D2


def test_second_upsert_replaces_an_error_and_keeps_created_at(store, clock):
    run_id = run_in(store, RunStatus.COLLECTING)
    first_at = clock.advance(1)
    store.upsert_record(run_id, "q-1", error="UNAVAILABLE", latency_ms=5000.0)
    second_at = clock.advance(60)
    assert store.upsert_record(run_id, "q-1", contexts_json=CONTEXTS, latency_ms=40.0)
    (record,) = store.records(run_id)
    assert (record.contexts_json, record.error, record.latency_ms) == (CONTEXTS, None, 40.0)
    assert record.created_at == first_at
    assert record.updated_at == second_at
    assert store.ok_question_ids(run_id) == {"q-1"}
    assert count(store, "record", run_id) == 1


# D3


@pytest.mark.parametrize(
    "status",
    [RunStatus.QUEUED, RunStatus.PREPARING, RunStatus.SCORING, RunStatus.COMPLETE, RunStatus.FAILED],
)
def test_upsert_record_outside_collecting_writes_nothing(store, status):
    run_id = run_in(store, status)
    assert store.upsert_record(run_id, "q-1", contexts_json=CONTEXTS, latency_ms=1.0) is False
    assert count(store, "record", run_id) == 0


def test_upsert_record_for_an_unknown_run_writes_nothing(store):
    assert store.upsert_record(999, "q-1", contexts_json=CONTEXTS, latency_ms=1.0) is False
    assert count(store, "record", 999) == 0


# D4


@pytest.mark.parametrize(("contexts_json", "error"), [(CONTEXTS, "UNAVAILABLE"), (None, None)], ids=["both", "neither"])
def test_upsert_record_needs_exactly_one_of_contexts_and_error(store, contexts_json, error):
    with pytest.raises(ValueError, match="exactly one"):
        store.upsert_record(1, "q-1", contexts_json=contexts_json, error=error, latency_ms=1.0)


# S1


def test_upsert_scores_on_a_scoring_run_writes_all_rows(store):
    run_id = run_in(store, RunStatus.SCORING)
    rows = [ScoreRow("q-1", '{"hit@5": 1}'), ScoreRow("q-2", '{"hit@5": 0}')]
    assert store.upsert_scores(run_id, "scorer-1", rows)
    assert store.scores(run_id, "scorer-1") == rows
    assert store.scores(run_id, "scorer-2") == []


# S2


def test_upsert_scores_twice_overwrites_without_duplicates(store):
    run_id = run_in(store, RunStatus.SCORING)
    store.upsert_scores(run_id, "scorer-1", [ScoreRow("q-1", '{"hit@5": 0}')])
    assert store.upsert_scores(run_id, "scorer-1", [ScoreRow("q-1", '{"hit@5": 1}')])
    assert store.scores(run_id, "scorer-1") == [ScoreRow("q-1", '{"hit@5": 1}')]
    assert count(store, "score", run_id) == 1


# S3


def test_rescore_of_a_complete_run_writes(store):
    run_id = run_in(store, RunStatus.COMPLETE)
    assert store.upsert_scores(run_id, "scorer-2", [ScoreRow("q-1", "{}")])
    assert store.scores(run_id, "scorer-2") == [ScoreRow("q-1", "{}")]


@pytest.mark.parametrize(
    "status",
    [RunStatus.QUEUED, RunStatus.PREPARING, RunStatus.COLLECTING, RunStatus.INCOMPLETE, RunStatus.FAILED],
)
def test_upsert_scores_on_other_statuses_writes_nothing(store, status):
    run_id = run_in(store, status)
    assert store.upsert_scores(run_id, "scorer-1", [ScoreRow("q-1", "{}")]) is False
    assert count(store, "score", run_id) == 0


# S4


def test_a_bad_row_mid_batch_writes_nothing_from_that_call(store):
    run_id = run_in(store, RunStatus.SCORING)
    store.upsert_scores(run_id, "scorer-1", [ScoreRow("q-0", '{"kept": true}')])
    rows = [ScoreRow("q-1", "{}"), ScoreRow("q-2", None), ScoreRow("q-3", "{}")]
    with pytest.raises(sqlite3.IntegrityError, match="NOT NULL"):
        store.upsert_scores(run_id, "scorer-1", rows)
    assert store.scores(run_id, "scorer-1") == [ScoreRow("q-0", '{"kept": true}')]


def test_rollback_after_sqlite_already_ended_the_transaction_keeps_the_real_error(store, monkeypatch):
    run_id = run_in(store, RunStatus.SCORING)

    def disk_full(self, conn, run_id):
        # SQLite rolls back on its own for some errors (SQLITE_FULL, IOERR, interrupt).
        conn.execute("ROLLBACK")
        raise sqlite3.OperationalError("database or disk is full")

    import analytics.store.repository as repository

    original = repository.Store._fence_scores
    monkeypatch.setattr(repository.Store, "_fence_scores", disk_full)
    with pytest.raises(sqlite3.OperationalError, match="disk is full"):
        store.upsert_scores(run_id, "v1", [ScoreRow("q-1", "{}")])
    monkeypatch.setattr(repository.Store, "_fence_scores", original)
    assert store.upsert_scores(run_id, "v1", [ScoreRow("q-1", "{}")])
