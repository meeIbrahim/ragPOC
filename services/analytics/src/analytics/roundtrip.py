"""Chunker round-trip: would a recipe's chunker keep each golden passage retrievable? (epic Decision 13)

Pure except for split_document, which imports rag lazily through one boundary function (as
analytics.extractor does), so this module loads without rag.
"""

import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from analytics.errors import SetupError
from analytics.paths import find_eval_root


@dataclass(frozen=True)
class ChunkConfig:
    source: str  # display name, e.g. "deploy/config.compose.toml"
    size: int
    overlap: int


def _display(path: Path) -> str:
    resolved = path.resolve()
    root = find_eval_root(resolved.parent)
    return str(resolved.relative_to(root)) if root is not None else str(path)


def _integer(table: dict, key: str, problems: list[str]) -> int | None:
    if key not in table:
        problems.append(f"missing rag.{key}")
        return None
    value = table[key]
    # bool is an int subclass, but `chunk_size = true` is a typo, not a size
    if isinstance(value, bool) or not isinstance(value, int):
        problems.append(f"rag.{key} must be an integer, got {value!r}")
        return None
    return value


def _load_one(path: Path) -> ChunkConfig:
    name = _display(path)
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as error:
        raise SetupError(f"{name}: cannot read ({error.strerror or error})") from None
    except UnicodeDecodeError:
        raise SetupError(f"{name}: cannot read (not valid UTF-8)") from None
    try:
        data = tomllib.loads(raw)
    except tomllib.TOMLDecodeError as error:
        raise SetupError(f"{name}: not valid TOML ({error})") from None
    table = data.get("rag")
    if not isinstance(table, dict):
        raise SetupError(f"{name}: missing [rag] table")
    problems: list[str] = []
    size = _integer(table, "chunk_size", problems)
    overlap = _integer(table, "chunk_overlap", problems)
    if size is not None and size < 1:
        problems.append(f"rag.chunk_size must be at least 1, got {size}")
    if overlap is not None and overlap < 0:
        problems.append(f"rag.chunk_overlap must be at least 0, got {overlap}")
    elif size is not None and overlap is not None and size >= 1 and overlap >= size:
        problems.append(f"rag.chunk_overlap must be less than rag.chunk_size ({overlap} >= {size})")
    if problems or size is None or overlap is None:
        raise SetupError(f"{name}: " + "; ".join(problems))
    return ChunkConfig(source=name, size=size, overlap=overlap)


def load_chunk_configs(paths: Sequence[Path]) -> list[ChunkConfig]:
    """The numbers come from the recipe config files, never copied into analytics (owner decision 2)."""
    return [_load_one(path) for path in paths]


def split_document(text: str, name: str, config: ChunkConfig) -> list[str]:
    """The one place that imports the recipe's chunker."""
    from rag.ingest.chunking import split

    return split(text, Path(name).suffix, config.size, config.overlap)
