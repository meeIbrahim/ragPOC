"""In-memory fakes for every port in rag.ports.

Each records its calls in `calls` (name, args) and raises `error` from the next call when one is
set, so tests can check order and inject failures.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from types import SimpleNamespace

from rag.ports import DocumentState, DocumentStatus, Hit, IndexedDocument, IngestFailure, Point, Vector
from rag.transport.status_event import Namespace


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []
        self.error: BaseException | None = None

    def _record(self, name: str, *args) -> None:
        self.calls.append((name, args))
        if self.error is not None:
            raise self.error

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]


class FakeBlobStore(_Recorder):
    def __init__(self, objects: dict[str, bytes] | None = None) -> None:
        super().__init__()
        self.objects = dict(objects or {})

    def get(self, key: str, max_bytes: int) -> bytes:
        self._record("get", key, max_bytes)
        return self.objects[key]


class FakeParser(_Recorder):
    def __init__(self, text: str = "") -> None:
        super().__init__()
        self.text = text

    def parse(self, data: bytes) -> str:
        self._record("parse", data)
        return self.text


class FakeEmbedder(_Recorder):
    """Vectors are [len(text), 1.0, 0.0, ...] padded to dim. on_call runs before every embed
    call (e.g. to advance a fake clock past a deadline)."""

    def __init__(self, dim: int = 4, on_call: Callable[[], None] | None = None) -> None:
        super().__init__()
        self.dim = dim
        self.on_call = on_call

    def _vector(self, text: str) -> Vector:
        return ([float(len(text)), 1.0] + [0.0] * self.dim)[: self.dim]

    def embed_documents(self, texts: Sequence[str]) -> list[Vector]:
        if self.on_call:
            self.on_call()
        self._record("embed_documents", list(texts))
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> Vector:
        if self.on_call:
            self.on_call()
        self._record("embed_query", text)
        return self._vector(text)

    def dimension(self) -> int:
        self._record("dimension")
        return self.dim


class FakeIndex(_Recorder):
    """Points keyed by (hash, chunk_index), like the real deterministic ids. search returns
    `hits` (filtered by hash and min_score) so tests control scores."""

    def __init__(self, hits: Sequence[Hit] = (), exists: bool = True) -> None:
        super().__init__()
        self.points: dict[tuple[str, int], Point] = {}
        self.hits = list(hits)
        self.exists = exists

    def delete_by_hash(self, hash: str) -> None:
        self._record("delete_by_hash", hash)
        self.points = {k: p for k, p in self.points.items() if k[0] != hash}

    def upsert(self, points: Sequence[Point]) -> None:
        self._record("upsert", list(points))
        for point in points:
            self.points[(point.hash, point.chunk_index)] = point

    def search(self, vector: Vector, top_k: int, min_score: float, hashes: Sequence[str]) -> list[Hit]:
        self._record("search", vector, top_k, min_score, list(hashes))
        hits = [h for h in self.hits if (not hashes or h.hash in hashes) and h.score >= min_score]
        return sorted(hits, key=lambda h: h.score, reverse=True)[:top_k]

    def collection_exists(self) -> bool:
        self._record("collection_exists")
        return self.exists

    def count(self) -> int:
        self._record("count")
        return len(self.points)

    def clear(self) -> None:
        self._record("clear")
        self.points = {}

    def count_for(self, hash: str) -> int:
        return sum(1 for k in self.points if k[0] == hash)


class FakeLLM(_Recorder):
    """Yields `deltas`; with fail_after=n it raises `failure` after yielding n deltas."""

    def __init__(self, deltas: Sequence[str] = ("an ", "answer"), fail_after: int | None = None,
                 failure: BaseException | None = None) -> None:
        super().__init__()
        self.deltas = list(deltas)
        self.fail_after = fail_after
        self.failure = failure
        self.yielded = 0

    def stream(self, system: str, user: str) -> Iterator[str]:
        self._record("stream", system, user)
        for i, delta in enumerate(self.deltas):
            if self.fail_after is not None and i == self.fail_after:
                raise self.failure or RuntimeError("fake LLM failure")
            self.yielded += 1
            yield delta


class FakeRegistry(_Recorder):
    def __init__(self, indexed: Sequence[str] = ()) -> None:
        super().__init__()
        # Pre-indexed hashes are user documents with no row details (None); registered ones keep theirs.
        self.rows: dict[tuple[str, Namespace], IndexedDocument | None] = {
            (hash, Namespace.USER): None for hash in indexed
        }
        self.failures: dict[tuple[str, Namespace], IngestFailure] = {}

    def exists(self, hash: str, namespace: Namespace) -> bool:
        self._record("exists", hash, namespace)
        return (hash, namespace) in self.rows

    def register(self, document: IndexedDocument) -> None:
        self._record("register", document)
        self.rows.setdefault((document.hash, document.namespace), document)

    def record_failure(self, failure: IngestFailure) -> None:
        self._record("record_failure", failure)
        stored = self.failures.get((failure.hash, failure.namespace))
        if stored is None or failure.attempts >= stored.attempts:
            self.failures[(failure.hash, failure.namespace)] = failure

    def failure(self, hash: str, namespace: Namespace) -> IngestFailure | None:
        self._record("failure", hash, namespace)
        return self.failures.get((hash, namespace))

    def count(self, namespace: Namespace) -> int:
        self._record("count", namespace)
        return sum(1 for _, ns in self.rows if ns == namespace)

    def clear(self, namespace: Namespace) -> None:
        self._record("clear", namespace)
        self.rows = {key: row for key, row in self.rows.items() if key[1] != namespace}
        self.failures = {key: f for key, f in self.failures.items() if key[1] != namespace}


class FakeRegistryReader(_Recorder):
    """states() answers from `known` (hash -> DocumentState); any other hash is NOT_INDEXED."""

    def __init__(self, known: dict[str, DocumentState] | None = None) -> None:
        super().__init__()
        self.known = dict(known or {})

    def states(self, namespace: Namespace, hashes: Sequence[str]) -> list[DocumentState]:
        self._record("states", namespace, list(hashes))
        return [self.known.get(h, DocumentState(h, DocumentStatus.NOT_INDEXED)) for h in hashes]


class FakeFailureRecorder:
    """Records failures into `records`. With `log` (a list shared with other fakes) every call
    also appends "record:<hash>:<namespace>:<attempts>", so tests can check order. Each
    exception in `errors` is raised by one call, then calls work again."""

    def __init__(self, log: list[str] | None = None) -> None:
        self.records: list[IngestFailure] = []
        self.errors: list[BaseException] = []
        self.calls = 0
        self._log = log

    def record_failure(self, failure: IngestFailure) -> None:
        self.calls += 1
        if self._log is not None:
            self._log.append(f"record:{failure.hash}:{failure.namespace.value}:{failure.attempts}")
        if self.errors:
            raise self.errors.pop(0)
        self.records.append(failure)


class FakeQdrantServer:
    """Collections and aliases as a real Qdrant 1.19 server reports them (probed 2026-12-16):
    creating over an existing collection is 409, over an alias 400; an alias over a collection
    name is 409, to a missing target 404. `QdrantClient(":memory:")` does not behave like that
    (it allows an alias over a real collection), so it is not used.

    `fail_next(method, error)` makes the next call of that method raise, and `before(method, hook)`
    runs a hook first, so a test can create the name just before the call, like a second run."""

    def __init__(self) -> None:
        self.collections: dict[str, SimpleNamespace] = {}
        self.aliases: dict[str, str] = {}
        self.calls: list[tuple[str, str]] = []
        self._fail: dict[str, BaseException] = {}
        self._before: dict[str, Callable[[], None]] = {}

    # ---- test controls
    def fail_next(self, method: str, error: BaseException) -> None:
        self._fail[method] = error

    def before(self, method: str, hook: Callable[[], None]) -> None:
        self._before[method] = hook

    def add_collection(self, name: str, size: int = 2560, distance=None, payload_schema=None) -> None:
        from qdrant_client.models import Distance

        vectors = SimpleNamespace(size=size, distance=distance or Distance.COSINE, multivector_config=None)
        self.collections[name] = SimpleNamespace(vectors=vectors, payload_schema=dict(payload_schema or {}))

    @staticmethod
    def response(status: int):
        import httpx
        from qdrant_client.http.exceptions import UnexpectedResponse

        return UnexpectedResponse(status, "fake", b"", httpx.Headers())

    # ---- the client calls the code under test uses
    def _enter(self, method: str, name: str) -> None:
        self.calls.append((method, name))
        if method in self._before:
            self._before.pop(method)()
        if method in self._fail:
            raise self._fail.pop(method)

    def _resolve(self, name: str) -> str | None:
        name = self.aliases.get(name, name)
        return name if name in self.collections else None

    def collection_exists(self, name: str) -> bool:
        self._enter("collection_exists", name)
        return name in self.collections or name in self.aliases

    def get_collection(self, name: str):
        self._enter("get_collection", name)
        target = self._resolve(name)
        if target is None:
            raise self.response(404)
        found = self.collections[target]
        return SimpleNamespace(
            config=SimpleNamespace(params=SimpleNamespace(vectors=found.vectors)),
            payload_schema=found.payload_schema,
        )

    def create_collection(self, collection_name: str, vectors_config, hnsw_config=None, **_ignored) -> bool:
        self._enter("create_collection", collection_name)
        if collection_name in self.aliases:
            raise self.response(400)
        if collection_name in self.collections:
            raise self.response(409)
        self.collections[collection_name] = SimpleNamespace(
            vectors=SimpleNamespace(size=vectors_config.size, distance=vectors_config.distance, multivector_config=None),
            payload_schema={},
        )
        return True

    def update_collection_aliases(self, change_aliases_operations, **_ignored) -> bool:
        for operation in change_aliases_operations:
            alias, target = operation.create_alias.alias_name, operation.create_alias.collection_name
            self._enter("update_collection_aliases", alias)
            if alias in self.collections:
                raise self.response(409)
            if target not in self.collections:
                raise self.response(404)
            self.aliases[alias] = target
        return True

    def get_aliases(self):
        self._enter("get_aliases", "")
        return SimpleNamespace(
            aliases=[SimpleNamespace(alias_name=a, collection_name=c) for a, c in self.aliases.items()]
        )

    def create_payload_index(self, collection_name: str, field_name: str, field_schema, wait: bool = True, **_ignored):
        self._enter("create_payload_index", collection_name)
        target = self._resolve(collection_name)
        if target is None:
            raise self.response(404)
        self.collections[target].payload_schema[field_name] = SimpleNamespace(data_type=field_schema.value)
        return True
