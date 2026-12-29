"""Recipe B acceptance against `make stack-b` (epic 3 #10, spec eval-recipe-b.md A9).

Stdlib only. It drives analytics over HTTP, reads Qdrant point counts and center's document list
over REST, and reads recipe B's registry with one `docker compose exec`. It reuses slice_1b.py's
helpers by import (this folder is on sys.path both under pytest and as a script).
"""

from __future__ import annotations

from typing import Any

from slice_1b import ACTIVE

RECIPES = ("A", "B")

# Run in rag-consumer-b with the registry path as argv[1]. Read-only (mode=ro never creates the
# file); prints {hash: chunk_count} over the eval rows. A row means fully indexed (PRD 5.2).
REGISTRY_SNIPPET = (
    "import json, sqlite3, sys\n"
    "conn = sqlite3.connect(f'file:{sys.argv[1]}?mode=ro', uri=True)\n"
    "rows = conn.execute(\"SELECT hash, chunk_count FROM indexed_documents WHERE namespace = 'eval'\").fetchall()\n"
    "print(json.dumps(dict(rows)))\n"
)


def collection_name(prefix: str, fingerprint: str, namespace: str) -> str:
    # Mirrors rag.core.fingerprint.collection_name: <collection_prefix>-<fingerprint>-<namespace>.
    return f"{prefix}-{fingerprint}-{namespace}"


def preflight_problems(recipes_view: dict[str, Any], runs_by_recipe: dict[str, list[dict[str, Any]]]) -> list[str]:
    """Why the acceptance cannot start: both recipes configured, reachable, in config order, with
    different fingerprints, and neither has a queued or active run. Empty when it can start."""
    entries = (recipes_view or {}).get("recipes") or []
    by_name = {entry.get("name"): entry for entry in entries}
    problems: list[str] = []
    for name in RECIPES:
        entry = by_name.get(name)
        if entry is None or not entry.get("configured"):
            problems.append(f"recipe {name} is not configured in analytics")
        elif not entry.get("reachable"):
            problems.append(f"recipe {name} unreachable: {entry.get('probe_error')}")
        elif not entry.get("fingerprint"):
            problems.append(f"recipe {name} has no fingerprint")
    order = [entry.get("name") for entry in entries if entry.get("name") in RECIPES]
    if not problems and order != list(RECIPES):
        problems.append(f"recipes listed as {order}, want A before B (config order)")
    if not problems and by_name["A"]["fingerprint"] == by_name["B"]["fingerprint"]:
        problems.append(f"A and B have the same fingerprint {by_name['A']['fingerprint']!r}: "
                        "is config.recipe-b.toml back to recipe A's chunking?")
    for name in RECIPES:
        busy = [run for run in runs_by_recipe.get(name, []) if run.get("status") in ACTIVE | {"QUEUED"}]
        if busy:
            listed = ", ".join(f"run {run['id']} {run['status']}" for run in busy)
            problems.append(f"recipe {name} already has {listed}; wait for it or cancel it first")
    return problems


def point_check(*, a_before: int, a_after: int, b_count: int, registry: dict[str, int]) -> list[str]:
    """D3: A's eval points did not change while B indexed, and B's eval points are exactly the
    chunks its registry says it wrote."""
    problems: list[str] = []
    if a_after != a_before:
        problems.append(f"A changed: {a_before} eval points before B indexed, {a_after} after")
    if not registry:
        problems.append("B registry has no eval rows")
    elif b_count != sum(registry.values()):
        problems.append(f"B mismatch: {b_count} eval points, registry chunk_count sum {sum(registry.values())} "
                        f"over {len(registry)} documents")
    return problems


Snapshot = dict[str, tuple[str, "str | None"]]


def center_snapshot(body: dict[str, Any]) -> Snapshot:
    """{id: (status, failure_reason)} from center's GET /documents. A truncated list cannot prove
    "unchanged", so it is refused."""
    if body.get("truncated"):
        raise ValueError("center's document list is truncated ([go.documents].max_entries)")
    return {doc["id"]: (doc["status"], doc.get("failure_reason")) for doc in body.get("documents") or []}


def center_diff(before: Snapshot, after: Snapshot) -> list[str]:
    lines = [f"added {key} {after[key][0]}" for key in sorted(after.keys() - before.keys())]
    lines += [f"removed {key} {before[key][0]}" for key in sorted(before.keys() - after.keys())]
    lines += [f"{key} changed {before[key]} -> {after[key]}"
              for key in sorted(before.keys() & after.keys()) if before[key] != after[key]]
    return lines
