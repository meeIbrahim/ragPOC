"""gRPC, Redis and compose helpers for the scripts that talk to recipe A (plan PD2-PD5).

Runs in the rag-service environment only: it needs grpc, redis, the generated stubs and the rag
config reader. `diff_passes.py` and `score.py` must never import it.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import time
from dataclasses import dataclass
from typing import Any

import grpc
import redis
from minio import Minio

from common import CORPUS_DIR, REPO_ROOT, fail, manifest_documents
from generated import rag_pb2, rag_pb2_grpc
from rag.core import config_reader
from rag.core.config_reader import Config
from rag.tools import ingest_file
from spikelib import file_sha256

DEFAULT_TARGET = "localhost:50051"
READY_TIMEOUT_S = 60.0
POLL_INTERVAL_S = 2.0
PROBE_DEADLINE_S = 5.0
LIVE_CONSUMER_IDLE_MS = 60_000
COMPOSE_SERVICES = ("rag-consumer", "rag-server")

STATUS_NAMES = {
    rag_pb2.DOCUMENT_STATUS_INDEXED: "INDEXED",
    rag_pb2.DOCUMENT_STATUS_FAILED: "FAILED",
    rag_pb2.DOCUMENT_STATUS_NOT_INDEXED: "NOT_INDEXED",
}


def add_common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--target", default=DEFAULT_TARGET, help=f"recipe gRPC address (default {DEFAULT_TARGET})")
    parser.add_argument("--compose-project", default=os.environ.get("COMPOSE_PROJECT_NAME", "ragpoc"),
                        help="compose project of the running stack (default $COMPOSE_PROJECT_NAME, else ragpoc)")
    parser.add_argument("--force", action="store_true", help="overwrite an existing results file")


@dataclass(frozen=True)
class Context:
    config: Config
    stub: rag_pb2_grpc.RagEngineServiceStub
    minio: Minio
    redis: redis.Redis
    fingerprint: str
    compose_project: str


def compose(project: str, *args: str) -> subprocess.CompletedProcess[str]:
    cmd = ["docker", "compose", "-p", project, "-f", str(REPO_ROOT / "docker-compose.yml"), *args]
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def index_status(stub: rag_pb2_grpc.RagEngineServiceStub, hashes: list[str],
                 deadline: float = PROBE_DEADLINE_S) -> tuple[str, list[dict[str, Any]]]:
    response = stub.IndexStatus(
        rag_pb2.IndexStatusRequest(namespace=rag_pb2.NAMESPACE_EVAL, hashes=hashes), timeout=deadline)
    states = [{
        "hash": d.hash,
        "status": STATUS_NAMES.get(d.status, str(d.status)),
        "attempts": d.attempts,
        "reason": d.reason,
        "retryable": d.retryable,
    } for d in response.documents]
    return response.fingerprint, states


def retrieve(stub: rag_pb2_grpc.RagEngineServiceStub, query: str, k: int, deadline: float) -> list[dict[str, Any]]:
    response = stub.Retrieve(
        rag_pb2.RetrieveRequest(query=query, k=k, namespace=rag_pb2.NAMESPACE_EVAL, min_score=0.0),
        timeout=deadline)
    return [{"rank": h.rank, "doc_hash": h.doc_hash, "text": h.text, "score": h.score} for h in response.hits]


def _check_containers(project: str) -> None:
    result = compose(project, "ps", "--status", "running", "--services")
    running = set(result.stdout.split())
    missing = [s for s in COMPOSE_SERVICES if s not in running]
    if result.returncode != 0 or missing:
        fail(f"compose project {project!r}: not running: {missing or list(COMPOSE_SERVICES)}. "
             f"Start the stack from the main checkout (GROQ_API_KEY=\"$GROQ\" make stack) "
             f"or pass --compose-project")


def _wait_ready(stub: rag_pb2_grpc.RagEngineServiceStub) -> str:
    deadline = time.monotonic() + READY_TIMEOUT_S
    while True:
        try:
            fingerprint, _ = index_status(stub, [])
            return fingerprint
        except grpc.RpcError as exc:
            if time.monotonic() >= deadline:
                fail(f"recipe unreachable after {READY_TIMEOUT_S:.0f} s: {exc.code().name}: {exc.details()}")
            time.sleep(POLL_INTERVAL_S)


def _check_ingest_group(client: redis.Redis, stream: str, group: str) -> None:
    try:
        consumers = client.xinfo_consumers(stream, group)
        groups = client.xinfo_groups(stream)
    except redis.exceptions.RedisError as exc:
        fail(f"cannot read consumer group {group!r} on {stream!r}: {exc}")
    live = [c for c in consumers if int(c["idle"]) < LIVE_CONSUMER_IDLE_MS]
    if len(live) != 1:
        listed = ", ".join(f"{c['name']} (idle {int(c['idle']) // 1000} s)" for c in consumers) or "none"
        fail(f"need exactly 1 live consumer (idle < {LIVE_CONSUMER_IDLE_MS // 1000} s) in {group!r}, "
             f"found {len(live)}: {listed}. A host worker left running, or the consumer busy on a long "
             f"document; wait until it is idle")
    info = next((g for g in groups if g["name"] == group), None)
    if info is None:
        fail(f"consumer group {group!r} not found on {stream!r}")
    if info.get("lag") is None:
        fail(f"Redis cannot compute lag for {group!r} (XDELs or a group created mid-stream); "
             f"check {stream!r} by hand before timing a round")
    if int(info["pending"]) != 0 or int(info["lag"]) != 0:
        fail(f"backlog on {stream!r}: pending={info['pending']} lag={info['lag']}; "
             f"wait until the consumer has drained it (E12)")


def _check_corpus() -> None:
    for doc in manifest_documents():
        path = CORPUS_DIR / doc["path"]
        if file_sha256(path) != doc["doc_hash"]:
            fail(f"{path} does not match its manifest doc_hash; the corpus changed since the manifest")


def preflight(args: argparse.Namespace) -> Context:
    config = config_reader.load()
    _check_containers(args.compose_project)
    stub = rag_pb2_grpc.RagEngineServiceStub(grpc.insecure_channel(args.target))
    fingerprint = _wait_ready(stub)
    minio, redis_client = ingest_file.connect(config)
    _check_ingest_group(redis_client, config.redis.stream, config.redis.consumer_group)
    _check_corpus()
    return Context(config=config, stub=stub, minio=minio, redis=redis_client,
                   fingerprint=fingerprint, compose_project=args.compose_project)
