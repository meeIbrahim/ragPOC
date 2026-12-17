"""`analytics golden show` through cli.main (feature 6: C1, D1-D5, S5, S6, H6-H8, exit codes)."""

import io
import json

from analytics import show
from conftest import numbered_doc, words


def args(env, item_id="item-1", *extra):
    return ["golden", "show", item_id, "--golden", str(env.golden), "--drafts", str(env.drafts),
            "--corpus", str(env.paths.corpus), "--manifest", str(env.manifest_path), *extra]


def test_help_lists_the_flags(run_cli):  # C1
    code, out, _ = run_cli("golden", "show", "--help")

    assert code == 0
    for flag in ("ID", "--golden", "--drafts", "--corpus", "--manifest"):
        assert flag in out


def test_no_id_is_a_usage_error(run_cli):  # C1
    code, _, err = run_cli("golden", "show")

    assert code == 2 and "id" in err.lower()


def test_shows_an_item_on_stdout_and_exits_0(lint_env, run_cli):  # S1, H1
    env = lint_env()
    env.write_golden(env.item(span=(10, 20)))

    code, out, err = run_cli(*args(env))

    assert code == 0 and err == ""
    assert out.splitlines()[0].startswith("item-1  golden.jsonl:1  single_fact  human")
    assert ">>>a10 a11" in out and "a19<<<" in out
    assert "\x1b" not in out  # piped, no colour


def test_missing_drafts_file_is_not_an_error(lint_env, run_cli):  # S5
    env = lint_env()
    env.write_golden(env.item())
    assert not env.drafts.exists()

    code, _, err = run_cli(*args(env))

    assert code == 0 and err == ""


def test_missing_golden_file_exits_2(lint_env, run_cli):  # S6
    env = lint_env()
    env.golden.unlink()

    code, out, err = run_cli(*args(env))

    assert code == 2 and out == "" and "golden file not found" in err


def test_unknown_id_exits_1_with_close_ids(lint_env, run_cli):
    env = lint_env()
    env.write_golden(env.item(id="k8s-001"))

    code, out, err = run_cli(*args(env, "k8s-002"))

    assert code == 1 and out == "" and "k8s-001" in err


def test_not_contained_passage_exits_1_but_prints_everything(lint_env, run_cli):  # H7
    env = lint_env()
    bad = {"doc_hash": env.hashes["a.md"], "text": "nothing like the document at all"}
    env.write_golden(env.item(evidence=[bad]))

    code, out, _ = run_cli(*args(env))

    assert code == 1 and "not contained, run lint" in out and "Q: " in out


def test_unanswerable_without_evidence_exits_0(lint_env, run_cli):  # H8
    env = lint_env()
    env.write_golden(env.item(type="unanswerable", evidence=[]))

    code, out, _ = run_cli(*args(env))

    assert code == 0 and "no evidence (reviewer checks the topic)" in out


def test_schema_failing_line_exits_1_naming_file_and_line(lint_env, run_cli):
    env = lint_env()
    env.write_golden(env.item(id="fine"), env.item(id="bad-one", type="nope"))

    code, out, err = run_cli(*args(env, "bad-one"))

    assert code == 1 and out == "" and "golden.jsonl:2 bad-one fails the schema, run lint" in err


def test_warnings_go_to_stderr_and_do_not_change_the_exit_code(lint_env, run_cli):  # A5
    env = lint_env()
    env.write_golden(env.item(id="same-id"))
    env.write_drafts(env.item(id="same-id", provenance="draft"))

    code, out, err = run_cli(*args(env, "same-id"))

    assert code == 0 and "id in both files, move do not copy" in err
    assert "id in both files" not in out


def test_cited_document_drift_exits_2(lint_env, run_cli):  # D1
    env = lint_env()
    env.write_golden(env.item())
    (env.paths.corpus / "a.md").write_text(numbered_doc("a", 200) + "more\n")

    code, out, err = run_cli(*args(env))

    assert code == 2 and out == ""
    assert "corpus drift, run `analytics corpus verify`" in err


def test_parser_version_difference_exits_2(lint_env, run_cli):  # D2
    env = lint_env()
    env.write_golden(env.item())
    data = json.loads(env.manifest_path.read_text())
    data["parser_version"] = "0.0.0-other"
    env.manifest_path.write_text(json.dumps(data))

    code, _, err = run_cli(*args(env))

    assert code == 2 and "parser version differs" in err and "corpus drift" in err


def test_uncited_document_drift_is_ignored(lint_env, run_cli):  # D3
    env = lint_env()
    env.write_golden(env.item())
    (env.paths.corpus / "b.txt").write_text("changed")

    code, _, _ = run_cli(*args(env))

    assert code == 0


def test_doc_hash_not_in_manifest_exits_2_naming_it(lint_env, run_cli):  # D4
    env = lint_env()
    env.write_golden(env.item(evidence=[{"doc_hash": "e" * 64, "text": words("a", 1, 9)}]))

    code, _, err = run_cli(*args(env))

    assert code == 2 and "e" * 64 in err


def test_missing_manifest_exits_2(lint_env, run_cli):  # D5
    env = lint_env()
    env.write_golden(env.item())
    env.manifest_path.unlink()

    code, _, err = run_cli(*args(env))

    assert code == 2 and "manifest not found" in err


def test_manifest_path_that_is_a_directory_exits_2(lint_env, run_cli, tmp_path):
    env = lint_env()
    env.write_golden(env.item())

    code, _, err = run_cli(*args(env)[:-1], str(tmp_path))

    assert code == 2 and "manifest path is a directory" in err


def test_drafts_are_found_without_the_drafts_flag_when_in_the_default_place(lint_env, run_cli):  # A3
    env = lint_env()
    env.write_golden(env.item(id="g-one"))
    env.write_drafts(env.item(id="d-one", provenance="draft"))
    flags = ["golden", "show", "d-one", "--golden", str(env.golden), "--corpus", str(env.paths.corpus),
             "--manifest", str(env.manifest_path)]

    code, out, _ = run_cli(*flags)

    assert code == 0 and "golden.drafts.jsonl:1" in out


class _Stream(io.StringIO):
    def __init__(self, tty):
        super().__init__()
        self._tty = tty

    def isatty(self):
        return self._tty


def test_colour_only_on_a_tty_without_no_color():  # H6
    assert show.use_color(_Stream(True), {}) is True
    assert show.use_color(_Stream(True), {"NO_COLOR": ""}) is True  # no-color.org: only non-empty counts
    assert show.use_color(_Stream(True), {"NO_COLOR": "1"}) is False
    assert show.use_color(_Stream(False), {}) is False
