from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum, StrEnum

# Fixed width, so text order in SQLite equals time order.
TS_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"


class RunStatus(StrEnum):
    QUEUED = "QUEUED"
    PREPARING = "PREPARING"
    COLLECTING = "COLLECTING"
    SCORING = "SCORING"
    COMPLETE = "COMPLETE"
    INCOMPLETE = "INCOMPLETE"
    FAILED = "FAILED"


ACTIVE = frozenset({RunStatus.PREPARING, RunStatus.COLLECTING, RunStatus.SCORING})
TERMINAL = frozenset({RunStatus.COMPLETE, RunStatus.INCOMPLETE, RunStatus.FAILED})
FAILURE_STATUSES = frozenset({RunStatus.FAILED, RunStatus.INCOMPLETE})

# The edges transition() accepts. QUEUED -> PREPARING is left out on purpose: only
# promote_oldest takes it, because only promote goes through one_active_run as a race.
LEGAL_EDGES = frozenset(
    {
        (RunStatus.PREPARING, RunStatus.COLLECTING),
        (RunStatus.PREPARING, RunStatus.FAILED),
        (RunStatus.COLLECTING, RunStatus.SCORING),
        (RunStatus.COLLECTING, RunStatus.FAILED),
        (RunStatus.SCORING, RunStatus.COMPLETE),
        (RunStatus.SCORING, RunStatus.INCOMPLETE),
        # Not in PRD 8: epic 3 #7 D2. A golden set changed under a SCORING run, or a scoring bug,
        # would otherwise leave the run active and block the queue through one_active_run.
        (RunStatus.SCORING, RunStatus.FAILED),
    }
)


class CancelResult(Enum):
    REMOVED = "removed"
    NOT_QUEUED = "not_queued"
    NOT_FOUND = "not_found"


class StoreError(Exception):
    """A programming error or an unusable database. Lost races never raise; they return a value."""


class IllegalTransition(StoreError):
    pass


class SchemaTooNew(StoreError):
    pass


@dataclass(frozen=True)
class RunIdentity:
    recipe_name: str
    endpoint: str
    golden_version: str
    corpus_hash: str
    analytics_sha: str
    k: int


@dataclass(frozen=True)
class Run:
    id: int
    recipe_name: str
    endpoint: str
    golden_version: str
    corpus_hash: str
    analytics_sha: str
    k: int
    fingerprint: str | None
    status: RunStatus
    failure_reason: str | None
    progress_indexed: int | None
    progress_total: int | None
    created_at: datetime
    preparing_started_at: datetime | None
    progress_changed_at: datetime | None
    first_xadd_at: datetime | None
    all_indexed_at: datetime | None
    finished_at: datetime | None


@dataclass(frozen=True)
class Record:
    run_id: int
    question_id: str
    contexts_json: str | None
    latency_ms: float
    error: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class ScoreRow:
    question_id: str
    metrics_json: str


@dataclass(frozen=True)
class EnqueueResult:
    run: Run
    created: bool


def utc_now() -> datetime:
    return datetime.now(UTC)


def format_ts(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError(f"timestamp must be an aware UTC datetime, got {value!r}")
    return value.astimezone(UTC).strftime(TS_FORMAT)


def parse_ts(text: str | None) -> datetime | None:
    if text is None:
        return None
    return datetime.strptime(text, TS_FORMAT).replace(tzinfo=UTC)
