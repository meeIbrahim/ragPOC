"""analytics.show library (feature 6): locate, render_context, find_item, show_item."""

import pytest

from analytics import extractor, matcher, show
from analytics.errors import SetupError
from analytics.golden import parse_golden
from analytics.manifest import load_manifest
from conftest import numbered_doc, words
from golden_helpers import line


def spans_of(text):
    return matcher.normalize_spans(text)


# --- locate (H1-H3, H9) --------------------------------------------------------------------------


def test_locate_returns_the_span_of_first_to_last_token():  # H1
    text = "alpha beta gamma delta epsilon zeta eta"

    assert show.locate("gamma delta epsilon", spans_of(text)) == [(11, 30)]
    assert text[11:30] == "gamma delta epsilon"


def test_locate_finds_a_passage_joined_across_a_line_break():  # H2
    text = "one two three\nfour five six\nseven"
    (start, end), = show.locate("three four five", spans_of(text))

    assert text[start:end] == "three\nfour five"


def test_locate_finds_every_occurrence_in_document_order():  # H3
    text = "go to the market now. later, go to the market again"
    found = show.locate("go to the market", spans_of(text))

    assert [text[s:e] for s, e in found] == ["go to the market"] * 2
    assert found[0][0] < found[1][0]


def test_locate_lists_overlapping_occurrences_separately():  # edge 5
    text = "a b c a b c a b c"

    assert len(show.locate("a b c a b c", spans_of(text))) == 2


def test_locate_returns_nothing_for_a_passage_that_is_not_there():
    assert show.locate("no such words here", spans_of("alpha beta gamma delta")) == []


def test_locate_returns_nothing_for_a_passage_too_short_to_match():
    assert show.locate("one two", spans_of("one two three")) == []


@pytest.mark.parametrize(
    "passage",
    ["alpha beta gamma", "Beta   GAMMA\ndelta", "gamma delta zeta", "ﬁnd the ﬁle", "Cur- rent state", "Cur-\nrent state of"],
)
def test_locate_agrees_with_containment(passage):  # H9
    text = "Alpha beta gamma delta, ﬁnd the file. Cur-\nrent state of beta gamma\ndelta."
    doc_spans = spans_of(text)
    tokens = [token for token, _, _ in doc_spans]
    try:
        prepared = matcher.prepare_passage(passage)
    except ValueError:
        pytest.skip("passage under 3 tokens")

    expected = [i for i in range(len(tokens)) if tokens[i : i + len(prepared.tokens)] == list(prepared.tokens)]

    assert len(show.locate(passage, doc_spans)) == len(expected)
    assert bool(show.locate(passage, doc_spans)) == matcher.containment(prepared, tokens).contained


# --- render_context (H4-H6) ----------------------------------------------------------------------


def _marked(text, start, end, color=False):
    return "\n".join(show.render_context(text, start, end, color))


def test_context_is_about_300_chars_widened_to_whitespace_with_ellipses():  # H4
    text = " ".join(f"w{i:03d}" for i in range(400))
    start = text.index("w200")
    end = start + len("w200 w201")
    rendered = _marked(text, start, end)

    assert rendered.startswith("…")
    assert rendered.endswith("…")
    before, rest = rendered[1:].split(">>>")
    passage, after = rest.split("<<<")
    assert passage == "w200 w201"
    assert 300 <= len(before) <= 300 + 5
    assert 300 <= len(after) - 1 <= 300 + 5
    assert before.split()[0].startswith("w") and len(before.split()[0]) == 4  # no cut word
    assert after.rstrip("…").split()[-1].startswith("w") and len(after.rstrip("…").split()[-1]) == 4


def test_no_ellipsis_at_document_start_or_end():  # H5
    text = "first words here and last"
    tail = text.index("and last")

    assert _marked(text, 0, 11) == ">>>first words<<< here and last"
    assert _marked(text, tail, len(text)) == "first words here >>>and last<<<"


def test_start_and_end_flags_are_independent():  # H5
    text = "x " * 400
    rendered = _marked(text, 0, 5)

    assert not rendered.startswith("…")
    assert rendered.endswith("…")


def test_markers_when_not_color_and_ansi_when_color():  # H6
    plain = _marked("one two three four", 4, 13)
    colored = _marked("one two three four", 4, 13, color=True)

    assert ">>>two three<<<" in plain and "\x1b" not in plain
    assert "\x1b[7mtwo three\x1b[0m" in colored and ">>>" not in colored and "<<<" not in colored


def test_continuation_lines_keep_the_original_line_breaks():
    assert show.render_context("aaa\nbbb ccc\nddd", 4, 11, False) == ["aaa", ">>>bbb ccc<<<", "ddd"]


def test_a_long_run_without_spaces_does_not_print_the_whole_document():
    text = "x" * 5000 + " target words here " + "y" * 5000
    start = text.index("target")
    rendered = _marked(text, start, start + len("target words here"))

    # 300 widened by at most 300 on each side, plus the passage; the document is 10,000 characters
    assert len(rendered) < 1300


# --- find_item (S1-S5, S7-S9) --------------------------------------------------------------------


def _sources(env, golden=(), drafts=None):
    env.write_golden(*golden)
    if drafts is not None:
        env.write_drafts(*drafts)
    return show.load_sources(env.golden, env.drafts)


def test_item_in_golden_file_reports_file_and_line(lint_env):  # S1
    env = lint_env()
    sources = _sources(env, [env.item(id="g-one"), env.item(id="g-two")])

    lookup = show.find_item(sources, "g-two")

    assert [(m.file, m.line, m.item.id) for m in lookup.matches] == [("golden.jsonl", 2, "g-two")]
    assert lookup.warnings == () and lookup.failures == ()


def test_item_in_drafts_file_reports_drafts_file(lint_env):  # S2
    env = lint_env()
    sources = _sources(env, [env.item(id="g-one")], [env.item(id="d-one", provenance="draft")])

    lookup = show.find_item(sources, "d-one")

    assert [(m.file, m.line) for m in lookup.matches] == [("golden.drafts.jsonl", 1)]


def test_id_in_both_files_shows_both_with_a_warning(lint_env):  # S3
    env = lint_env()
    sources = _sources(env, [env.item(id="same-id")], [env.item(id="same-id", provenance="draft")])

    lookup = show.find_item(sources, "same-id")

    assert [m.file for m in lookup.matches] == ["golden.jsonl", "golden.drafts.jsonl"]
    assert any("id in both files, move do not copy" in w for w in lookup.warnings)


def test_unknown_id_lists_up_to_three_close_ids(lint_env):  # S4
    env = lint_env()
    ids = ["k8s-001", "k8s-002", "k8s-003", "k8s-004", "rust-001"]
    sources = _sources(env, [env.item(id=i) for i in ids])

    lookup = show.find_item(sources, "k8s-00")

    assert lookup.matches == () and 1 <= len(lookup.close) <= 3
    assert set(lookup.close) <= set(ids)


def test_unknown_id_with_nothing_close(lint_env):  # S4
    env = lint_env()
    sources = _sources(env, [env.item(id="k8s-001")])

    assert show.find_item(sources, "zzzzzzzz").close == ()


def test_missing_drafts_file_is_empty_without_a_message(lint_env):  # S5
    env = lint_env()
    env.write_golden(env.item(id="g-one"))
    assert not env.drafts.exists()

    sources = show.load_sources(env.golden, env.drafts)
    lookup = show.find_item(sources, "g-one")

    assert len(lookup.matches) == 1 and lookup.warnings == ()


def test_missing_golden_file_is_a_setup_error(lint_env):  # S6
    env = lint_env()
    env.golden.unlink()

    with pytest.raises(SetupError, match="golden file not found"):
        show.load_sources(env.golden, env.drafts)


def test_draft_provenance_in_golden_file_still_shows_with_a_warning(lint_env):  # S7
    env = lint_env()
    sources = _sources(env, [env.item(id="oops", provenance="draft")])

    lookup = show.find_item(sources, "oops")

    assert len(lookup.matches) == 1
    assert any("provenance 'draft' in the golden file, run lint" in w for w in lookup.warnings)


def test_id_on_a_schema_failing_line_names_file_and_line(lint_env):  # S8
    env = lint_env()
    broken = env.item(id="bad-one", type="not_a_type")
    sources = _sources(env, [env.item(id="fine"), broken])

    lookup = show.find_item(sources, "bad-one")

    assert lookup.matches == ()
    assert lookup.failures == ("golden.jsonl:2 bad-one fails the schema, run lint",)


def test_malformed_json_on_another_line_does_not_stop_a_valid_item(lint_env):  # S9
    env = lint_env()
    sources = _sources(env, ["{not json", env.item(id="good-one")])

    lookup = show.find_item(sources, "good-one")

    assert [(m.file, m.line) for m in lookup.matches] == [("golden.jsonl", 2)]


def test_duplicate_id_inside_one_file_shows_the_first_and_warns(lint_env):
    env = lint_env()
    sources = _sources(env, [env.item(id="dup-id"), env.item(id="dup-id")])

    lookup = show.find_item(sources, "dup-id")

    assert [m.line for m in lookup.matches] == [1]
    assert any("duplicate id on line 2, run lint" in w for w in lookup.warnings)


# --- show_item (H7, H8, D3, C2, R2-R5) -----------------------------------------------------------


def _show(env, item_id, color=False, parser_version=None):
    manifest = load_manifest(env.manifest_path)
    sources = show.load_sources(env.golden, env.drafts)
    version = parser_version or extractor.reference_parser_version()
    return show.show_item(item_id, sources, manifest, env.paths.corpus, version, color)


def test_header_question_answer_and_evidence_block(lint_env):  # R2, R3
    env = lint_env()
    env.write_golden(env.item(id="a-one", span=(12, 20), tags=["pods", "life"], question="Q here?", golden_answer="Answer."))

    result = _show(env, "a-one")
    out = "\n".join(result.lines)

    assert result.lines[0] == "a-one  golden.jsonl:1  single_fact  human  tags: pods, life"
    assert "Q: Q here?" in out and "A: Answer." in out
    assert "evidence[0]  a.md  1 occurrence" in out
    assert "[1/1]" in out and ">>>a12 a13" in out and "a19<<<" in out
    assert result.problems == [] and result.not_contained is False


def test_two_occurrences_are_counted_and_numbered(lint_env):  # H3
    doc = numbered_doc("a", 30) + "\n" + words("a", 5, 12) + "\n"
    env = lint_env(files={"a.md": doc})
    env.write_golden(env.item(id="twice", span=(5, 12)))

    out = "\n".join(_show(env, "twice").lines)

    assert "2 occurrences" in out and "[1/2]" in out and "[2/2]" in out


def test_not_contained_passage_is_reported_and_the_rest_still_prints(lint_env):  # H7
    env = lint_env()
    good = {"doc_hash": env.hashes["a.md"], "text": words("a", 10, 25)}
    bad = {"doc_hash": env.hashes["a.md"], "text": "nothing like the document at all"}
    env.write_golden(env.item(id="half", evidence=[bad, good]))

    result = _show(env, "half")
    out = "\n".join(result.lines)

    assert "evidence[0]  a.md" in out and "not contained, run lint" in out
    assert "evidence[1]  a.md  1 occurrence" in out
    assert result.not_contained is True


def test_unanswerable_without_evidence_says_so(lint_env):  # H8
    env = lint_env()
    env.write_golden(env.item(id="nope", type="unanswerable", evidence=[]))

    result = _show(env, "nope")

    assert "no evidence (reviewer checks the topic)" in result.lines
    assert result.not_contained is False and result.problems == []


def test_unknown_id_is_a_problem_with_close_ids(lint_env):
    env = lint_env()
    env.write_golden(env.item(id="k8s-001"))

    result = _show(env, "k8s-002")

    assert result.problems and "k8s-001" in result.problems[0]


def test_both_files_each_headed_by_file_and_line(lint_env):  # A5
    env = lint_env()
    env.write_golden(env.item(id="same-id"))
    env.write_drafts(env.item(id="same-id", provenance="draft"))

    result = _show(env, "same-id")

    headers = [l for l in result.lines if l.startswith("same-id  ")]
    assert headers[0].split("  ")[1] == "golden.jsonl:1" and headers[1].split("  ")[1] == "golden.drafts.jsonl:1"
    assert any("id in both files" in w for w in result.warnings)


def test_only_cited_documents_are_drift_checked(lint_env):  # D3
    env = lint_env()
    env.write_golden(env.item(id="a-one"))
    (env.paths.corpus / "b.txt").write_text("changed uncited document")

    assert _show(env, "a-one").problems == []


def test_cited_document_drift_is_a_setup_error(lint_env):  # D1
    env = lint_env()
    env.write_golden(env.item(id="a-one"))
    (env.paths.corpus / "a.md").write_text(numbered_doc("a", 200) + "extra\n")

    with pytest.raises(SetupError, match="corpus drift, run `analytics corpus verify`") as caught:
        _show(env, "a-one")
    assert "a.md: bytes changed" in str(caught.value)


def test_parser_version_difference_is_a_setup_error(lint_env):  # D2
    env = lint_env()
    env.write_golden(env.item(id="a-one"))

    with pytest.raises(SetupError, match="corpus drift, run `analytics corpus verify`") as caught:
        _show(env, "a-one", parser_version="0.0.0-other")
    assert "parser version differs" in str(caught.value)


def test_doc_hash_missing_from_manifest_names_the_hash(lint_env):  # D4
    env = lint_env()
    ghost = "f" * 64
    env.write_golden(env.item(id="ghost", evidence=[{"doc_hash": ghost, "text": words("a", 1, 9)}]))

    with pytest.raises(SetupError, match=ghost):
        _show(env, "ghost")


def test_each_cited_document_is_extracted_once(lint_env, monkeypatch):  # C2
    env = lint_env()
    passages = [{"doc_hash": env.hashes["a.md"], "text": words("a", i, i + 10)} for i in (5, 40, 90)]
    env.write_golden(env.item(id="many", evidence=passages))
    calls = []
    real = extractor.extract
    monkeypatch.setattr(extractor, "extract", lambda name, data: calls.append(name) or real(name, data))

    _show(env, "many")

    assert calls == ["a.md"]


def test_blank_context_lines_carry_no_trailing_whitespace(lint_env):
    env = lint_env(files={"a.md": "intro line\n\n\n" + numbered_doc("a", 60)})
    env.write_golden(env.item(id="a-one", span=(0, 10)))

    lines = _show(env, "a-one").lines

    assert all(l == l.rstrip() for l in lines)


def test_lone_carriage_return_does_not_reach_the_terminal():
    assert show.render_context("aaa\rbbb ccc", 4, 11, False) == ["aaa", ">>>bbb ccc<<<"]
