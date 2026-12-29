"""Slice 1b acceptance against a running compose stack (epic 3 #9, spec eval-compose.md A7).

Stdlib only: it talks to analytics over HTTP and resets the eval index with one
`docker compose exec`. It imports nothing from the analytics package.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

TERMINAL = frozenset({"COMPLETE", "INCOMPLETE", "FAILED"})
# Not part of "identical metrics": wall-clock values, and a second run is "already indexed"
# (time_to_index_s null, Decision 13).
IGNORED_METRICS = frozenset({"latency_p50_ms", "latency_p95_ms", "time_to_index_s"})
RUN_FIELDS = ("fingerprint", "golden_version", "corpus_hash", "k")


class StepTimeout(Exception):
    pass


def compare_metrics(a: dict[str, Any], b: dict[str, Any]) -> list[str]:
    """One line per difference between two run views, in a stable order."""
    diffs = [f"{field} {a.get(field)!r} != {b.get(field)!r}" for field in RUN_FIELDS if a.get(field) != b.get(field)]
    ma, mb = a.get("metrics"), b.get("metrics")
    if ma is None or mb is None:
        if ma is not mb:
            diffs.append(f"metrics: {'present' if ma else None} != {'present' if mb else None}")
        return diffs
    for key in sorted((ma.keys() | mb.keys()) - IGNORED_METRICS):
        va, vb = ma.get(key), mb.get(key)
        if isinstance(va, dict) and isinstance(vb, dict):
            for sub in sorted(va.keys() | vb.keys(), key=_k_order):
                if va.get(sub) != vb.get(sub):
                    diffs.append(f"{key}[{sub}] {va.get(sub)!r} != {vb.get(sub)!r}")
        elif va != vb:
            diffs.append(f"{key} {va!r} != {vb!r}")
    return diffs


def _k_order(key: str) -> tuple[int, str]:
    return (int(key), key) if key.isdigit() else (1 << 30, key)


def golden_item_count(path: Path) -> int:
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())


def default_compose_project(repo: Path) -> str:
    """The Makefile's COMPOSE_PROJECT_NAME rule: lowercase, keep [a-z0-9_-], drop a leading
    non-alphanumeric run. From a worktree this is the worktree folder's name (#0 gotcha)."""
    name = re.sub(r"[^a-z0-9_-]", "", repo.name.lower())
    return re.sub(r"^[^a-z0-9]*", "", name)


def wait_terminal(
    get_run: Callable[[int], dict[str, Any]],
    run_id: int,
    *,
    deadline_s: float,
    poll_s: float,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> dict[str, Any]:
    end = clock() + deadline_s
    while True:
        view = get_run(run_id)
        if view.get("status") in TERMINAL:
            return view
        if clock() >= end:
            progress = view.get("progress") or {}
            where = f" ({progress['indexed']}/{progress['total']} indexed)" if progress else ""
            raise StepTimeout(f"run {run_id} still {view.get('status')}{where} after {deadline_s:g} s")
        sleep(poll_s)


def _dump(value: Any) -> str:
    return json.dumps(value, sort_keys=True)
