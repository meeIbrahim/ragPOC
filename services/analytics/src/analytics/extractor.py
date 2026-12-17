import importlib.util

from analytics.errors import SetupError

__all__ = ["SetupError", "require_reference_extractor"]


def require_reference_extractor() -> None:
    # find_spec instead of import: this module must not pull in rag, and an image built with
    # --no-group golden has no rag at all.
    if importlib.util.find_spec("rag") is None:
        raise SetupError("reference extractor not installed: run `uv sync --group golden`")
