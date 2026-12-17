import importlib.util

import pytest

from analytics import corpus, extractor
from analytics.manifest import corpus_hash, load_manifest
from analytics.paths import CorpusPaths
from conftest import default_row, readme_for

NOT_DETERMINISTIC = "extraction not deterministic"


@pytest.fixture
def corpus_dir(make_corpus, run_cli):
    corpus_dir = make_corpus({"a.md": "# A\nalpha text\n", "b.txt": "beta text\n"})
    code, _, _ = run_cli("corpus", "manifest", "--corpus", str(corpus_dir))
    assert code == 0
    return corpus_dir


@pytest.fixture
def verify(run_cli, corpus_dir):
    def run():
        code, out, err = run_cli("corpus", "verify", "--corpus", str(corpus_dir))
        return code, out, [line for line in err.splitlines() if not line.startswith("[")]  # drop progress

    return run


def manifest_file(corpus_dir):
    return corpus_dir.parent / "corpus-manifest.json"


def patch_extract(monkeypatch, suffix: str) -> None:
    real = extractor.extract
    monkeypatch.setattr(extractor, "extract", lambda name, data: real(name, data) + suffix)


def test_fresh_manifest_verifies(verify, corpus_dir):  # C3
    code, out, err = verify()

    assert code == 0
    assert err == []
    assert out.splitlines() == [
        "corpus ok (2 documents)",
        f"corpus_hash: {corpus_hash(load_manifest(manifest_file(corpus_dir)))}",
    ]


def test_verify_corpus_returns_texts_for_reuse(corpus_dir):  # spec req 7 (reuse by lint)
    paths = CorpusPaths(corpus=corpus_dir, manifest=manifest_file(corpus_dir))

    result = corpus.verify_corpus(paths, extractor.reference_parser_version(), progress=lambda *a: None)

    assert result.problems == [] and result.warnings == []
    assert result.texts_by_path == {"a.md": "# A\nalpha text\n", "b.txt": "beta text\n"}


@pytest.mark.parametrize("content", [None, "{not json"])
def test_missing_or_malformed_manifest_exits_2(verify, corpus_dir, content):  # V1
    if content is None:
        manifest_file(corpus_dir).unlink()
    else:
        manifest_file(corpus_dir).write_text(content)

    code, _, err = verify()

    assert code == 2
    assert err


def test_changed_bytes_name_both_hashes_and_not_determinism(verify, corpus_dir):  # V2
    expected = load_manifest(manifest_file(corpus_dir)).by_path()["a.md"].doc_hash
    (corpus_dir / "a.md").write_text("# A\nedited\n")
    actual = corpus.doc_hash(b"# A\nedited\n")

    code, _, err = verify()

    assert code == 1
    assert err == [f"a.md: bytes changed (expected doc_hash {expected}, actual {actual})"]


def test_deleted_file_is_a_problem(verify, corpus_dir):  # V3
    (corpus_dir / "b.txt").unlink()

    code, _, err = verify()

    assert code == 1
    assert err == ["b.txt: in the manifest but missing from the corpus"]


def test_new_corpus_file_is_a_problem(verify, corpus_dir):  # V4
    (corpus_dir / "c.md").write_text("gamma")

    code, _, err = verify()

    assert code == 1
    assert err == ["c.md: not in manifest, run_eval would ingest it"]


def test_parser_version_change_shows_both_strings(verify, corpus_dir, monkeypatch):  # V5
    recorded = load_manifest(manifest_file(corpus_dir)).parser_version
    monkeypatch.setattr(extractor, "reference_parser_version", lambda: "pypdf==0;langchain-text-splitters==0")

    code, _, err = verify()

    assert code == 1
    assert err == [f"parser version differs: manifest {recorded}, installed pypdf==0;langchain-text-splitters==0"]


def test_parser_version_change_explains_changed_text(verify, corpus_dir, monkeypatch):  # V5b
    monkeypatch.setattr(extractor, "reference_parser_version", lambda: "pypdf==0;langchain-text-splitters==0")
    patch_extract(monkeypatch, "x")

    code, _, err = verify()

    assert code == 1
    assert len(err) == 1 and err[0].startswith("parser version differs:")
    assert not any(NOT_DETERMINISTIC in line for line in err)


def test_same_bytes_and_parser_but_different_text_is_not_deterministic(verify, monkeypatch):  # V6
    patch_extract(monkeypatch, "x")

    code, _, err = verify()

    assert code == 1
    assert err == [
        f"a.md: {NOT_DETERMINISTIC} (same bytes and parser version, different text_sha256)",
        f"b.txt: {NOT_DETERMINISTIC} (same bytes and parser version, different text_sha256)",
    ]


def test_readme_drift_is_only_a_warning(verify, corpus_dir):  # V7
    (corpus_dir / "README.md").write_text(
        readme_for([("a.md", "New title", "https://example.org/new", "MIT"), default_row("b.txt")])
    )

    code, out, err = verify()

    assert code == 0
    assert out.splitlines()[0] == "corpus ok (2 documents)"
    assert err == [
        "warning: README differs from manifest for a.md: source_url, title (manifest wins; --update changes corpus_hash)"
    ]


def test_missing_readme_is_only_a_warning(verify, corpus_dir):  # V7
    (corpus_dir / "README.md").unlink()

    code, _, err = verify()

    assert code == 0
    assert err == ["warning: README not checked: README table not found, expected `File | Title | Source URL | Licence`"]


def test_every_problem_is_listed(verify, corpus_dir):  # V8
    (corpus_dir / "a.md").write_text("edited")
    (corpus_dir / "b.txt").unlink()
    (corpus_dir / "c.md").write_text("gamma")

    code, _, err = verify()

    assert code == 1
    assert [line.split(" (")[0].split(":")[0] for line in err] == ["c.md", "a.md", "b.txt"]


def test_without_the_golden_group_exits_2(verify, monkeypatch):  # E11
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)

    code, _, err = verify()

    assert code == 2
    assert any("uv sync --group golden" in line for line in err)


def test_missing_manifest_wins_over_corpus_drift(verify, corpus_dir):  # R2 (verify)
    manifest_file(corpus_dir).unlink()
    (corpus_dir / "a.md").write_text("edited")

    code, _, err = verify()

    assert code == 2
    assert not any("bytes changed" in line for line in err)
