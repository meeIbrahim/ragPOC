import pytest

from golden_helpers import item as base_item, without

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
