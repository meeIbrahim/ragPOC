import importlib.util
import re

import pytest

from analytics import extractor
from analytics.extractor import require_reference_extractor


def test_reference_extractor_imports_from_the_analytics_environment():
    from rag.adapters import parsers
    from rag.core.fingerprint import parser_version
    from rag.ingest import chunking

    assert parsers.__name__ == "rag.adapters.parsers"
    assert chunking.__name__ == "rag.ingest.chunking"
    assert re.fullmatch(r"pypdf==[^;]+;langchain-text-splitters==[^;]+", parser_version())


def test_guard_passes_when_rag_is_installed():
    require_reference_extractor()


def test_guard_raises_setup_error_naming_the_group_when_rag_is_missing(monkeypatch):
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)

    with pytest.raises(extractor.SetupError, match="uv sync --group golden"):
        extractor.require_reference_extractor()


# --- extract, text_bytes, reference_parser_version (spec requirement 5) -------------------------


def test_extract_markdown_and_text_decode_as_utf8_and_drop_a_bom():
    assert extractor.extract("a.md", "# Pods\n".encode()) == "# Pods\n"
    assert extractor.extract("a.txt", b"\xef\xbb\xbfplain text") == "plain text"


def test_extract_pdf_equals_the_reference_parser(tiny_pdf):
    from rag.adapters.parsers import parser_for

    assert extractor.extract("doc.PDF", tiny_pdf) == parser_for("doc.pdf").parse(tiny_pdf)


@pytest.mark.parametrize(
    "name, data, reason",
    [
        ("notes.docx", b"anything", "UNSUPPORTED_TYPE"),
        ("bad.pdf", b"%PDF-garbage", "CORRUPT_FILE"),
        ("latin1.txt", b"caf\xe9", "CORRUPT_FILE"),
        ("blank.txt", b"  \n\t ", "EMPTY_TEXT"),
        ("empty.md", b"", "EMPTY_TEXT"),
    ],
)
def test_extract_failures_carry_the_ingest_reason(name, data, reason):  # E5 (unit)
    with pytest.raises(extractor.ExtractionFailed) as error:
        extractor.extract(name, data)

    assert error.value.reason == reason


def test_is_supported_follows_the_reference_parsers():
    assert extractor.is_supported("a.PDF") and extractor.is_supported("a.md") and extractor.is_supported("a.txt")
    assert not extractor.is_supported("a.docx") and not extractor.is_supported("README")


def test_text_bytes_encodes_utf8():
    assert extractor.text_bytes("© x") == "© x".encode()


def test_text_bytes_reports_an_unencodable_surrogate_as_corrupt_file():  # R6 (unit)
    with pytest.raises(extractor.ExtractionFailed) as error:
        extractor.text_bytes("ok \ud800")

    assert error.value.reason == "CORRUPT_FILE"


def test_reference_parser_version_is_the_fingerprint_string():
    from rag.core.fingerprint import parser_version

    assert extractor.reference_parser_version() == parser_version()


def test_missing_parser_package_is_a_setup_error(monkeypatch):  # R7 (unit)
    from importlib import metadata

    import rag.core.fingerprint

    def missing(*args):
        raise metadata.PackageNotFoundError("pypdf")

    monkeypatch.setattr(rag.core.fingerprint, "parser_version", missing)
    with pytest.raises(extractor.SetupError, match="parser package not installed"):
        extractor.reference_parser_version()
