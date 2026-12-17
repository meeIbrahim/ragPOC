import hashlib
from pathlib import Path

import pytest

from analytics import corpus
from analytics.manifest import Document
from analytics.readme_table import NOT_FOUND
from conftest import TINY_PDF_TEXT, default_row, readme_for

PARSER = "pypdf==1;lts==2"


def build(corpus_dir: Path):
    seen: list[tuple[int, int, str]] = []
    manifest, problems = corpus.build_manifest(corpus_dir, PARSER, progress=lambda i, n, name: seen.append((i, n, name)))
    return manifest, problems, seen


def test_builds_every_field_from_bytes_text_and_readme(make_corpus, tiny_pdf):  # C1 (unit)
    corpus_dir = make_corpus({"b.md": "# B\nbody\n", "a.pdf": tiny_pdf})

    manifest, problems, seen = build(corpus_dir)

    assert problems == []
    assert manifest.parser_version == PARSER
    assert manifest.documents == (
        Document(
            path="a.pdf",
            doc_hash=hashlib.sha256(tiny_pdf).hexdigest(),
            source_url="https://example.org/a.pdf",
            license="MIT",
            title="Title of a.pdf",
            text_sha256=hashlib.sha256(TINY_PDF_TEXT.encode()).hexdigest(),
        ),
        Document(
            path="b.md",
            doc_hash=hashlib.sha256(b"# B\nbody\n").hexdigest(),
            source_url="https://example.org/b.md",
            license="MIT",
            title="Title of b.md",
            text_sha256=hashlib.sha256(b"# B\nbody\n").hexdigest(),
        ),
    )
    assert seen == [(1, 2, "a.pdf"), (2, 2, "b.md")]


def test_corpus_files_follows_the_run_eval_rule(make_corpus):  # E10
    corpus_dir = make_corpus({"a.md": "a", ".DS_Store": "x", "drafts/b.md": "b"})

    assert [p.name for p in corpus.corpus_files(corpus_dir)] == ["a.md"]


def test_dotfiles_and_subdirectories_are_ignored(make_corpus):  # E10
    corpus_dir = make_corpus({"a.md": "a text", ".DS_Store": "x", "drafts/b.md": "b"})

    manifest, problems, _ = build(corpus_dir)

    assert problems == []
    assert [d.path for d in manifest.documents] == ["a.md"]


def test_readme_and_corpus_must_match_both_ways(make_corpus):  # E2
    corpus_dir = make_corpus(
        {"a.md": "a text", "k8s.md": "renamed"},
        rows=[default_row("a.md"), default_row("kubernetes-pods.md")],
    )

    manifest, problems, _ = build(corpus_dir)

    assert manifest is None
    assert problems == [
        "k8s.md: no row in the README table",
        "README line 6: kubernetes-pods.md is not in the corpus",
    ]


def test_readme_not_found_is_reported_once_without_per_file_noise(make_corpus):  # E4 (build level)
    corpus_dir = make_corpus({"a.md": "a", "b.md": "b"}, readme=False)

    manifest, problems, _ = build(corpus_dir)

    assert manifest is None
    assert problems == [NOT_FOUND]


def test_every_unextractable_file_is_listed_with_its_reason(make_corpus):  # E5
    corpus_dir = make_corpus({"a.md": "fine", "notes.docx": "x", "bad.pdf": b"%PDF-garbage", "blank.txt": "  \n"})

    manifest, problems, _ = build(corpus_dir)

    assert manifest is None
    assert [p.split(" (")[0] for p in problems] == [
        "bad.pdf: CORRUPT_FILE",
        "blank.txt: EMPTY_TEXT",
        "notes.docx: UNSUPPORTED_TYPE",
    ]


def test_byte_identical_files_are_a_problem(make_corpus):  # R4
    corpus_dir = make_corpus({"a.md": "same text", "b.md": "same text"})

    manifest, problems, _ = build(corpus_dir)

    assert manifest is None
    assert problems == ["b.md: same bytes as a.md"]


def test_unencodable_text_is_corrupt_file(make_corpus, monkeypatch):  # R6 (build level)
    from analytics import extractor

    monkeypatch.setattr(extractor, "extract", lambda name, data: "bad \ud800")
    corpus_dir = make_corpus({"a.md": "a"})

    manifest, problems, _ = build(corpus_dir)

    assert manifest is None
    assert problems == ["a.md: CORRUPT_FILE (extracted text is not encodable as UTF-8)"]


def test_unreadable_file_is_a_problem_line(make_corpus, monkeypatch):
    corpus_dir = make_corpus({"a.md": "a", "b.md": "b"})
    real_read = Path.read_bytes

    def read(self):
        if self.name == "b.md":
            raise PermissionError(13, "Permission denied")
        return real_read(self)

    monkeypatch.setattr(Path, "read_bytes", read)
    manifest, problems, _ = build(corpus_dir)

    assert manifest is None
    assert problems == ["b.md: cannot read (Permission denied)"]


def test_readme_rows_must_be_complete(make_corpus):  # E3 (build level)
    corpus_dir = make_corpus(
        {"a.md": "a"}, readme=readme_for([("a.md", "", "https://x", "MIT")])
    )

    manifest, problems, _ = build(corpus_dir)

    assert manifest is None
    assert problems == ["README line 5 (a.md): empty Title", "a.md: no row in the README table"]
