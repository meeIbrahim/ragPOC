"""Tests for spikelib (spec .planning/specs/eval-spike.md, test list V/G/H).

Run: cd services/analytics && uv run pytest ../../scripts/spikes/eval-e2e
"""

from __future__ import annotations

from pathlib import Path

import pytest

from spikelib import (
    Hit,
    InvalidRound,
    Round,
    Verdict,
    classify,
    file_sha256,
    largest_gap,
    progress_window,
    readiness_timeout,
    run_verdict,
    total,
)


def hits(*rows: tuple[str, str, float]) -> list[Hit]:
    return [Hit(doc_hash=d, text=t, score=s) for d, t, s in rows]


BASE = hits(("a", "alpha", 0.9), ("b", "beta", 0.8), ("c", "gamma", 0.7))


def test_v1_equal_passes_are_identical() -> None:
    assert classify(BASE, list(BASE)) is Verdict.IDENTICAL
    assert run_verdict([Verdict.IDENTICAL, Verdict.IDENTICAL]) is Verdict.IDENTICAL


def test_v2_swap_inside_equal_scores_is_ties_only() -> None:
    base = hits(("a", "alpha", 0.9), ("b", "beta", 0.8), ("c", "gamma", 0.8))
    other = hits(("a", "alpha", 0.9), ("c", "gamma", 0.8), ("b", "beta", 0.8))
    assert classify(base, other) is Verdict.TIES_ONLY


def test_v3_score_delta_above_eps_is_drift() -> None:
    other = hits(("a", "alpha", 0.9 + 2e-6), ("b", "beta", 0.8), ("c", "gamma", 0.7))
    assert classify(BASE, other) is Verdict.DRIFT


def test_v4_different_set_is_drift() -> None:
    other = hits(("a", "alpha", 0.9), ("b", "beta", 0.8), ("d", "delta", 0.7))
    assert classify(BASE, other) is Verdict.DRIFT


def test_v5_swap_across_different_scores_is_drift() -> None:
    other = hits(("b", "beta", 0.8), ("a", "alpha", 0.9), ("c", "gamma", 0.7))
    assert classify(BASE, other) is Verdict.DRIFT


def test_v6_worst_question_decides_the_run() -> None:
    verdicts = [Verdict.IDENTICAL, Verdict.DRIFT, Verdict.TIES_ONLY, Verdict.IDENTICAL]
    assert run_verdict(verdicts) is Verdict.DRIFT
    assert run_verdict([Verdict.IDENTICAL, Verdict.TIES_ONLY]) is Verdict.TIES_ONLY
    with pytest.raises(ValueError):
        run_verdict([])


def test_v7_short_lists_compare_as_returned() -> None:
    seven = hits(*[(f"d{i}", f"text {i}", 0.9 - i / 100) for i in range(7)])
    assert classify(seven, list(seven)) is Verdict.IDENTICAL


def round_at(*offsets: float, start: float = 1000.0, invalid: bool = False) -> Round:
    return Round(start=start, indexed_at={f"h{i}": start + o for i, o in enumerate(offsets)}, invalid=invalid)


def test_g1_gap_and_total_from_first_publish() -> None:
    r = round_at(30, 40, 100, 400)
    assert largest_gap(r) == 300
    assert total(r) == 400


def test_g2_window_and_timeout_across_rounds() -> None:
    cold = round_at(100, 400)  # gaps 100, 300; largest 300; total 400
    warm = round_at(250, 270, 520)  # gaps 250, 20, 250; largest 250; total 520
    assert readiness_timeout([cold, warm]) == 780  # 1.5 x 520
    assert progress_window([cold, warm]) == 600  # 2 x 300, the max over rounds


def test_g3_failed_round_is_refused() -> None:
    bad = round_at(30, 40, invalid=True)
    with pytest.raises(InvalidRound):
        largest_gap(bad)
    with pytest.raises(InvalidRound):
        progress_window([round_at(30), bad])
    with pytest.raises(InvalidRound):
        readiness_timeout([bad])
    unfinished = Round(start=0.0, indexed_at={"h0": 10.0, "h1": None}, invalid=False)
    with pytest.raises(InvalidRound):
        total(unfinished)
    with pytest.raises(ValueError):
        progress_window([])


def test_g4_all_indexed_on_one_poll() -> None:
    r = round_at(50, 50, 50, 50)
    assert largest_gap(r) == 50
    assert total(r) == 50


def test_h1_file_sha256(tmp_path: Path) -> None:
    f = tmp_path / "abc.bin"
    f.write_bytes(b"abc")
    assert file_sha256(f) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


# Added at code review (beyond the approved V/G/H list): classify branches V1-V7 do not reach.


def test_x1_length_change_is_drift() -> None:
    assert classify(BASE, BASE[:2]) is Verdict.DRIFT


def test_x2_tie_group_with_changed_score_is_drift() -> None:
    base = hits(("a", "alpha", 0.9), ("b", "beta", 0.8), ("c", "gamma", 0.8))
    other = hits(("a", "alpha", 0.9), ("c", "gamma", 0.8), ("b", "beta", 0.8 + 2e-6))
    assert classify(base, other) is Verdict.DRIFT


def test_x3_duplicate_texts_and_eps_boundary() -> None:
    base = hits(("a", "same", 0.5), ("a", "same", 0.5), ("b", "beta", 0.25))
    other = hits(("a", "same", 0.5), ("a", "same", 0.5 + 5e-7), ("b", "beta", 0.25))
    assert classify(base, other) is Verdict.IDENTICAL  # duplicate texts pair up, delta under eps
    # Boundary with binary-exact values: a delta of exactly eps is still equal, just above is not.
    assert classify(base, hits(("a", "same", 0.5), ("a", "same", 0.75), ("b", "beta", 0.25)), eps=0.25) is Verdict.IDENTICAL
    assert classify(base, hits(("a", "same", 0.5), ("a", "same", 0.875), ("b", "beta", 0.25)), eps=0.25) is Verdict.DRIFT
