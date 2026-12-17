"""`analytics golden lint`: every rule that keeps a bad label out of the golden set.

lint() is a pure result function (problems, warnings, summary); cmd_lint only orders the setup
checks, formats and picks the exit code, as analytics.corpus does.
"""

import argparse
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from analytics import corpus, extractor, matcher, roundtrip
from analytics.config import Config, default_config_path, load_config
from analytics.errors import EXIT_OK, EXIT_PROBLEMS, SetupError
from analytics.golden import (
    GoldenItem,
    GoldenParse,
    ItemType,
    Problem,
    Provenance,
    golden_version,
    parse_golden,
    read_golden_text,
)
from analytics.manifest import Document, Manifest
from analytics.paths import DRAFTS_NAME, GOLDEN_NAME, CorpusPaths, resolve_corpus_paths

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
    manifest_documents: tuple[Document, ...] = ()


@dataclass(frozen=True)
class _Source:
    name: str
    order: int
    parsed: GoldenParse


class _Run:
    def __init__(
        self, manifest: Manifest, texts: dict[str, str], config: Config, chunk_configs: list[roundtrip.ChunkConfig]
    ) -> None:
        self.manifest = manifest
        self.texts = texts
        self.config = config
        self.chunk_configs = chunk_configs
        self._placed: dict[tuple[str, int], list[roundtrip.PlacedChunk] | roundtrip.PlacementError] = {}
        self.placement_reported: set[tuple[str, int]] = set()
        self.found: list[tuple[tuple[int, int, int, int], str, tuple[int, int] | None]] = []
        # Per document, built at most once per run (plan PD7).
        self._tokens: dict[str, list[str]] = {}
        self._doc_chunks: dict[str, matcher.Chunk] = {}
        self._ngrams: dict[str, set[tuple[str, ...]]] = {}

    def doc_tokens(self, path: str) -> list[str]:
        if path not in self._tokens:
            self._tokens[path] = matcher.normalize(self.texts[path])
        return self._tokens[path]

    def doc_ngrams(self, path: str) -> set[tuple[str, ...]]:
        if path not in self._ngrams:
            tokens = self.doc_tokens(path)
            n = self.config.lint.leakage_ngram
            self._ngrams[path] = {tuple(tokens[i : i + n]) for i in range(len(tokens) - n + 1)}
        return self._ngrams[path]

    def placed(self, path: str, config_index: int) -> list[roundtrip.PlacedChunk] | roundtrip.PlacementError:
        """The document split and placed once per recipe config, however many passages cite it."""
        key = (path, config_index)
        if key not in self._placed:
            chunk_config = self.chunk_configs[config_index]
            text = self.texts[path]
            chunks = roundtrip.split_document(text, path, chunk_config)
            try:
                self._placed[key] = roundtrip.place_chunks(text, self.doc_tokens(path), chunks, chunk_config.overlap)
            except roundtrip.PlacementError as error:
                self._placed[key] = error
        return self._placed[key]

    def doc_chunk(self, path: str) -> matcher.Chunk:
        if path not in self._doc_chunks:
            self._doc_chunks[path] = matcher.Chunk(grams=matcher.grams(self.doc_tokens(path)))
        return self._doc_chunks[path]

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
                continue  # a copy shares the question too; one mistake, one line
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


def _check_roundtrip(
    run: _Run,
    source: _Source,
    item: GoldenItem,
    index: int,
    document: str,
    passage: matcher.Passage,
    occurrences: tuple[int, ...],
) -> None:
    line = source.parsed.lines[item.id]
    lint_config = run.config.lint
    for config_index, chunk_config in enumerate(run.chunk_configs):
        placed = run.placed(document, config_index)
        if isinstance(placed, roundtrip.PlacementError):
            # The chunker and the matcher disagree about the document, not about this passage: say it once.
            if (document, config_index) not in run.placement_reported:
                run.placement_reported.add((document, config_index))
                run.add(
                    source,
                    line,
                    item.id,
                    PASSAGE,
                    f"evidence[{index}]: round-trip {chunk_config.source} ({chunk_config.size}/{chunk_config.overlap}): "
                    f"cannot place the chunks of {document}: {placed}",
                )
            continue
        for message in roundtrip.roundtrip_problems(
            passage, occurrences, placed, chunk_config, run.config.matcher.tau, lint_config.full_coverage_min_overlap
        ):
            run.add(source, line, item.id, PASSAGE, f"evidence[{index}]: {message}")


def _containment_hint(result: matcher.Containment) -> str:
    if result.matched_prefix == 0:
        return f"first token {result.expected!r} not in document"
    found = repr(result.found) if result.found is not None else "end of document"
    return f"matched {result.matched_prefix} tokens, expected {result.expected!r}, found {found}"


def _check_passage(run: _Run, source: _Source, item: GoldenItem, index: int, document: str) -> None:
    """Length, then containment; a failed rule skips the ones after it for this passage."""
    lint_config = run.config.lint
    line = source.parsed.lines[item.id]
    prefix = f"evidence[{index}]:"
    tokens = matcher.normalize(item.evidence[index].text)
    if len(tokens) < lint_config.min_passage_tokens:
        run.add(source, line, item.id, PASSAGE, f"{prefix} {len(tokens)} tokens, minimum {lint_config.min_passage_tokens}")
        return
    if len(tokens) > lint_config.max_passage_tokens:
        run.add(source, line, item.id, PASSAGE, f"{prefix} {len(tokens)} tokens, maximum {lint_config.max_passage_tokens}")
        return
    passage = matcher.prepare_passage(item.evidence[index].text)
    contained = matcher.containment(passage, run.doc_tokens(document))
    if not contained.contained:
        coverage = matcher.coverage(passage, [run.doc_chunk(document)])
        run.add(
            source, line, item.id, PASSAGE, f"{prefix} not contained (coverage {coverage:.2f}): {_containment_hint(contained)}"
        )
        return
    _check_roundtrip(run, source, item, index, document, passage, contained.occurrences)


def _check_leakage(run: _Run, source: _Source, item: GoldenItem, cited: list[str]) -> None:
    """One line per item and document: the first run of leakage_ngram question tokens that the
    document also holds. Short questions cannot leak. (old A6, on matcher.normalize)"""
    n = run.config.lint.leakage_ngram
    question = matcher.normalize(item.question)
    documents = [d.path for d in run.manifest.documents] if item.type is ItemType.UNANSWERABLE else cited
    for path in documents:
        ngrams = run.doc_ngrams(path)
        for start in range(len(question) - n + 1):
            run_tokens = tuple(question[start : start + n])
            if run_tokens in ngrams:
                run.add(
                    source,
                    source.parsed.lines[item.id],
                    item.id,
                    LEAKAGE,
                    f"leakage: question shares '{' '.join(run_tokens)}' with {path}",
                )
                break


def lint(golden: Path, drafts: Path | None, paths: CorpusPaths, config: Config, progress: Progress) -> LintResult:
    chunk_configs = roundtrip.load_chunk_configs(config.lint.recipe_configs)
    golden_text = read_golden_text(golden)
    drafts_text = read_golden_text(drafts) if drafts is not None else None
    verified = corpus.verify_corpus(paths, extractor.reference_parser_version(), progress)
    if verified.problems:
        return LintResult(list(verified.problems), verified.warnings, None, 0)

    sources = [_Source(golden.name, 0, parse_golden(golden_text, allow_draft=False))]
    if drafts is not None and drafts_text is not None:
        sources.append(_Source(drafts.name, 1, parse_golden(drafts_text, allow_draft=True)))

    run = _Run(verified.manifest, verified.texts_by_path, config, chunk_configs)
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
            valid = _check_membership(run, source, item)
            by_hash = verified.manifest.by_hash()
            cited: list[str] = []
            for index in sorted(valid):
                path = by_hash[item.evidence[index].doc_hash].path
                if path not in cited:
                    cited.append(path)
                if item.type is not ItemType.UNANSWERABLE:
                    _check_passage(run, source, item, index, path)
            _check_leakage(run, source, item, cited)

    golden_items = sources[0].parsed.items
    warnings = list(verified.warnings)
    problems = run.sorted_problems()
    summary = None
    if not problems:
        if not golden_items:
            warnings.append(f"warning: {golden.name} has 0 items")
        summary = _summary(golden_items, verified.manifest, len(sources[1].parsed.items) if drafts is not None else None)
    return LintResult(problems, warnings, summary, run.items_with_problems(), verified.manifest.documents)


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


# --- command -------------------------------------------------------------------------------------

def _err(*lines: str) -> None:
    for line in lines:
        print(line, file=sys.stderr)


def _progress(index: int, total: int, name: str) -> None:
    _err(f"[{index}/{total}] {name}")


def _counts(counter: dict[str, int], order: list[str]) -> str:
    present = [f"{name} {counter[name]}" for name in order if counter.get(name)]
    return ", ".join(present) if present else "none"


def _print_summary(summary: Summary, manifest_order: list[str]) -> None:
    print("type: " + _counts(summary.by_type, [t.value for t in ItemType]))
    print("provenance: " + _counts(summary.by_provenance, [p.value for p in Provenance if p is not Provenance.DRAFT]))
    print("document: " + _counts(summary.by_document, [*manifest_order, "(no evidence)"]))
    print(f"golden_version {summary.golden_version}")
    if summary.drafts is not None:
        print(f"drafts: {summary.drafts} items, clean")


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def cmd_lint(args: argparse.Namespace) -> int:
    extractor.require_reference_extractor()
    config = load_config(args.config if args.config is not None else default_config_path())
    cwd = Path.cwd()
    paths = resolve_corpus_paths(args.corpus, args.manifest, cwd)
    if paths.manifest.is_dir():
        raise SetupError(f"manifest path is a directory: {paths.manifest}")
    eval_dir = paths.corpus.parent
    golden = (cwd / args.golden).resolve() if args.golden is not None else eval_dir / GOLDEN_NAME
    drafts: Path | None = None
    if args.drafts is not None:
        drafts = eval_dir / DRAFTS_NAME if args.drafts is True else (cwd / args.drafts).resolve()

    result = lint(golden, drafts, paths, config, _progress)
    _err(*result.warnings)
    if result.problems:
        _err(*result.problems, f"{_plural(len(result.problems), 'problem')} in {_plural(result.items_with_problems, 'item')}")
        return EXIT_PROBLEMS
    if result.summary is not None:
        _print_summary(result.summary, [d.path for d in result.manifest_documents])
    return EXIT_OK
