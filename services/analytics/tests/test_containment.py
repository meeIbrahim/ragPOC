from pathlib import Path

import pytest

from analytics import corpus, extractor
from analytics.matcher import Containment, containment, coverage, normalize, prepare_chunk, prepare_passage

REPO = Path(__file__).resolve().parents[3]
CORPUS = REPO / "evals" / "corpus"


def run(passage_text: str, doc_text: str) -> Containment:
    return containment(prepare_passage(passage_text), normalize(doc_text))


def seq(start: int, stop: int) -> str:
    return " ".join(f"t{i}" for i in range(start, stop))


def test_c1_contained_once():
    c = run(seq(0, 5), f"a b {seq(0, 5)} c d")
    assert c.occurrences == (2,)
    assert c.contained
    assert c.matched_prefix == 5
    assert c.prefix_at == 2
    assert c.expected is None
    assert c.found is None


def test_c2_contained_twice():
    c = run(seq(0, 4), f"{seq(0, 4)} x y {seq(0, 4)}")
    assert c.occurrences == (0, 6)
    assert c.prefix_at == 0


def test_c3_wrong_token_in_the_middle():
    c = run(seq(0, 10), f"x {seq(0, 4)} bad {seq(5, 10)} y")
    assert not c.contained
    assert c.occurrences == ()
    assert c.matched_prefix == 4
    assert c.prefix_at == 1
    assert c.expected == "t4"
    assert c.found == "bad"


def test_c4_scattered_grams_are_covered_but_not_contained():
    doc = f"{seq(0, 3)} sep {seq(1, 4)} sep {seq(2, 5)} sep {seq(3, 6)}"
    p = prepare_passage(seq(0, 6))
    assert coverage(p, [prepare_chunk(doc)]) == 1.0
    assert not containment(p, normalize(doc)).contained


def test_c5_first_token_absent():
    c = run(seq(0, 5), "nothing here matches at all")
    assert c.occurrences == ()
    assert c.matched_prefix == 0
    assert c.prefix_at is None
    assert c.expected == "t0"
    assert c.found is None


def test_c6_prefix_runs_off_the_end():
    c = run(seq(0, 6), f"intro {seq(0, 3)}")
    assert not c.contained
    assert c.matched_prefix == 3
    assert c.prefix_at == 1
    assert c.expected == "t3"
    assert c.found is None


def test_c7_longest_prefix_wins_and_first_on_ties():
    doc = f"{seq(0, 2)} zz {seq(0, 4)} qq {seq(0, 4)} ww"
    c = run(seq(0, 10), doc)
    assert c.matched_prefix == 4
    assert c.prefix_at == 3  # the later 4-token match at 8 loses the tie
    assert c.expected == "t4"
    assert c.found == "qq"


def test_c8_line_break_hyphen_hint():
    c = run("a very well-known fact", "a very well-\nknown fact")
    assert not c.contained
    assert c.matched_prefix == 2
    assert c.expected == "well"
    assert c.found == "wellknown"


@pytest.mark.parametrize("name", [p.name for p in corpus.corpus_files(CORPUS)])
def test_z1_real_corpus_passage_is_contained_and_covered(name):
    text = extractor.extract(name, (CORPUS / name).read_bytes())
    tokens = normalize(text)
    assert len(tokens) > 130
    p = prepare_passage(" ".join(tokens[100:130]))
    c = containment(p, tokens)
    assert c.contained
    assert c.occurrences[0] <= 100
    assert coverage(p, [prepare_chunk(" ".join(tokens))]) == 1.0
