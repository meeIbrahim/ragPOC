"""R7 `python -m rag.server`: startup checks and exit codes (spec A7, E12, E15, E22)."""

import logging

import pytest

from fakes import FakeEmbedder, FakeIndex
from support import assert_fingerprint_logged_once
from rag import server as entry
from rag.core.fingerprint import collection_name, config_fingerprint
from rag.ports import DependencyUnavailable
from rag.transport.status_event import Namespace


class FakeReader:
    """Stands in for SqliteRegistryReader: only the startup check's surface."""

    path = "/data/rag/pdf-fixed-x.db"

    def __init__(self, migrated=True):
        self.migrated = migrated

    def is_migrated(self):
        return self.migrated


class FakeServer:
    def __init__(self, interrupt=False):
        self.interrupt = interrupt
        self.waited = False
        self.stopped = False

    def wait_for_termination(self):
        self.waited = True
        if self.interrupt:
            raise KeyboardInterrupt

    def stop(self, grace):
        self.stopped = True


@pytest.fixture
def parts(rag_config, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-used")
    monkeypatch.setattr(entry.logging_setup, "configure", lambda *a, **k: None)
    state = {
        "embedder": FakeEmbedder(dim=4096),
        "index": FakeIndex(),
        "eval_index": FakeIndex(),
        "reader": FakeReader(),
        "served": [],
        "server": FakeServer(),
    }
    monkeypatch.setattr(entry.wiring, "registry_reader", lambda config: state["reader"])
    monkeypatch.setattr(entry.wiring, "embedder", lambda config: state["embedder"])
    monkeypatch.setattr(
        entry.wiring, "index", lambda config, namespace: state["index" if namespace is Namespace.USER else "eval_index"]
    )
    monkeypatch.setattr(entry.wiring, "query_service", lambda config, llm: ("query-service", llm))

    def fake_serve(service, index_status, port, max_workers):
        state["served"].append((service, index_status, port, max_workers))
        return state["server"], port

    monkeypatch.setattr(entry, "serve", fake_serve)
    return state


def test_starts_the_server_on_the_configured_port(parts):
    assert entry.main([]) == 0
    (((service, llm), _, port, workers),) = parts["served"]
    assert (service, port, workers) == ("query-service", 50051, 8)
    assert type(llm).__name__ == "GroqLLM"
    assert parts["server"].waited


def test_missing_groq_key_exits_2_before_serving_E15(parts, monkeypatch, caplog):
    monkeypatch.delenv("GROQ_API_KEY")
    with caplog.at_level(logging.ERROR):
        assert entry.main([]) == 2
    assert "GROQ_API_KEY" in caplog.text
    assert parts["served"] == []


def test_a_wrong_embedding_dim_exits_2_E12(parts, caplog):
    parts["embedder"].dim = 1024
    with caplog.at_level(logging.ERROR):
        assert entry.main([]) == 2
    assert "1024" in caplog.text
    assert parts["served"] == []


def test_a_missing_collection_exits_2_E22(parts, caplog):
    parts["index"].exists = False
    with caplog.at_level(logging.ERROR):
        assert entry.main([]) == 2
    assert "make run_migrations" in caplog.text


@pytest.mark.parametrize("key,namespace", [("index", Namespace.USER), ("eval_index", Namespace.EVAL)])
def test_t19_either_missing_name_exits_2_names_the_migration_and_creates_nothing(parts, rag_config, caplog, key, namespace):
    parts[key].exists = False
    with caplog.at_level(logging.ERROR):
        assert entry.main([]) == 2
    assert "make run_migrations" in caplog.text
    assert collection_name(rag_config.rag, namespace) in caplog.text
    assert parts["served"] == []
    assert all(set(parts[k].names()) <= {"collection_exists"} for k in ("index", "eval_index"))


def test_t19_an_unreachable_eval_check_exits_1(parts):
    parts["eval_index"].error = DependencyUnavailable("qdrant", "ConnectError")
    assert entry.main([]) == 1
    assert parts["served"] == []


def test_an_unreachable_dependency_exits_1(parts):
    parts["index"].error = DependencyUnavailable("qdrant", "ConnectError")
    assert entry.main([]) == 1
    assert parts["served"] == []


def test_an_invalid_config_exits_2(tmp_path, monkeypatch):
    monkeypatch.setattr(entry.logging_setup, "configure", lambda *a, **k: None)
    bad = tmp_path / "bad.toml"
    bad.write_text("[rag\n")
    assert entry.main(["--config", str(bad)]) == 2


def test_ctrl_c_stops_the_server_and_exits_130(parts):
    parts["server"] = FakeServer(interrupt=True)
    assert entry.main([]) == 130
    assert parts["server"].stopped


# ---- index fingerprint log line (config-fingerprint spec, requirement 8, T12)

def test_logs_the_index_fingerprint_and_its_inputs_on_a_normal_start(parts, rag_config, caplog):
    with caplog.at_level(logging.INFO):
        assert entry.main([]) == 0
    assert_fingerprint_logged_once(caplog, rag_config.rag)


def test_logs_the_fingerprint_even_when_the_collection_is_missing(parts, rag_config, caplog):
    parts["index"].exists = False
    with caplog.at_level(logging.INFO):
        assert entry.main([]) == 2
    assert_fingerprint_logged_once(caplog, rag_config.rag)


def test_logs_the_fingerprint_even_when_the_groq_key_is_unset(parts, rag_config, monkeypatch, caplog):
    monkeypatch.delenv("GROQ_API_KEY")
    with caplog.at_level(logging.INFO):
        assert entry.main([]) == 2
    assert_fingerprint_logged_once(caplog, rag_config.rag)


def test_t22_an_unmigrated_registry_exits_2_names_the_migration_and_serves_nothing(parts, caplog):
    parts["reader"].migrated = False
    with caplog.at_level(logging.ERROR):
        assert entry.main([]) == 2
    assert "make run_migrations" in caplog.text and parts["reader"].path in caplog.text
    assert parts["served"] == []


def test_the_registry_check_runs_after_the_collection_check(parts, caplog):
    parts["index"].exists = False
    parts["reader"].migrated = False
    with caplog.at_level(logging.ERROR):
        assert entry.main([]) == 2
    assert "collection" in caplog.text and "registry" not in caplog.text


def test_the_probe_fingerprint_is_the_logged_one(parts, rag_config, caplog):
    with caplog.at_level(logging.INFO):
        assert entry.main([]) == 0
    (((_, _), index_status, _, _),) = parts["served"]
    assert index_status.status(Namespace.EVAL, []).fingerprint == config_fingerprint(rag_config.rag)
    assert_fingerprint_logged_once(caplog, rag_config.rag)
