"""The corpus manifest (PRD 6.6): model, strict loader, file form and corpus_hash.

Pure: no rag import, so slice 1b's image (built without the golden group) can load the manifest
and compute corpus_hash.
"""

import dataclasses
import hashlib
import json
import os
import re
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from analytics.errors import SetupError

DOCUMENT_FIELDS = ("path", "doc_hash", "source_url", "license", "title", "text_sha256")
TOP_LEVEL_FIELDS = ("parser_version", "documents")
_HEX_FIELDS = ("doc_hash", "text_sha256")
_SHA256_HEX = re.compile(r"[0-9a-f]{64}")
# run_eval.py never ingests this file, so no manifest entry may name it.
CORPUS_README = "README.md"
MANIFEST_MODE = 0o644


@dataclass(frozen=True)
class Document:
    path: str
    doc_hash: str
    source_url: str
    license: str
    title: str
    text_sha256: str


@dataclass(frozen=True)
class Manifest:
    parser_version: str
    documents: tuple[Document, ...]

    def by_path(self) -> dict[str, Document]:
        return {document.path: document for document in self.documents}

    def by_hash(self) -> dict[str, Document]:
        return {document.doc_hash: document for document in self.documents}


class ManifestError(SetupError):
    """A manifest that is missing, unreadable or malformed; every command that reads it exits 2."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("\n".join(problems))


def make_manifest(parser_version: str, documents: Iterable[Document]) -> Manifest:
    """The one constructor the loader and the builder use: documents sorted by path, so a
    hand-reordered file and a fresh build compare equal."""
    return Manifest(parser_version=parser_version, documents=tuple(sorted(documents, key=lambda d: d.path)))


def is_corpus_file_name(name: str) -> bool:
    """A name corpus_files() could yield: a top-level file, not README.md, not a dotfile."""
    return bool(name) and name != CORPUS_README and not name.startswith(".") and "/" not in name and "\\" not in name


def _as_dict(manifest: Manifest, documents: Iterable[Document]) -> dict[str, Any]:
    return {"parser_version": manifest.parser_version, "documents": [dataclasses.asdict(d) for d in documents]}


def canonical_json(manifest: Manifest) -> str:
    # The same rules as rag.core.fingerprint.canonical_json, reimplemented because this module
    # must not import rag. Documents are sorted here too, so the hash never depends on order.
    documents = sorted(manifest.documents, key=lambda d: d.path)
    return json.dumps(_as_dict(manifest, documents), sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def corpus_hash(manifest: Manifest) -> str:
    """SHA-256 of the canonical content, never of the file bytes (spec decision 3)."""
    return hashlib.sha256(canonical_json(manifest).encode("ascii")).hexdigest()


def render(manifest: Manifest) -> str:
    """The file form: pretty for readable diffs. Layout does not affect corpus_hash."""
    documents = sorted(manifest.documents, key=lambda d: d.path)
    return json.dumps(_as_dict(manifest, documents), indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def diff(old: Manifest, new: Manifest) -> list[str]:
    """What changed, by name only (hash values would drown the signal). Empty means same content.
    Document lines are sorted by path; parser_version comes next and corpus_hash is always last."""
    old_docs, new_docs = old.by_path(), new.by_path()
    lines: list[str] = []
    for path in sorted(old_docs.keys() | new_docs.keys()):
        if path not in new_docs:
            lines.append(f"removed {path}")
        elif path not in old_docs:
            lines.append(f"added {path}")
        else:
            changed = [f for f in sorted(DOCUMENT_FIELDS) if getattr(old_docs[path], f) != getattr(new_docs[path], f)]
            if changed:
                lines.append(f"changed {path}: {', '.join(changed)}")
    if old.parser_version != new.parser_version:
        lines.append(f"parser_version: {old.parser_version} -> {new.parser_version}")
    if lines:
        lines.append(f"corpus_hash: {corpus_hash(old)} -> {corpus_hash(new)}")
    return lines


def write_atomic(path: Path, manifest: Manifest) -> None:
    """Temp file in the same directory, then os.replace: a crash leaves the old or the new file."""
    handle = tempfile.NamedTemporaryFile(
        "w", encoding="ascii", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False
    )
    try:
        with handle:
            handle.write(render(manifest))
            handle.flush()
            os.fsync(handle.fileno())
        # NamedTemporaryFile creates 0600; slice 1b reads the manifest from a read-only mount.
        os.chmod(handle.name, MANIFEST_MODE)
        os.replace(handle.name, path)
    except BaseException:
        Path(handle.name).unlink(missing_ok=True)
        raise


def _field_problems(where: str, obj: dict[str, Any], expected: tuple[str, ...], strings: tuple[str, ...]) -> list[str]:
    problems = [f"{where}: unknown field {key!r}" for key in obj if key not in expected]
    problems += [f"{where}: missing field {key!r}" for key in expected if key not in obj]
    problems += [f"{where}: {key} must be a string" for key in strings if key in obj and not isinstance(obj[key], str)]
    return problems


def _document(index: int, raw: Any, problems: list[str]) -> Document | None:
    where = f"documents[{index}]"
    if not isinstance(raw, dict):
        problems.append(f"{where} must be an object")
        return None
    if isinstance(raw.get("path"), str):
        where = f"{where} ({raw['path']})"
    found = _field_problems(where, raw, DOCUMENT_FIELDS, DOCUMENT_FIELDS)
    for key in _HEX_FIELDS:
        if isinstance(raw.get(key), str) and not _SHA256_HEX.fullmatch(raw[key]):
            found.append(f"{where}: {key} must be 64 lowercase hex characters")
    if isinstance(raw.get("path"), str) and not is_corpus_file_name(raw["path"]):
        found.append(f"{where}: path {raw['path']!r} is not a corpus file name")
    problems.extend(found)
    return None if found else Document(**{key: raw[key] for key in DOCUMENT_FIELDS})


def _duplicate_problems(documents: list[Document]) -> list[str]:
    problems: list[str] = []
    seen_paths: set[str] = set()
    seen_hashes: dict[str, str] = {}
    for document in documents:
        if document.path in seen_paths:
            problems.append(f"duplicate path {document.path!r}")
        seen_paths.add(document.path)
        first = seen_hashes.setdefault(document.doc_hash, document.path)
        if first != document.path:
            # The index and golden evidence are keyed by doc_hash: two entries would be ambiguous.
            problems.append(f"duplicate doc_hash: {document.path!r} has the same bytes as {first!r}")
    return problems


def parse_manifest(text: str) -> Manifest:
    """Strict: every problem is collected and raised together as a ManifestError."""
    problems: list[str] = []

    def reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        # json keeps the last of two equal keys silently; a manifest must not mean two things.
        obj: dict[str, Any] = {}
        for key, value in pairs:
            if key in obj:
                problems.append(f"duplicate key {key!r}")
            obj[key] = value
        return obj

    try:
        raw = json.loads(text, object_pairs_hook=reject_duplicate_keys)
    except json.JSONDecodeError as error:
        raise ManifestError([f"not valid JSON: {error}"]) from None
    if not isinstance(raw, dict):
        raise ManifestError(["top level must be a JSON object"])

    problems += _field_problems("manifest", raw, TOP_LEVEL_FIELDS, ("parser_version",))
    documents: list[Document] = []
    raw_documents = raw.get("documents")
    if "documents" in raw and not isinstance(raw_documents, list):
        problems.append("documents must be a list")
    elif isinstance(raw_documents, list):
        for index, entry in enumerate(raw_documents):
            document = _document(index, entry, problems)
            if document is not None:
                documents.append(document)
    problems += _duplicate_problems(documents)
    if problems:
        raise ManifestError(problems)
    return make_manifest(raw["parser_version"], documents)


def load_manifest(path: Path) -> Manifest:
    if not path.exists():
        raise ManifestError([f"manifest not found: {path} (run `analytics corpus manifest`)"])
    try:
        data = path.read_bytes()
    except OSError as error:
        raise ManifestError([f"cannot read manifest {path}: {error.strerror or error}"]) from None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ManifestError([f"manifest {path} is not UTF-8"]) from None
    try:
        return parse_manifest(text)
    except ManifestError as error:
        raise ManifestError([f"malformed manifest {path}:", *(f"  {p}" for p in error.problems)]) from None
