import sqlite3

from analytics.store.db import BUSY_TIMEOUT_MS, connect


def test_connect_creates_the_parent_directory(tmp_path):
    path = tmp_path / "nested" / "dir" / "analytics.db"
    conn = connect(path)
    conn.close()
    assert path.exists()


def test_connect_uses_wal_and_busy_timeout(tmp_path):
    conn = connect(tmp_path / "a.db")
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == BUSY_TIMEOUT_MS == 5000
    finally:
        conn.close()


def test_connect_is_autocommit_so_transactions_are_explicit(tmp_path):
    path = tmp_path / "a.db"
    conn = connect(path)
    try:
        assert conn.isolation_level is None
        conn.execute("CREATE TABLE t (x INTEGER)")
        conn.execute("INSERT INTO t VALUES (1)")
        assert not conn.in_transaction
        other = sqlite3.connect(path)
        assert other.execute("SELECT x FROM t").fetchall() == [(1,)]
        other.close()
    finally:
        conn.close()


def test_connect_returns_rows_addressable_by_name(tmp_path):
    conn = connect(tmp_path / "a.db")
    try:
        row = conn.execute("SELECT 1 AS one").fetchone()
        assert row["one"] == 1
    finally:
        conn.close()
