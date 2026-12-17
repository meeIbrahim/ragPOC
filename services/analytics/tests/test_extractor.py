import re


def test_reference_extractor_imports_from_the_analytics_environment():
    from rag.adapters import parsers
    from rag.core.fingerprint import parser_version
    from rag.ingest import chunking

    assert parsers is not None
    assert chunking is not None
    assert re.fullmatch(r"pypdf==[^;]+;langchain-text-splitters==[^;]+", parser_version())
