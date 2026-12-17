import json

import pytest

from golden_helpers import HASH, HASH_B, item, line, raw_line, without

from analytics.golden import (
    Evidence,
    GoldenItem,
    ItemType,
    Provenance,
    parse_golden,
)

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


# P1: a duplicate key is a problem, at the top level and inside an evidence object (edge 1).
def test_duplicate_top_level_key_is_a_problem():
    text = raw_line().replace('"type": "single_fact"', '"type": "single_fact", "type": "unanswerable"')

    result = parse_golden(text)

    assert result.items == ()
    assert [p.message for p in result.problems] == ["duplicate key 'type'"]


def test_duplicate_key_inside_an_evidence_object_is_a_problem():
    text = raw_line().replace(f'"text": "containers are terminated"', '"text": "a", "text": "b"')

    assert [p.message for p in parse_golden(text).problems] == ["duplicate key 'text'"]


# P2: every problem on a line is reported (edge 2).
def test_three_problems_on_one_line_give_three_problems():
    d = item(type="nope", evidence=[{"doc_hash": "zz", "text": "t"}])
    d["extra"] = 1

    result = parse_golden(line(d))

    assert len(result.problems) == 3
    assert {p.line for p in result.problems} == {1}


# P3: line numbers are physical 1-based lines; clean items survive a bad neighbour (edge 3).
def test_line_numbers_and_clean_items_survive_blank_and_malformed_lines():
    text = "\n".join(
        [
            "",
            raw_line(id="a-1"),
            "   ",
            '{"id": "broken", "question": ',
            raw_line(id="a-2"),
            raw_line(id="a-3", type="nope"),
        ]
    )

    result = parse_golden(text)

    assert [i.id for i in result.items] == ["a-1", "a-2"]
    assert dict(result.lines) == {"a-1": 2, "a-2": 5}
    assert [(p.line, p.item_id) for p in result.problems] == [(4, None), (6, "a-3")]
    assert result.problems[0].message.startswith("invalid JSON")


# P4: a line that is not an object (edge 12).
@pytest.mark.parametrize("source", ["[1, 2]", '"text"', "null", "42", "true"])
def test_non_object_line_is_a_problem(source):
    result = parse_golden(source)

    assert result.items == ()
    assert [p.message for p in result.problems] == ["line must be a JSON object"]
    assert result.problems[0].item_id is None


# P5: first duplicate id wins; the later line is reported against the first (edge 5, PD2).
def test_duplicate_id_keeps_the_first_and_names_its_line():
    text = "\n".join([raw_line(id="a-1"), raw_line(id="b-1"), raw_line(id="a-1", question="other")])

    result = parse_golden(text)

    assert [i.id for i in result.items] == ["a-1", "b-1"]
    assert result.items[0].question != "other"
    assert [(p.line, p.item_id, p.message) for p in result.problems] == [(3, "a-1", "duplicate id a-1, first on line 1")]


def test_a_first_line_with_other_problems_still_owns_its_id():
    text = "\n".join([raw_line(id="a-1", type="nope"), raw_line(id="a-1")])

    result = parse_golden(text)

    assert result.items == ()
    assert [(p.line, p.message) for p in result.problems if "duplicate" in p.message] == [
        (2, "duplicate id a-1, first on line 1")
    ]


# P6: draft provenance only when allowed (edge 6).
def test_draft_is_a_problem_by_default_and_accepted_when_allowed():
    text = raw_line(provenance="draft")

    assert [p.message for p in parse_golden(text).problems] == [
        "provenance 'draft' is only allowed in the drafts file"
    ]
    allowed = parse_golden(text, allow_draft=True)
    assert allowed.problems == ()
    assert allowed.items[0].provenance is Provenance.DRAFT


# P7: blank lines and CRLF change nothing.
def test_blank_lines_and_crlf_give_the_same_items_as_lf():
    lf = "\n".join([raw_line(id="a-1"), raw_line(id="b-1")])
    crlf = "\r\n\r\n".join([raw_line(id="a-1"), raw_line(id="b-1")]) + "\r\n\r\n   \r\n"

    assert parse_golden(crlf).problems == ()
    assert parse_golden(crlf).items == parse_golden(lf).items


# P8: Problem text format.
def test_problem_string_has_line_id_and_message():
    result = parse_golden("\n".join([raw_line(id="K_1"), raw_line(id=5)]))

    assert [str(p) for p in result.problems] == [
        f"1 K_1 {result.problems[0].message}",
        f"2 - {result.problems[1].message}",
    ]
    assert result.problems[0].item_id == "K_1"


# P9: problems are sorted by line, then in the order found.
def test_problems_are_sorted_by_line():
    text = "\n".join([raw_line(id="a-1", type="x"), "{", raw_line(id="a-1"), raw_line(id="c-1", tags="x")])

    lines = [p.line for p in parse_golden(text).problems]

    assert lines == sorted(lines)
    assert lines[0] == 1


# P10: only "\n" ends a line. A raw U+2028, U+2029 or U+0085 inside a JSON string (verbatim PDF
# text) must not split the item, and must not shift later line numbers.
def test_unicode_line_separators_inside_strings_do_not_split_a_line():
    passage = "a\u2028b\u2029c\u0085d"
    text = "\n".join([raw_unicode_line(item(id="a-1", evidence=[{"doc_hash": HASH, "text": passage}])), raw_line(id="b-1", type="x")])

    result = parse_golden(text)

    assert result.items[0].evidence[0].text == passage
    assert [p.line for p in result.problems] == [2]


def raw_unicode_line(d: dict) -> str:
    return json.dumps(d, ensure_ascii=False)


# P11: draft is reported together with the other problems on the line, not one round later.
def test_draft_is_reported_alongside_other_problems():
    result = parse_golden(raw_line(provenance="draft", type="nope"))

    assert len(result.problems) == 2
    assert any("only allowed in the drafts file" in p.message for p in result.problems)
    assert any(p.message.startswith("type:") for p in result.problems)


# P12: a line json.loads cannot handle is a problem, never a crash.
@pytest.mark.parametrize("source", ['{"id": ' + "9" * 5000 + "}", "[" * 100000])
def test_pathological_json_is_a_problem_not_a_crash(source):
    result = parse_golden("\n".join([raw_line(id="a-1"), source]))

    assert [i.id for i in result.items] == ["a-1"]
    assert [(p.line, p.message.startswith("invalid JSON")) for p in result.problems] == [(2, True)]


# P13: an id with whitespace or a newline never breaks the one-line-per-problem format.
def test_odd_ids_are_escaped_in_the_problem_string():
    result = parse_golden("\n".join([raw_line(id="a\nb"), raw_line(id="a\nb")]))

    assert all("\n" not in str(p) for p in result.problems)
    assert result.problems[0].item_id == "a\nb"


def test_empty_id_is_not_tracked_as_a_duplicate():
    result = parse_golden("\n".join([raw_line(id=""), raw_line(id="")]))

    assert not any("duplicate" in p.message for p in result.problems)
