import re
from datetime import UTC, datetime, timedelta, timezone

import pytest

from analytics.store.models import (
    ACTIVE,
    LEGAL_EDGES,
    TERMINAL,
    RunStatus,
    format_ts,
    parse_ts,
    utc_now,
)

TS_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")


def test_statuses_match_the_schema_check_list():
    assert [s.value for s in RunStatus] == [
        "QUEUED", "PREPARING", "COLLECTING", "SCORING", "COMPLETE", "INCOMPLETE", "FAILED",
    ]
    assert ACTIVE == {RunStatus.PREPARING, RunStatus.COLLECTING, RunStatus.SCORING}
    assert TERMINAL == {RunStatus.COMPLETE, RunStatus.INCOMPLETE, RunStatus.FAILED}


def test_legal_edges_are_exactly_the_spec_list():
    # QUEUED -> PREPARING is reachable only through promote_oldest, so it is not here.
    assert LEGAL_EDGES == {
        (RunStatus.PREPARING, RunStatus.COLLECTING),
        (RunStatus.PREPARING, RunStatus.FAILED),
        (RunStatus.COLLECTING, RunStatus.SCORING),
        (RunStatus.COLLECTING, RunStatus.FAILED),
        (RunStatus.SCORING, RunStatus.COMPLETE),
        (RunStatus.SCORING, RunStatus.INCOMPLETE),
        # epic 3 #7 D2: a run that cannot be scored must not block the queue
        (RunStatus.SCORING, RunStatus.FAILED),
    }


# K1


def test_format_ts_is_fixed_width_utc_with_z():
    assert format_ts(datetime(2026, 12, 22, 9, 5, 3, tzinfo=UTC)) == "2026-12-22T09:05:03.000000Z"
    assert format_ts(datetime(2026, 12, 22, 9, 5, 3, 42, tzinfo=UTC)) == "2026-12-22T09:05:03.000042Z"


def test_format_ts_accepts_a_zero_offset_timezone():
    zero = timezone(timedelta(0))
    assert format_ts(datetime(2026, 1, 1, tzinfo=zero)) == "2026-01-01T00:00:00.000000Z"


def test_format_ts_rejects_naive_datetimes():
    with pytest.raises(ValueError, match="UTC"):
        format_ts(datetime(2026, 1, 1))


def test_format_ts_rejects_non_utc_datetimes():
    with pytest.raises(ValueError, match="UTC"):
        format_ts(datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=5))))


def test_text_order_equals_time_order():
    earlier = datetime(2026, 1, 1, 9, 59, 59, 999999, tzinfo=UTC)
    later = datetime(2026, 1, 1, 10, 0, 0, tzinfo=UTC)
    assert format_ts(earlier) < format_ts(later)


def test_parse_ts_round_trips_and_passes_none_through():
    value = datetime(2026, 12, 22, 9, 5, 3, 123456, tzinfo=UTC)
    assert parse_ts(format_ts(value)) == value
    assert parse_ts(format_ts(value)).tzinfo is UTC
    assert parse_ts(None) is None


def test_utc_now_is_aware_utc_and_formats():
    now = utc_now()
    assert now.utcoffset() == timedelta(0)
    assert TS_PATTERN.match(format_ts(now))
