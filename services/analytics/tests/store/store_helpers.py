import sqlite3
from datetime import UTC, datetime, timedelta

from analytics.store import RunIdentity, RunStatus

START = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


class FakeClock:
    def __init__(self, start: datetime = START) -> None:
        self.current = start

    def __call__(self) -> datetime:
        return self.current

    def advance(self, seconds: float) -> datetime:
        self.current += timedelta(seconds=seconds)
        return self.current


def identity(recipe_name: str = "A", **overrides) -> RunIdentity:
    values = {
        "recipe_name": recipe_name,
        "endpoint": f"rag-server-{recipe_name.lower()}:50051",
        "golden_version": "v1",
        "corpus_hash": "c" * 64,
        "analytics_sha": "abc1234",
        "k": 10,
    }
    values.update(overrides)
    return RunIdentity(**values)


# Path through the legal edges to each status, after promote.
PATHS = {
    RunStatus.PREPARING: [],
    RunStatus.COLLECTING: [RunStatus.COLLECTING],
    RunStatus.SCORING: [RunStatus.COLLECTING, RunStatus.SCORING],
    RunStatus.COMPLETE: [RunStatus.COLLECTING, RunStatus.SCORING, RunStatus.COMPLETE],
    RunStatus.INCOMPLETE: [RunStatus.COLLECTING, RunStatus.SCORING, RunStatus.INCOMPLETE],
    RunStatus.FAILED: [RunStatus.FAILED],
}


def run_in(store, status: RunStatus, recipe_name: str = "A") -> int:
    """A run of `recipe_name` driven to `status` through the public API only."""
    run = store.enqueue(identity(recipe_name)).run
    if status is RunStatus.QUEUED:
        return run.id
    promoted = store.promote_oldest()
    assert promoted is not None and promoted.id == run.id, "another run is queued or active"
    current = RunStatus.PREPARING
    for target in PATHS[status]:
        reason = "boom" if target in (RunStatus.FAILED, RunStatus.INCOMPLETE) else None
        assert store.transition(run.id, current, target, failure_reason=reason)
        current = target
    return run.id


def raw(store) -> sqlite3.Connection:
    conn = sqlite3.connect(store.path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    return conn


def row(store, run_id: int):
    conn = raw(store)
    try:
        found = conn.execute("SELECT * FROM run WHERE id = ?", (run_id,)).fetchone()
        return dict(found) if found is not None else None
    finally:
        conn.close()
