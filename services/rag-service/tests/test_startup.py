"""Startup checks (spec R5, R7, A7, A8, E12, E22) and the adapter wiring."""

import pytest

from fakes import FakeEmbedder, FakeIndex
from rag.adapters.groq_llm import GroqLLM
from rag.adapters.minio_blob_store import MinioBlobStore
from rag.adapters.ollama_embedder import OllamaEmbedder
from rag.adapters.qdrant_index import QdrantIndex
from rag.adapters.sqlite_index_registry import SqliteIndexRegistry
from rag.core import wiring
from migration.sqlite_registry_v2 import migrate_registry
from rag.core.fingerprint import index_name
from rag.core.fingerprint import collection_name, config_fingerprint
from rag.core.startup import StartupError, check_collection, check_collections, check_embedding_dim, check_registry
from rag.transport.status_event import Namespace
from rag.ingest.service import IngestService
from rag.ports import DependencyUnavailable


def test_a_matching_dimension_passes():
    check_embedding_dim(FakeEmbedder(dim=2560), expected=2560, model="qwen3-embedding:4b")


def test_a_dimension_mismatch_names_both_sizes_and_the_fix():
    with pytest.raises(StartupError) as excinfo:
        check_embedding_dim(FakeEmbedder(dim=1024), expected=2560, model="qwen3-embedding:4b")
    message = str(excinfo.value)
    assert excinfo.value.transient is False
    assert "1024" in message and "2560" in message and "qwen3-embedding:4b" in message
    assert "embedding_dim" in message
    # A new fingerprint gets its own registry and collections from the migration: nothing to drop
    # or reset first. The old fingerprint's data stays where it is.
    assert "drop" not in message.lower() and "reset_index" not in message
    assert message.index("run_migrations") < message.index("re-ingest")


def test_an_unreachable_embedder_is_a_startup_error_naming_the_service():
    embedder = FakeEmbedder()
    embedder.error = DependencyUnavailable("ollama", "ConnectionError")
    with pytest.raises(StartupError, match="ollama") as excinfo:
        check_embedding_dim(embedder, expected=4, model="m")
    assert excinfo.value.transient is True


def test_a_missing_model_names_the_pull_command():
    from rag.ports import ModelNotAvailable

    embedder = FakeEmbedder()
    embedder.error = ModelNotAvailable("qwen3-embedding:4b")
    with pytest.raises(StartupError, match=r"ollama pull qwen3-embedding:4b") as excinfo:
        check_embedding_dim(embedder, expected=4, model="qwen3-embedding:4b")
    assert excinfo.value.transient is False


def test_an_existing_collection_passes():
    check_collection(FakeIndex(exists=True), "pdf-fixed")


def test_a_missing_collection_names_the_migration():
    with pytest.raises(StartupError, match=r"pdf-fixed.*make run_migrations"):
        check_collection(FakeIndex(exists=False), "pdf-fixed")


def test_an_unreachable_qdrant_is_a_startup_error():
    index = FakeIndex()
    index.error = DependencyUnavailable("qdrant", "ConnectError")
    with pytest.raises(StartupError, match="qdrant") as excinfo:
        check_collection(index, "pdf-fixed")
    assert excinfo.value.transient is True


def test_check_collections_checks_both_namespaces_and_creates_nothing(rag_config):
    indexes = {Namespace.USER: FakeIndex(exists=True), Namespace.EVAL: FakeIndex(exists=True)}
    check_collections(rag_config.rag, lambda namespace: indexes[namespace])
    assert [i.names() for i in indexes.values()] == [["collection_exists"], ["collection_exists"]]


@pytest.mark.parametrize("missing", list(Namespace))
def test_t18_a_missing_name_in_either_namespace_names_it_and_the_migration(rag_config, missing):
    indexes = {ns: FakeIndex(exists=ns is not missing) for ns in Namespace}
    with pytest.raises(StartupError, match=r"make run_migrations") as excinfo:
        check_collections(rag_config.rag, lambda namespace: indexes[namespace])
    assert collection_name(rag_config.rag, missing) in str(excinfo.value)
    assert excinfo.value.transient is False


def test_check_collections_unreachable_qdrant_is_transient(rag_config):
    indexes = {ns: FakeIndex() for ns in Namespace}
    indexes[Namespace.EVAL].error = DependencyUnavailable("qdrant", "ConnectError")
    with pytest.raises(StartupError) as excinfo:
        check_collections(rag_config.rag, lambda namespace: indexes[namespace])
    assert excinfo.value.transient is True


def test_wiring_index_needs_a_namespace_and_names_the_collection_by_it(rag_config):
    with pytest.raises(TypeError):
        wiring.index(rag_config)
    for namespace in Namespace:
        assert wiring.index(rag_config, namespace)._collection == collection_name(rag_config.rag, namespace)


def test_t5_ingest_routes_each_namespace_to_its_collection_on_one_client(rag_config):
    indexes = wiring.ingest_service(rag_config)._indexes
    assert set(indexes) == set(Namespace)
    for namespace in Namespace:
        assert indexes[namespace]._collection == collection_name(rag_config.rag, namespace)
    assert indexes[Namespace.USER]._client is indexes[Namespace.EVAL]._client


def test_the_query_service_routes_each_namespace_to_its_collection_on_one_client(rag_config, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-used")
    indexes = wiring.query_service(rag_config)._indexes
    assert set(indexes) == set(Namespace)
    for namespace in Namespace:
        assert indexes[namespace]._collection == collection_name(rag_config.rag, namespace)
    assert indexes[Namespace.USER]._client is indexes[Namespace.EVAL]._client


def test_the_query_service_gets_max_k_from_the_config(rag_config, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-used")
    assert wiring.query_service(rag_config)._settings.max_k == rag_config.rag.max_k


def test_the_registry_reader_points_at_the_file_the_consumer_writes(rag_config):
    reader = wiring.registry_reader(rag_config)
    assert reader.path == wiring.registry(rag_config).path


def test_the_index_status_service_gets_the_fingerprint_and_the_hash_cap(rag_config):
    service = wiring.index_status_service(rag_config, wiring.registry_reader(rag_config))
    assert service._fingerprint == config_fingerprint(rag_config.rag)
    assert service._max_hashes == rag_config.rag.max_document_ids


def test_wiring_builds_real_adapters_from_the_given_config(rag_config, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-used")
    service = wiring.ingest_service(rag_config)
    assert isinstance(service, IngestService)
    assert isinstance(service._blobs, MinioBlobStore)
    assert isinstance(service._registry, SqliteIndexRegistry)
    assert isinstance(service._embedder, OllamaEmbedder)
    assert isinstance(service._indexes[Namespace.USER], QdrantIndex)
    assert isinstance(wiring.llm(rag_config), GroqLLM)


def test_the_llm_needs_the_api_key(rag_config, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(StartupError, match="GROQ_API_KEY"):
        wiring.llm(rag_config)


# ---- registry check (registry-namespace spec, requirements 19 and 21, T22 and T23)

def _registry(rag_config):
    return SqliteIndexRegistry(index_name(rag_config.rag), rag_config.sqlite.dir)


def _db_files(rag_config):
    from pathlib import Path

    return sorted(p.name for p in Path(rag_config.sqlite.dir).glob("*")) if Path(rag_config.sqlite.dir).exists() else []


def test_a_migrated_registry_passes_the_check(rag_config):
    migrate_registry(rag_config.rag, rag_config.sqlite.dir)
    check_registry(_registry(rag_config))


def test_a_missing_registry_file_fails_the_check_and_is_not_created(rag_config):
    with pytest.raises(StartupError) as excinfo:
        check_registry(_registry(rag_config))
    assert excinfo.value.transient is False
    assert "make run_migrations" in str(excinfo.value)
    assert f"{index_name(rag_config.rag)}.db" in str(excinfo.value)
    assert _db_files(rag_config) == []


def test_a_file_that_was_never_migrated_fails_the_check_and_is_left_alone(rag_config):
    import sqlite3
    from pathlib import Path

    Path(rag_config.sqlite.dir).mkdir(parents=True)
    conn = sqlite3.connect(_registry(rag_config).path)  # user_version 0, none of the registry tables
    conn.execute("CREATE TABLE unrelated (x)")
    conn.commit()
    conn.close()
    before = _db_files(rag_config)
    with pytest.raises(StartupError, match="make run_migrations"):
        check_registry(_registry(rag_config))
    assert _db_files(rag_config) == before
