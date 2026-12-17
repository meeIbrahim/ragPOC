import dataclasses
import hashlib
import json
import os
import subprocess
import sys

import pytest

from analytics.errors import SetupError
from analytics.manifest import (
    Document,
    Manifest,
    ManifestError,
    canonical_json,
    corpus_hash,
    diff,
    load_manifest,
    make_manifest,
    parse_manifest,
    render,
    write_atomic,
)

HASH_A = "a" * 64
HASH_B = "b" * 64
HASH_C = "c" * 64


def doc(path="a.md", doc_hash=HASH_A, text_sha256=HASH_B, **overrides) -> Document:
    fields = {
        "path": path,
        "doc_hash": doc_hash,
        "source_url": "https://example.org/a",
        "license": "MIT",
        "title": "A title",
        "text_sha256": text_sha256,
    }
    fields.update(overrides)
    return Document(**fields)


def two_docs() -> Manifest:
    return make_manifest("pypdf==1;lts==2", [doc("b.md", doc_hash=HASH_C), doc("a.md")])


def as_json(manifest: Manifest, **dumps) -> str:
    return json.dumps(
        {"parser_version": manifest.parser_version, "documents": [dataclasses.asdict(d) for d in manifest.documents]},
        **dumps,
    )


# --- construction and lookups -------------------------------------------------------------------


def test_make_manifest_sorts_documents_by_path():
    assert [d.path for d in two_docs().documents] == ["a.md", "b.md"]


def test_by_path_and_by_hash_return_the_right_documents():  # R11
    manifest = two_docs()

    assert manifest.by_path()["b.md"].doc_hash == HASH_C
    assert manifest.by_hash()[HASH_A].path == "a.md"


# --- H1 to H3: corpus_hash ----------------------------------------------------------------------


def test_hash_ignores_indentation_and_key_order():  # H1
    manifest = two_docs()
    pretty = as_json(manifest, indent=4)
    compact_reordered = json.dumps(
        {
            "documents": [dict(reversed(list(dataclasses.asdict(d).items()))) for d in manifest.documents],
            "parser_version": manifest.parser_version,
        }
    )

    assert corpus_hash(parse_manifest(pretty)) == corpus_hash(parse_manifest(compact_reordered)) == corpus_hash(manifest)


def test_hash_ignores_document_order_in_canonical_json_itself():  # H1, built directly (no loader sort)
    manifest = two_docs()
    reversed_docs = Manifest(parser_version=manifest.parser_version, documents=tuple(reversed(manifest.documents)))

    assert canonical_json(reversed_docs) == canonical_json(manifest)


@pytest.mark.parametrize("field", ["path", "doc_hash", "source_url", "license", "title", "text_sha256"])
def test_hash_changes_when_any_document_field_changes(field):  # H2
    manifest = two_docs()
    first = manifest.documents[0]
    new_value = "z.md" if field == "path" else ("d" * 64 if field in ("doc_hash", "text_sha256") else "changed")
    changed = make_manifest(manifest.parser_version, [dataclasses.replace(first, **{field: new_value}), manifest.documents[1]])

    assert corpus_hash(changed) != corpus_hash(manifest)


def test_hash_changes_when_parser_version_changes():  # H2
    manifest = two_docs()

    assert corpus_hash(dataclasses.replace(manifest, parser_version="pypdf==9;lts==2")) != corpus_hash(manifest)


def test_canonical_form_is_pinned():  # H3
    manifest = make_manifest("p", [doc(license="CC BY 4.0, © K", title="T")])
    expected = (
        '{"documents":[{"doc_hash":"' + HASH_A + '","license":"CC BY 4.0, \\u00a9 K","path":"a.md",'
        '"source_url":"https://example.org/a","text_sha256":"' + HASH_B + '","title":"T"}],"parser_version":"p"}'
    )

    assert canonical_json(manifest) == expected
    assert corpus_hash(manifest) == hashlib.sha256(expected.encode("ascii")).hexdigest()


# --- render -------------------------------------------------------------------------------------


def test_render_is_pretty_sorted_ascii_and_round_trips():
    manifest = make_manifest("p", [doc("b.md", doc_hash=HASH_C), doc("a.md", license="©")])
    text = render(manifest)

    assert text.endswith("}\n")
    assert text.startswith('{\n  "documents": [\n')
    assert text.isascii()
    assert text.index('"a.md"') < text.index('"b.md"')
    assert parse_manifest(text) == manifest


# --- H4, R3: strict loader ----------------------------------------------------------------------


def problems_of(text: str) -> str:
    with pytest.raises(ManifestError) as error:
        parse_manifest(text)
    return str(error.value)


def test_manifest_error_is_a_setup_error():
    assert issubclass(ManifestError, SetupError)


def test_loader_reports_every_problem_at_once():  # H4
    entry = dataclasses.asdict(doc())
    entry["extra"] = "x"
    del entry["title"]
    entry["license"] = 3
    entry["doc_hash"] = "A" * 64
    entry["text_sha256"] = "b" * 63
    message = problems_of(json.dumps({"parser_version": "p", "documents": [entry]}))

    assert "unknown field 'extra'" in message
    assert "missing field 'title'" in message
    assert "license must be a string" in message
    assert "doc_hash must be 64 lowercase hex characters" in message
    assert "text_sha256 must be 64 lowercase hex characters" in message


def test_loader_rejects_duplicate_json_keys():  # H4
    text = '{"parser_version": "p", "parser_version": "q", "documents": []}'

    assert "duplicate key 'parser_version'" in problems_of(text)


@pytest.mark.parametrize(
    "top, expected",
    [
        ("[]", "top level must be a JSON object"),
        ('{"documents": []}', "missing field 'parser_version'"),
        ('{"parser_version": "p", "documents": [], "corpus_hash": "x"}', "unknown field 'corpus_hash'"),
        ('{"parser_version": "p", "documents": {}}', "documents must be a list"),
        ('{"parser_version": "p", "documents": ["x"]}', "documents[0] must be an object"),
        ('{"parser_version": 1, "documents": []}', "parser_version must be a string"),
        ("{not json", "not valid JSON"),
    ],
)
def test_loader_rejects_bad_shapes(top, expected):  # H4
    assert expected in problems_of(top)


@pytest.mark.parametrize("bad_path", ["", "README.md", ".hidden.md", "..", "a/b.md", "a\\b.md"])
def test_loader_rejects_paths_the_corpus_rule_could_never_yield(bad_path):  # R3
    text = as_json(Manifest(parser_version="p", documents=(doc(bad_path),)))

    assert "path" in problems_of(text) and "not a corpus file name" in problems_of(text)


def test_loader_rejects_duplicate_paths_and_duplicate_doc_hashes():  # R3
    text = as_json(Manifest(parser_version="p", documents=(doc("a.md"), doc("a.md", doc_hash=HASH_C), doc("c.md"))))
    message = problems_of(text)

    assert "duplicate path 'a.md'" in message
    assert "duplicate doc_hash" in message and "c.md" in message


def test_loader_sorts_documents_so_a_hand_reordered_file_is_the_same_content():
    manifest = two_docs()
    reordered = Manifest(parser_version=manifest.parser_version, documents=tuple(reversed(manifest.documents)))

    assert parse_manifest(as_json(reordered)) == manifest


# --- R5: load_manifest I/O ----------------------------------------------------------------------


def test_load_reads_a_rendered_file(tmp_path):
    path = tmp_path / "m.json"
    path.write_text(render(two_docs()))

    assert load_manifest(path) == two_docs()


def test_load_missing_file_is_a_manifest_error(tmp_path):
    with pytest.raises(ManifestError, match="manifest not found"):
        load_manifest(tmp_path / "m.json")


def test_load_directory_is_a_manifest_error(tmp_path):
    with pytest.raises(ManifestError, match="cannot read manifest"):
        load_manifest(tmp_path)


def test_load_non_utf8_file_is_a_manifest_error(tmp_path):
    path = tmp_path / "m.json"
    path.write_bytes(b"\xff\xfe{}")

    with pytest.raises(ManifestError, match="not UTF-8"):
        load_manifest(path)


# --- H5: import boundary ------------------------------------------------------------------------


def test_pure_modules_do_not_import_rag():
    code = "import sys, analytics.errors, analytics.manifest, analytics.paths, analytics.readme_table; assert 'rag' not in sys.modules"

    assert subprocess.run([sys.executable, "-c", code]).returncode == 0


# --- D1 to D3: diff -----------------------------------------------------------------------------


def test_diff_of_equal_manifests_is_empty():  # D3
    assert diff(two_docs(), two_docs()) == []


@pytest.mark.parametrize("field", ["doc_hash", "text_sha256", "title", "source_url", "license"])
def test_diff_names_each_changed_document_field(field):  # D3
    old = two_docs()
    value = "d" * 64 if field in ("doc_hash", "text_sha256") else "changed"
    new = make_manifest(old.parser_version, [dataclasses.replace(old.documents[0], **{field: value}), old.documents[1]])

    assert old != new
    assert diff(old, new) == [f"changed a.md: {field}", f"corpus_hash: {corpus_hash(old)} -> {corpus_hash(new)}"]


def test_diff_names_a_parser_version_change():  # D3
    old = two_docs()
    new = dataclasses.replace(old, parser_version="pypdf==9;lts==2")

    assert old != new
    assert diff(old, new) == [
        "parser_version: pypdf==1;lts==2 -> pypdf==9;lts==2",
        f"corpus_hash: {corpus_hash(old)} -> {corpus_hash(new)}",
    ]


def test_diff_lines_come_in_a_fixed_order():  # D1
    old = make_manifest("p1", [doc("a.md"), doc("c.md", doc_hash=HASH_C), doc("d.md", doc_hash="d" * 64)])
    new = make_manifest(
        "p2",
        [doc("b.md", doc_hash="e" * 64), doc("c.md", doc_hash=HASH_C, title="new"), doc("d.md", doc_hash="d" * 64)],
    )

    assert diff(old, new) == [
        "removed a.md",
        "added b.md",
        "changed c.md: title",
        "parser_version: p1 -> p2",
        f"corpus_hash: {corpus_hash(old)} -> {corpus_hash(new)}",
    ]


def test_diff_lists_field_names_sorted_and_never_values():  # D2
    old = two_docs()
    new = make_manifest(
        old.parser_version,
        [dataclasses.replace(old.documents[0], text_sha256="d" * 64, doc_hash="e" * 64, title="X"), old.documents[1]],
    )
    document_line = diff(old, new)[0]

    assert document_line == "changed a.md: doc_hash, text_sha256, title"
    assert "d" * 64 not in document_line and "e" * 64 not in document_line


# --- E12: atomic write --------------------------------------------------------------------------


def test_write_atomic_writes_the_rendered_form(tmp_path):
    path = tmp_path / "m.json"

    write_atomic(path, two_docs())

    assert path.read_text() == render(two_docs())
    assert [p.name for p in tmp_path.iterdir()] == ["m.json"]
    # NamedTemporaryFile creates 0600; a committed or mounted manifest must stay world-readable.
    assert path.stat().st_mode & 0o777 == 0o644


def test_write_atomic_failure_keeps_the_old_file_and_leaves_no_temp_file(tmp_path, monkeypatch):  # E12
    path = tmp_path / "m.json"
    path.write_text("old")

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError):
        write_atomic(path, two_docs())

    assert path.read_text() == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["m.json"]
