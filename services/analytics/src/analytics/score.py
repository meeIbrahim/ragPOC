"""The SCORING stage of an eval run (epic 3 #6): per-question retrieval metrics from stored records.

score() reads the run's records, scores every error-free answerable one with the golden-set matcher
and writes all rows under the current scorer version in one transaction (spec A7). It never moves
the run out of SCORING (spec A5, as #4 D4): #7 applies SCORING -> COMPLETE | INCOMPLETE. Scoring
reads only stored data, so it has no external failure and no Failed outcome, and scoring twice
rewrites the same rows (PRD 10 "Analytics dies after scoring, before COMPLETE").

Errored records and unanswerable items get no score row (spec D4, Decision 21). Run metrics are
computed on read by summarize(), so nothing aggregate is stored (spec D5).
"""

from __future__ import annotations

import json
import logging
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from analytics.golden import GoldenItem, GoldenSet, ItemType, golden_version
from analytics.matcher import (
    MATCHER_VERSION,
    Chunk,
    Passage,
    best_coverage_at_k,
    first_hit_rank,
    hit_at_k,
    prepare_chunk,
    prepare_passage,
)
from analytics.readiness import Abandoned
from analytics.store import Record, Run, RunStatus, ScoreRow, Store

logger = logging.getLogger(__name__)

# Bump on any change to how a question's metrics are computed or written; tests/test_scorer_version.py
# fails when behaviour changes without a bump. The matcher version and tau are part of the scorer
# version too (spec D3), so editing either re-scores COMPLETE runs on the next start.
SCORER_VERSION = "1"

# Ks reported for every run, all from the one stored Retrieve (PRD 7.1). A code constant like the
# matcher's N: changing it changes what a run's metrics mean.
KS = (1, 3, 5, 10)

_SCORABLE = (RunStatus.SCORING, RunStatus.COMPLETE)


def scorer_version(tau: float) -> str:
    return f"s{SCORER_VERSION}-m{MATCHER_VERSION}-tau{tau!r}"


def run_ks(run_k: int) -> tuple[int, ...]:
    return tuple(k for k in KS if k <= run_k)


class ScoreDataError(ValueError):
    """Stored data analytics wrote itself is malformed: a bug, not a run outcome."""


@dataclass(frozen=True)
class Scored:
    scored: int
    errored: int
    excluded: int


ScoreOutcome = Scored | Abandoned


def parse_chunks(run_id: int, question_id: str, contexts_json: str) -> list[Chunk]:
    """A record's contexts as matcher chunks in rank order. Ranks must be exactly 1..n."""

    def bad(why: str) -> ScoreDataError:
        return ScoreDataError(
            f"run {run_id} question {question_id}: contexts_json {why}"
        )

    try:
        contexts = json.loads(contexts_json)
    except json.JSONDecodeError as error:
        raise bad(f"is not valid JSON ({error.msg})") from None
    if not isinstance(contexts, list):
        raise bad("is not a list")
    ranked: list[tuple[int, str]] = []
    for context in contexts:
        if not isinstance(context, dict):
            raise bad("holds a non-object entry")
        rank, text = context.get("rank"), context.get("text")
        # bool is an int subclass, but `"rank": true` is corrupt, not rank 1
        if (
            not isinstance(rank, int)
            or isinstance(rank, bool)
            or not isinstance(text, str)
        ):
            raise bad("holds an entry without an integer rank and a text")
        ranked.append((rank, text))
    ranked.sort(key=lambda pair: pair[0])
    ranks = [rank for rank, _ in ranked]
    if ranks != list(range(1, len(ranks) + 1)):
        raise bad(f"has ranks {ranks}, expected 1..{len(ranks)}")
    return [prepare_chunk(text) for _, text in ranked]


def question_metrics(
    passages: Sequence[Passage], chunks: Sequence[Chunk], ks: Sequence[int], tau: float
) -> dict[str, Any]:
    """One question's metrics (spec A2). first_hit_rank looks at every stored chunk, so rr is
    MRR at the run's k."""
    first = first_hit_rank(passages, chunks, tau)
    return {
        "coverage": {str(k): best_coverage_at_k(passages, chunks, k) for k in ks},
        "first_hit_rank": first,
        "hit": {str(k): int(hit_at_k(passages, chunks, k, tau)) for k in ks},
        "rr": 1 / first if first is not None else 0,
    }


def metrics_json(metrics: Mapping[str, Any]) -> str:
    # Compact with sorted keys: equal records give equal bytes (the 1b "identical metrics" criterion).
    return json.dumps(metrics, sort_keys=True, separators=(",", ":"))


class Scorer:
    def __init__(self, store: Store, tau: float) -> None:
        self._store = store
        self._tau = tau
        self.version = scorer_version(tau)

    def score(self, run: Run, items: Sequence[GoldenItem]) -> ScoreOutcome:
        _check_input(run, items)
        ks = run_ks(run.k)
        records = {record.question_id: record for record in self._store.records(run.id)}
        rows: list[ScoreRow] = []
        errored = excluded = 0
        for item in sorted(items, key=lambda i: i.id):
            record = records.get(item.id)
            if item.type is ItemType.UNANSWERABLE:
                if record is not None and record.error is not None:
                    errored += 1
                elif record is not None:
                    excluded += 1
                continue
            if record is None:
                raise ValueError(
                    f"run {run.id}: answerable question {item.id} has no record"
                )
            if record.contexts_json is None:
                errored += 1
                continue
            chunks = parse_chunks(run.id, item.id, record.contexts_json)
            passages = [prepare_passage(evidence.text) for evidence in item.evidence]
            rows.append(
                ScoreRow(
                    item.id,
                    metrics_json(question_metrics(passages, chunks, ks, self._tau)),
                )
            )
        if not self._store.upsert_scores(run.id, self.version, rows):
            logger.warning(
                "run %s left SCORING/COMPLETE under another writer; scores not written",
                run.id,
            )
            return Abandoned()
        logger.info(
            "run %s scored under %s: scored %d, errored %d, excluded %d",
            run.id,
            self.version,
            len(rows),
            errored,
            excluded,
        )
        return Scored(scored=len(rows), errored=errored, excluded=excluded)


# The code field of str(RecipeError) ("recipe A unreachable: DEADLINE_EXCEEDED: ..."); the record
# keeps only that text, so this is how a timeout is told from other errors (spec A8).
_TIMEOUT_MARK = ": DEADLINE_EXCEEDED:"


@dataclass(frozen=True)
class RunMetrics:
    """A run's metrics, computed from one scorer version's rows (PRD 7.1, 7.2); the caller picks the
    version with Store.scores(run_id, scorer_version(tau)).
    Retrieval metrics are None, never 0, when no question was scored."""

    ks: tuple[int, ...]
    scored: int
    errored: int
    timeouts: int
    excluded: int
    recall: dict[int, float] | None
    mrr: float | None
    mean_coverage: dict[int, float] | None
    latency_p50_ms: float | None
    latency_p95_ms: float | None
    time_to_index_s: float | None


def summarize(
    run: Run, score_rows: Sequence[ScoreRow], records: Sequence[Record]
) -> RunMetrics:
    """Run metrics computed on read (spec D5): pure, no store and no clock. Pass the rows of one
    scorer version and all of the run's records."""
    ks = run_ks(run.k)
    parsed = [_parse_row(run.id, row, ks) for row in score_rows]
    scored_ids = {row.question_id for row in score_rows}
    errors = [record.error for record in records if record.error is not None]
    ok = [record for record in records if record.error is None]
    n = len(parsed)
    if n:
        recall = {k: sum(m["hit"][str(k)] for m in parsed) / n for k in ks}
        coverage = {k: sum(m["coverage"][str(k)] for m in parsed) / n for k in ks}
        mrr = sum(m["rr"] for m in parsed) / n
    else:
        recall = coverage = mrr = None
    p50, p95 = _percentiles([record.latency_ms for record in ok])
    return RunMetrics(
        ks=ks,
        scored=n,
        errored=len(errors),
        timeouts=sum(1 for error in errors if _TIMEOUT_MARK in error),
        excluded=sum(1 for record in ok if record.question_id not in scored_ids),
        recall=recall,
        mrr=mrr,
        mean_coverage=coverage,
        latency_p50_ms=p50,
        latency_p95_ms=p95,
        time_to_index_s=_time_to_index(run),
    )


def question_scores(run: Run, row: ScoreRow) -> dict[str, Any]:
    """One stored score row, checked exactly as summarize checks it (epic 3 #8, PD5)."""
    return _parse_row(run.id, row, run_ks(run.k))


def _parse_row(run_id: int, row: ScoreRow, ks: tuple[int, ...]) -> dict[str, Any]:
    def bad(why: str) -> ScoreDataError:
        return ScoreDataError(
            f"run {run_id} question {row.question_id}: metrics_json {why}"
        )

    try:
        metrics = json.loads(row.metrics_json)
    except json.JSONDecodeError as error:
        raise bad(f"is not valid JSON ({error.msg})") from None
    expected = {str(k) for k in ks}
    if not isinstance(metrics, dict) or "rr" not in metrics:
        raise bad("lacks rr")
    for key in ("hit", "coverage"):
        if not isinstance(metrics.get(key), dict) or set(metrics[key]) != expected:
            raise bad(f"has {key} for ks other than {list(ks)}")
    rank = metrics.get("first_hit_rank", False)
    # /compare reads the rank (epic 3 #11); bool is an int subclass but never a rank.
    if rank is not None and (not isinstance(rank, int) or isinstance(rank, bool)):
        raise bad("has no integer or null first_hit_rank")
    return metrics


def _percentiles(latencies: Sequence[float]) -> tuple[float | None, float | None]:
    if not latencies:
        return None, None
    if len(latencies) == 1:
        return latencies[0], latencies[0]
    cuts = statistics.quantiles(latencies, n=100, method="inclusive")
    return cuts[49], cuts[94]


def _time_to_index(run: Run) -> float | None:
    # Null first_xadd_at means the run found everything indexed and sent nothing (Decision 13).
    if run.first_xadd_at is None or run.all_indexed_at is None:
        return None
    return (run.all_indexed_at - run.first_xadd_at).total_seconds()


def _check_input(run: Run, items: Sequence[GoldenItem]) -> None:
    """Caller bugs (spec A6), checked before any read or write."""
    if run.status not in _SCORABLE:
        raise ValueError(
            f"run {run.id} is {run.status.value}; only SCORING or COMPLETE runs are scored"
        )
    if not items:
        raise ValueError(f"run {run.id}: items must not be empty")
    version = golden_version(items)  # raises ValueError on a duplicate id
    if version != run.golden_version:
        raise ValueError(
            f"run {run.id}: items have golden version {version}, the run was enqueued with {run.golden_version}"
        )
    if all(item.type is ItemType.UNANSWERABLE for item in items):
        raise ValueError(
            f"run {run.id}: no answerable item; the run would never get a score row"
        )


@dataclass(frozen=True)
class RescoreReport:
    rescored: list[int]
    skipped: list[int]
    failed: list[int]


def rescore_complete_runs(store: Store, golden: GoldenSet, tau: float) -> RescoreReport:
    """Score every COMPLETE run that has no rows under the current scorer version, from stored
    records only (E9, Decision 8). Run synchronously on start, before the API serves (Decision 20).

    A run whose golden version is not the one on disk is skipped: its evidence is gone, and the
    store keeps no snapshot (spec D2). A run with malformed stored data is logged and left for the
    next start; any other error (a broken store) propagates and stops start (plan PD10)."""
    scorer = Scorer(store, tau)
    report = RescoreReport(rescored=[], skipped=[], failed=[])
    for run in store.complete_runs_missing_scores(scorer.version):
        if run.golden_version != golden.golden_version:
            logger.warning(
                "run %s not re-scored under %s: it used golden version %s, the golden set on disk is %s",
                run.id,
                scorer.version,
                run.golden_version,
                golden.golden_version,
            )
            report.skipped.append(run.id)
            continue
        try:
            outcome = scorer.score(run, golden.items)
        except ValueError:
            logger.exception(
                "run %s not re-scored under %s: stored data is malformed",
                run.id,
                scorer.version,
            )
            report.failed.append(run.id)
            continue
        if isinstance(outcome, Abandoned):
            report.skipped.append(run.id)
        else:
            report.rescored.append(run.id)
    return report
