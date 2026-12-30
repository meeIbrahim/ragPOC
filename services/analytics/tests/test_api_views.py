"""epic 3 #8: pure JSON builders (spec A7, D3; plan PD5, PD6, PD9)."""

import json
import re
from datetime import timedelta

import pytest
from store.store_helpers import START
from test_score_summary import ROWS, make_run, record

from analytics.api.errors import StoredDataUnreadable
from analytics.api.views import (
    ProbeResult,
    metrics_view,
    parse_contexts,
    question_entry,
    recipe_entry,
    run_view,
)
from analytics.golden import Evidence, GoldenItem, ItemType, Provenance
from analytics.score import summarize
from analytics.store import Record, RunStatus

TS = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z$")


def test_run_view_fields_and_timestamp_form():
    run = make_run(
        status=RunStatus.PREPARING,
        progress_indexed=3,
        progress_total=4,
        first_xadd_at=START + timedelta(seconds=1),
        all_indexed_at=None,
        finished_at=None,
    )
    view = run_view(run, queue_position=None)
    assert view == {
        "id": 7,
        "recipe": "A",
        "status": "PREPARING",
        "queue_position": None,
        "endpoint": "e",
        "fingerprint": "fp",
        "golden_version": "v1",
        "corpus_hash": "c",
        "analytics_sha": "s",
        "k": 10,
        "failure_reason": None,
        "progress": {"indexed": 3, "total": 4},
        "created_at": view["created_at"],
        "preparing_started_at": view["preparing_started_at"],
        "first_xadd_at": view["first_xadd_at"],
        "all_indexed_at": None,
        "finished_at": None,
    }
    for key in ("created_at", "preparing_started_at", "first_xadd_at"):
        assert TS.match(view[key]), view[key]


def test_run_view_without_progress_and_with_a_queue_position():
    run = make_run(
        status=RunStatus.QUEUED,
        fingerprint=None,
        progress_indexed=None,
        progress_total=None,
    )
    view = run_view(run, queue_position=2)
    assert view["progress"] is None
    assert view["queue_position"] == 2
    assert view["fingerprint"] is None


def test_run_view_failure_reason_is_sanitised_with_the_runs_endpoint():
    # epic 4 #2 D2 replaces epic 3 #8 D1 ("as stored"): no internal address reaches the UI.
    reason = "recipe unreachable: A (UNAVAILABLE): failed to connect to all addresses; last error: rag-server:50051"
    view = run_view(
        make_run(status=RunStatus.FAILED, endpoint="rag-server:50051", failure_reason=reason),
        queue_position=None,
    )
    assert view["failure_reason"] == (
        "recipe unreachable: A (UNAVAILABLE): failed to connect to all addresses; last error: A"
    )


def test_run_view_failure_reason_without_an_address_is_unchanged():
    view = run_view(
        make_run(status=RunStatus.INCOMPLETE, endpoint="rag-server:50051", failure_reason="2/25 queries errored"),
        queue_position=None,
    )
    assert view["failure_reason"] == "2/25 queries errored"


def test_metrics_view_maps_run_metrics_one_to_one():
    records = [record("q1", 100.0), record("q2", 200.0), record("q3", 300.0)]
    metrics = summarize(make_run(), ROWS, records)
    view = metrics_view(metrics)
    assert view == {
        "scored": 3,
        "errored": 0,
        "timeouts": 0,
        "excluded": 0,
        "recall_at": {str(k): v for k, v in metrics.recall.items()},
        "mrr": metrics.mrr,
        "mean_coverage_at": {str(k): v for k, v in metrics.mean_coverage.items()},
        "latency_p50_ms": metrics.latency_p50_ms,
        "latency_p95_ms": metrics.latency_p95_ms,
        "time_to_index_s": None,
    }
    assert list(view["recall_at"]) == ["1", "3", "5", "10"]
    json.dumps(view)  # serializable as is


def test_m4_nothing_scored_gives_null_retrieval_metrics_not_zero():
    view = metrics_view(
        summarize(make_run(), [], [record("q1"), record("q2", error="boom")])
    )
    assert view["scored"] == 0
    assert view["recall_at"] is None
    assert view["mrr"] is None
    assert view["mean_coverage_at"] is None
    assert view["errored"] == 1


def test_parse_contexts_returns_the_stored_list():
    stored = '[{"rank":1,"text":"a","doc_hash":"h","score":0.5}]'
    assert parse_contexts(7, "q1", stored) == [
        {"rank": 1, "text": "a", "doc_hash": "h", "score": 0.5}
    ]
    assert parse_contexts(7, "q1", None) is None


@pytest.mark.parametrize("stored", ["not json", '{"rank":1}', "[1, 2]"])
def test_parse_contexts_rejects_malformed_data_naming_the_run(stored):
    with pytest.raises(
        StoredDataUnreadable, match="stored records unreadable for run 7: question q1"
    ):
        parse_contexts(7, "q1", stored)


ITEM = GoldenItem(
    id="q1",
    question="What is a pod?",
    golden_answer="A group of containers.",
    type=ItemType.SINGLE_FACT,
    evidence=(Evidence(doc_hash="h", text="x"),),
    tags=(),
    provenance=Provenance.HUMAN,
)


def stored(qid: str, contexts: str | None, error: str | None = None) -> Record:
    return Record(7, qid, contexts, 12.5, error, START, START)


def test_question_entry_with_golden_item_and_scores():
    scores = {"coverage": {"1": 1.0}, "first_hit_rank": 1, "hit": {"1": 1}, "rr": 1.0}
    entry = question_entry(7, stored("q1", "[]"), ITEM, scores)
    assert entry == {
        "id": "q1",
        "question": "What is a pod?",
        "type": "single_fact",
        "latency_ms": 12.5,
        "error": None,
        "excluded": None,
        "contexts": [],
        "scores": scores,
    }


def test_question_entry_adds_title_spans_and_excluded():
    item = GoldenItem(
        id="q1",
        question="q?",
        golden_answer="a",
        type=ItemType.SINGLE_FACT,
        evidence=(Evidence(doc_hash="h", text="alpha beta gamma"),),
        tags=(),
        provenance=Provenance.HUMAN,
    )
    contexts = '[{"rank":1,"text":"x alpha beta gamma y","doc_hash":"h","score":0.5},{"rank":2,"text":"z","doc_hash":"u","score":0.1}]'
    entry = question_entry(7, stored("q1", contexts), item, None, titles={"h": "Doc H"}, excluded=False)
    assert entry["excluded"] is False
    assert [(c["title"], c["matched_spans"]) for c in entry["contexts"]] == [
        ("Doc H", [[2, 18]]),
        (None, []),
    ]
    no_golden = question_entry(7, stored("q1", contexts), None, None, titles={"h": "Doc H"})
    assert [c["matched_spans"] for c in no_golden["contexts"]] == [None, None]


def test_question_entry_without_golden_item_or_scores():
    entry = question_entry(
        7, stored("q2", None, error="recipe call failed"), None, None
    )
    assert entry["question"] is None
    assert entry["type"] is None
    assert entry["contexts"] is None
    assert entry["scores"] is None
    assert entry["error"] == "recipe call failed"


def test_recipe_entry_configured_and_history_only():
    latest = make_run(id=5, fingerprint="9d1e")
    entry = recipe_entry(
        "A", "localhost:50051", ProbeResult(True, "9d1e", None), latest
    )
    assert entry == {
        "name": "A",
        "configured": True,
        "endpoint": "localhost:50051",
        "reachable": True,
        "fingerprint": "9d1e",
        "probe_error": None,
        "active_run": None,
        "latest_complete_run": {
            "id": 5,
            "finished_at": entry["latest_complete_run"]["finished_at"],
            "fingerprint": "9d1e",
            "golden_version": "v1",
            "corpus_hash": "c",
            "k": 10,
            "metrics_status": "none",
            "metrics": None,
        },
    }
    assert TS.match(entry["latest_complete_run"]["finished_at"])
    retired = recipe_entry("old-B", None, None, None)
    assert retired == {
        "name": "old-B",
        "configured": False,
        "endpoint": None,
        "reachable": None,
        "fingerprint": None,
        "probe_error": None,
        "active_run": None,
        "latest_complete_run": None,
    }


def test_recipe_entry_latest_metrics_and_active_run():
    latest = make_run(id=5)
    metrics = summarize(latest, ROWS, [record("q1"), record("q2"), record("q3")])
    active = make_run(id=9, status=RunStatus.QUEUED, finished_at=None)
    entry = recipe_entry(
        "A",
        "localhost:50051",
        ProbeResult(True, "fp", None),
        latest,
        latest_metrics_status="current",
        latest_metrics=metrics,
        active=active,
        active_position=2,
    )
    assert entry["latest_complete_run"]["metrics"] == metrics_view(metrics)
    assert entry["latest_complete_run"]["metrics_status"] == "current"
    assert entry["active_run"] == {"id": 9, "status": "QUEUED", "queue_position": 2}


def test_recipe_entry_probe_error_is_sanitised_with_the_recipe_endpoint():
    entry = recipe_entry(
        "A", "localhost:50051", ProbeResult(False, None, "dial 127.0.0.1:50051: refused"), None
    )
    assert entry["probe_error"] == "dial A: refused"


def test_recipe_entry_unreachable():
    entry = recipe_entry(
        "A", "localhost:50051", ProbeResult(False, None, "recipe unreachable"), None
    )
    assert (entry["reachable"], entry["fingerprint"], entry["probe_error"]) == (
        False,
        None,
        "recipe unreachable",
    )


def test_question_entry_survives_a_span_failure(monkeypatch, caplog):
    import analytics.spans as spans_module

    def disagree(text):
        raise RuntimeError("normalize_spans disagrees with normalize")

    monkeypatch.setattr(spans_module, "normalize_spans", disagree)
    item = GoldenItem(
        id="q1",
        question="q?",
        golden_answer="a",
        type=ItemType.SINGLE_FACT,
        evidence=(Evidence(doc_hash="h", text="alpha beta gamma"),),
        tags=(),
        provenance=Provenance.HUMAN,
    )
    contexts = '[{"rank":1,"text":"x alpha beta gamma","doc_hash":"h","score":0.5}]'
    with caplog.at_level("ERROR", logger="analytics.api.views"):
        entry = question_entry(7, stored("q1", contexts), item, None, titles={"h": "Doc H"})
    assert entry["contexts"][0]["matched_spans"] is None
    assert entry["contexts"][0]["title"] == "Doc H"
    assert any("matched spans failed" in r.getMessage() for r in caplog.records)
