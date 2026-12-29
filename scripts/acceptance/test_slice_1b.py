"""Tests for the slice 1b acceptance script (spec .planning/specs/eval-compose.md, H1-H6).

Run: cd services/analytics && uv run pytest ../../scripts/acceptance
"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from slice_1b import (
    StepTimeout,
    compare_metrics,
    default_compose_project,
    golden_item_count,
    wait_terminal,
)


def run_view(**overrides) -> dict:
    view = {
        "id": 1,
        "status": "COMPLETE",
        "fingerprint": "f1",
        "golden_version": "g1",
        "corpus_hash": "c1",
        "k": 10,
        "metrics": {
            "scored": 21,
            "errored": 0,
            "timeouts": 0,
            "excluded": 4,
            "recall_at": {"1": 0.5, "3": 0.75, "5": 0.875, "10": 0.9},
            "mrr": 0.617,
            "mean_coverage_at": {"1": 0.6, "3": 0.8, "5": 0.86, "10": 0.9},
            "latency_p50_ms": 412.3,
            "latency_p95_ms": 980.1,
            "time_to_index_s": 252.9,
        },
    }
    view.update(overrides)
    return view


# H1


def test_h1_equal_metrics_give_no_differences() -> None:
    assert compare_metrics(run_view(), run_view(id=3)) == []


def test_h1_latency_and_index_time_are_ignored() -> None:
    other = run_view(id=3)
    other["metrics"].update(latency_p50_ms=1.0, latency_p95_ms=2.0, time_to_index_s=None)

    assert compare_metrics(run_view(), other) == []


# H2


@pytest.mark.parametrize(
    ("path", "value", "needle"),
    [
        (("metrics", "recall_at", "5"), 0.8, "recall_at[5]"),
        (("metrics", "mrr"), 0.611, "mrr"),
        (("metrics", "scored"), 20, "scored"),
        (("fingerprint",), "f2", "fingerprint"),
        (("golden_version",), "g2", "golden_version"),
        (("corpus_hash",), "c2", "corpus_hash"),
        (("k",), 5, "k"),
        (("metrics", "mean_coverage_at", "1"), 0.1, "mean_coverage_at[1]"),
    ],
)
def test_h2_each_difference_is_one_line_with_both_values(path, value, needle) -> None:
    a = run_view()
    b = copy.deepcopy(a)
    target = b
    for key in path[:-1]:
        target = target[key]
    before = target[path[-1]]
    target[path[-1]] = value

    diffs = compare_metrics(a, b)

    assert len(diffs) == 1
    assert diffs[0].startswith(needle + " ")
    assert repr(before) in diffs[0] and repr(value) in diffs[0]


def test_h2_missing_metrics_is_a_difference() -> None:
    assert compare_metrics(run_view(), run_view(metrics=None)) == ["metrics: present != None"]


# H3


def test_h3_golden_item_count_skips_blank_lines(tmp_path: Path) -> None:
    golden = tmp_path / "golden.jsonl"
    golden.write_text('{"id": "a"}\n\n   \n{"id": "b"}\n{"id": "c"}', encoding="utf-8")

    assert golden_item_count(golden) == 3


# H4


@pytest.mark.parametrize(
    ("folder", "expected"),
    [
        ("ragPOC", "ragpoc"),
        ("RagPOC.v2", "ragpocv2"),
        ("eval-compose", "eval-compose"),
        ("__My Repo!", "myrepo"),
        ("-_x_y", "x_y"),
    ],
)
def test_h4_compose_project_follows_the_makefile_rule(folder: str, expected: str) -> None:
    assert default_compose_project(Path("/x") / folder) == expected


# H5


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def test_h5_returns_the_first_terminal_view() -> None:
    fake = FakeClock()
    statuses = iter(["PREPARING", "COLLECTING", "SCORING", "COMPLETE"])
    calls: list[float] = []

    def get_run(run_id: int) -> dict:
        calls.append(fake.now)
        return {"id": run_id, "status": next(statuses), "progress": None}

    view = wait_terminal(get_run, 7, deadline_s=100, poll_s=5, clock=fake.clock, sleep=fake.sleep)

    assert view["status"] == "COMPLETE"
    assert calls == [0.0, 5.0, 10.0, 15.0]


@pytest.mark.parametrize("terminal", ["COMPLETE", "INCOMPLETE", "FAILED"])
def test_h5_every_terminal_status_ends_the_wait(terminal: str) -> None:
    fake = FakeClock()
    view = wait_terminal(
        lambda run_id: {"id": run_id, "status": terminal, "progress": None},
        1,
        deadline_s=10,
        poll_s=5,
        clock=fake.clock,
        sleep=fake.sleep,
    )
    assert view["status"] == terminal


def test_h5_timeout_names_the_last_status_and_progress() -> None:
    fake = FakeClock()

    def get_run(run_id: int) -> dict:
        return {"id": run_id, "status": "PREPARING", "progress": {"indexed": 2, "total": 4}}

    with pytest.raises(StepTimeout) as caught:
        wait_terminal(get_run, 7, deadline_s=12, poll_s=5, clock=fake.clock, sleep=fake.sleep)

    message = str(caught.value)
    assert "run 7" in message and "PREPARING" in message and "2/4" in message
    assert fake.now <= 12 + 5
