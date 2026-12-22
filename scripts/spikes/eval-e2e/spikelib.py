"""Pure functions for the eval determinism and timing spike. Standard library only, so both the
rag-service and the analytics environments can import it (spec .planning/specs/eval-spike.md)."""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Iterable, Sequence
from enum import StrEnum
from pathlib import Path
from typing import NamedTuple

SCORE_EPS = 1e-6


class Hit(NamedTuple):
    doc_hash: str
    text: str
    score: float


class Verdict(StrEnum):
    # Declaration order is severity order: run_verdict picks the latest.
    IDENTICAL = "identical"
    TIES_ONLY = "ties_only"
    DRIFT = "drift"


_SEVERITY = {verdict: rank for rank, verdict in enumerate(Verdict)}


def hit_key(hit: Hit) -> tuple[str, str]:
    return hit.doc_hash, hit.text


def _close(a: float, b: float, eps: float) -> bool:
    return abs(a - b) <= eps


def _equal_score_runs(hits: Sequence[Hit], eps: float) -> list[tuple[int, int]]:
    """[start, end) spans of neighbouring hits whose scores are equal within eps."""
    runs, start = [], 0
    for i in range(1, len(hits) + 1):
        if i == len(hits) or not _close(hits[i].score, hits[i - 1].score, eps):
            runs.append((start, i))
            start = i
    return runs


def _same_scores_by_key(base: Sequence[Hit], other: Sequence[Hit], eps: float) -> bool:
    # Pair hits with the same key in sorted order, so duplicated chunk texts still pair up.
    by_key = sorted(base, key=lambda h: (hit_key(h), h.score))
    other_by_key = sorted(other, key=lambda h: (hit_key(h), h.score))
    return all(hit_key(a) == hit_key(b) and _close(a.score, b.score, eps) for a, b in zip(by_key, other_by_key, strict=True))


def classify(base: Sequence[Hit], other: Sequence[Hit], eps: float = SCORE_EPS) -> Verdict:
    """How a pass's hits for one question differ from the base pass's hits."""
    if len(base) != len(other):
        return Verdict.DRIFT
    if all(hit_key(a) == hit_key(b) and _close(a.score, b.score, eps) for a, b in zip(base, other, strict=True)):
        return Verdict.IDENTICAL
    for start, end in _equal_score_runs(base, eps):
        group, other_group = base[start:end], other[start:end]
        if Counter(map(hit_key, group)) != Counter(map(hit_key, other_group)):
            return Verdict.DRIFT
        if not _same_scores_by_key(group, other_group, eps):
            return Verdict.DRIFT
    return Verdict.TIES_ONLY


def run_verdict(verdicts: Iterable[Verdict]) -> Verdict:
    """The worst question verdict decides the run."""
    worst = max(verdicts, key=_SEVERITY.__getitem__, default=None)
    if worst is None:
        raise ValueError("no verdicts to combine")
    return worst


class InvalidRound(ValueError):
    """A round that cannot give timings: a document FAILED, the cap hit, or one never INDEXED."""


class Round(NamedTuple):
    start: float  # first publish (its XADD), seconds
    indexed_at: dict[str, float | None]  # hash -> first time seen INDEXED
    invalid: bool  # a document FAILED or the round cap was reached


def _indexed_times(round_: Round) -> list[float]:
    if round_.invalid:
        raise InvalidRound("round is invalid (a document FAILED or the cap was reached)")
    missing = [h for h, t in round_.indexed_at.items() if t is None]
    if missing or not round_.indexed_at:
        raise InvalidRound(f"documents never INDEXED: {missing}")
    return sorted(t for t in round_.indexed_at.values() if t is not None)


def largest_gap(round_: Round) -> float:
    """Longest wait for the next INDEXED document, the first wait counted from round start."""
    times = [round_.start, *_indexed_times(round_)]
    return max(b - a for a, b in zip(times, times[1:]))


def total(round_: Round) -> float:
    return _indexed_times(round_)[-1] - round_.start


def _require(rounds: Sequence[Round]) -> Sequence[Round]:
    if not rounds:
        raise ValueError("no rounds")
    return rounds


def progress_window(rounds: Sequence[Round]) -> float:
    return 2 * max(largest_gap(r) for r in _require(rounds))


def readiness_timeout(rounds: Sequence[Round]) -> float:
    return 1.5 * max(total(r) for r in _require(rounds))


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
