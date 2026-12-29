"""Recipe B acceptance against `make stack-b` (epic 3 #10, spec eval-recipe-b.md A9).

Stdlib only. It drives analytics over HTTP, reads Qdrant point counts and center's document list
over REST, and reads recipe B's registry with one `docker compose exec`. It reuses slice_1b.py's
helpers by import (this folder is on sys.path both under pytest and as a script).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from slice_1b import (
    ACTIVE,
    EXIT_FAIL,
    EXIT_OK,
    EXIT_SETUP,
    REPO,
    CheckFailed,
    Http,
    Result,
    SetupProblem,
    StepTimeout,
    compare_metrics,
    default_compose_project,
    golden_item_count,
    urllib_http,
    wait_terminal,
)

RECIPES = ("A", "B")
RECIPE_CONFIGS = {"A": REPO / "deploy" / "config.compose.toml", "B": REPO / "deploy" / "config.recipe-b.toml"}
# Run fields two runs must share to be compared by #11 (Decision 22); the fingerprint must differ.
PAIR_FIELDS = ("golden_version", "corpus_hash", "k")
STEPS = {
    1: "preflight",
    2: "center snapshot",
    3: "recipe B eval index reset",
    4: "recipe A run COMPLETE",
    5: "recipe B run COMPLETE, indexed through analytics",
    6: "no point overwrites between A and B",
    7: "recipe B is eval-only; center unchanged",
    8: "comparable pair for #11",
    9: "recipe B identical to baseline",
}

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


def completion_problems(view: dict[str, Any], golden_count: int, *, indexed: bool | None) -> list[str]:
    """Why a run view is not a usable COMPLETE run. indexed: True wants time_to_index_s set (the
    run indexed from scratch), False wants it null (already indexed), None accepts either."""
    if view.get("status") != "COMPLETE":
        return [f"run {view.get('id')} {view.get('status')}: {view.get('failure_reason')}"]
    metrics = view.get("metrics")
    if metrics is None:
        return [f"run {view['id']} has no metrics (metrics_status {view.get('metrics_status')!r})"]
    problems: list[str] = []
    counts = {key: metrics.get(key) for key in ("scored", "excluded", "errored", "timeouts")}
    if counts["errored"] or counts["timeouts"] or not counts["scored"] or \
            (counts["scored"] or 0) + (counts["excluded"] or 0) != golden_count:
        problems.append(f"run {view['id']} counts {counts}, golden has {golden_count} items")
    index_time = metrics.get("time_to_index_s")
    if indexed is True and index_time is None:
        problems.append(f"run {view['id']} time_to_index_s is null: the reset did not empty B's eval index")
    if indexed is False and index_time is not None:
        problems.append(f"run {view['id']} time_to_index_s {index_time}, want null (already indexed)")
    return problems


def _exec_b(project: str, *args: str) -> list[str]:
    # In the container: B's registry lives in its rag_db_b volume (#0 gotcha).
    return ["docker", "compose", "-p", project, "exec", "-T", "rag-consumer-b", "python", *args]


def reset_command_b(project: str) -> list[str]:
    return _exec_b(project, "-m", "rag.tools.reset_index", "--namespace", "eval", "--yes")


def registry_command(project: str, registry_path: str) -> list[str]:
    return _exec_b(project, "-c", REGISTRY_SNIPPET, registry_path)


Capture = Callable[[list[str]], "tuple[int, str]"]


def run_acceptance_b(
    *,
    analytics: Http,
    qdrant: Http,
    center: Http,
    capture: Capture,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
    golden_path: Path,
    manifest_hashes: Sequence[str],
    prefixes: dict[str, str],
    registry_dir: str,
    project: str,
    skip_reset: bool,
    deadline_s: float,
    poll_s: float = 5,
    emit: Callable[[str], None] = print,
    baseline: dict[str, Any] | None = None,
) -> Result:
    result = Result(exit_code=EXIT_OK)
    steps = _Steps(analytics, qdrant, center, capture, clock, sleep, golden_path, manifest_hashes, prefixes,
                   registry_dir, project, skip_reset, deadline_s, poll_s, emit, baseline, result)
    try:
        steps.run()
    except SetupProblem as problem:
        emit(f"SETUP {problem}")
        result.exit_code = EXIT_SETUP
    except CheckFailed:
        result.exit_code = EXIT_FAIL
    return result


class _Steps:
    def __init__(self, analytics, qdrant, center, capture, clock, sleep, golden_path, manifest_hashes, prefixes,
                 registry_dir, project, skip_reset, deadline_s, poll_s, emit, baseline, result):
        self.analytics, self.qdrant, self.center, self.capture = analytics, qdrant, center, capture
        self.clock, self.sleep = clock, sleep
        self.golden = golden_item_count(golden_path)
        self.hashes, self.prefixes, self.project = list(manifest_hashes), prefixes, project
        self.registry_dir = registry_dir
        self.skip_reset, self.deadline_s, self.poll_s = skip_reset, deadline_s, poll_s
        self.emit, self.baseline, self.result = emit, baseline, result
        self.fingerprints: dict[str, str] = {}

    def run(self) -> None:
        try:
            self.preflight()
            # Snapshot first: a center problem then stops the run before B's index is touched.
            before = self.snapshot()
            self.reset()
            view_a, a_before = self.run_a()
            view_b = self.run_b()
            self.points(a_before)
            self.eval_only(before)
            self.pair(view_a, view_b)
            self.compare_baseline(view_b)
        except OSError as error:
            raise SetupProblem(f"lost a service mid-run: {error}") from None

    # helpers

    def check(self, n: int, ok: bool, detail: str = "") -> None:
        name = STEPS[n]
        self.result.checks.append({"step": n, "name": name, "ok": ok, "detail": detail})
        line = f"{'PASS' if ok else 'FAIL'} {n} {name}" + (f": {detail}" if detail else "")
        self.emit(line)
        if not ok:
            raise CheckFailed(line)

    def collection(self, name: str, namespace: str) -> str:
        return collection_name(self.prefixes[name], self.fingerprints[name], namespace)

    def count(self, n: int, collection: str, doc_hash: str | None = None) -> int:
        body: dict[str, Any] = {"exact": True}
        if doc_hash is not None:
            body["filter"] = {"must": [{"key": "hash", "match": {"value": doc_hash}}]}
        code, answer = self.qdrant("POST", f"/collections/{collection}/points/count", body)
        if code == 404:
            self.check(n, False, f"collection {collection} missing")
        if code != 200:
            self.check(n, False, f"Qdrant count on {collection} -> HTTP {code} {answer}")
        return answer["result"]["count"]

    def get_run(self, n: int) -> Callable[[int], dict[str, Any]]:
        def get(run_id: int) -> dict[str, Any]:
            code, body = self.analytics("GET", f"/runs/{run_id}", None)
            if code != 200 or body is None:
                self.check(n, False, f"GET /runs/{run_id} -> HTTP {code} {(body or {}).get('detail', '')}".rstrip())
            return body

        return get

    def trigger_and_wait(self, n: int, name: str, *, indexed: bool | None) -> dict[str, Any]:
        code, body = self.analytics("POST", "/runs", {"recipe": name})
        body = body or {}
        if code != 202 or body.get("status") != "PREPARING" or body.get("created") is not True:
            self.check(n, False, f"POST /runs {{recipe: {name}}} -> HTTP {code} status {body.get('status')!r} "
                                 f"created {body.get('created')!r} {body.get('detail', '')}".rstrip())
        run_id = body["id"]
        self.result.runs[name] = run_id
        self.emit(f"     run {run_id} on recipe {name} PREPARING; waiting up to {self.deadline_s:g} s")
        try:
            view = wait_terminal(self.get_run(n), run_id, deadline_s=self.deadline_s, poll_s=self.poll_s,
                                 clock=self.clock, sleep=self.sleep)
        except StepTimeout as timeout:
            self.check(n, False, str(timeout))
        self.result.views[name] = view
        problems = completion_problems(view, self.golden, indexed=indexed)
        if problems:
            self.check(n, False, "; ".join(problems))
        return view

    # steps

    def preflight(self) -> None:
        try:
            code, _ = self.analytics("GET", "/healthz", None)
            if code != 200:
                raise SetupProblem(f"GET /healthz -> HTTP {code}")
            _, recipes = self.analytics("GET", "/recipes", None)
            runs = {name: (self.analytics("GET", f"/runs?recipe={name}", None)[1] or {}).get("runs") or []
                    for name in RECIPES}
        except OSError as error:
            raise SetupProblem(f"analytics not reachable: {error}") from None
        problems = preflight_problems(recipes, runs)
        if problems:
            raise SetupProblem("; ".join(problems))
        self.fingerprints = {entry["name"]: entry["fingerprint"] for entry in recipes["recipes"]
                             if entry.get("name") in RECIPES}
        self.check(1, True, f"A {self.fingerprints['A']}, B {self.fingerprints['B']}, both reachable")

    def reset(self) -> None:
        if self.skip_reset:
            self.emit(f"SKIP 3 {STEPS[3]} (--skip-reset)")
            return
        command = reset_command_b(self.project)
        self.emit(f"     resetting recipe B's eval namespace in compose project {self.project!r}")
        code, out = self.capture(command)
        if code != 0:
            raise SetupProblem(f"reset_index exited {code}: {' '.join(command)}")
        self.check(3, True, out.strip().splitlines()[-1] if out.strip() else f"project {self.project}")

    def snapshot(self) -> Snapshot:
        try:
            code, body = self.center("GET", "/documents", None)
        except OSError as error:
            raise SetupProblem(f"center not reachable: {error}") from None
        if code != 200 or body is None:
            raise SetupProblem(f"center GET /documents -> HTTP {code}")
        try:
            snap = center_snapshot(body)
        except ValueError as error:
            raise SetupProblem(str(error)) from None
        self.check(2, True, f"{len(snap)} documents")
        return snap

    def run_a(self) -> tuple[dict[str, Any], int]:
        # A may index now or already be indexed (Decision 13): either is fine.
        view = self.trigger_and_wait(4, "A", indexed=None)
        a_eval = self.count(4, self.collection("A", "eval"))
        self.check(4, True, f"run {view['id']}, time_to_index_s {view['metrics']['time_to_index_s']}, "
                            f"{a_eval} points in {self.collection('A', 'eval')}")
        return view, a_eval

    def run_b(self) -> dict[str, Any]:
        view = self.trigger_and_wait(5, "B", indexed=not self.skip_reset)
        metrics = view["metrics"]
        self.check(5, True, f"run {view['id']}, time_to_index_s {metrics['time_to_index_s']}, "
                            f"scored {metrics['scored']}, mrr {metrics.get('mrr')}")
        return view

    def points(self, a_before: int) -> None:
        a_eval, b_eval = self.collection("A", "eval"), self.collection("B", "eval")
        if a_eval == b_eval:
            self.check(6, False, f"A and B share the collection {a_eval}")
        a_after = self.count(6, a_eval)
        b_count = self.count(6, b_eval)
        registry_path = f"{self.registry_dir}/{self.prefixes['B']}-{self.fingerprints['B']}.db"
        code, out = self.capture(registry_command(self.project, registry_path))
        if code != 0:
            self.check(6, False, f"registry read exited {code} ({registry_path})")
        try:
            registry = {str(key): int(value) for key, value in json.loads(out).items()}
        except (ValueError, AttributeError, TypeError):
            self.check(6, False, f"registry read printed no JSON object: {out.strip()[-200:]!r}")
        problems = point_check(a_before=a_before, a_after=a_after, b_count=b_count, registry=registry)
        missing = [h for h in self.hashes if self.count(6, b_eval, h) == 0]
        problems += [f"{b_eval} has no points for {h}" for h in missing]
        self.result.views["points"] = {"a_before": a_before, "a_after": a_after, "b_eval": b_count,
                                       "registry_chunks": sum(registry.values()), "registry_documents": len(registry)}
        if problems:
            self.check(6, False, "; ".join(problems))
        self.check(6, True, f"A {a_after} points unchanged; B {b_count} points = registry sum over "
                            f"{len(registry)} documents; every manifest hash in {b_eval}")

    def eval_only(self, before: Snapshot) -> None:
        b_user = self.collection("B", "user")
        users = self.count(7, b_user)
        self.result.views["points"]["b_user"] = users
        if users:
            self.check(7, False, f"{users} points in {b_user}, want 0")
        code, body = self.center("GET", "/documents", None)
        if code != 200 or body is None:
            self.check(7, False, f"center GET /documents -> HTTP {code}")
        try:
            after = center_snapshot(body)
        except ValueError as error:
            self.check(7, False, str(error))
        diff = center_diff(before, after)
        if diff:
            self.check(7, False, "center changed: " + "; ".join(diff))
        self.check(7, True, f"{b_user} empty; center's {len(after)} documents unchanged")

    def pair(self, view_a: dict[str, Any], view_b: dict[str, Any]) -> None:
        problems = [f"{key} {view_a.get(key)!r} != {view_b.get(key)!r}" for key in PAIR_FIELDS
                    if view_a.get(key) != view_b.get(key)]
        if view_a.get("fingerprint") == view_b.get("fingerprint"):
            problems.append(f"same fingerprint {view_a.get('fingerprint')!r}")
        for view in (view_a, view_b):
            code, body = self.analytics("GET", f"/runs/{view['id']}/questions", None)
            got = len((body or {}).get("questions") or [])
            if code != 200 or got != self.golden:
                problems.append(f"run {view['id']} has {got} records (HTTP {code}), golden has {self.golden}")
        if problems:
            self.check(8, False, "; ".join(problems))
        self.check(8, True, f"runs {view_a['id']} and {view_b['id']}: golden {view_a['golden_version']}, "
                            f"corpus {view_a['corpus_hash']}, k {view_a['k']}; {self.golden} records each")

    def compare_baseline(self, view_b: dict[str, Any]) -> None:
        if self.baseline is None:
            return
        diffs = compare_metrics(self.baseline, view_b)
        self.check(9, not diffs, "; ".join(diffs) or f"same metrics as baseline run {self.baseline.get('id')}")


# CLI


def _capture(argv: list[str]) -> tuple[int, str]:
    # stderr goes straight to the terminal, so a failed exec shows its own message.
    done = subprocess.run(argv, cwd=REPO, check=False, stdout=subprocess.PIPE, text=True)
    return done.returncode, done.stdout


def _toml(path: Path) -> dict[str, Any]:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Recipe B acceptance against a running `make stack-b`.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8090", help="analytics")
    parser.add_argument("--qdrant-url", default="http://127.0.0.1:6333")
    parser.add_argument("--center-url", default="http://127.0.0.1:8080")
    parser.add_argument("--compose-project", default=default_compose_project(REPO),
                        help="compose project of the stack (default: the Makefile rule for this checkout)")
    parser.add_argument("--skip-reset", action="store_true",
                        help="keep B's eval index: B's run is then 'already indexed' (L2)")
    parser.add_argument("--deadline-s", type=float, default=1800, help="per-run wait for a terminal status")
    parser.add_argument("--out", type=Path, help="write the checks, run ids, run views and counts as JSON")
    parser.add_argument("--baseline", type=Path, help="an earlier --out file: B's metrics must be identical (L2)")
    args = parser.parse_args(argv)

    baseline = None
    if args.baseline is not None:
        baseline = json.loads(args.baseline.read_text(encoding="utf-8"))["views"]["B"]
    manifest = json.loads((REPO / "evals" / "corpus-manifest.json").read_text(encoding="utf-8"))
    result = run_acceptance_b(
        analytics=urllib_http(args.base_url),
        qdrant=urllib_http(args.qdrant_url),
        center=urllib_http(args.center_url),
        capture=_capture,
        clock=time.monotonic,
        sleep=time.sleep,
        golden_path=REPO / "evals" / "golden.jsonl",
        manifest_hashes=[document["doc_hash"] for document in manifest["documents"]],
        prefixes={name: _toml(path)["rag"]["collection_prefix"] for name, path in RECIPE_CONFIGS.items()},
        # In rag-consumer-b: the registry is <[sqlite].dir>/<prefix>-<fingerprint>.db (rag-service).
        registry_dir=_toml(RECIPE_CONFIGS["B"])["sqlite"]["dir"],
        project=args.compose_project,
        skip_reset=args.skip_reset,
        deadline_s=args.deadline_s,
        baseline=baseline,
    )
    if args.out is not None:
        args.out.write_text(json.dumps({"exit_code": result.exit_code, "checks": result.checks,
                                        "runs": result.runs, "views": result.views}, indent=2) + "\n")
    print({EXIT_OK: "recipe B acceptance: PASS", EXIT_FAIL: "recipe B acceptance: FAIL",
           EXIT_SETUP: "recipe B acceptance: not run (setup)"}[result.exit_code])
    return result.exit_code


if __name__ == "__main__":
    sys.exit(main())
