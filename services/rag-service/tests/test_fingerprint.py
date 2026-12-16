"""Config fingerprint tests (spec config-fingerprint.md, T1-T9)."""

from __future__ import annotations

import tomllib
from importlib import metadata
from pathlib import Path

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"
PINNED_PACKAGES = ("pypdf", "langchain-text-splitters")


def _dependencies() -> dict[str, str]:
    deps = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["dependencies"]
    return {d.split("=")[0].split(">")[0].split("<")[0].strip(): d for d in deps}


def test_t9_parser_packages_are_pinned_with_double_equals_to_installed_versions():
    deps = _dependencies()
    for name in PINNED_PACKAGES:
        assert deps[name] == f"{name}=={metadata.version(name)}", (
            f"{name} must be pinned exactly to the installed version: a lockfile refresh "
            "must not change the index fingerprint"
        )
