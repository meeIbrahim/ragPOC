"""`analytics golden lint`: every rule that keeps a bad label out of the golden set.

lint() is a pure result function (problems, warnings, summary); cmd_lint only orders the setup
checks, formats and picks the exit code, as analytics.corpus does.
"""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from analytics import corpus, extractor, matcher
from analytics.config import Config
from analytics.golden import GoldenItem, GoldenParse, ItemType, Problem, golden_version, parse_golden, read_golden_text
from analytics.manifest import Manifest
from analytics.paths import CorpusPaths

Progress = Callable[[int, int, str], None]

# Rule order inside one item: a problem line sorts by file, line, then this.
LOADER, ID_DUP, QUESTION_DUP, TYPE, MEMBERSHIP, PASSAGE, LEAKAGE = range(7)


@dataclass(frozen=True)
class Summary:
    by_type: dict[str, int]
    by_provenance: dict[str, int]
    by_document: dict[str, int]
    golden_version: str
    drafts: int | None


@dataclass(frozen=True)
class LintResult:
    problems: list[str]
    warnings: list[str]
    summary: Summary | None
    items_with_problems: int


@dataclass(frozen=True)
class _Source:
    name: str
    order: int
    parsed: GoldenParse


class _Run:
    def __init__(self, manifest: Manifest, texts: dict[str, str], config: Config) -> None:
        self.manifest = manifest
        self.texts = texts
        self.config = config
        self.found: list[tuple[tuple[int, int, int, int], str, tuple[int, int] | None]] = []

    def add(self, source: _Source, line: int, item_id: str | None, rule: int, message: str) -> None:
        text = f"{source.name}:{Problem(line, item_id, message)}"
        key = (source.order, line, rule, len(self.found))
        self.found.append((key, text, (source.order, line)))

    def sorted_problems(self) -> list[str]:
        return [text for _, text, _ in sorted(self.found)]

    def items_with_problems(self) -> int:
        return len({where for _, _, where in self.found if where is not None})


def _check_cross_file(run: _Run, sources: list[_Source]) -> set[tuple[int, str]]:
    """Id and question uniqueness across both files. Returns (file order, id) of copied items, which
    the later rules skip so one mistake is one line."""
    first_id: dict[str, tuple[str, int]] = {}
    first_question: dict[tuple[str, ...], tuple[str, int, str]] = {}
    copies: set[tuple[int, str]] = set()
    for source in sources:
        for item in source.parsed.items:
            line = source.parsed.lines[item.id]
            if item.id in first_id:
                name, first_line = first_id[item.id]
                run.add(source, line, item.id, ID_DUP, f"id also in {name}:{first_line} (move the item, do not copy it)")
                copies.add((source.order, item.id))
            else:
                first_id[item.id] = (source.name, line)
            key = tuple(matcher.normalize(item.question))
            if key in first_question:
                name, first_line, first_item = first_question[key]
                run.add(source, line, item.id, QUESTION_DUP, f"question duplicates {name}:{first_line} ({first_item})")
            else:
                first_question[key] = (source.name, line, item.id)
    return copies


def _check_types(run: _Run, source: _Source, item: GoldenItem) -> None:
    line = source.parsed.lines[item.id]
    if item.type is ItemType.UNANSWERABLE:
        if item.evidence:
            run.add(source, line, item.id, TYPE, "type unanswerable must have no evidence")
    elif not item.evidence:
        run.add(source, line, item.id, TYPE, f"type {item.type.value} needs at least one evidence passage")
    elif item.type is ItemType.MULTI_DOC:
        documents = len({e.doc_hash for e in item.evidence})
        if documents < 2:
            run.add(
                source, line, item.id, TYPE, f"type multi_doc needs passages from at least 2 documents, got {documents}"
            )


def _check_membership(run: _Run, source: _Source, item: GoldenItem) -> set[int]:
    """Indices of the passages whose document is in the manifest."""
    known = run.manifest.by_hash()
    valid: set[int] = set()
    for index, evidence in enumerate(item.evidence):
        if evidence.doc_hash in known:
            valid.add(index)
        else:
            run.add(
                source,
                source.parsed.lines[item.id],
                item.id,
                MEMBERSHIP,
                f"evidence[{index}]: doc_hash {evidence.doc_hash} is not in the manifest",
            )
    return valid


def lint(golden: Path, drafts: Path | None, paths: CorpusPaths, config: Config, progress: Progress) -> LintResult:
    golden_text = read_golden_text(golden)
    drafts_text = read_golden_text(drafts) if drafts is not None else None
    verified = corpus.verify_corpus(paths, extractor.reference_parser_version(), progress)
    if verified.problems:
        return LintResult(list(verified.problems), verified.warnings, None, 0)

    sources = [_Source(golden.name, 0, parse_golden(golden_text, allow_draft=False))]
    if drafts is not None and drafts_text is not None:
        sources.append(_Source(drafts.name, 1, parse_golden(drafts_text, allow_draft=True)))

    run = _Run(verified.manifest, verified.texts_by_path, config)
    for source in sources:
        for problem in source.parsed.problems:
            text = f"{source.name}:{problem}"
            run.found.append(((source.order, problem.line, LOADER, len(run.found)), text, (source.order, problem.line)))
    copies = _check_cross_file(run, sources)
    for source in sources:
        for item in source.parsed.items:
            if (source.order, item.id) in copies:
                continue
            _check_types(run, source, item)
            _check_membership(run, source, item)

    golden_items = sources[0].parsed.items
    warnings = list(verified.warnings)
    problems = run.sorted_problems()
    summary = None
    if not problems:
        if not golden_items:
            warnings.append(f"warning: {golden.name} has 0 items")
        summary = _summary(golden_items, verified.manifest, len(sources[1].parsed.items) if drafts is not None else None)
    return LintResult(problems, warnings, summary, run.items_with_problems())


def _summary(items: tuple[GoldenItem, ...], manifest: Manifest, drafts: int | None) -> Summary:
    by_hash = manifest.by_hash()
    types = Counter(item.type.value for item in items)
    provenance = Counter(item.provenance.value for item in items)
    documents: Counter[str] = Counter()
    for item in items:
        cited = {by_hash[e.doc_hash].path for e in item.evidence if e.doc_hash in by_hash}
        if not cited:
            documents["(no evidence)"] += 1
        documents.update(cited)
    return Summary(dict(types), dict(provenance), dict(documents), golden_version(items), drafts)
