import json

import pytest

from analytics.golden import (
    Evidence,
    GoldenItem,
    ItemType,
    Provenance,
    parse_golden,
)

HASH = "a" * 64
HASH_B = "b" * 64


def item(**overrides) -> dict:
    base = {
        "id": "k8s-003",
        "question": "What happens to a Pod's containers when the Pod is deleted?",
        "golden_answer": "They are terminated after a grace period.",
        "type": "single_fact",
        "evidence": [{"doc_hash": HASH, "text": "containers are terminated"}],
        "tags": ["pods", "lifecycle"],
        "provenance": "human",
    }
    base.update(overrides)
    return base


def line(d: dict) -> str:
    return json.dumps(d)


def without(d: dict, *keys: str) -> dict:
    return {k: v for k, v in d.items() if k not in keys}


def messages(text: str, **kwargs) -> list[str]:
    return [p.message for p in parse_golden(text, **kwargs).problems]


# S1: one valid item of each type parses into the expected model, exactly as written.
@pytest.mark.parametrize("kind", ["single_fact", "multi_sentence", "multi_doc", "unanswerable"])
def test_valid_item_of_each_type_parses(kind):
    d = item(type=kind, evidence=[] if kind == "unanswerable" else item()["evidence"])

    result = parse_golden(line(d))

    assert result.problems == ()
    assert result.items == (
        GoldenItem(
            id="k8s-003",
            question=d["question"],
            golden_answer=d["golden_answer"],
            type=ItemType(kind),
            evidence=tuple(Evidence(e["doc_hash"], e["text"]) for e in d["evidence"]),
            tags=("pods", "lifecycle"),
            provenance=Provenance.HUMAN,
        ),
    )
    assert isinstance(result.items[0].evidence, tuple)
    assert isinstance(result.items[0].tags, tuple)


FIELDS = ["id", "question", "golden_answer", "type", "evidence", "tags", "provenance"]


# S2: each missing field and each unknown field is named; they add up.
@pytest.mark.parametrize("field", FIELDS)
def test_missing_field_is_reported_by_name(field):
    result = parse_golden(line(without(item(), field)))

    assert result.items == ()
    assert [p.message for p in result.problems] == [f"missing field '{field}'"]


def test_unknown_field_is_reported_by_name():
    result = parse_golden(line(item(provenence="human")))

    assert result.items == ()
    assert [p.message for p in result.problems] == ["unknown field 'provenence'"]


def test_two_missing_fields_and_one_unknown_give_three_problems():
    d = without(item(), "tags", "question")
    d["extra"] = 1

    assert sorted(messages(line(d))) == sorted(
        ["missing field 'question'", "missing field 'tags'", "unknown field 'extra'"]
    )
