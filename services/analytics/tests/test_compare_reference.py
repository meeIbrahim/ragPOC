"""McNemar against scipy (N5) and the runtime import check (N6 b), epic 3 #11.

scipy is test-only (spec A9): N5 skips when the parity group is absent (plan PD11).
"""

import subprocess
import sys

import pytest

from analytics.compare import mcnemar_exact


def test_n5_matches_scipy_binomtest():
    stats = pytest.importorskip("scipy.stats")
    for b in range(41):
        for c in range(41):
            if b + c == 0:
                continue
            expected = stats.binomtest(b, b + c, 0.5).pvalue
            assert mcnemar_exact(b, c) == pytest.approx(expected, rel=1e-12, abs=0), (
                b,
                c,
            )


def test_n6_runtime_import_loads_neither_scipy_nor_ranx():
    # A transitive import is caught here too, which the AST guard cannot see.
    code = (
        "import sys, analytics.compare, analytics.api.app; "
        "print(sorted(m for m in ('scipy', 'ranx') if m in sys.modules))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == "[]"
