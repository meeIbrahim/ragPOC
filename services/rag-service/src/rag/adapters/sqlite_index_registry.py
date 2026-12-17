"""IndexRegistry over the indexed_documents table (PRD 5.2): a row means fully indexed in that namespace."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from rag.db.sqlite_manager import BUSY_TIMEOUT_MS, SQLiteManager
from rag.ports import DependencyUnavailable, DocumentState, DocumentStatus, IndexedDocument, IngestFailure
from rag.transport.status_event import Namespace, Reason

# The PRAGMA user_version of a migrated registry file. The migration sets it in the same
# transaction as the tables, so a half-migrated file is never at this version.
SCHEMA_VERSION = 1


def _read_only_uri(path: Path) -> str:
    return f"{path.as_uri()}?mode=ro"


def _is_migrated(path: Path) -> bool:
    if not path.exists():
        return False
    conn = sqlite3.connect(_read_only_uri(path), uri=True)
    try:
        return conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    finally:
        conn.close()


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
        return _is_migrated(self.path)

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


class SqliteRegistryReader:
    """The server's view of the registry: a separate class with no write method, and every
    connection is mode=ro, so it can never create the file or a row. A WAL reader still needs
    the -shm file, so the volume it sits on stays read-write."""

    def __init__(self, name: str, db_dir: str | os.PathLike[str]) -> None:
        self._name = name
        self._db_dir = db_dir

    @property
    def path(self) -> Path:
        return Path(self._db_dir) / f"{self._name}.db"

    def is_migrated(self) -> bool:
        return _is_migrated(self.path)

    def states(self, namespace: Namespace, hashes: Sequence[str]) -> list[DocumentState]:
        unique = list(dict.fromkeys(hashes))
        marks = ",".join("?" * len(unique))
        try:
            conn = sqlite3.connect(_read_only_uri(self.path), uri=True, timeout=BUSY_TIMEOUT_MS / 1000)
            try:
                # One read transaction for both tables, so "INDEXED wins" is decided on a single
                # snapshot. No journal_mode pragma: that would try to write.
                conn.isolation_level = None
                conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
                conn.execute("BEGIN")
                indexed = {
                    row[0]
                    for row in conn.execute(
                        f"SELECT hash FROM indexed_documents WHERE namespace = ? AND hash IN ({marks})",
                        (namespace.value, *unique),
                    )
                }
                failures = {
                    row[0]: row[1:]
                    for row in conn.execute(
                        "SELECT hash, attempts, reason, retryable FROM ingest_failures "
                        f"WHERE namespace = ? AND hash IN ({marks})",
                        (namespace.value, *unique),
                    )
                }
                conn.execute("COMMIT")
            finally:
                conn.close()
        except sqlite3.Error as exc:
            # The type name only: a message could carry a hash or a path.
            raise DependencyUnavailable("registry", type(exc).__name__) from exc
        try:
            return [_state(hash, indexed, failures) for hash in hashes]
        except ValueError as exc:
            # A reason this code does not know, written by a newer consumer: not a server bug.
            raise DependencyUnavailable("registry", "UnknownReason") from exc


def _state(hash: str, indexed: set[str], failures: dict[str, tuple[int, str, int]]) -> DocumentState:
    if hash in indexed:
        return DocumentState(hash, DocumentStatus.INDEXED)
    if hash in failures:
        attempts, reason, retryable = failures[hash]
        return DocumentState(hash, DocumentStatus.FAILED, attempts, Reason(reason), bool(retryable))
    return DocumentState(hash, DocumentStatus.NOT_INDEXED)
