"""Index fingerprint (PRD 6.5): which config built an index.

Pure: reads no environment, file or network. Installed package metadata is the only input besides
the config. Only index-level values are hashed; query-time ones (top_k, min_score) are not (S22).
"""

from __future__ import annotations

import hashlib
import json
from importlib import metadata

from rag.core.config_reader import RagConfig
from rag.ingest import chunking
from rag.transport.status_event import Namespace

FINGERPRINT_LENGTH = 12
# The fingerprint of the index built before fingerprints existed. It describes that old index, so
# it never follows the config: the registry copy and the collection alias both test against it.
LEGACY_FINGERPRINT = "c988179ffe06"
# Order is part of the string, so it is part of the fingerprint.
_PARSER_PACKAGES = ("pypdf", "langchain-text-splitters")


def parser_version() -> str:
    """The one definition of the extractor version string; the golden set's manifest records it
    too. A missing package raises PackageNotFoundError: nothing could parse without it."""
    return ";".join(f"{name}=={metadata.version(name)}" for name in _PARSER_PACKAGES)


def fingerprint_inputs(rag: RagConfig) -> dict[str, int | str]:
    # Values go in exactly as the config reader returned them: no trimming, no case folding.
    return {
        "chunk_size": rag.chunk_size,
        "chunk_overlap": rag.chunk_overlap,
        "embedding_model": rag.embedding_model,
        "embedding_dim": rag.embedding_dim,
        "query_instruction": rag.query_instruction,
        "chunker_version": chunking.CHUNKER_VERSION,
        "parser_version": parser_version(),
    }


def canonical_json(inputs: dict[str, int | str]) -> str:
    # ensure_ascii keeps the bytes independent of locale and encoding.
    return json.dumps(inputs, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def config_fingerprint(rag: RagConfig) -> str:
    digest = hashlib.sha256(canonical_json(fingerprint_inputs(rag)).encode("ascii")).hexdigest()
    return digest[:FINGERPRINT_LENGTH]


def index_name(rag: RagConfig) -> str:
    """The one place the per-index name is built; the registry file uses it as is, and the
    collection names append the namespace."""
    return f"{rag.collection_prefix}-{config_fingerprint(rag)}"


def collection_name(rag: RagConfig, namespace: Namespace) -> str:
    """The one place a Qdrant collection name is built."""
    return f"{index_name(rag)}-{namespace.value}"
