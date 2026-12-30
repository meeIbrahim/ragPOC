"""matched_spans (epic 4 #2, spec S1-S6, plan PD2): S3 highlight ranges from the 3-gram matcher."""

import random
from pathlib import Path

import pytest

from analytics import extractor, matcher
from analytics.spans import matched_spans

CORPUS = Path(__file__).resolve().parents[3] / "evals" / "corpus"
REAL_DOCS = sorted(p for p in CORPUS.iterdir() if p.name != "README.md" and p.is_file())


def test_s1_verbatim_passage_inside_other_text_gives_one_exact_range():
    passage = "The scheduler assigns pods to nodes"
    text = f"Intro words here. {passage}. Unrelated tail follows."
    start = text.index(passage)

    assert matched_spans(text, [passage]) == [[start, start + len(passage)]]


def test_s2_two_separate_runs_give_two_sorted_ranges():
    text = "alpha beta gamma one two three four delta epsilon zeta"
    spans = matched_spans(text, ["alpha beta gamma", "delta epsilon zeta"])

    assert spans == [[0, len("alpha beta gamma")], [text.index("delta"), len(text)]]


def test_s2_a_run_of_exactly_three_tokens_is_one_range():
    text = "x y alpha beta gamma z"

    assert matched_spans(text, ["alpha beta gamma"]) == [[4, 20]]


def test_s3_overlapping_matches_merge_into_one_range():
    # "a b c d" and "c d e f" share tokens c d: their 3-grams overlap in the chunk
    text = "a b c d e f"

    assert matched_spans(text, ["a b c d", "c d e f"]) == [[0, len(text)]]


def test_s3_two_passages_give_the_union_of_their_matches():
    text = "one two three gap gap gap four five six"
    spans = matched_spans(text, ["one two three", "four five six"])

    assert spans == [[0, 13], [text.index("four"), len(text)]]


def test_s4_no_shared_3gram_gives_empty_list():
    assert matched_spans("alpha beta gamma", ["delta epsilon zeta"]) == []
    # two shared tokens but no shared 3-gram
    assert matched_spans("alpha beta x", ["alpha beta y"]) == []


def test_s4_chunk_shorter_than_three_tokens_gives_empty_list():
    assert matched_spans("alpha beta", ["alpha beta gamma"]) == []
    assert matched_spans("", ["alpha beta gamma"]) == []


def test_s4_no_evidence_gives_empty_list():
    assert matched_spans("alpha beta gamma", []) == []


@pytest.mark.parametrize(
    ("text", "passage", "covered"),
    [
        ("Find The FILE now", "find the file", "Find The FILE"),
        ("the ﬁnal ﬁle list", "the final file", "the ﬁnal ﬁle"),
        ("a con-\ntainer runs here", "a container runs", "a con-\ntainer runs"),
    ],
    ids=["case", "ligature", "line-break hyphen"],
)
def test_s5_ranges_cover_the_original_characters(text, passage, covered):
    start = text.index(covered)

    assert matched_spans(text, [passage]) == [[start, start + len(covered)]]


def _check_property(text: str, evidence: list[str]) -> None:
    spans = matched_spans(text, evidence)
    evidence_grams = frozenset().union(*(matcher.grams(matcher.normalize(e)) for e in evidence))
    for start, end in spans:
        assert 0 <= start < end <= len(text)
        tokens = matcher.normalize(text[start:end])
        assert len(tokens) >= matcher.N
        # every token in a range belongs to some evidence 3-gram inside that range
        marked = set()
        for i in range(len(tokens) - matcher.N + 1):
            if tuple(tokens[i : i + matcher.N]) in evidence_grams:
                marked.update(range(i, i + matcher.N))
        assert marked == set(range(len(tokens)))
    for (_, prev_end), (next_start, _) in zip(spans, spans[1:]):
        assert prev_end < next_start


@pytest.mark.parametrize("doc", REAL_DOCS, ids=lambda p: p.name)
def test_s6_ranges_are_sorted_disjoint_and_fully_matched_on_real_documents(doc):
    text = extractor.extract(doc.name, doc.read_bytes())
    rng = random.Random(doc.name)
    chunk_start = rng.randrange(0, max(1, len(text) - 2000))
    chunk = text[chunk_start : chunk_start + 2000]
    # evidence: two slices of the chunk plus one from elsewhere in the document
    evidence = [chunk[100:400], chunk[900:1200], text[: min(len(text), 300)]]

    evidence = [e for e in evidence if len(matcher.normalize(e)) >= matcher.N]

    _check_property(chunk, evidence)
    assert matched_spans(chunk, evidence)  # the slices of the chunk itself always match
