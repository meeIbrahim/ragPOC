"""Retrieval-augmented answers (PRD 4.4, 5.1; spec R6). Knows nothing about gRPC.

ask_stream validates and retrieves before it returns, so a bad query or a retrieval outage is an
error before any message. The answer is generated lazily as the caller iterates: message 1
carries the sources and an empty answer, then only answer deltas follow (PRD L16, spec D9).
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field

from rag.ports import DependencyUnavailable, Embedder, Hit, LLM, VectorIndex
from rag.transport.status_event import Namespace

NO_RELEVANT_ANSWER = "No relevant information was found in the indexed documents."

_CLOSING_TAG = re.compile(r"</(\s*)passage", re.IGNORECASE)


class InvalidQuery(Exception):
    """The request itself is wrong (empty query, over a limit)."""


class QueryUnavailable(Exception):
    """Ollama, Qdrant or Groq failed. The message names the service, never document text."""


@dataclass(frozen=True)
class QuerySettings:
    top_k: int
    min_score: float
    max_query_chars: int
    max_document_ids: int
    max_k: int
    system_prompt: str


@dataclass(frozen=True)
class Message:
    """One streamed message: sources (message 1 only) or an answer delta."""

    sources: list[Hit] = field(default_factory=list)
    answer: str = ""


def build_user_message(query: str, hits: Sequence[Hit]) -> str:
    """Numbered passages, so the model can cite them as [n], then the question.

    Filenames and chunk text are untrusted document content: the filename loses quotes, angle
    brackets and line breaks, and a closing tag inside the text is broken, so a document cannot fake the end of its
    passage or a new one. This limits prompt injection; the system prompt also says the context
    is not instructions."""
    blocks = "\n\n".join(
        f'<passage n="{n}" file="{_attribute(hit.filename)}">\n{_CLOSING_TAG.sub("< /passage", hit.text)}\n</passage>'
        for n, hit in enumerate(hits, start=1)
    )
    return f"Context:\n\n{blocks}\n\nQuestion: {query}"


_NOT_IN_ATTRIBUTE = str.maketrans({'"': " ", "<": " ", ">": " "})


def _attribute(value: str) -> str:
    """The value without quotes, angle brackets or line breaks, so it cannot leave its attribute."""
    return " ".join(value.translate(_NOT_IN_ATTRIBUTE).split())


class QueryService:
    def __init__(
        self, embedder: Embedder, indexes: Mapping[Namespace, VectorIndex], llm: LLM, settings: QuerySettings
    ) -> None:
        self._embedder = embedder
        self._indexes = indexes
        self._llm = llm
        self._settings = settings

    def retrieve(self, query: str, *, k: int, namespace: Namespace, min_score: float) -> list[Hit]:
        """The top k hits of one namespace, best first, with exactly this k and min_score (S22).
        No hash filter and no LLM call. Nothing here falls back to the configured top_k or
        min_score, so a run's parameters are fully explicit."""
        self._validate_query(query)
        if not 1 <= k <= self._settings.max_k:
            raise InvalidQuery(f"k must be between 1 and {self._settings.max_k}")
        if not math.isfinite(min_score) or min_score < 0:
            raise InvalidQuery("min_score must be a finite number >= 0")
        return self._search(query, k, min_score, [], namespace)

    def ask_stream(self, query: str, document_ids: Sequence[str], namespace: Namespace) -> Iterator[Message]:
        self._validate_query(query)
        if len(document_ids) > self._settings.max_document_ids:
            raise InvalidQuery(f"more than {self._settings.max_document_ids} document_ids")
        hits = self._search(query, self._settings.top_k, self._settings.min_score, document_ids, namespace)
        return self._answer(query, hits)

    def ask(self, query: str, document_ids: Sequence[str], namespace: Namespace) -> tuple[str, list[Hit]]:
        messages = list(self.ask_stream(query, document_ids, namespace))
        return "".join(m.answer for m in messages), messages[0].sources

    def _search(
        self, query: str, top_k: int, min_score: float, document_ids: Sequence[str], namespace: Namespace
    ) -> list[Hit]:
        try:
            vector = self._embedder.embed_query(query)
            hits = self._indexes[namespace].search(vector, top_k, min_score, list(document_ids))
        except DependencyUnavailable as exc:
            raise QueryUnavailable(str(exc)) from exc
        return sorted(hits, key=lambda hit: hit.score, reverse=True)

    def _answer(self, query: str, hits: list[Hit]) -> Iterator[Message]:
        yield Message(sources=hits)
        if not hits:
            # Nothing passed the threshold: say so without calling Groq, so no text leaves (D1).
            yield Message(answer=NO_RELEVANT_ANSWER)
            return
        try:
            for delta in self._llm.stream(self._settings.system_prompt, build_user_message(query, hits)):
                yield Message(answer=delta)
        except DependencyUnavailable as exc:
            raise QueryUnavailable(str(exc)) from exc

    def _validate_query(self, query: str) -> None:
        if not query.strip():
            raise InvalidQuery("query is empty")
        if len(query) > self._settings.max_query_chars:
            raise InvalidQuery(f"query is longer than {self._settings.max_query_chars} characters")
