"""One Retrieve pass over every golden question on recipe A, sequentially in file order.
Writes results/pass-N.json, or nothing at all if any call fails (spec E1).

    uv run --project services/rag-service python scripts/spikes/eval-e2e/collect.py --pass 1
"""

from __future__ import annotations

import argparse
import sys
import time

import grpc

import recipe
from common import (
    EXIT_OK,
    GOLDEN_PATH,
    environment,
    fail,
    golden_questions,
    manifest_documents,
    results_path,
    utc_now,
    write_json_atomic,
)
from spikelib import file_sha256

K = 10
DEFAULT_DEADLINE_S = 120.0  # pass 3's first call loads the embedding model cold


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--pass", dest="pass_no", type=int, choices=(0, 1, 2, 3), required=True,
                        help="0 = after round 1; 1, 2 = back to back after round 2; 3 = after ollama stop + rag-server restart")
    parser.add_argument("--deadline", type=float, default=DEFAULT_DEADLINE_S, help="per-call Retrieve deadline, seconds")
    recipe.add_common_args(parser)
    args = parser.parse_args(argv)

    out = results_path(f"pass-{args.pass_no}.json")
    if out.exists() and not args.force:
        fail(f"{out} exists; pass --force to overwrite it")

    ctx = recipe.preflight(args)
    _, states = recipe.index_status(ctx.stub, [d["doc_hash"] for d in manifest_documents()])
    not_ready = [f"{s['hash'][:12]}={s['status']}" for s in states if s["status"] != "INDEXED"]
    if not_ready:
        fail(f"corpus not fully indexed ({', '.join(not_ready)}); run a valid index round first")
    env = environment(fingerprint=ctx.fingerprint, model=ctx.config.rag.embedding_model)
    golden_sha256 = file_sha256(GOLDEN_PATH)
    started_at = utc_now()
    questions = []
    for item in golden_questions():
        t0 = time.perf_counter()
        try:
            hits = recipe.retrieve(ctx.stub, item["question"], K, args.deadline)
        except grpc.RpcError as exc:
            fail(f"Retrieve failed on {item['id']}: {exc.code().name}: {exc.details()}; no pass file written")
        latency_ms = (time.perf_counter() - t0) * 1000
        questions.append({**item, "latency_ms": latency_ms, "hit_count": len(hits), "hits": hits})

    if file_sha256(GOLDEN_PATH) != golden_sha256:
        fail("evals/golden.jsonl changed during the pass; no pass file written")
    fingerprint_after, _ = recipe.index_status(ctx.stub, [])
    if fingerprint_after != ctx.fingerprint:
        fail(f"fingerprint changed during the pass ({ctx.fingerprint} -> {fingerprint_after}); no pass file written")

    write_json_atomic(out, {
        "pass": args.pass_no,
        "k": K,
        "namespace": "eval",
        "min_score": 0.0,
        "deadline_s": args.deadline,
        "started_at": started_at,
        "finished_at": utc_now(),
        "golden_sha256": golden_sha256,
        "environment": env,
        "questions": questions,
    }, force=args.force)
    first = questions[0]["latency_ms"] if questions else 0.0
    print(f"wrote {out}: {len(questions)} questions, first call {first:.0f} ms")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
