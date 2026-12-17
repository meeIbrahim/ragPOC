"""Builds the real adapters from a Config. The only module that knows which adapter backs which
port; the entry points, tools and the eval all wire through it."""

from __future__ import annotations

import os

import ollama
from groq import Groq
from qdrant_client import QdrantClient

from rag.adapters.groq_llm import GroqLLM
from rag.adapters.minio_blob_store import MinioBlobStore
from rag.adapters.ollama_embedder import OllamaEmbedder
from rag.adapters.parsers import parser_for
from rag.adapters.qdrant_index import QdrantIndex
from rag.adapters.sqlite_index_registry import SqliteIndexRegistry, SqliteRegistryReader
from rag.core import minio_client, qdrant_manager
from rag.core.config_reader import Config
from rag.core.fingerprint import collection_name, config_fingerprint, index_name
from rag.core.startup import StartupError
from rag.ingest.service import IngestService, IngestSettings
from rag.ports import LLM, RegistryReader
from rag.query.index_status import IndexStatusService
from rag.query.service import QueryService, QuerySettings
from rag.transport.status_event import Namespace


def embedder(config: Config) -> OllamaEmbedder:
    client = ollama.Client(host=config.ollama.url, timeout=config.rag.call_timeout.total_seconds())
    return OllamaEmbedder(client, model=config.rag.embedding_model, query_instruction=config.rag.query_instruction)


def index(config: Config, namespace: Namespace, client: QdrantClient | None = None) -> QdrantIndex:
    return QdrantIndex(client if client is not None else qdrant_manager.build_client(config), collection=collection_name(config.rag, namespace))


def registry(config: Config) -> SqliteIndexRegistry:
    return SqliteIndexRegistry(index_name(config.rag), config.sqlite.dir)


def registry_reader(config: Config) -> SqliteRegistryReader:
    """The server's read-only view of the same file the consumer writes."""
    return SqliteRegistryReader(index_name(config.rag), config.sqlite.dir)


def index_status_service(config: Config, reader: RegistryReader) -> IndexStatusService:
    return IndexStatusService(reader, config_fingerprint(config.rag), config.rag.max_document_ids)


def blob_store(config: Config) -> MinioBlobStore:
    return MinioBlobStore(minio_client.build_client(config), config.minio.ingestion_bucket)


def llm(config: Config) -> GroqLLM:
    # The key comes only from the environment, never from config.toml (PRD L7).
    api_key = os.environ.get("GROQ_API_KEY", "")
    if not api_key:
        raise StartupError("GROQ_API_KEY is not set: export it in the environment (never put it in config.toml)")
    client = Groq(api_key=api_key, timeout=config.rag.call_timeout.total_seconds(), max_retries=0)
    return GroqLLM(client, model=config.rag.llm_model, reasoning_effort=config.rag.reasoning_effort)


def ingest_service(config: Config) -> IngestService:
    client = qdrant_manager.build_client(config)
    return IngestService(
        registry=registry(config),
        blobs=blob_store(config),
        embedder=embedder(config),
        indexes={namespace: index(config, namespace, client) for namespace in Namespace},
        settings=IngestSettings(
            chunk_size=config.rag.chunk_size,
            chunk_overlap=config.rag.chunk_overlap,
            embed_batch_size=config.rag.embed_batch_size,
            max_file_bytes=config.rag.consumer.max_file_bytes,
        ),
        parser_for=parser_for,
    )


def query_service(config: Config, llm_adapter: LLM | None = None) -> QueryService:
    """llm_adapter defaults to Groq; the retrieval eval passes its own (it never calls the LLM)."""
    client = qdrant_manager.build_client(config)
    return QueryService(
        embedder=embedder(config),
        indexes={namespace: index(config, namespace, client) for namespace in Namespace},
        llm=llm_adapter if llm_adapter is not None else llm(config),
        settings=QuerySettings(
            top_k=config.rag.top_k,
            min_score=config.rag.min_score,
            max_query_chars=config.rag.max_query_chars,
            max_document_ids=config.rag.max_document_ids,
            max_k=config.rag.max_k,
            system_prompt=config.rag.system_prompt,
        ),
    )
