"""R7 gRPC transport: message mapping, status codes, reflection, cancel (spec E13, E16, E20)."""

import threading
import time

import grpc
import pytest
from grpc_reflection.v1alpha import reflection_pb2, reflection_pb2_grpc

from fakes import FakeEmbedder, FakeIndex, FakeLLM, FakeRegistryReader
from generated import rag_pb2, rag_pb2_grpc
from rag.ports import DependencyUnavailable, DocumentState, DocumentStatus, Hit
from rag.query.index_status import IndexStatusService
from rag.transport.status_event import Namespace, Reason
from rag.query.service import NO_RELEVANT_ANSWER, QueryService, QuerySettings
from rag.transport.grpc_server import SERVICE_NAME, serve

H1 = "a" * 64
HIT = Hit(H1, "guide.md", 2, "chunk text", 0.75)
FINGERPRINT = "c988179ffe06"
SETTINGS = QuerySettings(top_k=5, min_score=0.0, max_query_chars=100, max_document_ids=3, max_k=20, system_prompt="S")


def indexes_for(user_index, eval_index=None):
    """Both namespaces; the eval index is empty unless a test passes one."""
    return {Namespace.USER: user_index, Namespace.EVAL: eval_index or FakeIndex(())}


class SlowLLM:
    """Yields one delta every 50 ms and records when the stream was closed."""

    def __init__(self):
        self.closed = threading.Event()
        self.yielded = 0

    def stream(self, system, user):
        try:
            for i in range(200):
                time.sleep(0.05)
                self.yielded += 1
                yield f"d{i} "
        finally:
            self.closed.set()


@pytest.fixture
def make_stub():
    servers = []

    def start(hits=(HIT,), llm=None, index_error=None, eval_hits=(), reader=None):
        index = FakeIndex(hits)
        index.error = index_error
        eval_index = FakeIndex(eval_hits)
        index_status = IndexStatusService(reader or FakeRegistryReader(), FINGERPRINT, max_hashes=3)
        start.indexes = (index, eval_index)
        service = QueryService(FakeEmbedder(), indexes_for(index, eval_index), llm or FakeLLM(["An ", "answer."]), SETTINGS)
        server, port = serve(service, index_status, port=0, max_workers=4, host="127.0.0.1")
        servers.append(server)
        channel = grpc.insecure_channel(f"127.0.0.1:{port}")
        return rag_pb2_grpc.RagEngineServiceStub(channel), channel

    yield start
    for server in servers:
        server.stop(grace=None)


def test_ask_returns_the_answer_and_sources(make_stub):
    stub, _ = make_stub()
    response = stub.Ask(rag_pb2.AskRequest(query="What?", document_ids=[H1]), timeout=5)
    assert response.answer == "An answer."
    (source,) = response.context_used
    assert (source.document_id, source.filename, source.snippet) == (H1, "guide.md", "chunk text")
    assert source.similarity_score == pytest.approx(0.75)


def test_ask_stream_sends_sources_first_then_deltas(make_stub):
    stub, _ = make_stub()
    messages = list(stub.AskStream(rag_pb2.AskStreamRequest(query="What?"), timeout=5))
    assert messages[0].answer == "" and len(messages[0].context_used) == 1
    assert [m.answer for m in messages[1:]] == ["An ", "answer."]
    assert all(len(m.context_used) == 0 for m in messages[1:])


def test_nothing_relevant_is_not_an_error(make_stub):
    stub, _ = make_stub(hits=())
    messages = list(stub.AskStream(rag_pb2.AskStreamRequest(query="What?"), timeout=5))
    assert [(m.answer, len(m.context_used)) for m in messages] == [("", 0), (NO_RELEVANT_ANSWER, 0)]


@pytest.mark.parametrize("query", ["", "   "])
def test_an_empty_query_is_invalid_argument_E13(make_stub, query):
    stub, _ = make_stub()
    with pytest.raises(grpc.RpcError) as excinfo:
        stub.Ask(rag_pb2.AskRequest(query=query), timeout=5)
    assert excinfo.value.code() is grpc.StatusCode.INVALID_ARGUMENT
    with pytest.raises(grpc.RpcError) as excinfo:
        list(stub.AskStream(rag_pb2.AskStreamRequest(query=query), timeout=5))
    assert excinfo.value.code() is grpc.StatusCode.INVALID_ARGUMENT


def test_a_retrieval_outage_is_unavailable(make_stub):
    stub, _ = make_stub(index_error=DependencyUnavailable("qdrant", "ConnectError"))
    with pytest.raises(grpc.RpcError) as excinfo:
        stub.Ask(rag_pb2.AskRequest(query="What?"), timeout=5)
    assert excinfo.value.code() is grpc.StatusCode.UNAVAILABLE


def test_an_llm_failure_mid_stream_ends_unavailable_after_the_sent_messages_E20(make_stub):
    llm = FakeLLM(["An ", "x"], fail_after=1, failure=DependencyUnavailable("groq", "RateLimitError"))
    stub, _ = make_stub(llm=llm)
    received = []
    with pytest.raises(grpc.RpcError) as excinfo:
        for message in stub.AskStream(rag_pb2.AskStreamRequest(query="What?"), timeout=5):
            received.append(message)
    assert excinfo.value.code() is grpc.StatusCode.UNAVAILABLE
    assert [m.answer for m in received] == ["", "An "]


def test_an_unexpected_error_is_internal_without_details(make_stub):
    stub, _ = make_stub(index_error=RuntimeError("secret detail"))
    with pytest.raises(grpc.RpcError) as excinfo:
        stub.Ask(rag_pb2.AskRequest(query="What?"), timeout=5)
    assert excinfo.value.code() is grpc.StatusCode.INTERNAL
    assert "secret" not in excinfo.value.details()


def test_cancelling_the_stream_stops_the_llm_E16(make_stub):
    llm = SlowLLM()
    stub, _ = make_stub(llm=llm)
    call = stub.AskStream(rag_pb2.AskStreamRequest(query="What?"), timeout=10)
    next(call)  # sources
    next(call)  # first delta
    call.cancel()
    assert llm.closed.wait(3), "the LLM stream was not closed after the client cancelled"
    assert llm.yielded < 200


def test_a_cancelled_stream_is_logged(make_stub, caplog):
    llm = SlowLLM()
    stub, _ = make_stub(llm=llm)
    with caplog.at_level("INFO", logger="rag.transport.grpc_server"):
        call = stub.AskStream(rag_pb2.AskStreamRequest(query="What?"), timeout=10)
        next(call)
        next(call)
        call.cancel()
        assert llm.closed.wait(3)
        deadline = time.monotonic() + 3
        while "stream ended early" not in caplog.text and time.monotonic() < deadline:
            time.sleep(0.05)
    assert "stream ended early" in caplog.text


def test_calls_beyond_max_workers_are_rejected_not_queued():
    llm = SlowLLM()
    index = FakeIndex((HIT,))
    service = QueryService(FakeEmbedder(), indexes_for(index), llm, SETTINGS)
    server, port = serve(service, IndexStatusService(FakeRegistryReader(), FINGERPRINT, 3), port=0, max_workers=1, host="127.0.0.1")
    try:
        stub = rag_pb2_grpc.RagEngineServiceStub(grpc.insecure_channel(f"127.0.0.1:{port}"))
        busy = stub.AskStream(rag_pb2.AskStreamRequest(query="What?"), timeout=10)
        next(busy)  # the only worker is now streaming
        with pytest.raises(grpc.RpcError) as excinfo:
            stub.Ask(rag_pb2.AskRequest(query="What?"), timeout=5)
        assert excinfo.value.code() is grpc.StatusCode.RESOURCE_EXHAUSTED
        busy.cancel()
    finally:
        server.stop(grace=None)


def test_reflection_lists_the_service(make_stub):
    _, channel = make_stub()
    stub = reflection_pb2_grpc.ServerReflectionStub(channel)
    responses = stub.ServerReflectionInfo(iter([reflection_pb2.ServerReflectionRequest(list_services="")]), timeout=5)
    names = {s.name for r in responses for s in r.list_services_response.service}
    assert SERVICE_NAME in names
    assert SERVICE_NAME == "rag.v1.RagEngineService"


# ---- Retrieve (T17, T20), IndexStatus (T18, T20), namespaces (T19, T21)

EVAL_HITS = (Hit("e" * 64, "eval.md", 1, "eval chunk", 0.4), Hit("f" * 64, "eval2.md", 0, "better eval chunk", 0.9))


def test_t17_retrieve_maps_hits_to_rank_text_doc_hash_and_score_best_first(make_stub):
    stub, _ = make_stub(eval_hits=EVAL_HITS)
    response = stub.Retrieve(
        rag_pb2.RetrieveRequest(query="What?", k=10, namespace=rag_pb2.NAMESPACE_EVAL), timeout=5
    )
    assert [(h.rank, h.text, h.doc_hash) for h in response.hits] == [
        (1, "better eval chunk", "f" * 64),
        (2, "eval chunk", "e" * 64),
    ]
    assert [h.score for h in response.hits] == pytest.approx([0.9, 0.4])


def test_t17_retrieve_uses_the_requests_k_and_min_score_and_the_unspecified_namespace_is_user(make_stub):
    stub, _ = make_stub(eval_hits=EVAL_HITS)
    response = stub.Retrieve(rag_pb2.RetrieveRequest(query="What?", k=1, min_score=0.0), timeout=5)
    assert [h.text for h in response.hits] == ["chunk text"]  # the user index, not the eval one
    response = stub.Retrieve(
        rag_pb2.RetrieveRequest(query="What?", k=1, namespace=rag_pb2.NAMESPACE_EVAL), timeout=5
    )
    assert [h.text for h in response.hits] == ["better eval chunk"]  # k=1 cut the second hit


def test_t18_index_status_sets_failure_fields_only_for_failed_and_reason_is_the_string_value(make_stub):
    reader = FakeRegistryReader(
        {
            "a" * 64: DocumentState("a" * 64, DocumentStatus.INDEXED),
            "b" * 64: DocumentState("b" * 64, DocumentStatus.FAILED, 3, Reason.POISON_MESSAGE, False),
            "c" * 64: DocumentState("c" * 64, DocumentStatus.FAILED, 1, Reason.JOB_TIMEOUT, True),
        }
    )
    stub, _ = make_stub(reader=reader)
    response = stub.IndexStatus(
        rag_pb2.IndexStatusRequest(namespace=rag_pb2.NAMESPACE_EVAL, hashes=["a" * 64, "b" * 64, "c" * 64]), timeout=5
    )
    assert response.fingerprint == FINGERPRINT
    indexed, poison, timeout = response.documents
    assert (indexed.status, indexed.attempts, indexed.reason, indexed.retryable) == (
        rag_pb2.DOCUMENT_STATUS_INDEXED, 0, "", False,
    )
    assert (poison.status, poison.attempts, poison.reason, poison.retryable) == (
        rag_pb2.DOCUMENT_STATUS_FAILED, 3, "POISON_MESSAGE", False,
    )
    assert (timeout.attempts, timeout.reason, timeout.retryable) == (1, "JOB_TIMEOUT", True)


def test_t18_failure_fields_are_never_sent_for_a_state_that_is_not_failed(make_stub):
    leaky = DocumentState("a" * 64, DocumentStatus.INDEXED, 2, Reason.CORRUPT_FILE, True)
    stub, _ = make_stub(reader=FakeRegistryReader({"a" * 64: leaky}))
    (state,) = stub.IndexStatus(rag_pb2.IndexStatusRequest(hashes=["a" * 64]), timeout=5).documents
    assert (state.attempts, state.reason, state.retryable) == (0, "", False)


def test_t18_unknown_hashes_are_not_indexed_in_request_order(make_stub):
    stub, _ = make_stub()
    response = stub.IndexStatus(rag_pb2.IndexStatusRequest(hashes=["x", "y", "x"]), timeout=5)
    assert [(d.hash, d.status) for d in response.documents] == [
        ("x", rag_pb2.DOCUMENT_STATUS_NOT_INDEXED),
        ("y", rag_pb2.DOCUMENT_STATUS_NOT_INDEXED),
        ("x", rag_pb2.DOCUMENT_STATUS_NOT_INDEXED),
    ]


def test_t18_the_probe_returns_only_the_fingerprint(make_stub):
    stub, _ = make_stub()
    response = stub.IndexStatus(rag_pb2.IndexStatusRequest(namespace=rag_pb2.NAMESPACE_EVAL), timeout=5)
    assert response.fingerprint == FINGERPRINT and list(response.documents) == []


def _rpcs():
    return {
        "Ask": lambda stub, ns: stub.Ask(rag_pb2.AskRequest(query="What?", namespace=ns), timeout=5),
        "AskStream": lambda stub, ns: list(stub.AskStream(rag_pb2.AskStreamRequest(query="What?", namespace=ns), timeout=5)),
        "Retrieve": lambda stub, ns: stub.Retrieve(rag_pb2.RetrieveRequest(query="What?", k=1, namespace=ns), timeout=5),
        "IndexStatus": lambda stub, ns: stub.IndexStatus(rag_pb2.IndexStatusRequest(namespace=ns), timeout=5),
    }


@pytest.mark.parametrize("rpc", ["Ask", "AskStream", "Retrieve", "IndexStatus"])
def test_t19_an_unknown_namespace_number_is_invalid_argument_and_never_user(make_stub, rpc):
    stub, _ = make_stub()
    with pytest.raises(grpc.RpcError) as excinfo:
        _rpcs()[rpc](stub, 7)
    assert excinfo.value.code() is grpc.StatusCode.INVALID_ARGUMENT
    assert "7" in excinfo.value.details()
    user_index, eval_index = make_stub.indexes
    assert user_index.calls == [] and eval_index.calls == []


@pytest.mark.parametrize("rpc", ["Ask", "AskStream", "Retrieve"])
def test_t19_an_unspecified_namespace_searches_the_user_index_and_eval_the_eval_index(make_stub, rpc):
    stub, _ = make_stub(eval_hits=EVAL_HITS)
    user_index, eval_index = make_stub.indexes
    _rpcs()[rpc](stub, rag_pb2.NAMESPACE_UNSPECIFIED)
    assert [c[0] for c in user_index.calls] == ["search"] and eval_index.calls == []
    _rpcs()[rpc](stub, rag_pb2.NAMESPACE_EVAL)
    assert [c[0] for c in user_index.calls] == ["search"] and [c[0] for c in eval_index.calls] == ["search"]


@pytest.mark.parametrize(
    "request_message",
    [
        lambda: rag_pb2.RetrieveRequest(query="What?", k=0),
        lambda: rag_pb2.RetrieveRequest(query="What?", k=21),
        lambda: rag_pb2.RetrieveRequest(query="What?", k=5, min_score=-0.5),
        lambda: rag_pb2.RetrieveRequest(query="", k=5),
    ],
    ids=["k-zero", "k-over-max", "negative-min-score", "empty-query"],
)
def test_t20_retrieve_invalid_requests_are_invalid_argument(make_stub, request_message):
    stub, _ = make_stub()
    with pytest.raises(grpc.RpcError) as excinfo:
        stub.Retrieve(request_message(), timeout=5)
    assert excinfo.value.code() is grpc.StatusCode.INVALID_ARGUMENT
    assert make_stub.indexes[0].calls == []


def test_t20_index_status_over_the_cap_is_invalid_argument(make_stub):
    stub, _ = make_stub()
    with pytest.raises(grpc.RpcError) as excinfo:
        stub.IndexStatus(rag_pb2.IndexStatusRequest(hashes=["a", "b", "c", "d"]), timeout=5)
    assert excinfo.value.code() is grpc.StatusCode.INVALID_ARGUMENT


def test_t20_unavailable_dependencies_are_unavailable(make_stub):
    stub, _ = make_stub(index_error=DependencyUnavailable("qdrant", "ConnectError"))
    with pytest.raises(grpc.RpcError) as excinfo:
        stub.Retrieve(rag_pb2.RetrieveRequest(query="What?", k=5), timeout=5)
    assert excinfo.value.code() is grpc.StatusCode.UNAVAILABLE
    reader = FakeRegistryReader()
    reader.error = DependencyUnavailable("registry", "OperationalError")
    stub, _ = make_stub(reader=reader)
    with pytest.raises(grpc.RpcError) as excinfo:
        stub.IndexStatus(rag_pb2.IndexStatusRequest(hashes=["a"]), timeout=5)
    assert excinfo.value.code() is grpc.StatusCode.UNAVAILABLE


def test_t20_unexpected_errors_are_internal_with_a_generic_message(make_stub):
    stub, _ = make_stub(index_error=RuntimeError("secret detail"))
    with pytest.raises(grpc.RpcError) as excinfo:
        stub.Retrieve(rag_pb2.RetrieveRequest(query="What?", k=5), timeout=5)
    assert excinfo.value.code() is grpc.StatusCode.INTERNAL and "secret" not in excinfo.value.details()
    reader = FakeRegistryReader()
    reader.error = RuntimeError("secret detail")
    stub, _ = make_stub(reader=reader)
    with pytest.raises(grpc.RpcError) as excinfo:
        stub.IndexStatus(rag_pb2.IndexStatusRequest(hashes=["a"]), timeout=5)
    assert excinfo.value.code() is grpc.StatusCode.INTERNAL and "secret" not in excinfo.value.details()


def test_t21_ask_with_no_namespace_set_searches_the_user_index(make_stub):
    stub, _ = make_stub(eval_hits=EVAL_HITS)
    response = stub.Ask(rag_pb2.AskRequest(query="What?"), timeout=5)
    assert [s.snippet for s in response.context_used] == ["chunk text"]
    assert make_stub.indexes[1].calls == []
