import hashlib
import json

from analytics.matcher import prepare_chunk, prepare_passage
from analytics.score import KS, SCORER_VERSION, metrics_json, question_metrics

# One entry per SCORER_VERSION. Behaviour changes without a version bump fail this test; a bump
# means adding the new hash here (spec D3, plan PD5).
PINNED = {"1": "52ef5546bd3f64090bf41eaa451fe0cb5a165edd8ee08dcfa00ca351976d81bd"}

EVIDENCE = "t0 t1 t2 t3 t4 t5 t6 t7 t8 t9"
OTHER = "u0 u1 u2 u3 u4 u5 u6 u7 u8 u9"
NOISE = [f"n{i} m{i} o{i} p{i}" for i in range(10)]


def snapshot() -> str:
    passage = [prepare_passage(EVIDENCE)]
    cases = [
        [EVIDENCE] + NOISE[:9],  # hit at rank 1
        NOISE[:2] + [EVIDENCE] + NOISE[2:9],  # hit at rank 3
        NOISE[:1]
        + ["t0 t1 t2 t3 t4"]
        + NOISE[1:4]
        + ["t5 t6 t7 t8 t9"]
        + NOISE[4:8],  # split, hit at 6
        [],  # zero chunks
        NOISE[:2] + [EVIDENCE],  # fewer chunks than k
        NOISE,  # no hit
        ["t0 t1 t2 t3 t4 t5 t6 t7"] + NOISE[:9],  # coverage 0.8 at rank 1, exactly tau
        [OTHER, "t0 t1 t2 t3 t4 t5 t6"],  # coverage 0.7, below tau
    ]
    results = [
        metrics_json(
            question_metrics(passage, [prepare_chunk(c) for c in chunks], KS, 0.8)
        )
        for chunks in cases
    ]
    canonical = json.dumps(results, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def test_v2_scorer_behaviour_matches_the_pinned_version():
    assert PINNED.get(SCORER_VERSION) == snapshot(), (
        "scorer behaviour changed: bump SCORER_VERSION and add a PINNED entry "
        f"(current hash {snapshot()})"
    )
