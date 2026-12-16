"""IndexRegistry over the indexed_documents table (PRD 5.2): a row means fully indexed in that namespace."""

from __future__ import annotations

import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from rag.db.sqlite_manager import SQLiteManager
from rag.ports import IndexedDocument, IngestFailure
from rag.transport.status_event import Namespace, Reason

# The PRAGMA user_version of a migrated registry file. The migration sets it in the same
# transaction as the tables, so a half-migrated file is never at this version.
SCHEMA_VERSION = 1


class SqliteIndexRegistry:
    def __init__(self, name: str, db_dir: str | os.PathLike[str]) -> None:
        self._name = name
        self._db_dir = db_dir

    @property
    def path(self) -> Path:
        return Path(self._db_dir) / f"{self._name}.db"

    def is_migrated(self) -> bool:
        """Read-only: unlike _connect() it creates neither the file nor the tables, so a process
        that was not migrated can say so without leaving a file behind."""
        if not self.path.exists():
            return False
        conn = sqlite3.connect(f"{self.path.as_uri()}?mode=ro", uri=True)
        try:
            return conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        finally:
            conn.close()

    def _connect(self) -> SQLiteManager:
        return SQLiteManager(self._name, self._db_dir)

    def exists(self, hash: str, namespace: Namespace) -> bool:
        with self._connect() as conn:
            return (
                conn.execute(
                    "SELECT 1 FROM indexed_documents WHERE hash = ? AND namespace = ?", (hash, namespace.value)
                ).fetchone()
                is not None
            )

    def register(self, document: IndexedDocument) -> None:
        if document.indexed_at.tzinfo is None:
            raise ValueError("indexed_at must be timezone-aware")
        with self._connect() as conn:
            # Two jobs for the same hash can both finish (a reclaimed entry racing a slow one);
            # the first row wins and both report INDEXED.
            conn.execute(
                "INSERT INTO indexed_documents (hash, namespace, filename, object_path, chunk_count, indexed_at) "
                "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(hash, namespace) DO NOTHING",
                (
                    document.hash,
                    document.namespace.value,
                    document.filename,
                    document.object_path,
                    document.chunk_count,
                    document.indexed_at.astimezone(UTC).isoformat(),
                ),
            )

    def record_failure(self, failure: IngestFailure) -> None:
        if failure.failed_at.tzinfo is None:
            raise ValueError("failed_at must be timezone-aware")
        with self._connect() as conn:
            # One statement, so two processes cannot interleave a read and a write. The WHERE
            # keeps a late failure of an older attempt from replacing a newer one; an equal
            # attempt replaces, because a redelivered attempt reports its latest result.
            conn.execute(
                "INSERT INTO ingest_failures (hash, namespace, attempts, reason, retryable, failed_at) "
                "VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (hash, namespace) DO UPDATE SET "
                "attempts = excluded.attempts, reason = excluded.reason, "
                "retryable = excluded.retryable, failed_at = excluded.failed_at "
                "WHERE excluded.attempts >= ingest_failures.attempts",
                (
                    failure.hash,
                    failure.namespace.value,
                    failure.attempts,
                    failure.reason.value,
                    int(failure.retryable),
                    failure.failed_at.astimezone(UTC).isoformat(),
                ),
            )

    def failure(self, hash: str, namespace: Namespace) -> IngestFailure | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT attempts, reason, retryable, failed_at FROM ingest_failures WHERE hash = ? AND namespace = ?",
                (hash, namespace.value),
            ).fetchone()
        if row is None:
            return None
        attempts, reason, retryable, failed_at = row
        return IngestFailure(hash, namespace, attempts, Reason(reason), bool(retryable), datetime.fromisoformat(failed_at))

    def count(self, namespace: Namespace) -> int:
        with self._connect() as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM indexed_documents WHERE namespace = ?", (namespace.value,)
            ).fetchone()[0]

    def clear(self, namespace: Namespace) -> None:
        with self._connect() as conn:
            # Both tables in one transaction: a failure row left behind would report FAILED after a
            # reset, and would reject the next attempt, which starts again from 0.
            conn.execute("DELETE FROM indexed_documents WHERE namespace = ?", (namespace.value,))
            conn.execute("DELETE FROM ingest_failures WHERE namespace = ?", (namespace.value,))
