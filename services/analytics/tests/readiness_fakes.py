"""Stand-ins for the readiness loop tests (epic 3 #4, plan PD1).

A plain module, not a conftest: a sub-conftest would shadow the top-level `conftest` that tests
import by name (#1 gotcha). FakeStop advances the shared FakeClock on every wait, so a test drives
minutes of PREPARING without sleeping, and the store and the loop see one timeline (PD2).
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from analytics.ingest_driver import IngestError, PublishResult
from analytics.manifest import Document
from analytics.recipe_client import DocumentState, IndexStatusResult

FINGERPRINT = "fp-a"

# A script entry: a ready result, a function of the requested hashes, or an exception to raise.
ScriptEntry = IndexStatusResult | Callable[[Sequence[str]], IndexStatusResult] | BaseException


def docs(count: int) -> list[Document]:
    return [
        Document(
            path=f"d{i}.md",
            doc_hash=hashlib.sha256(f"doc {i}".encode()).hexdigest(),
            source_url="https://example.org",
            license="CC-BY-4.0",
            title=f"Doc {i}",
            text_sha256="0" * 64,
        )
        for i in range(count)
    ]


def state(doc_hash: str, spec: str | tuple) -> DocumentState:
    """spec is "INDEXED", "NOT_INDEXED" or ("FAILED", attempts, reason, retryable)."""
    if isinstance(spec, tuple):
        _, attempts, reason, retryable = spec
        return DocumentState(hash=doc_hash, status="FAILED", attempts=attempts, reason=reason, retryable=retryable)
    return DocumentState(hash=doc_hash, status=spec, attempts=0, reason="", retryable=False)


def status(documents: Sequence[Document], *specs: str | tuple, fingerprint: str = FINGERPRINT) -> IndexStatusResult:
    """One result over all documents; a single spec applies to every document."""
    if len(specs) == 1:
        specs = specs * len(documents)
    assert len(specs) == len(documents)
    return IndexStatusResult(
        fingerprint=fingerprint,
        documents=tuple(state(d.doc_hash, s) for d, s in zip(documents, specs, strict=True)),
    )


@dataclass
class FakeRecipeClient:
    script: list[ScriptEntry]
    name: str = "A"
    calls: list[list[str]] = field(default_factory=list)

    def index_status(self, hashes: Sequence[str]) -> IndexStatusResult:
        self.calls.append(list(hashes))
        # each call takes the next entry; the last entry repeats
        entry = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(entry, BaseException):
            raise entry
        if callable(entry):
            return entry(hashes)
        return entry


@dataclass
class FakeDriver:
    recipe_name: str = "A"
    sent: list[tuple[str, int]] = field(default_factory=list)
    raise_on: int | None = None  # 1-based publish call that raises IngestError
    calls: int = 0
    clock: Callable[[], object] | None = None
    sent_at: list[object] = field(default_factory=list)  # clock time of each successful publish

    def publish(self, document: Document, attempts: int) -> PublishResult:
        self.calls += 1
        if self.raise_on == self.calls:
            raise IngestError(self.recipe_name, document.path, "MinIO put", "MaxRetryError: refused")
        self.sent.append((document.doc_hash, attempts))
        self.sent_at.append(self.clock() if self.clock is not None else None)
        return PublishResult(hash=document.doc_hash, attempts=attempts, entry_id=f"{len(self.sent)}-0")


class FakeStop:
    def __init__(self, clock, set_after: int | None = None) -> None:
        self._clock = clock
        self._set = False
        self._set_after = set_after
        self.waits = 0

    def set(self) -> None:
        self._set = True

    def is_set(self) -> bool:
        return self._set

    def wait(self, timeout: float) -> bool:
        self.waits += 1
        if self._set_after is not None and self.waits >= self._set_after:
            self._set = True
        if not self._set:
            self._clock.advance(timeout)
        return self._set
