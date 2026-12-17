"""R8b `python -m rag.tools.reset_index`: dry run without --yes, clear with it (spec D10, E25)."""

from pathlib import Path

import pytest

from fakes import FakeIndex, FakeRegistry
from rag.ports import Point
from rag.transport.status_event import Namespace
from rag.tools import reset_index


def filled():
    index = FakeIndex()
    index.upsert([Point("a" * 64, "f.md", i, "t", [0.1]) for i in range(3)])
    registry = FakeRegistry(["a" * 64])
    index.calls.clear()
    registry.calls.clear()
    return index, registry


def test_without_yes_it_reports_and_deletes_nothing_E25(capsys):
    index, registry = filled()
    assert reset_index.run(index, registry, collection="pdf-fixed", namespace=Namespace.USER, yes=False) == 1
    out = capsys.readouterr().out
    assert "3 points" in out and "1 user indexed_documents rows" in out and "--yes" in out
    assert "clear" not in index.names() and "clear" not in registry.names()


def test_with_yes_it_clears_both(capsys):
    index, registry = filled()
    assert reset_index.run(index, registry, collection="pdf-fixed", namespace=Namespace.USER, yes=True) == 0
    assert index.count() == 0 and registry.count(Namespace.USER) == 0
    assert "deleted 3 points" in capsys.readouterr().out


def test_the_registry_rows_go_before_the_points():
    # A crash in between then leaves points without a row, which the next ingest of that document
    # replaces (delete-by-hash). The reverse order could leave rows that skip ingest for documents
    # whose points are gone.
    index, registry = filled()
    order = []
    index.clear = lambda: order.append("points")
    registry.clear = lambda namespace: order.append("rows")
    reset_index.run(index, registry, collection="pdf-fixed", namespace=Namespace.USER, yes=True)
    assert order == ["rows", "points"]


def test_a_missing_collection_still_clears_the_registry(capsys):
    # After a collection drop (embedding_dim change) the rows would make every re-ingest skip.
    index, registry = filled()
    index.exists = False
    assert reset_index.run(index, registry, collection="pdf-fixed", namespace=Namespace.USER, yes=True) == 0
    assert registry.count(Namespace.USER) == 0
    assert "count" not in index.names() and "clear" not in index.names()
    assert "does not exist" in capsys.readouterr().out


def test_t23_an_unmigrated_registry_exits_2_names_the_fix_and_creates_no_file(rag_config, monkeypatch, capsys):
    index = FakeIndex()
    monkeypatch.setattr(reset_index.wiring, "index", lambda config, namespace: index)
    assert reset_index.main(["--namespace", "user", "--yes"]) == 2
    assert "make run_migrations" in capsys.readouterr().err
    assert index.calls == []
    directory = Path(rag_config.sqlite.dir)
    assert not directory.exists() or list(directory.glob("*")) == []


def test_t21_it_clears_only_the_requested_namespace(rag_config, monkeypatch, capsys):
    from rag.core.fingerprint import collection_name
    from migration.sqlite_registry_v2 import migrate_registry

    migrate_registry(rag_config.rag, rag_config.sqlite.dir)
    indexes = {Namespace.USER: FakeIndex(), Namespace.EVAL: FakeIndex()}
    for index in indexes.values():
        index.upsert([Point("a" * 64, "f.md", 0, "t", [0.1])])
    requested = []

    def index_for(config, namespace):
        requested.append(namespace)
        return indexes[namespace]

    monkeypatch.setattr(reset_index.wiring, "index", index_for)
    assert reset_index.main(["--namespace", "eval", "--yes"]) == 0
    assert indexes[Namespace.EVAL].count() == 0
    assert indexes[Namespace.USER].count() == 1
    assert requested == [Namespace.EVAL]
    out = capsys.readouterr().out
    assert repr(collection_name(rag_config.rag, Namespace.EVAL)) in out and "eval" in out


def test_t6_the_namespace_is_required_and_checked_before_anything_is_touched(rag_config, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("nothing is read or deleted on a usage error")

    monkeypatch.setattr(reset_index.wiring, "index", forbidden)
    monkeypatch.setattr(reset_index.wiring, "registry", forbidden)
    for argv in (["--yes"], [], ["--namespace", "Eval", "--yes"], ["--namespace", "all", "--yes"]):
        with pytest.raises(SystemExit) as exit_info:
            reset_index.main(argv)
        assert exit_info.value.code == 2


def test_t7_eval_clears_only_eval_rows_and_points():
    user_index, eval_index = FakeIndex(), FakeIndex()
    user_index.upsert([Point("a" * 64, "f.md", 0, "t", [0.1])])
    eval_index.upsert([Point("b" * 64, "g.md", 0, "t", [0.1])])
    registry = FakeRegistry(["a" * 64])
    registry.rows[("b" * 64, Namespace.EVAL)] = None
    registry.calls.clear()
    assert reset_index.run(eval_index, registry, collection="c-eval", namespace=Namespace.EVAL, yes=True) == 0
    assert eval_index.count() == 0 and registry.count(Namespace.EVAL) == 0
    assert user_index.count() == 1 and registry.count(Namespace.USER) == 1
    assert [args for name, args in registry.calls if name == "clear"] == [(Namespace.EVAL,)]


def test_t8_messages_name_the_namespace_and_the_collection(capsys):
    index, registry = filled()
    registry.rows[("c" * 64, Namespace.EVAL)] = None
    reset_index.run(index, registry, collection="pdf-fixed-c988179ffe06-eval", namespace=Namespace.EVAL, yes=False)
    dry = capsys.readouterr().out
    assert "'pdf-fixed-c988179ffe06-eval'" in dry and "1 eval indexed_documents rows" in dry
    reset_index.run(index, registry, collection="pdf-fixed-c988179ffe06-eval", namespace=Namespace.EVAL, yes=True)
    done = capsys.readouterr().out
    assert "'pdf-fixed-c988179ffe06-eval'" in done and "eval indexed_documents rows" in done


def test_t9_the_real_registry_drops_failure_rows_of_that_namespace_only(rag_config):
    from migration.sqlite_registry_v2 import migrate_registry
    from rag.adapters.sqlite_index_registry import SqliteIndexRegistry
    from rag.core.fingerprint import index_name
    from datetime import UTC, datetime

    from rag.ports import IngestFailure
    from rag.transport.status_event import Reason

    migrate_registry(rag_config.rag, rag_config.sqlite.dir)
    registry = SqliteIndexRegistry(index_name(rag_config.rag), rag_config.sqlite.dir)
    digest = "d" * 64
    for namespace in Namespace:
        registry.record_failure(IngestFailure(digest, namespace, 1, Reason.JOB_TIMEOUT, True, datetime(2026, 12, 17, tzinfo=UTC)))
    reset_index.run(FakeIndex(exists=False), registry, collection="c-eval", namespace=Namespace.EVAL, yes=True)
    assert registry.failure(digest, Namespace.EVAL) is None
    assert registry.failure(digest, Namespace.USER) is not None
