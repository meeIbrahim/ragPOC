"""Proves the database itself enforces the indexes and CHECKs, with raw SQL and no repository."""

import sqlite3
from datetime import UTC, datetime
from importlib.resources import files

import pytest

from analytics.store.migrate import default_source, migrate

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
TS = "2026-12-22T12:00:00.000000Z"


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "analytics.db"
    migrate(path, now=lambda: NOW)
    conn = sqlite3.connect(path, isolation_level=None)
    yield conn
    conn.close()


def run_row(**overrides):
    row = {
        "recipe_name": "A",
        "endpoint": "rag-server:50051",
        "golden_version": "v1",
        "corpus_hash": "c" * 64,
        "analytics_sha": "abc1234",
        "k": 10,
        "status": "QUEUED",
        "failure_reason": None,
        "created_at": TS,
        "preparing_started_at": None,
        "finished_at": None,
    }
    row.update(overrides)
    # Fill the columns the CHECKs tie to status, unless the test set them.
    if row["status"] != "QUEUED" and "preparing_started_at" not in overrides:
        row["preparing_started_at"] = TS
    if row["status"] in ("COMPLETE", "INCOMPLETE", "FAILED") and "finished_at" not in overrides:
        row["finished_at"] = TS
    if row["status"] in ("INCOMPLETE", "FAILED") and "failure_reason" not in overrides:
        row["failure_reason"] = "boom"
    return row


def insert_run(conn, **overrides):
    row = run_row(**overrides)
    columns = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    return conn.execute(f"INSERT INTO run ({columns}) VALUES ({marks})", tuple(row.values())).lastrowid


def objects(conn, kind):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = ?", (kind,))}


# M1, M2 (real files), M6


def test_migrate_creates_tables_and_indexes(tmp_path):
    path = tmp_path / "analytics.db"
    assert migrate(path, now=lambda: NOW) == 3
    conn = sqlite3.connect(path)
    assert {"run", "record", "score", "schema_version"} <= objects(conn, "table")
    assert {"one_active_run", "one_queued_per_recipe", "idx_run_recipe_name_status"} <= objects(conn, "index")
    conn.close()


def test_migrate_twice_on_the_real_files_is_a_no_op(tmp_path):
    path = tmp_path / "analytics.db"
    migrate(path, now=lambda: NOW)
    conn = sqlite3.connect(path)
    before = sorted(conn.execute("SELECT type, name, sql FROM sqlite_master").fetchall(), key=str)
    conn.close()
    assert migrate(path, now=lambda: NOW) == 3
    conn = sqlite3.connect(path)
    assert sorted(conn.execute("SELECT type, name, sql FROM sqlite_master").fetchall(), key=str) == before
    assert conn.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0] == 3
    conn.close()


def test_migrations_are_package_data():
    names = {entry.name for entry in default_source().iterdir()}
    assert {"0001_create_run.sql", "0002_create_record.sql", "0003_create_score.sql"} <= names
    assert default_source() == files("analytics.store.migrations")


# I1


@pytest.mark.parametrize("first", ["PREPARING", "COLLECTING", "SCORING"])
@pytest.mark.parametrize("second", ["PREPARING", "COLLECTING", "SCORING"])
def test_one_active_run_rejects_a_second_active_row(db, first, second):
    insert_run(db, recipe_name="A", status=first)
    with pytest.raises(sqlite3.IntegrityError, match=r"UNIQUE constraint failed: index 'one_active_run'"):
        insert_run(db, recipe_name="B", status=second)


@pytest.mark.parametrize("other", ["QUEUED", "COMPLETE", "INCOMPLETE", "FAILED"])
def test_one_active_run_accepts_queued_and_terminal_rows_alongside(db, other):
    insert_run(db, recipe_name="A", status="PREPARING")
    insert_run(db, recipe_name="B", status=other)
    insert_run(db, recipe_name="C", status="COMPLETE")


def test_one_active_run_rejects_promoting_a_second_row(db):
    insert_run(db, recipe_name="A", status="COLLECTING")
    queued = insert_run(db, recipe_name="B")
    with pytest.raises(sqlite3.IntegrityError, match="one_active_run"):
        db.execute(
            "UPDATE run SET status = 'PREPARING', preparing_started_at = ? WHERE id = ?", (TS, queued)
        )


# I2


def test_one_queued_per_recipe_rejects_a_second_queued_row(db):
    insert_run(db, recipe_name="A")
    with pytest.raises(sqlite3.IntegrityError, match=r"UNIQUE constraint failed: run\.recipe_name"):
        insert_run(db, recipe_name="A")


def test_one_queued_per_recipe_accepts_other_recipes_and_requeue_after_promotion(db):
    first = insert_run(db, recipe_name="A")
    insert_run(db, recipe_name="B")
    db.execute("UPDATE run SET status = 'PREPARING', preparing_started_at = ? WHERE id = ?", (TS, first))
    insert_run(db, recipe_name="A")
    assert db.execute("SELECT COUNT(*) FROM run WHERE recipe_name = 'A'").fetchone()[0] == 2


# I3 (run)


@pytest.mark.parametrize(
    "overrides",
    [
        {"status": "DONE"},
        {"status": "FAILED", "failure_reason": None},
        {"status": "INCOMPLETE", "failure_reason": None},
        {"status": "COMPLETE", "failure_reason": "boom"},
        {"status": "QUEUED", "failure_reason": "boom"},
        {"status": "COMPLETE", "finished_at": None},
        {"status": "PREPARING", "finished_at": TS},
        {"status": "PREPARING", "preparing_started_at": None},
        {"status": "QUEUED", "preparing_started_at": TS},
        {"k": 0},
        {"progress_indexed": 5, "progress_total": 4},
        {"progress_indexed": -1},
        {"recipe_name": None},
    ],
    ids=lambda o: ",".join(f"{k}={v}" for k, v in o.items()),
)
def test_run_checks_reject_inconsistent_rows(db, overrides):
    with pytest.raises(sqlite3.IntegrityError):
        insert_run(db, **overrides)


def test_run_accepts_a_consistent_row_of_every_status(db):
    for i, status in enumerate(["QUEUED", "COMPLETE", "INCOMPLETE", "FAILED", "PREPARING"]):
        insert_run(db, recipe_name=f"R{i}", status=status, progress_indexed=2, progress_total=4)


# I3 (record, score)


@pytest.mark.parametrize(
    ("contexts_json", "error"),
    [("[]", "UNAVAILABLE"), (None, None)],
    ids=["both", "neither"],
)
def test_record_requires_exactly_one_of_contexts_and_error(db, contexts_json, error):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO record (run_id, question_id, contexts_json, latency_ms, error, created_at, updated_at)"
            " VALUES (1, 'q-1', ?, 1.0, ?, ?, ?)",
            (contexts_json, error, TS, TS),
        )


def test_record_primary_key_and_negative_latency(db):
    insert = (
        "INSERT INTO record (run_id, question_id, contexts_json, latency_ms, error, created_at, updated_at)"
        " VALUES (1, 'q-1', '[]', ?, NULL, ?, ?)"
    )
    db.execute(insert, (1.0, TS, TS))
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        db.execute(insert, (1.0, TS, TS))
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        db.execute(insert.replace("'q-1'", "'q-2'"), (-1.0, TS, TS))


def test_score_is_unique_per_run_version_question(db):
    insert = (
        "INSERT INTO score (run_id, scorer_version, question_id, metrics_json, created_at)"
        " VALUES (1, ?, 'q-1', '{}', ?)"
    )
    db.execute(insert, ("v1", TS))
    db.execute(insert, ("v2", TS))
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        db.execute(insert, ("v1", TS))
