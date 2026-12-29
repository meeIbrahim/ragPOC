"""Recipe B's rag-service config (epic 3 #10, spec R1-R3).

deploy/config.recipe-b.toml is what rag-migrate-b, rag-consumer-b and rag-server-b read. It must
equal recipe A's compose config apart from the values that make it a second recipe, so a [rag] or
[rag.consumer] edit to one file alone fails here instead of making the two recipes differ in a
way the comparison does not name.
"""

import copy
import importlib.util
import tomllib
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[3]
RECIPE_A = REPO / "deploy" / "config.compose.toml"
RECIPE_B = REPO / "deploy" / "config.recipe-b.toml"
HAS_RAG = importlib.util.find_spec("rag") is not None

# The only values allowed to differ between recipe A and recipe B (spec A1, plan PD9).
MASKED = (
    ("rag", "chunk_size"),
    ("rag", "chunk_overlap"),
    ("rag", "collection_prefix"),
    ("redis", "stream"),
    ("redis", "consumer_group"),
    ("rag_grpc", "host"),
)


def _toml(path: Path) -> dict[str, Any]:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _masked(data: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(data)
    for table, key in MASKED:
        out[table].pop(key)
    return out


def test_r1_recipe_b_equals_recipe_a_outside_the_masked_keys():
    a, b = _toml(RECIPE_A), _toml(RECIPE_B)

    # Guard the mask itself: every masked key exists in both files, so a rename cannot hide a diff.
    for data in (a, b):
        for table, key in MASKED:
            assert key in data[table], f"{table}.{key} missing"
    assert _masked(a) == _masked(b)


@pytest.mark.parametrize(
    "table, key, value",
    [("rag.consumer", "job_timeout", "30m"), ("rag", "embedding_dim", 1024), ("redis", "status_stream", "x")],
)
def test_r1_mask_does_not_hide_an_edit_to_one_file(table, key, value):
    b = _toml(RECIPE_B)
    edited = copy.deepcopy(b)
    target = edited
    for part in table.split("."):
        target = target[part]
    assert target[key] != value
    target[key] = value

    assert _masked(edited) != _masked(_toml(RECIPE_A))


def test_r2_recipe_b_values_are_pinned():
    a, b = _toml(RECIPE_A), _toml(RECIPE_B)

    assert (b["rag"]["chunk_size"], b["rag"]["chunk_overlap"]) == (500, 75)  # Decisions 10, 16
    assert b["rag"]["collection_prefix"] == "recipe-b"
    assert b["redis"]["stream"] == "ingest.docs.recipe-b"
    assert b["redis"]["consumer_group"] == "rag-recipe-b"
    assert b["rag_grpc"]["host"] == "rag-server-b"
    # B's eval status events go to the shared stream; center skips them (S17).
    assert b["redis"]["status_stream"] == a["redis"]["status_stream"]
    # A shared stream or group would let A's consumer take B's ingest events (edge 3).
    assert b["redis"]["stream"] != a["redis"]["stream"]
    assert b["redis"]["consumer_group"] != a["redis"]["consumer_group"]


@pytest.mark.skipif(not HAS_RAG, reason="rag-service (golden group) not installed")
def test_r3_recipes_get_different_fingerprints_and_four_distinct_collections():
    from rag.core import config_reader
    from rag.core.fingerprint import LEGACY_FINGERPRINT, collection_name, config_fingerprint
    from rag.transport.status_event import Namespace

    a, b = config_reader.load(RECIPE_A).rag, config_reader.load(RECIPE_B).rag

    assert config_fingerprint(a) != config_fingerprint(b)
    assert config_fingerprint(b) != LEGACY_FINGERPRINT
    names = {collection_name(rag, ns) for rag in (a, b) for ns in (Namespace.USER, Namespace.EVAL)}
    assert len(names) == 4
    assert collection_name(b, Namespace.EVAL) == f"recipe-b-{config_fingerprint(b)}-eval"
