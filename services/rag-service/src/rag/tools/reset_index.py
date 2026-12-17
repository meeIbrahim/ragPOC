"""Dev tool: empty one namespace's index so documents can be re-ingested (spec R8b, D10).

    python -m rag.tools.reset_index --namespace {user,eval} [--config PATH] [--yes]
    make reset_index ARGS="--namespace eval --yes"

Deletes every point in that namespace's collection, and its indexed_documents rows and failure
records; keeps the collection, its payload index and the tables. The other namespace is not
touched. --namespace has no default, so a mistyped command cannot clear `user`. Without --yes
it only prints what it would delete. It acts on whatever the config points at: never point it
at shared data.

Not needed after changing an index input (chunk_size, embedding model and so on): the new
fingerprint has its own registry and collections, so run `make run_migrations` and re-ingest.
Use it to start over, or to repair lost Qdrant data: it still clears the rows when the
collection no longer exists.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from rag.core import config_reader, wiring
from rag.core.fingerprint import collection_name
from rag.core.startup import StartupError, check_registry
from rag.ports import DependencyUnavailable, IndexRegistry, VectorIndex
from rag.transport.status_event import Namespace

EXIT_OK = 0
EXIT_NOT_CONFIRMED = 1
EXIT_ERROR = 2


def run(index: VectorIndex, registry: IndexRegistry, collection: str, namespace: Namespace, yes: bool) -> int:
    # A dropped collection (e.g. after an embedding_dim change) still leaves registry rows that
    # would make every re-ingest skip, so the rows are cleared either way.
    exists = index.collection_exists()
    points, rows = (index.count() if exists else 0), registry.count(namespace)
    where = f"{points} points from {collection!r}" if exists else f"no points ({collection!r} does not exist)"
    rows_text = f"{rows} {namespace.value} indexed_documents rows"
    if not yes:
        print(f"would delete {where} and {rows_text}; run again with --yes to do it")
        return EXIT_NOT_CONFIRMED
    # Rows first: a crash in between leaves points without rows, which re-ingest replaces.
    registry.clear(namespace)
    if exists:
        index.clear()
    print(f"deleted {where} and {rows_text}")
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m rag.tools.reset_index", description=__doc__.splitlines()[0])
    parser.add_argument("--config", help="path to config.toml (default: $RAG_CONFIG, else the repo's config.toml)")
    parser.add_argument("--namespace", type=Namespace, choices=list(Namespace), required=True,
                        help="the index to clear")
    parser.add_argument("--yes", action="store_true", help="really delete")
    args = parser.parse_args(argv)
    try:
        config = config_reader.load(args.config)
        registry = wiring.registry(config)
        check_registry(registry)
        collection = collection_name(config.rag, args.namespace)
        return run(wiring.index(config, args.namespace), registry, collection, args.namespace, args.yes)
    except (config_reader.ConfigError, DependencyUnavailable, StartupError) as exc:
        print(exc, file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
