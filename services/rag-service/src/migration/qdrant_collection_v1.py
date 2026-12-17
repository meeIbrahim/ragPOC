import logging
from collections.abc import Callable

from qdrant_client.http.exceptions import UnexpectedResponse
from qdrant_client.models import CreateAlias, CreateAliasOperation, Distance, HnswConfigDiff, VectorParams

from rag.adapters.sqlite_index_registry import SqliteIndexRegistry
from rag.core import config_reader, qdrant_manager
from rag.core.config_reader import RagConfig
from rag.core.fingerprint import LEGACY_FINGERPRINT, collection_name, config_fingerprint, index_name
from rag.transport.status_event import Namespace

logger = logging.getLogger(__name__)

# Qdrant answers 409 for "already exists", and 400 when a collection is created under the name of
# an alias (probed against 1.19). Both mean another run may have just made the name.
_ALREADY_THERE = (400, 409)


def ensure_collections(rag: RagConfig, client, count_rows: Callable[[Namespace], int]) -> None:
    """Make both namespaces' collection names resolve; never replace data. Per name, the first
    matching row of the spec's table applies: (a) it resolves, (b) the legacy `pdf-fixed`
    collection becomes the `user` name through an alias, (c) the registry says documents are
    indexed but the collection is gone, (d) create it."""
    for namespace in (Namespace.USER, Namespace.EVAL):
        name = collection_name(rag, namespace)
        legacy = (
            namespace is Namespace.USER
            and config_fingerprint(rag) == LEGACY_FINGERPRINT
            and client.collection_exists(rag.collection_prefix)
        )
        if client.collection_exists(name):
            _validate(client, name, rag.embedding_dim)
            if legacy:
                _warn_unless_alias(client, name, rag.collection_prefix)
            logger.info("Collection %s exists", name)
        elif legacy:
            _validate(client, rag.collection_prefix, rag.embedding_dim)
            _create(client, name, rag.embedding_dim, lambda: _create_alias(client, name, rag.collection_prefix))
            logger.info("Collection %s aliased to %s", name, rag.collection_prefix)
        elif row_count := count_rows(namespace):
            raise RuntimeError(
                f"collection {name!r} is missing, but the registry has {row_count} {namespace.value} "
                "document row(s) that say they are indexed. Either restore the Qdrant data, or clear "
                f"the rows with `make reset_index ARGS=\"--namespace {namespace.value} --yes\"`, run "
                "`make run_migrations` again and "
                "re-ingest the documents."
            )
        else:
            _create(client, name, rag.embedding_dim, lambda: _create_collection(client, name, rag.embedding_dim))
            logger.info("Collection %s created (vector size %d)", name, rag.embedding_dim)


def _create_collection(client, name: str, dim: int) -> None:
    client.create_collection(
        collection_name=name,
        vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
        hnsw_config=HnswConfigDiff(m=4, ef_construct=100, full_scan_threshold=10),
    )


def _create_alias(client, alias: str, target: str) -> None:
    client.update_collection_aliases(
        change_aliases_operations=[CreateAliasOperation(create_alias=CreateAlias(collection_name=target, alias_name=alias))]
    )


def _create(client, name: str, dim: int, make: Callable[[], None]) -> None:
    """Run `make`. If it fails because another run just made the name, validate what exists and
    carry on; any other error, or a name that still does not resolve, is the original error."""
    try:
        make()
    except UnexpectedResponse as exc:
        if exc.status_code not in _ALREADY_THERE or not client.collection_exists(name):
            raise
        _validate(client, name, dim)


def _validate(client, name: str, dim: int) -> None:
    QdrantCollection._check_existing(name, dim, client.get_collection(name).config.params.vectors)


def _warn_unless_alias(client, name: str, legacy_name: str) -> None:
    aliases = client.get_aliases().aliases
    if not any(a.alias_name == name and a.collection_name == legacy_name for a in aliases):
        logger.warning(
            "%s is a real collection while the legacy collection %s also exists. Keeping %s; the "
            "points in %s are not searchable until you re-ingest, or delete %s and run the "
            "migration again to alias it.",
            name, legacy_name, name, legacy_name, name,
        )


class QdrantCollection:
    desc = "Create Qdrant Collections"

    def __init__(self, client=None, count_rows: Callable[[Namespace], int] | None = None):
        self._client = client
        self._count_rows = count_rows

    def run(self):
        config = config_reader.get_config()
        rag = config.rag
        if rag.embedding_dim <= 0:
            raise RuntimeError(
                "rag.embedding_dim must be > 0 to create the collection: set it to the output "
                f"size of the embedding model {rag.embedding_model!r} in config.toml"
            )

        client = self._client or qdrant_manager.get_client()
        count_rows = self._count_rows or SqliteIndexRegistry(index_name(rag), config.sqlite.dir).count
        ensure_collections(rag, client, count_rows)

    @staticmethod
    def _check_existing(name, dim, vectors):
        drop = "drop the collection and run the migration again (this deletes its indexed vectors)"
        size = getattr(vectors, "size", None)
        if size is None:  # a dict of named vectors: this service writes one unnamed vector
            raise RuntimeError(
                f"collection {name!r} uses named or sparse vectors, but this service needs one "
                f"unnamed dense vector; {drop}."
            )
        if size != dim:
            raise RuntimeError(
                f"collection {name!r} exists with vector size {size} but rag.embedding_dim is "
                f"{dim}. Fix embedding_dim, or {drop}."
            )
        if getattr(vectors, "multivector_config", None) is not None:
            raise RuntimeError(
                f"collection {name!r} is a multivector collection, but this service writes one "
                f"dense vector per chunk; {drop}."
            )
        distance = getattr(vectors, "distance", None)
        if distance != Distance.COSINE:
            raise RuntimeError(
                f"collection {name!r} uses distance {distance}, but retrieval scores assume "
                f"cosine; {drop}."
            )
