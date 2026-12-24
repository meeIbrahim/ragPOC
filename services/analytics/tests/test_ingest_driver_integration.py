"""Eval ingestion driver against a real MinIO and Redis (epic 3 #3, spec I1 and I2; plan PD3).

    make test-integration      # throwaway MinIO from scripts/with-throwaway-minio.sh, REDIS_URL

Needs REDIS_URL, MINIO_URL, MINIO_ACCESS_KEY and MINIO_SECRET_KEY; skipped otherwise. The test
creates and removes its own bucket and stream, so the dev MinIO and the recipe streams are never
touched. The driver itself never creates buckets (center owns them).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import socket
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

import jsonschema
import pytest
import redis

from analytics.config import MinioConfig, MinioCredentials, RecipeConfig, RedisConfig
from analytics.manifest import Document, load_manifest
from conftest import service_config

from analytics.ingest_driver import IngestDriver, IngestError, build_minio_client, build_redis_client, object_key

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[3]
CORPUS = REPO / "evals" / "corpus"
SCHEMA = json.loads((REPO / "contracts" / "events" / "ingest_event.schema.json").read_text(encoding="utf-8"))
ENV = ("REDIS_URL", "MINIO_URL", "MINIO_ACCESS_KEY", "MINIO_SECRET_KEY")


@pytest.fixture
def live():
    missing = [name for name in ENV if not os.environ.get(name)]
    if missing:
        pytest.skip(f"not set: {', '.join(missing)}")
    redis_url = urlparse(os.environ["REDIS_URL"])
    minio_url = os.environ["MINIO_URL"]
    run = dataclasses.replace(service_config()["run"], io_deadline_s=10)
    minio = MinioConfig(
        endpoint=minio_url.split("//", 1)[-1], secure=False, ingestion_bucket=f"eval-it-{uuid.uuid4().hex[:12]}"
    )
    credentials = MinioCredentials(os.environ["MINIO_ACCESS_KEY"], os.environ["MINIO_SECRET_KEY"])
    bucket_client = build_minio_client(minio, credentials, run)
    redis_client = build_redis_client(RedisConfig(host=redis_url.hostname, port=redis_url.port or 6379), run)
    try:
        redis_client.ping()
    except redis.ConnectionError as exc:  # only "not there" skips; auth or protocol errors must fail
        pytest.skip(f"redis not reachable at {os.environ['REDIS_URL']}: {type(exc).__name__}")
    stream = f"eval-test.{uuid.uuid4()}"
    bucket_client.make_bucket(minio.ingestion_bucket)  # the test's own bucket
    try:
        yield minio, bucket_client, redis_client, stream
    finally:
        redis_client.delete(stream)
        for item in bucket_client.list_objects(minio.ingestion_bucket, recursive=True):
            bucket_client.remove_object(minio.ingestion_bucket, item.object_name)
        bucket_client.remove_bucket(minio.ingestion_bucket)


def test_i1_real_publish_puts_the_bytes_and_one_schema_valid_entry(live):
    minio, bucket_client, redis_client, stream = live
    manifest = load_manifest(REPO / "evals" / "corpus-manifest.json")
    document = manifest.by_path()["rust-ownership.md"]
    recipe = RecipeConfig(name="A", endpoint="localhost:50051", stream=stream, stream_max_len=1000)
    driver = IngestDriver(recipe, minio, bucket_client, redis_client, CORPUS)

    result = driver.publish(document, 0)  # XADD creates the stream (spec edge case 9)

    key = object_key(document.doc_hash)
    data = (CORPUS / document.path).read_bytes()
    assert bucket_client.stat_object(minio.ingestion_bucket, key).size == len(data)
    response = bucket_client.get_object(minio.ingestion_bucket, key)
    try:
        assert response.read() == data
    finally:
        response.close()
        response.release_conn()
    entries = redis_client.xrange(stream)
    assert [entry_id for entry_id, _ in entries] == [result.entry_id]
    fields = entries[0][1]
    assert fields["event_type"] == "IngestionRequest"
    payload = json.loads(fields["payload"])
    jsonschema.Draft202012Validator(SCHEMA).validate(payload)
    assert (payload["hash"], payload["namespace"], payload["size"]) == (document.doc_hash, "eval", len(data))


def test_i2_closed_minio_port_fails_fast_without_retries(tmp_path):
    # needs no infra, but stays with I1 as the spec's integration pair
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    run = dataclasses.replace(service_config()["run"], io_deadline_s=2)
    minio = MinioConfig(endpoint=f"127.0.0.1:{port}", secure=False, ingestion_bucket="ingestion-bucket")
    bucket_client = build_minio_client(minio, MinioCredentials("it-access", "it-secret"), run)
    redis_client = build_redis_client(RedisConfig(host="127.0.0.1", port=port), run)
    data = b"integration\n"
    (tmp_path / "doc.md").write_bytes(data)
    document = Document(
        path="doc.md", doc_hash=hashlib.sha256(data).hexdigest(), source_url="x", license="x", title="x", text_sha256="0" * 64
    )
    recipe = RecipeConfig(name="A", endpoint="localhost:50051", stream="unused", stream_max_len=10)
    driver = IngestDriver(recipe, minio, bucket_client, redis_client, tmp_path)
    started = time.monotonic()
    with pytest.raises(IngestError) as info:
        driver.publish(document, 0)
    assert info.value.stage == "MinIO put"
    assert time.monotonic() - started < run.io_deadline_s + 1
