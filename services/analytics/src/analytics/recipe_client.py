"""Read-only client for a recipe's RagEngineService (epic 3 #2).

Every call is in the eval namespace: no method can reach user documents. Every gRPC failure leaves
as one of two exception types, so the readiness loop (#4), the collect streak (#5, Decision 19)
and the resume check (#7) never look at raw status codes:
- RecipeUnreachable: UNAVAILABLE or DEADLINE_EXCEEDED, the recipe cannot answer right now.
- RecipeCallError: any other status; this call failed but the recipe is up. A response that breaks
  the contract is a RecipeProtocolError, a RecipeCallError subclass.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import grpc

from analytics.config import Config, RecipeConfig, RunConfig
from analytics.generated import rag_pb2, rag_pb2_grpc

_UNREACHABLE = (grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.DEADLINE_EXCEEDED)

# proto3 enums are open: an unknown number arrives as a plain int and is not in this map.
INDEXED = "INDEXED"
FAILED = "FAILED"
NOT_INDEXED = "NOT_INDEXED"

_STATUS = {
    rag_pb2.DOCUMENT_STATUS_INDEXED: INDEXED,
    rag_pb2.DOCUMENT_STATUS_FAILED: FAILED,
    rag_pb2.DOCUMENT_STATUS_NOT_INDEXED: NOT_INDEXED,
}


@dataclass(frozen=True)
class DocumentState:
    hash: str
    status: str  # INDEXED | FAILED | NOT_INDEXED
    attempts: int  # set only when FAILED
    reason: str  # set only when FAILED
    retryable: bool  # set only when FAILED


@dataclass(frozen=True)
class IndexStatusResult:
    fingerprint: str
    documents: tuple[DocumentState, ...]  # request order, duplicates included


@dataclass(frozen=True)
class Hit:
    rank: int
    text: str
    doc_hash: str
    score: float


class RecipeError(Exception):
    """str() is a ready-made run failure_reason. code is the gRPC status name, None for a protocol error."""

    _verb = "error"

    def __init__(self, recipe: str, code: str | None, details: str) -> None:
        super().__init__(recipe, code, details)
        self.recipe = recipe
        self.code = code
        self.details = details

    def __str__(self) -> str:
        return f"recipe {self.recipe} {self._verb}: {self.code}: {self.details}"


class RecipeUnreachable(RecipeError):
    _verb = "unreachable"


class RecipeCallError(RecipeError):
    _verb = "call failed"


class RecipeProtocolError(RecipeCallError):
    def __init__(self, recipe: str, what: str) -> None:
        super().__init__(recipe, None, what)
        self.args = (recipe, what)  # copy and pickle rebuild the exception as cls(*args)

    def __str__(self) -> str:
        return f"recipe {self.recipe} sent a malformed response: {self.details}"


class RecipeClient:
    def __init__(
        self,
        recipe: RecipeConfig,
        run: RunConfig,
        channel_factory: Callable[[str], grpc.Channel] = grpc.insecure_channel,
    ) -> None:
        self._recipe = recipe
        self._run = run
        # One channel, reused; it reconnects by itself after a recipe restart. No wait_for_ready,
        # so a down recipe fails fast with UNAVAILABLE instead of blocking until the deadline.
        self._channel = channel_factory(recipe.endpoint)
        self._stub = rag_pb2_grpc.RagEngineServiceStub(self._channel)

    @property
    def name(self) -> str:
        return self._recipe.name

    @property
    def endpoint(self) -> str:
        return self._recipe.endpoint

    def __enter__(self) -> RecipeClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        self._channel.close()

    def probe(self) -> str:
        """Reachability check; returns the recipe's config fingerprint."""
        return self.index_status([]).fingerprint

    def index_status(self, hashes: Sequence[str]) -> IndexStatusResult:
        request = rag_pb2.IndexStatusRequest(namespace=rag_pb2.NAMESPACE_EVAL, hashes=list(hashes))
        response = self._call(self._stub.IndexStatus, request, self._run.index_status_deadline_s)
        if not response.fingerprint:
            raise RecipeProtocolError(self.name, "empty fingerprint")
        returned = [document.hash for document in response.documents]
        if returned != list(hashes):
            raise RecipeProtocolError(
                self.name, f"IndexStatus answered {len(returned)} documents that do not match the "
                f"{len(hashes)} requested hashes in order"
            )
        documents = []
        for document in response.documents:
            status = _STATUS.get(document.status)
            if status is None:
                raise RecipeProtocolError(self.name, f"document {document.hash} has status {document.status}")
            documents.append(
                DocumentState(
                    hash=document.hash,
                    status=status,
                    attempts=document.attempts,
                    reason=document.reason,
                    retryable=document.retryable,
                )
            )
        return IndexStatusResult(fingerprint=response.fingerprint, documents=tuple(documents))

    def retrieve(self, query: str, k: int) -> tuple[Hit, ...]:
        # min_score 0: scoring needs all k hits, not only those above the recipe's answer threshold
        request = rag_pb2.RetrieveRequest(query=query, k=k, namespace=rag_pb2.NAMESPACE_EVAL, min_score=0.0)
        response = self._call(self._stub.Retrieve, request, self._run.retrieve_deadline_s)
        if len(response.hits) > k:
            raise RecipeProtocolError(self.name, f"Retrieve returned {len(response.hits)} hits for k = {k}")
        ranks = [hit.rank for hit in response.hits]
        if ranks != list(range(1, len(ranks) + 1)):
            raise RecipeProtocolError(self.name, f"Retrieve ranks are {ranks}, expected 1..{len(ranks)}")
        return tuple(Hit(rank=h.rank, text=h.text, doc_hash=h.doc_hash, score=h.score) for h in response.hits)

    def _call(self, method: Callable[..., Any], request: Any, deadline_s: int) -> Any:
        try:
            return method(request, timeout=deadline_s)
        except grpc.RpcError as error:
            code = error.code()
            exception = RecipeUnreachable if code in _UNREACHABLE else RecipeCallError
            # keep the RpcError as the cause: its debug_error_string() helps diagnose a down recipe
            raise exception(self.name, code.name, error.details() or "") from error


def clients_from_config(config: Config) -> dict[str, RecipeClient]:
    return {recipe.name: RecipeClient(recipe, config.run) for recipe in config.recipes}
