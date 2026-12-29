"""Slice 1b acceptance against a running compose stack (epic 3 #9, spec eval-compose.md A7).

Stdlib only: it talks to analytics over HTTP and resets the eval index with one
`docker compose exec`. It imports nothing from the analytics package.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
EXIT_OK, EXIT_FAIL, EXIT_SETUP = 0, 1, 2
ACTIVE = frozenset({"PREPARING", "COLLECTING", "SCORING"})
RECIPE = "A"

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


Http = Callable[[str, str, "dict[str, Any] | None"], "tuple[int, dict[str, Any] | None]"]


class SetupProblem(Exception):
    """Preflight or environment problem: nothing was tested, exit 2."""


class CheckFailed(Exception):
    """A slice 1b check failed: later steps depend on it, so the run stops here, exit 1."""


@dataclass
class Result:
    exit_code: int
    checks: list[dict[str, Any]] = field(default_factory=list)
    runs: dict[str, int] = field(default_factory=dict)
    views: dict[str, Any] = field(default_factory=dict)


def reset_command(project: str) -> list[str]:
    # In the container: compose's registry lives in /data/rag, and a host reset_index against the
    # compose stack clears Qdrant but not that registry (#0 gotcha).
    return [
        "docker", "compose", "-p", project, "exec", "-T", "rag-consumer",
        "python", "-m", "rag.tools.reset_index", "--namespace", "eval", "--yes",
    ]


def run_acceptance(
    *,
    http: Http,
    run_cmd: Callable[[list[str]], int],
    clock: Callable[[], float],
    sleep: Callable[[float], None],
    golden_path: Path,
    project: str,
    skip_reset: bool,
    deadline_s: float,
    poll_s: float = 5,
    emit: Callable[[str], None] = print,
    expected_sha: str | None = None,
) -> Result:
    result = Result(exit_code=EXIT_OK)
    steps = _Steps(http, run_cmd, clock, sleep, golden_path, project, skip_reset, deadline_s, poll_s, emit, result)
    steps.expected_sha = expected_sha
    try:
        steps.run()
    except SetupProblem as problem:
        emit(f"SETUP {problem}")
        result.exit_code = EXIT_SETUP
    except CheckFailed:
        result.exit_code = EXIT_FAIL
    return result


class _Steps:
    def __init__(self, http, run_cmd, clock, sleep, golden_path, project, skip_reset, deadline_s, poll_s, emit, result):
        self.http, self.run_cmd, self.clock, self.sleep = http, run_cmd, clock, sleep
        self.golden_path, self.project, self.skip_reset = golden_path, project, skip_reset
        self.deadline_s, self.poll_s, self.emit, self.result = deadline_s, poll_s, emit, result
        self.expected_sha: str | None = None

    def run(self) -> None:
        self.preflight()
        self.reset()
        run1 = self.trigger_first()
        run2 = self.trigger_queued()
        self.cancel_queued(run2)
        run3 = self.queue_next_and_refuse_active_cancel(run1)
        first, second = self.wait_both(run1, run3)
        self.identical_metrics(first, second)
        self.records_and_provenance(first, second)

    # helpers

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, Any]:
        return self.http(method, path, body)

    def check(self, n: int, name: str, ok: bool, detail: str = "") -> None:
        self.result.checks.append({"step": n, "name": name, "ok": ok, "detail": detail})
        line = f"{'PASS' if ok else 'FAIL'} {n} {name}" + (f": {detail}" if detail else "")
        self.emit(line)
        if not ok:
            raise CheckFailed(line)

    def expect(self, n: int, name: str, got: tuple[int, Any], want_code: int, /, **fields: Any) -> dict[str, Any]:
        code, body = got
        body = body or {}
        wrong = [f"{key}={body.get(key)!r} (want {want!r})" for key, want in fields.items() if body.get(key) != want]
        if code != want_code:
            wrong.insert(0, f"HTTP {code} (want {want_code}) {body.get('detail', '')}".rstrip())
        if wrong:
            self.check(n, name, False, "; ".join(wrong))
        return body

    def get_run(self, run_id: int) -> dict[str, Any]:
        code, body = self.call("GET", f"/runs/{run_id}")
        if code != 200 or body is None:
            self.check(7, "both runs COMPLETE, queued run after the active one", False,
                       f"GET /runs/{run_id} -> HTTP {code} {(body or {}).get('detail', '')}".rstrip())
        return body

    # steps

    def preflight(self) -> None:
        try:
            code, _ = self.call("GET", "/healthz")
            if code != 200:
                raise SetupProblem(f"GET /healthz -> HTTP {code}")
            _, recipes = self.call("GET", "/recipes")
            _, runs = self.call("GET", f"/runs?recipe={RECIPE}")
        except OSError as error:
            raise SetupProblem(f"analytics not reachable: {error}") from None
        recipe = next((r for r in (recipes or {}).get("recipes", []) if r.get("name") == RECIPE), None)
        if recipe is None or not recipe.get("configured"):
            raise SetupProblem(f"recipe {RECIPE} is not configured in analytics")
        if not recipe.get("reachable") or not recipe.get("fingerprint"):
            raise SetupProblem(f"recipe {RECIPE} unreachable: {recipe.get('probe_error')}")
        busy = [r for r in (runs or {}).get("runs", []) if r.get("status") in ACTIVE | {"QUEUED"}]
        if busy:
            listed = ", ".join(f"run {r['id']} {r['status']}" for r in busy)
            raise SetupProblem(f"recipe {RECIPE} already has {listed}; wait for it or cancel it first")
        self.check(1, "preflight", True, f"recipe {RECIPE} fingerprint {recipe['fingerprint'][:12]}")

    def reset(self) -> None:
        if self.skip_reset:
            self.emit("SKIP 2 eval index reset (--skip-reset)")
            return
        command = reset_command(self.project)
        self.emit(f"     resetting the eval namespace in compose project {self.project!r}")
        code = self.run_cmd(command)
        if code != 0:
            raise SetupProblem(f"reset_index exited {code}: {' '.join(command)}")
        self.check(2, "eval index reset", True, f"project {self.project}")

    def trigger_first(self) -> int:
        body = self.expect(3, "trigger starts a run", self.call("POST", "/runs", {"recipe": RECIPE}), 202,
                           status="PREPARING", created=True)
        self.result.runs["run1"] = body["id"]
        self.check(3, "trigger starts a run", True, f"run {body['id']} PREPARING")
        return body["id"]

    def trigger_queued(self) -> int:
        body = self.expect(4, "trigger while active is queued", self.call("POST", "/runs", {"recipe": RECIPE}), 202,
                           status="QUEUED", queue_position=1, created=True)
        run2 = body["id"]
        self.result.runs["run2"] = run2
        self.expect(4, "trigger while active is queued", self.call("POST", "/runs", {"recipe": RECIPE}), 202,
                    id=run2, created=False)
        self.check(4, "trigger while active is queued", True, f"run {run2} QUEUED at 1; repeat trigger returns it")
        return run2

    def cancel_queued(self, run2: int) -> None:
        name = "cancel removes a queued run"
        self.expect(5, name, self.call("POST", f"/runs/{run2}/cancel"), 200, cancelled=True)
        self.expect(5, name, self.call("GET", f"/runs/{run2}"), 404)
        self.expect(5, name, self.call("POST", f"/runs/{run2}/cancel"), 404)
        self.check(5, name, True, f"run {run2} gone; second cancel 404")

    def queue_next_and_refuse_active_cancel(self, run1: int) -> int:
        name = "queue next run; active run cannot be cancelled"
        body = self.expect(6, name, self.call("POST", "/runs", {"recipe": RECIPE}), 202, status="QUEUED", created=True)
        run3 = body["id"]
        self.result.runs["run3"] = run3
        code, refused = self.call("POST", f"/runs/{run1}/cancel")
        detail = (refused or {}).get("detail", "")
        if code != 409 or not re.match(rf"run {run1} is ({'|'.join(sorted(ACTIVE))});", detail):
            self.check(6, name, False, f"cancel of active run {run1} -> HTTP {code} {detail!r}")
        self.check(6, name, True, f"run {run3} QUEUED; cancel run {run1} -> 409")
        return run3

    def wait_both(self, run1: int, run3: int) -> tuple[dict[str, Any], dict[str, Any]]:
        name = "both runs COMPLETE, queued run after the active one"
        try:
            first = self.wait(run1)
            self.result.views["run1"] = first
            self.complete(first, indexed=not self.skip_reset)
            second = self.wait(run3)
            self.result.views["run3"] = second
            self.complete(second, indexed=False)
        except StepTimeout as timeout:
            self.check(7, name, False, str(timeout))
        if _instant(second["preparing_started_at"]) < _instant(first["finished_at"]):
            self.check(7, name, False, f"run {run3} started {second['preparing_started_at']} before run {run1} "
                                       f"finished {first['finished_at']}")
        first_index = first["metrics"]["time_to_index_s"]
        self.check(7, name, True, f"run {run1} time_to_index_s {first_index}, scored {first['metrics']['scored']}; "
                                  f"run {run3} already indexed")
        return first, second

    def wait(self, run_id: int) -> dict[str, Any]:
        return wait_terminal(self.get_run, run_id, deadline_s=self.deadline_s, poll_s=self.poll_s,
                             clock=self.clock, sleep=self.sleep)

    def complete(self, view: dict[str, Any], *, indexed: bool) -> None:
        name = "both runs COMPLETE, queued run after the active one"
        if view["status"] != "COMPLETE":
            self.check(7, name, False, f"run {view['id']} {view['status']}: {view.get('failure_reason')}")
        metrics = view.get("metrics")
        if metrics is None:
            self.check(7, name, False, f"run {view['id']} has no metrics (metrics_status {view.get('metrics_status')!r})")
        # Guards "identical metrics" against two equally empty runs: every answerable item scored,
        # none errored or timed out.
        golden = golden_item_count(self.golden_path)
        counts = {key: metrics.get(key) for key in ("scored", "excluded", "errored", "timeouts")}
        if counts["errored"] or counts["timeouts"] or not counts["scored"] or \
                (counts["scored"] or 0) + (counts["excluded"] or 0) != golden:
            self.check(7, name, False, f"run {view['id']} counts {counts}, golden has {golden} items")
        index_time = metrics.get("time_to_index_s")
        if indexed and index_time is None:
            self.check(7, name, False, f"run {view['id']} time_to_index_s is null: the reset did not empty the index")
        if not indexed and index_time is not None:
            self.check(7, name, False, f"run {view['id']} time_to_index_s {index_time}, want null (already indexed)")

    def identical_metrics(self, first: dict[str, Any], second: dict[str, Any]) -> None:
        diffs = compare_metrics(first, second)
        self.check(8, "identical metrics", not diffs, "; ".join(diffs) or f"mrr {first['metrics']['mrr']}")

    def records_and_provenance(self, first: dict[str, Any], second: dict[str, Any]) -> None:
        name = "one record per golden item; analytics_sha recorded"
        want = golden_item_count(self.golden_path)
        for view in (first, second):
            code, body = self.call("GET", f"/runs/{view['id']}/questions")
            got = len((body or {}).get("questions") or [])
            if code != 200 or got != want:
                self.check(9, name, False, f"run {view['id']} has {got} records (HTTP {code}), golden has {want}")
        shas = {first.get("analytics_sha"), second.get("analytics_sha")}
        if len(shas) != 1 or "unknown" in shas or None in shas:
            self.check(9, name, False, f"analytics_sha {sorted(map(str, shas))}")
        if self.expected_sha is not None and shas != {self.expected_sha}:
            self.check(9, name, False, f"analytics_sha {sorted(map(str, shas))}, want GIT_SHA {self.expected_sha!r}")
        self.check(9, name, True, f"{want} records each; analytics_sha {shas.pop()}")


def _instant(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


# CLI


def urllib_http(base_url: str, timeout_s: float = 30) -> Http:
    def call(method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, Any]:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            base_url.rstrip("/") + path, data=data, method=method,
            headers={"Content-Type": "application/json"} if data is not None else {},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout_s) as response:
                return response.status, _json(response.read())
        except urllib.error.HTTPError as error:  # a 4xx/5xx is an answer, not a transport failure
            return error.code, _json(error.read())

    return call


def _json(raw: bytes) -> Any:
    try:
        return json.loads(raw) if raw else None
    except json.JSONDecodeError:
        return {"detail": raw.decode(errors="replace")[:200]}


def _subprocess(argv: list[str]) -> int:
    return subprocess.run(argv, cwd=REPO, check=False).returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Slice 1b acceptance against a running `make stack`.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8090")
    parser.add_argument("--compose-project", default=default_compose_project(REPO),
                        help="compose project of the stack (default: the Makefile rule for this checkout)")
    parser.add_argument("--skip-reset", action="store_true",
                        help="keep the eval index: both runs are then 'already indexed' (L2)")
    parser.add_argument("--deadline-s", type=float, default=1800, help="per-run wait for a terminal status")
    parser.add_argument("--out", type=Path, help="write the checks, run ids and run views as JSON")
    args = parser.parse_args(argv)

    result = run_acceptance(
        http=urllib_http(args.base_url),
        run_cmd=_subprocess,
        clock=time.monotonic,
        sleep=time.sleep,
        golden_path=REPO / "evals" / "golden.jsonl",
        project=args.compose_project,
        skip_reset=args.skip_reset,
        deadline_s=args.deadline_s,
        # Set when run next to `make stack`'s value: catches runs made by a stale image.
        expected_sha=os.environ.get("GIT_SHA") or None,
    )
    if args.out is not None:
        args.out.write_text(json.dumps({"exit_code": result.exit_code, "checks": result.checks,
                                        "runs": result.runs, "views": result.views}, indent=2) + "\n")
    print({EXIT_OK: "slice 1b acceptance: PASS", EXIT_FAIL: "slice 1b acceptance: FAIL",
           EXIT_SETUP: "slice 1b acceptance: not run (setup)"}[result.exit_code])
    return result.exit_code


if __name__ == "__main__":
    sys.exit(main())
