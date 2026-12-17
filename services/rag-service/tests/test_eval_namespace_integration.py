"""Slice 1a acceptance, recipe side (spec eval-tools-acceptance.md, T-I1..I6): an `eval` ingest is
retrievable, stays out of `user`, and `reset_index` for `eval` leaves `user` alone.

Real Redis, MinIO, Qdrant and SQLite; the real consumer loop and ingest service run in a thread
with a FakeEmbedder, so no Ollama is needed. Needs REDIS_URL, QDRANT_URL and MINIO_URL (with
MINIO_ACCESS_KEY / MINIO_SECRET_KEY): `make test-integration` provides all three. Everything the
test creates has a unique name and is removed at the end."""

import dataclasses
import hashlib
import io
import os
import threading
import uuid
from datetime import timedelta
from urllib.parse import urlparse

import grpc
import pytest
import redis as redis_lib
from minio import Minio

from fakes import FakeEmbedder, FakeLLM
from generated import rag_pb2, rag_pb2_grpc
from migration.qdrant_collection_v1 import ensure_collections
from migration.qdrant_payload_index_v2 import QdrantPayloadIndex
from migration.sqlite_registry_v2 import migrate_registry
from rag.adapters.parsers import parser_for
from rag.consumer import make_redis
from rag.core import qdrant_manager, wiring
from rag.core.fingerprint import collection_name, config_fingerprint
from rag.ingest.service import IngestService, IngestSettings
from rag.adapters.minio_blob_store import MinioBlobStore
from rag.query.index_status import IndexStatusService
from rag.query.service import QueryService, QuerySettings
from rag.tools import ingest_file, reset_index
from rag.transport.grpc_server import serve
from rag.transport.status_event import Namespace
from rag.transport.status_publisher import StatusPublisher
from rag.transport.stream_consumer import ConsumerSettings, StreamConsumer

pytestmark = pytest.mark.integration

DIM = 4
WAIT_SECONDS = 60
PB = {Namespace.USER: rag_pb2.NAMESPACE_USER, Namespace.EVAL: rag_pb2.NAMESPACE_EVAL}


class NoWatchdog:
    def arm(self):
        pass

    def disarm(self):
        pass


def _env(name):
    value = os.environ.get(name)
    if not value:
        pytest.skip(f"set {name} (see `make test-integration`)")
    return value


@pytest.fixture
def world(rag_config):
    redis_url, qdrant_url, minio_url = _env("REDIS_URL"), _env("QDRANT_URL"), _env("MINIO_URL")
    access, secret = _env("MINIO_ACCESS_KEY"), _env("MINIO_SECRET_KEY")
    suffix = uuid.uuid4().hex[:8]
    parsed = urlparse(redis_url)
    config = dataclasses.replace(
        rag_config,
        rag=dataclasses.replace(rag_config.rag, collection_prefix=f"it-{suffix}", embedding_dim=DIM),
        redis=dataclasses.replace(
            rag_config.redis, host=parsed.hostname or "localhost", port=parsed.port or 6379,
            stream=f"it.ingest.{suffix}", status_stream=f"it.status.{suffix}", consumer_group=f"it-{suffix}",
        ),
        minio=dataclasses.replace(
            rag_config.minio, url=minio_url, access_key=access, secret_key=secret, ingestion_bucket=f"it-{suffix}"
        ),
        qdrant=dataclasses.replace(rag_config.qdrant, url=qdrant_url),
    )
    rag = config.rag
    minio = Minio(minio_url, access, secret, secure=False)
    redis_client = redis_lib.Redis.from_url(redis_url, decode_responses=True, protocol=2)
    qdrant = qdrant_manager.build_client(config)
    try:
        redis_client.ping()
        qdrant.get_collections()
        minio.list_buckets()
    except Exception as exc:
        pytest.skip(f"Redis, Qdrant or MinIO is not reachable: {type(exc).__name__}")

    minio.make_bucket(config.minio.ingestion_bucket)  # the Go service owns buckets; this is test setup
    migrate_registry(rag, config.sqlite.dir)  # the same steps `make run_migrations` runs
    registry = wiring.registry(config)
    ensure_collections(rag, qdrant, registry.count)
    for namespace in Namespace:
        QdrantPayloadIndex._ensure(qdrant, collection_name(rag, namespace))
    indexes = {namespace: wiring.index(config, namespace, qdrant) for namespace in Namespace}

    embedder = FakeEmbedder(dim=DIM)
    service = IngestService(
        registry=registry,
        blobs=MinioBlobStore(minio, config.minio.ingestion_bucket),
        embedder=embedder,
        indexes=indexes,
        settings=IngestSettings(chunk_size=200, chunk_overlap=0, embed_batch_size=4, max_file_bytes=100_000),
        parser_for=parser_for,
    )
    consumer_redis = make_redis(config)
    consumer = StreamConsumer(
        consumer_redis,
        dataclasses.replace(ConsumerSettings.from_config(config), read_block=timedelta(milliseconds=100)),
        StatusPublisher(consumer_redis, config.redis.status_stream, config.redis.stream_max_len),
        service,
        NoWatchdog(),
        failures=registry,
    )
    thread = threading.Thread(target=consumer.run, daemon=True)
    thread.start()

    query = QueryService(
        embedder, indexes, FakeLLM(["x"]),
        QuerySettings(top_k=5, min_score=0.0, max_query_chars=100, max_document_ids=100, max_k=50, system_prompt="S"),
    )
    status = IndexStatusService(wiring.registry_reader(config), config_fingerprint(rag), 100)
    server, port = serve(query, status, port=0, max_workers=2, host="127.0.0.1")
    channel = grpc.insecure_channel(f"127.0.0.1:{port}")
    try:
        yield dataclasses.make_dataclass("World", ["config", "minio", "redis", "qdrant", "registry", "indexes", "stub"])(
            config, minio, redis_client, qdrant, registry, indexes, rag_pb2_grpc.RagEngineServiceStub(channel)
        )
    finally:
        channel.close()
        server.stop(grace=None)
        consumer.stop()
        thread.join(timeout=10)
        for namespace in Namespace:
            qdrant.delete_collection(collection_name(rag, namespace))
        for obj in minio.list_objects(config.minio.ingestion_bucket, recursive=True):
            minio.remove_object(config.minio.ingestion_bucket, obj.object_name)
        minio.remove_bucket(config.minio.ingestion_bucket)
        redis_client.delete(config.redis.stream, config.redis.status_stream)
        consumer_redis.close()
        redis_client.close()
        qdrant.close()


def _ingest(world, path, namespace):
    minio, redis_client = ingest_file.connect(world.config)
    return ingest_file.run(path, world.config, minio, redis_client, wait=WAIT_SECONDS, namespace=namespace)


def _state(world, digest, namespace):
    response = world.stub.IndexStatus(rag_pb2.IndexStatusRequest(namespace=PB[namespace], hashes=[digest]), timeout=10)
    return response.documents[0].status


def _hits(world, namespace):
    request = rag_pb2.RetrieveRequest(query="lighthouse", k=10, namespace=PB[namespace], min_score=0.0)
    return [hit.doc_hash for hit in world.stub.Retrieve(request, timeout=10).hits]


def _points(world, namespace):
    return world.qdrant.count(collection_name(world.config.rag, namespace)).count


def test_an_eval_ingest_is_retrievable_separate_from_user_and_reset_leaves_user_alone(world, tmp_path, capsys):
    path = tmp_path / "eval-guide.md"
    path.write_text(f"# Guide {uuid.uuid4()}\n\nThe lighthouse keeper rowed to the island every Tuesday.\n")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    indexed, not_indexed = rag_pb2.DOCUMENT_STATUS_INDEXED, rag_pb2.DOCUMENT_STATUS_NOT_INDEXED

    # T-I1: ingest as eval, --wait returns 0 on the eval status event
    assert _ingest(world, path, Namespace.EVAL) == 0
    assert '"namespace": "eval"' in capsys.readouterr().out

    # T-I2: only eval knows the document
    assert _state(world, digest, Namespace.EVAL) == indexed
    assert _state(world, digest, Namespace.USER) == not_indexed

    # T-I3: Retrieve top 10 finds it in eval and not in user
    assert digest in _hits(world, Namespace.EVAL)
    assert digest not in _hits(world, Namespace.USER)

    # T-I4: the same bytes as user are not short-circuited by the eval row
    assert _ingest(world, path, Namespace.USER) == 0

    # T-I5: both namespaces indexed, each with its own points and its own registry row
    assert _state(world, digest, Namespace.EVAL) == indexed and _state(world, digest, Namespace.USER) == indexed
    assert _points(world, Namespace.EVAL) > 0 and _points(world, Namespace.USER) > 0
    assert world.registry.count(Namespace.EVAL) == 1 and world.registry.count(Namespace.USER) == 1
    user_points = _points(world, Namespace.USER)

    # T-I6: resetting eval empties eval and leaves user exactly as it was
    eval_collection = collection_name(world.config.rag, Namespace.EVAL)
    assert reset_index.run(world.indexes[Namespace.EVAL], world.registry, eval_collection, Namespace.EVAL, yes=True) == 0
    assert _points(world, Namespace.EVAL) == 0
    assert _state(world, digest, Namespace.EVAL) == not_indexed
    assert _state(world, digest, Namespace.USER) == indexed
    assert _points(world, Namespace.USER) == user_points
    assert digest in _hits(world, Namespace.USER)
