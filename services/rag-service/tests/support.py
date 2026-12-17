"""Shared test fixtures data."""

import dataclasses
import hashlib
import json
from pathlib import Path

from rag.core import config_reader, fingerprint
from rag.transport.status_event import IngestEvent

VALID_TOML = """
[minio]
url="localhost:9000"
access_key="minio_user"
secret_key="minio_password"
upload_bucket="upload-bucket"
ingestion_bucket="ingestion-bucket"

[sqlite]
dir="./sqlite_db"

[qdrant]
url="http://localhost:6333"

[ollama]
url="http://localhost:11434"

[rag_grpc]
port=50051
max_workers=8

[rag]
collection_prefix="pdf-fixed"
embedding_model="qwen3-embedding"
embedding_dim=4096
llm_model="openai/gpt-oss-120b"
top_k=5
chunk_size=1000
chunk_overlap=150
call_timeout="60s"
min_score=0.0
embed_batch_size=16
query_instruction="Given a question, retrieve passages that answer it"
reasoning_effort="low"
max_query_chars=2000
max_document_ids=100
max_k=50
system_prompt='''Answer only from the numbered context.'''

[rag.consumer]
job_timeout="15m"
watchdog_grace="2m"
min_idle="20m"
recovery_interval="1m"
poison_threshold=3
consumer_cleanup_idle="1h"
max_file_bytes=10485760

[redis]
host="localhost"
port=6379
stream="ingest.docs"
consumer_group="rag-pdf-fixed"
stream_max_len=324000
status_stream="ingest.status"
status_consumer_group="center-status"

[ingestion]
max_attempts=3
allowed_extensions=[".pdf", ".txt", ".md"]

[go]
port=8080
sqlite_dir="./go_sqlite_db"

[go.status_consumer]
entry_timeout="5s"
min_idle="60s"
recovery_interval="30s"
poison_threshold=3
consumer_cleanup_idle="1h"
"""


# ---- a real ingest event, parsed from the Go-generated fixture

FIXTURE_DIR = Path(__file__).resolve().parents[3] / "contracts" / "events" / "fixtures"


def ingest_event(**changes) -> IngestEvent:
    """The Go ingest fixture, optionally with fields replaced (attempts, hash, filename...)."""
    document = json.loads((FIXTURE_DIR / "ingest_event.json").read_text()) | changes
    return IngestEvent.parse(json.dumps(document))


FINGERPRINT_INPUT_KEYS = {
    "chunk_size", "chunk_overlap", "embedding_model", "embedding_dim", "query_instruction",
    "chunker_version", "parser_version",
}


def assert_fingerprint_logged_once(caplog, rag):
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("index fingerprint ")]
    assert len(lines) == 1, lines
    _, _, value, payload = lines[0].split(" ", 3)
    inputs = json.loads(payload)
    assert set(inputs) == FINGERPRINT_INPUT_KEYS
    assert inputs == fingerprint.fingerprint_inputs(rag)
    # The logged JSON is the string that is hashed, so an operator can check it with shasum.
    assert value == hashlib.sha256(payload.encode("ascii")).hexdigest()[:12]
    assert value == fingerprint.config_fingerprint(rag)


REPO_ROOT = Path(__file__).resolve().parents[3]
PINNED_FINGERPRINT = "c988179ffe06"


def default_rag() -> config_reader.RagConfig:
    # The shared test config has another embedding model, so build the default recipe by hand.
    base = config_reader.load(REPO_ROOT / "deploy" / "config.compose.toml").rag
    rag = dataclasses.replace(
        base,
        collection_prefix="pdf-fixed",
        chunk_size=1000,
        chunk_overlap=150,
        embedding_model="qwen3-embedding:4b",
        embedding_dim=2560,
        query_instruction="Given a question, retrieve passages from documents that answer it",
    )
    assert fingerprint.config_fingerprint(rag) == PINNED_FINGERPRINT
    return rag
