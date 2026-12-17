import importlib.util
import io
import subprocess
import sys

import pytest

from analytics import cli, corpus, extractor
from analytics.manifest import write_atomic
from conftest import TINY_PDF_TEXT

MD = "# A\nalpha text\n"


@pytest.fixture
def corpus_dir(make_corpus, tiny_pdf):
    corpus_dir = make_corpus({"a.md": MD, "bom.txt": b"\xef\xbb\xbfbom text", "c.pdf": tiny_pdf})
    manifest, problems = corpus.build_manifest(corpus_dir, extractor.reference_parser_version(), lambda *a: None)
    assert problems == []
    write_atomic(corpus_dir.parent / "corpus-manifest.json", manifest)
    return corpus_dir


@pytest.fixture
def text_cmd(corpus_dir, capsysbinary):
    def run(path: str):
        try:
            code = cli.main(["corpus", "text", path, "--corpus", str(corpus_dir)])
        except SystemExit as exit_:
            code = exit_.code
        captured = capsysbinary.readouterr()
        return code, captured.out, captured.err.decode()

    return run


@pytest.mark.parametrize(
    "name, expected",
    [("a.md", MD.encode()), ("bom.txt", b"bom text"), ("c.pdf", TINY_PDF_TEXT.encode())],
)
def test_prints_the_extracted_text_exactly(text_cmd, name, expected):  # C4
    code, out, _ = text_cmd(name)

    assert code == 0
    assert out == expected


def test_accepts_a_path_inside_the_corpus(text_cmd, corpus_dir, monkeypatch):  # C5
    monkeypatch.chdir(corpus_dir.parent.parent)

    assert text_cmd("evals/corpus/a.md")[1] == MD.encode()
    assert text_cmd(str(corpus_dir / "a.md"))[1] == MD.encode()


@pytest.mark.parametrize("path", ["unknown.md", "drafts/b.md"])
def test_path_not_in_the_manifest_exits_1(text_cmd, corpus_dir, path):  # T1
    (corpus_dir / "drafts").mkdir()
    (corpus_dir / "drafts" / "b.md").write_text("b")

    code, out, err = text_cmd(path if "/" not in path else str(corpus_dir / path))

    assert code == 1
    assert out == b""
    assert "not in the manifest" in err


def test_path_outside_the_corpus_exits_1(text_cmd, corpus_dir):  # T1
    outside = corpus_dir.parent / "a.md"
    outside.write_text(MD)

    code, out, err = text_cmd(str(corpus_dir / ".." / "a.md"))

    assert code == 1
    assert out == b""
    assert "not in the manifest" in err


def test_symlink_resolving_outside_the_corpus_exits_1(text_cmd, corpus_dir, tmp_path):  # R10
    # The link's target is named like a manifest entry, so only the resolved-parent check
    # (not the manifest lookup) can reject it.
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a.md").write_text(MD)
    (corpus_dir / "link.md").symlink_to(outside / "a.md")

    code, out, err = text_cmd(str(corpus_dir / "link.md"))

    assert code == 1
    assert out == b""
    assert "not in the manifest" in err


def test_unsupported_extension_exits_2(text_cmd):  # T2
    code, out, err = text_cmd("notes.docx")

    assert code == 2
    assert out == b""
    assert "unsupported extension" in err


def test_changed_bytes_print_nothing(text_cmd, corpus_dir):  # T3
    (corpus_dir / "a.md").write_text("# A\nedited\n")

    code, out, err = text_cmd("a.md")

    assert code == 1
    assert out == b""
    assert "a.md: bytes changed" in err


def test_parser_version_change_prints_nothing(text_cmd, monkeypatch):  # T4
    monkeypatch.setattr(extractor, "reference_parser_version", lambda: "pypdf==0;langchain-text-splitters==0")

    code, out, err = text_cmd("a.md")

    assert code == 1
    assert out == b""
    assert "parser version differs" in err


def test_missing_manifest_exits_2(text_cmd, corpus_dir):
    (corpus_dir.parent / "corpus-manifest.json").unlink()

    code, out, _ = text_cmd("a.md")

    assert code == 2
    assert out == b""


def test_without_the_golden_group_exits_2(text_cmd, monkeypatch):  # E11
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)

    code, _, err = text_cmd("a.md")

    assert code == 2
    assert "uv sync --group golden" in err


def test_unencodable_text_exits_1_without_traceback(text_cmd, monkeypatch):  # R6
    monkeypatch.setattr(extractor, "extract", lambda name, data: "bad \ud800")

    code, out, err = text_cmd("a.md")

    assert code == 1
    assert out == b""
    assert "CORRUPT_FILE" in err and "Traceback" not in err


def test_reads_and_extracts_once(text_cmd, monkeypatch):  # R9
    calls = []
    real = extractor.extract

    def counting(name, data):
        calls.append(name)
        return real(name, data)

    monkeypatch.setattr(extractor, "extract", counting)

    assert text_cmd("a.md")[0] == 0
    assert calls == ["a.md"]


def test_closed_pipe_ends_quietly(corpus_dir, monkeypatch):  # R8
    class ClosedPipe(io.RawIOBase):
        def write(self, data):
            raise BrokenPipeError(32, "Broken pipe")

    class FakeStdout:
        buffer = ClosedPipe()

        def fileno(self):
            raise io.UnsupportedOperation("no fileno")

    monkeypatch.setattr(sys, "stdout", FakeStdout())

    assert cli.main(["corpus", "text", "a.md", "--corpus", str(corpus_dir)]) == 0


@pytest.mark.parametrize(
    "text, read_first",
    [
        ("word " * 100_000, True),  # write() itself fails: far more than a pipe buffer
        ("small text", False),  # write() is buffered; flush() fails and the data stays buffered
    ],
)
def test_closed_pipe_in_a_real_process_ends_quietly(make_corpus, text, read_first):  # R8 (real pipe)
    corpus_dir = make_corpus({"doc.md": text})
    manifest, problems = corpus.build_manifest(corpus_dir, extractor.reference_parser_version(), lambda *a: None)
    assert problems == []
    write_atomic(corpus_dir.parent / "corpus-manifest.json", manifest)

    process = subprocess.Popen(
        [sys.executable, "-m", "analytics", "corpus", "text", "doc.md", "--corpus", str(corpus_dir)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if read_first:
        assert process.stdout.read(1) == b"w"
    # Closing the read end before the child writes: the child starts Python and rag first.
    process.stdout.close()
    err = process.stderr.read()
    process.stderr.close()

    assert process.wait(timeout=30) == 0
    assert err == b""
