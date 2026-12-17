# Pure matching logic shared by lint (feature 5) and the slice 1b scorer. Standard library only:
# no I/O and no `rag` import, so "lint passes" and "a perfect chunk scores 1.0" mean the same thing.
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

# The n-gram size is a code constant, not config: changing it changes what coverage means.
N = 3

# Bump on any change to normalization, n-gram formation, coverage, hit or containment logic.
# tests/test_matcher_version.py fails when behaviour changes without a bump.
MATCHER_VERSION = "1"

_SOFT_HYPHEN = "\u00ad"
# word char, hyphen (-, U+2010, U+2011), optional blanks, newline, optional whitespace, word char
_LINE_BREAK_HYPHEN = re.compile(r"(?<=\w)[-\u2010\u2011][ \t\r]*\n\s*(?=\w)")
_TOKEN = re.compile(r"\w+")
_PIECE = re.compile(r"\s+|\S+")


def normalize(text: str) -> list[str]:
    text = unicodedata.normalize("NFKC", text).casefold()
    # casefold can leave decomposed forms (e.g. U+01F0), so normalize again for stable tokens
    text = unicodedata.normalize("NFKC", text)
    text = text.replace(_SOFT_HYPHEN, "")
    text = _LINE_BREAK_HYPHEN.sub("", text)
    return _TOKEN.findall(text)


def _fold(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text).casefold()
    return unicodedata.normalize("NFKC", folded).replace(_SOFT_HYPHEN, "")


def normalize_spans(text: str) -> list[tuple[str, int, int]]:
    """normalize(text) with each token's [start, end) span in the original text. A token's span runs
    from the first to the last original character it came from, so a hyphen-rejoined token covers
    both raw parts and a ligature token covers exactly the ligature."""
    chars: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    # NFKC never composes across whitespace, so each piece can be folded on its own.
    for piece in _PIECE.finditer(text):
        raw, offset = piece.group(), piece.start()
        if raw.isascii():
            for i, char in enumerate(raw.casefold()):
                chars.append(char)
                starts.append(offset + i)
                ends.append(offset + i + 1)
            continue
        whole = _fold(raw)
        # A base character composes with the combining marks after it, so fold per cluster. Two
        # tokens in one piece (a.e\u0301te) then never share a span.
        clusters: list[tuple[int, int]] = []
        for i, char in enumerate(raw):
            if clusters and unicodedata.combining(char):
                clusters[-1] = (clusters[-1][0], i + 1)
            else:
                clusters.append((i, i + 1))
        per_cluster = [_fold(raw[lo:hi]) for lo, hi in clusters]
        if "".join(per_cluster) == whole:
            for (lo, hi), folded in zip(clusters, per_cluster):
                for char in folded:
                    chars.append(char)
                    starts.append(offset + lo)
                    ends.append(offset + hi)
        else:
            # Folding does not split at cluster edges: every output character maps to the whole piece.
            for char in whole:
                chars.append(char)
                starts.append(offset)
                ends.append(piece.end())
    folded_text = "".join(chars)
    keep = [True] * len(folded_text)
    for match in _LINE_BREAK_HYPHEN.finditer(folded_text):
        for i in range(match.start(), match.end()):
            keep[i] = False
    joined = "".join(char for char, kept in zip(chars, keep) if kept)
    kept_starts = [s for s, kept in zip(starts, keep) if kept]
    kept_ends = [e for e, kept in zip(ends, keep) if kept]
    spans = [(m.group(), kept_starts[m.start()], kept_ends[m.end() - 1]) for m in _TOKEN.finditer(joined)]
    if [token for token, _, _ in spans] != normalize(text):
        raise RuntimeError("normalize_spans disagrees with normalize")
    return spans


def grams(tokens: Sequence[str]) -> frozenset[tuple[str, ...]]:
    return frozenset(tuple(tokens[i : i + N]) for i in range(len(tokens) - N + 1))


@dataclass(frozen=True)
class Passage:
    tokens: tuple[str, ...]
    text: str


@dataclass(frozen=True)
class Chunk:
    grams: frozenset[tuple[str, ...]]


def prepare_passage(text: str) -> Passage:
    tokens = tuple(normalize(text))
    if len(tokens) < N:
        raise ValueError(f"a passage needs at least {N} tokens, got {len(tokens)}")
    return Passage(tokens=tokens, text=text)


def prepare_chunk(text: str) -> Chunk:
    # Formed per chunk only: a 3-gram never spans the end of one chunk and the start of the next.
    return Chunk(grams=grams(normalize(text)))


def coverage(passage: Passage, chunks: Sequence[Chunk]) -> float:
    available: set[tuple[str, ...]] = set()
    for chunk in chunks:
        available |= chunk.grams
    tokens = passage.tokens
    covered: set[int] = set()
    for start in range(len(tokens) - N + 1):
        if tuple(tokens[start : start + N]) in available:
            covered.update(range(start, start + N))
    return len(covered) / len(tokens)


def _check_k(k: int) -> None:
    if k <= 0:
        raise ValueError(f"k must be positive, got {k}")


def _check_passages(passages: Sequence[Passage]) -> None:
    # An unanswerable item has no passages and must never reach scoring.
    if not passages:
        raise ValueError("passages must not be empty")


def _check_tau(tau: float) -> None:
    if not 0 < tau <= 1:
        raise ValueError(f"tau must be in (0, 1], got {tau}")


def coverage_at_k(passage: Passage, chunks: Sequence[Chunk], k: int) -> float:
    _check_k(k)
    return coverage(passage, chunks[:k])


def best_coverage_at_k(passages: Sequence[Passage], chunks: Sequence[Chunk], k: int) -> float:
    _check_k(k)
    _check_passages(passages)
    return max(coverage(passage, chunks[:k]) for passage in passages)


def hit_at_k(passages: Sequence[Passage], chunks: Sequence[Chunk], k: int, tau: float) -> bool:
    _check_tau(tau)
    return best_coverage_at_k(passages, chunks, k) >= tau


def first_hit_rank(passages: Sequence[Passage], chunks: Sequence[Chunk], tau: float) -> int | None:
    _check_passages(passages)
    _check_tau(tau)
    for k in range(1, len(chunks) + 1):
        if hit_at_k(passages, chunks, k, tau):
            return k
    return None


@dataclass(frozen=True)
class Containment:
    occurrences: tuple[int, ...]
    matched_prefix: int
    prefix_at: int | None
    expected: str | None
    found: str | None

    @property
    def contained(self) -> bool:
        return len(self.occurrences) > 0


def containment(passage: Passage, doc_tokens: Sequence[str]) -> Containment:
    """Contiguous occurrences of the passage in the document, plus the longest passage prefix found
    anywhere, which lint turns into a mismatch hint. Token indices only."""
    tokens = passage.tokens
    occurrences: list[int] = []
    best_len = 0
    best_at: int | None = None
    for start, token in enumerate(doc_tokens):
        if token != tokens[0]:
            continue
        length = 1
        while length < len(tokens) and start + length < len(doc_tokens) and doc_tokens[start + length] == tokens[length]:
            length += 1
        if length == len(tokens):
            occurrences.append(start)
        if length > best_len:
            best_len, best_at = length, start
    if occurrences:
        return Containment(tuple(occurrences), len(tokens), occurrences[0], None, None)
    found = None
    if best_at is not None and best_at + best_len < len(doc_tokens):
        found = doc_tokens[best_at + best_len]
    return Containment((), best_len, best_at, tokens[best_len], found)
