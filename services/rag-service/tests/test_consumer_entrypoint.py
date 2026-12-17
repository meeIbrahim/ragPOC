"""Task 28: `python -m rag.consumer [--config] [--mode]` wires the pieces from the shared config."""

import logging
from datetime import timedelta

import pytest

from rag import consumer as entry
from rag.core.fingerprint import collection_name
from rag.ingest.stub import Mode, NoFailureRecorder, StubProcessor
from rag.transport.status_event import Namespace
from rag.transport.stream_consumer import ConsumerSettings
from support import assert_fingerprint_logged_once


class FakeStreamConsumer:
    instances = []

    def __init__(self, redis, settings, publisher, processor, watchdog, **kwargs):
        self.redis, self.settings, self.publisher, self.processor, self.watchdog = redis, settings, publisher, processor, watchdog
        self.failures = kwargs.get("failures")
        self.name = "host/ingest/fake"
        self.ran = False
        self.raise_on_run = None
        FakeStreamConsumer.instances.append(self)

    def run(self):
        self.ran = True
        if self.raise_on_run:
            raise self.raise_on_run

    def stop(self):
        self.stopped = True


class FakeRedis:
    created = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        FakeRedis.created.append(self)


@pytest.fixture
def wired(rag_config, monkeypatch):
    FakeStreamConsumer.instances = []
    FakeRedis.created = []
    monkeypatch.setattr(entry, "StreamConsumer", FakeStreamConsumer)
    monkeypatch.setattr(entry, "Redis", FakeRedis)
    monkeypatch.setattr(entry.logging_setup, "configure", lambda *a, **k: None)  # keep pytest's log capture
    monkeypatch.delenv("RAG_STUB_MODE", raising=False)
    return rag_config


# ---- mode (PRD: required; invalid -> exit 2)

def test_a_valid_mode_flag_starts_the_consumer(wired):
    assert entry.main(["--mode", "indexed"]) == 0
    (consumer,) = FakeStreamConsumer.instances
    assert consumer.ran
    assert isinstance(consumer.processor, StubProcessor)


def test_t15_stub_mode_gets_the_no_op_recorder_and_never_opens_the_registry(wired, monkeypatch):
    def forbidden(config):
        raise AssertionError("stub mode must not open the registry")

    monkeypatch.setattr(entry.wiring, "registry", forbidden)
    assert entry.main(["--mode", "failed-permanent"]) == 0
    assert isinstance(FakeStreamConsumer.instances[0].failures, NoFailureRecorder)


@pytest.mark.parametrize("mode", [m.value for m in Mode])
def test_every_documented_mode_is_accepted(wired, mode):
    assert entry.main(["--mode", mode]) == 0


def test_the_mode_defaults_to_the_environment(wired, monkeypatch):
    monkeypatch.setenv("RAG_STUB_MODE", "failed-permanent")
    assert entry.main([]) == 0
    assert FakeStreamConsumer.instances[0].processor._mode is Mode.FAILED_PERMANENT


def test_the_flag_wins_over_the_environment(wired, monkeypatch):
    monkeypatch.setenv("RAG_STUB_MODE", "crash")
    assert entry.main(["--mode", "indexed"]) == 0
    assert FakeStreamConsumer.instances[0].processor._mode is Mode.INDEXED


# ---- no mode: the real ingest service (spec R5, D6)


_REAL_REGISTRY = entry.wiring.registry


class MigratedRegistry:
    path = "registry.db"

    def is_migrated(self) -> bool:
        return True


class RealParts:
    """Fakes standing in for rag.core.wiring, so the real path runs without any dependency."""

    def __init__(self, dim=4096, exists=True):
        from fakes import FakeEmbedder, FakeIndex

        self.embedder = FakeEmbedder(dim=dim)
        self.indexes = {Namespace.USER: FakeIndex(exists=exists), Namespace.EVAL: FakeIndex(exists=exists)}
        self.index = self.indexes[Namespace.USER]
        self.service = object()
        self.registry = MigratedRegistry()


@pytest.fixture
def real(wired, monkeypatch):
    parts = RealParts()
    monkeypatch.setattr(entry.wiring, "embedder", lambda config: parts.embedder)
    monkeypatch.setattr(entry.wiring, "index", lambda config, namespace: parts.indexes[namespace])
    monkeypatch.setattr(entry.wiring, "ingest_service", lambda config: parts.service)
    monkeypatch.setattr(entry.wiring, "registry", lambda config: parts.registry)
    monkeypatch.delenv("RAG_SKIP_DIM_CHECK", raising=False)
    return parts


@pytest.mark.parametrize("env", [None, ""])
def test_no_mode_runs_the_real_ingest_service(real, monkeypatch, env):
    if env is not None:
        monkeypatch.setenv("RAG_STUB_MODE", env)  # compose passes an empty value
    assert entry.main([]) == 0
    (consumer,) = FakeStreamConsumer.instances
    assert consumer.processor is real.service
    assert consumer.failures is real.registry  # T15: the registry is the failure recorder
    assert real.indexes[Namespace.USER].names() == ["collection_exists"]
    assert real.indexes[Namespace.EVAL].names() == ["collection_exists"]
    assert real.embedder.names() == ["dimension"]


def test_a_wrong_embedding_dim_exits_2_before_reading(real, caplog):
    real.embedder.dim = 1024
    with caplog.at_level(logging.ERROR):
        assert entry.main([]) == 2
    assert FakeStreamConsumer.instances == []
    assert "1024" in caplog.text and "4096" in caplog.text


def test_a_missing_collection_exits_2_before_reading(real, caplog):
    real.index.exists = False
    with caplog.at_level(logging.ERROR):
        assert entry.main([]) == 2
    assert "make run_migrations" in caplog.text
    assert FakeStreamConsumer.instances == []


@pytest.mark.parametrize("missing", list(Namespace))
def test_t18_either_missing_name_exits_2_names_the_migration_and_creates_nothing(real, wired, caplog, missing):
    real.indexes[missing].exists = False
    with caplog.at_level(logging.ERROR):
        assert entry.main([]) == 2
    assert "make run_migrations" in caplog.text
    assert collection_name(wired.rag, missing) in caplog.text
    assert FakeStreamConsumer.instances == []
    assert all(set(index.names()) <= {"collection_exists"} for index in real.indexes.values())


def test_t18_an_unreachable_eval_check_exits_1(real):
    from rag.ports import DependencyUnavailable

    real.indexes[Namespace.EVAL].error = DependencyUnavailable("qdrant", "ConnectError")
    assert entry.main([]) == 1
    assert FakeStreamConsumer.instances == []


def test_t18_stub_mode_makes_no_qdrant_call(wired, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("stub mode must not touch Qdrant")

    monkeypatch.setattr(entry.wiring, "index", forbidden)
    assert entry.main(["--mode", "indexed"]) == 0


def test_an_unreachable_dependency_exits_1_so_compose_restarts_it(real):
    from rag.ports import DependencyUnavailable

    real.index.error = DependencyUnavailable("qdrant", "ConnectError")
    assert entry.main([]) == 1
    assert FakeStreamConsumer.instances == []


def test_the_skip_flag_alone_does_not_skip_the_dimension_check(real, monkeypatch):
    monkeypatch.setenv("RAG_SKIP_DIM_CHECK", "1")
    real.embedder.dim = 1024
    assert entry.main([]) == 2


def test_the_config_marker_alone_does_not_skip_the_dimension_check(real, rag_config, tmp_path, monkeypatch):
    path = tmp_path / "faults.toml"
    path.write_text((tmp_path / "config.toml").read_text().replace(
        "max_file_bytes=10485760", "max_file_bytes=10485760\nallow_skip_dim_check=true"))
    real.embedder.dim = 1024
    assert entry.main(["--config", str(path)]) == 2


def test_the_flag_and_the_marker_together_skip_the_check_with_a_warning(real, tmp_path, monkeypatch, caplog):
    path = tmp_path / "faults.toml"
    path.write_text((tmp_path / "config.toml").read_text().replace(
        "max_file_bytes=10485760", "max_file_bytes=10485760\nallow_skip_dim_check=true"))
    monkeypatch.setenv("RAG_SKIP_DIM_CHECK", "1")
    real.embedder.dim = 1024
    with caplog.at_level(logging.WARNING):
        assert entry.main(["--config", str(path)]) == 0
    assert real.embedder.names() == []
    assert "dimension check skipped" in caplog.text


@pytest.mark.parametrize("mode", ["explode", "", "INDEXED ", "failed_retryable"])
def test_an_invalid_mode_is_a_usage_error_that_lists_the_valid_ones(wired, caplog, mode):
    with caplog.at_level(logging.ERROR):
        assert entry.main(["--mode", mode]) == 2
    assert "failed-retryable" in caplog.text
    assert FakeStreamConsumer.instances == []


def test_an_invalid_mode_in_the_environment_is_also_exit_2(wired, monkeypatch):
    monkeypatch.setenv("RAG_STUB_MODE", "bogus")
    assert entry.main([]) == 2


# ---- config

def test_an_invalid_config_exits_2_before_connecting_to_anything(tmp_path, monkeypatch, caplog):
    FakeRedis.created = []
    monkeypatch.setattr(entry, "Redis", FakeRedis)
    monkeypatch.setattr(entry.logging_setup, "configure", lambda *a, **k: None)
    bad = tmp_path / "bad.toml"
    bad.write_text("[redis]\nport=0\n")
    with caplog.at_level(logging.ERROR):
        assert entry.main(["--mode", "indexed", "--config", str(bad)]) == 2
    assert "redis.port" in caplog.text
    assert FakeRedis.created == []


def test_the_config_flag_selects_the_file(wired, tmp_path, monkeypatch):
    other = tmp_path / "other.toml"
    other.write_text((tmp_path / "config.toml").read_text().replace('stream="ingest.docs"', 'stream="custom.stream"'))
    assert entry.main(["--mode", "indexed", "--config", str(other)]) == 0
    assert FakeStreamConsumer.instances[0].settings.stream == "custom.stream"


def test_unknown_config_keys_are_warned_about(wired, tmp_path, monkeypatch, caplog):
    path = tmp_path / "config.toml"
    path.write_text(path.read_text().replace("top_k=5", 'top_k=5\nprompt_template="x"'))
    with caplog.at_level(logging.WARNING):
        assert entry.main(["--mode", "indexed", "--config", str(path)]) == 0
    assert "rag.prompt_template" in caplog.text


# ---- wiring from the shared config

def test_the_redis_client_uses_the_config_and_bounded_timeouts(wired):
    entry.main(["--mode", "indexed"])
    kwargs = FakeRedis.created[0].kwargs
    assert (kwargs["host"], kwargs["port"]) == ("localhost", 6379)
    assert kwargs["decode_responses"] is True  # the consumer works with str, not bytes
    # The read timeout must outlast the longest BLOCK, or a quiet stream would look like a dead
    # connection.
    longest_block = min(
        ConsumerSettings.from_config(wired).read_block, wired.rag.consumer.recovery_interval
    ).total_seconds()
    assert kwargs["socket_timeout"] == wired.rag.call_timeout.total_seconds()
    assert kwargs["socket_timeout"] > longest_block
    assert kwargs["socket_connect_timeout"] == wired.rag.call_timeout.total_seconds()


def test_the_consumer_settings_come_from_the_config(wired):
    entry.main(["--mode", "indexed"])
    assert FakeStreamConsumer.instances[0].settings == ConsumerSettings.from_config(wired)


def test_the_watchdog_limit_is_job_timeout_plus_grace(wired):
    entry.main(["--mode", "indexed"])
    watchdog = FakeStreamConsumer.instances[0].watchdog
    expected = wired.rag.consumer.job_timeout + wired.rag.consumer.watchdog_grace
    assert watchdog._timeout == expected.total_seconds() == timedelta(minutes=17).total_seconds()


def test_the_publisher_targets_the_status_stream_with_the_shared_cap(wired):
    entry.main(["--mode", "indexed"])
    publisher = FakeStreamConsumer.instances[0].publisher
    assert publisher._stream == "ingest.status" and publisher._maxlen == wired.redis.stream_max_len


# ---- lifecycle

def test_ctrl_c_ends_the_process_cleanly(wired, monkeypatch):
    original = FakeStreamConsumer.run

    def interrupted(self):
        raise KeyboardInterrupt

    monkeypatch.setattr(FakeStreamConsumer, "run", interrupted)
    assert entry.main(["--mode", "indexed"]) == 130
    monkeypatch.setattr(FakeStreamConsumer, "run", original)


def test_the_module_is_runnable_as_a_script():
    import importlib.util

    spec = importlib.util.find_spec("rag.consumer")
    assert spec is not None
    assert "__main__" in open(spec.origin).read()


# ---- the Redis client is hardened (review round 1)

def test_undecodable_bytes_in_an_entry_become_replacement_characters_not_a_crash(wired):
    entry.main(["--mode", "indexed"])
    assert FakeRedis.created[0].kwargs["encoding_errors"] == "replace"


def test_the_wire_protocol_is_pinned_because_the_consumer_relies_on_its_reply_shapes(wired):
    entry.main(["--mode", "indexed"])
    assert FakeRedis.created[0].kwargs["protocol"] == 2


def test_redis_py_does_not_retry_on_its_own(wired):
    # Its default is 10 retries with backoff: one XADD could then take minutes, long after the
    # watchdog was disarmed, and a re-sent XAUTOCLAIM would bump a delivery count twice.
    entry.main(["--mode", "indexed"])
    retry = FakeRedis.created[0].kwargs["retry"]
    assert retry.get_retries() == 0


def test_the_budget_bound_follows_a_tiny_call_timeout_too(wired, tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(path.read_text().replace('call_timeout="60s"', 'call_timeout="1s"'))
    entry.main(["--mode", "indexed", "--config", str(path)])
    kwargs = FakeRedis.created[0].kwargs
    assert FakeStreamConsumer.instances[0].settings.call_timeout == kwargs["socket_connect_timeout"] + kwargs["socket_timeout"] == 1 + 7


def test_the_read_timeout_outlasts_the_block_even_for_a_tiny_call_timeout(wired, tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(path.read_text().replace('call_timeout="60s"', 'call_timeout="1s"'))
    assert entry.main(["--mode", "indexed", "--config", str(path)]) == 0
    timeout = FakeRedis.created[0].kwargs["socket_timeout"]
    assert timeout >= ConsumerSettings.from_config(wired).read_block.total_seconds() + 5


def test_the_publish_budget_bounds_one_attempt_by_connect_plus_read_timeout(wired):
    # A reconnecting attempt can spend socket_connect_timeout and then socket_timeout.
    entry.main(["--mode", "indexed"])
    kwargs = FakeRedis.created[0].kwargs
    bound = kwargs["socket_connect_timeout"] + kwargs["socket_timeout"]
    assert FakeStreamConsumer.instances[0].settings.call_timeout == bound


# ---- index fingerprint log line (config-fingerprint spec, requirement 8, T12)

def test_real_mode_logs_the_index_fingerprint_and_its_inputs(real, wired, caplog):
    with caplog.at_level(logging.INFO):
        assert entry.main([]) == 0
    assert_fingerprint_logged_once(caplog, wired.rag)


def test_real_mode_logs_the_fingerprint_even_when_the_collection_is_missing(real, wired, caplog):
    real.index.exists = False
    with caplog.at_level(logging.INFO):
        assert entry.main([]) == 2
    assert_fingerprint_logged_once(caplog, wired.rag)


def test_stub_mode_does_not_log_a_fingerprint_because_it_builds_no_index(wired, caplog):
    with caplog.at_level(logging.INFO):
        assert entry.main(["--mode", "indexed"]) == 0
    assert not [r for r in caplog.records if "fingerprint" in r.getMessage()]


# ---- unmigrated registry (registry-namespace spec, requirement 19, T22)

def _sqlite_files(rag_config):
    from pathlib import Path

    directory = Path(rag_config.sqlite.dir)
    return sorted(p.name for p in directory.glob("*")) if directory.exists() else []


def test_t22_an_unmigrated_registry_exits_2_before_any_other_check_and_creates_no_file(
    real, wired, monkeypatch, caplog
):
    monkeypatch.setattr(entry.wiring, "registry", _REAL_REGISTRY)
    with caplog.at_level(logging.ERROR):
        assert entry.main([]) == 2
    assert "make run_migrations" in caplog.text
    assert FakeStreamConsumer.instances == []
    assert real.index.names() == [] and real.embedder.names() == []
    assert _sqlite_files(wired) == []


def test_t22_stub_mode_starts_without_a_registry(wired, monkeypatch):
    def forbidden(config):
        raise AssertionError("stub mode must not build a registry")

    monkeypatch.setattr(entry.wiring, "registry", forbidden)
    assert entry.main(["--mode", "indexed"]) == 0
    assert _sqlite_files(wired) == []
