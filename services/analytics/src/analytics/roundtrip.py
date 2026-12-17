"""Chunker round-trip: would a recipe's chunker keep each golden passage retrievable? (epic Decision 13)

Pure except for split_document, which imports rag lazily through one boundary function (as
analytics.extractor does), so this module loads without rag.
"""

import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from analytics import matcher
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


# A token-count drift between the chunk's character position and the document's token sequence
# happens when a split cuts a hyphenated line break; two tokens is more than that ever needs.
_DRIFT = 2
_OFFSETS = (0, -1, 1, -2, 2)


class PlacementError(Exception):
    """The chunker and the matcher disagree about a chunk; investigated, never loosened (Decision 13)."""

    def __init__(self, index: int, reason: str) -> None:
        self.index = index
        self.reason = reason
        super().__init__(f"chunk {index}: {reason}")


@dataclass(frozen=True)
class PlacedChunk:
    index: int  # position in the chunker's output
    start: int  # token span [start, end) in the document's normalized tokens
    end: int
    chunk: matcher.Chunk


def _matches_at(doc_tokens: Sequence[str], at: int, tokens: Sequence[str], allow_cut: bool) -> bool:
    count = len(tokens)
    if at < 0 or at + count > len(doc_tokens):
        return False
    window = doc_tokens[at : at + count]
    if list(window) == list(tokens):
        return True
    if not allow_cut or count < matcher.N:
        return False
    # The split cut through a word at the chunk edge: the chunk's edge token is part of the document's.
    first_ok = window[0] == tokens[0] or window[0].endswith(tokens[0])
    last_ok = window[-1] == tokens[-1] or window[-1].startswith(tokens[-1])
    return first_ok and last_ok and list(window[1:-1]) == list(tokens[1:-1])


def _find_token_start(doc_tokens: Sequence[str], expected: int, tokens: Sequence[str]) -> int | None:
    for allow_cut in (False, True):
        for offset in _OFFSETS:
            if _matches_at(doc_tokens, expected + offset, tokens, allow_cut):
                return expected + offset
    return None


def place_chunks(
    text: str, doc_tokens: Sequence[str], chunk_texts: Sequence[str], overlap: int = 0
) -> list[PlacedChunk]:
    """Token spans of the chunks in the document's normalized tokens (plan PD1).

    Every chunk is an exact substring of the text, so its character position is found with
    text.find, which resolves repeated text. The token index is derived from that position and
    checked against the document's tokens; it is never trusted unchecked.

    The splitter starts each chunk at or after the previous chunk's end minus the overlap, so the
    search starts there: an earlier identical passage inside the previous chunk is not a match."""
    placed: list[PlacedChunk] = []
    last_char = -1
    last_end = 0
    last_token = 0
    for index, chunk_text in enumerate(chunk_texts):
        tokens = matcher.normalize(chunk_text)
        if not tokens:
            continue
        char = text.find(chunk_text, max(last_char + 1, last_end - overlap))
        if char < 0:
            raise PlacementError(index, "not found in the text after the previous chunk")
        # Count tokens from the previous chunk's start, not from 0, and re-sync on the verified
        # position, so a one-token drift cannot accumulate and the cost stays linear (PD7).
        gap = len(matcher.normalize(text[last_char:char])) if last_char >= 0 else len(matcher.normalize(text[:char]))
        expected = last_token + gap
        start = _find_token_start(doc_tokens, expected, tokens)
        if start is None:
            raise PlacementError(index, f"tokens do not match the document near token {expected}")
        placed.append(PlacedChunk(index, start, start + len(tokens), matcher.prepare_chunk(chunk_text)))
        last_char, last_end, last_token = char, char + len(chunk_text), start
    return placed


def _chunk_range(indices: Sequence[int]) -> str:
    if not indices:
        return "no chunks"
    if len(indices) == 1:
        return f"chunk {indices[0]}"
    return f"chunks {min(indices)}-{max(indices)}"


def roundtrip_problems(
    passage: matcher.Passage,
    occurrences: Sequence[int],
    placed: Sequence[PlacedChunk],
    config: ChunkConfig,
    tau: float,
    full_coverage_min_overlap: int,
) -> list[str]:
    """At most one line: the first occurrence of the passage whose chunks do not cover it.

    Retrieval may return either occurrence of a repeated passage, so every occurrence must pass
    (spec agent default 5). With enough overlap a passage must reach coverage 1.0, because the
    overlap holds every boundary-crossing 3-gram; with less, a boundary can cost 1-2 tokens' 3-grams,
    so tau is the bar."""
    needed = 1.0 if config.overlap >= full_coverage_min_overlap else tau
    length = len(passage.tokens)
    for number, start in enumerate(occurrences, start=1):
        # Spans intersect strictly: a chunk that merely ends where the passage starts holds none of it.
        touching = [c for c in placed if c.start < start + length and c.end > start]
        coverage = matcher.coverage(passage, [c.chunk for c in touching])
        if coverage >= needed:
            continue
        which = f", occurrence {number} of {len(occurrences)}" if len(occurrences) > 1 else ""
        bar = "1.0" if needed == 1.0 else f"{needed:g}"
        return [
            f"round-trip {config.source} ({config.size}/{config.overlap}): coverage {coverage:.2f} "
            f"over {_chunk_range([c.index for c in touching])}, needs {bar}{which}"
        ]
    return []
