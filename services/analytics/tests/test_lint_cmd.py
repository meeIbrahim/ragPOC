import pytest

from analytics import extractor
from analytics.golden import load_golden
from conftest import words


def quiet(err: str) -> list[str]:
    return [line for line in err.splitlines() if not line.startswith("[")]  # drop progress


def two_items(env):
    return [
        env.item(),
        env.item(
            id="item-2", type="unanswerable", evidence=[], provenance="synthetic_reviewed",
            question="Which colour is the unrelated thing?",
        ),
    ]


def test_o1_clean_run_prints_the_summary_and_the_golden_version(lint_env, run_cli):
    env = lint_env()
    env.write_golden(*two_items(env))
    code, out, err = run_cli(*env.args())
    assert code == 0 and quiet(err) == []
    assert out.splitlines() == [
        "type: single_fact 1, unanswerable 1",
        "provenance: human 1, synthetic_reviewed 1",
        "document: a.md 1, (no evidence) 1",
        f"golden_version {load_golden(env.golden).golden_version}",
    ]


def test_o1_drafts_change_neither_the_counts_nor_the_version(lint_env, run_cli):
    env = lint_env()
    env.write_golden(*two_items(env))
    _, before, _ = run_cli(*env.args())
    env.write_drafts(env.item(id="draft-1", provenance="draft", question="A drafted question about layout?"))
    code, out, err = run_cli(*env.args(drafts=True))
    assert code == 0 and quiet(err) == []
    assert out.splitlines() == [*before.splitlines(), "drafts: 1 items, clean"]


def test_o2_problems_go_to_stderr_sorted_and_stdout_stays_empty(lint_env, run_cli):
    env = lint_env()
    env.write_golden(
        env.item(id="late-1", type="unanswerable"),
        env.item(id="late-2", span=(10, 20), question="Which tokens come first here?"),
    )
    env.write_drafts(env.item(id="draft-1", provenance="draft", span=(10, 20), question="Which tokens come last there?"))
    code, out, err = run_cli(*env.args(drafts=True))
    assert code == 1 and out == ""
    lines = quiet(err)
    assert lines == [
        "golden.jsonl:1 late-1 type unanswerable must have no evidence",
        "golden.jsonl:2 late-2 evidence[0]: 10 tokens, minimum 15",
        "golden.drafts.jsonl:1 draft-1 evidence[0]: 10 tokens, minimum 15",
        "3 problems in 3 items",
    ]


def test_o2_a_single_problem_uses_the_singular(lint_env, run_cli):
    env = lint_env()
    env.write_golden(env.item(type="unanswerable"))
    assert quiet(run_cli(*env.args())[2])[-1] == "1 problem in 1 item"


def test_o3_an_empty_golden_file_exits_0_with_a_warning(lint_env, run_cli):
    env = lint_env()
    code, out, err = run_cli(*env.args())
    assert code == 0
    assert "warning: golden.jsonl has 0 items" in quiet(err)
    assert f"golden_version {load_golden(env.golden).golden_version}" in out.splitlines()


def test_o3_blank_lines_change_neither_the_result_nor_the_version(lint_env, run_cli):
    env = lint_env()
    env.write_golden(env.item())
    _, plain, _ = run_cli(*env.args())
    env.golden.write_text("\n\n" + env.golden.read_text() + "\n   \n")
    code, spaced, _ = run_cli(*env.args())
    assert code == 0 and spaced == plain


def test_o4_a_changed_corpus_byte_stops_before_any_item_is_checked(lint_env, run_cli):
    env = lint_env()
    env.write_golden(env.item(type="unanswerable"))
    with open(env.paths.corpus / "a.md", "a") as handle:
        handle.write("changed\n")
    code, out, err = run_cli(*env.args())
    assert code == 1 and out == ""
    lines = quiet(err)
    assert any(line.startswith("a.md: bytes changed") for line in lines)
    assert not any("golden.jsonl" in line for line in lines)


def test_o4_readme_drift_is_only_a_warning(lint_env, run_cli):
    env = lint_env()
    env.write_golden(env.item())
    readme = env.paths.corpus / "README.md"
    readme.write_text(readme.read_text().replace("Title of a.md", "A new title"))
    code, _, err = run_cli(*env.args())
    assert code == 0
    assert any(line.startswith("warning: README differs from manifest for a.md") for line in quiet(err))


def assert_setup_error(result, fragment):
    code, out, err = result
    lines = quiet(err)
    assert code == 2 and out == ""
    assert len(lines) == 1 and fragment in lines[0], lines


def test_o5_golden_file_missing(lint_env, run_cli):
    env = lint_env()
    env.golden.unlink()
    assert_setup_error(run_cli(*env.args()), "golden file not found")


def test_o5_drafts_given_but_missing(lint_env, run_cli):
    env = lint_env()
    assert_setup_error(run_cli(*env.args(drafts=True)), "golden file not found")


def test_o5_golden_file_with_a_bom(lint_env, run_cli):
    env = lint_env()
    env.golden.write_bytes(b"\xef\xbb\xbf")
    assert_setup_error(run_cli(*env.args()), "BOM")


def test_o5_bad_lint_config(lint_env, run_cli):
    env = lint_env()
    args = env.args()
    env.toml.write_text(env.toml.read_text().replace("leakage_ngram = 5", "leakage_ngram = 0"))
    assert_setup_error(run_cli(*args), "leakage_ngram")


@pytest.mark.parametrize("body, fragment", [("[other]\nx = 1\n", "missing [rag] table"), ("[rag]\nchunk_size = 10\nchunk_overlap = 10\n", "chunk_overlap")])
def test_o5_bad_recipe_config(lint_env, run_cli, body, fragment):
    env = lint_env()
    args = env.args()
    env.recipe.write_text(body)
    assert_setup_error(run_cli(*args), fragment)


def test_o5_manifest_missing(lint_env, run_cli):
    env = lint_env()
    env.manifest_path.unlink()
    assert_setup_error(run_cli(*env.args()), "manifest")


def test_o5_golden_group_not_installed(lint_env, run_cli, monkeypatch):
    env = lint_env()
    args = env.args()
    monkeypatch.setattr(extractor.importlib.util, "find_spec", lambda name: None)
    assert_setup_error(run_cli(*args), "uv sync --group golden")


def test_o6_each_document_is_extracted_once_per_run(lint_env, run_cli, monkeypatch):
    env = lint_env()
    env.write_golden(env.item(), env.item(id="item-2", span=(40, 60), question="Which tokens open the second item?"))
    env.write_drafts(
        env.item(id="draft-1", doc="b.txt", provenance="draft", question="A drafted question about layout?"),
        env.item(id="draft-2", doc="b.txt", span=(40, 60), provenance="draft", question="A drafted question about order?"),
    )
    args = env.args(drafts=True)
    real = extractor.extract
    calls = []
    monkeypatch.setattr(extractor, "extract", lambda name, data: calls.append(name) or real(name, data))
    code, _, err = run_cli(*args)
    assert code == 0, err
    assert sorted(calls) == ["a.md", "b.txt"]


def test_o7_default_paths_work_from_the_repo_root_and_a_subfolder(lint_env, run_cli, monkeypatch):
    env = lint_env()
    env.write_golden(env.item())
    env.write_drafts(env.item(id="draft-1", provenance="draft", question="A drafted question about layout?"))
    env.write_config()
    repo = env.root.parent
    (repo / "sub").mkdir()
    for folder in (repo, repo / "sub"):
        monkeypatch.chdir(folder)
        code, out, err = run_cli("golden", "lint", "--drafts", "--config", str(env.toml))
        assert code == 0, err
        assert out.splitlines()[-1] == "drafts: 1 items, clean"


def test_o7_without_the_flag_the_drafts_file_is_not_read(lint_env, run_cli, monkeypatch):
    env = lint_env()
    env.write_golden(env.item())
    env.write_drafts("{ not json")
    env.write_config()
    monkeypatch.chdir(env.root.parent)
    code, out, _ = run_cli("golden", "lint", "--config", str(env.toml))
    assert code == 0 and "drafts" not in out
