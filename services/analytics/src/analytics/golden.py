"""Golden item schema, strict JSONL parsing and the golden version (PRD 6.6, 7.4).

Pure: standard library and analytics.errors only. No rag import, no matcher import, so slice 1b's
image can use it without the golden dependency group.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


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


@dataclass(frozen=True)
class Problem:
    line: int
    item_id: str | None
    message: str

    def __str__(self) -> str:
        return f"{self.line} {self.item_id or '-'} {self.message}"


@dataclass(frozen=True)
class GoldenParse:
    items: tuple[GoldenItem, ...]
    lines: Mapping[str, int]
    problems: tuple[Problem, ...]


FIELDS = ("id", "question", "golden_answer", "type", "evidence", "tags", "provenance")


def _item(raw: dict[str, Any], problems: list[str]) -> GoldenItem | None:
    for field in FIELDS:
        if field not in raw:
            problems.append(f"missing field '{field}'")
    for field in raw:
        if field not in FIELDS:
            problems.append(f"unknown field '{field}'")
    if problems:
        return None
    return GoldenItem(
        id=raw["id"],
        question=raw["question"],
        golden_answer=raw["golden_answer"],
        type=ItemType(raw["type"]),
        evidence=tuple(Evidence(e["doc_hash"], e["text"]) for e in raw["evidence"]),
        tags=tuple(raw["tags"]),
        provenance=Provenance(raw["provenance"]),
    )


def parse_golden(text: str, *, allow_draft: bool = False) -> GoldenParse:
    items: list[GoldenItem] = []
    lines: dict[str, int] = {}
    problems: list[Problem] = []
    for number, source in enumerate(text.splitlines(), start=1):
        if not source.strip():
            continue
        found: list[str] = []
        item = _item(json.loads(source), found)
        problems += [Problem(number, None, message) for message in found]
        if item is not None:
            items.append(item)
            lines[item.id] = number
    return GoldenParse(tuple(items), lines, tuple(problems))
