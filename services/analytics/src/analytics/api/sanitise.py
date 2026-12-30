"""Strip a recipe's internal address from text the API returns (epic 4 #2, spec D2/A8, plan PD3).

The UI shows `failure_reason`, `probe_error` and error `detail` verbatim in client demos. gRPC
errors name the configured endpoint, or the address it resolved to (`ipv4:172.18.0.5:50051`), so
both forms are replaced with the recipe name. A text belongs to one recipe, so any address on that
recipe's port is that recipe's own; a different port, or a longer number, is left alone.
"""

import re
from collections.abc import Iterable
from typing import Protocol


class _Named(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def endpoint(self) -> str: ...


def _pattern(endpoint: str) -> re.Pattern[str]:
    literal = re.escape(endpoint) + (r"(?!\d)" if endpoint[-1].isdigit() else "")
    _, _, port = endpoint.rpartition(":")
    if not port.isdigit():
        return re.compile(literal)
    tail = re.escape(":" + port) + r"(?!\d)"
    forms = [
        literal,
        r"ipv6:\[[^\]]*\]" + tail,
        r"ipv4:[0-9.]+" + tail,
        r"\[[0-9A-Za-z:.%]*\]" + tail,
        # a hostname or dotted IP, not the tail of a longer token such as `ipv4:` or a timestamp
        r"(?<![\w.:-])[A-Za-z0-9][A-Za-z0-9.-]*" + tail,
    ]
    return re.compile("|".join(f"(?:{form})" for form in forms))


def sanitise(text: str | None, recipe: str, endpoint: str | None) -> str | None:
    if not text or not endpoint:
        return text
    # A function, not a template, so a name like `r\1` is inserted as written (spec Z4).
    return _pattern(endpoint).sub(lambda _: recipe, text)


def sanitise_all(text: str | None, recipes: Iterable[_Named]) -> str | None:
    """For text not tied to one recipe, such as an error detail: each recipe's addresses become
    that recipe's name, in config order."""
    for recipe in recipes:
        text = sanitise(text, recipe.name, recipe.endpoint)
    return text
