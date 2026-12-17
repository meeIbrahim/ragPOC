"""Collections per namespace (spec collection-namespace.md). Unit forms run against FakeQdrantServer;
the (I) tests at the bottom run the same flows on a real Qdrant (make test-integration)."""

from __future__ import annotations

import dataclasses
import logging
import os
import uuid
from types import SimpleNamespace

import pytest
from qdrant_client.http.exceptions import UnexpectedResponse
from qdrant_client.models import Distance

from fakes import FakeQdrantServer
from migration.qdrant_collection_v1 import ensure_collections
from rag.core.fingerprint import collection_name
from rag.transport.status_event import Namespace
from support import REPO_ROOT, default_rag

LEGACY = "pdf-fixed"
USER = "pdf-fixed-c988179ffe06-user"
EVAL = "pdf-fixed-c988179ffe06-eval"
DIM = 2560


def rows(user: int = 0, eval_: int = 0):
    counts = {Namespace.USER: user, Namespace.EVAL: eval_}
    return lambda namespace: counts[namespace]


def server_with_legacy() -> FakeQdrantServer:
    server = FakeQdrantServer()
    server.add_collection(LEGACY, size=DIM)
    return server


def creates(server: FakeQdrantServer) -> list[str]:
    return [name for method, name in server.calls if method in ("create_collection", "update_collection_aliases")]


# ---- T5, unit form: a legacy collection becomes the user name through an alias

def test_t5_a_legacy_collection_gets_the_user_alias_and_eval_is_a_new_collection():
    server = server_with_legacy()
    ensure_collections(default_rag(), server, rows(user=2))
    assert server.aliases == {USER: LEGACY}
    assert set(server.collections) == {LEGACY, EVAL}
    assert creates(server) == [USER, EVAL]
    assert LEGACY not in creates(server)


# ---- T6, unit form: a fresh install gets two real collections and no alias

def test_t6_a_fresh_install_creates_two_collections_and_no_alias():
    server = FakeQdrantServer()
    ensure_collections(default_rag(), server, rows())
    assert set(server.collections) == {USER, EVAL}
    assert server.aliases == {}
    for found in server.collections.values():
        assert found.vectors.size == DIM and found.vectors.distance == Distance.COSINE


# ---- T7, unit form: a second run changes nothing

@pytest.mark.parametrize("legacy", [True, False], ids=["upgrade", "fresh"])
def test_t7_a_second_run_changes_nothing(legacy):
    server = server_with_legacy() if legacy else FakeQdrantServer()
    ensure_collections(default_rag(), server, rows())
    state = (dict(server.collections), dict(server.aliases))
    before = len(server.calls)
    ensure_collections(default_rag(), server, rows())
    assert (dict(server.collections), dict(server.aliases)) == state
    assert not [c for c in server.calls[before:] if c[0] in ("create_collection", "update_collection_aliases")]


def test_the_registry_is_not_read_when_both_names_exist():
    server = FakeQdrantServer()
    ensure_collections(default_rag(), server, rows())

    def explode(namespace):
        raise AssertionError("count_rows must only be called for a name that does not resolve")

    ensure_collections(default_rag(), server, explode)


# ---- T8: another fingerprint never inherits the legacy collection

def test_t8_another_fingerprint_gets_new_empty_collections_and_no_alias():
    rag = dataclasses.replace(default_rag(), chunk_size=2000)
    server = server_with_legacy()
    ensure_collections(rag, server, rows())
    user, eval_ = (collection_name(rag, ns) for ns in (Namespace.USER, Namespace.EVAL))
    assert server.aliases == {}
    assert set(server.collections) == {LEGACY, user, eval_}
    assert user != USER


# ---- T9 / T11: rows without a collection are a loss, not a reason to create an empty one

def test_t9_user_rows_without_any_user_collection_fail_with_both_repairs():
    server = FakeQdrantServer()
    with pytest.raises(RuntimeError) as excinfo:
        ensure_collections(default_rag(), server, rows(user=7))
    message = str(excinfo.value)
    assert USER in message and "7" in message
    assert "restore" in message.lower()
    assert 'make reset_index ARGS="--namespace user --yes"' in message and "make run_migrations" in message
    assert USER not in server.collections and USER not in server.aliases
    assert creates(server) == []


def test_t11_eval_rows_without_an_eval_collection_fail():
    server = FakeQdrantServer()
    server.add_collection(USER, size=DIM)
    with pytest.raises(RuntimeError) as excinfo:
        ensure_collections(default_rag(), server, rows(eval_=3))
    assert EVAL in str(excinfo.value) and "3" in str(excinfo.value)
    assert EVAL not in server.collections


# ---- T12: a legacy collection that does not match is never aliased

@pytest.mark.parametrize("size,distance", [(1024, Distance.COSINE), (DIM, Distance.DOT)], ids=["size", "distance"])
def test_t12_a_mismatching_legacy_collection_fails_and_creates_no_alias(size, distance):
    server = FakeQdrantServer()
    server.add_collection(LEGACY, size=size, distance=distance)
    with pytest.raises(RuntimeError):
        ensure_collections(default_rag(), server, rows(user=1))
    assert server.aliases == {}
    assert USER not in server.collections


# ---- T13: losing a creation race is fine, any other error is not

@pytest.mark.parametrize("status", [409, 400])
def test_t13_a_creation_that_lost_the_race_validates_and_succeeds(status):
    server = FakeQdrantServer()
    server.before("create_collection", lambda: server.add_collection(USER, size=DIM))
    # The first creation (user) loses; status only changes what a real server would say.
    original = server.response
    server.response = lambda code: original(status if code == 409 else code)
    ensure_collections(default_rag(), server, rows())
    assert USER in server.collections and EVAL in server.collections


def test_t13_a_lost_race_to_a_mismatching_collection_still_fails():
    server = FakeQdrantServer()
    server.before("create_collection", lambda: server.add_collection(USER, size=1024))
    with pytest.raises(RuntimeError):
        ensure_collections(default_rag(), server, rows())


@pytest.mark.parametrize("status", [500, 403, 404])
def test_t13_any_other_creation_error_fails(status):
    server = FakeQdrantServer()
    server.fail_next("create_collection", FakeQdrantServer.response(status))
    with pytest.raises(UnexpectedResponse) as excinfo:
        ensure_collections(default_rag(), server, rows())
    assert excinfo.value.status_code == status


@pytest.mark.parametrize("status", [500, 403])
def test_t13_another_error_fails_even_when_the_name_exists_by_then(status):
    server = FakeQdrantServer()
    server.before("create_collection", lambda: server.add_collection(USER, size=DIM))
    server.fail_next("create_collection", FakeQdrantServer.response(status))
    with pytest.raises(UnexpectedResponse) as excinfo:
        ensure_collections(default_rag(), server, rows())
    assert excinfo.value.status_code == status


def test_t13_a_409_for_a_name_that_still_does_not_resolve_raises_the_original_error():
    server = FakeQdrantServer()
    server.fail_next("create_collection", FakeQdrantServer.response(409))
    with pytest.raises(UnexpectedResponse) as excinfo:
        ensure_collections(default_rag(), server, rows())
    assert excinfo.value.status_code == 409


def test_t13_a_lost_alias_race_validates_and_succeeds():
    server = server_with_legacy()
    server.before("update_collection_aliases", lambda: server.aliases.update({USER: LEGACY}))
    server.fail_next("update_collection_aliases", FakeQdrantServer.response(409))
    ensure_collections(default_rag(), server, rows(user=1))
    assert server.aliases == {USER: LEGACY}


# ---- T14: a failed alias step leaves a state the next run completes

def test_t14_a_failed_alias_step_is_repaired_by_the_next_run():
    server = server_with_legacy()
    server.fail_next("update_collection_aliases", FakeQdrantServer.response(500))
    with pytest.raises(UnexpectedResponse):
        ensure_collections(default_rag(), server, rows(user=2))
    assert USER not in server.aliases and USER not in server.collections
    ensure_collections(default_rag(), server, rows(user=2))
    assert server.aliases == {USER: LEGACY}
    assert EVAL in server.collections


# ---- T15: a real user collection beside a legacy one is kept, with a warning

def test_t15_a_real_user_collection_beside_a_legacy_one_warns_and_changes_nothing(caplog):
    server = server_with_legacy()
    server.add_collection(USER, size=DIM)
    server.add_collection(EVAL, size=DIM)
    with caplog.at_level(logging.WARNING, logger="migration.qdrant_collection_v1"):
        ensure_collections(default_rag(), server, rows(user=1))
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert USER in warnings[0].getMessage() and LEGACY in warnings[0].getMessage()
    assert server.aliases == {}
    assert creates(server) == []


def test_an_existing_alias_to_the_legacy_collection_does_not_warn(caplog):
    server = server_with_legacy()
    ensure_collections(default_rag(), server, rows(user=1))
    with caplog.at_level(logging.WARNING, logger="migration.qdrant_collection_v1"):
        ensure_collections(default_rag(), server, rows(user=1))
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_each_namespace_logs_one_info_line(caplog):
    server = server_with_legacy()
    with caplog.at_level(logging.INFO, logger="migration.qdrant_collection_v1"):
        ensure_collections(default_rag(), server, rows(user=1))
    text = [r.getMessage() for r in caplog.records]
    assert sum(USER in line for line in text) == 1 and sum(EVAL in line for line in text) == 1
    assert any("aliased" in line and LEGACY in line for line in text)
    assert any("created" in line and EVAL in line for line in text)


# ---- payload index on both names (T5-T7, unit form)

def run_payload_index(server, monkeypatch):
    from migration.qdrant_payload_index_v2 import QdrantPayloadIndex
    from rag.core import config_reader

    # deploy/config.compose.toml is the default recipe, so its names are USER and EVAL.
    monkeypatch.setenv("RAG_CONFIG", str(REPO_ROOT / "deploy" / "config.compose.toml"))
    config_reader.get_config.cache_clear()
    try:
        QdrantPayloadIndex(server).run()
    finally:
        config_reader.get_config.cache_clear()


def test_the_payload_index_is_ensured_on_both_names_and_reaches_the_alias_target(monkeypatch):
    server = server_with_legacy()
    ensure_collections(default_rag(), server, rows(user=1))
    run_payload_index(server, monkeypatch)
    assert "hash" in server.collections[LEGACY].payload_schema  # through the alias
    assert "hash" in server.collections[EVAL].payload_schema
    run_payload_index(server, monkeypatch)  # a second run changes nothing
    assert [c for c in server.calls if c[0] == "create_payload_index"] == [
        ("create_payload_index", USER),
        ("create_payload_index", EVAL),
    ]


# ---- (I) the same flows on a real Qdrant (make test-integration; unique prefix per test)

from qdrant_client import QdrantClient, models

from migration.qdrant_collection_v1 import QdrantCollection
from migration.qdrant_payload_index_v2 import QdrantPayloadIndex
from rag.adapters.qdrant_index import QdrantIndex
from rag.core import config_reader
from rag.ports import Point

HASH = "a" * 64


@pytest.fixture
def real(monkeypatch, tmp_path):
    url = os.environ.get("QDRANT_URL")
    if not url:
        pytest.skip("set QDRANT_URL (a throwaway Qdrant: the test creates and deletes collections)")
    client = QdrantClient(url=url)
    try:
        client.get_collections()
    except Exception:
        pytest.skip(f"Qdrant is not reachable at {url}")
    prefix = f"cn-test-{uuid.uuid4().hex[:10]}"
    config = (REPO_ROOT / "deploy" / "config.compose.toml").read_text()
    for old, new in (
        ('collection_prefix="pdf-fixed"', f'collection_prefix="{prefix}"'),
        ('dir="/data/rag"', f'dir="{tmp_path}"'),
        ('url="http://qdrant:6333"', f'url="{url}"'),
    ):
        assert old in config
        config = config.replace(old, new, 1)
    path = tmp_path / "config.toml"
    path.write_text(config)
    monkeypatch.setenv("RAG_CONFIG", str(path))
    config_reader.get_config.cache_clear()
    rag = dataclasses.replace(default_rag(), collection_prefix=prefix)
    try:
        yield SimpleNamespace(client=client, rag=rag, prefix=prefix)
    finally:
        config_reader.get_config.cache_clear()
        # Collections first: deleting a collection also deletes its alias.
        for found in client.get_collections().collections:
            if found.name.startswith(prefix):
                client.delete_collection(found.name)
        client.close()


def vector(seed: float) -> list[float]:
    return [seed] + [0.0] * (DIM - 1)


def names(real) -> tuple[str, str]:
    return collection_name(real.rag, Namespace.USER), collection_name(real.rag, Namespace.EVAL)


def migrate(real, user_rows=0, eval_rows=0) -> None:
    QdrantCollection(real.client, count_rows=rows(user_rows, eval_rows)).run()
    QdrantPayloadIndex(real.client).run()


def make_legacy(real, points=2) -> None:
    real.client.create_collection(
        real.prefix, vectors_config=models.VectorParams(size=DIM, distance=models.Distance.COSINE)
    )
    real.client.create_payload_index(real.prefix, "hash", models.PayloadSchemaType.KEYWORD, wait=True)
    QdrantIndex(real.client, collection=real.prefix).upsert(
        [Point(HASH, "guide.pdf", i, f"chunk {i}", vector(1.0 + i)) for i in range(points)]
    )


def state(real) -> dict:
    return {
        "collections": sorted(c.name for c in real.client.get_collections().collections if c.name.startswith(real.prefix)),
        "aliases": sorted((a.alias_name, a.collection_name) for a in real.client.get_aliases().aliases if a.alias_name.startswith(real.prefix)),
    }


@pytest.mark.integration
def test_t5_real_a_legacy_collection_is_served_through_the_user_alias(real):
    user, eval_ = names(real)
    make_legacy(real)
    before = real.client.count(real.prefix).count
    migrate(real, user_rows=1)
    assert state(real)["aliases"] == [(user, real.prefix)]
    assert real.client.count(user).count == before == 2
    assert [h.text for h in QdrantIndex(real.client, collection=user).search(vector(1.0), 5, 0.0, [HASH])] != []
    assert real.client.count(real.prefix).count == before
    assert real.client.count(eval_).count == 0
    assert eval_ in state(real)["collections"] and user not in state(real)["collections"]


@pytest.mark.integration
def test_t6_real_a_fresh_install_has_two_collections_with_the_hash_index_and_no_alias(real):
    user, eval_ = names(real)
    migrate(real)
    assert state(real) == {"collections": sorted([user, eval_]), "aliases": []}
    for name in (user, eval_):
        assert real.client.get_collection(name).payload_schema["hash"].data_type == models.PayloadSchemaType.KEYWORD


@pytest.mark.integration
@pytest.mark.parametrize("legacy", [True, False], ids=["upgrade", "fresh"])
def test_t7_real_a_second_run_changes_nothing(real, legacy):
    user, _ = names(real)
    if legacy:
        make_legacy(real)
    migrate(real, user_rows=1 if legacy else 0)
    first = state(real)
    migrate(real, user_rows=1 if legacy else 0)
    assert state(real) == first
    assert real.client.get_collection(user).payload_schema["hash"].data_type == models.PayloadSchemaType.KEYWORD


@pytest.mark.integration
def test_t16_real_the_same_hash_in_user_and_eval_stays_apart(real):
    user, eval_ = names(real)
    migrate(real)
    users, evals = QdrantIndex(real.client, collection=user), QdrantIndex(real.client, collection=eval_)
    users.upsert([Point(HASH, "a.pdf", 0, "user text", vector(1.0))])
    evals.upsert([Point(HASH, "a.pdf", 0, "eval text", vector(1.0))])
    assert [h.text for h in users.search(vector(1.0), 5, 0.0, [HASH])] == ["user text"]
    assert [h.text for h in evals.search(vector(1.0), 5, 0.0, [HASH])] == ["eval text"]
    evals.delete_by_hash(HASH)
    assert evals.count() == 0
    assert [h.text for h in users.search(vector(1.0), 5, 0.0, [HASH])] == ["user text"]


@pytest.mark.integration
def test_t17_real_the_same_hash_under_two_fingerprints_keeps_both_point_sets(real):
    other = dataclasses.replace(real.rag, chunk_size=real.rag.chunk_size + 1)
    one = collection_name(real.rag, Namespace.USER)
    two = collection_name(other, Namespace.USER)
    assert one != two
    for name in (one, two):
        real.client.create_collection(name, vectors_config=models.VectorParams(size=DIM, distance=models.Distance.COSINE))
    first, second = QdrantIndex(real.client, collection=one), QdrantIndex(real.client, collection=two)
    first.upsert([Point(HASH, "a.pdf", 0, "recipe one", vector(1.0))])
    second.upsert([Point(HASH, "a.pdf", 0, "recipe two", vector(1.0))])
    assert [h.text for h in first.search(vector(1.0), 5, 0.0, [])] == ["recipe one"]
    assert [h.text for h in second.search(vector(1.0), 5, 0.0, [])] == ["recipe two"]


# ---- T10: the repair after lost Qdrant data, over a real SQLite registry

def test_t10_lost_collections_are_repaired_by_reset_index_and_another_run(rag_config, monkeypatch, capsys):
    from datetime import UTC, datetime

    from fakes import FakeIndex
    from migration.sqlite_registry_v2 import migrate_registry
    from rag.adapters.sqlite_index_registry import SqliteIndexRegistry
    from rag.core.fingerprint import index_name
    from rag.ports import IndexedDocument
    from rag.tools import reset_index

    migrate_registry(rag_config.rag, rag_config.sqlite.dir)
    registry = SqliteIndexRegistry(index_name(rag_config.rag), rag_config.sqlite.dir)
    registry.register(IndexedDocument(HASH, Namespace.USER, "guide.pdf", "aa/bb/" + HASH, 3, datetime.now(UTC)))
    server = FakeQdrantServer()
    user = collection_name(rag_config.rag, Namespace.USER)

    with pytest.raises(RuntimeError, match="--namespace user --yes") as excinfo:
        QdrantCollection(server).run()
    assert user in str(excinfo.value) and server.collections == {}

    # The collection is missing, so reset_index must still clear the rows.
    monkeypatch.setattr(reset_index.wiring, "index", lambda config, namespace: FakeIndex(exists=False))
    assert reset_index.main(["--namespace", "user", "--yes"]) == 0
    assert registry.count(Namespace.USER) == 0
    capsys.readouterr()

    QdrantCollection(server).run()
    assert user in server.collections and collection_name(rag_config.rag, Namespace.EVAL) in server.collections
