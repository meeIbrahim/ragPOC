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


def problems_for(**overrides) -> list[str]:
    return messages(line(item(**overrides)))


# S3: id is a lowercase slug of at most 64 characters (edge 4).
@pytest.mark.parametrize("good", ["k8s-003", "a1", "a", "a-b-c", "x" * 64])
def test_valid_ids_pass(good):
    assert problems_for(id=good) == []


@pytest.mark.parametrize("bad", ["K8S-003", "k8s_003", "-a", "a-", "a--b", "", "x" * 65, "a b"])
def test_invalid_id_is_a_problem(bad):
    assert [m for m in problems_for(id=bad) if m.startswith("id:")]


@pytest.mark.parametrize("bad", [42, True, None, ["a"]])
def test_non_string_id_is_a_problem(bad):
    assert [m for m in problems_for(id=bad) if m.startswith("id:")]


# S4: question and golden_answer are real strings, kept exactly as written (edge 8).
@pytest.mark.parametrize("field", ["question", "golden_answer"])
@pytest.mark.parametrize("bad", ["", "   ", "\n\t", 42, None, True, ["x"]])
def test_bad_question_or_answer_is_a_problem(field, bad):
    assert [m for m in problems_for(**{field: bad}) if m.startswith(f"{field}:")]


@pytest.mark.parametrize("field", ["question", "golden_answer"])
def test_surrounding_spaces_are_kept(field):
    result = parse_golden(line(item(**{field: "  x "})))

    assert result.problems == ()
    assert getattr(result.items[0], field) == "  x "


# S5: type and provenance are exact enum strings.
@pytest.mark.parametrize("field", ["type", "provenance"])
@pytest.mark.parametrize("bad", ["Human", "SINGLE_FACT", "other", "", 1, None, True])
def test_bad_enum_value_is_a_problem(field, bad):
    assert [m for m in problems_for(**{field: bad}) if m.startswith(f"{field}:")]


# S6: evidence shape (edge 7).
@pytest.mark.parametrize("bad", [{}, "x", 3, None, {"doc_hash": HASH, "text": "t"}])
def test_evidence_must_be_a_list(bad):
    assert "evidence: must be a list" in problems_for(evidence=bad)


@pytest.mark.parametrize("bad", ["x", 1, None, ["a"]])
def test_evidence_element_must_be_an_object(bad):
    assert "evidence[0]: must be an object" in problems_for(evidence=[bad])


def test_evidence_missing_and_extra_keys_are_named_with_the_index():
    ev = [{"doc_hash": HASH, "text": "ok"}, {"doc_hash": HASH}, {"text": "t"}, {"doc_hash": HASH, "text": "t", "page": 1}]

    assert problems_for(evidence=ev) == [
        "evidence[1]: missing field 'text'",
        "evidence[2]: missing field 'doc_hash'",
        "evidence[3]: unknown field 'page'",
    ]


@pytest.mark.parametrize("bad", ["A" * 64, "a" * 63, "a" * 65, "g" * 64, "", 5, None])
def test_bad_doc_hash_names_the_index(bad):
    ev = [{"doc_hash": HASH, "text": "ok"}, {"doc_hash": bad, "text": "ok"}]

    assert problems_for(evidence=ev) == ["evidence[1].doc_hash: must be 64 lowercase hex characters"]


@pytest.mark.parametrize("bad", ["", "  ", "\n", 7, None, True])
def test_bad_evidence_text_names_the_index(bad):
    ev = [{"doc_hash": HASH, "text": bad}]

    assert [m for m in problems_for(evidence=ev) if m.startswith("evidence[0].text:")]


def test_evidence_text_is_kept_verbatim():
    result = parse_golden(line(item(evidence=[{"doc_hash": HASH, "text": " a  b\n"}])))

    assert result.items[0].evidence[0].text == " a  b\n"


# S7: evidence may be empty for any type; a missing key is a problem.
@pytest.mark.parametrize("kind", ["single_fact", "multi_sentence", "multi_doc", "unanswerable"])
def test_empty_evidence_is_accepted_for_every_type(kind):
    result = parse_golden(line(item(type=kind, evidence=[])))

    assert result.problems == ()
    assert result.items[0].evidence == ()


# S8: tags.
@pytest.mark.parametrize("bad", ["pods", None, {"a": 1}, 3])
def test_tags_must_be_a_list(bad):
    assert "tags: must be a list" in problems_for(tags=bad)


def test_bad_tag_elements_name_the_index():
    assert problems_for(tags=["ok", 5, ""]) == [
        "tags[1]: must be a non-empty string",
        "tags[2]: must be a non-empty string",
    ]


def test_duplicate_tag_is_a_problem():
    assert problems_for(tags=["a", "b", "a"]) == ["tags[2]: duplicate tag 'a'"]


def test_empty_tags_are_accepted():
    assert problems_for(tags=[]) == []


def test_present_fields_are_checked_even_when_another_field_is_missing():
    d = without(item(type="nope"), "tags")

    assert sorted(messages(line(d))) == sorted(
        ["missing field 'tags'", "type: must be one of single_fact, multi_sentence, multi_doc, unanswerable"]
    )
