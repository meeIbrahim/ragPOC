"""One index round on recipe A (spec D3): reset `eval`, publish the 4 corpus files, poll until
INDEXED, FAILED or the cap. Writes results/index-round-N.json.

    uv run --project services/rag-service python scripts/spikes/eval-e2e/index_rounds.py --round 1

Destructive only inside recipe A's `eval` namespace: `reset_index --namespace eval` runs in the
rag-consumer container and leaves `user` documents untouched.
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import UTC, datetime
from typing import Any

import grpc

import recipe
from common import (
    CORPUS_DIR,
    EXIT_ERROR,
    EXIT_OK,
    environment,
    fail,
    manifest_documents,
    ollama_stop,
    results_path,
    write_json_atomic,
)
from rag.tools import ingest_file
from rag.transport.status_event import Namespace
from spikelib import InvalidRound, Round, largest_gap, total

ROUND_CAP_S = 90 * 60  # 2x the 45 min readiness guess (spec E4)
COLD_ROUND = 1


def _iso(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _reset(ctx: recipe.Context) -> str:
    result = recipe.compose(ctx.compose_project, "exec", "-T", "rag-consumer",
                            "python", "-m", "rag.tools.reset_index", "--namespace", "eval", "--yes")
    if result.returncode != 0:
        fail(f"reset_index in rag-consumer failed: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout.strip()


def _check_clean(ctx: recipe.Context, hashes: list[str]) -> None:
    _, states = recipe.index_status(ctx.stub, hashes)
    dirty = [f"{s['hash'][:12]}={s['status']}" for s in states if s["status"] != "NOT_INDEXED"]
    if dirty:
        fail(f"eval not clean after reset ({', '.join(dirty)}): the reset hit another registry (E2)")


def _publish(ctx: recipe.Context, docs: list[dict[str, str]]) -> dict[str, float]:
    published = {}
    for doc in docs:
        code = ingest_file.run(CORPUS_DIR / doc["path"], ctx.config, ctx.minio, ctx.redis,
                               wait=None, namespace=Namespace.EVAL)
        if code != EXIT_OK:
            fail(f"publishing {doc['path']} failed (exit {code})")
        published[doc["doc_hash"]] = time.time()  # XADD is run()'s last step
    return published


def _poll(ctx: recipe.Context, hashes: list[str], start: float) -> tuple[dict[str, float | None], dict[str, Any], str]:
    indexed_at: dict[str, float | None] = dict.fromkeys(hashes)
    last: dict[str, Any] = {}
    unreachable_since: float | None = None
    while True:
        try:
            _, states = recipe.index_status(ctx.stub, hashes)
            unreachable_since = None
        except grpc.RpcError as exc:
            unreachable_since = unreachable_since or time.monotonic()
            if time.monotonic() - unreachable_since > recipe.READY_TIMEOUT_S:
                fail(f"recipe unreachable for {recipe.READY_TIMEOUT_S:.0f} s mid-round: {exc.code().name}")
            time.sleep(recipe.POLL_INTERVAL_S)
            continue
        now = time.time()
        last = {s["hash"]: s for s in states}
        if set(last) != set(hashes):
            fail(f"IndexStatus answered for {sorted(last)}, asked for {sorted(hashes)}")
        for h in hashes:
            if indexed_at[h] is None and last[h]["status"] == "INDEXED":
                indexed_at[h] = now
                print(f"{now - start:7.1f} s  INDEXED {h[:12]}", file=sys.stderr)
        if any(s["status"] == "FAILED" for s in states):
            return indexed_at, last, "a document FAILED (E3)"
        if all(t is not None for t in indexed_at.values()):
            return indexed_at, last, ""
        if now - start > ROUND_CAP_S:
            return indexed_at, last, f"round cap of {ROUND_CAP_S // 60} min reached (E4)"
        time.sleep(recipe.POLL_INTERVAL_S)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--round", type=int, choices=(1, 2), required=True, help="1 = cold (ollama stop first), 2 = warm")
    recipe.add_common_args(parser)
    args = parser.parse_args(argv)

    out = results_path(f"index-round-{args.round}.json")
    if out.exists() and not args.force:
        fail(f"{out} exists; pass --force to overwrite it")  # checked before the reset, not after

    ctx = recipe.preflight(args)
    docs = manifest_documents()
    hashes = [d["doc_hash"] for d in docs]
    model = ctx.config.rag.embedding_model
    env = environment(fingerprint=ctx.fingerprint, model=model)  # before the round, so it cannot lose one
    reset_output = _reset(ctx)
    _check_clean(ctx, hashes)
    stop_note = ollama_stop(model) if args.round == COLD_ROUND else None

    published = _publish(ctx, docs)
    start = min(published.values())
    indexed_at, last, invalid_reason = _poll(ctx, hashes, start)

    round_ = Round(start=start, indexed_at=indexed_at, invalid=bool(invalid_reason))
    try:
        gap_s, total_s = largest_gap(round_), total(round_)
    except InvalidRound:
        gap_s = total_s = None

    write_json_atomic(out, {
        "round": args.round,
        "kind": "cold" if args.round == COLD_ROUND else "warm",
        "environment": env,
        "compose_project": ctx.compose_project,
        "reset_output": reset_output,
        "ollama_stop": stop_note,
        "start": _iso(start),
        "valid": not invalid_reason,
        "invalid_reason": invalid_reason or None,
        "largest_gap_s": gap_s,
        "total_s": total_s,
        "documents": [{
            "path": d["path"],
            "doc_hash": d["doc_hash"],
            "size": (CORPUS_DIR / d["path"]).stat().st_size,
            "published_at": _iso(published[d["doc_hash"]]),
            "indexed_at": _iso(indexed_at[d["doc_hash"]]),
            "indexed_after_s": None if indexed_at[d["doc_hash"]] is None else indexed_at[d["doc_hash"]] - start,
            "final_state": last[d["doc_hash"]],
        } for d in docs],
    }, force=args.force)
    print(f"wrote {out}: valid={not invalid_reason} total_s={total_s} largest_gap_s={gap_s}")
    return EXIT_ERROR if invalid_reason else EXIT_OK  # an invalid round is recorded, then reported


if __name__ == "__main__":
    sys.exit(main())
