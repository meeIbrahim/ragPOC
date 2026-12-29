"""The analytics store: every state change is one guarded statement or one transaction.

A lost race (another writer got there first, or the run is no longer in the expected status)
returns a value: False, None or a CancelResult. Programming errors raise.

The API is synchronous and opens one connection per call; a call can block for up to the 5 s
busy timeout, after which sqlite3.OperationalError("database is locked") propagates as is.
Callers on an event loop run it with asyncio.to_thread.
"""

import os
import sqlite3
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from analytics.store.db import connect
from analytics.store.migrate import migrate
from analytics.store.models import (
    FAILURE_STATUSES,
    LEGAL_EDGES,
    TERMINAL,
    CancelResult,
    EnqueueResult,
    IllegalTransition,
    Record,
    Run,
    RunIdentity,
    RunStatus,
    ScoreRow,
    StoreError,
    format_ts,
    parse_ts,
    utc_now,
)

# A second QUEUED row for a recipe. SQLite names the column for this partial index and the
# index for one_active_run; tests pin both messages (schema I1, I2).
QUEUED_CONFLICT = "UNIQUE constraint failed: run.recipe_name"
ACTIVE_CONFLICT = "UNIQUE constraint failed: index 'one_active_run'"

# The queued row can be promoted between the failed INSERT and the SELECT; retrying is
# bounded so a promote storm cannot loop forever (A4).
ENQUEUE_ATTEMPTS = 3

RUN_TS_COLUMNS = (
    "created_at",
    "preparing_started_at",
    "progress_changed_at",
    "first_xadd_at",
    "all_indexed_at",
    "finished_at",
)


class Store:
    def __init__(self, path: str | os.PathLike[str], now: Callable[[], datetime] = utc_now) -> None:
        self.path = Path(path)
        self._now = now

    def migrate(self) -> int:
        return migrate(self.path, now=self._now)

    # --- writes ---------------------------------------------------------------------------

    def enqueue(self, identity: RunIdentity) -> EnqueueResult:
        for _ in range(ENQUEUE_ATTEMPTS):
            with self._connection() as conn:
                try:
                    # fetchall, not fetchone: with RETURNING the statement (and its implicit
                    # transaction) only finishes when stepped to the end, and a constraint error
                    # can surface on fetch.
                    rows = conn.execute(
                        "INSERT INTO run (recipe_name, endpoint, golden_version, corpus_hash,"
                        " analytics_sha, k, status, created_at)"
                        " VALUES (?, ?, ?, ?, ?, ?, 'QUEUED', ?) RETURNING *",
                        (
                            identity.recipe_name,
                            identity.endpoint,
                            identity.golden_version,
                            identity.corpus_hash,
                            identity.analytics_sha,
                            identity.k,
                            self._ts(),
                        ),
                    ).fetchall()
                    return EnqueueResult(run=_run(rows[0]), created=True)
                except sqlite3.IntegrityError as error:
                    if not _is_unique_violation(error, QUEUED_CONFLICT):
                        raise
                existing = self._select_queued(conn, identity.recipe_name)
                if existing is not None:
                    return EnqueueResult(run=_run(existing), created=False)
        raise StoreError(
            f"enqueue for recipe {identity.recipe_name!r}: queued run kept changing after {ENQUEUE_ATTEMPTS} attempts"
        )

    def promote_oldest(self) -> Run | None:
        """QUEUED -> PREPARING for the oldest queued run. None when nothing is queued or a run is
        already active; one_active_run makes a double promotion impossible."""
        now = self._ts()
        with self._connection() as conn:
            try:
                rows = conn.execute(
                    "UPDATE run SET status = 'PREPARING', preparing_started_at = :now, progress_changed_at = :now"
                    " WHERE id = (SELECT id FROM run WHERE status = 'QUEUED' ORDER BY id LIMIT 1)"
                    " AND status = 'QUEUED' RETURNING *",
                    {"now": now},
                ).fetchall()
            except sqlite3.IntegrityError as error:
                if not _is_unique_violation(error, ACTIVE_CONFLICT):
                    raise
                return None
        return _run(rows[0]) if rows else None

    def cancel(self, run_id: int) -> CancelResult:
        """Delete a QUEUED run (Decision 6). The follow-up read shares the transaction, so the
        answer describes the same state the DELETE saw."""
        with self._transaction() as conn:
            deleted = conn.execute("DELETE FROM run WHERE id = ? AND status = 'QUEUED'", (run_id,)).rowcount
            if deleted:
                return CancelResult.REMOVED
            exists = conn.execute("SELECT 1 FROM run WHERE id = ?", (run_id,)).fetchone()
            return CancelResult.NOT_QUEUED if exists else CancelResult.NOT_FOUND

    def transition(
        self,
        run_id: int,
        expected: RunStatus,
        new: RunStatus,
        *,
        failure_reason: str | None = None,
    ) -> bool:
        """Move a run from `expected` to `new`. False when the run is not in `expected` (a stale
        writer); IllegalTransition, before any SQL, for an edge the run flow does not have."""
        if (expected, new) not in LEGAL_EDGES:
            hint = "; use promote_oldest" if (expected, new) == (RunStatus.QUEUED, RunStatus.PREPARING) else ""
            raise IllegalTransition(f"{expected.value} -> {new.value} is not a legal transition{hint}")
        if new in FAILURE_STATUSES:
            if not failure_reason:
                raise ValueError(f"{new.value} needs a failure_reason")
        elif failure_reason is not None:
            raise ValueError(f"{new.value} takes no failure_reason")

        now = self._ts()
        assignments = ["status = :new", "failure_reason = :reason"]
        if new is RunStatus.COLLECTING:
            assignments.append("all_indexed_at = :now")
        if new in TERMINAL:
            assignments.append("finished_at = :now")
        with self._connection() as conn:
            updated = conn.execute(
                f"UPDATE run SET {', '.join(assignments)} WHERE id = :id AND status = :expected",
                {"new": new.value, "reason": failure_reason, "now": now, "id": run_id, "expected": expected.value},
            ).rowcount
        return updated == 1

    def record_fingerprint(self, run_id: int, fingerprint: str) -> bool:
        return self._update_preparing(run_id, "fingerprint = :fingerprint", {"fingerprint": fingerprint})

    def set_progress(self, run_id: int, indexed: int, total: int) -> bool:
        """Store indexed / total. progress_indexed is a high-water mark and progress_changed_at
        moves only when it rises, so the progress window measures progress, not polls, and a
        count that dips and recovers does not reset the window (Decision 18)."""
        if not 0 <= indexed <= total:
            raise ValueError(f"progress must satisfy 0 <= indexed <= total, got {indexed}/{total}")
        try:
            return self._update_preparing(
                run_id,
                "progress_changed_at = CASE WHEN :indexed > COALESCE(progress_indexed, 0)"
            " THEN :now ELSE progress_changed_at END,"
                " progress_indexed = MAX(COALESCE(progress_indexed, 0), :indexed), progress_total = :total",
                {"indexed": indexed, "total": total, "now": self._ts()},
            )
        except sqlite3.IntegrityError as error:
            # The manifest size is fixed per run, so a total below the high-water mark is a caller bug.
            raise ValueError(f"progress total {total} is below the indexed count already stored") from error

    def mark_first_xadd(self, run_id: int) -> bool:
        """The first XADD of the run wins; re-XADDs do not move it (time to index, PRD 7.2)."""
        return self._update_preparing(run_id, "first_xadd_at = COALESCE(first_xadd_at, :now)", {"now": self._ts()})

    def upsert_record(
        self,
        run_id: int,
        question_id: str,
        *,
        contexts_json: str | None = None,
        error: str | None = None,
        latency_ms: float,
    ) -> bool:
        """Write or replace one question's record. Fenced: writes only while the run is
        COLLECTING, so a stale collector cannot add records to a run that moved on."""
        if (contexts_json is None) == (error is None):
            raise ValueError("a record needs exactly one of contexts_json and error")
        now = self._ts()
        with self._connection() as conn:
            written = conn.execute(
                "INSERT INTO record (run_id, question_id, contexts_json, latency_ms, error, created_at, updated_at)"
                " SELECT :run_id, :question_id, :contexts_json, :latency_ms, :error, :now, :now"
                " WHERE EXISTS (SELECT 1 FROM run WHERE id = :run_id AND status = 'COLLECTING')"
                " ON CONFLICT (run_id, question_id) DO UPDATE SET"
                " contexts_json = excluded.contexts_json, latency_ms = excluded.latency_ms,"
                " error = excluded.error, updated_at = excluded.updated_at",
                {
                    "run_id": run_id,
                    "question_id": question_id,
                    "contexts_json": contexts_json,
                    "latency_ms": latency_ms,
                    "error": error,
                    "now": now,
                },
            ).rowcount
        return written == 1

    def upsert_scores(self, run_id: int, scorer_version: str, rows: Iterable[ScoreRow]) -> bool:
        """Write or replace a run's scores under one scorer version, all or nothing. Fenced:
        SCORING, or COMPLETE for a re-score under a new scorer version (Decision 8)."""
        now = self._ts()
        with self._transaction() as conn:
            if not self._fence_scores(conn, run_id):
                return False
            conn.executemany(
                "INSERT INTO score (run_id, scorer_version, question_id, metrics_json, created_at)"
                " VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT (run_id, scorer_version, question_id) DO UPDATE SET metrics_json = excluded.metrics_json",
                [(run_id, scorer_version, row.question_id, row.metrics_json, now) for row in rows],
            )
        return True

    # --- reads ----------------------------------------------------------------------------

    def get_run(self, run_id: int) -> Run | None:
        with self._connection() as conn:
            found = conn.execute("SELECT * FROM run WHERE id = ?", (run_id,)).fetchone()
        return _run(found) if found is not None else None

    def records(self, run_id: int) -> list[Record]:
        with self._connection() as conn:
            rows = conn.execute("SELECT * FROM record WHERE run_id = ? ORDER BY question_id", (run_id,)).fetchall()
        return [_record(row) for row in rows]

    def ok_question_ids(self, run_id: int) -> set[str]:
        with self._connection() as conn:
            rows = conn.execute("SELECT question_id FROM record WHERE run_id = ? AND error IS NULL", (run_id,))
            return {row["question_id"] for row in rows}

    def scores(self, run_id: int, scorer_version: str) -> list[ScoreRow]:
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT question_id, metrics_json FROM score WHERE run_id = ? AND scorer_version = ?"
                " ORDER BY question_id",
                (run_id, scorer_version),
            ).fetchall()
        return [ScoreRow(row["question_id"], row["metrics_json"]) for row in rows]

    def scorer_versions(self, run_id: int) -> set[str]:
        """The scorer versions that have score rows for the run (epic 3 #8, D3: current or stale)."""
        with self._connection() as conn:
            rows = conn.execute("SELECT DISTINCT scorer_version FROM score WHERE run_id = ?", (run_id,)).fetchall()
        return {row["scorer_version"] for row in rows}

    def list_runs(self, recipe: str | None = None) -> list[Run]:
        """Run history, newest first."""
        if recipe is None:
            return self._runs("SELECT * FROM run ORDER BY id DESC", ())
        return self._runs("SELECT * FROM run WHERE recipe_name = ? ORDER BY id DESC", (recipe,))

    def runs_in_status(self, *statuses: RunStatus) -> list[Run]:
        """Oldest first, e.g. the runs to resume on start."""
        if not statuses:
            return []
        marks = ", ".join("?" for _ in statuses)
        return self._runs(
            f"SELECT * FROM run WHERE status IN ({marks}) ORDER BY id", tuple(s.value for s in statuses)
        )

    def queued_runs(self) -> list[Run]:
        """FIFO order: the head is the next run promote_oldest takes."""
        return self.runs_in_status(RunStatus.QUEUED)

    def latest_complete_by_recipe(self) -> dict[str, Run]:
        runs = self._runs(
            "SELECT * FROM run WHERE id IN (SELECT MAX(id) FROM run WHERE status = 'COMPLETE' GROUP BY recipe_name)"
            " ORDER BY recipe_name",
            (),
        )
        return {run.recipe_name: run for run in runs}

    def recipe_names_in_history(self) -> list[str]:
        """Every recipe with any run, so a retired recipe's results stay listed (S20)."""
        with self._connection() as conn:
            rows = conn.execute("SELECT DISTINCT recipe_name FROM run ORDER BY recipe_name").fetchall()
        return [row["recipe_name"] for row in rows]

    def complete_runs_missing_scores(self, scorer_version: str) -> list[Run]:
        """COMPLETE runs with no score row under `scorer_version`: re-scored on start (Decision 8)."""
        return self._runs(
            "SELECT * FROM run WHERE status = 'COMPLETE' AND NOT EXISTS"
            " (SELECT 1 FROM score WHERE score.run_id = run.id AND score.scorer_version = ?)"
            " ORDER BY id",
            (scorer_version,),
        )

    # --- helpers --------------------------------------------------------------------------

    def _runs(self, sql: str, params: tuple) -> list[Run]:
        with self._connection() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [_run(row) for row in rows]

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        conn = connect(self.path)
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        """BEGIN IMMEDIATE takes the write lock up front, so reads inside see what the writes act on."""
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                # SQLite has already rolled back on some errors (SQLITE_FULL, IOERR, interrupt);
                # a bare ROLLBACK would then replace the real error with "no transaction is active".
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")

    def _fence_scores(self, conn: sqlite3.Connection, run_id: int) -> bool:
        return (
            conn.execute("SELECT 1 FROM run WHERE id = ? AND status IN ('SCORING', 'COMPLETE')", (run_id,)).fetchone()
            is not None
        )

    def _update_preparing(self, run_id: int, assignments: str, params: dict) -> bool:
        with self._connection() as conn:
            updated = conn.execute(
                f"UPDATE run SET {assignments} WHERE id = :id AND status = 'PREPARING'",
                {**params, "id": run_id},
            ).rowcount
        return updated == 1

    def _select_queued(self, conn: sqlite3.Connection, recipe_name: str) -> sqlite3.Row | None:
        return conn.execute(
            "SELECT * FROM run WHERE recipe_name = ? AND status = 'QUEUED'", (recipe_name,)
        ).fetchone()

    def _ts(self) -> str:
        return format_ts(self._now())


def _is_unique_violation(error: sqlite3.IntegrityError, message: str) -> bool:
    # The error name guards against a CHECK failure that happens to mention the same column;
    # the message is still needed to tell the two partial indexes apart.
    return getattr(error, "sqlite_errorname", None) == "SQLITE_CONSTRAINT_UNIQUE" and message in str(error)


def _record(row: sqlite3.Row) -> Record:
    values = dict(row)
    values["created_at"] = parse_ts(values["created_at"])
    values["updated_at"] = parse_ts(values["updated_at"])
    return Record(**values)


def _run(row: sqlite3.Row) -> Run:
    values = dict(row)
    for column in RUN_TS_COLUMNS:
        values[column] = parse_ts(values[column])
    values["status"] = RunStatus(values["status"])
    return Run(**values)
