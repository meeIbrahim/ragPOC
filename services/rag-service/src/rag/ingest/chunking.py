"""Text to chunks (PRD 5.2, spec R4 step 6). Sizes are characters, not tokens."""

from __future__ import annotations

from langchain_text_splitters import Language, RecursiveCharacterTextSplitter

# Version of OUR parse and split code: bump it on any change in this file or in
# rag/adapters/parsers.py (for example how PDF pages are joined) that changes the chunks of some
# document. Library changes are covered by the parser version in the fingerprint instead.
# A bump changes the index fingerprint, so it creates a new, empty index, also for the user
# namespace. Until slice 3's backfill exists, do not bump for the default recipe unless every
# user document is re-ingested by hand (create the new collection, ingest_file --namespace
# user, then switch).
CHUNKER_VERSION = 1


def split(text: str, extension: str, size: int, overlap: int) -> list[str]:
    """Markdown splits on headings first, so a section stays with its heading; other text uses
    the default paragraph, line, word order. Whitespace-only chunks are dropped."""
    if extension.lower() == ".md":
        splitter = RecursiveCharacterTextSplitter.from_language(
            Language.MARKDOWN, chunk_size=size, chunk_overlap=overlap
        )
    else:
        splitter = RecursiveCharacterTextSplitter(chunk_size=size, chunk_overlap=overlap)
    return [chunk for chunk in splitter.split_text(text) if chunk.strip()]
