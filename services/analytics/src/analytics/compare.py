"""Comparing two COMPLETE runs (epic 3 #11): exact McNemar on Hit@5 and the compare body.

Pure: no store, no clock, no I/O. EvalService.compare checks that the two runs may be compared
(status, golden version, corpus hash, k, current scorer version) and loads their rows; this module
trusts its caller on those checks (plan PD2).
"""

from __future__ import annotations

import math


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value on the discordant counts b and c (spec A2, PRD 7.4).

    It is the exact binomial test of b against n = b + c at p = 0.5, so it equals
    scipy.stats.binomtest(b, n, 0.5).pvalue. Integer arithmetic and one correctly rounded division
    give the nearest float to the exact value."""
    for count in (b, c):
        if not isinstance(count, int) or isinstance(count, bool):
            raise ValueError(f"McNemar counts must be int, got {count!r}")
        if count < 0:
            raise ValueError(f"McNemar counts must be non-negative, got {count}")
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(b, c) + 1))
    return min(1.0, (2 * tail) / 2**n)
