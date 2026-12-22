"""Compare passes 0, 2 and 3 with pass 1, question by question. Standard library only.
Writes results/determinism.json (its only writer).

    python3 scripts/spikes/eval-e2e/diff_passes.py
"""

from __future__ import annotations

import argparse
import sys
from typing import Any

from common import EXIT_OK, fail, manifest_documents, read_json, results_path, utc_now, write_json_atomic
from spikelib import Hit, classify, hit_key, run_verdict

BASE_PASS = 1
COMPARED = {0: "re-index (pass 0 after round 1 vs pass 1 after round 2)",
            2: "back to back",
            3: "after ollama stop + rag-server restart"}
FULL_K = 10


def _hits(question: dict[str, Any]) -> list[Hit]:
    return [Hit(doc_hash=h["doc_hash"], text=h["text"], score=h["score"]) for h in question["hits"]]


def _max_score_delta(base: list[Hit], other: list[Hit]) -> float:
    """Largest score change over hits present in both, paired like classify() does (duplicates kept)."""
    pending = sorted(other, key=lambda h: (hit_key(h), h.score))
    deltas = []
    for h in sorted(base, key=lambda h: (hit_key(h), h.score)):
        match = next((o for o in pending if hit_key(o) == hit_key(h)), None)
        if match is not None:
            pending.remove(match)
            deltas.append(abs(h.score - match.score))
    return max(deltas, default=0.0)


def _foreign(pass_: dict[str, Any], known: set[str]) -> int:
    return sum(1 for q in pass_["questions"] for h in q["hits"] if h["doc_hash"] not in known)


def _compare(base: dict[str, Any], other: dict[str, Any], known: set[str]) -> dict[str, Any]:
    base_q = {q["id"]: q for q in base["questions"]}
    other_q = {q["id"]: q for q in other["questions"]}
    if base_q.keys() != other_q.keys():
        fail(f"pass {other['pass']} has different questions from pass {BASE_PASS}")
    per_question, verdicts, max_delta, changed = [], [], 0.0, 0
    for qid, q in base_q.items():
        a, b = _hits(q), _hits(other_q[qid])
        verdict = classify(a, b)
        verdicts.append(verdict)
        delta = _max_score_delta(a, b)
        order_changed = list(map(hit_key, a)) != list(map(hit_key, b))
        changed += order_changed
        max_delta = max(max_delta, delta)
        per_question.append({"id": qid, "verdict": verdict.value, "max_abs_score_delta": delta,
                             "rank_or_set_changed": order_changed})
    fingerprint_equal = other["environment"]["fingerprint"] == base["environment"]["fingerprint"]
    golden_equal = other["golden_sha256"] == base["golden_sha256"]
    return {
        "pass": other["pass"],
        "valid": fingerprint_equal and golden_equal,  # E5: a different recipe or golden set is not comparable
        "golden_sha256_equal": golden_equal,
        "comparison": COMPARED[other["pass"]],
        "verdict": run_verdict(verdicts).value,
        "max_abs_score_delta": max_delta,
        "questions_rank_or_set_changed": changed,
        "fingerprint_equal": fingerprint_equal,
        "foreign_doc_hash_hits": _foreign(other, known),
        "short_hit_lists": sum(1 for q in other["questions"] if q["hit_count"] < FULL_K),
        "questions": per_question,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--force", action="store_true", help="overwrite an existing results file")
    args = parser.parse_args(argv)

    base = read_json(results_path(f"pass-{BASE_PASS}.json"))
    known = {d["doc_hash"] for d in manifest_documents()}
    others = [read_json(p) for n in sorted(COMPARED) if (p := results_path(f"pass-{n}.json")).exists()]
    if not others:
        fail("no pass 0, 2 or 3 file to compare with pass 1")

    comparisons = [_compare(base, other, known) for other in others]
    out = results_path("determinism.json")
    write_json_atomic(out, {
        "created_at": utc_now(),
        "base_pass": BASE_PASS,
        "base_foreign_doc_hash_hits": _foreign(base, known),
        "base_short_hit_lists": sum(1 for q in base["questions"] if q["hit_count"] < FULL_K),
        "comparisons": comparisons,
    }, force=args.force)
    for c in comparisons:
        if not c["valid"]:
            print(f"WARNING pass {c['pass']}: not comparable (fingerprint or golden set differs)", file=sys.stderr)
        print(f"pass {c['pass']} vs {BASE_PASS}: {c['verdict']}, max |dscore| {c['max_abs_score_delta']:.2e}, "
              f"{c['questions_rank_or_set_changed']} questions reordered, fingerprint_equal={c['fingerprint_equal']}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
