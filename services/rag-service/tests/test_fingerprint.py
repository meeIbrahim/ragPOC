"""Config fingerprint tests (spec config-fingerprint.md, T1-T9)."""

from __future__ import annotations

import dataclasses
import re
import tomllib
from importlib import metadata
from pathlib import Path

import pytest

from rag.core import config_reader, fingerprint
from rag.ingest import chunking
from rag.transport.status_event import Namespace

SERVICE_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = SERVICE_DIR.parents[1]
PYPROJECT = SERVICE_DIR / "pyproject.toml"
PINNED_PACKAGES = ("pypdf", "langchain-text-splitters")

# T1's expected values are written by hand, not printed by the code under test. The digest comes
# from `shasum -a 256` over CANONICAL_JSON.
PINNED_FINGERPRINT = "c988179ffe06"
RECIPE_B_FINGERPRINT = "18285e2cd920"  # deploy/config.recipe-b.toml (epic 3 #10)
CANONICAL_JSON = (
    '{"chunk_overlap":150,"chunk_size":1000,"chunker_version":1,"embedding_dim":2560,'
    '"embedding_model":"qwen3-embedding:4b",'
    '"parser_version":"pypdf==6.16.2;langchain-text-splitters==1.1.2",'
    '"query_instruction":"Given a question, retrieve passages from documents that answer it"}'
)
PARSER_VERSION = "pypdf==6.16.2;langchain-text-splitters==1.1.2"

INDEX_FIELDS = {"chunk_size", "chunk_overlap", "embedding_model", "embedding_dim", "query_instruction"}
# Query-time or runtime only (S22). A new RagConfig field fails T4 until it is listed in one set.
NOT_INDEX_FIELDS = {
    "collection_prefix", "llm_model", "top_k", "call_timeout", "min_score", "embed_batch_size",
    "reasoning_effort", "max_query_chars", "max_document_ids", "max_k", "system_prompt", "consumer",
}


def _default_rag() -> config_reader.RagConfig:
    base = config_reader.load(REPO_DIR / "deploy" / "config.compose.toml").rag
    return dataclasses.replace(
        base,
        chunk_size=1000,
        chunk_overlap=150,
        embedding_model="qwen3-embedding:4b",
        embedding_dim=2560,
        query_instruction="Given a question, retrieve passages from documents that answer it",
    )


def _dependencies() -> dict[str, str]:
    deps = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["dependencies"]
    return {d.split("=")[0].split(">")[0].split("<")[0].strip(): d for d in deps}


def test_t1_default_recipe_has_the_pinned_fingerprint_and_canonical_json():
    rag = _default_rag()
    assert fingerprint.config_fingerprint(rag) == PINNED_FINGERPRINT
    assert fingerprint.canonical_json(fingerprint.fingerprint_inputs(rag)) == CANONICAL_JSON


@pytest.mark.parametrize(
    "change",
    [
        {"chunk_size": 800},
        {"chunk_overlap": 100},
        {"embedding_model": "other-model"},
        {"embedding_dim": 1024},
        {"query_instruction": "Another instruction"},
    ],
    ids=lambda c: next(iter(c)),
)
def test_t2_each_index_input_changes_the_fingerprint(change):
    rag = _default_rag()
    # Against the same code's own baseline, so an input that was dropped from the hash fails here.
    assert fingerprint.config_fingerprint(dataclasses.replace(rag, **change)) != fingerprint.config_fingerprint(rag)


def test_t3_chunker_version_changes_the_fingerprint(monkeypatch):
    before = fingerprint.config_fingerprint(_default_rag())
    monkeypatch.setattr(chunking, "CHUNKER_VERSION", chunking.CHUNKER_VERSION + 1)
    assert fingerprint.config_fingerprint(_default_rag()) != before


@pytest.mark.parametrize("package", PINNED_PACKAGES)
def test_t3_each_parser_package_version_changes_the_fingerprint(monkeypatch, package):
    real = metadata.version
    before = fingerprint.config_fingerprint(_default_rag())

    def fake(name: str) -> str:
        return "99.0.0" if name == package else real(name)

    monkeypatch.setattr(fingerprint.metadata, "version", fake)
    assert fingerprint.config_fingerprint(_default_rag()) != before


def test_t4_every_other_rag_config_field_leaves_the_fingerprint_unchanged():
    rag = _default_rag()
    names = {f.name for f in dataclasses.fields(config_reader.RagConfig)}
    unclassified = names - INDEX_FIELDS - NOT_INDEX_FIELDS
    assert not unclassified, (
        f"classify {sorted(unclassified)} as index-level (add to the fingerprint inputs) or as "
        "query/runtime only (add to NOT_INDEX_FIELDS)"
    )
    for name in sorted(NOT_INDEX_FIELDS):
        # A sentinel cannot be serialized, so reading the field would raise instead of passing.
        changed = dataclasses.replace(rag, **{name: object()})
        assert fingerprint.config_fingerprint(changed) == PINNED_FINGERPRINT, name


def test_t5_format_is_twelve_lowercase_hex_characters():
    value = fingerprint.config_fingerprint(_default_rag())
    assert re.fullmatch(r"[0-9a-f]{12}", value)


def test_t5_non_ascii_query_instruction_is_escaped_and_stable():
    rag = dataclasses.replace(_default_rag(), query_instruction="Welche Größe hat é?")
    inputs = fingerprint.fingerprint_inputs(rag)
    text = fingerprint.canonical_json(inputs)
    assert text.isascii()
    assert "\\u00f6" in text and "\\u00e9" in text
    first = fingerprint.config_fingerprint(rag)
    assert first == fingerprint.config_fingerprint(dataclasses.replace(rag))
    assert re.fullmatch(r"[0-9a-f]{12}", first)


def test_values_are_hashed_as_read_without_trimming_or_case_folding():
    rag = _default_rag()
    base = fingerprint.config_fingerprint(rag)
    padded = dataclasses.replace(rag, query_instruction=f" {rag.query_instruction}\n")
    shouted = dataclasses.replace(rag, embedding_model=rag.embedding_model.upper())
    assert fingerprint.config_fingerprint(padded) != base
    assert fingerprint.config_fingerprint(shouted) != base


def test_t5_inputs_have_exactly_the_seven_keys():
    # Written out again on purpose, apart from support.FINGERPRINT_INPUT_KEYS, so the two checks stay independent.
    assert set(fingerprint.fingerprint_inputs(_default_rag())) == {
        "chunk_size", "chunk_overlap", "embedding_model", "embedding_dim", "query_instruction",
        "chunker_version", "parser_version",
    }


def test_t6_every_config_file_gives_the_pinned_fingerprint():
    # config.*.toml only: deploy/ also holds the analytics service's own analytics.compose.toml.
    paths = sorted((REPO_DIR / "deploy").glob("config.*.toml")) + [REPO_DIR / "config.toml"]
    assert len(paths) >= 5
    for path in paths:
        rag = config_reader.load(path).rag
        # Recipe B is a different recipe (its own chunker settings), so it pins its own value.
        want = RECIPE_B_FINGERPRINT if path.name == "config.recipe-b.toml" else PINNED_FINGERPRINT
        assert fingerprint.config_fingerprint(rag) == want, path.name


def test_t7_recipes_that_differ_only_in_chunk_size_get_different_fingerprints():
    a = _default_rag()
    b = dataclasses.replace(a, chunk_size=a.chunk_size // 2)
    assert fingerprint.config_fingerprint(a) != fingerprint.config_fingerprint(b)


def test_t8_parser_version_string():
    assert fingerprint.parser_version() == PARSER_VERSION


def test_t9_parser_packages_are_pinned_with_double_equals_to_installed_versions():
    deps = _dependencies()
    for name in PINNED_PACKAGES:
        assert deps[name] == f"{name}=={metadata.version(name)}", (
            f"{name} must be pinned exactly to the installed version: a lockfile refresh "
            "must not change the index fingerprint"
        )


def test_t20_index_name_is_prefix_and_fingerprint_and_follows_index_inputs():
    rag = _default_rag()
    assert fingerprint.index_name(rag) == f"{rag.collection_prefix}-{PINNED_FINGERPRINT}"
    assert fingerprint.index_name(rag) == "pdf-fixed-c988179ffe06"
    changed = dataclasses.replace(rag, chunk_size=rag.chunk_size + 1)
    assert fingerprint.index_name(changed) != fingerprint.index_name(rag)
    assert fingerprint.index_name(changed).startswith(f"{rag.collection_prefix}-")


def test_t4_collection_name_appends_the_namespace_to_the_index_name():
    rag = _default_rag()
    assert fingerprint.collection_name(rag, Namespace.USER) == "pdf-fixed-c988179ffe06-user"
    assert fingerprint.collection_name(rag, Namespace.EVAL) == "pdf-fixed-c988179ffe06-eval"
    changed = dataclasses.replace(rag, chunk_size=rag.chunk_size + 1)
    for namespace in Namespace:
        assert fingerprint.collection_name(changed, namespace) != fingerprint.collection_name(rag, namespace)


def test_the_legacy_fingerprint_is_the_pinned_one_and_lives_here():
    assert fingerprint.LEGACY_FINGERPRINT == PINNED_FINGERPRINT
