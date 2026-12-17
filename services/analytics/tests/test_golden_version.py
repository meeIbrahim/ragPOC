import hashlib
import json
import unicodedata

import pytest

from analytics.golden import Evidence, GoldenItem, ItemType, Provenance, golden_version, parse_golden

from golden_helpers import HASH, HASH_B, item, line


def items_of(*dicts) -> tuple[GoldenItem, ...]:
    result = parse_golden("\n".join(line(d) for d in dicts))
    assert result.problems == ()
    return result.items


def version_of(*dicts) -> str:
    return golden_version(items_of(*dicts))


A = item(id="a-1", question="Q one?", golden_answer="A one.", evidence=[{"doc_hash": HASH, "text": "alpha beta"}], tags=["x", "y"])
B = item(id="b-1", question="Q two?", golden_answer="A two.", type="unanswerable", evidence=[], tags=[], provenance="synthetic_reviewed")

# The canonical form written out by hand: sorted keys, compact separators, items sorted by id.
CANONICAL = (
    '[{"evidence":[{"doc_hash":"' + HASH + '","text":"alpha beta"}],"golden_answer":"A one.","id":"a-1",'
    '"provenance":"human","question":"Q one?","tags":["x","y"],"type":"single_fact"},'
    '{"evidence":[],"golden_answer":"A two.","id":"b-1","provenance":"synthetic_reviewed",'
    '"question":"Q two?","tags":[],"type":"unanswerable"}]'
)
PINNED = "4d7108974e00e34dc633924bca22256b3e54f4cc981cd8c656fec8ef1087a0aa"


# V1: the canonical form is pinned, by hand-written string and by hex.
def test_version_is_the_sha256_of_the_hand_written_canonical_json():
    assert version_of(A, B) == hashlib.sha256(CANONICAL.encode("ascii")).hexdigest()


def test_version_matches_the_pinned_hex():
    assert version_of(A, B) == PINNED


# V2: formatting does not change the version (edge 11).
def reordered(d: dict) -> dict:
    return dict(reversed(list(d.items())))


@pytest.mark.parametrize(
    "text",
    [
        "\n".join([json.dumps(B), json.dumps(A)]),
        "\n".join([json.dumps(reordered(A)), json.dumps(reordered(B))]),
        "\n\n".join([json.dumps(A, separators=(" ,", " : ")), "   ", json.dumps(B)]) + "\n\n",
        "\r\n".join([json.dumps(A), json.dumps(B)]) + "\r\n",
    ],
)
def test_formatting_does_not_change_the_version(text):
    result = parse_golden(text)

    assert result.problems == ()
    assert golden_version(result.items) == version_of(A, B)


def test_escaped_and_literal_unicode_give_the_same_version():
    escaped = '{"id": "a-1", "question": "caf\\u00e9?", "golden_answer": "a", "type": "unanswerable", "evidence": [], "tags": [], "provenance": "human"}'
    literal = escaped.replace("\\u00e9", "é")

    assert golden_version(parse_golden(escaped).items) == golden_version(parse_golden(literal).items)


# V3: content changes change the version.
@pytest.mark.parametrize(
    "change",
    [
        {"question": "Q one!"},
        {"golden_answer": "A one!"},
        {"evidence": [{"doc_hash": HASH, "text": "alpha betA"}]},
        {"evidence": [{"doc_hash": HASH_B, "text": "alpha beta"}]},
        {"type": "multi_sentence"},
        {"provenance": "synthetic_reviewed"},
        {"tags": ["y", "x"]},
        {"tags": ["x"]},
        {"id": "a-2"},
    ],
)
def test_any_content_change_changes_the_version(change):
    assert version_of({**A, **change}, B) != version_of(A, B)


def test_swapping_two_evidence_passages_changes_the_version():
    ev = [{"doc_hash": HASH, "text": "alpha"}, {"doc_hash": HASH_B, "text": "beta"}]

    assert version_of({**A, "evidence": ev}) != version_of({**A, "evidence": ev[::-1]})


def test_nfc_and_nfd_are_different_content():
    word = "café"
    nfc = {**A, "question": unicodedata.normalize("NFC", word)}
    nfd = {**A, "question": unicodedata.normalize("NFD", word)}

    assert version_of(nfc) != version_of(nfd)


# V4: no items.
def test_zero_items_hash_the_empty_list():
    assert golden_version(()) == hashlib.sha256(b"[]").hexdigest()


# V5: duplicate ids cannot be ordered.
def test_duplicate_ids_raise_value_error():
    one = GoldenItem("a-1", "q", "a", ItemType.UNANSWERABLE, (), (), Provenance.HUMAN)
    two = GoldenItem("a-1", "q2", "a", ItemType.UNANSWERABLE, (Evidence(HASH, "t"),), (), Provenance.HUMAN)

    with pytest.raises(ValueError, match="a-1"):
        golden_version([one, two])


def test_non_ascii_text_is_hashed_as_ascii_escapes():
    d = item(id="a-1", question="café?", golden_answer="a", type="unanswerable", evidence=[], tags=[])
    canonical = (
        '[{"evidence":[],"golden_answer":"a","id":"a-1","provenance":"human",'
        '"question":"caf\\u00e9?","tags":[],"type":"unanswerable"}]'
    )

    assert version_of(d) == hashlib.sha256(canonical.encode("ascii")).hexdigest()
