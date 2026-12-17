"""`analytics golden show ID`: one golden or drafts item with every passage highlighted in context.

Passages are found with matcher.containment over matcher.normalize_spans, so "lint says contained"
and "show finds it" are the same statement. The library functions are pure or take explicit paths;
the command only orders the setup checks and maps results to exit codes, as analytics.lint
does.
"""

import argparse
import difflib
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from analytics import corpus, extractor, matcher
from analytics.errors import EXIT_OK, EXIT_PROBLEMS, SetupError
from analytics.golden import GoldenItem, GoldenParse, Provenance, parse_golden, read_golden_text
from analytics.manifest import Manifest, load_manifest
from analytics.paths import DRAFTS_NAME, GOLDEN_NAME, resolve_corpus_paths

# Characters of document text shown before and after each occurrence, widened to whitespace.
CONTEXT_CHARS = 300
CLOSE_IDS = 3

_REVERSE = "\x1b[7m"
_RESET = "\x1b[0m"
_OPEN_MARK = ">>>"
_CLOSE_MARK = "<<<"
_ELLIPSIS = "…"
_NO_EVIDENCE = "no evidence (reviewer checks the topic)"
_NOT_CONTAINED = "not contained, run lint"
_DRIFT = "corpus drift, run `analytics corpus verify`"


# --- passage location and context ----------------------------------------------------------------


def locate(passage_text: str, spans: list[tuple[str, int, int]]) -> list[tuple[int, int]]:
    """One (start, end) in the original text per occurrence of the passage, in document order. A
    passage too short to match (lint reports it) has no occurrences."""
    try:
        passage = matcher.prepare_passage(passage_text)
    except ValueError:
        return []
    found = matcher.containment(passage, [token for token, _, _ in spans])
    length = len(passage.tokens)
    return [(spans[first][1], spans[first + length - 1][2]) for first in found.occurrences]


def _widen_left(text: str, cut: int, limit: int) -> int:
    floor = max(0, cut - limit)
    while cut > floor and not text[cut - 1].isspace():
        cut -= 1
    # A run with no space inside the limit keeps its hard cut, so it cannot print the whole document.
    return cut


def _widen_right(text: str, cut: int, limit: int) -> int:
    ceiling = min(len(text), cut + limit)
    while cut < ceiling and not text[cut].isspace():
        cut += 1
    return cut


def render_context(text: str, start: int, end: int, color: bool) -> list[str]:
    """The occurrence inside about CONTEXT_CHARS of text on each side, as display lines."""
    left = max(0, start - CONTEXT_CHARS)
    if left > 0:
        left = _widen_left(text, left, CONTEXT_CHARS)
    right = min(len(text), end + CONTEXT_CHARS)
    if right < len(text):
        right = _widen_right(text, right, CONTEXT_CHARS)
    opening, closing = (_REVERSE, _RESET) if color else (_OPEN_MARK, _CLOSE_MARK)
    rendered = (
        (_ELLIPSIS if left > 0 else "")
        + text[left:start]
        + opening
        + text[start:end]
        + closing
        + text[end:right]
        + (_ELLIPSIS if right < len(text) else "")
    )
    # A lone \r would move the cursor and overwrite the line in a terminal.
    return rendered.replace("\r\n", "\n").replace("\r", "\n").split("\n")


# --- lookup --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Source:
    name: str
    parse: GoldenParse


@dataclass(frozen=True)
class Match:
    file: str
    line: int
    item: GoldenItem


@dataclass(frozen=True)
class Lookup:
    matches: tuple[Match, ...]
    warnings: tuple[str, ...]
    failures: tuple[str, ...]
    close: tuple[str, ...]


def load_sources(golden: Path, drafts: Path) -> list[Source]:
    """Both files, leniently parsed: a draft left in the golden file still shows. A missing golden
    file is a setup error (epic Decision 17); a missing drafts file is simply empty."""
    sources = [Source(golden.name, parse_golden(read_golden_text(golden), allow_draft=True))]
    drafts_text = read_golden_text(drafts) if drafts.exists() else ""
    sources.append(Source(drafts.name, parse_golden(drafts_text, allow_draft=True)))
    return sources


def find_item(sources: list[Source], item_id: str) -> Lookup:
    matches: list[Match] = []
    warnings: list[str] = []
    failures: list[str] = []
    for index, source in enumerate(sources):
        by_id = {item.id: item for item in source.parse.items}
        if item_id in by_id:
            item = by_id[item_id]
            matches.append(Match(source.name, source.parse.lines[item_id], item))
            if index == 0 and item.provenance is Provenance.DRAFT:
                warnings.append("provenance 'draft' in the golden file, run lint")
            warnings += [
                f"duplicate id on line {problem.line}, run lint"
                for problem in source.parse.problems
                if problem.item_id == item_id and problem.message.startswith("duplicate id")
            ]
        else:
            failures += [
                f"{source.name}:{problem.line} {item_id} fails the schema, run lint"
                for problem in source.parse.problems
                if problem.item_id == item_id
            ][:1]
    if len(matches) > 1:
        warnings.append("id in both files, move do not copy")
    close: tuple[str, ...] = ()
    if not matches and not failures:
        known = [item.id for source in sources for item in source.parse.items]
        close = tuple(difflib.get_close_matches(item_id, known, n=CLOSE_IDS))
    return Lookup(tuple(matches), tuple(warnings), tuple(failures), close)


# --- one item ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ShowResult:
    lines: list[str]
    warnings: list[str]
    problems: list[str]
    not_contained: bool


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def _check_cited_documents(
    matches: tuple[Match, ...], manifest: Manifest, corpus_dir: Path, parser_version: str
) -> dict[str, str]:
    """Text of each cited document, after checking only those documents against the manifest.
    Anything off is a setup error: show must not highlight text the golden file was not written
    against."""
    by_hash = manifest.by_hash()
    cited: dict[str, None] = {}
    for match in matches:
        for evidence in match.item.evidence:
            if evidence.doc_hash not in by_hash:
                raise SetupError(f"doc_hash {evidence.doc_hash} is not in the manifest")
            cited[evidence.doc_hash] = None
    version_problems = corpus.parser_version_problem(manifest, parser_version)
    texts: dict[str, str] = {}
    problems = list(version_problems)
    for doc_hash in cited:
        entry = by_hash[doc_hash]
        text, found = corpus.check_document(entry, corpus_dir, not version_problems)
        problems += found
        if text is not None:
            texts[doc_hash] = text
    if problems:
        raise SetupError("\n".join([*problems, _DRIFT]))
    return texts


def _item_lines(
    match: Match, manifest: Manifest, texts: dict[str, str], spans: dict[str, list[tuple[str, int, int]]], color: bool
) -> tuple[list[str], bool]:
    item = match.item
    lines = [
        f"{item.id}  {match.file}:{match.line}  {item.type.value}  {item.provenance.value}  "
        f"tags: {', '.join(item.tags)}",
        f"Q: {item.question}",
        f"A: {item.golden_answer}",
    ]
    if not item.evidence:
        return lines + [_NO_EVIDENCE], False
    by_hash = manifest.by_hash()
    missing = False
    for index, evidence in enumerate(item.evidence):
        name = by_hash[evidence.doc_hash].path
        text = texts[evidence.doc_hash]
        found = locate(evidence.text, spans[evidence.doc_hash])
        if not found:
            missing = True
            lines += [f"evidence[{index}]  {name}", f"  {_NOT_CONTAINED}"]
            continue
        lines.append(f"evidence[{index}]  {name}  {_plural(len(found), 'occurrence')}")
        for number, (start, end) in enumerate(found, start=1):
            label = f"  [{number}/{len(found)}] "
            for position, context in enumerate(render_context(text, start, end, color)):
                indent = label if position == 0 else " " * len(label)
                # A blank context line stays empty: no trailing whitespace in the output.
                lines.append(indent + context if context else indent.rstrip())
    return lines, missing


def show_item(
    item_id: str,
    sources: list[Source],
    manifest: Manifest,
    corpus_dir: Path,
    parser_version: str,
    color: bool,
) -> ShowResult:
    lookup = find_item(sources, item_id)
    warnings = list(lookup.warnings)
    problems = list(lookup.failures)
    if not lookup.matches:
        if not lookup.failures:
            hint = f"closest ids: {', '.join(lookup.close)}" if lookup.close else "no similar ids"
            problems.append(f"unknown id {item_id}; {hint}")
        return ShowResult([], warnings, problems, False)
    texts = _check_cited_documents(lookup.matches, manifest, corpus_dir, parser_version)
    spans = {doc_hash: matcher.normalize_spans(text) for doc_hash, text in texts.items()}
    lines: list[str] = []
    not_contained = False
    for match in lookup.matches:
        if lines:
            lines.append("")
        item_lines, missing = _item_lines(match, manifest, texts, spans, color)
        lines += item_lines
        not_contained = not_contained or missing
    return ShowResult(lines, warnings, problems, not_contained)


# --- command -------------------------------------------------------------------------------------


def use_color(stream: TextIO, environ: Mapping[str, str]) -> bool:
    # no-color.org: NO_COLOR counts only when it is set and not empty.
    return stream.isatty() and not environ.get("NO_COLOR")


def _err(*lines: str) -> None:
    for line in lines:
        print(line, file=sys.stderr)


def cmd_show(args: argparse.Namespace) -> int:
    extractor.require_reference_extractor()
    parser_version = extractor.reference_parser_version()
    cwd = Path.cwd()
    paths = resolve_corpus_paths(args.corpus, args.manifest, cwd)
    if paths.manifest.is_dir():
        raise SetupError(f"manifest path is a directory: {paths.manifest}")
    manifest = load_manifest(paths.manifest)
    eval_dir = paths.corpus.parent
    golden = (cwd / args.golden).resolve() if args.golden is not None else eval_dir / GOLDEN_NAME
    drafts = (cwd / args.drafts).resolve() if args.drafts is not None else eval_dir / DRAFTS_NAME
    sources = load_sources(golden, drafts)

    result = show_item(args.id, sources, manifest, paths.corpus, parser_version, use_color(sys.stdout, os.environ))
    for line in result.lines:
        print(line)
    _err(*result.warnings, *result.problems)
    return EXIT_PROBLEMS if result.problems or result.not_contained else EXIT_OK
