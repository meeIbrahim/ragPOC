"""IndexRegistry over the indexed_documents table (PRD 5.2): a row means fully indexed in that namespace."""

from __future__ import annotations

import os
from datetime import UTC

from rag.db.sqlite_manager import SQLiteManager
from rag.ports import IndexedDocument
from rag.transport.status_event import Namespace

# The PRAGMA user_version of a migrated registry file. The migration sets it in the same
# transaction as the tables, so a half-migrated file is never at this version.
SCHEMA_VERSION = 1


class SqliteIndexRegistry:
    def __init__(self, name: str, db_dir: str | os.PathLike[str]) -> None:
        self._name = name
        self._db_dir = db_dir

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

    def count(self, namespace: Namespace) -> int:
        with self._connect() as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM indexed_documents WHERE namespace = ?", (namespace.value,)
            ).fetchone()[0]

    def clear(self, namespace: Namespace) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM indexed_documents WHERE namespace = ?", (namespace.value,))
