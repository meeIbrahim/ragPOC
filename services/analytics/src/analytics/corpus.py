"""Corpus commands: build the manifest, verify the corpus against it, print a document's text.

Pure-result functions do the work and return problems; the cmd_* functions only order the checks
and format. Extraction goes through analytics.extractor, called via the module so tests can patch
one place.
"""

import argparse
import hashlib
import io
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from analytics import extractor
from analytics.errors import EXIT_OK, EXIT_PROBLEMS, SetupError
from analytics.manifest import (
    CORPUS_README,
    Document,
    Manifest,
    ManifestError,
    corpus_hash,
    diff,
    load_manifest,
    make_manifest,
    write_atomic,
)
from analytics.paths import CorpusPaths, resolve_corpus_paths
from analytics.readme_table import NOT_FOUND, ReadmeTable, read_readme

Progress = Callable[[int, int, str], None]


def corpus_files(corpus_dir: Path) -> list[Path]:
    """The same rule as evals/run_eval.py's corpus_files(): what run_eval would ingest."""
    return sorted(
        p for p in corpus_dir.iterdir() if p.is_file() and p.name != CORPUS_README and not p.name.startswith(".")
    )


def doc_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def text_sha256(text: str) -> str:
    return hashlib.sha256(extractor.text_bytes(text)).hexdigest()


def read_and_extract(path: Path) -> tuple[bytes | None, str | None, list[str]]:
    """One read and one extraction; every failure is a problem line for that file."""
    try:
        data = path.read_bytes()
    except OSError as error:
        return None, None, [f"{path.name}: cannot read ({error.strerror or error})"]
    try:
        text = extractor.extract(path.name, data)
        text_sha256(text)  # an unencodable text fails here, before anyone hashes or prints it
    except extractor.ExtractionFailed as error:
        return data, None, [f"{path.name}: {error.reason} ({error.detail})"]
    return data, text, []


def _readme_problems(files: list[Path], table: ReadmeTable) -> list[str]:
    if NOT_FOUND in table.problems:
        return []  # one "not found" line, not one "no row" line per file
    names = {p.name for p in files}
    rows = table.rows
    problems = [f"{name}: no row in the README table" for name in sorted(names - table.listed)]
    problems += [
        f"README line {rows[name].line}: {name} is not in the corpus" for name in sorted(rows.keys() - names)
    ]
    return problems


def build_manifest(corpus_dir: Path, parser_version: str, progress: Progress) -> tuple[Manifest | None, list[str]]:
    """A manifest of every corpus file, or None plus every problem found (exit 1, write nothing)."""
    files = corpus_files(corpus_dir)
    table = read_readme(corpus_dir / CORPUS_README)
    rows = table.rows
    problems = table.problems + _readme_problems(files, table)

    documents: list[Document] = []
    first_with_hash: dict[str, str] = {}
    for index, path in enumerate(files, start=1):
        progress(index, len(files), path.name)
        data, text, file_problems = read_and_extract(path)
        if data is not None:
            first = first_with_hash.setdefault(doc_hash(data), path.name)
            if first != path.name:
                file_problems.append(f"{path.name}: same bytes as {first}")
        problems += file_problems
        row = rows.get(path.name)
        if data is None or text is None or file_problems or row is None:
            continue
        documents.append(
            Document(
                path=path.name,
                doc_hash=doc_hash(data),
                source_url=row.source_url,
                license=row.license,
                title=row.title,
                text_sha256=text_sha256(text),
            )
        )
    if problems:
        return None, problems
    return make_manifest(parser_version, documents), []



@dataclass(frozen=True)
class VerifyResult:
    manifest: Manifest
    problems: list[str]
    warnings: list[str]
    # Extracted text of every document that verified, so lint extracts each document once per run.
    texts_by_path: dict[str, str]


def parser_version_problem(manifest: Manifest, installed: str) -> list[str]:
    if manifest.parser_version == installed:
        return []
    return [f"parser version differs: manifest {manifest.parser_version}, installed {installed}"]


def check_document(entry: Document, corpus_dir: Path, parser_matches: bool) -> tuple[str | None, list[str]]:
    """One read and one extraction of a manifest document; its text only when nothing differs."""
    path = corpus_dir / entry.path
    if not path.is_file():
        return None, [f"{entry.path}: in the manifest but missing from the corpus"]
    data, text, problems = read_and_extract(path)
    if data is None:
        return None, problems
    actual = doc_hash(data)
    bytes_match = actual == entry.doc_hash
    if not bytes_match:
        problems.insert(0, f"{entry.path}: bytes changed (expected doc_hash {entry.doc_hash}, actual {actual})")
    # A text difference is only unexplained when the bytes and the parser are both the same.
    if text is not None and bytes_match and parser_matches and text_sha256(text) != entry.text_sha256:
        problems.append(
            f"{entry.path}: extraction not deterministic (same bytes and parser version, different text_sha256)"
        )
    if problems or not parser_matches:
        return None, problems
    return text, []


def _readme_warnings(corpus_dir: Path, manifest: Manifest) -> list[str]:
    rows, problems, _ = read_readme(corpus_dir / CORPUS_README)
    warnings = [f"warning: README not checked: {problem}" for problem in problems]
    for document in manifest.documents:
        row = rows.get(document.path)
        if row is None:
            if not problems:
                warnings.append(f"warning: README has no row for {document.path} (manifest wins)")
            continue
        fields = [f for f in ("license", "source_url", "title") if getattr(row, f) != getattr(document, f)]
        if fields:
            warnings.append(
                f"warning: README differs from manifest for {document.path}: {', '.join(fields)} "
                "(manifest wins; --update changes corpus_hash)"
            )
    return warnings


def verify_corpus(paths: CorpusPaths, parser_version: str, progress: Progress) -> VerifyResult:
    """Everything that makes the corpus differ from the manifest; ManifestError if it cannot be read."""
    manifest = load_manifest(paths.manifest)
    parser_matches = manifest.parser_version == parser_version
    problems = parser_version_problem(manifest, parser_version)
    listed = manifest.by_path()
    problems += [
        f"{p.name}: not in manifest, run_eval would ingest it"
        for p in corpus_files(paths.corpus)
        if p.name not in listed
    ]
    texts: dict[str, str] = {}
    for index, entry in enumerate(manifest.documents, start=1):
        progress(index, len(manifest.documents), entry.path)
        text, document_problems = check_document(entry, paths.corpus, parser_matches)
        problems += document_problems
        if text is not None:
            texts[entry.path] = text
    return VerifyResult(
        manifest=manifest,
        problems=problems,
        warnings=_readme_warnings(paths.corpus, manifest),
        texts_by_path=texts,
    )

# --- commands ------------------------------------------------------------------------------------

DIFFERS = (
    "manifest differs, rerun with --update "
    "(changes corpus_hash and invalidates golden versions tied to the old one)"
)


def _err(*lines: str) -> None:
    for line in lines:
        print(line, file=sys.stderr)


def _progress(index: int, total: int, name: str) -> None:
    _err(f"[{index}/{total}] {name}")


def _setup(args: argparse.Namespace) -> tuple[str, CorpusPaths]:
    """The exit-2 checks every command runs first, in this order (spec requirement 10)."""
    extractor.require_reference_extractor()
    parser_version = extractor.reference_parser_version()
    paths = resolve_corpus_paths(args.corpus, args.manifest, Path.cwd())
    if paths.manifest.is_dir():
        raise SetupError(f"manifest path is a directory: {paths.manifest}")
    return parser_version, paths


def cmd_manifest(args: argparse.Namespace) -> int:
    parser_version, paths = _setup(args)
    if not corpus_files(paths.corpus):
        raise SetupError(f"no documents in {paths.corpus} (only {CORPUS_README})")
    existing: Manifest | None = None
    malformed = False
    if paths.manifest.exists():
        try:
            existing = load_manifest(paths.manifest)
        except ManifestError:
            if not args.update:
                raise
            malformed = True

    manifest, problems = build_manifest(paths.corpus, parser_version, _progress)
    if manifest is None:
        _err(*problems)
        return EXIT_PROBLEMS

    hash_line = f"corpus_hash: {corpus_hash(manifest)}"
    if existing is None:
        write_atomic(paths.manifest, manifest)
        written = f"wrote {paths.manifest} ({len(manifest.documents)} documents)"
        print("replaced malformed manifest" if malformed else written)
        print(hash_line)
        return EXIT_OK
    if existing == manifest:
        print("manifest unchanged")
        print(hash_line)
        return EXIT_OK
    changes = diff(existing, manifest)
    if not args.update:
        _err(*changes, DIFFERS)
        return EXIT_PROBLEMS
    write_atomic(paths.manifest, manifest)
    print(*changes, sep="\n")
    print(f"updated {paths.manifest} ({len(manifest.documents)} documents)")
    print(hash_line)
    return EXIT_OK


def cmd_verify(args: argparse.Namespace) -> int:
    parser_version, paths = _setup(args)
    result = verify_corpus(paths, parser_version, _progress)
    _err(*result.warnings)
    if result.problems:
        _err(*result.problems)
        return EXIT_PROBLEMS
    manifest = result.manifest
    print(f"corpus ok ({len(manifest.documents)} documents)")
    print(f"corpus_hash: {corpus_hash(manifest)}")
    return EXIT_OK


def _manifest_name(raw: str, corpus_dir: Path) -> str | None:
    """A bare name is a manifest name; anything with a separator must resolve to a file directly
    inside the corpus directory (symlinks resolved, so a link out of the corpus does not count)."""
    if "/" not in raw and os.sep not in raw:
        return raw
    resolved = (Path.cwd() / raw).resolve()
    return resolved.name if resolved.parent == corpus_dir.resolve() else None


def _write_stdout(data: bytes) -> None:
    try:
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
    except BrokenPipeError:
        # The reader stopped early (`corpus text X | head`). Point stdout at devnull so the
        # interpreter's final flush does not raise again.
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        except (OSError, ValueError, io.UnsupportedOperation):
            pass


def cmd_text(args: argparse.Namespace) -> int:
    parser_version, paths = _setup(args)
    if not extractor.is_supported(args.path):
        raise SetupError(f"unsupported extension: {args.path}")
    manifest = load_manifest(paths.manifest)
    name = _manifest_name(args.path, paths.corpus)
    entry = manifest.by_path().get(name) if name is not None else None
    if entry is None:
        _err(f"{args.path}: not in the manifest (pass a corpus file name, see `analytics corpus verify`)")
        return EXIT_PROBLEMS
    problems = parser_version_problem(manifest, parser_version)
    text, document_problems = check_document(entry, paths.corpus, parser_matches=not problems)
    problems += document_problems
    if text is None or problems:
        _err(*problems)
        return EXIT_PROBLEMS
    _write_stdout(extractor.text_bytes(text))
    return EXIT_OK
