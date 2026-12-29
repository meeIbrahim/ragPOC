"""Tests for the slice 1b acceptance script (spec .planning/specs/eval-compose.md, H1-H6).

Run: cd services/analytics && uv run pytest ../../scripts/acceptance
"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from slice_1b import (
    EXIT_FAIL,
    EXIT_OK,
    EXIT_SETUP,
    StepTimeout,
    compare_metrics,
    default_compose_project,
    golden_item_count,
    run_acceptance,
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


# H6: the step runner against a fake analytics (A7 steps 1-9)

ACTIVE = ("PREPARING", "COLLECTING", "SCORING")


class FakeAnalytics:
    """Just enough of the #8 API: FIFO queue, one queued run per recipe, cancel of QUEUED only.
    Each GET of the active run moves it one stage on; when it ends, the queued run is promoted."""

    def __init__(self, *, questions: int = 3) -> None:
        self.runs: dict[int, dict] = {}
        self.next_id = 1
        self.tick = 0
        self.questions = questions
        self.reachable = True
        self.healthy = True
        self.outcome = "COMPLETE"
        self.failure_reason: str | None = None
        self.sha = "abc1234"
        self.metrics_by_run: dict[int, dict] = {}
        self.index_time_on_first = 252.9
        self.question_counts: dict[int, int] = {}
        self.posts = 0
        self.stuck = False

    def _now(self) -> str:
        self.tick += 1
        return f"2026-12-29T10:{self.tick // 60:02d}:{self.tick % 60:02d}.000000Z"

    def _active(self) -> dict | None:
        return next((r for r in self.runs.values() if r["status"] in ACTIVE), None)

    def _queued(self) -> list[dict]:
        return sorted((r for r in self.runs.values() if r["status"] == "QUEUED"), key=lambda r: r["id"])

    def _view(self, run: dict) -> dict:
        view = {key: value for key, value in run.items() if not key.startswith("_")}
        queued = self._queued()
        view["queue_position"] = queued.index(run) + 1 if run in queued else None
        return view

    def add_run(self, status: str) -> dict:
        run = {
            "id": self.next_id,
            "recipe": "A",
            "status": status,
            "fingerprint": None,
            "golden_version": "g1",
            "corpus_hash": "c1",
            "analytics_sha": self.sha,
            "k": 10,
            "failure_reason": None,
            "progress": None,
            "created_at": self._now(),
            "preparing_started_at": None,
            "finished_at": None,
            "metrics": None,
        }
        if status in ACTIVE:
            self._start(run)
        self.runs[run["id"]] = run
        self.next_id += 1
        return run

    def _start(self, run: dict) -> None:
        run["status"] = "PREPARING"
        run["fingerprint"] = "f1"
        run["preparing_started_at"] = self._now()

    def _advance(self, run: dict) -> None:
        if self.stuck:
            run["progress"] = {"indexed": 1, "total": 4}
            return
        stage = run["status"]
        if stage == "PREPARING":
            run["status"] = "COLLECTING"
        elif stage == "COLLECTING":
            run["status"] = "SCORING"
        elif stage == "SCORING":
            run["status"] = self.outcome
            run["failure_reason"] = self.failure_reason
            run["finished_at"] = self._now()
            if self.outcome == "COMPLETE":
                first = not any(r.get("metrics") for r in self.runs.values())
                metrics = copy.deepcopy(run_view()["metrics"])
                metrics["time_to_index_s"] = self.index_time_on_first if first else None
                metrics.update(scored=2, excluded=1)  # the 3-item golden fixture: 2 answerable
                metrics.update(self.metrics_by_run.get(run["id"], {}))
                run["metrics"] = metrics
            queued = self._queued()
            if queued:
                self._start(queued[0])

    def http(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict | None]:
        if path == "/healthz":
            if not self.healthy:
                raise ConnectionRefusedError("connection refused")
            return 200, {"status": "ok"}
        if path == "/recipes":
            return 200, {"recipes": [{
                "name": "A", "configured": True, "endpoint": "rag-server:50051",
                "reachable": self.reachable, "fingerprint": "f1" if self.reachable else None,
                "probe_error": None if self.reachable else "recipe unreachable: UNAVAILABLE",
            }]}
        if path == "/runs?recipe=A":
            return 200, {"runs": [self._view(r) for r in sorted(self.runs.values(), key=lambda r: -r["id"])]}
        if method == "POST" and path == "/runs":
            self.posts += 1
            assert body == {"recipe": "A"}
            queued = self._queued()
            if self._active() is None:
                return 202, {**self._view(self.add_run("PREPARING")), "created": True}
            if queued:
                return 202, {**self._view(queued[0]), "created": False}
            return 202, {**self._view(self.add_run("QUEUED")), "created": True}
        parts = path.strip("/").split("/")
        run = self.runs.get(int(parts[1]))
        if method == "POST" and parts[2:] == ["cancel"]:
            if run is None:
                return 404, {"detail": f"run {parts[1]} not found"}
            if run["status"] != "QUEUED":
                return 409, {"detail": f"run {run['id']} is {run['status']}; only QUEUED runs can be cancelled"}
            del self.runs[run["id"]]
            return 200, {"id": run["id"], "cancelled": True}
        if run is None:
            return 404, {"detail": f"run {parts[1]} not found"}
        if parts[2:] == ["questions"]:
            count = self.question_counts.get(run["id"], self.questions)
            return 200, {"run_id": run["id"], "questions": [{"id": f"q{i}"} for i in range(count)]}
        if run["status"] in ACTIVE:
            self._advance(run)
        return 200, self._view(run)


@pytest.fixture
def golden(tmp_path: Path) -> Path:
    path = tmp_path / "golden.jsonl"
    path.write_text('{"id":"q0"}\n{"id":"q1"}\n{"id":"q2"}\n', encoding="utf-8")
    return path


def accept(api: FakeAnalytics, golden: Path, *, skip_reset: bool = False, reset_rc: int = 0, deadline_s: float = 600,
           expected_sha: str | None = None):
    commands: list[list[str]] = []
    lines: list[str] = []
    fake = FakeClock()

    def run_cmd(argv: list[str]) -> int:
        commands.append(argv)
        return reset_rc

    result = run_acceptance(
        http=api.http,
        run_cmd=run_cmd,
        clock=fake.clock,
        sleep=fake.sleep,
        golden_path=golden,
        project="eval-compose",
        skip_reset=skip_reset,
        deadline_s=deadline_s,
        poll_s=5,
        emit=lines.append,
        expected_sha=expected_sha,
    )
    return result, commands, lines


def test_h6_all_steps_pass_exit_0(golden: Path) -> None:
    api = FakeAnalytics()

    result, commands, lines = accept(api, golden)

    assert result.exit_code == EXIT_OK
    assert commands == [[
        "docker", "compose", "-p", "eval-compose", "exec", "-T", "rag-consumer",
        "python", "-m", "rag.tools.reset_index", "--namespace", "eval", "--yes",
    ]]
    assert [line.split()[1] for line in lines if line.startswith("PASS")] == [str(n) for n in range(1, 10)]
    assert not [line for line in lines if line.startswith("FAIL")]
    assert result.runs == {"run1": 1, "run2": 2, "run3": 3}
    assert 2 not in api.runs  # the cancelled run is gone


def test_h6_skip_reset_runs_no_command_and_expects_already_indexed(golden: Path) -> None:
    api = FakeAnalytics()
    api.index_time_on_first = None  # L2: the index is already there

    result, commands, lines = accept(api, golden, skip_reset=True)

    assert result.exit_code == EXIT_OK, lines
    assert commands == []


def test_h6_reset_expected_but_run_1_already_indexed_fails(golden: Path) -> None:
    api = FakeAnalytics()
    api.index_time_on_first = None

    result, _, lines = accept(api, golden)

    assert result.exit_code == EXIT_FAIL
    assert any(line.startswith("FAIL 7") and "time_to_index_s" in line for line in lines)


def test_h6_unreachable_recipe_is_a_preflight_failure(golden: Path) -> None:
    api = FakeAnalytics()
    api.reachable = False

    result, commands, lines = accept(api, golden)

    assert result.exit_code == EXIT_SETUP
    assert api.posts == 0 and commands == []
    assert any("unreachable" in line for line in lines)


def test_h6_unhealthy_service_is_a_preflight_failure(golden: Path) -> None:
    api = FakeAnalytics()
    api.healthy = False

    result, _, lines = accept(api, golden)

    assert result.exit_code == EXIT_SETUP
    assert api.posts == 0
    assert any("connection refused" in line for line in lines)


@pytest.mark.parametrize("status", ["QUEUED", "PREPARING"])
def test_h6_a_queued_or_active_run_is_a_preflight_failure(golden: Path, status: str) -> None:
    api = FakeAnalytics()
    api.add_run(status)

    result, commands, _ = accept(api, golden)

    assert result.exit_code == EXIT_SETUP
    assert api.posts == 0 and commands == []


def test_h6_failed_reset_is_a_setup_failure(golden: Path) -> None:
    api = FakeAnalytics()

    result, _, lines = accept(api, golden, reset_rc=1)

    assert result.exit_code == EXIT_SETUP
    assert api.posts == 0
    assert any("reset_index" in line for line in lines)


def test_h6_failed_run_fails_step_7_with_its_reason(golden: Path) -> None:
    api = FakeAnalytics()
    api.outcome = "FAILED"
    api.failure_reason = "readiness timeout after 420 s"

    result, _, lines = accept(api, golden)

    assert result.exit_code == EXIT_FAIL
    assert any(line.startswith("FAIL 7") and "readiness timeout after 420 s" in line for line in lines)


def test_h6_different_metrics_fail_step_8(golden: Path) -> None:
    api = FakeAnalytics()
    api.metrics_by_run[3] = {"mrr": 0.5}

    result, _, lines = accept(api, golden)

    assert result.exit_code == EXIT_FAIL
    assert any(line.startswith("FAIL 8") and "mrr 0.617 != 0.5" in line for line in lines)


def test_h6_unknown_sha_fails_step_9(golden: Path) -> None:
    api = FakeAnalytics()
    api.sha = "unknown"

    result, _, lines = accept(api, golden)

    assert result.exit_code == EXIT_FAIL
    assert any(line.startswith("FAIL 9") and "unknown" in line for line in lines)


def test_h6_question_count_mismatch_fails_step_9(golden: Path) -> None:
    api = FakeAnalytics()
    api.question_counts[3] = 2

    result, _, lines = accept(api, golden)

    assert result.exit_code == EXIT_FAIL
    assert any(line.startswith("FAIL 9") and "2" in line and "3" in line for line in lines)


def test_h6_a_run_that_never_ends_fails_step_7_on_the_deadline(golden: Path) -> None:
    api = FakeAnalytics()
    api.stuck = True

    result, _, lines = accept(api, golden, deadline_s=60)

    assert result.exit_code == EXIT_FAIL
    assert any(line.startswith("FAIL 7") and "still PREPARING" in line for line in lines)


def test_h6_a_failing_step_stops_later_steps(golden: Path) -> None:
    api = FakeAnalytics()
    original = api.http

    def cancel_broken(method: str, path: str, body: dict | None = None):
        if path.endswith("/cancel"):
            return 500, {"detail": "boom"}
        return original(method, path, body)

    api.http = cancel_broken  # type: ignore[method-assign]

    result, _, lines = accept(api, golden)

    assert result.exit_code == EXIT_FAIL
    assert lines[-1].startswith("FAIL 5")
    assert not any(line.startswith(("PASS 6", "FAIL 6")) for line in lines)


def test_h6_complete_run_without_metrics_fails_step_7(golden: Path) -> None:
    api = FakeAnalytics()
    api.index_time_on_first = None
    original = api._advance

    def no_metrics(run: dict) -> None:
        original(run)
        run["metrics"] = None

    api._advance = no_metrics  # type: ignore[method-assign]

    result, _, lines = accept(api, golden, skip_reset=True)

    assert result.exit_code == EXIT_FAIL
    assert any(line.startswith("FAIL 7") and "no metrics" in line for line in lines)


@pytest.mark.parametrize(
    "counts",
    [{"scored": 0, "excluded": 1}, {"scored": 1}, {"errored": 1}, {"timeouts": 1}],
)
def test_h6_empty_or_errored_runs_fail_step_7_before_metrics_compare(golden: Path, counts: dict) -> None:
    api = FakeAnalytics()
    api.metrics_by_run[1] = counts
    api.metrics_by_run[3] = counts  # equal on both runs: step 8 alone would pass

    result, _, lines = accept(api, golden)

    assert result.exit_code == EXIT_FAIL
    assert any(line.startswith("FAIL 7") and "counts" in line for line in lines)
    assert not any(line.startswith(("PASS 8", "FAIL 8")) for line in lines)


def test_h6_sha_other_than_git_sha_fails_step_9(golden: Path) -> None:
    api = FakeAnalytics()

    result, _, lines = accept(api, golden, expected_sha="fff0000")

    assert result.exit_code == EXIT_FAIL
    assert any(line.startswith("FAIL 9") and "fff0000" in line for line in lines)


def test_h6_matching_git_sha_passes(golden: Path) -> None:
    result, _, _ = accept(FakeAnalytics(), golden, expected_sha="abc1234")

    assert result.exit_code == EXIT_OK
