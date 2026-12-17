"""T24 (I): Retrieve over a real Qdrant, with a fake embedder and an in-process gRPC server.

Needs QDRANT_URL (a throwaway Qdrant: the test creates collections under a unique prefix and
deletes them). `make test-integration` sets it to the dev Qdrant; skipped otherwise."""

import dataclasses
import os
import uuid

import grpc
import pytest
from qdrant_client import QdrantClient, models

from fakes import FakeEmbedder, FakeLLM, FakeRegistryReader
from generated import rag_pb2, rag_pb2_grpc
from rag.adapters.qdrant_index import QdrantIndex
from rag.core.fingerprint import collection_name, config_fingerprint
from rag.ports import Point
from rag.query.index_status import IndexStatusService
from rag.query.service import QueryService, QuerySettings
from rag.transport.grpc_server import serve
from rag.transport.status_event import Namespace

pytestmark = pytest.mark.integration

DIM = 4
A, B, C = "a" * 64, "b" * 64, "c" * 64


@pytest.fixture
def real(rag_config):
    url = os.environ.get("QDRANT_URL")
    if not url:
        pytest.skip("set QDRANT_URL (a throwaway Qdrant: the test creates and deletes collections)")
    client = QdrantClient(url=url)
    try:
        client.get_collections()
    except Exception:
        pytest.skip(f"Qdrant is not reachable at {url}")
    prefix = f"rt-test-{uuid.uuid4().hex[:10]}"
    rag = dataclasses.replace(rag_config.rag, collection_prefix=prefix, embedding_dim=DIM)
    names = {namespace: collection_name(rag, namespace) for namespace in Namespace}
    try:
        for name in names.values():
            client.create_collection(name, vectors_config=models.VectorParams(size=DIM, distance=models.Distance.COSINE))
            client.create_payload_index(name, "hash", models.PayloadSchemaType.KEYWORD, wait=True)
        yield rag, {namespace: QdrantIndex(client, collection=name) for namespace, name in names.items()}
    finally:
        for found in client.get_collections().collections:
            if found.name.startswith(prefix):
                client.delete_collection(found.name)
        client.close()


@pytest.fixture
def stub(real):
    rag, indexes = real
    # FakeEmbedder embeds the query "q" as [1, 1, 0, 0]: A matches it exactly, B at about 0.71, C not at all.
    indexes[Namespace.EVAL].upsert(
        [
            Point(A, "a.md", 0, "text of a", [1.0, 1.0, 0.0, 0.0]),
            Point(B, "b.md", 0, "text of b", [1.0, 0.0, 0.0, 0.0]),
            Point(C, "c.md", 0, "text of c", [0.0, 0.0, 1.0, 0.0]),
        ]
    )
    settings = QuerySettings(top_k=5, min_score=0.38, max_query_chars=100, max_document_ids=100, max_k=50, system_prompt="S")
    service = QueryService(FakeEmbedder(dim=DIM), indexes, FakeLLM(["x"]), settings)
    index_status = IndexStatusService(FakeRegistryReader(), config_fingerprint(rag), 100)
    server, port = serve(service, index_status, port=0, max_workers=2, host="127.0.0.1")
    channel = grpc.insecure_channel(f"127.0.0.1:{port}")
    try:
        yield rag_pb2_grpc.RagEngineServiceStub(channel)
    finally:
        channel.close()
        server.stop(grace=None)


def retrieve(stub, namespace, k=10, min_score=0.0):
    return stub.Retrieve(rag_pb2.RetrieveRequest(query="q", k=k, namespace=namespace, min_score=min_score), timeout=10)


def test_t24_retrieve_returns_the_eval_points_ranked_best_first_with_no_threshold(stub):
    response = retrieve(stub, rag_pb2.NAMESPACE_EVAL)
    assert [(h.rank, h.doc_hash, h.text) for h in response.hits] == [
        (1, A, "text of a"),
        (2, B, "text of b"),
        (3, C, "text of c"),
    ]
    assert response.hits[0].score == pytest.approx(1.0, abs=1e-3)
    assert response.hits[1].score == pytest.approx(0.7071, abs=1e-3)


def test_t24_the_user_namespace_sees_none_of_them(stub):
    assert list(retrieve(stub, rag_pb2.NAMESPACE_USER).hits) == []
    assert list(retrieve(stub, rag_pb2.NAMESPACE_UNSPECIFIED).hits) == []


def test_t24_k_and_min_score_are_applied_exactly_as_given(stub):
    assert [h.doc_hash for h in retrieve(stub, rag_pb2.NAMESPACE_EVAL, k=2).hits] == [A, B]
    assert [h.doc_hash for h in retrieve(stub, rag_pb2.NAMESPACE_EVAL, min_score=0.9).hits] == [A]
    # The configured min_score (0.38) would drop nothing here, but the configured top_k (5) must not cap k.
    assert len(retrieve(stub, rag_pb2.NAMESPACE_EVAL, k=50).hits) == 3


def test_t24_a_missing_collection_is_unavailable_not_internal(real, stub):
    _, indexes = real
    indexes[Namespace.EVAL]._client.delete_collection(indexes[Namespace.EVAL]._collection)
    with pytest.raises(grpc.RpcError) as excinfo:
        retrieve(stub, rag_pb2.NAMESPACE_EVAL)
    assert excinfo.value.code() is grpc.StatusCode.UNAVAILABLE
