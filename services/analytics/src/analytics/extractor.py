import importlib.util


class SetupError(Exception):
    """The environment lacks something a command needs; the CLI reports it and exits 2."""


def require_reference_extractor() -> None:
    # find_spec instead of import: this module must not pull in rag, and an image built with
    # --no-group golden has no rag at all.
    if importlib.util.find_spec("rag") is None:
        raise SetupError("reference extractor not installed: run `uv sync --group golden`")
