"""The one boundary to the reference extractor in rag-service (epic Decision 4).

rag is imported lazily inside functions: this module must not pull in rag at import time, and an
image built with --no-group golden has no rag at all. Commands call require_reference_extractor()
before anything else here.
"""

import importlib.util
from importlib import metadata

from analytics.errors import SetupError

__all__ = [
    "ExtractionFailed",
    "SetupError",
    "extract",
    "is_supported",
    "reference_parser_version",
    "require_reference_extractor",
    "text_bytes",
]

# The ingest service's reason names (rag.transport.status_event.Reason), so a problem line names
# the failure a recipe would report for the same file.
UNSUPPORTED_TYPE = "UNSUPPORTED_TYPE"
CORRUPT_FILE = "CORRUPT_FILE"
EMPTY_TEXT = "EMPTY_TEXT"


class ExtractionFailed(Exception):
    """The file cannot become indexable text; reason is the ingest service's reason name."""

    def __init__(self, reason: str, detail: str) -> None:
        self.reason = reason
        self.detail = detail
        super().__init__(f"{reason} ({detail})")


def require_reference_extractor() -> None:
    # find_spec instead of import: this module must not pull in rag, and an image built with
    # --no-group golden has no rag at all.
    if importlib.util.find_spec("rag") is None:
        raise SetupError("reference extractor not installed: run `uv sync --group golden`")


def extract(name: str, data: bytes) -> str:
    """Text exactly as the recipe's parser extracts it, with the ingest service's empty-text rule."""
    from rag.adapters.parsers import parser_for
    from rag.ingest.errors import PermanentError

    try:
        text = parser_for(name).parse(data)
    except PermanentError as error:
        raise ExtractionFailed(error.reason.value, error.detail or error.reason.value) from None
    if not text.strip():
        raise ExtractionFailed(EMPTY_TEXT, "no extractable text")
    return text


def is_supported(name: str) -> bool:
    from rag.adapters.parsers import parser_for
    from rag.ingest.errors import PermanentError

    try:
        parser_for(name)
    except PermanentError:
        return False
    return True


def text_bytes(text: str) -> bytes:
    """The one UTF-8 encoding used for text_sha256 and for `corpus text` output."""
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError:
        # pypdf can emit a lone surrogate on odd PDFs; such text cannot be hashed or printed.
        raise ExtractionFailed(CORRUPT_FILE, "extracted text is not encodable as UTF-8") from None


def reference_parser_version() -> str:
    import rag.core.fingerprint

    try:
        return rag.core.fingerprint.parser_version()
    except metadata.PackageNotFoundError as error:
        raise SetupError(f"parser package not installed: {error}; run `uv sync --group golden`") from None
