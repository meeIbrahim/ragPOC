"""Collections per namespace (spec collection-namespace.md). Unit forms run against FakeQdrantServer;
the (I) tests at the bottom run the same flows on a real Qdrant (make test-integration)."""

from __future__ import annotations

import dataclasses
import logging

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
    assert creates(server) == [EVAL, USER] or creates(server) == [USER, EVAL]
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
    assert "make reset_index ARGS=--yes" in message and "make run_migrations" in message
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
