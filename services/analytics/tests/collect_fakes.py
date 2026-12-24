"""Helpers for the collect stage tests (epic 3 #5, plan PD3).

A plain module, not a conftest: a sub-conftest would shadow the top-level `conftest` that tests
import by name (#1 gotcha).
"""

from __future__ import annotations

import grpc
from recipe_fake import Abort
from store.store_helpers import identity

from analytics.generated import rag_pb2
from analytics.golden import GoldenItem, ItemType, Provenance
from analytics.store import Run, RunStatus, Store

FINGERPRINT = "fp-a"  # the FakeServicer's default IndexStatus fingerprint


def collecting_run(store: Store, fingerprint: str = FINGERPRINT) -> Run:
    """A COLLECTING run with a recorded fingerprint. store_helpers.run_in never records one, and
    collect() refuses a run without it."""
    run_id = store.enqueue(identity()).run.id
    promoted = store.promote_oldest()
    assert promoted is not None and promoted.id == run_id
    assert store.record_fingerprint(run_id, fingerprint)
    assert store.transition(run_id, RunStatus.PREPARING, RunStatus.COLLECTING)
    run = store.get_run(run_id)
    assert run is not None
    return run


def item(
    item_id: str, question: str | None = None, type: ItemType = ItemType.SINGLE_FACT
) -> GoldenItem:
    return GoldenItem(
        id=item_id,
        question=question if question is not None else f"question {item_id}",
        golden_answer="answer",
        type=type,
        evidence=(),
        tags=(),
        provenance=Provenance.HUMAN,
    )


def items(*ids: str) -> list[GoldenItem]:
    return [item(item_id) for item_id in ids]


def hits(*specs: tuple[str, str, float]) -> rag_pb2.RetrieveResponse:
    """(text, doc_hash, score) per hit, ranked 1..n in the given order."""
    return rag_pb2.RetrieveResponse(
        hits=[
            rag_pb2.RetrieveHit(rank=rank, text=text, doc_hash=doc_hash, score=score)
            for rank, (text, doc_hash, score) in enumerate(specs, start=1)
        ]
    )


def unavailable(details: str = "down") -> Abort:
    return Abort(grpc.StatusCode.UNAVAILABLE, details)


def invalid(details: str = "bad") -> Abort:
    return Abort(grpc.StatusCode.INVALID_ARGUMENT, details)


class FakeTimer:
    """Each call returns the previous value plus step_s, so every Retrieve takes step_s."""

    def __init__(self, step_s: float = 0.25) -> None:
        self._now = 0.0
        self._step_s = step_s

    def __call__(self) -> float:
        self._now += self._step_s
        return self._now


class CountingStop:
    """is_set() is True from its trip_after-th call on; None never trips. wait() is unused."""

    def __init__(self, trip_after: int | None = None) -> None:
        self._trip_after = trip_after
        self.checks = 0

    def is_set(self) -> bool:
        self.checks += 1
        return self._trip_after is not None and self.checks >= self._trip_after

    def wait(self, timeout: float) -> bool:
        raise AssertionError("collect() must not sleep")
