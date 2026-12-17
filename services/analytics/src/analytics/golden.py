"""Golden item schema, strict JSONL parsing and the golden version (PRD 6.6, 7.4).

Pure: standard library and analytics.errors only. No rag import, no matcher import, so slice 1b's
image can use it without the golden dependency group.
"""

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from analytics.errors import SetupError


class ItemType(StrEnum):
    SINGLE_FACT = "single_fact"
    MULTI_SENTENCE = "multi_sentence"
    MULTI_DOC = "multi_doc"
    UNANSWERABLE = "unanswerable"


class Provenance(StrEnum):
    HUMAN = "human"
    SYNTHETIC_REVIEWED = "synthetic_reviewed"
    DRAFT = "draft"


@dataclass(frozen=True)
class Evidence:
    doc_hash: str
    text: str


@dataclass(frozen=True)
class GoldenItem:
    id: str
    question: str
    golden_answer: str
    type: ItemType
    evidence: tuple[Evidence, ...]
    tags: tuple[str, ...]
    provenance: Provenance


def _printable(raw_id: str) -> str:
    # A raw id may hold a newline or spaces; escape it so one problem stays one line.
    return raw_id.encode("unicode_escape").decode("ascii").replace(" ", "\\x20")


@dataclass(frozen=True)
class Problem:
    line: int
    item_id: str | None
    message: str

    def __str__(self) -> str:
        return f"{self.line} {_printable(self.item_id) if self.item_id else '-'} {self.message}"


@dataclass(frozen=True)
class GoldenParse:
    items: tuple[GoldenItem, ...]
    lines: Mapping[str, int]
    problems: tuple[Problem, ...]


FIELDS = ("id", "question", "golden_answer", "type", "evidence", "tags", "provenance")
EVIDENCE_FIELDS = ("doc_hash", "text")


ID_PATTERN = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
ID_MAX_LENGTH = 64
DOC_HASH_PATTERN = re.compile(r"[0-9a-f]{64}")


def _text(value: Any, path: str, problems: list[str]) -> str | None:
    if isinstance(value, str) and value.strip():
        return value
    problems.append(f"{path}: must be a non-empty string")
    return None


def _enum[E: StrEnum](kind: type[E], value: Any, path: str, problems: list[str]) -> E | None:
    try:
        return kind(value)
    except ValueError:
        allowed = ", ".join(member.value for member in kind)
        problems.append(f"{path}: must be one of {allowed}")
        return None


def _fields(raw: dict[str, Any], allowed: tuple[str, ...], path: str, problems: list[str]) -> None:
    where = f"{path}: " if path else ""
    for field in allowed:
        if field not in raw:
            problems.append(f"{where}missing field '{field}'")
    for field in raw:
        if field not in allowed:
            problems.append(f"{where}unknown field '{field}'")


def _id(value: Any, problems: list[str]) -> str | None:
    if not isinstance(value, str):
        problems.append("id: must be a string")
        return None
    if len(value) > ID_MAX_LENGTH or not ID_PATTERN.fullmatch(value):
        problems.append(
            f"id: must be lowercase letters, digits and single hyphens, at most {ID_MAX_LENGTH} characters"
        )
        return None
    return value


def _evidence(value: Any, problems: list[str]) -> tuple[Evidence, ...] | None:
    if not isinstance(value, list):
        problems.append("evidence: must be a list")
        return None
    before = len(problems)
    found: list[Evidence] = []
    for index, element in enumerate(value):
        path = f"evidence[{index}]"
        if not isinstance(element, dict):
            problems.append(f"{path}: must be an object")
            continue
        _fields(element, EVIDENCE_FIELDS, path, problems)
        doc_hash = element.get("doc_hash")
        if "doc_hash" in element and not (isinstance(doc_hash, str) and DOC_HASH_PATTERN.fullmatch(doc_hash)):
            problems.append(f"{path}.doc_hash: must be 64 lowercase hex characters")
        text = element.get("text")
        if "text" in element:
            text = _text(text, f"{path}.text", problems)
        if isinstance(doc_hash, str) and isinstance(text, str):
            found.append(Evidence(doc_hash, text))
    return tuple(found) if len(problems) == before else None


def _tags(value: Any, problems: list[str]) -> tuple[str, ...] | None:
    if not isinstance(value, list):
        problems.append("tags: must be a list")
        return None
    before = len(problems)
    seen: set[str] = set()
    for index, tag in enumerate(value):
        if not isinstance(tag, str) or not tag:
            problems.append(f"tags[{index}]: must be a non-empty string")
        elif tag in seen:
            problems.append(f"tags[{index}]: duplicate tag {tag!r}")
        else:
            seen.add(tag)
    return tuple(value) if len(problems) == before else None


def _item(raw: dict[str, Any], problems: list[str]) -> GoldenItem | None:
    _fields(raw, FIELDS, "", problems)
    # Fields that are present are checked even when others are missing, so one run shows everything.
    item_id = _id(raw["id"], problems) if "id" in raw else None
    question = _text(raw["question"], "question", problems) if "question" in raw else None
    answer = _text(raw["golden_answer"], "golden_answer", problems) if "golden_answer" in raw else None
    kind = _enum(ItemType, raw["type"], "type", problems) if "type" in raw else None
    evidence = _evidence(raw["evidence"], problems) if "evidence" in raw else None
    tags = _tags(raw["tags"], problems) if "tags" in raw else None
    provenance = _enum(Provenance, raw["provenance"], "provenance", problems) if "provenance" in raw else None
    if problems or None in (item_id, question, answer, kind, evidence, tags, provenance):
        return None
    return GoldenItem(item_id, question, answer, kind, evidence, tags, provenance)


def _reject_duplicate_keys(duplicates: list[str]):
    def hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                duplicates.append(f"duplicate key {key!r}")
            result[key] = value
        return result

    return hook


def parse_golden(text: str, *, allow_draft: bool = False) -> GoldenParse:
    items: list[GoldenItem] = []
    lines: dict[str, int] = {}
    problems: list[Problem] = []
    first_line_of: dict[str, int] = {}
    # Not splitlines(): it also splits on U+2028, U+0085 and form feeds, which can sit raw inside a
    # verbatim passage. A trailing "\r" from CRLF is JSON whitespace.
    for number, source in enumerate(text.split("\n"), start=1):
        if not source.strip():
            continue
        found: list[str] = []
        try:
            raw = json.loads(source, object_pairs_hook=_reject_duplicate_keys(found))
        except json.JSONDecodeError as error:
            problems.append(Problem(number, None, f"invalid JSON: {error.msg} (column {error.colno})"))
            continue
        except (ValueError, RecursionError) as error:
            # Int digit limit and nesting depth raise these, not JSONDecodeError.
            problems.append(Problem(number, None, f"invalid JSON: {type(error).__name__}"))
            continue
        if not isinstance(raw, dict):
            problems.append(Problem(number, None, "line must be a JSON object"))
            continue
        item_id = raw.get("id") if isinstance(raw.get("id"), str) else None
        item = _item(raw, found)
        if not allow_draft and raw.get("provenance") == Provenance.DRAFT.value:
            found.append("provenance 'draft' is only allowed in the drafts file")
            item = None
        if item_id:
            if item_id in first_line_of:
                found.append(f"duplicate id {_printable(item_id)}, first on line {first_line_of[item_id]}")
                item = None
            else:
                first_line_of[item_id] = number
        problems += [Problem(number, item_id, message) for message in found]
        if item is not None:
            items.append(item)
            lines[item.id] = number
    return GoldenParse(tuple(items), lines, tuple(problems))


@dataclass(frozen=True)
class GoldenSet:
    items: tuple[GoldenItem, ...]
    golden_version: str


class GoldenError(SetupError):
    """Every problem of a golden file, one per line, for the strict loader."""

    def __init__(self, file_name: str, problems: tuple[Problem, ...]) -> None:
        self.problems = problems
        super().__init__("\n".join(f"{file_name}:{problem}" for problem in problems))


UTF8_BOM = b"\xef\xbb\xbf"


def read_golden_text(path: Path) -> str:
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise SetupError(f"golden file not found: {path}") from None
    except OSError as error:
        raise SetupError(f"cannot read golden file {path}: {error.strerror or error}") from None
    # Strict "utf-8", not "utf-8-sig": a BOM would otherwise be silently dropped from line 1.
    if data.startswith(UTF8_BOM):
        raise SetupError(f"{path}: starts with a UTF-8 BOM; save it without one")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise SetupError(f"{path}: not valid UTF-8 (byte {error.start})") from None


def load_golden(path: Path) -> GoldenSet:
    parsed = parse_golden(read_golden_text(path))
    if parsed.problems:
        raise GoldenError(path.name, parsed.problems)
    return GoldenSet(parsed.items, golden_version(parsed.items))


def _canonical(item: GoldenItem) -> dict[str, Any]:
    return {
        "id": item.id,
        "question": item.question,
        "golden_answer": item.golden_answer,
        "type": item.type.value,
        "evidence": [{"doc_hash": e.doc_hash, "text": e.text} for e in item.evidence],
        "tags": list(item.tags),
        "provenance": item.provenance.value,
    }


def golden_version(items: Iterable[GoldenItem]) -> str:
    ordered = sorted(items, key=lambda item: item.id)
    for first, second in zip(ordered, ordered[1:]):
        if first.id == second.id:
            raise ValueError(f"duplicate id {first.id}: the order of the items would be ambiguous")
    canonical = json.dumps(
        [_canonical(item) for item in ordered], sort_keys=True, separators=(",", ":"), ensure_ascii=True
    )
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()
