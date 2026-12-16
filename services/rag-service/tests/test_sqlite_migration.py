"""Registry migration tests (spec registry-namespace.md, T12-T19). Real SQLite files in tmp_path."""

from __future__ import annotations

import dataclasses
import logging
import sqlite3
import threading
from pathlib import Path

import pytest

from migration import sqlite_registry_v2
from migration.sqlite_registry_v2 import migrate_registry
from rag.core import config_reader
from rag.core.fingerprint import config_fingerprint, index_name

REPO_DIR = Path(__file__).resolve().parents[3]
PINNED = "c988179ffe06"

# Today's DDL, copied as a literal: the test must not depend on the code that created the file.
LEGACY_DDL = """
CREATE TABLE IF NOT EXISTS indexed_documents (
    hash TEXT PRIMARY KEY NOT NULL,
    filename TEXT NOT NULL,
    object_path TEXT NOT NULL,
    chunk_count INTEGER NOT NULL,
    indexed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
"""
LEGACY_ROWS = [
    ("a" * 64, "guide.pdf", "aa/bb/" + "a" * 64, 3, "2026-10-23T07:00:00+00:00"),
    ("b" * 64, "notes.md", "bb/cc/" + "b" * 64, 12, "2026-11-02 09:30:00"),  # the old CURRENT_TIMESTAMP format
]
WAL_ONLY_ROW = ("c" * 64, "late.txt", "cc/dd/" + "c" * 64, 1, "2026-12-01T00:00:00+00:00")
SELECT_ROWS = "SELECT hash, filename, object_path, chunk_count, indexed_at FROM indexed_documents ORDER BY hash"


def default_rag() -> config_reader.RagConfig:
    # The shared test config has another embedding model, so build the default recipe by hand.
    base = config_reader.load(REPO_DIR / "deploy" / "config.compose.toml").rag
    rag = dataclasses.replace(
        base,
        collection_prefix="pdf-fixed",
        chunk_size=1000,
        chunk_overlap=150,
        embedding_model="qwen3-embedding:4b",
        embedding_dim=2560,
        query_instruction="Given a question, retrieve passages from documents that answer it",
    )
    assert config_fingerprint(rag) == PINNED
    return rag


def make_legacy(db_dir: Path, rows=LEGACY_ROWS, name="pdf-fixed.db") -> sqlite3.Connection:
    """Returns the open connection: closing the last one would checkpoint the WAL away."""
    conn = sqlite3.connect(db_dir / name)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(LEGACY_DDL)
    conn.executemany("INSERT INTO indexed_documents VALUES (?, ?, ?, ?, ?)", rows)
    conn.commit()
    return conn


def registry_path(rag, db_dir: Path) -> Path:
    return db_dir / f"{index_name(rag)}.db"


def read(path: Path, sql: str):
    conn = sqlite3.connect(path)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def tables(path: Path) -> list[str]:
    return [r[0] for r in read(path, "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]


def user_version(path: Path) -> int:
    return read(path, "PRAGMA user_version")[0][0]


def expected_user_rows(rows):
    return [(h, "user", f, o, c, at) for (h, f, o, c, at) in sorted(rows)]


def test_t12_copies_every_legacy_row_as_user_and_leaves_the_legacy_file_alone(tmp_path):
    rag = default_rag()
    legacy = make_legacy(tmp_path)
    # One row that only lives in the WAL, as if its writer was killed before a checkpoint.
    legacy.execute("INSERT INTO indexed_documents VALUES (?, ?, ?, ?, ?)", WAL_ONLY_ROW)
    legacy.commit()
    all_rows = [*LEGACY_ROWS, WAL_ONLY_ROW]
    legacy_before = read(tmp_path / "pdf-fixed.db", SELECT_ROWS)
    try:
        migrate_registry(rag, tmp_path)
    finally:
        legacy.close()
    new = registry_path(rag, tmp_path)
    assert read(
        new, "SELECT hash, namespace, filename, object_path, chunk_count, indexed_at "
        "FROM indexed_documents ORDER BY hash"
    ) == expected_user_rows(all_rows)
    assert read(tmp_path / "pdf-fixed.db", SELECT_ROWS) == legacy_before
    assert tables(new) == ["indexed_documents", "ingest_failures"]
    assert user_version(new) == 1


def test_t13_a_second_run_changes_nothing_and_a_cleared_namespace_stays_cleared(tmp_path):
    rag = default_rag()
    legacy = make_legacy(tmp_path)
    try:
        migrate_registry(rag, tmp_path)
        new = registry_path(rag, tmp_path)
        first = read(new, "SELECT * FROM indexed_documents ORDER BY hash")
        migrate_registry(rag, tmp_path)
        assert read(new, "SELECT * FROM indexed_documents ORDER BY hash") == first
        conn = sqlite3.connect(new)
        conn.execute("DELETE FROM indexed_documents WHERE namespace = 'user'")
        conn.commit()
        conn.close()
        migrate_registry(rag, tmp_path)
    finally:
        legacy.close()
    assert read(new, "SELECT COUNT(*) FROM indexed_documents") == [(0,)]


def test_t14_another_fingerprint_does_not_inherit_the_legacy_rows(tmp_path):
    rag = dataclasses.replace(default_rag(), chunk_size=500)
    assert config_fingerprint(rag) != PINNED
    legacy = make_legacy(tmp_path)
    try:
        migrate_registry(rag, tmp_path)
    finally:
        legacy.close()
    new = registry_path(rag, tmp_path)
    assert new.name != "pdf-fixed.db"
    assert read(new, "SELECT COUNT(*) FROM indexed_documents") == [(0,)]
    assert user_version(new) == 1


def test_t15_a_failure_before_commit_leaves_no_tables_and_the_next_run_completes(tmp_path, monkeypatch):
    rag = default_rag()
    legacy = make_legacy(tmp_path)
    try:
        def boom(*args, **kwargs):
            raise RuntimeError("injected: dies after the copy, before the commit")

        monkeypatch.setattr(sqlite_registry_v2, "verify_copy", boom)
        with pytest.raises(RuntimeError, match="injected"):
            migrate_registry(rag, tmp_path)
        new = registry_path(rag, tmp_path)
        assert tables(new) == []
        assert user_version(new) == 0

        monkeypatch.undo()
        migrate_registry(rag, tmp_path)
    finally:
        legacy.close()
    assert user_version(new) == 1
    assert read(new, "SELECT COUNT(*) FROM indexed_documents") == [(len(LEGACY_ROWS),)]


def test_t16_a_fresh_install_gets_empty_tables_and_no_legacy_file(tmp_path):
    rag = default_rag()
    migrate_registry(rag, tmp_path)
    new = registry_path(rag, tmp_path)
    assert tables(new) == ["indexed_documents", "ingest_failures"]
    assert read(new, "SELECT COUNT(*) FROM indexed_documents") == [(0,)]
    assert user_version(new) == 1
    assert not (tmp_path / "pdf-fixed.db").exists()


def test_t17_a_legacy_file_without_the_table_copies_nothing(tmp_path):
    rag = default_rag()
    other = sqlite3.connect(tmp_path / "pdf-fixed.db")
    other.execute("CREATE TABLE unrelated (x)")
    other.commit()
    other.close()
    migrate_registry(rag, tmp_path)
    new = registry_path(rag, tmp_path)
    assert read(new, "SELECT COUNT(*) FROM indexed_documents") == [(0,)]
    assert user_version(new) == 1


def test_t17_a_legacy_table_with_unexpected_columns_fails_and_commits_nothing(tmp_path):
    rag = default_rag()
    old = sqlite3.connect(tmp_path / "pdf-fixed.db")
    old.execute(
        "CREATE TABLE indexed_documents (hash_id TEXT PRIMARY KEY, object_path TEXT, "
        "chunk_count INTEGER, indexed_at TIMESTAMP)"
    )
    old.commit()
    old.close()
    with pytest.raises(RuntimeError, match="delete"):
        migrate_registry(rag, tmp_path)
    new = registry_path(rag, tmp_path)
    assert tables(new) == []
    assert user_version(new) == 0


def test_t18_an_unknown_user_version_fails_and_names_the_file(tmp_path):
    rag = default_rag()
    new = registry_path(rag, tmp_path)
    conn = sqlite3.connect(new)
    conn.execute("PRAGMA user_version = 7")
    conn.commit()
    conn.close()
    with pytest.raises(RuntimeError) as excinfo:
        migrate_registry(rag, tmp_path)
    assert new.name in str(excinfo.value)
    assert tables(new) == []


def test_t19_two_concurrent_runs_both_succeed_and_copy_once(tmp_path, caplog):
    rag = default_rag()
    legacy = make_legacy(tmp_path)
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def run():
        try:
            barrier.wait()
            migrate_registry(rag, tmp_path)
        except BaseException as exc:  # noqa: BLE001 - reported to the main thread
            errors.append(exc)

    caplog.set_level(logging.INFO, logger="migration.sqlite_registry_v2")
    try:
        threads = [threading.Thread(target=run) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:
        legacy.close()
    assert errors == []
    new = registry_path(rag, tmp_path)
    assert read(new, "SELECT COUNT(*) FROM indexed_documents") == [(len(LEGACY_ROWS),)]
    copied = [r for r in caplog.records if "copied" in r.getMessage()]
    assert len(copied) == 1


def test_the_migration_does_not_import_transformers():
    source = Path(sqlite_registry_v2.__file__).read_text()
    assert "transformers" not in source
