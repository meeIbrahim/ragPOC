"""Run executor with the real stages (epic 3 #7, spec W1-W2; plan PD10).

ReadinessLoop, Collector and Scorer run for real against the in-process gRPC FakeRecipe and the
in-memory MinIO/Redis fakes. W1 waits one readiness poll (1 s, the config minimum)."""

import hashlib
import json
import threading
from dataclasses import replace

import grpc
import pytest
from collect_fakes import invalid
from executor_fakes import item_ids, write_golden, write_manifest
from ingest_fakes import fakes
from recipe_fake import FakeRecipe, Script
from store.store_helpers import identity

from analytics.executor import EvalPaths, ProductionStages, RunExecutor
from analytics.generated import rag_pb2
from analytics.manifest import Document
from analytics.recipe_client import RecipeClient
from analytics.score import scorer_version
from analytics.store import RunStatus, Store
from executor_fakes import make_config

EVIDENCE = "containers are terminated"  # golden_helpers.item's evidence text
FINGERPRINT = "fp-a"


@pytest.fixture
def fake():
    recipe = FakeRecipe().start()
    yield recipe
    recipe.stop()


class Wired:
    def __init__(self, tmp_path, fake, n_items=3):
        corpus = tmp_path / "corpus"
        corpus.mkdir()
        documents = []
        for i in range(3):
            data = f"document {i} body\n".encode()
            (corpus / f"doc{i}.md").write_bytes(data)
            documents.append(
                Document(
                    path=f"doc{i}.md",
                    doc_hash=hashlib.sha256(data).hexdigest(),
                    source_url=f"https://example.com/{i}",
                    license="CC-BY-4.0",
                    title=f"Doc {i}",
                    text_sha256=hashlib.sha256(f"text{i}".encode()).hexdigest(),
                )
            )
        self.paths = EvalPaths(
            golden=tmp_path / "golden.jsonl",
            manifest=tmp_path / "corpus-manifest.json",
            corpus=corpus,
        )
        self.ids = item_ids(n_items)
        self.golden = write_golden(self.paths.golden, self.ids)
        self.corpus_hash = write_manifest(self.paths.manifest, documents)
        # the real clock: ReadinessLoop compares its own utc_now with the stored preparing_started_at
        self.store = Store(tmp_path / "analytics.db")
        self.store.migrate()
        config = make_config(readiness_poll_s=1)
        self.config = replace(
            config, recipes=(replace(config.recipes[0], endpoint=fake.target),)
        )
        self.bucket, self.redis = fakes()
        self.fake = fake
        self.stages = ProductionStages(
            self.store,
            self.config,
            corpus,
            bucket_client=self.bucket,
            redis_client=self.redis,
        )

    def executor(self) -> RunExecutor:
        return RunExecutor(self.store, self.config, self.paths, self.stages)

    def enqueue(self):
        return self.store.enqueue(
            identity(
                "A",
                endpoint=self.fake.target,
                golden_version=self.golden.golden_version,
                corpus_hash=self.corpus_hash,
            )
        ).run


def index_status(indexed_after_calls: int):
    """NOT_INDEXED for every hash for the first `indexed_after_calls` non-probe calls, then INDEXED."""
    seen = {"calls": 0}
    lock = threading.Lock()

    def answer(request):
        if not request.hashes:  # the reachability probe
            return rag_pb2.IndexStatusResponse(fingerprint=FINGERPRINT)
        with lock:
            seen["calls"] += 1
            done = seen["calls"] > indexed_after_calls
        status = (
            rag_pb2.DOCUMENT_STATUS_INDEXED
            if done
            else rag_pb2.DOCUMENT_STATUS_NOT_INDEXED
        )
        return rag_pb2.IndexStatusResponse(
            fingerprint=FINGERPRINT,
            documents=[
                rag_pb2.DocumentState(hash=h, status=status) for h in request.hashes
            ],
        )

    return answer


def hit_response():
    return rag_pb2.RetrieveResponse(
        hits=[
            rag_pb2.RetrieveHit(
                rank=1,
                text=f"when a pod is deleted, {EVIDENCE} gracefully",
                doc_hash="d" * 64,
                score=0.9,
            )
        ]
    )


def count_closes(monkeypatch):
    closes = []
    real = RecipeClient.close

    def close(self):
        closes.append(self.endpoint)
        real(self)

    monkeypatch.setattr(RecipeClient, "close", close)
    return closes


def test_w1_one_run_goes_from_queued_to_complete_with_the_real_stages(
    tmp_path, fake, monkeypatch
):
    wired = Wired(tmp_path, fake)
    fake.servicer.behaviour["IndexStatus"] = index_status(indexed_after_calls=1)
    fake.servicer.behaviour["Retrieve"] = hit_response()
    closes = count_closes(monkeypatch)
    run = wired.enqueue()

    assert wired.executor().run_once() is True

    done = wired.store.get_run(run.id)
    assert done.status is RunStatus.COMPLETE, done.failure_reason
    assert done.fingerprint == FINGERPRINT
    assert (done.progress_indexed, done.progress_total) == (3, 3)
    assert (
        len(wired.bucket.puts) == 3 and len(wired.redis.entries) == 3
    )  # the initial send
    assert {
        json.loads(e["fields"]["payload"])["namespace"] for e in wired.redis.entries
    } == {"eval"}
    records = wired.store.records(run.id)
    assert [r.question_id for r in records] == wired.ids
    assert all(r.error is None for r in records)
    scores = wired.store.scores(run.id, scorer_version(0.8))
    assert [s.question_id for s in scores] == wired.ids
    assert all('"1":1' in s.metrics_json for s in scores)  # hit at rank 1
    assert closes == [fake.target]


def test_w2_an_invalid_argument_record_publishes_incomplete(tmp_path, fake):
    wired = Wired(tmp_path, fake)
    fake.servicer.behaviour["IndexStatus"] = index_status(
        indexed_after_calls=0
    )  # already indexed
    fake.servicer.behaviour["Retrieve"] = Script(
        [invalid("question too long"), hit_response()]
    )
    run = wired.enqueue()

    assert wired.executor().run_once() is True

    done = wired.store.get_run(run.id)
    assert (done.status, done.failure_reason) == (
        RunStatus.INCOMPLETE,
        "1/3 queries errored",
    )
    assert (
        done.first_xadd_at is None
    )  # nothing was sent: Decision 13's "already indexed"
    assert wired.redis.entries == []
    errored = [r.question_id for r in wired.store.records(run.id) if r.error]
    assert errored == ["q-001"]
    assert grpc.StatusCode.INVALID_ARGUMENT.name in wired.store.records(run.id)[0].error


def test_production_stages_need_credentials_or_a_bucket(tmp_path):
    with pytest.raises(ValueError, match="credentials or a bucket client"):
        ProductionStages(Store(tmp_path / "a.db"), make_config(), tmp_path)


def test_production_stages_close_the_client_when_construction_fails(
    tmp_path, fake, monkeypatch
):
    wired = Wired(tmp_path, fake)
    closes = count_closes(monkeypatch)

    def broken(*args, **kwargs):
        raise RuntimeError("cannot build driver")

    monkeypatch.setattr("analytics.executor.IngestDriver", broken)
    with pytest.raises(RuntimeError, match="cannot build driver"):
        wired.stages(wired.config.recipes[0])
    assert closes == [fake.target]


def test_eval_paths_discover_finds_golden_next_to_the_corpus(tmp_path):
    (tmp_path / "evals" / "corpus").mkdir(parents=True)
    nested = tmp_path / "services" / "analytics"
    nested.mkdir(parents=True)
    paths = EvalPaths.discover(nested)
    root = tmp_path.resolve()
    assert paths == EvalPaths(
        golden=root / "evals" / "golden.jsonl",
        manifest=root / "evals" / "corpus-manifest.json",
        corpus=root / "evals" / "corpus",
    )
