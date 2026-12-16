"""Registry schema v2 (spec registry-namespace.md): rows keyed on (hash, namespace), a failure
table, and the one-time copy of the legacy pdf-fixed.db rows as namespace=user.

The whole migration is one BEGIN IMMEDIATE transaction, and PRAGMA user_version is the marker, so
a half-migrated file is never at version 1.
"""

from __future__ import annotations

import logging
import os
import sqlite3
from pathlib import Path

from rag.adapters.sqlite_index_registry import SCHEMA_VERSION
from rag.core import config_reader
from rag.core.config_reader import RagConfig
from rag.core.fingerprint import config_fingerprint, index_name
from rag.db.sqlite_manager import SQLiteManager

logger = logging.getLogger(__name__)

# The fingerprint of the index that pdf-fixed.db describes. It names that old index and must
# never be updated to follow the config: any other fingerprint is a different, empty index, and
# copying rows into it would make every document look indexed (decision D1).
LEGACY_FINGERPRINT = "c988179ffe06"

_LEGACY_COLUMNS = {"hash", "filename", "object_path", "chunk_count", "indexed_at"}
_COPY_COLUMNS = "hash, filename, object_path, chunk_count, indexed_at"

_CREATE_TABLES = (
    """
    CREATE TABLE indexed_documents (
        hash        TEXT    NOT NULL,
        namespace   TEXT    NOT NULL CHECK (namespace IN ('user', 'eval')),
        filename    TEXT    NOT NULL,
        object_path TEXT    NOT NULL,
        chunk_count INTEGER NOT NULL,
        indexed_at  TEXT    NOT NULL,
        PRIMARY KEY (hash, namespace)
    )
    """,
    # reason has no CHECK: a new Reason would otherwise need a table rebuild.
    """
    CREATE TABLE ingest_failures (
        hash      TEXT    NOT NULL,
        namespace TEXT    NOT NULL CHECK (namespace IN ('user', 'eval')),
        attempts  INTEGER NOT NULL CHECK (attempts >= 0),
        reason    TEXT    NOT NULL,
        retryable INTEGER NOT NULL CHECK (retryable IN (0, 1)),
        failed_at TEXT    NOT NULL,
        PRIMARY KEY (hash, namespace)
    )
    """,
)


def migrate_registry(rag: RagConfig, db_dir: str | os.PathLike[str]) -> None:
    fingerprint = config_fingerprint(rag)
    with SQLiteManager(index_name(rag), db_dir) as conn:
        # Take the write lock before reading the version: a second run then waits here and sees
        # version 1 instead of racing the first.
        conn.execute("BEGIN IMMEDIATE")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        path = _main_file(conn)
        if version == SCHEMA_VERSION:
            logger.info("registry %s is already at version %d", path, version)
            return
        if version != 0:
            raise RuntimeError(f"registry {path} has user_version {version}; this code expects 0 or {SCHEMA_VERSION}")

        for statement in _CREATE_TABLES:
            conn.execute(statement)
        legacy_path = Path(db_dir) / f"{rag.collection_prefix}.db"
        if fingerprint != LEGACY_FINGERPRINT:
            rows: list[tuple] = []
            outcome = f"legacy file skipped: fingerprint {fingerprint} is not {LEGACY_FINGERPRINT}"
        elif not legacy_path.exists():
            rows = []
            outcome = "no legacy file"
        else:
            rows = _legacy_rows(legacy_path)
            outcome = f"copied {len(rows)} rows from {legacy_path}"
        conn.executemany(
            "INSERT INTO indexed_documents (hash, namespace, filename, object_path, chunk_count, indexed_at) "
            "VALUES (?, 'user', ?, ?, ?, ?)",
            rows,
        )
        verify_copy(conn, rows)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    logger.info("registry %s migrated: %s", path, outcome)


def _main_file(conn: sqlite3.Connection) -> str:
    return conn.execute("PRAGMA database_list").fetchone()[2]


def _legacy_rows(legacy_path: Path) -> list[tuple]:
    # mode=ro: the main file is never changed, and a missing one is an error, not a new file. SQLite
    # may leave empty -shm and -wal sidecars beside a WAL-mode file; they are harmless. Not
    # immutable=1: it would ignore rows that only live in the WAL.
    conn = sqlite3.connect(f"{legacy_path.as_uri()}?mode=ro", uri=True)
    try:
        existing = {row[1] for row in conn.execute("PRAGMA table_info(indexed_documents)")}
        if not existing:
            return []
        if existing != _LEGACY_COLUMNS:
            raise RuntimeError(
                f"indexed_documents in {legacy_path} has the old schema (columns {sorted(existing)}); "
                f"delete {legacy_path} and run the migration again. It was only ever written by "
                "the retired Phase 0 prototype."
            )
        return conn.execute(f"SELECT {_COPY_COLUMNS} FROM indexed_documents ORDER BY hash").fetchall()
    finally:
        conn.close()


def verify_copy(conn: sqlite3.Connection, rows: list[tuple]) -> None:
    # Also the failure-injection seam for the "dies before commit" test.
    (copied,) = conn.execute("SELECT COUNT(*) FROM indexed_documents WHERE namespace = 'user'").fetchone()
    if copied != len(rows):
        raise RuntimeError(f"registry copy has {copied} rows for {len(rows)} legacy rows; nothing was committed")


class SqliteRegistry:
    desc = "Migrate SQLite registry to (hash, namespace)"

    def run(self) -> None:
        config = config_reader.get_config()
        migrate_registry(config.rag, config.sqlite.dir)
