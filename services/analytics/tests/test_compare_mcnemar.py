"""Exact McNemar on Hit@5 (epic 3 #11, spec A2, plan PD3): N1-N4."""

import pytest

from analytics.compare import mcnemar_exact


@pytest.mark.parametrize(
    ("b", "c", "expected"),
    [
        (0, 0, 1.0),
        (3, 0, 0.25),
        (5, 0, 0.0625),
        (6, 0, 0.03125),
        (4, 2, 0.6875),
        (10, 3, 0.09228515625),
    ],
)
def test_n1_reference_values_are_exact(b, c, expected):
    # Dyadic values: exact float equality, checked against scipy.stats.binomtest when the spec was written.
    assert mcnemar_exact(b, c) == expected


def test_n2_symmetric():
    for b in range(31):
        for c in range(31):
            assert mcnemar_exact(b, c) == mcnemar_exact(c, b), (b, c)


def test_n3_balanced_counts_give_one_and_never_above_one():
    for b in range(31):
        assert mcnemar_exact(b, b) == 1.0
    for b in range(31):
        for c in range(31):
            assert 0.0 < mcnemar_exact(b, c) <= 1.0, (b, c)


@pytest.mark.parametrize(("b", "c"), [(-1, 0), (0, -1), (-3, -3)])
def test_n4_negative_count_raises(b, c):
    with pytest.raises(ValueError, match="non-negative"):
        mcnemar_exact(b, c)


@pytest.mark.parametrize(("b", "c"), [(True, 0), (0, False), (1.0, 0)])
def test_n4_non_int_count_raises(b, c):
    # PD3: bool is an int subclass but never a count, as config._int rejects it.
    with pytest.raises(ValueError, match="int"):
        mcnemar_exact(b, c)
