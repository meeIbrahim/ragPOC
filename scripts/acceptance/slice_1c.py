"""Slice 1c acceptance against a running `make stack-b` (epic 3 #11, spec eval-compare.md D4, plan PD8).

Triggers recipe A, then recipe B, waits for both to reach COMPLETE and checks GET /compare (L1-L6).
Stdlib only, and it never touches an index: run it on a stack whose eval indexes you are happy to
use as they are. It imports nothing from the analytics package, so it carries its own McNemar
(PD9), pinned to the same reference table as analytics' (S2 / N1).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from recipe_b import completion_problems, preflight_problems
from slice_1b import (
    EXIT_FAIL,
    EXIT_OK,
    EXIT_SETUP,
    REPO,
    CheckFailed,
    Http,
    Result,
    SetupProblem,
    StepTimeout,
    golden_item_count,
    urllib_http,
    wait_terminal,
)

RECIPES = ("A", "B")
PER_K_METRICS = ("recall_at", "mean_coverage_at")
SCALAR_METRICS = ("mrr", "latency_p50_ms", "latency_p95_ms", "time_to_index_s")
METRIC_ORDER = ("recall_at", "mrr", "mean_coverage_at", "latency_p50_ms", "latency_p95_ms", "time_to_index_s")
PAIR_FIELDS = ("golden_version", "corpus_hash", "k")
PRIMARY_K = "5"
STEPS = {
    1: "preflight",
    2: "trigger A, then B queued behind it",
    3: "compare refuses a queued run (L1)",
    4: "both runs COMPLETE",
    5: "A vs B compare matches both run views (L2)",
    6: "self-compare is empty (L3)",
    7: "B vs A mirrors A vs B (L4)",
}


def mcnemar_exact(b: int, c: int) -> float:
    """Exact two-sided McNemar p-value; the same arithmetic as analytics.compare.mcnemar_exact."""
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(b, c) + 1))
    return min(1.0, (2 * tail) / 2**n)


def _same(x: Any, y: Any) -> bool:
    if x is None or y is None:
        return x is None and y is None
    return math.isclose(x, y, rel_tol=1e-12, abs_tol=1e-12)


def _metric_pairs(body: dict[str, Any]) -> list[tuple[str, str | None, dict[str, Any]]]:
    """(metric, k or None, {a, b, delta}) for every metric in a compare body, in METRIC_ORDER."""
    metrics = body.get("metrics") or {}
    pairs: list[tuple[str, str | None, dict[str, Any]]] = []
    for name in METRIC_ORDER:
        value = metrics.get(name) or {}
        if name in PER_K_METRICS:
            pairs += [(name, k, value[k]) for k in sorted(value, key=int)]
        else:
            pairs.append((name, None, value))
    return pairs


def _label(name: str, k: str | None) -> str:
    return f"metrics.{name}" if k is None else f"metrics.{name}[{k}]"


def check_compare(body: dict[str, Any], view_a: dict[str, Any], view_b: dict[str, Any]) -> list[str]:
    """Problems with a /compare body against the two GET /runs/{id} views it compares, first
    mismatch first: identity, pair fields, same_fingerprint, n_questions, metric values and deltas,
    flip counts against the recall difference (S1)."""
    problems: list[str] = []
    for side, run in (("a", view_a), ("b", view_b)):
        got = (body.get(side) or {}).get("id")
        if got != run["id"]:
            problems.append(f"{side}.id {got!r} != run {run['id']}")
    for field in PAIR_FIELDS:
        if body.get(field) != view_a.get(field):
            problems.append(f"{field} {body.get(field)!r} != run {view_a.get(field)!r}")
    same = view_a.get("fingerprint") is not None and view_a.get("fingerprint") == view_b.get("fingerprint")
    if body.get("same_fingerprint") is not same:
        problems.append(f"same_fingerprint {body.get('same_fingerprint')!r} != {same} "
                        f"(fingerprints {view_a.get('fingerprint')}, {view_b.get('fingerprint')})")
    ma, mb = view_a.get("metrics") or {}, view_b.get("metrics") or {}
    n = body.get("n_questions")
    for run, metrics in ((view_a, ma), (view_b, mb)):
        if n != metrics.get("scored"):
            problems.append(f"n_questions {n!r} != scored {metrics.get('scored')!r} (run {run['id']})")
    for name, k, pair in _metric_pairs(body):
        label = _label(name, k)
        for side, run, metrics in (("a", view_a, ma), ("b", view_b, mb)):
            want = metrics.get(name) if k is None else (metrics.get(name) or {}).get(k)
            if not _same(pair.get(side), want):
                problems.append(f"{label}.{side} {pair.get(side)!r} != run {run['id']} {want!r}")
        a, b = pair.get("a"), pair.get("b")
        want_delta = None if a is None or b is None else b - a
        if not _same(pair.get("delta"), want_delta):
            problems.append(f"{label}.delta {pair.get('delta')!r} != b - a {want_delta!r}")
    recall_a, recall_b = ma.get("recall_at") or {}, mb.get("recall_at") or {}
    for k, flips in sorted((body.get("flips") or {}).items(), key=lambda item: int(item[0])):
        a_count, b_count = flips.get("a_only_count"), flips.get("b_only_count")
        for side, count in (("a_only", a_count), ("b_only", b_count)):
            if count != len(flips.get(side) or []):
                problems.append(f"flips[{k}]: {side}_count {count!r} != {len(flips.get(side) or [])} listed")
        if k in recall_a and k in recall_b and isinstance(n, int):
            difference = recall_a[k] - recall_b[k]
            if not isinstance(a_count, int) or not isinstance(b_count, int) or \
                    abs((a_count - b_count) - n * difference) > 1e-9:
                problems.append(f"flips[{k}]: a_only {a_count} - b_only {b_count} != scored {n} "
                                f"x recall difference {difference!r}")
    return problems


def check_p_value(body: dict[str, Any]) -> list[str]:
    """The McNemar block agrees with the k = 5 flips, and its p-value with a recomputation (S2)."""
    block = body.get("mcnemar")
    if block is None:
        return [f"no McNemar block: {body.get('mcnemar_absent_reason')}"]
    problems: list[str] = []
    five = (body.get("flips") or {}).get(PRIMARY_K) or {}
    for side in ("a_only", "b_only"):
        if block.get(side) != five.get(f"{side}_count"):
            problems.append(f"mcnemar.{side} {block.get(side)!r} != flips[5] {five.get(f'{side}_count')!r}")
    a_only, b_only = block.get("a_only"), block.get("b_only")
    if not isinstance(a_only, int) or not isinstance(b_only, int):
        return problems + [f"mcnemar counts {a_only!r}, {b_only!r} are not integers"]
    if block.get("discordant") != a_only + b_only:
        problems.append(f"mcnemar.discordant {block.get('discordant')!r} != {a_only + b_only}")
    if block.get("n_questions") != body.get("n_questions"):
        problems.append(f"mcnemar.n_questions {block.get('n_questions')!r} != {body.get('n_questions')!r}")
    expected = mcnemar_exact(a_only, b_only)
    if not _same(block.get("p_value"), expected):
        problems.append(f"mcnemar.p_value {block.get('p_value')!r} != recomputed {expected!r}")
    return problems


def _swapped(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**entry, "a_first_hit_rank": entry.get("b_first_hit_rank"),
             "b_first_hit_rank": entry.get("a_first_hit_rank")} for entry in entries]


def check_mirror(ab: dict[str, Any], ba: dict[str, Any]) -> list[str]:
    """`?a=B&b=A` is `?a=A&b=B` seen from the other side: values swap, deltas negate, a_only and
    b_only swap with their ranks, the p-value is equal (L4)."""
    problems: list[str] = []
    if (ab.get("a") or {}).get("id") != (ba.get("b") or {}).get("id") or \
            (ab.get("b") or {}).get("id") != (ba.get("a") or {}).get("id"):
        problems.append(f"run ids not swapped: {ab.get('a')} / {ab.get('b')} vs {ba.get('a')} / {ba.get('b')}")
    mirrored = {(name, k): pair for name, k, pair in _metric_pairs(ba)}
    for name, k, pair in _metric_pairs(ab):
        other = mirrored.get((name, k), {})
        label = _label(name, k)
        if not (_same(pair.get("a"), other.get("b")) and _same(pair.get("b"), other.get("a"))):
            problems.append(f"{label} values not swapped: {pair} vs {other}")
        delta, back = pair.get("delta"), other.get("delta")
        if not _same(delta, None if back is None else -back):
            problems.append(f"{label}.delta {delta!r} != -{back!r}")
    flips_ab, flips_ba = ab.get("flips") or {}, ba.get("flips") or {}
    if set(flips_ab) != set(flips_ba):
        problems.append(f"flip ks differ: {sorted(flips_ab)} vs {sorted(flips_ba)}")
    for k in sorted(set(flips_ab) & set(flips_ba), key=int):
        one, two = flips_ab[k], flips_ba[k]
        if one.get("a_only") != _swapped(two.get("b_only") or []) or \
                one.get("b_only") != _swapped(two.get("a_only") or []):
            problems.append(f"flips[{k}]: a_only and b_only not swapped")
    p_ab = (ab.get("mcnemar") or {}).get("p_value")
    p_ba = (ba.get("mcnemar") or {}).get("p_value")
    if not _same(p_ab, p_ba):
        problems.append(f"mcnemar.p_value {p_ab!r} != {p_ba!r}")
    if ab.get("same_fingerprint") is not ba.get("same_fingerprint"):
        problems.append(f"same_fingerprint {ab.get('same_fingerprint')!r} != {ba.get('same_fingerprint')!r}")
    return problems


def check_self(body: dict[str, Any]) -> list[str]:
    """A run compared with itself: no flips, every delta 0, p 1.0, same fingerprint (L3)."""
    problems: list[str] = []
    for k, flips in sorted((body.get("flips") or {}).items(), key=lambda item: int(item[0])):
        if flips.get("a_only_count") or flips.get("b_only_count"):
            problems.append(f"flips[{k}]: {flips.get('a_only_count')} / {flips.get('b_only_count')}, want none")
    for name, k, pair in _metric_pairs(body):
        if pair.get("delta") not in (0, None) or (pair.get("delta") is None and pair.get("a") is not None):
            problems.append(f"{_label(name, k)}.delta {pair.get('delta')!r}, want 0")
    p = (body.get("mcnemar") or {}).get("p_value")
    if p != 1.0:
        problems.append(f"mcnemar.p_value {p!r}, want 1.0")
    if body.get("same_fingerprint") is not True:
        problems.append(f"same_fingerprint {body.get('same_fingerprint')!r}, want True")
    return problems


def _number(value: Any, signed: bool = False) -> str:
    if value is None:
        return "null"
    return f"{value:+.4g}" if signed else f"{value:.4g}"


def summary_lines(body: dict[str, Any]) -> list[str]:
    """The one-screen L6 summary: per metric a / b / delta, flips per k, McNemar with n."""
    a, b = body["a"], body["b"]
    lines = [f"A = run {a['id']} ({a['recipe']}), B = run {b['id']} ({b['recipe']}), "
             f"{body['n_questions']} scored questions, scorer {body['scorer_version']}"]
    for name, k, pair in _metric_pairs(body):
        label = name if k is None else f"{name}[{k}]"
        lines.append(f"{label:<22} a {_number(pair.get('a')):>8}  b {_number(pair.get('b')):>8}  "
                     f"delta {_number(pair.get('delta'), signed=True):>8}")
    for k, flips in sorted(body["flips"].items(), key=lambda item: int(item[0])):
        lines.append(f"flips k={k}: A only {flips['a_only_count']}, B only {flips['b_only_count']}")
        for side, who in (("a_only", "A"), ("b_only", "B")):
            if flips[side]:
                listed = ", ".join(f"{e['id']} ({e['a_first_hit_rank']} vs {e['b_first_hit_rank']})"
                                   for e in flips[side])
                lines.append(f"    {who} only: {listed}")
    block = body.get("mcnemar")
    if block is None:
        lines.append(f"McNemar Hit@5: not computed ({body.get('mcnemar_absent_reason')})")
    else:
        lines.append(f"McNemar Hit@5: p = {block['p_value']}, n = {block['n_questions']} "
                     f"({block['a_only']} vs {block['b_only']} discordant)")
    return lines


def run_acceptance_1c(
    *,
    http: Http,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
    golden_path: Path,
    deadline_s: float,
    poll_s: float = 5,
    emit: Callable[[str], None] = print,
) -> Result:
    result = Result(exit_code=EXIT_OK)
    steps = _Steps(http, clock, sleep, golden_item_count(golden_path), deadline_s, poll_s, emit, result)
    try:
        steps.run()
    except SetupProblem as problem:
        emit(f"SETUP {problem}")
        result.exit_code = EXIT_SETUP
    except CheckFailed:
        result.exit_code = EXIT_FAIL
    return result


class _Steps:
    def __init__(self, http, clock, sleep, golden_count, deadline_s, poll_s, emit, result):
        self.http, self.clock, self.sleep = http, clock, sleep
        self.golden_count, self.deadline_s, self.poll_s = golden_count, deadline_s, poll_s
        self.emit, self.result = emit, result

    def run(self) -> None:
        self.preflight()
        run_a, run_b = self.trigger()
        self.refuse_queued(run_a, run_b)
        view_a, view_b = self.wait_both(run_a, run_b)
        ab = self.compare_pair(view_a, view_b)
        self.compare_self(view_a)
        self.compare_mirror(view_a, view_b, ab)
        for line in summary_lines(ab):
            self.emit(line)

    def check(self, n: int, ok: bool, detail: str = "") -> None:
        name = STEPS[n]
        self.result.checks.append({"step": n, "name": name, "ok": ok, "detail": detail})
        line = f"{'PASS' if ok else 'FAIL'} {n} {name}" + (f": {detail}" if detail else "")
        self.emit(line)
        if not ok:
            raise CheckFailed(line)

    def get(self, n: int, path: str, want_code: int = 200) -> Any:
        code, body = self.http("GET", path, None)
        if code != want_code:
            self.check(n, False, f"GET {path} -> HTTP {code} (want {want_code}) {(body or {}).get('detail', '')}".rstrip())
        return body

    def preflight(self) -> None:
        try:
            code, _ = self.http("GET", "/healthz", None)
            if code != 200:
                raise SetupProblem(f"GET /healthz -> HTTP {code}")
            _, recipes = self.http("GET", "/recipes", None)
            runs = {name: (self.http("GET", f"/runs?recipe={name}", None)[1] or {}).get("runs", [])
                    for name in RECIPES}
        except OSError as error:
            raise SetupProblem(f"analytics not reachable: {error}") from None
        problems = preflight_problems(recipes, runs)
        if problems:
            raise SetupProblem("; ".join(problems))
        self.check(1, True, "A and B configured, reachable, different fingerprints, idle")

    def trigger(self) -> tuple[int, int]:
        ids = []
        for name, want in (("A", "PREPARING"), ("B", "QUEUED")):
            code, body = self.http("POST", "/runs", {"recipe": name})
            body = body or {}
            if code != 202 or body.get("status") != want or body.get("created") is not True:
                self.check(2, False, f"trigger {name} -> HTTP {code} status {body.get('status')!r} "
                                     f"created {body.get('created')!r} (want 202 {want} created) "
                                     f"{body.get('detail', '')}".rstrip())
            self.result.runs[name] = body["id"]
            ids.append(body["id"])
        self.check(2, True, f"A run {ids[0]} PREPARING, B run {ids[1]} QUEUED")
        return ids[0], ids[1]

    def refuse_queued(self, run_a: int, run_b: int) -> None:
        # B is `a`, so it is checked first (A5 step 3); it cannot start while A runs (PD8).
        body = self.get(3, f"/compare?a={run_b}&b={run_a}", want_code=409) or {}
        want = f"run {run_b} is QUEUED; only COMPLETE runs are compared"
        self.check(3, body.get("detail") == want, f"409 {body.get('detail')!r}")

    def wait_both(self, run_a: int, run_b: int) -> tuple[dict[str, Any], dict[str, Any]]:
        views = {}
        for name, run_id in (("A", run_a), ("B", run_b)):
            try:
                view = wait_terminal(lambda rid: self.get(4, f"/runs/{rid}"), run_id, deadline_s=self.deadline_s,
                                     poll_s=self.poll_s, clock=self.clock, sleep=self.sleep)
            except StepTimeout as timeout:
                self.check(4, False, str(timeout))
            self.result.views[name] = view
            # No reset here: a run may index from scratch or find everything indexed.
            problems = completion_problems(view, self.golden_count, indexed=None)
            if problems:
                self.check(4, False, "; ".join(problems))
            views[name] = view
        detail = ", ".join(f"{name} run {view['id']} time_to_index_s {view['metrics']['time_to_index_s']}"
                           for name, view in views.items())
        self.check(4, True, detail)
        return views["A"], views["B"]

    def compare_pair(self, view_a: dict[str, Any], view_b: dict[str, Any]) -> dict[str, Any]:
        body = self.get(5, f"/compare?a={view_a['id']}&b={view_b['id']}")
        self.result.views["compare_ab"] = body
        problems = check_compare(body, view_a, view_b) + check_p_value(body)
        if body.get("same_fingerprint") is not False:
            problems.append(f"same_fingerprint {body.get('same_fingerprint')!r} on an A vs B compare")
        if problems:
            self.check(5, False, "; ".join(problems))
        block = body["mcnemar"]
        self.check(5, True, f"p = {block['p_value']}, n = {block['n_questions']}")
        return body

    def compare_self(self, view_a: dict[str, Any]) -> None:
        body = self.get(6, f"/compare?a={view_a['id']}&b={view_a['id']}")
        self.result.views["compare_aa"] = body
        problems = check_compare(body, view_a, view_a) + check_self(body)
        self.check(6, not problems, "; ".join(problems) or f"run {view_a['id']} vs itself")

    def compare_mirror(self, view_a: dict[str, Any], view_b: dict[str, Any], ab: dict[str, Any]) -> None:
        body = self.get(7, f"/compare?a={view_b['id']}&b={view_a['id']}")
        self.result.views["compare_ba"] = body
        problems = check_compare(body, view_b, view_a) + check_mirror(ab, body)
        self.check(7, not problems, "; ".join(problems) or "values swap, deltas negate, p equal")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Slice 1c acceptance (A vs B compare) against a running `make stack-b`.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8090", help="analytics")
    parser.add_argument("--deadline-s", type=float, default=1800, help="per-run wait for a terminal status")
    parser.add_argument("--out", type=Path, help="write the checks, run ids, run views and compare bodies as JSON")
    args = parser.parse_args(argv)

    result = run_acceptance_1c(
        http=urllib_http(args.base_url),
        clock=time.monotonic,
        sleep=time.sleep,
        golden_path=REPO / "evals" / "golden.jsonl",
        deadline_s=args.deadline_s,
    )
    if args.out is not None:
        args.out.write_text(json.dumps({"exit_code": result.exit_code, "checks": result.checks,
                                        "runs": result.runs, "views": result.views}, indent=2) + "\n")
    print({EXIT_OK: "slice 1c acceptance: PASS", EXIT_FAIL: "slice 1c acceptance: FAIL",
           EXIT_SETUP: "slice 1c acceptance: not run (setup)"}[result.exit_code])
    return result.exit_code


if __name__ == "__main__":
    sys.exit(main())
