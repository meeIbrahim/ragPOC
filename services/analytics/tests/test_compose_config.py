"""The compose copy of analytics.toml (epic 3 #9, spec K1-K4).

deploy/analytics.compose.toml is what the analytics container reads. It must load, reach every
dependency by its compose service name, and otherwise stay equal to the host analytics.toml, so
a [run] or [matcher] edit in one file alone fails here instead of making host and compose runs
differ silently.
"""

import copy
import tomllib
from pathlib import Path
from typing import Any

from analytics.config import load_config

REPO = Path(__file__).resolve().parents[3]
COMPOSE_CONFIG = REPO / "deploy" / "analytics.compose.toml"
HOST_CONFIG = REPO / "services" / "analytics" / "analytics.toml"
RECIPE_CONFIG = REPO / "deploy" / "config.compose.toml"

# The only values allowed to differ between host and compose (spec A3, plan PD5).
MASKED = (
    ("minio", "endpoint"),
    ("redis", "host"),
    ("store", "path"),
    ("api", "host"),
    ("lint", "recipe_configs"),
)


def _toml(path: Path) -> dict[str, Any]:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _masked(data: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(data)
    for table, key in MASKED:
        out.get(table, {}).pop(key, None)
    for recipe in out.get("recipes", []):
        recipe.pop("endpoint", None)
    return out


def _walk_keys(value: Any) -> list[str]:
    if isinstance(value, dict):
        return [k for key, child in value.items() for k in (key, *_walk_keys(child))]
    if isinstance(value, list):
        return [k for child in value for k in _walk_keys(child)]
    return []


def test_k1_compose_config_loads_with_service_names():
    config = load_config(COMPOSE_CONFIG)

    assert config.store.path == Path("/data/analytics.db")
    assert config.api.host == "0.0.0.0"
    assert config.api.port == 8090
    assert config.minio.endpoint == "minio:9000"
    assert config.redis.host == "redis"
    assert [(r.name, r.endpoint) for r in config.recipes] == [("A", "rag-server:50051")]


def test_k2_compose_config_equals_host_config_outside_the_masked_keys():
    compose, host = _toml(COMPOSE_CONFIG), _toml(HOST_CONFIG)

    # Guard the mask itself: every masked key exists in both files, so a rename cannot hide a diff.
    for data in (compose, host):
        for table, key in MASKED:
            assert key in data[table], f"{table}.{key} missing"
        assert all("endpoint" in recipe for recipe in data["recipes"])
    assert _masked(compose) == _masked(host)


def test_k2_mask_does_not_hide_a_run_edit():
    compose = _toml(COMPOSE_CONFIG)
    edited = copy.deepcopy(compose)
    edited["run"]["k"] = compose["run"]["k"] + 1

    assert _masked(edited) != _masked(compose)


def test_k3_recipe_a_stream_matches_the_compose_consumer():
    recipe_a = next(r for r in load_config(COMPOSE_CONFIG).recipes if r.name == "A")
    consumer = _toml(RECIPE_CONFIG)["redis"]

    assert recipe_a.stream == consumer["stream"]
    assert recipe_a.stream_max_len == consumer["stream_max_len"]


def test_k4_compose_config_holds_no_credentials():
    keys = _walk_keys(_toml(COMPOSE_CONFIG))

    assert keys, "parsed config is empty"
    assert not {"access_key", "secret_key", "password"} & set(keys)
