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
