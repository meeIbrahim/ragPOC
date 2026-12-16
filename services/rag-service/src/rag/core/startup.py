"""Checks the consumer and the server run before doing any work (spec R5, R7, A7, A8).

Each failure is a StartupError whose message says how to fix it; entry points log it and exit.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from rag.core import fingerprint
from rag.core.config_reader import RagConfig
from rag.ports import DependencyUnavailable, Embedder, ModelNotAvailable, VectorIndex
from rag.transport.status_event import Namespace


class StartupError(Exception):
    """The process cannot start; the message says how to fix it.

    transient: a dependency is unreachable, so a restart may succeed (entry points exit 1 and
    compose restarts them). Otherwise the setup is wrong and only a fix helps (exit 2)."""

    def __init__(self, message: str, transient: bool = False) -> None:
        super().__init__(message)
        self.transient = transient


def log_fingerprint(rag: RagConfig, logger: logging.Logger) -> None:
    """One INFO line with the live index fingerprint and its inputs, so an operator can confirm it
    (feature 6's alias depends on it). Call it before any dependency check, so it is visible even
    when startup then fails. The JSON is the exact string that is hashed; it holds no secrets."""
    inputs = fingerprint.canonical_json(fingerprint.fingerprint_inputs(rag))
    logger.info("index fingerprint %s %s", fingerprint.config_fingerprint(rag), inputs)


def check_embedding_dim(embedder: Embedder, expected: int, model: str) -> None:
    """The model's output size must match the collection's, or every upsert would fail later."""
    try:
        actual = embedder.dimension()
    except ModelNotAvailable:
        raise StartupError(f"embedding model {model!r} is not available in Ollama: run `ollama pull {model}`") from None
    except DependencyUnavailable as exc:
        raise StartupError(f"cannot reach the embedder to check its dimension ({exc})", transient=True) from None
    if actual != expected:
        raise StartupError(
            f"embedding model {model!r} outputs {actual} dimensions but [rag].embedding_dim is {expected}: "
            "set embedding_dim to the model's size, drop the Qdrant collection, run `make run_migrations` "
            "(a new fingerprint has no registry file until then), then `make reset_index ARGS=--yes` "
            "to clear any old points and rows; or use the model the collection was built for"
        )


def check_collection(index: VectorIndex, name: str) -> None:
    try:
        exists = index.collection_exists()
    except DependencyUnavailable as exc:
        raise StartupError(f"cannot reach Qdrant to check collection {name!r} ({exc})", transient=True) from None
    if not exists:
        raise StartupError(f"Qdrant collection {name!r} does not exist: run `make run_migrations`")


def check_collections(rag: RagConfig, index_for: Callable[[Namespace], VectorIndex]) -> None:
    """Both namespaces' names must resolve. Nothing is created here: only `make run_migrations`
    creates collections, because a process that cannot see the registry would otherwise replace
    lost user vectors with an empty collection. `index_for` is passed in because wiring imports
    this module."""
    for namespace in Namespace:
        check_collection(index_for(namespace), fingerprint.collection_name(rag, namespace))


class MigratedRegistry(Protocol):
    @property
    def path(self) -> Path: ...

    def is_migrated(self) -> bool: ...


def check_registry(registry: MigratedRegistry) -> None:
    """Without the migration every job would fail as a retryable INTERNAL, until center marked
    the user documents FAILED. A config change that alters the fingerprint needs it too: the new
    index has no registry file yet."""
    if not registry.is_migrated():
        raise StartupError(
            f"the registry {registry.path} is not migrated: stop the consumer if it is running, "
            "then run `make run_migrations`"
        )

