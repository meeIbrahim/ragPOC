"""Tests for the slice 1c acceptance script (spec .planning/specs/eval-compare.md, S1-S3).

Run: cd services/analytics && uv run pytest ../../scripts/acceptance
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from slice_1b import EXIT_FAIL, EXIT_OK, EXIT_SETUP
from slice_1c import (
    check_compare,
    check_mirror,
    check_p_value,
    check_self,
    main,
    mcnemar_exact,
    run_acceptance_1c,
    summary_lines,
)

KS = ("1", "3", "5", "10")
GOLDEN_ITEMS = 5  # 4 answerable + 1 unanswerable


def view(run_id: int, recipe: str, fingerprint: str, recall: dict[str, float], mrr: float,
         p50: float, tti: float | None) -> dict[str, Any]:
    return {
        "id": run_id, "recipe": recipe, "status": "COMPLETE", "fingerprint": fingerprint,
        "golden_version": "g1", "corpus_hash": "c1", "analytics_sha": "sha1", "k": 10,
        "failure_reason": None, "finished_at": f"2026-12-29T10:0{run_id % 10}:00.000000Z",
        "metrics": {
            "scored": 4, "errored": 0, "timeouts": 0, "excluded": 1,
            "recall_at": recall, "mrr": mrr,
            "mean_coverage_at": {k: v / 2 for k, v in recall.items()},
            "latency_p50_ms": p50, "latency_p95_ms": p50 + 20, "time_to_index_s": tti,
        },
    }


VIEW_A = view(11, "A", "fa", {"1": 0.5, "3": 0.75, "5": 0.75, "10": 1.0}, 0.625, 200.0, 250.5)
VIEW_B = view(12, "B", "fb", {"1": 0.25, "3": 0.75, "5": 0.75, "10": 1.0}, 0.5, 190.0, 280.8)
# (id, a rank, b rank) per k, A's view of the pair.
FLIPS_AB = {
    "1": ([("q1", 1, 2)], []),
    "3": ([("q2", 3, None)], [("q3", None, 2)]),
    "5": ([("q2", 3, None)], [("q3", None, 2)]),
    "10": ([], []),
}


def _pair(a, b):
    return {"a": a, "b": b, "delta": None if a is None or b is None else b - a}


def body_for(va: dict, vb: dict, flips: dict) -> dict[str, Any]:
    """A /compare body consistent with two run views, as analytics builds it."""
    ma, mb = va["metrics"], vb["metrics"]

    def entries(rows):
        return [{"id": i, "question": f"q {i}?", "a_first_hit_rank": ra, "b_first_hit_rank": rb}
                for i, ra, rb in rows]

    flip_body = {k: {"a_only_count": len(a), "b_only_count": len(b), "a_only": entries(a), "b_only": entries(b)}
                 for k, (a, b) in flips.items()}
    five = flip_body["5"]
    return {
        "a": {key: va[key] for key in ("id", "fingerprint", "analytics_sha", "finished_at")} | {"recipe": va["recipe"]},
        "b": {key: vb[key] for key in ("id", "fingerprint", "analytics_sha", "finished_at")} | {"recipe": vb["recipe"]},
        "golden_version": "g1", "corpus_hash": "c1", "k": 10, "scorer_version": "s1-m1-tau0.8",
        "same_fingerprint": va["fingerprint"] == vb["fingerprint"],
        "n_questions": ma["scored"],
        "metrics": {
            "recall_at": {k: _pair(ma["recall_at"][k], mb["recall_at"][k]) for k in KS},
            "mrr": _pair(ma["mrr"], mb["mrr"]),
            "mean_coverage_at": {k: _pair(ma["mean_coverage_at"][k], mb["mean_coverage_at"][k]) for k in KS},
            "latency_p50_ms": _pair(ma["latency_p50_ms"], mb["latency_p50_ms"]),
            "latency_p95_ms": _pair(ma["latency_p95_ms"], mb["latency_p95_ms"]),
            "time_to_index_s": _pair(ma["time_to_index_s"], mb["time_to_index_s"]),
        },
        "flips": flip_body,
        "mcnemar": {"k": 5, "n_questions": ma["scored"], "a_only": five["a_only_count"],
                    "b_only": five["b_only_count"],
                    "discordant": five["a_only_count"] + five["b_only_count"],
                    "p_value": mcnemar_exact(five["a_only_count"], five["b_only_count"])},
        "mcnemar_absent_reason": None,
    }


def mirrored(flips: dict) -> dict:
    return {k: ([(i, rb, ra) for i, ra, rb in b], [(i, rb, ra) for i, ra, rb in a]) for k, (a, b) in flips.items()}


NO_FLIPS = {k: ([], []) for k in KS}
AB = body_for(VIEW_A, VIEW_B, FLIPS_AB)
BA = body_for(VIEW_B, VIEW_A, mirrored(FLIPS_AB))


# S1


def test_s1_consistent_body_has_no_problems() -> None:
    assert check_compare(AB, VIEW_A, VIEW_B) == []
    assert check_compare(BA, VIEW_B, VIEW_A) == []
    assert check_mirror(AB, BA) == []
    assert check_self(body_for(VIEW_A, VIEW_A, NO_FLIPS)) == []


def _broken(path: list, value) -> dict:
    body = copy.deepcopy(AB)
    target = body
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return body


@pytest.mark.parametrize(
    ("path", "value", "needle"),
    [
        (["metrics", "recall_at", "5", "a"], 0.5, "metrics.recall_at[5].a 0.5 != run 11 0.75"),
        (["metrics", "mrr", "delta"], 0.125, "metrics.mrr.delta 0.125 != b - a"),
        (["metrics", "time_to_index_s", "b"], None, "metrics.time_to_index_s.b None != run 12 280.8"),
        (["flips", "1", "a_only_count"], 0, "flips[1]"),
        (["n_questions"], 21, "n_questions 21 != scored 4"),
        (["a", "id"], 99, "a.id 99 != run 11"),
        (["same_fingerprint"], True, "same_fingerprint True"),
        (["k"], 5, "k 5 != run 10"),
    ],
)
def test_s1_broken_body_names_the_first_mismatch(path, value, needle) -> None:
    problems = check_compare(_broken(path, value), VIEW_A, VIEW_B)
    assert problems and needle in problems[0], problems


def test_s1_flip_count_must_match_recall_difference() -> None:
    body = copy.deepcopy(AB)
    body["flips"]["10"]["b_only"] = [{"id": "q9", "question": None, "a_first_hit_rank": None, "b_first_hit_rank": 9}]
    body["flips"]["10"]["b_only_count"] = 1
    problems = check_compare(body, VIEW_A, VIEW_B)
    assert any("flips[10]: a_only 0 - b_only 1 != scored 4 x recall difference 0.0" in p for p in problems), problems


def test_s1_mirror_and_self_name_what_breaks() -> None:
    not_swapped = copy.deepcopy(BA)
    not_swapped["flips"]["1"] = copy.deepcopy(AB["flips"]["1"])
    assert any("flips[1]" in p for p in check_mirror(AB, not_swapped))
    sign = copy.deepcopy(BA)
    sign["metrics"]["mrr"]["delta"] = AB["metrics"]["mrr"]["delta"]
    assert any("metrics.mrr.delta" in p for p in check_mirror(AB, sign))
    assert any("flips[1]" in p for p in check_self(AB))
    assert any("same_fingerprint" in p for p in check_self(AB))


# S2


@pytest.mark.parametrize(
    ("b", "c", "p"),
    [(0, 0, 1.0), (3, 0, 0.25), (5, 0, 0.0625), (6, 0, 0.03125), (4, 2, 0.6875), (10, 3, 0.09228515625)],
)
def test_s2_script_mcnemar_matches_the_n1_table(b, c, p) -> None:
    assert mcnemar_exact(b, c) == p
    assert mcnemar_exact(c, b) == p


def test_s2_p_value_check() -> None:
    assert check_p_value(AB) == []
    wrong_p = _broken(["mcnemar", "p_value"], 0.5)
    assert any("p_value 0.5 != recomputed 1.0" in p for p in check_p_value(wrong_p))
    wrong_counts = _broken(["mcnemar", "a_only"], 4)
    assert any("mcnemar.a_only 4 != flips[5]" in p for p in check_p_value(wrong_counts))
    absent = _broken(["mcnemar"], None)
    absent["mcnemar_absent_reason"] = "primary k 5 not scored at k = 3"
    assert check_p_value(absent) == ["no McNemar block: primary k 5 not scored at k = 3"]


# S3


class FakeAnalytics:
    """Plays analytics for one acceptance walk: A and B are triggered, B queues behind A, both
    finish after `polls` GETs each, and /compare answers from consistent bodies."""

    def __init__(self, *, refuse_l1: bool = True, polls: int = 2) -> None:
        self.refuse_l1, self.polls = refuse_l1, polls
        self.views = {VIEW_A["id"]: VIEW_A, VIEW_B["id"]: VIEW_B}
        self.gets: dict[int, int] = {}
        self.calls: list[tuple[str, str]] = []

    def __call__(self, method: str, path: str, body: dict | None = None) -> tuple[int, Any]:
        self.calls.append((method, path))
        if path == "/healthz":
            return 200, {"status": "ok"}
        if path == "/recipes":
            return 200, {"recipes": [
                {"name": "A", "configured": True, "reachable": True, "fingerprint": "fa"},
                {"name": "B", "configured": True, "reachable": True, "fingerprint": "fb"},
            ]}
        if path.startswith("/runs?recipe="):
            return 200, {"runs": []}
        if method == "POST" and path == "/runs":
            if body["recipe"] == "A":
                return 202, {"id": 11, "status": "PREPARING", "created": True, "queue_position": None}
            return 202, {"id": 12, "status": "QUEUED", "created": True, "queue_position": 1}
        if path.startswith("/runs/"):
            run_id = int(path.rsplit("/", 1)[1])
            self.gets[run_id] = self.gets.get(run_id, 0) + 1
            if self.gets[run_id] <= self.polls:
                return 200, {**self.views[run_id], "status": "COLLECTING", "metrics": None}
            return 200, self.views[run_id]
        if path.startswith("/compare"):
            query = dict(part.split("=") for part in path.split("?", 1)[1].split("&"))
            a, b = int(query["a"]), int(query["b"])
            if not self.gets.get(12, 0) > self.polls:
                if self.refuse_l1:
                    return 409, {"detail": f"run {a} is QUEUED; only COMPLETE runs are compared"}
                return 200, AB
            if a == b:
                return 200, body_for(self.views[a], self.views[a], NO_FLIPS)
            return 200, AB if (a, b) == (11, 12) else BA
        raise AssertionError(f"unexpected call {method} {path}")


def golden(tmp_path: Path) -> Path:
    path = tmp_path / "golden.jsonl"
    path.write_text("".join(f'{{"id": "q{i}"}}\n' for i in range(GOLDEN_ITEMS)), encoding="utf-8")
    return path


def walk(tmp_path: Path, http) -> tuple[Any, list[str]]:
    lines: list[str] = []
    now = [0.0]
    result = run_acceptance_1c(
        http=http, clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s),
        golden_path=golden(tmp_path), deadline_s=600, poll_s=5, emit=lines.append,
    )
    return result, lines


def test_s3_walk_passes_through_every_step(tmp_path: Path) -> None:
    fake = FakeAnalytics()
    result, lines = walk(tmp_path, fake)
    assert result.exit_code == EXIT_OK, lines
    assert [c["step"] for c in result.checks] == [1, 2, 3, 4, 5, 6, 7]
    assert all(c["ok"] for c in result.checks)
    assert result.runs == {"A": 11, "B": 12}
    # L1 asks with B as `a`, while B is queued behind A (PD8).
    assert fake.calls.index(("GET", "/compare?a=12&b=11")) < fake.calls.index(("GET", "/runs/11"))
    assert set(result.views) >= {"A", "B", "compare_ab", "compare_aa", "compare_ba"}
    assert any(line.startswith("McNemar Hit@5: p = 1.0, n = 4 (1 vs 1 discordant)") for line in lines), lines


def test_s3_a_200_while_b_is_queued_fails_step_3(tmp_path: Path) -> None:
    result, lines = walk(tmp_path, FakeAnalytics(refuse_l1=False))
    assert result.exit_code == EXIT_FAIL
    assert result.checks[-1]["step"] == 3 and not result.checks[-1]["ok"]


def test_s3_unreachable_analytics_is_setup(tmp_path: Path) -> None:
    def refused(method, path, body=None):
        raise ConnectionRefusedError(61, "Connection refused")

    result, lines = walk(tmp_path, refused)
    assert result.exit_code == EXIT_SETUP
    assert any(line.startswith("SETUP analytics not reachable") for line in lines)


def test_s3_main_against_a_closed_port_exits_setup(capsys) -> None:
    assert main(["--base-url", "http://127.0.0.1:1", "--deadline-s", "1"]) == EXIT_SETUP
    assert "slice 1c acceptance: not run (setup)" in capsys.readouterr().out


def test_s3_busy_recipe_is_setup(tmp_path: Path) -> None:
    fake = FakeAnalytics()
    original = fake.__call__

    def busy(method, path, body=None):
        if path == "/runs?recipe=B":
            return 200, {"runs": [{"id": 9, "status": "QUEUED"}]}
        return original(method, path, body)

    result, lines = walk(tmp_path, busy)
    assert result.exit_code == EXIT_SETUP
    assert any("recipe B already has run 9 QUEUED" in line for line in lines)


def test_summary_lines_show_metrics_flips_and_p() -> None:
    lines = summary_lines(AB)
    assert any(line.startswith("recall_at[1]") and "-0.25" in line for line in lines), lines
    assert any("time_to_index_s" in line and "250.5" in line and "280.8" in line for line in lines)
    assert "flips k=1: A only 1, B only 0" in lines
    assert lines[-1] == "McNemar Hit@5: p = 1.0, n = 4 (1 vs 1 discordant)"
