"""Corpus commands: build the manifest, verify the corpus against it, print a document's text.

Pure-result functions do the work and return problems; the cmd_* functions only order the checks
and format. Extraction goes through analytics.extractor, called via the module so tests can patch
one place.
"""

import hashlib
from collections.abc import Callable
from pathlib import Path

from analytics import extractor
from analytics.manifest import CORPUS_README, Document, Manifest, make_manifest
from analytics.readme_table import NOT_FOUND, read_readme

Progress = Callable[[int, int, str], None]


def corpus_files(corpus_dir: Path) -> list[Path]:
    """The same rule as evals/run_eval.py's corpus_files(): what run_eval would ingest."""
    return sorted(p for p in corpus_dir.iterdir() if p.is_file() and p.name != CORPUS_README and not p.name.startswith("."))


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


def _readme_problems(files: list[Path], rows: dict, readme_problems: list[str]) -> list[str]:
    if NOT_FOUND in readme_problems:
        return []  # one "not found" line, not one "no row" line per file
    names = {p.name for p in files}
    problems = [f"{name}: no row in the README table" for name in sorted(names - rows.keys())]
    problems += [
        f"README line {rows[name].line}: {name} is not in the corpus" for name in sorted(rows.keys() - names)
    ]
    return problems


def build_manifest(corpus_dir: Path, parser_version: str, progress: Progress) -> tuple[Manifest | None, list[str]]:
    """A manifest of every corpus file, or None plus every problem found (exit 1, write nothing)."""
    files = corpus_files(corpus_dir)
    rows, problems = read_readme(corpus_dir / CORPUS_README)
    problems = problems + _readme_problems(files, rows, problems)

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
