import hashlib
import json

from analytics.matcher import MATCHER_VERSION, containment, coverage, normalize, prepare_chunk, prepare_passage

# One entry per MATCHER_VERSION. Behaviour changes without a version bump fail this test; a bump
# means adding the new hash here.
PINNED = {"1": "4697add66c9c2d2e3220ac97e3447a5598e9ced58c6cf6a3d698dad31f117e79"}

NORMALIZE_INPUTS = [
    "The quick\tbrown\r\nFOX",
    'say "hi" — “now”, ’ok’',
    "ﬁle ＡＢＣ ǰ ΐ",
    "infor-\nmation infor‐\nmation infor­mation well-known",
    "String::from Rc<T> snake_case Straße José",
    "",
]


def snapshot() -> str:
    p10 = prepare_passage("t0 t1 t2 t3 t4 t5 t6 t7 t8 t9")
    results = {
        "normalize": [normalize(text) for text in NORMALIZE_INPUTS],
        "coverage": [
            coverage(p10, [prepare_chunk("t0 t1 t2 t3 t4 t5 t6 t7")]),
            coverage(p10, [prepare_chunk("t0 t1 t2 t3 t4 t5 t6 t7 t8"), prepare_chunk("t9 x y")]),
            coverage(p10, [prepare_chunk("t0 t1 t2 t3 t4 t5"), prepare_chunk("t4 t5 t6 t7 t8 t9")]),
            coverage(p10, [prepare_chunk("t1 t0 t3 t2 t5 t4 t7 t6 t9 t8")]),
            coverage(prepare_passage("a b c a b c a b c"), [prepare_chunk("a b c a")]),
        ],
        "containment": [],
    }
    for passage_text, doc_text in [
        ("a very well-known fact", "a very well-\nknown fact"),
        ("t0 t1 t2 t3 t4", "x t0 t1 t2 y t0 t1 t2 t3 z t0 t1 t2 t3 t4 t0 t1 t2 t3 t4"),
        ("t0 t1 t2 t3", "nothing"),
    ]:
        c = containment(prepare_passage(passage_text), normalize(doc_text))
        results["containment"].append(
            [list(c.occurrences), c.matched_prefix, c.prefix_at, c.expected, c.found]
        )
    canonical = json.dumps(results, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


def test_p2_matcher_behaviour_matches_the_pinned_version():
    assert PINNED.get(MATCHER_VERSION) == snapshot(), (
        "matcher behaviour changed: bump MATCHER_VERSION and add a PINNED entry "
        f"(current hash {snapshot()})"
    )
