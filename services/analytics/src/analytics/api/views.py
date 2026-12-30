"""JSON builders for the analytics API (epic 3 #8, spec A7, plan PD9). Pure: no store, no clock.

Keys are snake_case, timestamps are the store's fixed-width UTC form with a Z suffix, and per-k
maps use string keys, so the JSON is the same whichever client reads it.
"""

import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from analytics.api.errors import StoredDataUnreadable
from analytics.api.sanitise import sanitise
from analytics.golden import GoldenItem
from analytics.score import RunMetrics
from analytics.spans import matched_spans
from analytics.store import Record, Run
from analytics.store.models import format_ts

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ProbeResult:
    reachable: bool
    fingerprint: str | None
    error: str | None


def _ts(value: datetime | None) -> str | None:
    return None if value is None else format_ts(value)


def _per_k(values: dict[int, float] | None) -> dict[str, float] | None:
    return None if values is None else {str(k): v for k, v in values.items()}


def run_view(run: Run, queue_position: int | None) -> dict[str, Any]:
    progress = None
    if run.progress_indexed is not None and run.progress_total is not None:
        progress = {"indexed": run.progress_indexed, "total": run.progress_total}
    return {
        "id": run.id,
        "recipe": run.recipe_name,
        "status": run.status.value,
        "queue_position": queue_position,
        "endpoint": run.endpoint,
        "fingerprint": run.fingerprint,
        "golden_version": run.golden_version,
        "corpus_hash": run.corpus_hash,
        "analytics_sha": run.analytics_sha,
        "k": run.k,
        # Epic 4 #2 D2 (replaces epic 3 #8 D1, "as stored"): the UI shows this verbatim in client
        # demos, so the run's own address becomes its recipe name.
        "failure_reason": sanitise(run.failure_reason, run.recipe_name, run.endpoint),
        "progress": progress,
        "created_at": _ts(run.created_at),
        "preparing_started_at": _ts(run.preparing_started_at),
        "first_xadd_at": _ts(run.first_xadd_at),
        "all_indexed_at": _ts(run.all_indexed_at),
        "finished_at": _ts(run.finished_at),
    }


def run_list_view(
    run: Run, queue_position: int | None, metrics: RunMetrics | None
) -> dict[str, Any]:
    """A `GET /runs` item: the run view plus the S2 history headline (epic 4 #2 A4)."""
    headline = None
    if metrics is not None:
        recall = metrics.recall or {}
        headline = {
            "recall_at": {"5": recall[5]} if 5 in recall else {},
            "mrr": metrics.mrr,
        }
    return {**run_view(run, queue_position), "headline_metrics": headline}


def metrics_view(metrics: RunMetrics) -> dict[str, Any]:
    return {
        "scored": metrics.scored,
        "errored": metrics.errored,
        "timeouts": metrics.timeouts,
        "excluded": metrics.excluded,
        "recall_at": _per_k(metrics.recall),
        "mrr": metrics.mrr,
        "mean_coverage_at": _per_k(metrics.mean_coverage),
        "latency_p50_ms": metrics.latency_p50_ms,
        "latency_p95_ms": metrics.latency_p95_ms,
        "time_to_index_s": metrics.time_to_index_s,
    }


def parse_contexts(
    run_id: int, question_id: str, contexts_json: str | None
) -> list[dict[str, Any]] | None:
    if contexts_json is None:
        return None
    try:
        contexts = json.loads(contexts_json)
    except json.JSONDecodeError as error:
        raise StoredDataUnreadable(
            f"stored records unreadable for run {run_id}: "
            f"question {question_id} contexts are not valid JSON ({error.msg})"
        ) from None
    if not isinstance(contexts, list) or not all(isinstance(c, dict) for c in contexts):
        raise StoredDataUnreadable(
            f"stored records unreadable for run {run_id}: "
            f"question {question_id} contexts are not a list of objects"
        )
    return contexts


def question_entry(
    run_id: int,
    record: Record,
    item: GoldenItem | None,
    scores: dict[str, Any] | None,
    *,
    titles: Mapping[str, str] | None = None,
    excluded: bool | None = None,
    recipe: str | None = None,
    endpoint: str | None = None,
) -> dict[str, Any]:
    """Epic 4 #2: `excluded` (A7), and per context a `title` from the corpus manifest (A5) and
    `matched_spans` against the item's evidence (D1, A6). Spans are null when the golden set is not
    the run's version (`item` is None) or the item has no evidence (unanswerable)."""
    contexts = parse_contexts(run_id, record.question_id, record.contexts_json)
    evidence = None if item is None or not item.evidence else [e.text for e in item.evidence]
    if contexts is not None:
        titles = titles or {}
        contexts = [_context_view(context, titles, evidence) for context in contexts]
    return {
        "id": record.question_id,
        "question": None if item is None else item.question,
        "type": None if item is None else item.type.value,
        "latency_ms": record.latency_ms,
        # Owner decision 2026-12-30 (review round 1): like failure_reason, shown in demos.
        "error": record.error if recipe is None else sanitise(record.error, recipe, endpoint),
        "excluded": excluded,
        "contexts": contexts,
        "scores": scores,
    }


def _context_view(
    context: dict[str, Any], titles: Mapping[str, str], evidence: list[str] | None
) -> dict[str, Any]:
    text = context.get("text")
    doc_hash = context.get("doc_hash")
    return {
        **context,
        "title": titles.get(doc_hash) if isinstance(doc_hash, str) else None,
        "matched_spans": _spans_or_none(text, evidence),
    }


def _spans_or_none(text: Any, evidence: list[str] | None) -> list[list[int]] | None:
    """A highlight is optional: odd stored text, or normalize_spans' own consistency check failing,
    costs that context its highlight, never the whole response."""
    if evidence is None or not isinstance(text, str):
        return None
    try:
        return matched_spans(text, evidence)
    except RuntimeError:
        logger.exception("matched spans failed for a stored context; returning none")
        return None


def recipe_entry(
    name: str,
    endpoint: str | None,
    probe: ProbeResult | None,
    latest: Run | None,
    *,
    latest_metrics_status: str = "none",
    latest_metrics: RunMetrics | None = None,
    active: Run | None = None,
    active_position: int | None = None,
) -> dict[str, Any]:
    """`probe` is None for a recipe that only exists in run history (S20): it is not configured,
    so there is nothing to probe. Epic 4 #2 adds the latest COMPLETE run's identity and metrics
    (D3, A1), `active_run` (A3) and a sanitised `probe_error` (D2)."""
    return {
        "name": name,
        "configured": probe is not None,
        "endpoint": endpoint,
        "reachable": None if probe is None else probe.reachable,
        "fingerprint": None if probe is None else probe.fingerprint,
        "probe_error": None if probe is None else sanitise(probe.error, name, endpoint),
        "active_run": None
        if active is None
        else {"id": active.id, "status": active.status.value, "queue_position": active_position},
        "latest_complete_run": None
        if latest is None
        else {
            "id": latest.id,
            "finished_at": _ts(latest.finished_at),
            "fingerprint": latest.fingerprint,
            "golden_version": latest.golden_version,
            "corpus_hash": latest.corpus_hash,
            "k": latest.k,
            "metrics_status": latest_metrics_status,
            "metrics": None if latest_metrics is None else metrics_view(latest_metrics),
        },
    }
