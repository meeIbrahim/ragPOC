"""evals/run_eval.py: question checks (D11, E24) and the per-document pass bar (D7)."""

import hashlib
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_EVALS = Path(__file__).resolve().parents[3] / "evals"
sys.path.insert(0, str(_EVALS))  # run_eval imports its sibling `leakage` module
_SPEC = importlib.util.spec_from_file_location("run_eval", _EVALS / "run_eval.py")
run_eval = importlib.util.module_from_spec(_SPEC)
sys.modules["run_eval"] = run_eval  # dataclasses look their module up while it executes
_SPEC.loader.exec_module(run_eval)
Question, Result = run_eval.Question, run_eval.Result

DOC = "The lighthouse keeper rowed to the island every Tuesday to fetch fresh water."


@pytest.fixture
def corpus(tmp_path):
    (tmp_path / "keeper.txt").write_text(DOC)
    return tmp_path, hashlib.sha256(DOC.encode()).hexdigest()


def test_a_clean_question_set_passes(corpus):
    path, digest = corpus
    assert run_eval.check_questions([Question("q1", "On which weekday did he travel by boat?", "keeper.txt", digest)], path) == []


def test_a_leaked_phrase_is_reported(corpus):
    path, digest = corpus
    problems = run_eval.check_questions([Question("q1", "Who rowed to the island every Tuesday?", "keeper.txt", digest)], path)
    assert problems and all(p.startswith("q1: copies 5+ words") for p in problems)


def test_a_wrong_hash_and_a_missing_file_are_reported(corpus):
    path, _ = corpus
    problems = run_eval.check_questions(
        [Question("q1", "On which weekday?", "keeper.txt", "0" * 64), Question("q2", "Who?", "gone.txt", "0" * 64)], path
    )
    assert any("q1: expected_hash" in p for p in problems)
    assert any("q2: file 'gone.txt'" in p for p in problems)


def results(file, hits, total):
    return [Result(Question(f"{file}{i}", "q", file, "h"), 1 if i < hits else None, 0.5 if i < hits else None, 0.5)
            for i in range(total)]


CONFIG = SimpleNamespace(rag=SimpleNamespace(embedding_model="m", embedding_dim=4, chunk_size=1000,
                                             chunk_overlap=150, top_k=5, query_instruction="i"))


@pytest.mark.parametrize("hits,passed", [(8, True), (7, False)])
def test_the_bar_is_eighty_percent_per_document(hits, passed):
    text, ok = run_eval.report(CONFIG, results("a.md", 10, 10) + results("b.md", hits, 10), [])
    assert ok is passed
    assert ("BELOW BAR" in text) is not passed


def test_an_overlap_between_negatives_and_correct_hits_is_reported():
    negatives = [Result(Question("n1", "q", "", None), None, None, 0.9)]
    text, _ = run_eval.report(CONFIG, results("a.md", 10, 10), negatives)
    assert "OVERLAP" in text


def test_an_unreadable_question_file_is_a_setup_error(tmp_path):
    bad = tmp_path / "q.jsonl"
    bad.write_text('{"id": "q1"}\n')  # no question, file or hash
    assert run_eval.main(["--questions", str(bad), "--negatives", str(tmp_path / "none.jsonl"), "--check-only"]) == 2


def test_an_outage_during_the_run_is_a_setup_error_not_below_bar(corpus, monkeypatch):
    path, digest = corpus
    questions = tmp = path / "q.jsonl"
    tmp.write_text('{"id": "q1", "question": "On which weekday?", "file": "keeper.txt", "expected_hash": "%s"}\n' % digest)
    monkeypatch.setattr(run_eval.config_reader, "load", lambda path: object())

    def down(config, files):
        raise run_eval.DependencyUnavailable("qdrant", "ConnectError")

    monkeypatch.setattr(run_eval, "ingest_corpus", down)
    assert run_eval.main(["--corpus", str(path), "--questions", str(questions),
                          "--negatives", str(path / "none.jsonl")]) == 2


def test_t23_an_unmigrated_registry_is_a_setup_error_that_creates_no_file(corpus, rag_config, monkeypatch, capsys):
    path, digest = corpus
    questions = path / "q.jsonl"
    questions.write_text('{"id": "q1", "question": "On which weekday?", "file": "keeper.txt", "expected_hash": "%s"}\n' % digest)

    def forbidden(config):
        raise AssertionError("the registry check comes before any connection")

    monkeypatch.setattr(run_eval.ingest_file, "connect", forbidden)
    assert run_eval.main(["--corpus", str(path), "--questions", str(questions),
                          "--negatives", str(path / "none.jsonl")]) == 2
    assert "make run_migrations" in capsys.readouterr().err
    directory = Path(rag_config.sqlite.dir)
    assert not directory.exists() or list(directory.glob("*")) == []


def test_t22_a_missing_eval_collection_exits_2_before_anything_is_published(corpus, rag_config, monkeypatch, capsys):
    from fakes import FakeIndex
    from rag.core.fingerprint import collection_name
    from rag.transport.status_event import Namespace

    path, digest = corpus
    questions = path / "q.jsonl"
    questions.write_text('{"id": "q1", "question": "On which weekday?", "file": "keeper.txt", "expected_hash": "%s"}\n' % digest)

    class Migrated:
        path = "registry.db"

        def is_migrated(self):
            return True

    def forbidden(config):
        raise AssertionError("the collection check comes before any connection")

    requested = []

    def index_for(config, namespace):
        requested.append(namespace)
        return FakeIndex(exists=False)

    monkeypatch.setattr(run_eval.wiring, "registry", lambda config: Migrated())
    monkeypatch.setattr(run_eval.wiring, "index", index_for)
    monkeypatch.setattr(run_eval.ingest_file, "connect", forbidden)
    assert run_eval.main(["--corpus", str(path), "--questions", str(questions),
                          "--negatives", str(path / "none.jsonl")]) == 2
    err = capsys.readouterr().err
    assert "make run_migrations" in err and collection_name(rag_config.rag, Namespace.EVAL) in err
    assert requested == [Namespace.EVAL]


def test_t11_the_eval_retrieves_with_the_configured_top_k_in_the_eval_namespace_without_a_threshold(monkeypatch):
    calls = []

    class Service:
        def retrieve(self, query, **kwargs):
            calls.append((query, kwargs))
            return []

    monkeypatch.setattr(run_eval.wiring, "query_service", lambda config, llm_adapter: Service())
    q = Question("q1", "Which day?", "keeper.txt", "h" * 64)
    run_eval.evaluate(SimpleNamespace(rag=SimpleNamespace(top_k=5)), [q], [])
    assert calls == [("Which day?", {"k": 5, "namespace": run_eval.Namespace.EVAL, "min_score": 0.0})]


def test_t10_ingest_corpus_checks_skips_and_ingests_in_the_eval_namespace(corpus, rag_config, monkeypatch):
    from fakes import FakeIndex, FakeRegistry
    from rag.core.fingerprint import collection_name

    path, digest = corpus
    other = path / "other.txt"
    other.write_text("A second document.")
    other_digest = hashlib.sha256(other.read_bytes()).hexdigest()
    registry = FakeRegistry()
    registry.rows[(digest, run_eval.Namespace.EVAL)] = None  # keeper.txt is already indexed as eval
    registry.rows[(other_digest, run_eval.Namespace.USER)] = None  # other.txt only as user: still needs eval
    registry.is_migrated = lambda: True
    registry.path = "registry.db"
    checked, ingested = [], []
    monkeypatch.setattr(run_eval.wiring, "registry", lambda config: registry)
    monkeypatch.setattr(run_eval.wiring, "index", lambda config, namespace: checked.append(namespace) or FakeIndex())
    monkeypatch.setattr(run_eval.ingest_file, "connect", lambda config: (object(), object()))
    monkeypatch.setattr(run_eval.ingest_file, "run",
                        lambda p, config, minio, redis_client, wait, namespace: ingested.append((p.name, namespace)) or 0)
    assert run_eval.ingest_corpus(rag_config, [path / "keeper.txt", other]) == []
    assert checked == [run_eval.Namespace.EVAL]
    assert ingested == [("other.txt", run_eval.Namespace.EVAL)]
    assert {ns for name, args in registry.calls if name == "exists" for ns in args[1:]} == {run_eval.Namespace.EVAL}
    assert collection_name(rag_config.rag, run_eval.Namespace.EVAL)  # the name the check reports


def test_t13_top_k_above_max_k_exits_2_naming_both_keys_before_any_ingest(corpus, rag_config, monkeypatch, capsys):
    import dataclasses

    path, digest = corpus
    questions = path / "q.jsonl"
    questions.write_text('{"id": "q1", "question": "On which weekday?", "file": "keeper.txt", "expected_hash": "%s"}\n' % digest)
    bad = dataclasses.replace(rag_config, rag=dataclasses.replace(rag_config.rag, top_k=11, max_k=10))

    def forbidden(*args, **kwargs):
        raise AssertionError("the k check comes before any registry, Qdrant or MinIO call")

    monkeypatch.setattr(run_eval.config_reader, "load", lambda path: bad)
    monkeypatch.setattr(run_eval.wiring, "registry", forbidden)
    monkeypatch.setattr(run_eval.wiring, "index", forbidden)
    monkeypatch.setattr(run_eval.ingest_file, "connect", forbidden)
    assert run_eval.main(["--corpus", str(path), "--questions", str(questions),
                          "--negatives", str(path / "none.jsonl")]) == 2
    err = capsys.readouterr().err
    assert "top_k" in err and "max_k" in err
