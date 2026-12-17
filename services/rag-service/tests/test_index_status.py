"""IndexStatusService and SqliteRegistryReader (spec retrieve-index-status.md, T9-T16)."""

import sqlite3
from datetime import UTC, datetime

import pytest

from fakes import FakeRegistryReader
from migration.sqlite_registry_v2 import migrate_registry
from rag.adapters import sqlite_index_registry
from rag.adapters.sqlite_index_registry import SqliteIndexRegistry, SqliteRegistryReader
from rag.core.fingerprint import index_name
from rag.ports import DependencyUnavailable, DocumentState, DocumentStatus, IndexedDocument, IngestFailure
from rag.query.index_status import IndexStatusResult, IndexStatusService
from rag.query.service import InvalidQuery, QueryUnavailable
from rag.transport.status_event import Namespace, Reason

H1, H2, H3 = "a" * 64, "b" * 64, "c" * 64
USER, EVAL = Namespace.USER, Namespace.EVAL
NOW = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)


def indexed(hash, namespace=EVAL):
    return IndexedDocument(hash, namespace, "guide.pdf", f"aa/bb/{hash}", 3, NOW)


def failed(hash, namespace=EVAL, attempts=2, reason=Reason.CORRUPT_FILE, retryable=False):
    return IngestFailure(hash, namespace, attempts, reason, retryable, NOW)


@pytest.fixture
def writer(rag_config):
    migrate_registry(rag_config.rag, rag_config.sqlite.dir)
    return SqliteIndexRegistry(index_name(rag_config.rag), rag_config.sqlite.dir)


@pytest.fixture
def reader(rag_config, writer):
    return SqliteRegistryReader(index_name(rag_config.rag), rag_config.sqlite.dir)


# ---- SqliteRegistryReader against a real file (T9, T10, T14-T16)

def test_t9_a_success_row_is_indexed_and_wins_over_a_failure_row(reader, writer):
    writer.register(indexed(H1))
    writer.register(indexed(H2))
    writer.record_failure(failed(H2, attempts=1, reason=Reason.JOB_TIMEOUT, retryable=True))
    assert reader.states(EVAL, [H1, H2]) == [
        DocumentState(H1, DocumentStatus.INDEXED),
        DocumentState(H2, DocumentStatus.INDEXED),
    ]


def test_t9_a_failure_row_alone_is_failed_with_its_attempts_reason_and_retryable(reader, writer):
    writer.record_failure(failed(H1, attempts=3, reason=Reason.DEPENDENCY_UNAVAILABLE, retryable=True))
    assert reader.states(EVAL, [H1]) == [
        DocumentState(H1, DocumentStatus.FAILED, attempts=3, reason=Reason.DEPENDENCY_UNAVAILABLE, retryable=True)
    ]


def test_t9_neither_row_is_not_indexed(reader):
    assert reader.states(EVAL, [H1]) == [DocumentState(H1, DocumentStatus.NOT_INDEXED)]


def test_t10_order_and_duplicates_are_kept_and_the_namespace_matters(reader, writer):
    writer.register(indexed(H1, USER))
    writer.register(indexed(H2, EVAL))
    writer.record_failure(failed(H3, USER))
    assert [s.status for s in reader.states(EVAL, [H2, H1, H2, "", H3])] == [
        DocumentStatus.INDEXED,
        DocumentStatus.NOT_INDEXED,  # indexed in user only
        DocumentStatus.INDEXED,
        DocumentStatus.NOT_INDEXED,  # an empty hash is simply unknown
        DocumentStatus.NOT_INDEXED,  # failed in user only
    ]
    assert [s.hash for s in reader.states(EVAL, [H2, H1, H2])] == [H2, H1, H2]
    assert [s.status for s in reader.states(USER, [H1, H3])] == [DocumentStatus.INDEXED, DocumentStatus.FAILED]


def test_t14_a_non_retryable_poison_record_comes_back_as_written(reader, writer):
    writer.record_failure(failed(H1, attempts=3, reason=Reason.POISON_MESSAGE, retryable=False))
    (state,) = reader.states(EVAL, [H1])
    assert (state.status, state.attempts, state.reason, state.retryable) == (
        DocumentStatus.FAILED, 3, Reason.POISON_MESSAGE, False,
    )


def test_t15_a_missing_file_is_unavailable_and_nothing_is_created(rag_config):
    reader = SqliteRegistryReader(index_name(rag_config.rag), rag_config.sqlite.dir)
    with pytest.raises(DependencyUnavailable) as excinfo:
        reader.states(EVAL, [H1])
    assert excinfo.value.service == "registry"
    assert H1 not in str(excinfo.value)
    assert not reader.path.exists()
    assert not reader.path.parent.exists()


def test_t15_an_unreadable_file_is_unavailable_without_the_hashes(reader):
    reader.path.write_bytes(b"this is not a sqlite database" * 100)
    with pytest.raises(DependencyUnavailable) as excinfo:
        reader.states(EVAL, [H1])
    assert H1 not in str(excinfo.value)


def test_an_unknown_reason_in_the_file_is_unavailable_not_a_crash(reader, writer):
    writer.record_failure(failed(H1))
    conn = sqlite3.connect(reader.path)
    conn.execute("UPDATE ingest_failures SET reason = 'FROM_THE_FUTURE'")
    conn.commit()
    conn.close()
    with pytest.raises(DependencyUnavailable) as excinfo:
        reader.states(EVAL, [H1])
    assert "FROM_THE_FUTURE" not in str(excinfo.value) and H1 not in str(excinfo.value)


def test_the_reader_has_no_way_to_write(reader):
    assert not any(hasattr(reader, name) for name in ("register", "record_failure", "clear"))


def test_t16_one_connection_per_call_whatever_the_number_of_hashes(reader, writer, monkeypatch):
    writer.register(indexed(H1))
    connects = []
    real_connect = sqlite3.connect

    def counting(*args, **kwargs):
        connects.append(args[0])
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(sqlite_index_registry.sqlite3, "connect", counting)
    reader.states(EVAL, [H1])
    assert len(connects) == 1
    connects.clear()
    reader.states(EVAL, [H1, H2, H3, H1, H2])
    assert len(connects) == 1
    assert "mode=ro" in connects[0]


def test_is_migrated_is_read_only_and_follows_the_schema_version(rag_config, writer):
    reader = SqliteRegistryReader(index_name(rag_config.rag), rag_config.sqlite.dir)
    assert reader.is_migrated() is True
    missing = SqliteRegistryReader("nope", rag_config.sqlite.dir)
    assert missing.is_migrated() is False
    assert not missing.path.exists()


# ---- IndexStatusService with a fake reader (T11-T13)

FINGERPRINT = "c988179ffe06"


def service(reader=None, max_hashes=100):
    reader = reader or FakeRegistryReader()
    return IndexStatusService(reader, FINGERPRINT, max_hashes), reader


def test_the_service_returns_the_fingerprint_and_the_readers_states_in_order():
    reader = FakeRegistryReader({H1: DocumentState(H1, DocumentStatus.INDEXED)})
    svc, _ = service(reader)
    result = svc.status(EVAL, [H2, H1])
    assert result == IndexStatusResult(
        FINGERPRINT, [DocumentState(H2, DocumentStatus.NOT_INDEXED), DocumentState(H1, DocumentStatus.INDEXED)]
    )
    assert reader.calls == [("states", (EVAL, [H2, H1]))]


def test_t11_more_than_the_cap_is_invalid_and_the_registry_is_not_read():
    svc, reader = service(max_hashes=100)
    with pytest.raises(InvalidQuery, match="100"):
        svc.status(EVAL, [f"{i:064x}" for i in range(101)])
    assert reader.calls == []


def test_t11_exactly_the_cap_succeeds():
    svc, reader = service(max_hashes=100)
    result = svc.status(EVAL, [f"{i:064x}" for i in range(100)])
    assert len(result.documents) == 100
    assert len(reader.calls) == 1


def test_t12_an_empty_list_is_the_probe_and_does_not_read_the_registry():
    svc, reader = service()
    assert svc.status(EVAL, []) == IndexStatusResult(FINGERPRINT, [])
    assert reader.calls == []


def test_t13_a_registry_outage_is_unavailable_without_the_hashes():
    reader = FakeRegistryReader()
    reader.error = DependencyUnavailable("registry", "OperationalError")
    svc, _ = service(reader)
    with pytest.raises(QueryUnavailable) as excinfo:
        svc.status(EVAL, [H1])
    assert "registry" in str(excinfo.value) and H1 not in str(excinfo.value)
