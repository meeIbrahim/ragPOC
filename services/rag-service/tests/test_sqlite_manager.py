"""Task 21: SQLiteManager."""

import sqlite3

import pytest

from rag.db.sqlite_manager import SQLiteManager


def test_creates_the_directory_and_uses_wal(tmp_path):
    target = tmp_path / "nested" / "dir"
    with SQLiteManager("pdf-fixed", str(target)) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
    assert (target / "pdf-fixed.db").exists()


def test_commits_on_success(tmp_path):
    with SQLiteManager("c", str(tmp_path)) as conn:
        conn.execute("CREATE TABLE t (x INTEGER)")
        conn.execute("INSERT INTO t VALUES (1)")
    with SQLiteManager("c", str(tmp_path)) as conn:
        assert conn.execute("SELECT x FROM t").fetchall() == [(1,)]


def test_rolls_back_when_the_block_raises(tmp_path):
    with SQLiteManager("c", str(tmp_path)) as conn:
        conn.execute("CREATE TABLE t (x INTEGER)")
    with pytest.raises(RuntimeError):
        with SQLiteManager("c", str(tmp_path)) as conn:
            conn.execute("INSERT INTO t VALUES (1)")
            raise RuntimeError("boom")
    with SQLiteManager("c", str(tmp_path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 0


def test_closes_the_connection(tmp_path):
    manager = SQLiteManager("c", str(tmp_path))
    with manager as conn:
        pass
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")


def test_separate_collections_use_separate_files(tmp_path):
    with SQLiteManager("a", str(tmp_path)) as conn:
        conn.execute("CREATE TABLE t (x)")
    with SQLiteManager("b", str(tmp_path)) as conn:
        assert conn.execute("SELECT name FROM sqlite_master WHERE name = 't'").fetchall() == []
