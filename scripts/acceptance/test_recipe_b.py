"""Tests for the recipe B acceptance script (spec .planning/specs/eval-recipe-b.md, H1-H5).

Run: cd services/analytics && uv run pytest ../../scripts/acceptance
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from recipe_b import (
    REGISTRY_SNIPPET,
    center_diff,
    center_snapshot,
    collection_name,
    point_check,
    preflight_problems,
)


def recipe(name: str, fingerprint: str | None = "fa", reachable: bool = True, **extra) -> dict:
    return {"name": name, "configured": True, "endpoint": f"{name}:1", "reachable": reachable,
            "fingerprint": fingerprint if reachable else None,
            "probe_error": None if reachable else "recipe unreachable: UNAVAILABLE", **extra}


def recipes_view(*entries: dict) -> dict:
    return {"recipes": list(entries)}


OK_RECIPES = recipes_view(recipe("A", "fa"), recipe("B", "fb"))
NO_RUNS = {"A": [], "B": []}


# H1


def test_h1_collection_name_matches_the_rag_service_rule() -> None:
    assert collection_name("recipe-b", "0123456789ab", "eval") == "recipe-b-0123456789ab-eval"
    assert collection_name("pdf-fixed", "c988179ffe06", "user") == "pdf-fixed-c988179ffe06-user"


# H2


def test_h2_two_reachable_recipes_with_different_fingerprints_pass() -> None:
    assert preflight_problems(OK_RECIPES, NO_RUNS) == []


@pytest.mark.parametrize(
    ("view", "needle"),
    [
        (recipes_view(recipe("A", "fa"), recipe("B", reachable=False)), "recipe B unreachable: recipe unreachable"),
        (recipes_view(recipe("A", reachable=False), recipe("B", "fb")), "recipe A unreachable"),
        (recipes_view(recipe("A", "fa"), recipe("B", "fa")), "same fingerprint 'fa'"),
        (recipes_view(recipe("A", "fa"), recipe("B", None)), "recipe B has no fingerprint"),
        (recipes_view(recipe("A", "fa")), "recipe B is not configured"),
        (recipes_view(recipe("A", "fa"), recipe("B", "fb", configured=False)), "recipe B is not configured"),
        (recipes_view(recipe("B", "fb"), recipe("A", "fa")), "recipes listed as ['B', 'A'], want A before B"),
    ],
)
def test_h2_recipe_problems_name_the_cause(view: dict, needle: str) -> None:
    problems = preflight_problems(view, NO_RUNS)

    assert any(needle in p for p in problems), problems


@pytest.mark.parametrize("status", ["QUEUED", "PREPARING", "COLLECTING", "SCORING"])
@pytest.mark.parametrize("name", ["A", "B"])
def test_h2_a_queued_or_active_run_on_either_recipe_is_a_problem(name: str, status: str) -> None:
    runs = {**NO_RUNS, name: [{"id": 7, "status": status}, {"id": 6, "status": "COMPLETE"}]}

    assert preflight_problems(OK_RECIPES, runs) == [f"recipe {name} already has run 7 {status}; wait for it or cancel it first"]


def test_h2_terminal_runs_are_not_a_problem() -> None:
    runs = {"A": [{"id": 1, "status": "COMPLETE"}], "B": [{"id": 2, "status": "FAILED"}, {"id": 3, "status": "INCOMPLETE"}]}

    assert preflight_problems(OK_RECIPES, runs) == []


# H3


def test_h3_point_check_passes_when_a_is_unchanged_and_b_matches_its_registry() -> None:
    assert point_check(a_before=120, a_after=120, b_count=245, registry={"h1": 200, "h2": 45}) == []


def test_h3_point_check_reports_a_changed() -> None:
    problems = point_check(a_before=120, a_after=118, b_count=245, registry={"h1": 245})

    assert problems == ["A changed: 120 eval points before B indexed, 118 after"]


def test_h3_point_check_reports_b_mismatch() -> None:
    problems = point_check(a_before=120, a_after=120, b_count=244, registry={"h1": 200, "h2": 45})

    assert problems == ["B mismatch: 244 eval points, registry chunk_count sum 245 over 2 documents"]


def test_h3_an_empty_b_registry_is_a_mismatch_even_with_zero_points() -> None:
    # 0 == sum({}) would otherwise pass on an index nothing was written to
    assert point_check(a_before=120, a_after=120, b_count=0, registry={}) == ["B registry has no eval rows"]


def test_h3_both_problems_are_reported_together() -> None:
    problems = point_check(a_before=1, a_after=2, b_count=3, registry={"h": 4})

    assert [p.split(":")[0] for p in problems] == ["A changed", "B mismatch"]


def _registry_db(path: Path, rows: list[tuple[str, str, int]]) -> None:
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE indexed_documents (hash TEXT, namespace TEXT, filename TEXT, object_path TEXT, "
                     "chunk_count INTEGER, indexed_at TEXT, PRIMARY KEY (hash, namespace))")
        conn.executemany("INSERT INTO indexed_documents VALUES (?, ?, 'f', 'o', ?, 't')", rows)
    conn.close()


def test_h3_registry_snippet_prints_eval_rows_only_as_json(tmp_path: Path) -> None:
    db = tmp_path / "recipe-b-fb.db"
    _registry_db(db, [("h1", "eval", 200), ("h2", "eval", 45), ("h3", "user", 9)])

    out = subprocess.run([sys.executable, "-c", REGISTRY_SNIPPET, str(db)], capture_output=True, text=True, check=True)

    assert json.loads(out.stdout) == {"h1": 200, "h2": 45}


def test_h3_registry_snippet_never_creates_a_missing_file(tmp_path: Path) -> None:
    missing = tmp_path / "recipe-b-nope.db"

    out = subprocess.run([sys.executable, "-c", REGISTRY_SNIPPET, str(missing)], capture_output=True, text=True)

    assert out.returncode != 0
    assert not missing.exists()


# H4


def doc(id_: str, status: str = "INDEXED", reason: str | None = None) -> dict:
    entry = {"id": id_, "upload_ids": [id_], "filename": f"{id_}.pdf", "status": status, "created_at": "t"}
    if reason is not None:
        entry["failure_reason"] = reason
    return entry


def test_h4_snapshot_keeps_status_and_failure_reason_by_id() -> None:
    body = {"documents": [doc("u1"), doc("u2", "FAILED", "EMPTY_TEXT")], "truncated": False}

    assert center_snapshot(body) == {"u1": ("INDEXED", None), "u2": ("FAILED", "EMPTY_TEXT")}


def test_h4_a_truncated_list_cannot_be_a_snapshot() -> None:
    with pytest.raises(ValueError, match="truncated"):
        center_snapshot({"documents": [doc("u1")], "truncated": True})


def test_h4_equal_lists_pass_and_an_empty_list_is_a_valid_snapshot() -> None:
    snap = center_snapshot({"documents": [doc("u1"), doc("u2")], "truncated": False})

    assert center_diff(snap, dict(snap)) == []
    assert center_diff({}, {}) == []


@pytest.mark.parametrize(
    ("after", "expected"),
    [
        ({"u1": ("INDEXED", None), "u2": ("INDEXED", None), "u3": ("PROCESSING", None)}, ["added u3 PROCESSING"]),
        ({"u1": ("INDEXED", None)}, ["removed u2 INDEXED"]),
        ({"u1": ("INDEXED", None), "u2": ("FAILED", "JOB_TIMEOUT")},
         ["u2 changed ('INDEXED', None) -> ('FAILED', 'JOB_TIMEOUT')"]),
    ],
)
def test_h4_added_removed_and_changed_documents_are_reported(after: dict, expected: list[str]) -> None:
    before = {"u1": ("INDEXED", None), "u2": ("INDEXED", None)}

    assert center_diff(before, after) == expected


# H5: the step runner against fake analytics, Qdrant, center and docker exec (A9 steps 1-8, PD10 step 9)

from recipe_b import EXIT_FAIL, EXIT_OK, EXIT_SETUP, registry_command, reset_command_b, run_acceptance_b  # noqa: E402

FP = {"A": "aaaaaaaaaaaa", "B": "bbbbbbbbbbbb"}
PREFIX = {"A": "pdf-fixed", "B": "recipe-b"}
HASHES = ("h1", "h2")
A_EVAL = f"pdf-fixed-{FP['A']}-eval"
B_EVAL = f"recipe-b-{FP['B']}-eval"
B_USER = f"recipe-b-{FP['B']}-user"


def metrics(index_time: float | None) -> dict:
    return {"scored": 2, "excluded": 1, "errored": 0, "timeouts": 0, "recall_at": {"5": 1.0}, "mrr": 0.75,
            "mean_coverage_at": {"5": 0.9}, "latency_p50_ms": 1.0, "latency_p95_ms": 2.0, "time_to_index_s": index_time}


class World:
    """Analytics (one stage per GET of an active run), Qdrant counts, center's list, docker exec."""

    def __init__(self) -> None:
        self.healthy = True
        self.recipes = recipes_view(recipe("A", FP["A"]), recipe("B", FP["B"]))
        self.existing_runs: dict[str, list[dict]] = {"A": [], "B": []}
        self.runs: dict[int, dict] = {}
        self.outcome = {"A": "COMPLETE", "B": "COMPLETE"}
        self.index_time = {"A": 240.0, "B": 260.0}
        self.metrics_override: dict[str, dict] = {"A": {}, "B": {}}
        self.questions = 3
        self.a_counts = [120, 120]  # before and after B indexed
        self.b_eval = 245
        self.b_user = 0
        self.per_hash = {"h1": 200, "h2": 45}
        self.registry = {"h1": 200, "h2": 45}
        self.center_lists = [{"documents": [doc("u1")], "truncated": False}] * 2
        self.commands: list[list[str]] = []
        self.reset_rc = 0
        self.registry_rc = 0
        self.posts: list[dict] = []

    # analytics
    def analytics(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict | None]:
        if path == "/healthz":
            if not self.healthy:
                raise ConnectionRefusedError("connection refused")
            return 200, {"status": "ok"}
        if path == "/recipes":
            return 200, self.recipes
        if path.startswith("/runs?recipe="):
            return 200, {"runs": self.existing_runs[path.split("=")[1]]}
        if method == "POST" and path == "/runs":
            self.posts.append(body)
            name = body["recipe"]
            run_id = 10 + len(self.runs)
            self.runs[run_id] = {"id": run_id, "recipe": name, "status": "PREPARING", "fingerprint": FP[name],
                                 "golden_version": "g1", "corpus_hash": "c1", "k": 10, "failure_reason": None,
                                 "progress": None, "metrics": None, "metrics_status": "none"}
            return 202, {**self.runs[run_id], "created": True, "queue_position": None}
        parts = path.strip("/").split("/")
        run = self.runs[int(parts[1])]
        if parts[2:] == ["questions"]:
            return 200, {"run_id": run["id"], "questions": [{"id": f"q{i}"} for i in range(self.questions)]}
        stages = ["PREPARING", "COLLECTING", "SCORING"]
        if run["status"] in stages:
            nxt = stages.index(run["status"]) + 1
            if nxt < len(stages):
                run["status"] = stages[nxt]
            else:
                name = run["recipe"]
                run["status"] = self.outcome[name]
                if run["status"] == "COMPLETE":
                    run["metrics"] = {**metrics(self.index_time[name]), **self.metrics_override[name]}
                    run["metrics_status"] = "current"
                else:
                    run["failure_reason"] = "readiness timeout after 420 s"
        return 200, dict(run)

    # qdrant
    def qdrant(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict | None]:
        assert method == "POST" and path.endswith("/points/count") and body["exact"] is True
        name = path.split("/")[2]
        flt = body.get("filter")
        if name == A_EVAL and flt is None:
            return 200, {"result": {"count": self.a_counts.pop(0)}, "status": "ok"}
        if name == B_EVAL:
            if flt is None:
                return 200, {"result": {"count": self.b_eval}, "status": "ok"}
            value = flt["must"][0]["match"]["value"]
            return 200, {"result": {"count": self.per_hash.get(value, 0)}, "status": "ok"}
        if name == B_USER and flt is None:
            return 200, {"result": {"count": self.b_user}, "status": "ok"}
        return 404, {"status": {"error": f"Collection `{name}` doesn't exist!"}}

    # center
    def center(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict | None]:
        assert (method, path) == ("GET", "/documents")
        return 200, self.center_lists.pop(0)

    # docker exec
    def capture(self, argv: list[str]) -> tuple[int, str]:
        self.commands.append(argv)
        if "rag.tools.reset_index" in argv:
            return self.reset_rc, "deleted 0 points"
        return self.registry_rc, json.dumps(self.registry)


def accept_b(world: World, golden: Path, *, skip_reset: bool = False, baseline: dict | None = None):
    lines: list[str] = []
    fake = FakeClock()
    result = run_acceptance_b(
        analytics=world.analytics, qdrant=world.qdrant, center=world.center, capture=world.capture,
        clock=fake.clock, sleep=fake.sleep, golden_path=golden, manifest_hashes=HASHES, prefixes=PREFIX,
        registry_dir="/data/rag",
        project="eval-recipe-b", skip_reset=skip_reset, deadline_s=600, emit=lines.append, baseline=baseline,
    )
    return result, lines


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def golden(tmp_path: Path) -> Path:
    path = tmp_path / "golden.jsonl"
    path.write_text('{"id":"q0"}\n{"id":"q1"}\n{"id":"q2"}\n', encoding="utf-8")
    return path


def status_lines(lines: list[str]) -> list[str]:
    return [" ".join(line.split()[:2]) for line in lines if line.split()[0] in ("PASS", "FAIL", "SKIP")]


def test_h5_all_checks_pass_in_order(golden: Path) -> None:
    world = World()

    result, lines = accept_b(world, golden)

    assert result.exit_code == EXIT_OK, lines
    assert status_lines(lines) == [f"PASS {n}" for n in range(1, 9)]
    assert world.posts == [{"recipe": "A"}, {"recipe": "B"}]
    assert world.commands == [reset_command_b("eval-recipe-b"),
                              registry_command("eval-recipe-b", f"/data/rag/recipe-b-{FP['B']}.db")]
    assert result.runs == {"A": 10, "B": 11}
    assert result.views["B"]["metrics"]["time_to_index_s"] == 260.0
    assert result.views["points"] == {"a_before": 120, "a_after": 120, "b_eval": 245, "b_user": 0,
                                      "registry_chunks": 245, "registry_documents": 2}


def test_h5_reset_targets_recipe_b_only() -> None:
    command = reset_command_b("p")

    assert command == ["docker", "compose", "-p", "p", "exec", "-T", "rag-consumer-b",
                       "python", "-m", "rag.tools.reset_index", "--namespace", "eval", "--yes"]


def _break(world: World, what: str) -> None:
    if what == "unhealthy":
        world.healthy = False
    elif what == "b unreachable":
        world.recipes = recipes_view(recipe("A", FP["A"]), recipe("B", reachable=False))
    elif what == "same fingerprint":
        world.recipes = recipes_view(recipe("A", FP["A"]), recipe("B", FP["A"]))
    elif what == "b queued":
        world.existing_runs["B"] = [{"id": 3, "status": "QUEUED"}]
    elif what == "reset fails":
        world.reset_rc = 1
    elif what == "center truncated":
        world.center_lists = [{"documents": [], "truncated": True}]


@pytest.mark.parametrize("what", ["unhealthy", "b unreachable", "same fingerprint", "b queued", "reset fails",
                                  "center truncated"])
def test_h5_preflight_and_setup_problems_exit_2_before_any_run(golden: Path, what: str) -> None:
    world = World()
    _break(world, what)

    result, lines = accept_b(world, golden)

    assert result.exit_code == EXIT_SETUP, lines
    assert world.posts == []
    assert lines[-1].startswith("SETUP ")
    assert not any(line.startswith("FAIL") for line in lines)


@pytest.mark.parametrize("what", ["unhealthy", "b unreachable", "same fingerprint", "b queued", "center truncated"])
def test_h5_preflight_and_center_problems_change_nothing(golden: Path, what: str) -> None:
    world = World()
    _break(world, what)

    accept_b(world, golden)

    assert world.commands == []


def _fail(world: World, what: str) -> None:
    if what == "a changed":
        world.a_counts = [120, 118]
    elif what == "b mismatch":
        world.b_eval = 244
    elif what == "registry exec fails":
        world.registry_rc = 1
    elif what == "missing hash":
        world.per_hash = {"h1": 245}
    elif what == "b user not empty":
        world.b_user = 3
    elif what == "center changed":
        world.center_lists = [{"documents": [doc("u1")], "truncated": False},
                              {"documents": [doc("u1", "FAILED", "JOB_TIMEOUT")], "truncated": False}]
    elif what == "b failed":
        world.outcome["B"] = "FAILED"
    elif what == "a failed":
        world.outcome["A"] = "FAILED"
    elif what == "b not indexed":
        world.index_time["B"] = None
    elif what == "b errored":
        world.metrics_override["B"] = {"errored": 1, "scored": 1}
    elif what == "records short":
        world.questions = 2


@pytest.mark.parametrize(
    ("what", "step", "needle"),
    [
        ("a failed", 4, "FAILED: readiness timeout"),
        ("b failed", 5, "FAILED: readiness timeout"),
        ("b not indexed", 5, "time_to_index_s is null"),
        ("b errored", 5, "counts"),
        ("a changed", 6, "A changed: 120"),
        ("b mismatch", 6, "B mismatch: 244"),
        ("registry exec fails", 6, "registry read exited 1"),
        ("missing hash", 6, "no points for h2"),
        ("b user not empty", 7, "3 points in " + B_USER),
        ("center changed", 7, "u1 changed"),
        ("records short", 8, "2 records"),
    ],
)
def test_h5_a_failed_check_exits_1_and_names_the_cause(golden: Path, what: str, step: int, needle: str) -> None:
    world = World()
    _fail(world, what)

    result, lines = accept_b(world, golden)

    assert result.exit_code == EXIT_FAIL, lines
    fail = next(line for line in lines if line.startswith("FAIL"))
    assert fail.startswith(f"FAIL {step} ") and needle in fail, fail
    assert status_lines(lines)[:step - 1] == [f"PASS {n}" for n in range(1, step)]


def test_h5_a_missing_collection_is_a_fail(golden: Path) -> None:
    world = World()
    original = world.qdrant

    def qdrant(method: str, path: str, body: dict | None = None):
        if B_EVAL in path and body.get("filter") is None:
            return 404, {"status": {"error": "Collection doesn't exist!"}}
        return original(method, path, body)

    world.qdrant = qdrant

    result, lines = accept_b(world, golden)

    assert result.exit_code == EXIT_FAIL
    assert any(line.startswith("FAIL 6 ") and f"collection {B_EVAL} missing" in line for line in lines), lines


def test_h5_runs_that_differ_in_golden_corpus_or_k_fail_step_8(golden: Path) -> None:
    world = World()
    original = world.analytics

    def analytics(method: str, path: str, body: dict | None = None):
        code, view = original(method, path, body)
        if view and view.get("recipe") == "B" and "questions" not in path:
            view = {**view, "corpus_hash": "c2"}
        return code, view

    world.analytics = analytics

    result, lines = accept_b(world, golden)

    assert result.exit_code == EXIT_FAIL
    assert any(line.startswith("FAIL 8 ") and "corpus_hash 'c1' != 'c2'" in line for line in lines), lines


def test_h5_skip_reset_runs_no_reset_and_wants_b_already_indexed(golden: Path) -> None:
    world = World()
    world.index_time = {"A": None, "B": None}

    result, lines = accept_b(world, golden, skip_reset=True)

    assert result.exit_code == EXIT_OK, lines
    assert "SKIP 3" in status_lines(lines)
    assert not any("rag.tools.reset_index" in argv for argv in world.commands)


def test_h5_skip_reset_with_a_fresh_b_index_fails(golden: Path) -> None:
    world = World()

    result, lines = accept_b(world, golden, skip_reset=True)

    assert result.exit_code == EXIT_FAIL
    assert any(line.startswith("FAIL 5 ") and "want null (already indexed)" in line for line in lines), lines


def test_h5_baseline_equal_metrics_pass_step_9(golden: Path) -> None:
    first, _ = accept_b(World(), golden)
    world = World()
    world.index_time = {"A": None, "B": None}

    result, lines = accept_b(world, golden, skip_reset=True, baseline=first.views["B"])

    assert result.exit_code == EXIT_OK, lines
    assert status_lines(lines)[-1] == "PASS 9"


def test_h5_baseline_with_different_metrics_fails_step_9(golden: Path) -> None:
    first, _ = accept_b(World(), golden)
    world = World()
    world.index_time = {"A": None, "B": None}
    world.metrics_override["B"] = {"mrr": 0.5}

    result, lines = accept_b(world, golden, skip_reset=True, baseline=first.views["B"])

    assert result.exit_code == EXIT_FAIL
    assert any(line.startswith("FAIL 9 ") and "mrr 0.75 != 0.5" in line for line in lines), lines
