"""Eval ingestion driver (epic 3 #3): spec tests P, F, V, E, T. Fakes only, except E9 and T1,
which build real clients against a closed localhost port (no infra needed)."""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import importlib.util
import json
import pickle
import re
import socket
import time
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import jsonschema
import pytest
import redis
import urllib3
from minio.error import S3Error

from analytics.config import Config, MatcherConfig, MinioConfig, MinioCredentials, RecipeConfig, RedisConfig
from analytics.manifest import Document
from conftest import service_config
from ingest_fakes import fakes

from analytics import ingest_driver
from analytics.ingest_driver import (
    IngestDriver,
    IngestError,
    PublishResult,
    build_ingest_payload,
    build_minio_client,
    build_redis_client,
    drivers_from_config,
    format_timestamp,
    object_key,
)

REPO = Path(__file__).resolve().parents[3]
SCHEMA = json.loads((REPO / "contracts" / "events" / "ingest_event.schema.json").read_text(encoding="utf-8"))
VALIDATOR = jsonschema.Draft202012Validator(SCHEMA)
HAS_RAG = importlib.util.find_spec("rag") is not None

NOW = datetime(2026, 12, 24, 10, 30, 15, 123456, tzinfo=UTC)
RECIPE = RecipeConfig(name="A", endpoint="localhost:50051", stream="ingest.docs", stream_max_len=324000)
MINIO = MinioConfig(endpoint="localhost:9000", secure=False, ingestion_bucket="ingestion-bucket")
CONTENT = b"# Ownership\n\nEach value in Rust has an owner.\n"


def document_for(name: str, data: bytes) -> Document:
    return Document(
        path=name,
        doc_hash=hashlib.sha256(data).hexdigest(),
        source_url="https://example.org",
        license="CC-BY-4.0",
        title=name,
        text_sha256="0" * 64,
    )


@pytest.fixture
def corpus(tmp_path):
    directory = tmp_path / "corpus"
    directory.mkdir()
    (directory / "rust-ownership.md").write_bytes(CONTENT)
    return directory


@pytest.fixture
def env(corpus):
    bucket, client = fakes()
    ids = iter(f"id-{n}" for n in range(1, 100))
    driver = IngestDriver(RECIPE, MINIO, bucket, client, corpus, now=lambda: NOW, new_id=lambda: next(ids))
    return driver, bucket, client


def closed_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


# ---- V: the event contract (D4)


@pytest.mark.parametrize("attempts, size", [(0, 0), (1, len(CONTENT)), (3, 10_000_000_000)])
def test_v1_payload_passes_the_ingest_event_schema(attempts, size):
    payload = build_ingest_payload(
        doc_hash="ab" * 32, filename="x.md", size=size, attempts=attempts, created_at=NOW, event_id="e-1"
    )
    VALIDATOR.validate(payload)
    assert payload["namespace"] == "eval"
    assert payload["schema_version"] == 1


@pytest.mark.skipif(not HAS_RAG, reason="rag-service (golden group) not installed")
def test_v2_payload_is_accepted_by_the_recipe_consumer_parser():
    from rag.transport.status_event import MAX_INTEGER, IngestEvent, Namespace

    payload = build_ingest_payload(
        doc_hash="cd" * 32, filename="x.pdf", size=7, attempts=2, created_at=NOW, event_id="e-2"
    )
    event = IngestEvent.parse(json.dumps(payload))
    assert event.namespace == Namespace.EVAL
    assert (event.hash, event.attempts, event.bucket_path) == ("cd" * 32, 2, object_key("cd" * 32))
    assert ingest_driver.MAX_ATTEMPTS_VALUE == MAX_INTEGER  # PD8 pins the bound to the consumer's


@pytest.mark.parametrize(
    "moment",
    [
        NOW,
        datetime(2026, 12, 24, 15, 30, 15, 123456, tzinfo=timezone(timedelta(hours=5))),
        datetime(2026, 12, 24, 10, 30, 15, tzinfo=UTC),
    ],
)
def test_v3_timestamps_match_the_schema_pattern_in_utc(moment):
    text = format_timestamp(moment)
    assert re.fullmatch(SCHEMA["properties"]["created_at"]["pattern"], text)
    assert text.startswith("2026-12-24T10:30:15")
    assert text.endswith("Z")


def test_v3_naive_timestamps_are_refused():
    with pytest.raises(ValueError):
        format_timestamp(datetime(2026, 12, 24, 10, 30, 15))


def test_v4_object_key_is_the_content_addressed_path():
    digest = "abcdef" + "0" * 58
    assert object_key(digest) == f"ab/cd/{digest}"


@pytest.mark.skipif(not HAS_RAG, reason="rag-service (golden group) not installed")
def test_v4_object_key_equals_the_recipe_tool():
    from rag.tools.ingest_file import object_key as recipe_key

    digest = hashlib.sha256(b"x").hexdigest()
    assert object_key(digest) == recipe_key(digest)


# ---- P: publish


def test_p1_put_then_xadd_with_the_recipe_stream_and_maxlen(env, corpus):
    driver, bucket, client = env
    document = document_for("rust-ownership.md", CONTENT)
    driver.publish(document, 0)
    assert bucket.puts == [
        {"bucket": "ingestion-bucket", "key": object_key(document.doc_hash), "data": CONTENT, "length": len(CONTENT)}
    ]
    assert [(e["stream"], e["maxlen"], e["approximate"]) for e in client.entries] == [("ingest.docs", 324000, True)]
    assert [call[0] for call in bucket.calls] == ["put", "xadd"]


def test_p2_entry_fields_and_payload(env):
    driver, _, client = env
    document = document_for("rust-ownership.md", CONTENT)
    driver.publish(document, 0)
    fields = client.entries[0]["fields"]
    assert set(fields) == {"event_type", "payload"}
    assert fields["event_type"] == "IngestionRequest"
    assert json.loads(fields["payload"]) == {
        "id": "id-1",
        "hash": document.doc_hash,
        "filename": "rust-ownership.md",
        "bucket_path": object_key(document.doc_hash),
        "size": len(CONTENT),
        "attempts": 0,
        "created_at": "2026-12-24T10:30:15.123456Z",
        "schema_version": 1,
        "namespace": "eval",
    }


def test_p3_republish_is_stateless(env):
    driver, bucket, client = env
    document = document_for("rust-ownership.md", CONTENT)
    driver.publish(document, 2)
    driver.publish(document, 2)
    assert bucket.puts[0] == bucket.puts[1]
    payloads = [json.loads(e["fields"]["payload"]) for e in client.entries]
    assert [p["attempts"] for p in payloads] == [2, 2]
    assert payloads[0]["id"] != payloads[1]["id"]


def test_p4_result_carries_hash_attempts_and_entry_id(env):
    driver, _, _ = env
    document = document_for("rust-ownership.md", CONTENT)
    assert driver.publish(document, 1) == PublishResult(hash=document.doc_hash, attempts=1, entry_id="1-0")
    assert driver.recipe_name == "A"


def test_p5_empty_file_is_published(env, corpus):
    # Spec edge case 7: size 0 is valid; the recipe reports EMPTY_TEXT, which #4 handles.
    driver, bucket, client = env
    (corpus / "empty.txt").write_bytes(b"")
    driver.publish(document_for("empty.txt", b""), 0)
    assert bucket.puts[0]["length"] == 0
    assert json.loads(client.entries[0]["fields"]["payload"])["size"] == 0


def test_p6_put_without_xadd_then_republish_repairs(env):
    # Spec edge case 1: a crash after the put leaves an object and no event; the next publish
    # writes the same key with the same bytes and sends the event.
    driver, bucket, client = env
    document = document_for("rust-ownership.md", CONTENT)
    client.raises = redis.ConnectionError("down")
    with pytest.raises(IngestError):
        driver.publish(document, 0)
    client.raises = None
    driver.publish(document, 0)
    assert bucket.puts[0] == bucket.puts[1]
    assert len(client.entries) == 1


# ---- E: failures


def test_e1_changed_bytes_are_refused_before_any_call(env, corpus):
    driver, bucket, _ = env
    document = document_for("rust-ownership.md", b"the bytes the manifest saw")
    with pytest.raises(IngestError) as info:
        driver.publish(document, 0)
    assert info.value.stage == "corpus file"
    assert "corpus file changed" in str(info.value)
    assert "rust-ownership.md" in str(info.value)
    assert bucket.calls == []


def test_e2_missing_file_is_refused(env, corpus):
    driver, bucket, _ = env
    with pytest.raises(IngestError) as info:
        driver.publish(document_for("gone.md", b"x"), 0)
    assert info.value.stage == "corpus file"
    assert "FileNotFoundError" in str(info.value)
    assert str(corpus) not in str(info.value)  # relative path only, no host path in failure_reason
    assert bucket.calls == []


@pytest.mark.parametrize(
    "path, fragment",
    [
        ("../outside.md", "escapes the corpus directory"),
        ("/etc/hosts", "escapes the corpus directory"),
        ("bad\x00name.md", "invalid path"),
    ],
)
def test_e3_paths_outside_the_corpus_are_refused(env, corpus, path, fragment):
    driver, bucket, _ = env
    (corpus.parent / "outside.md").write_bytes(CONTENT)
    with pytest.raises(IngestError) as info:
        driver.publish(document_for(path, CONTENT), 0)
    assert info.value.stage == "corpus file"
    assert fragment in str(info.value)
    assert bucket.calls == []


@pytest.mark.parametrize(
    "error",
    [
        S3Error(None, "NoSuchBucket", "The specified bucket does not exist", "/ingestion-bucket", "r", "h"),
        urllib3.exceptions.MaxRetryError(None, "/x", reason=None),
        OSError("connection reset"),
    ],
)
def test_e4_minio_failures_stop_before_xadd(env, error):
    driver, bucket, client = env
    bucket.raises = error
    with pytest.raises(IngestError) as info:
        driver.publish(document_for("rust-ownership.md", CONTENT), 0)
    assert info.value.stage == "MinIO put"
    assert type(error).__name__ in str(info.value)
    assert client.calls == [("put", "ingestion-bucket", object_key(hashlib.sha256(CONTENT).hexdigest()))]
    assert client.entries == []


@pytest.mark.parametrize("error", [redis.ConnectionError("refused"), redis.TimeoutError("timed out")])
def test_e5_redis_failures_after_a_good_put(env, error):
    driver, bucket, client = env
    client.raises = error
    with pytest.raises(IngestError) as info:
        driver.publish(document_for("rust-ownership.md", CONTENT), 0)
    assert info.value.stage == "Redis XADD"
    assert len(bucket.puts) == 1


def test_e6_unexpected_exceptions_are_not_wrapped(env):
    driver, bucket, _ = env
    bucket.raises = RuntimeError("bug")
    with pytest.raises(RuntimeError, match="bug"):
        driver.publish(document_for("rust-ownership.md", CONTENT), 0)


@pytest.mark.parametrize("attempts", [-1, True, "1", 2**31, 1.0])
def test_e7_bad_attempts_raise_value_error_before_any_work(env, attempts):
    driver, bucket, _ = env
    with pytest.raises(ValueError):
        driver.publish(document_for("does-not-exist.md", b"x"), attempts)  # a read would be IngestError
    assert bucket.calls == []
    with pytest.raises(ValueError):
        build_ingest_payload(doc_hash="ab" * 32, filename="x", size=1, attempts=attempts, created_at=NOW, event_id="e")


def test_e8_error_copies_pickles_and_reads_as_a_failure_reason():
    error = IngestError("A", "rust-ownership.md", "MinIO put", "S3Error: " + "x" * 1000)
    assert str(error).startswith("ingest of rust-ownership.md to recipe A failed: MinIO put: S3Error: ")
    assert len(str(error)) == len("ingest of rust-ownership.md to recipe A failed: MinIO put: ") + 300
    for clone in (copy.copy(error), pickle.loads(pickle.dumps(error))):
        assert (clone.recipe, clone.path, clone.stage) == ("A", "rust-ownership.md", "MinIO put")
        assert str(clone) == str(error)


# ---- T, F, E9: real clients, no infra (closed localhost ports)

ACCESS = "AKSENTINEL0123456789"
SECRET = "SKSENTINELabcdefghijklmnopqrstuvwxyz"


def config_with_closed_ports(io_deadline_s: int = 2) -> Config:
    values = service_config()
    values["run"] = dataclasses.replace(values["run"], io_deadline_s=io_deadline_s)
    values["minio"] = MinioConfig(endpoint=f"127.0.0.1:{closed_port()}", secure=False, ingestion_bucket="ingestion-bucket")
    values["redis"] = RedisConfig(host="127.0.0.1", port=closed_port())
    values["recipes"] = values["recipes"] + (
        RecipeConfig(name="B", endpoint="localhost:50052", stream="ingest.docs.recipe-b", stream_max_len=10),
    )
    return Config(matcher=MatcherConfig(tau=0.8), lint=None, **values)  # the driver never reads lint


def test_t1_clients_have_the_io_deadline_and_no_retries():
    # Reads client internals (minio _http, redis connection kwargs), so a library upgrade may break
    # it; E9's timing check is the behavioural guard against retries.
    config = config_with_closed_ports(io_deadline_s=7)
    minio_client = build_minio_client(config.minio, MinioCredentials(ACCESS, SECRET), config.run)
    pool = minio_client._http.connection_pool_kw
    assert (pool["timeout"].connect_timeout, pool["timeout"].read_timeout) == (7, 7)
    assert pool["retries"].total is False
    redis_client = build_redis_client(config.redis, config.run)
    kwargs = redis_client.get_connection_kwargs()
    assert (kwargs["socket_timeout"], kwargs["socket_connect_timeout"]) == (7, 7)
    assert redis_client.get_retry().get_retries() == 0
    assert kwargs["decode_responses"] is True


def test_f1_one_driver_per_recipe_sharing_clients_without_network(corpus):
    config = config_with_closed_ports()
    drivers = drivers_from_config(config, MinioCredentials(ACCESS, SECRET), corpus)  # closed ports: no dial
    assert list(drivers) == ["A", "B"]
    assert drivers["A"]._bucket is drivers["B"]._bucket
    assert drivers["A"]._redis is drivers["B"]._redis
    assert drivers["B"]._recipe.stream == "ingest.docs.recipe-b"


def test_e9_credentials_never_leak_and_refusals_fail_fast(corpus):
    config = config_with_closed_ports()
    drivers = drivers_from_config(config, MinioCredentials(ACCESS, SECRET), corpus)
    document = document_for("rust-ownership.md", CONTENT)
    started = time.monotonic()
    with pytest.raises(IngestError) as minio_error:
        drivers["A"].publish(document, 0)
    assert minio_error.value.stage == "MinIO put"
    # Redis on a closed port after a (fake) good put
    bucket, _ = fakes()
    driver = IngestDriver(RECIPE, config.minio, bucket, drivers["A"]._redis, corpus)
    with pytest.raises(IngestError) as redis_error:
        driver.publish(document, 0)
    assert redis_error.value.stage == "Redis XADD"
    assert time.monotonic() - started < 3  # a retry loop takes ~5 s (PD1, PD2); slack for a loaded machine
    texts = [str(minio_error.value), repr(minio_error.value), str(redis_error.value), repr(redis_error.value),
             repr(drivers["A"]._bucket), repr(drivers["A"]._redis)]
    for text in texts:
        assert ACCESS not in text and SECRET not in text

