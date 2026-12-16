"""Golden chunk tests (spec config-fingerprint.md, T10, T11).

A change in our parsing or chunking code that alters the chunks must come with a CHUNKER_VERSION
bump, because it changes what an index holds.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from pypdf import PdfReader

from rag.core import fingerprint
from rag.ingest import chunking

TESTS = Path(__file__).resolve().parent
GOLDEN_FILE = TESTS / "golden" / "chunks.json"
FIXTURES = TESTS / "fixtures"
INPUTS = ("golden.md", "golden.pdf", "golden.txt")


def _load_script():
    path = TESTS / "golden" / "update_chunks.py"
    spec = importlib.util.spec_from_file_location("update_chunks", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_t10_chunks_reproduce_the_golden_file_and_its_versions_are_current():
    script = _load_script()
    recorded = json.loads(GOLDEN_FILE.read_text(encoding="utf-8"))
    current = script.build_document()

    assert recorded["chunker_version"] == chunking.CHUNKER_VERSION and recorded[
        "parser_version"
    ] == fingerprint.parser_version(), (
        "golden chunks were made with other versions: bump CHUNKER_VERSION if the chunks "
        "changed, then regenerate with `uv run python tests/golden/update_chunks.py`"
    )
    assert recorded == current, (
        "chunks changed: bump CHUNKER_VERSION in rag/ingest/chunking.py (a new fingerprint means "
        "a new index), then regenerate with `uv run python tests/golden/update_chunks.py`"
    )


def test_t10_inputs_are_large_enough_to_exercise_overlap_headings_and_page_joins():
    recorded = json.loads(GOLDEN_FILE.read_text(encoding="utf-8"))
    assert set(recorded["chunks"]) == set(INPUTS)
    for name in INPUTS:
        assert len(recorded["chunks"][name]) >= 3, name
    assert len(PdfReader(FIXTURES / "golden.pdf").pages) >= 2


@pytest.fixture
def script():
    return _load_script()


def _document(script, **overrides):
    document = script.build_document()
    document.update(overrides)
    return document


def test_t11_refuses_when_chunks_changed_under_the_same_versions(script, tmp_path):
    target = tmp_path / "chunks.json"
    stale = _document(script)
    stale["chunks"]["golden.txt"] = ["something else"]
    target.write_text(json.dumps(stale, indent=2) + "\n", encoding="utf-8")
    before = target.read_bytes()

    with pytest.raises(script.Refused) as excinfo:
        script.regenerate(target)

    assert "CHUNKER_VERSION" in str(excinfo.value)
    assert target.read_bytes() == before


def test_t11_writes_when_the_chunker_version_changed(script, tmp_path):
    target = tmp_path / "chunks.json"
    stale = _document(script, chunker_version=chunking.CHUNKER_VERSION - 1)
    stale["chunks"]["golden.txt"] = ["something else"]
    target.write_text(json.dumps(stale, indent=2) + "\n", encoding="utf-8")

    script.regenerate(target)

    assert json.loads(target.read_text(encoding="utf-8")) == script.build_document()


def test_t11_writes_when_the_parser_version_changed(script, tmp_path):
    target = tmp_path / "chunks.json"
    stale = _document(script, parser_version="pypdf==0.0.0;langchain-text-splitters==0.0.0")
    stale["chunks"]["golden.md"] = ["something else"]
    target.write_text(json.dumps(stale, indent=2) + "\n", encoding="utf-8")

    script.regenerate(target)

    assert json.loads(target.read_text(encoding="utf-8")) == script.build_document()


def test_t11_writes_when_no_file_exists(script, tmp_path):
    target = tmp_path / "chunks.json"
    script.regenerate(target)
    assert json.loads(target.read_text(encoding="utf-8")) == script.build_document()


def test_t11_rewriting_an_up_to_date_file_changes_nothing(script, tmp_path):
    target = tmp_path / "chunks.json"
    script.regenerate(target)
    first = target.read_bytes()
    script.regenerate(target)
    assert target.read_bytes() == first
