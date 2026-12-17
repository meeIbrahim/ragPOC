import importlib.util
import json
from importlib import metadata

import pytest

from analytics import extractor
from analytics.manifest import corpus_hash, load_manifest, render
from conftest import default_row, readme_for


@pytest.fixture
def corpus_dir(make_corpus):
    return make_corpus({"a.md": "# A\nalpha text\n", "b.txt": "beta text\n"})


def manifest_path(corpus_dir):
    return corpus_dir.parent / "corpus-manifest.json"


@pytest.fixture
def manifest_cmd(run_cli, corpus_dir):
    def run(*extra: str):
        return run_cli("corpus", "manifest", "--corpus", str(corpus_dir), "--manifest", str(manifest_path(corpus_dir)), *extra)

    return run


# --- C1, C2, X1 ---------------------------------------------------------------------------------


def test_writes_the_manifest_and_prints_corpus_hash(manifest_cmd, corpus_dir):  # C1, X1
    from rag.core.fingerprint import parser_version

    code, out, err = manifest_cmd()

    path = manifest_path(corpus_dir)
    manifest = load_manifest(path)
    assert code == 0
    assert path.read_text() == render(manifest)
    assert manifest.parser_version == parser_version()
    assert [d.path for d in manifest.documents] == ["a.md", "b.txt"]
    assert out.splitlines() == [f"wrote {path} (2 documents)", f"corpus_hash: {corpus_hash(manifest)}"]
    assert err.splitlines() == ["[1/2] a.md", "[2/2] b.txt"]


def test_second_run_leaves_the_file_untouched(manifest_cmd, corpus_dir):  # C2
    manifest_cmd()
    before = manifest_path(corpus_dir).stat()
    data = manifest_path(corpus_dir).read_bytes()

    code, out, _ = manifest_cmd()

    after = manifest_path(corpus_dir).stat()
    assert code == 0
    assert out.splitlines()[0] == "manifest unchanged"
    assert out.splitlines()[1].startswith("corpus_hash: ")
    assert manifest_path(corpus_dir).read_bytes() == data
    assert (after.st_mtime_ns, after.st_ino) == (before.st_mtime_ns, before.st_ino)


def test_hand_reordered_documents_are_the_same_content(manifest_cmd, corpus_dir):  # R12
    manifest_cmd()
    path = manifest_path(corpus_dir)
    raw = json.loads(path.read_text())
    raw["documents"].reverse()
    path.write_text(json.dumps(raw, indent=4))
    data = path.read_bytes()

    code, out, _ = manifest_cmd()

    assert code == 0
    assert out.splitlines()[0] == "manifest unchanged"
    assert path.read_bytes() == data


# --- E1, E3, E4, R1: input problems write nothing -----------------------------------------------


def test_corpus_with_only_a_readme_exits_2(make_corpus, run_cli):  # E1
    corpus_dir = make_corpus({})

    code, _, err = run_cli("corpus", "manifest", "--corpus", str(corpus_dir))

    assert code == 2
    assert "no documents" in err
    assert not manifest_path(corpus_dir).exists()


def test_readme_problems_exit_1_and_write_nothing(make_corpus, run_cli):  # E3 (CLI)
    corpus_dir = make_corpus({"a.md": "alpha"}, rows=[("a.md", "A", "ftp://x", "MIT")])

    code, out, err = run_cli("corpus", "manifest", "--corpus", str(corpus_dir))

    assert code == 1
    assert "Source URL must start with http:// or https://" in err
    assert out == ""
    assert not manifest_path(corpus_dir).exists()


def test_missing_readme_exits_1_and_writes_nothing(make_corpus, run_cli):  # E4 (CLI)
    corpus_dir = make_corpus({"a.md": "alpha"}, readme=False)

    code, _, err = run_cli("corpus", "manifest", "--corpus", str(corpus_dir))

    assert code == 1
    assert "README table not found" in err
    assert not manifest_path(corpus_dir).exists()


@pytest.mark.parametrize(
    "bad_files, expected",
    [
        ({"c.md": "no row"}, "c.md: no row in the README table"),  # E2
        ({"notes.docx": "x"}, "notes.docx: UNSUPPORTED_TYPE"),  # E5
    ],
)
def test_input_problems_leave_an_existing_manifest_byte_identical(manifest_cmd, corpus_dir, bad_files, expected):  # R1
    manifest_cmd()
    data = manifest_path(corpus_dir).read_bytes()
    for name, content in bad_files.items():
        (corpus_dir / name).write_text(content)
    if "notes.docx" in bad_files:
        readme = corpus_dir / "README.md"
        readme.write_text(readme_for([default_row("a.md"), default_row("b.txt"), default_row("notes.docx")]))

    code, _, err = manifest_cmd("--update")

    assert code == 1
    assert expected in err
    assert manifest_path(corpus_dir).read_bytes() == data


# --- E6 to E9: an existing manifest -------------------------------------------------------------


def test_changed_file_without_update_prints_the_diff_and_exits_1(manifest_cmd, corpus_dir):  # E6
    manifest_cmd()
    data = manifest_path(corpus_dir).read_bytes()
    old_hash = corpus_hash(load_manifest(manifest_path(corpus_dir)))
    (corpus_dir / "a.md").write_text("# A\nalpha text, edited\n")

    code, out, err = manifest_cmd()

    lines = err.splitlines()
    assert code == 1
    assert out == ""
    assert "changed a.md: doc_hash, text_sha256" in lines
    assert any(line.startswith(f"corpus_hash: {old_hash} -> ") for line in lines)
    assert lines[-1] == (
        "manifest differs, rerun with --update (changes corpus_hash and invalidates golden versions tied to the old one)"
    )
    assert manifest_path(corpus_dir).read_bytes() == data


def test_readme_only_change_shows_the_field_and_changes_corpus_hash(manifest_cmd, corpus_dir):  # E6b
    manifest_cmd()
    data = manifest_path(corpus_dir).read_bytes()
    (corpus_dir / "README.md").write_text(readme_for([("a.md", "New title", "https://example.org/a.md", "MIT"), default_row("b.txt")]))

    code, _, err = manifest_cmd()

    assert code == 1
    assert "changed a.md: title" in err.splitlines()
    assert any(line.startswith("corpus_hash: ") and " -> " in line for line in err.splitlines())
    assert manifest_path(corpus_dir).read_bytes() == data


def test_update_writes_the_new_manifest(manifest_cmd, corpus_dir):  # E7
    manifest_cmd()
    (corpus_dir / "a.md").write_text("# A\nalpha text, edited\n")

    code, out, _ = manifest_cmd("--update")

    manifest = load_manifest(manifest_path(corpus_dir))
    assert code == 0
    assert "changed a.md: doc_hash, text_sha256" in out.splitlines()
    assert out.splitlines()[-1] == f"corpus_hash: {corpus_hash(manifest)}"
    assert manifest_path(corpus_dir).read_text() == render(manifest)


def test_added_removed_and_parser_version_lines(manifest_cmd, corpus_dir, monkeypatch):  # E8
    manifest_cmd()
    (corpus_dir / "b.txt").unlink()
    (corpus_dir / "c.md").write_text("gamma text")
    (corpus_dir / "README.md").write_text(readme_for([default_row("a.md"), default_row("c.md")]))
    old_version = load_manifest(manifest_path(corpus_dir)).parser_version
    monkeypatch.setattr(extractor, "reference_parser_version", lambda: "pypdf==0;langchain-text-splitters==0")

    code, _, err = manifest_cmd()

    lines = [line for line in err.splitlines() if not line.startswith("[")]  # drop progress
    assert code == 1
    assert lines[:3] == [
        "removed b.txt",
        "added c.md",
        f"parser_version: {old_version} -> pypdf==0;langchain-text-splitters==0",
    ]


def test_malformed_existing_manifest_exits_2_without_update(manifest_cmd, corpus_dir):  # E9
    manifest_path(corpus_dir).write_text('{"parser_version": "p"}')

    code, _, err = manifest_cmd()

    assert code == 2
    assert "missing field 'documents'" in err
    assert manifest_path(corpus_dir).read_text() == '{"parser_version": "p"}'


def test_malformed_existing_manifest_is_replaced_with_update(manifest_cmd, corpus_dir):  # E9
    manifest_path(corpus_dir).write_text("{not json")

    code, out, _ = manifest_cmd("--update")

    manifest = load_manifest(manifest_path(corpus_dir))
    assert code == 0
    assert out.splitlines() == ["replaced malformed manifest", f"corpus_hash: {corpus_hash(manifest)}"]


# --- E11, R2, R5, R6, R7: setup errors and precedence -------------------------------------------


def test_without_the_golden_group_exits_2(manifest_cmd, monkeypatch):  # E11
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)

    code, _, err = manifest_cmd()

    assert code == 2
    assert "uv sync --group golden" in err


def test_malformed_manifest_wins_over_input_problems(manifest_cmd, corpus_dir):  # R2
    manifest_path(corpus_dir).write_text("{not json")
    (corpus_dir / "unlisted.md").write_text("no README row")

    code, _, err = manifest_cmd()

    assert code == 2
    assert "no row in the README table" not in err
    assert "[1/" not in err  # nothing was extracted


@pytest.mark.parametrize("content", [None, b"\xff\xfe{}"])
def test_unreadable_manifest_exits_2_without_traceback(run_cli, corpus_dir, content):  # R5
    target = corpus_dir.parent / "m"
    if content is None:
        target.mkdir()
    else:
        target.write_bytes(content)

    code, _, err = run_cli("corpus", "manifest", "--corpus", str(corpus_dir), "--manifest", str(target))

    assert code == 2
    assert "Traceback" not in err


def test_unencodable_text_is_reported_as_corrupt_file(manifest_cmd, corpus_dir, monkeypatch):  # R6
    monkeypatch.setattr(extractor, "extract", lambda name, data: "bad \ud800")

    code, _, err = manifest_cmd()

    assert code == 1
    assert "a.md: CORRUPT_FILE" in err
    assert not manifest_path(corpus_dir).exists()


def test_missing_parser_package_exits_2(manifest_cmd, monkeypatch):  # R7
    import rag.core.fingerprint

    def missing():
        raise metadata.PackageNotFoundError("pypdf")

    monkeypatch.setattr(rag.core.fingerprint, "parser_version", missing)

    code, _, err = manifest_cmd()

    assert code == 2
    assert "parser package not installed" in err
