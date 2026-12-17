import io

import pytest

TINY_PDF_TEXT = "Hello tiny corpus"


def make_text_pdf(text: str) -> bytes:
    """A one-page PDF with real extractable text, built in memory so tests never read evals/corpus.
    pypdf 6 exposes no public add_object, hence _add_object (test-only)."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=200)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
    )
    content = DecodedStreamObject()
    content.set_data(f"BT /F1 12 Tf 20 150 Td ({text}) Tj ET".encode("ascii"))
    page[NameObject("/Contents")] = writer._add_object(content)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


@pytest.fixture(scope="session")
def tiny_pdf() -> bytes:
    data = make_text_pdf(TINY_PDF_TEXT)
    from rag.adapters.parsers import parser_for

    # Guard the fixture itself: a blank page would silently turn every PDF test into EMPTY_TEXT.
    assert parser_for("x.pdf").parse(data).strip(), "tiny_pdf has no extractable text"
    return data


def readme_for(rows: list[tuple[str, str, str, str]]) -> str:
    lines = ["# Corpus", "", "| File | Title | Source URL | Licence |", "|---|---|---|---|"]
    lines += [f"| `{file}` | {title} | {url} | {licence} |" for file, title, url, licence in rows]
    return "\n".join(lines) + "\n"


def default_row(name: str) -> tuple[str, str, str, str]:
    return (name, f"Title of {name}", f"https://example.org/{name}", "MIT")


@pytest.fixture
def make_corpus(tmp_path):
    """make_corpus({"a.md": "text", ...}, rows=None, readme=None) -> corpus dir under tmp/repo/evals.

    rows=None gives every top-level file a default README row; readme=str writes that README
    verbatim; readme=False writes none."""

    def make(files: dict[str, str | bytes], rows=None, readme=None):
        corpus = tmp_path / "repo" / "evals" / "corpus"
        corpus.mkdir(parents=True, exist_ok=True)
        for name, content in files.items():
            path = corpus / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content.encode() if isinstance(content, str) else content)
        if readme is None:
            names = [n for n in files if "/" not in n and not n.startswith(".")]
            readme = readme_for(rows if rows is not None else [default_row(n) for n in names])
        if readme is not False:
            (corpus / "README.md").write_text(readme)
        return corpus

    return make


@pytest.fixture
def run_cli(capsys):
    """Run analytics.cli.main and return (exit code, stdout, stderr)."""
    from analytics import cli

    def run(*argv: str):
        try:
            code = cli.main(list(argv))
        except SystemExit as exit_:
            code = exit_.code
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return run
