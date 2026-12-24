"""Eval ingestion driver (epic 3 #3): put one corpus document into a recipe's eval index.

`IngestDriver.publish(document, attempts)` reads the file, checks its bytes against the manifest's
doc_hash, puts them at aa/bb/<hash> in the ingestion bucket, then XADDs one IngestionRequest with
namespace "eval" to the recipe's stream. It keeps no state: the readiness loop (#4) decides when
to publish and with what attempts.

Failure semantics (spec D1): every MinIO, Redis or corpus-file failure is an IngestError whose str()
is the run's failure_reason; #4 ends the run FAILED. Neither client retries (D2), so a refusal fails
at once and a hang fails after about [run].io_deadline_s. That bounds each connect and each socket
read, not a whole call: a put that trickles bytes is not cut off (accepted for localhost, few-MB files).

Order matters: put first, then XADD. A crash between them leaves an object and no event; the recipe
reports NOT_INDEXED and the next publish rewrites the same key with the same bytes (PRD 10, row
"Analytics dies after the MinIO put, before XADD").

The event is built by build_ingest_payload alone; tests validate it against the contract schema and
the recipe's own parser (D4). No rag import here: the analytics image builds without rag-service.
"""

from __future__ import annotations

import hashlib
import io
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

import redis
import urllib3
from minio import Minio
from minio.error import MinioException
from redis.backoff import NoBackoff
from redis.retry import Retry

from analytics.config import Config, MinioConfig, MinioCredentials, RecipeConfig, RedisConfig, RunConfig
from analytics.manifest import Document

INGEST_EVENT_TYPE = "IngestionRequest"
SCHEMA_VERSION = 1
EVAL_NAMESPACE = "eval"
# The recipe consumer's bound for attempts (rag.transport.status_event.MAX_INTEGER); test V2 pins it.
MAX_ATTEMPTS_VALUE = 2**31 - 1
_DETAIL_LIMIT = 300

STAGE_FILE = "corpus file"
STAGE_PUT = "MinIO put"
STAGE_XADD = "Redis XADD"


def object_key(doc_hash: str) -> str:
    """The ingestion bucket key center and ingest_file use: aa/bb/<hash>."""
    return f"{doc_hash[:2]}/{doc_hash[2:4]}/{doc_hash}"


def format_timestamp(moment: datetime) -> str:
    """RFC 3339 UTC with microseconds and Z, as the recipe's own tools write it."""
    if moment.tzinfo is None:
        raise ValueError("created_at must be timezone-aware")
    return moment.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _check_attempts(attempts: Any) -> int:
    # bool is an int subclass, but attempts=True is a bug in the caller (#4), not attempt 1
    if type(attempts) is not int or not 0 <= attempts <= MAX_ATTEMPTS_VALUE:
        raise ValueError(f"attempts must be an int in 0..{MAX_ATTEMPTS_VALUE}, got {attempts!r}")
    return attempts


def build_ingest_payload(
    *, doc_hash: str, filename: str, size: int, attempts: int, created_at: datetime, event_id: str
) -> dict[str, Any]:
    """The IngestionRequest payload (contracts/events/ingest_event.schema.json, schema_version 1)."""
    return {
        "id": event_id,
        "hash": doc_hash,
        "filename": filename,
        "bucket_path": object_key(doc_hash),
        "size": size,
        "attempts": _check_attempts(attempts),
        "created_at": format_timestamp(created_at),
        "schema_version": SCHEMA_VERSION,
        "namespace": EVAL_NAMESPACE,
    }


@dataclass(frozen=True)
class PublishResult:
    hash: str
    attempts: int
    entry_id: str


class IngestError(Exception):
    """str() is a ready-made run failure_reason. stage is STAGE_FILE, STAGE_PUT or STAGE_XADD."""

    def __init__(self, recipe: str, path: str, stage: str, detail: str) -> None:
        # args mirror the constructor, so copy and pickle rebuild the same error
        super().__init__(recipe, path, stage, detail)
        self.recipe = recipe
        self.path = path
        self.stage = stage
        self.detail = detail[:_DETAIL_LIMIT]

    def __str__(self) -> str:
        return f"ingest of {self.path} to recipe {self.recipe} failed: {self.stage}: {self.detail}"


def _describe(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


class IngestDriver:
    def __init__(
        self,
        recipe: RecipeConfig,
        minio: MinioConfig,
        bucket_client: Minio,
        redis_client: redis.Redis,
        corpus_dir: Path,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        new_id: Callable[[], str] = lambda: str(uuid.uuid4()),
    ) -> None:
        self._recipe = recipe
        self._bucket_name = minio.ingestion_bucket
        self._bucket = bucket_client
        self._redis = redis_client
        self._corpus_dir = corpus_dir
        self._now = now
        self._new_id = new_id

    @property
    def recipe_name(self) -> str:
        return self._recipe.name

    def _error(self, document: Document, stage: str, detail: str) -> IngestError:
        return IngestError(self._recipe.name, document.path, stage, detail)

    def _read(self, document: Document) -> bytes:
        root = self._corpus_dir.resolve()
        try:
            target = (root / document.path).resolve()
        except ValueError as exc:  # an embedded NUL in a corrupt manifest path
            raise self._error(document, STAGE_FILE, f"invalid path: {exc}") from exc
        if not target.is_relative_to(root):
            raise self._error(document, STAGE_FILE, "path escapes the corpus directory")
        try:
            data = target.read_bytes()
        except OSError as exc:
            # strerror, not str(exc): the latter carries the absolute host path into failure_reason
            raise self._error(document, STAGE_FILE, f"{type(exc).__name__}: {exc.strerror}") from exc
        actual = hashlib.sha256(data).hexdigest()
        if actual != document.doc_hash:
            # a content-addressed key must never hold other bytes (spec D3)
            raise self._error(
                document,
                STAGE_FILE,
                f"corpus file changed (expected doc_hash {document.doc_hash[:12]}…, actual {actual[:12]}…)",
            )
        return data

    def publish(self, document: Document, attempts: int) -> PublishResult:
        _check_attempts(attempts)
        data = self._read(document)
        payload = build_ingest_payload(
            doc_hash=document.doc_hash,
            filename=PurePosixPath(document.path).name,
            size=len(data),
            attempts=attempts,
            created_at=self._now(),
            event_id=self._new_id(),
        )
        try:
            self._bucket.put_object(self._bucket_name, object_key(document.doc_hash), io.BytesIO(data), len(data))
        except (MinioException, urllib3.exceptions.HTTPError, OSError) as exc:
            raise self._error(document, STAGE_PUT, _describe(exc)) from exc
        try:
            entry_id = self._redis.xadd(
                self._recipe.stream,
                {"event_type": INGEST_EVENT_TYPE, "payload": json.dumps(payload)},
                maxlen=self._recipe.stream_max_len,
                approximate=True,
            )
        except redis.exceptions.RedisError as exc:
            raise self._error(document, STAGE_XADD, _describe(exc)) from exc
        return PublishResult(hash=document.doc_hash, attempts=attempts, entry_id=entry_id)


def build_minio_client(minio: MinioConfig, credentials: MinioCredentials, run: RunConfig) -> Minio:
    """No retries (D2): minio's default retries 5 times with backoff. Creating it makes no request."""
    http = urllib3.PoolManager(
        timeout=urllib3.Timeout(connect=run.io_deadline_s, read=run.io_deadline_s),
        retries=False,
    )
    return Minio(
        minio.endpoint,
        access_key=credentials.access_key,
        secret_key=credentials.secret_key,
        secure=minio.secure,
        http_client=http,
    )


def build_redis_client(redis_config: RedisConfig, run: RunConfig) -> redis.Redis:
    """No retries (D2): redis-py 8 retries 10 times with backoff by default. Creating it makes no request."""
    return redis.Redis(
        host=redis_config.host,
        port=redis_config.port,
        socket_connect_timeout=run.io_deadline_s,
        socket_timeout=run.io_deadline_s,
        retry=Retry(NoBackoff(), 0),
        decode_responses=True,
        protocol=2,
    )


def drivers_from_config(config: Config, credentials: MinioCredentials, corpus_dir: Path) -> dict[str, IngestDriver]:
    """One driver per recipe, sharing one MinIO and one Redis client."""
    bucket_client = build_minio_client(config.minio, credentials, config.run)
    redis_client = build_redis_client(config.redis, config.run)
    return {
        recipe.name: IngestDriver(recipe, config.minio, bucket_client, redis_client, corpus_dir)
        for recipe in config.recipes
    }
