import dataclasses
import time

import grpc
import pytest
from conftest import service_config
from recipe_fake import Abort, FakeRecipe, Sleep, free_port

from analytics.config import Config, LintConfig, MatcherConfig, RecipeConfig
from analytics.generated import rag_pb2
from analytics.recipe_client import (
    DocumentState,
    Hit,
    IndexStatusResult,
    RecipeCallError,
    RecipeClient,
    RecipeProtocolError,
    RecipeUnreachable,
    clients_from_config,
)

RUN = service_config()["run"]
SLACK_S = 1.0  # scheduling slack on top of a deadline


def recipe_at(target: str, name: str = "A") -> RecipeConfig:
    return RecipeConfig(name=name, endpoint=target, stream="ingest.docs", stream_max_len=324000)


@pytest.fixture
def fake():
    recipe = FakeRecipe().start()
    yield recipe
    recipe.stop()


@pytest.fixture
def client(fake):
    with RecipeClient(recipe_at(fake.target), RUN) as recipe_client:
        yield recipe_client


def states(*entries: tuple[str, int, int, str, bool]) -> rag_pb2.IndexStatusResponse:
    return rag_pb2.IndexStatusResponse(
        fingerprint="fp-a",
        documents=[
            rag_pb2.DocumentState(hash=h, status=s, attempts=a, reason=r, retryable=t) for h, s, a, r, t in entries
        ],
    )


def hits(*ranks: int) -> rag_pb2.RetrieveResponse:
    return rag_pb2.RetrieveResponse(
        hits=[rag_pb2.RetrieveHit(rank=r, text=f"text {r}", doc_hash=f"h{r}", score=1.0 - r / 100) for r in ranks]
    )


# --- Happy path ---


def test_p1_probe_returns_the_fingerprint_from_an_empty_eval_request(fake, client):
    assert client.probe() == "fp-a"
    (request,) = fake.servicer.requests["IndexStatus"]
    assert request.namespace == rag_pb2.NAMESPACE_EVAL
    assert list(request.hashes) == []


def test_i1_index_status_maps_every_state_in_request_order(fake, client):
    fake.servicer.behaviour["IndexStatus"] = states(
        ("h1", rag_pb2.DOCUMENT_STATUS_INDEXED, 0, "", False),
        ("h2", rag_pb2.DOCUMENT_STATUS_FAILED, 2, "CORRUPT_FILE", False),
        ("h3", rag_pb2.DOCUMENT_STATUS_NOT_INDEXED, 0, "", False),
        ("h1", rag_pb2.DOCUMENT_STATUS_INDEXED, 0, "", False),
    )
    result = client.index_status(["h1", "h2", "h3", "h1"])
    assert result == IndexStatusResult(
        fingerprint="fp-a",
        documents=(
            DocumentState(hash="h1", status="INDEXED", attempts=0, reason="", retryable=False),
            DocumentState(hash="h2", status="FAILED", attempts=2, reason="CORRUPT_FILE", retryable=False),
            DocumentState(hash="h3", status="NOT_INDEXED", attempts=0, reason="", retryable=False),
            DocumentState(hash="h1", status="INDEXED", attempts=0, reason="", retryable=False),
        ),
    )
    (request,) = fake.servicer.requests["IndexStatus"]
    assert request.namespace == rag_pb2.NAMESPACE_EVAL
    assert list(request.hashes) == ["h1", "h2", "h3", "h1"]


def test_i1_retryable_failure_is_carried(fake, client):
    fake.servicer.behaviour["IndexStatus"] = states(("h1", rag_pb2.DOCUMENT_STATUS_FAILED, 1, "EMBED_FAILED", True))
    (state,) = client.index_status(["h1"]).documents
    assert (state.status, state.attempts, state.reason, state.retryable) == ("FAILED", 1, "EMBED_FAILED", True)


def test_r1_retrieve_returns_hits_for_an_eval_request_with_min_score_zero(fake, client):
    fake.servicer.behaviour["Retrieve"] = hits(1, 2)
    result = client.retrieve("what is a pod?", 10)
    assert result == (
        Hit(rank=1, text="text 1", doc_hash="h1", score=pytest.approx(0.99)),
        Hit(rank=2, text="text 2", doc_hash="h2", score=pytest.approx(0.98)),
    )
    (request,) = fake.servicer.requests["Retrieve"]
    assert request.query == "what is a pod?"
    assert request.k == 10
    assert request.namespace == rag_pb2.NAMESPACE_EVAL
    assert request.min_score == 0


def test_r2_zero_hits_is_an_empty_tuple(client):
    assert client.retrieve("anything", 10) == ()


def test_f1_one_client_per_recipe_keyed_by_name(fake):
    config = Config(
        matcher=MatcherConfig(tau=0.8),
        lint=LintConfig(1, 2, 3, 4, ()),
        **{**service_config(), "recipes": (recipe_at(fake.target, "A"), recipe_at(fake.target, "recipe-b"))},
    )
    clients = clients_from_config(config)
    try:
        assert list(clients) == ["A", "recipe-b"]
        assert clients["recipe-b"].name == "recipe-b"
        assert clients["A"].endpoint == fake.target
        assert clients["A"].probe() == "fp-a"
    finally:
        for recipe_client in clients.values():
            recipe_client.close()


def test_f1_the_context_manager_closes_the_channel(fake):
    with RecipeClient(recipe_at(fake.target), RUN) as recipe_client:
        assert recipe_client.probe() == "fp-a"
    with pytest.raises(ValueError):  # grpc refuses calls on a closed channel
        recipe_client.probe()


def test_f1_close_closes_the_channel(fake):
    recipe_client = RecipeClient(recipe_at(fake.target), RUN)
    assert recipe_client.probe() == "fp-a"
    recipe_client.close()
    with pytest.raises(ValueError):  # grpc refuses calls on a closed channel
        recipe_client.probe()


# --- Unreachable versus call errors ---


def test_p2_probe_of_a_port_with_no_listener_is_unreachable_within_the_deadline():
    started = time.monotonic()
    with RecipeClient(recipe_at(f"127.0.0.1:{free_port()}"), RUN) as recipe_client, pytest.raises(
        RecipeUnreachable
    ) as error:
        recipe_client.probe()
    assert time.monotonic() - started < RUN.index_status_deadline_s + SLACK_S
    assert error.value.code == "UNAVAILABLE"
    assert error.value.recipe == "A"


def test_e1_unavailable_is_unreachable_with_a_failure_reason_message(fake, client):
    fake.servicer.behaviour["Retrieve"] = Abort(grpc.StatusCode.UNAVAILABLE, "qdrant down")
    with pytest.raises(RecipeUnreachable) as error:
        client.retrieve("q", 10)
    assert (error.value.recipe, error.value.code, error.value.details) == ("A", "UNAVAILABLE", "qdrant down")
    assert str(error.value) == "recipe A unreachable: UNAVAILABLE: qdrant down"


@pytest.mark.parametrize("method", ["retrieve", "index_status"])
def test_e2_a_hung_recipe_ends_at_its_own_deadline(fake, method):
    deadline_key = "retrieve_deadline_s" if method == "retrieve" else "index_status_deadline_s"
    run = dataclasses.replace(RUN, **{deadline_key: 1})
    rpc = "Retrieve" if method == "retrieve" else "IndexStatus"
    fake.servicer.behaviour[rpc] = Sleep(3)
    started = time.monotonic()
    with RecipeClient(recipe_at(fake.target), run) as recipe_client, pytest.raises(RecipeUnreachable) as error:
        recipe_client.retrieve("q", 10) if method == "retrieve" else recipe_client.index_status(["h1"])
    assert time.monotonic() - started < 1 + SLACK_S
    assert error.value.code == "DEADLINE_EXCEEDED"


def test_e3_invalid_argument_is_a_call_error_not_unreachable(fake, client):
    fake.servicer.behaviour["Retrieve"] = Abort(grpc.StatusCode.INVALID_ARGUMENT, "query too long")
    with pytest.raises(RecipeCallError) as error:
        client.retrieve("q", 10)
    assert not isinstance(error.value, RecipeUnreachable)
    assert error.value.code == "INVALID_ARGUMENT"
    assert str(error.value) == "recipe A call failed: INVALID_ARGUMENT: query too long"


@pytest.mark.parametrize(
    "behaviour, code",
    [(Abort(grpc.StatusCode.INTERNAL, "internal error"), "INTERNAL"), (RuntimeError("bug"), "UNKNOWN")],
)
def test_e4_recipe_bugs_are_call_errors(fake, client, behaviour, code):
    fake.servicer.behaviour["Retrieve"] = behaviour
    with pytest.raises(RecipeCallError) as error:
        client.retrieve("q", 10)
    assert not isinstance(error.value, RecipeUnreachable)
    assert error.value.code == code


def fast_reconnect_channel(target: str) -> grpc.Channel:
    # Pins gRPC's reconnect backoff, which otherwise grows with each failed connect, so E5's
    # 5 s budget is a guarantee rather than headroom.
    return grpc.insecure_channel(
        target, options=[("grpc.min_reconnect_backoff_ms", 100), ("grpc.max_reconnect_backoff_ms", 500)]
    )


def test_e5_the_same_client_recovers_after_the_recipe_restarts(fake):
    client = RecipeClient(recipe_at(fake.target), RUN, channel_factory=fast_reconnect_channel)
    assert client.probe() == "fp-a"
    fake.stop()
    with pytest.raises(RecipeUnreachable):
        client.probe()
    fake.restart()
    budget = time.monotonic() + 5
    while True:
        try:
            assert client.probe() == "fp-a"
            break
        except RecipeUnreachable:
            assert time.monotonic() < budget, "client did not reconnect within 5 s"
            time.sleep(0.1)
    client.close()


def test_e1_the_grpc_error_is_kept_as_the_cause(fake, client):
    fake.servicer.behaviour["Retrieve"] = Abort(grpc.StatusCode.UNAVAILABLE, "qdrant down")
    with pytest.raises(RecipeUnreachable) as error:
        client.retrieve("q", 10)
    assert isinstance(error.value.__cause__, grpc.RpcError)


def test_errors_survive_copy_with_their_fields():
    import copy
    import pickle

    for error in (RecipeUnreachable("A", "UNAVAILABLE", "down"), RecipeProtocolError("A", "empty fingerprint")):
        for clone in (copy.copy(error), pickle.loads(pickle.dumps(error))):
            assert type(clone) is type(error)
            assert (clone.recipe, clone.code, clone.details, str(clone)) == (
                error.recipe, error.code, error.details, str(error)
            )


# --- Malformed responses ---


def test_m1_empty_fingerprint_is_a_protocol_error(fake, client):
    fake.servicer.behaviour["IndexStatus"] = rag_pb2.IndexStatusResponse(fingerprint="")
    with pytest.raises(RecipeProtocolError) as error:
        client.probe()
    assert str(error.value) == "recipe A sent a malformed response: empty fingerprint"
    with pytest.raises(RecipeProtocolError):
        client.index_status([])


@pytest.mark.parametrize(
    "returned",
    [
        ["h1"],  # too short
        ["h1", "h2", "h3"],  # too long
        ["h2", "h1"],  # reordered
    ],
)
def test_m2_documents_must_match_the_request_position_by_position(fake, client, returned):
    fake.servicer.behaviour["IndexStatus"] = states(
        *[(h, rag_pb2.DOCUMENT_STATUS_INDEXED, 0, "", False) for h in returned]
    )
    with pytest.raises(RecipeProtocolError):
        client.index_status(["h1", "h2"])


@pytest.mark.parametrize("status", [rag_pb2.DOCUMENT_STATUS_UNSPECIFIED, 99])
def test_m3_unspecified_or_unknown_status_is_a_protocol_error(fake, client, status):
    fake.servicer.behaviour["IndexStatus"] = states(("h1", status, 0, "", False))
    with pytest.raises(RecipeProtocolError):
        client.index_status(["h1"])


@pytest.mark.parametrize("ranks, k", [((1, 2, 3), 2), ((2,), 10), ((1, 3), 10), ((2, 1), 10), ((1, 1), 10)])
def test_m4_too_many_hits_or_bad_ranks_is_a_protocol_error(fake, client, ranks, k):
    fake.servicer.behaviour["Retrieve"] = hits(*ranks)
    with pytest.raises(RecipeProtocolError):
        client.retrieve("q", k)
