import os
import sqlite3
from pathlib import Path

BUSY_TIMEOUT_MS = 5000


def connect(path: str | os.PathLike[str]) -> sqlite3.Connection:
    """One connection per operation; the caller closes it.

    Autocommit (isolation_level=None): a single statement commits on its own, and a
    multi-statement write opens BEGIN IMMEDIATE itself. WAL, so readers never block the writer.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=BUSY_TIMEOUT_MS / 1000, isolation_level=None)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
    except BaseException:
        conn.close()  # e.g. "database is locked" while switching the mode: do not leak the handle
        raise
    conn.row_factory = sqlite3.Row
    return conn
