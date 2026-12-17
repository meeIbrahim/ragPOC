import pytest
from conftest import words

from golden_helpers import without

from analytics.lint import LintResult


def test_clean_golden_has_no_problems(lint_env):
    env = lint_env()
    env.write_golden(env.item())
    result = env.run()
    assert result.problems == []
    assert isinstance(result, LintResult)


# --- type rules and membership (T1, T2) ---------------------------------------------------------

def test_t1_unanswerable_with_evidence_is_one_problem(lint_env):
    env = lint_env()
    env.write_golden(env.item(type="unanswerable"))
    assert env.run().problems == ["golden.jsonl:1 item-1 type unanswerable must have no evidence"]


@pytest.mark.parametrize("kind", ["single_fact", "multi_sentence", "multi_doc"])
def test_t1_answerable_without_evidence_is_one_problem(lint_env, kind):
    env = lint_env()
    env.write_golden(env.item(type=kind, evidence=[]))
    assert env.run().problems == [f"golden.jsonl:1 item-1 type {kind} needs at least one evidence passage"]


def test_t1_multi_doc_needs_two_distinct_documents(lint_env):
    env = lint_env()
    one = env.item(type="multi_doc")
    same_doc = env.item(type="multi_doc", question="Which tokens come first in the second file?")
    same_doc["evidence"].append({"doc_hash": env.hashes["a.md"], "text": "a40 a41 a42 a43 a44 a45 a46 a47 a48 a49 a50 a51 a52 a53 a54"})
    two_docs = env.item(type="multi_doc", question="Which tokens come last in both files?")
    two_docs["evidence"].append({"doc_hash": env.hashes["b.txt"], "text": "b40 b41 b42 b43 b44 b45 b46 b47 b48 b49 b50 b51 b52 b53 b54"})
    env.write_golden(one, {**same_doc, "id": "item-2"}, {**two_docs, "id": "item-3"})
    assert env.run().problems == [
        "golden.jsonl:1 item-1 type multi_doc needs passages from at least 2 documents, got 1",
        "golden.jsonl:2 item-2 type multi_doc needs passages from at least 2 documents, got 1",
    ]


def test_t2_unknown_doc_hash_is_one_problem_and_skips_the_other_rules(lint_env):
    env = lint_env()
    bad = env.item()
    bad["evidence"][0]["doc_hash"] = "f" * 64
    bad["evidence"][0]["text"] = "too short"  # would fail length if it were checked
    bad["question"] = "a0 a1 a2 a3 a4 a5 a6 a7"  # would leak if a document were checked
    env.write_golden(bad)
    assert env.run().problems == [f"golden.jsonl:1 item-1 evidence[0]: doc_hash {'f' * 64} is not in the manifest"]


# --- files and cross-file rules (F1-F5) ---------------------------------------------------------

def test_f1_id_in_both_files_is_reported_once_on_the_drafts_line(lint_env):
    env = lint_env()
    env.write_golden(env.item(id="other-1", question="First unrelated question about layout?"), env.item(id="dup-1"))
    draft = env.item(id="dup-1", provenance="draft", question="A different drafted question entirely?")
    env.write_drafts(draft)
    assert env.run(with_drafts=True).problems == [
        "golden.drafts.jsonl:1 dup-1 id also in golden.jsonl:2 (move the item, do not copy it)"
    ]


def test_f2_duplicate_questions_after_normalization_name_the_first(lint_env):
    env = lint_env()
    env.write_golden(
        env.item(id="q-1", question="What is the layout of tokens?"),
        env.item(id="q-2", question="what is   the LAYOUT of tokens"),
    )
    env.write_drafts(env.item(id="q-3", provenance="draft", question="What is the layout, of tokens?!"))
    assert env.run(with_drafts=True).problems == [
        "golden.jsonl:2 q-2 question duplicates golden.jsonl:1 (q-1)",
        "golden.drafts.jsonl:1 q-3 question duplicates golden.jsonl:1 (q-1)",
    ]


def test_f3_draft_provenance_only_passes_in_the_drafts_file(lint_env):
    env = lint_env()
    env.write_golden(env.item(provenance="draft"))
    problems = env.run().problems
    assert len(problems) == 1 and "only allowed in the drafts file" in problems[0]
    env.write_golden()
    env.write_drafts(env.item(provenance="draft"))
    assert env.run(with_drafts=True).problems == []


def test_f3_the_drafts_file_is_not_read_without_the_flag(lint_env):
    env = lint_env()
    env.write_golden(env.item())
    env.write_drafts("{ not json")
    assert env.run().problems == []
    assert env.run(with_drafts=True).problems != []


def test_f4_a_malformed_line_and_a_rule_problem_are_both_reported(lint_env):
    env = lint_env()
    env.write_golden("{ not json", env.item(type="unanswerable"))
    problems = env.run().problems
    assert len(problems) == 2
    assert problems[0].startswith("golden.jsonl:1 - invalid JSON")
    assert problems[1] == "golden.jsonl:2 item-1 type unanswerable must have no evidence"


def test_f5_a_schema_invalid_item_gets_only_its_loader_problems(lint_env):
    env = lint_env()
    broken = without(env.item(type="unanswerable"), "golden_answer")
    broken["question"] = "a0 a1 a2 a3 a4 a5 a6 a7"
    broken["evidence"][0]["text"] = "short"
    env.write_golden(broken)
    assert env.run().problems == ["golden.jsonl:1 item-1 missing field 'golden_answer'"]


def test_f1_a_copied_item_gets_no_further_lines(lint_env):
    env = lint_env()
    env.write_golden(env.item(id="dup-1"))
    env.write_drafts(env.item(id="dup-1", provenance="draft", type="unanswerable", question="Another drafted question here?"))
    assert env.run(with_drafts=True).problems == [
        "golden.drafts.jsonl:1 dup-1 id also in golden.jsonl:1 (move the item, do not copy it)"
    ]


# --- per-passage rules: length and containment (T3, T4, T6) -------------------------------------



def passage_item(env, text, doc="a.md", **overrides):
    return env.item(evidence=[{"doc_hash": env.hashes[doc], "text": text}], **overrides)


@pytest.mark.parametrize(
    "span, expected",
    [
        ((10, 24), ["golden.jsonl:1 item-1 evidence[0]: 14 tokens, minimum 15"]),
        ((10, 25), []),
        ((0, 80), []),
        ((0, 81), ["golden.jsonl:1 item-1 evidence[0]: 81 tokens, maximum 80"]),
    ],
)
def test_t3_length_limits(lint_env, span, expected):
    env = lint_env()
    env.write_golden(env.item(span=span))
    assert env.run().problems == expected


def test_t3_the_limits_come_from_config(lint_env):
    env = lint_env(lint_overrides={"min_passage_tokens": 5, "max_passage_tokens": 20})
    env.write_golden(env.item(span=(10, 24)), env.item(id="item-2", span=(0, 21), question="Which tokens open the file?"))
    assert env.run().problems == ["golden.jsonl:2 item-2 evidence[0]: 21 tokens, maximum 20"]


def test_t4_one_changed_token_names_the_mismatch(lint_env):
    env = lint_env()
    changed = words("a", 10, 25).replace("a17", "zzz")
    env.write_golden(passage_item(env, changed))
    assert env.run().problems == [
        "golden.jsonl:1 item-1 evidence[0]: not contained (coverage 0.93): matched 7 tokens, expected 'zzz', found 'a17'"
    ]


def test_t4_a_missing_first_token_gets_the_not_in_document_hint(lint_env):
    env = lint_env()
    env.write_golden(passage_item(env, "qq0 " + words("a", 11, 25)))
    assert env.run().problems == [
        "golden.jsonl:1 item-1 evidence[0]: not contained (coverage 0.93): first token 'qq0' not in document"
    ]


def test_t4_grams_that_all_exist_but_are_not_contiguous_still_fail(lint_env):
    document = f"{words('u', 0, 12)} zz1 zz2 zz3 zz4 {words('u', 8, 20)}\n"
    env = lint_env(files={"s.txt": document})
    env.write_golden(passage_item(env, words("u", 0, 20), doc="s.txt"))
    assert env.run().problems == [
        "golden.jsonl:1 item-1 evidence[0]: not contained (coverage 1.00): matched 12 tokens, expected 'u12', found 'zz1'"
    ]


def test_t4_the_passage_may_end_where_the_longest_prefix_hits_the_document_end(lint_env):
    document = f"{words('u', 0, 18)}\n"
    env = lint_env(files={"s.txt": document})
    env.write_golden(passage_item(env, words("u", 3, 18) + " extra", doc="s.txt"))
    problems = env.run().problems
    assert len(problems) == 1 and problems[0].endswith("matched 15 tokens, expected 'extra', found end of document")


def test_t4_whitespace_differences_do_not_matter(lint_env):
    env = lint_env()
    wrapped = words("a", 5, 19) + "\n\n   " + "a19 a20"  # crosses the document's own line breaks
    joined_with_spaces = " ".join(wrapped.split())
    env.write_golden(passage_item(env, joined_with_spaces))
    assert env.run().problems == []


def test_t4_code_tokens_are_matched_as_words(lint_env):
    document = "let name = String::from(hello) to build one owned string value then use it twice more now\n"
    env = lint_env(files={"c.txt": document})
    env.write_golden(passage_item(env, "let name = String::from(hello) to build one owned string value then use it twice", doc="c.txt"))
    assert env.run().problems == []


def test_t6_a_passage_that_fails_length_gets_no_containment_line(lint_env):
    env = lint_env()
    env.write_golden(passage_item(env, "qq0 qq1 qq2 qq3 qq4 qq5 qq6 qq7 qq8"))
    assert env.run().problems == ["golden.jsonl:1 item-1 evidence[0]: 9 tokens, minimum 15"]


def test_each_failing_passage_of_an_item_is_reported(lint_env):
    env = lint_env()
    entry = env.item(type="multi_doc")
    entry["evidence"] = [
        {"doc_hash": env.hashes["a.md"], "text": words("a", 10, 22)},
        {"doc_hash": env.hashes["b.txt"], "text": words("b", 10, 25)},
        {"doc_hash": env.hashes["b.txt"], "text": "qq0 " + words("b", 11, 25)},
    ]
    env.write_golden(entry)
    problems = env.run().problems
    assert [p.split(" ", 3)[2] for p in problems] == ["evidence[0]:", "evidence[2]:"]


# --- leakage gate (T5) --------------------------------------------------------------------------

def test_t5_an_answerable_question_sharing_five_tokens_with_its_document_fails(lint_env):
    env = lint_env()
    env.write_golden(env.item(question="Why does a30 a31 a32 a33 a34 matter here?"))
    assert env.run().problems == ["golden.jsonl:1 item-1 leakage: question shares 'a30 a31 a32 a33 a34' with a.md"]


def test_t5_sharing_five_tokens_with_an_uncited_document_passes(lint_env):
    env = lint_env()
    env.write_golden(env.item(question="Why does b30 b31 b32 b33 b34 matter here?"))
    assert env.run().problems == []


def test_t5_an_unanswerable_question_is_checked_against_every_document(lint_env):
    env = lint_env()
    env.write_golden(env.item(type="unanswerable", evidence=[], question="Why does b30 b31 b32 b33 b34 matter here?"))
    assert env.run().problems == ["golden.jsonl:1 item-1 leakage: question shares 'b30 b31 b32 b33 b34' with b.txt"]


def test_t5_a_four_token_run_and_a_short_question_pass(lint_env):
    env = lint_env()
    env.write_golden(
        env.item(question="Why does a30 a31 a32 a33 matter here?"),
        env.item(id="item-2", question="a30 a31 a32 a33"),
    )
    assert env.run().problems == []


def test_t5_one_line_per_cited_document_with_the_first_run_in_question_order(lint_env):
    env = lint_env()
    entry = env.item(
        type="multi_doc",
        question="Compare a40 a41 a42 a43 a44 and a10 a11 a12 a13 a14 with b50 b51 b52 b53 b54 please",
    )
    entry["evidence"].append({"doc_hash": env.hashes["b.txt"], "text": words("b", 10, 25)})
    env.write_golden(entry)
    assert env.run().problems == [
        "golden.jsonl:1 item-1 leakage: question shares 'a40 a41 a42 a43 a44' with a.md",
        "golden.jsonl:1 item-1 leakage: question shares 'b50 b51 b52 b53 b54' with b.txt",
    ]


def test_t5_the_ngram_size_comes_from_config(lint_env):
    env = lint_env(lint_overrides={"leakage_ngram": 4})
    env.write_golden(env.item(question="Why does a30 a31 a32 a33 matter here?"))
    assert env.run().problems == ["golden.jsonl:1 item-1 leakage: question shares 'a30 a31 a32 a33' with a.md"]


def test_t5_leakage_lines_sort_after_passage_lines_of_the_same_item(lint_env):
    env = lint_env()
    env.write_golden(env.item(span=(10, 20), question="Why does a30 a31 a32 a33 a34 matter here?"))
    problems = env.run().problems
    assert "10 tokens, minimum 15" in problems[0] and "leakage" in problems[1]


# --- chunker round-trip inside lint (T6, T7, X10) -----------------------------------------------

import dataclasses  # noqa: E402

from analytics import roundtrip  # noqa: E402
from analytics.roundtrip import ChunkConfig, PlacementError, place_chunks, split_document  # noqa: E402


def boundary_span(env, size, overlap, length=15):
    """A passage of a.md that straddles the first chunk boundary, leaving one token in chunk 0."""
    text = (env.paths.corpus / "a.md").read_text()
    chunks = split_document(text, "a.md", ChunkConfig("x", size, overlap))
    boundary = place_chunks(text, matcher_tokens(text), chunks, overlap)[1].start
    return (boundary - 1, boundary - 1 + length)


def matcher_tokens(text):
    from analytics.matcher import normalize

    return normalize(text)


def test_t7_a_contained_passage_that_loses_coverage_at_a_boundary_is_a_problem(lint_env):
    env = lint_env(chunk=(100, 0), tau=0.99)
    env.write_golden(env.item(span=boundary_span(env, 100, 0)))
    problems = env.run().problems
    assert len(problems) == 1
    assert problems[0].startswith("golden.jsonl:1 item-1 evidence[0]: round-trip ")
    assert "(100/0): coverage 0.93 over chunks 0-1, needs 0.99" in problems[0]


def test_t7_the_same_passage_passes_when_tau_allows_it(lint_env):
    env = lint_env(chunk=(100, 0), tau=0.9)
    env.write_golden(env.item(span=boundary_span(env, 100, 0)))
    assert env.run().problems == []


def test_t7_enough_overlap_requires_full_coverage_and_has_it(lint_env):
    env = lint_env(chunk=(100, 60), tau=0.99)
    env.write_golden(env.item(span=boundary_span(env, 100, 60)))
    assert env.run().problems == []


def test_t7_drafts_are_round_tripped_too(lint_env):
    env = lint_env(chunk=(100, 0), tau=0.99)
    env.write_golden()
    env.write_drafts(env.item(provenance="draft", span=boundary_span(env, 100, 0)))
    problems = env.run(with_drafts=True).problems
    assert len(problems) == 1 and problems[0].startswith("golden.drafts.jsonl:1 item-1 evidence[0]: round-trip ")


def counting_split(monkeypatch):
    calls = []
    real = roundtrip.split_document

    def counted(text, name, config):
        calls.append((name, config.source))
        return real(text, name, config)

    monkeypatch.setattr(roundtrip, "split_document", counted)
    return calls


def test_x10_only_cited_documents_are_split_once_per_config(lint_env, monkeypatch, tmp_path):
    env = lint_env()
    second = tmp_path / "recipe-b.toml"
    second.write_text("[rag]\nchunk_size = 500\nchunk_overlap = 50\n")
    env.config = dataclasses.replace(
        env.config, lint=dataclasses.replace(env.lint_config, recipe_configs=(env.recipe, second))
    )
    env.write_golden(env.item(), env.item(id="item-2", span=(40, 60), question="Which tokens open the second item?"))
    calls = counting_split(monkeypatch)
    assert env.run().problems == []
    assert sorted(calls) == sorted([("a.md", str(env.recipe)), ("a.md", str(second))])


def test_t6_a_passage_that_fails_containment_is_not_round_tripped(lint_env, monkeypatch):
    env = lint_env()
    env.write_golden(passage_item(env, "qq0 " + words("a", 11, 25)))
    calls = counting_split(monkeypatch)
    assert len(env.run().problems) == 1
    assert calls == []


def test_a_placement_failure_is_one_problem_per_document_and_config(lint_env, monkeypatch):
    env = lint_env()
    env.write_golden(env.item(), env.item(id="item-2", span=(40, 60), question="Which tokens open the second item?"))

    def refuse(text, doc_tokens, chunk_texts, overlap=0):
        raise PlacementError(3, "tokens do not match the document near token 40")

    monkeypatch.setattr(roundtrip, "place_chunks", refuse)
    problems = env.run().problems
    assert len(problems) == 1
    assert problems[0].startswith("golden.jsonl:1 item-1 evidence[0]: round-trip ")
    assert "cannot place the chunks of a.md" in problems[0] and "chunk 3" in problems[0]


def test_f1_a_true_copy_is_one_line_not_two(lint_env):
    env = lint_env()
    env.write_golden(env.item(id="dup-1"))
    env.write_drafts(env.item(id="dup-1", provenance="draft"))  # same question too
    assert env.run(with_drafts=True).problems == [
        "golden.drafts.jsonl:1 dup-1 id also in golden.jsonl:1 (move the item, do not copy it)"
    ]
