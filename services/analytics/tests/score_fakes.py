"""Helpers for the scoring tests (epic 3 #6, plan PD3).

A plain module, not a conftest: a sub-conftest would shadow the top-level `conftest` that tests
import by name (#1 gotcha).
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence

from store.store_helpers import FakeClock, identity

from analytics.collect import contexts_json
from analytics.golden import Evidence, GoldenItem, ItemType, Provenance, golden_version
from analytics.recipe_client import Hit
from analytics.store import Run, RunStatus, Store

TAU = 0.8
DOC = "d" * 64


def words(tag: str, n: int = 12) -> str:
    """n distinct tokens, so passages of different tags never share a 3-gram."""
    return " ".join(f"{tag}{i}" for i in range(n))


def filler(tag: str) -> str:
    return f"unrelated {words('f' + tag, 8)} text"


def answerable(item_id: str, *evidence_texts: str) -> GoldenItem:
    return GoldenItem(
        id=item_id,
        question=f"secret question {item_id}",
        golden_answer="answer",
        type=ItemType.SINGLE_FACT,
        evidence=tuple(Evidence(doc_hash=DOC, text=text) for text in evidence_texts),
        tags=(),
        provenance=Provenance.HUMAN,
    )


def unanswerable(item_id: str) -> GoldenItem:
    return GoldenItem(
        id=item_id,
        question=f"secret question {item_id}",
        golden_answer="not in the corpus",
        type=ItemType.UNANSWERABLE,
        evidence=(),
        tags=(),
        provenance=Provenance.HUMAN,
    )


def ctx(*texts: str) -> str:
    """The collect stage's contexts_json for these chunk texts, ranked 1..n."""
    return contexts_json(
        [
            Hit(rank=i + 1, text=t, doc_hash=DOC, score=1.0 - i / 100)
            for i, t in enumerate(texts)
        ]
    )


def ctx_ranked(pairs: Sequence[tuple[int, str]]) -> str:
    """contexts_json with ranks as given, in the given order (for out-of-order and bad-rank cases)."""
    return json.dumps(
        [{"rank": r, "text": t, "doc_hash": DOC, "score": 0.5} for r, t in pairs]
    )


def make_store(tmp_path, name: str = "analytics.db") -> Store:
    store = Store(tmp_path / name, now=FakeClock())
    store.migrate()
    return store


def run_with_records(
    store: Store,
    items: Sequence[GoldenItem],
    records: Mapping[str, str | Exception],
    *,
    status: RunStatus = RunStatus.SCORING,
    k: int = 10,
    version: str | None = None,
) -> Run:
    """A run with these records, written while COLLECTING (upsert_record's fence), then moved to
    `status`. A str value is contexts_json; an exception becomes the record's error text."""
    gv = version if version is not None else golden_version(items)
    run_id = store.enqueue(identity(golden_version=gv, k=k)).run.id
    promoted = store.promote_oldest()
    assert promoted is not None and promoted.id == run_id, (
        "another run is queued or active"
    )
    assert store.record_fingerprint(run_id, "fp-a")
    assert store.transition(run_id, RunStatus.PREPARING, RunStatus.COLLECTING)
    for question_id, value in records.items():
        if isinstance(value, Exception):
            assert store.upsert_record(
                run_id, question_id, error=str(value), latency_ms=10.0
            )
        else:
            assert store.upsert_record(
                run_id, question_id, contexts_json=value, latency_ms=10.0
            )
    assert store.transition(run_id, RunStatus.COLLECTING, RunStatus.SCORING)
    if status is RunStatus.COMPLETE:
        assert store.transition(run_id, RunStatus.SCORING, RunStatus.COMPLETE)
    elif status is RunStatus.INCOMPLETE:
        assert store.transition(
            run_id,
            RunStatus.SCORING,
            RunStatus.INCOMPLETE,
            failure_reason="1/1 errored",
        )
    else:
        assert status is RunStatus.SCORING
    run = store.get_run(run_id)
    assert run is not None
    return run
