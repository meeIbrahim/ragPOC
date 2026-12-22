import sqlite3
from datetime import UTC, datetime

import pytest

from analytics.store.migrate import load_migrations, migrate
from analytics.store.models import SchemaTooNew, StoreError

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


def write(folder, files):
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (folder / name).write_text(text, encoding="utf-8")
    return folder


def tables(path):
    conn = sqlite3.connect(path)
    try:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    finally:
        conn.close()


def versions(path):
    conn = sqlite3.connect(path)
    try:
        return [r[0] for r in conn.execute("SELECT version FROM schema_version ORDER BY version")]
    finally:
        conn.close()


def schema_dump(path):
    conn = sqlite3.connect(path)
    try:
        return sorted(conn.execute("SELECT type, name, sql FROM sqlite_master").fetchall(), key=str)
    finally:
        conn.close()


GOOD = {
    "0001_a.sql": "-- first table; a comment with a semicolon\nCREATE TABLE a (x INTEGER);\n",
    "0002_b.sql": "CREATE TABLE b (\n    y TEXT\n);\nCREATE INDEX idx_b_y ON b(y);\n",
    "0003_c.sql": "CREATE TABLE c (z INTEGER);\n",
    "__init__.py": "",
    "README.txt": "not a migration",
}


def test_applies_every_file_in_order_and_records_versions(tmp_path):
    source = write(tmp_path / "migs", GOOD)
    db = tmp_path / "analytics.db"
    assert migrate(db, source=source, now=lambda: NOW) == 3
    assert {"a", "b", "c", "schema_version"} <= tables(db)
    assert versions(db) == [1, 2, 3]


# M2 (fixture set)


def test_second_run_is_a_no_op(tmp_path):
    source = write(tmp_path / "migs", GOOD)
    db = tmp_path / "analytics.db"
    migrate(db, source=source, now=lambda: NOW)
    before = schema_dump(db)
    assert migrate(db, source=source, now=lambda: NOW) == 3
    assert schema_dump(db) == before
    assert versions(db) == [1, 2, 3]


def test_applied_at_comes_from_the_clock(tmp_path):
    source = write(tmp_path / "migs", {"0001_a.sql": "CREATE TABLE a (x INTEGER);"})
    db = tmp_path / "analytics.db"
    migrate(db, source=source, now=lambda: NOW)
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT applied_at FROM schema_version").fetchone()[0] == "2026-12-22T12:00:00.000000Z"
    conn.close()


# M3


def test_crash_mid_migration_leaves_earlier_files_and_none_of_the_broken_one(tmp_path):
    broken = dict(GOOD)
    broken["0003_c.sql"] = "CREATE TABLE c (z INTEGER);\nCREATE TABLE nope (;\n"
    source = write(tmp_path / "migs", broken)
    db = tmp_path / "analytics.db"
    with pytest.raises(StoreError, match="0003_c.sql"):
        migrate(db, source=source, now=lambda: NOW)
    assert {"a", "b"} <= tables(db)
    assert "c" not in tables(db)  # the first statement of the failed file was rolled back too
    assert versions(db) == [1, 2]

    write(tmp_path / "migs", {"0003_c.sql": GOOD["0003_c.sql"]})
    assert migrate(db, source=source, now=lambda: NOW) == 3
    assert "c" in tables(db)


# M4


def test_database_newer_than_code_is_refused_without_changes(tmp_path):
    source = write(tmp_path / "migs", GOOD)
    db = tmp_path / "analytics.db"
    migrate(db, source=source, now=lambda: NOW)
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO schema_version (version, applied_at) VALUES (4, 'x')")
    conn.commit()
    conn.close()
    before = schema_dump(db)
    with pytest.raises(SchemaTooNew, match="4"):
        migrate(db, source=source, now=lambda: NOW)
    assert schema_dump(db) == before


# M5


@pytest.mark.parametrize(
    "files",
    [
        {"0001_a.sql": "CREATE TABLE a (x INTEGER);", "0003_c.sql": "CREATE TABLE c (z INTEGER);"},
        {"0001_a.sql": "CREATE TABLE a (x INTEGER);", "0001_b.sql": "CREATE TABLE b (y INTEGER);"},
        {"0002_b.sql": "CREATE TABLE b (y INTEGER);"},
    ],
    ids=["gap", "duplicate", "does-not-start-at-1"],
)
def test_bad_numbering_fails_before_any_sql(tmp_path, files):
    source = write(tmp_path / "migs", files)
    db = tmp_path / "analytics.db"
    with pytest.raises(StoreError, match="numbered"):
        migrate(db, source=source, now=lambda: NOW)
    assert not db.exists()


def test_unterminated_statement_fails_at_load(tmp_path):
    source = write(tmp_path / "migs", {"0001_a.sql": "CREATE TABLE a (x INTEGER);\nCREATE TABLE b (y INTEGER)\n"})
    with pytest.raises(StoreError, match="0001_a.sql"):
        load_migrations(source)


def test_load_splits_statements_and_skips_comment_only_text(tmp_path):
    source = write(tmp_path / "migs", GOOD)
    loaded = load_migrations(source)
    assert [(m.version, m.name) for m in loaded] == [(1, "0001_a.sql"), (2, "0002_b.sql"), (3, "0003_c.sql")]
    assert len(loaded[0].statements) == 1
    assert len(loaded[1].statements) == 2


@pytest.mark.parametrize("name", ["0004_Add_Index.sql", "0004-add.sql", "00004_add.sql", "4_add.sql"])
def test_misnamed_sql_file_fails_at_load_instead_of_being_skipped(tmp_path, name):
    files = dict(GOOD)
    files[name] = "CREATE TABLE d (w INTEGER);"
    source = write(tmp_path / "migs", files)
    with pytest.raises(StoreError, match="not a migration name"):
        load_migrations(source)
