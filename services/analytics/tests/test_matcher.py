import itertools

import pytest

from analytics.matcher import (
    best_coverage_at_k,
    coverage,
    coverage_at_k,
    first_hit_rank,
    hit_at_k,
    prepare_chunk,
    prepare_passage,
)


def words(start: int, stop: int, prefix: str = "t") -> str:
    return " ".join(f"{prefix}{i}" for i in range(start, stop))


def passage(start: int, stop: int):
    return prepare_passage(words(start, stop))


def chunk(start: int, stop: int, prefix: str = "t"):
    return prepare_chunk(words(start, stop, prefix))


def filler(n: int):
    return prepare_chunk(words(0, n, "pad"))


def test_m7_verbatim_in_one_chunk():
    p = prepare_passage("The pod is the smallest deployable unit in Kubernetes.")
    c = prepare_chunk("Intro text. The pod is the smallest deployable unit in Kubernetes! More text.")
    assert coverage(p, [c]) == 1.0


def test_m8_split_across_two_chunks():
    p = passage(0, 10)
    a, b = chunk(0, 6), chunk(4, 10)  # overlap of 2 tokens keeps the boundary 3-grams
    assert coverage(p, [a]) < 1.0
    assert coverage(p, [b]) < 1.0
    assert coverage(p, [a, b]) == 1.0


def test_m9_big_chunk_with_same_vocabulary_scores_below_tau():
    p = passage(0, 20)
    # the passage's words, swapped in pairs and scattered through other sentences: no passage
    # 3-gram survives, so the real value is 0.0 (token-set coverage would give 1.0)
    swapped = [f"t{i + 1} t{i}" for i in range(0, 20, 2)]
    text = " . ".join(f"unrelated sentence number {n} says {s} and more filler words here" for n, s in enumerate(swapped))
    text = text + " " + "lorem ipsum dolor " * 80
    assert len(text) >= 1900
    value = coverage(p, [prepare_chunk(text)])
    assert value < 0.8
    assert value == 0.0


def test_m10_chunk_size_alone_changes_nothing():
    p = passage(0, 15)
    small_text = words(0, 15) + " " + "lorem ipsum dolor sit amet " * 17
    small = prepare_chunk(small_text)
    big = prepare_chunk(words(0, 15) + " " + "lorem ipsum dolor sit amet " * 90)
    assert 450 <= len(small_text) <= 600
    assert coverage(p, [small]) == 1.0
    assert coverage(p, [big]) == 1.0


def test_m11_grams_never_cross_chunks():
    p = passage(0, 3)
    assert coverage(p, [prepare_chunk("t0 t1"), prepare_chunk("t2")]) == 0.0
    p10 = passage(0, 10)
    # one token on the far side of the boundary is lost
    assert coverage(p10, [chunk(0, 9), prepare_chunk("t9 pad0 pad1")]) == 0.9
    assert coverage(p10, [chunk(0, 9), prepare_chunk("t9 pad0 pad1")]) == (10 - 1) / 10


def test_m12_repeats_never_exceed_one():
    p = prepare_passage("a b c a b c a b c a b c")
    assert coverage(p, [prepare_chunk("a b c a")]) == 1.0
    assert coverage(p, [prepare_chunk("a b c a b c a b c a b c a b c")] * 3) == 1.0


@pytest.mark.parametrize("text", ["", "one", "one two", "..."])
def test_m13_short_passage_rejected(text):
    with pytest.raises(ValueError):
        prepare_passage(text)


def test_m13_three_tokens_accepted():
    assert prepare_passage("a b c").tokens == ("a", "b", "c")


def test_m14_degenerate_inputs():
    p = [passage(0, 10)]
    assert coverage(p[0], []) == 0.0
    assert coverage(p[0], [prepare_chunk("")]) == 0.0
    assert hit_at_k(p, [], 1, 0.8) is False
    assert hit_at_k(p, [prepare_chunk("")], 1, 0.8) is False
    c = [chunk(0, 10)]
    for k in (0, -1):
        with pytest.raises(ValueError):
            coverage_at_k(p[0], c, k)
        with pytest.raises(ValueError):
            best_coverage_at_k(p, c, k)
        with pytest.raises(ValueError):
            hit_at_k(p, c, k, 0.8)
    with pytest.raises(ValueError):
        best_coverage_at_k([], c, 1)
    with pytest.raises(ValueError):
        hit_at_k([], c, 1, 0.8)
    with pytest.raises(ValueError):
        first_hit_rank([], c, 0.8)
    for tau in (0, 0.0, 1.5, -0.1):
        with pytest.raises(ValueError):
            hit_at_k(p, c, 1, tau)
        with pytest.raises(ValueError):
            first_hit_rank(p, c, tau)


def test_m15_any_one_rule():
    p1, p2 = passage(0, 10), passage(100, 110)
    assert hit_at_k([p1, p2], [chunk(0, 10)], 1, 0.8) is True
    # each passage half covered, by different chunks' halves: halves do not combine
    half = [chunk(0, 5), chunk(105, 110)]
    assert best_coverage_at_k([p1, p2], half, 2) == 0.5
    assert hit_at_k([p1, p2], half, 2, 0.8) is False


def test_m16_first_hit_rank_is_cumulative():
    p = [passage(0, 8)]
    chunks = [filler(5), chunk(0, 5), filler(5), chunk(3, 8)]
    assert first_hit_rank(p, chunks, 0.8) == 4
    assert first_hit_rank(p, [chunk(0, 8), filler(5)], 0.8) == 1
    assert first_hit_rank(p, [filler(5), filler(6)], 0.8) is None
    assert first_hit_rank(p, [], 0.8) is None


def test_m17_k_beyond_list_equals_whole_list():
    p = [passage(0, 8)]
    chunks = [chunk(0, 5), chunk(3, 8)]
    assert best_coverage_at_k(p, chunks, 50) == best_coverage_at_k(p, chunks, 2) == 1.0
    assert coverage_at_k(p[0], chunks, 99) == coverage_at_k(p[0], chunks, 2)


def test_m18_deterministic_and_tail_order_irrelevant():
    p = [passage(0, 8), passage(50, 60)]
    chunks = [chunk(0, 5), filler(4), chunk(3, 8), chunk(50, 60)]
    first = best_coverage_at_k(p, chunks, 2)
    assert best_coverage_at_k(p, chunks, 2) == first
    for tail in itertools.permutations(chunks[2:]):
        assert best_coverage_at_k(p, chunks[:2] + list(tail), 2) == first
        assert hit_at_k(p, chunks[:2] + list(tail), 2, 0.8) is False


def test_m19_best_is_max_not_mean():
    p = [passage(0, 10), passage(100, 110)]
    assert best_coverage_at_k(p, [chunk(0, 10)], 1) == 1.0


def test_m20_hit_at_exactly_tau():
    p = [passage(0, 10)]
    c = [chunk(0, 8)]
    assert best_coverage_at_k(p, c, 1) == 0.8
    assert hit_at_k(p, c, 1, 0.8) is True
    assert hit_at_k(p, c, 1, 0.81) is False
