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
