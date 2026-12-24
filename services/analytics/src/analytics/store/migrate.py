"""Forward-only migration runner.

Each `NNNN_*.sql` file is applied inside one BEGIN IMMEDIATE transaction together with its
schema_version row, so a crash leaves either the whole file applied or none of it. Never
executescript: it commits any open transaction before it runs, which would break that guarantee.
"""

import os
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from importlib.resources import files
from importlib.resources.abc import Traversable

from analytics.store.db import connect
from analytics.store.models import SchemaTooNew, StoreError, format_ts, utc_now

FILE_PATTERN = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    statements: tuple[str, ...]


def default_source() -> Traversable:
    return files("analytics.store.migrations")


def load_migrations(source: Traversable) -> list[Migration]:
    """Read and split every file, and check the numbering, before any SQL runs."""
    found: list[tuple[int, Traversable]] = []
    for entry in source.iterdir():
        match = FILE_PATTERN.match(entry.name)
        if match and entry.is_file():
            found.append((int(match.group(1)), entry))
        elif entry.name.endswith(".sql"):
            # A misnamed file would otherwise be skipped and the numbering check would pass.
            raise StoreError(f"{entry.name}: not a migration name (expected NNNN_lowercase_words.sql)")
    found.sort(key=lambda item: (item[0], item[1].name))

    numbers = [number for number, _ in found]
    if numbers != list(range(1, len(numbers) + 1)):
        names = ", ".join(entry.name for _, entry in found)
        raise StoreError(f"migrations must be numbered 0001, 0002, … with no gaps or duplicates: {names}")

    return [Migration(number, entry.name, _split(entry)) for number, entry in found]


def _split(entry: Traversable) -> tuple[str, ...]:
    statements: list[str] = []
    buffer = ""
    for line in entry.read_text(encoding="utf-8").splitlines(keepends=True):
        buffer += line
        # sqlite3.complete_statement uses SQLite's own tokenizer, so a semicolon inside a
        # comment or a string literal does not end a statement.
        if sqlite3.complete_statement(buffer):
            statements.append(buffer.strip())
            buffer = ""
    if any(line.strip() and not line.strip().startswith("--") for line in buffer.splitlines()):
        raise StoreError(f"{entry.name}: statement not terminated with ';': {buffer.strip()[:60]!r}")
    return tuple(statements)


def migrate(
    path: str | os.PathLike[str],
    source: Traversable | None = None,
    now: Callable[[], datetime] = utc_now,
) -> int:
    """Apply pending migrations; return the schema version now in the database."""
    migrations = load_migrations(source if source is not None else default_source())
    latest = len(migrations)

    conn = connect(path)
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_version ("
            " version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        current = _current_version(conn)
        if current > latest:
            raise SchemaTooNew(f"database schema version {current} is newer than this code ({latest}); not downgrading")

        for migration in migrations[current:]:
            conn.execute("BEGIN IMMEDIATE")
            try:
                # Re-read under the write lock: another process may have applied it meanwhile.
                if _current_version(conn) >= migration.version:
                    conn.execute("ROLLBACK")
                    continue
                for statement in migration.statements:
                    conn.execute(statement)
                conn.execute(
                    "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
                    (migration.version, format_ts(now())),
                )
                conn.execute("COMMIT")
            except BaseException as error:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                if isinstance(error, sqlite3.Error):
                    raise StoreError(f"{migration.name}: {error}") from error
                raise
        return _current_version(conn)
    finally:
        conn.close()


def _current_version(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_version").fetchone()[0]
