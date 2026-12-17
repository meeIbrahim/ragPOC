"""Which documents of a namespace are indexed (PRD 6.4, IndexStatus). Knows nothing about gRPC.

An empty hash list is the reachability probe: it answers the recipe's fingerprint without reading
the registry, because both processes already checked it at startup.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from rag.ports import DependencyUnavailable, DocumentState, RegistryReader
from rag.query.service import InvalidQuery, QueryUnavailable
from rag.transport.status_event import Namespace


@dataclass(frozen=True)
class IndexStatusResult:
    fingerprint: str
    documents: list[DocumentState]


class IndexStatusService:
    def __init__(self, reader: RegistryReader, fingerprint: str, max_hashes: int) -> None:
        self._reader = reader
        self._fingerprint = fingerprint
        self._max_hashes = max_hashes

    def status(self, namespace: Namespace, hashes: Sequence[str]) -> IndexStatusResult:
        if len(hashes) > self._max_hashes:
            raise InvalidQuery(f"more than {self._max_hashes} hashes")
        if not hashes:
            return IndexStatusResult(self._fingerprint, [])
        try:
            documents = self._reader.states(namespace, hashes)
        except DependencyUnavailable as exc:
            raise QueryUnavailable(str(exc)) from exc
        return IndexStatusResult(self._fingerprint, documents)
