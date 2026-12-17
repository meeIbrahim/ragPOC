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
