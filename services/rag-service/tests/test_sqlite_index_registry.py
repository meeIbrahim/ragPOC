"""SqliteIndexRegistry against a real SQLite file with the v2 migration applied (spec
registry-namespace.md, T1-T11)."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from migration.sqlite_registry_v2 import migrate_registry
from rag.adapters.sqlite_index_registry import SqliteIndexRegistry
from rag.core.fingerprint import index_name
from rag.db.sqlite_manager import SQLiteManager
from rag.ports import IndexedDocument
from rag.transport.status_event import Namespace

H1, H2 = "a" * 64, "b" * 64
USER, EVAL = Namespace.USER, Namespace.EVAL


@pytest.fixture
def registry(rag_config):
    migrate_registry(rag_config.rag, rag_config.sqlite.dir)
    return SqliteIndexRegistry(index_name(rag_config.rag), rag_config.sqlite.dir)


def doc(hash=H1, namespace=USER, filename="guide.pdf", chunks=3, at=datetime(2026, 10, 23, 7, 0, tzinfo=UTC)):
    return IndexedDocument(hash, namespace, filename, f"aa/bb/{hash}", chunks, at)


def rows(rag_config):
    with SQLiteManager(index_name(rag_config.rag), rag_config.sqlite.dir) as conn:
        return conn.execute(
            "SELECT hash, namespace, filename, object_path, chunk_count, indexed_at "
            "FROM indexed_documents ORDER BY hash, namespace"
        ).fetchall()


def test_t1_a_user_row_is_not_an_eval_row(registry):
    assert registry.exists(H1, USER) is False
    registry.register(doc())
    assert registry.exists(H1, USER) is True
    assert registry.exists(H1, EVAL) is False
    assert registry.exists(H2, USER) is False


def test_t2_the_same_hash_in_both_namespaces_keeps_two_independent_rows(registry, rag_config):
    registry.register(doc(namespace=USER, filename="user.pdf", chunks=3))
    registry.register(doc(namespace=EVAL, filename="eval.pdf", chunks=9))
    assert registry.exists(H1, USER) and registry.exists(H1, EVAL)
    assert rows(rag_config) == [
        (H1, "eval", "eval.pdf", f"aa/bb/{H1}", 9, "2026-10-23T07:00:00+00:00"),
        (H1, "user", "user.pdf", f"aa/bb/{H1}", 3, "2026-10-23T07:00:00+00:00"),
    ]


def test_register_writes_every_column_with_utc_iso_time(registry, rag_config):
    registry.register(doc(at=datetime(2026, 10, 23, 12, 0, tzinfo=timezone(timedelta(hours=5)))))
    assert rows(rag_config) == [(H1, "user", "guide.pdf", f"aa/bb/{H1}", 3, "2026-10-23T07:00:00+00:00")]


def test_t3_a_second_register_for_the_same_hash_and_namespace_keeps_the_first_row(registry, rag_config):
    registry.register(doc(filename="first.pdf", chunks=3))
    registry.register(doc(filename="second.pdf", chunks=9))
    assert [(r[2], r[4]) for r in rows(rag_config)] == [("first.pdf", 3)]


def test_t4_count_and_clear_act_on_one_namespace_only(registry):
    registry.register(doc(H1, USER))
    registry.register(doc(H2, USER))
    registry.register(doc(H1, EVAL))
    assert (registry.count(USER), registry.count(EVAL)) == (2, 1)
    registry.clear(USER)
    assert (registry.count(USER), registry.count(EVAL)) == (0, 1)
    assert registry.exists(H1, USER) is False
    assert registry.exists(H1, EVAL) is True


def test_t11_a_naive_indexed_at_is_rejected(registry):
    with pytest.raises(ValueError):
        registry.register(doc(at=datetime(2026, 10, 23, 7, 0)))


def test_t20_wiring_registry_uses_the_migration_file(rag_config):
    from rag.core import wiring

    migrate_registry(rag_config.rag, rag_config.sqlite.dir)
    wiring.registry(rag_config).register(doc())
    assert rows(rag_config) == [(H1, "user", "guide.pdf", f"aa/bb/{H1}", 3, "2026-10-23T07:00:00+00:00")]
