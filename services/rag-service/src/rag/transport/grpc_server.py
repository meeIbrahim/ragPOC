"""The gRPC transport for QueryService (PRD 4.4): a thin mapping, no retrieval logic here.

Retrieve and IndexStatus follow the same mapping. An unknown namespace number is
INVALID_ARGUMENT, never user.

Status codes: InvalidQuery -> INVALID_ARGUMENT, QueryUnavailable -> UNAVAILABLE, anything else
-> INTERNAL with a generic message (the details are logged, never sent). user_id and
chat_history are ignored in v1 (PRD L8, L9).
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from concurrent import futures

import grpc
from grpc_reflection.v1alpha import reflection

from generated import rag_pb2, rag_pb2_grpc
from rag.ports import DocumentState, DocumentStatus, Hit
from rag.query.index_status import IndexStatusService
from rag.query.service import InvalidQuery, QueryService, QueryUnavailable
from rag.transport.status_event import Namespace

logger = logging.getLogger(__name__)

SERVICE_NAME = rag_pb2.DESCRIPTOR.services_by_name["RagEngineService"].full_name


def _source(hit: Hit) -> rag_pb2.Source:
    return rag_pb2.Source(
        document_id=hit.hash, snippet=hit.text, similarity_score=hit.score, filename=hit.filename
    )


_NAMESPACES = {
    rag_pb2.NAMESPACE_UNSPECIFIED: Namespace.USER,
    rag_pb2.NAMESPACE_USER: Namespace.USER,
    rag_pb2.NAMESPACE_EVAL: Namespace.EVAL,
}

_STATUSES = {
    DocumentStatus.INDEXED: rag_pb2.DOCUMENT_STATUS_INDEXED,
    DocumentStatus.FAILED: rag_pb2.DOCUMENT_STATUS_FAILED,
    DocumentStatus.NOT_INDEXED: rag_pb2.DOCUMENT_STATUS_NOT_INDEXED,
}


def _namespace(value: int, context: grpc.ServicerContext) -> Namespace:
    """Proto3 enums are open: a newer client can send a number this server does not know, and
    treating it as user would search the wrong index."""
    namespace = _NAMESPACES.get(value)
    if namespace is None:
        context.abort(grpc.StatusCode.INVALID_ARGUMENT, f"unknown namespace {value}")
    return namespace


def _document_state(state: DocumentState) -> rag_pb2.DocumentState:
    message = rag_pb2.DocumentState(hash=state.hash, status=_STATUSES[state.status])
    if state.status is DocumentStatus.FAILED:
        message.attempts = state.attempts or 0
        message.reason = state.reason.value if state.reason else ""
        message.retryable = bool(state.retryable)
    return message


def _abort(context: grpc.ServicerContext, exc: Exception) -> None:
    """Ends the RPC with the status for exc. context.abort raises, so this never returns."""
    if isinstance(exc, InvalidQuery):
        context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(exc))
    if isinstance(exc, QueryUnavailable):
        logger.warning("query failed: %s", exc)
        context.abort(grpc.StatusCode.UNAVAILABLE, str(exc))
    logger.exception("query failed unexpectedly", exc_info=exc)
    context.abort(grpc.StatusCode.INTERNAL, "internal error")


class RagEngineServicer(rag_pb2_grpc.RagEngineServiceServicer):
    def __init__(self, service: QueryService, index_status: IndexStatusService) -> None:
        self._service = service
        self._index_status = index_status

    def Ask(self, request: rag_pb2.AskRequest, context: grpc.ServicerContext) -> rag_pb2.AskResponse:
        namespace = _namespace(request.namespace, context)
        try:
            answer, hits = self._service.ask(request.query, list(request.document_ids), namespace)
        except Exception as exc:
            _abort(context, exc)
        return rag_pb2.AskResponse(answer=answer, context_used=[_source(h) for h in hits])

    def AskStream(
        self, request: rag_pb2.AskStreamRequest, context: grpc.ServicerContext
    ) -> Iterator[rag_pb2.AskStreamResponse]:
        namespace = _namespace(request.namespace, context)
        messages = None
        finished = False
        try:
            messages = self._service.ask_stream(request.query, list(request.document_ids), namespace)
            for message in messages:
                if not context.is_active():
                    break
                yield rag_pb2.AskStreamResponse(
                    answer=message.answer, context_used=[_source(h) for h in message.sources]
                )
            else:
                finished = True
        except Exception as exc:
            finished = True  # ended by an error status, logged by _abort
            _abort(context, exc)
        finally:
            # Closing the answer generator closes the LLM stream behind it (no more Groq reads).
            # A client that cancels ends here too: gRPC closes this generator at its next yield.
            if messages is not None:
                messages.close()
                if not finished:
                    logger.info("answer stream ended early: the client went away")


    def Retrieve(self, request: rag_pb2.RetrieveRequest, context: grpc.ServicerContext) -> rag_pb2.RetrieveResponse:
        namespace = _namespace(request.namespace, context)
        try:
            hits = self._service.retrieve(request.query, k=request.k, namespace=namespace, min_score=request.min_score)
        except Exception as exc:
            _abort(context, exc)
        return rag_pb2.RetrieveResponse(
            hits=[
                rag_pb2.RetrieveHit(rank=rank, text=hit.text, doc_hash=hit.hash, score=hit.score)
                for rank, hit in enumerate(hits, start=1)
            ]
        )

    def IndexStatus(
        self, request: rag_pb2.IndexStatusRequest, context: grpc.ServicerContext
    ) -> rag_pb2.IndexStatusResponse:
        namespace = _namespace(request.namespace, context)
        try:
            result = self._index_status.status(namespace, list(request.hashes))
        except Exception as exc:
            _abort(context, exc)
        return rag_pb2.IndexStatusResponse(
            fingerprint=result.fingerprint, documents=[_document_state(d) for d in result.documents]
        )


def serve(
    service: QueryService, index_status: IndexStatusService, port: int, max_workers: int, host: str = "[::]"
) -> tuple[grpc.Server, int]:
    """Start the server; returns it and the bound port (port 0 picks a free one)."""
    # Beyond max_workers, new calls fail fast with RESOURCE_EXHAUSTED instead of queueing behind
    # long Groq streams. The port is plaintext: compose binds it to 127.0.0.1 only.
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=max_workers), maximum_concurrent_rpcs=max_workers)
    rag_pb2_grpc.add_RagEngineServiceServicer_to_server(RagEngineServicer(service, index_status), server)
    # Reflection lets grpcurl call the service without the .proto file.
    reflection.enable_server_reflection((SERVICE_NAME, reflection.SERVICE_NAME), server)
    bound = server.add_insecure_port(f"{host}:{port}")
    server.start()
    return server, bound
