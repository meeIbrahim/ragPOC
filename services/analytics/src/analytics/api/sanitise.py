"""Strip a recipe's internal address from text the API returns (epic 4 #2, spec D2/A8, plan PD3).

The UI shows `failure_reason`, `probe_error` and error `detail` verbatim in client demos. gRPC
errors name the configured endpoint, its bare host (`name=rag-a` in a DNS failure), or the address
it resolved to (`ipv4:172.18.0.5:50051`, `ipv6:%5Bfd00::5%5D:50051`), so each becomes the recipe
name. A run's or probe's text belongs to one recipe, so any address on that recipe's port is its
own. An error `detail` is not tied to a recipe: there, literal endpoints and hosts are replaced
first, and an address on a port that several recipes share gets a neutral label instead of a guess.
"""

import re
from collections.abc import Iterable, Sequence
from typing import Protocol

# For a resolved address on a port shared by several recipes in an error detail.
SHARED_PORT_LABEL = "recipe endpoint"

# Not part of a longer name or address: no word char, dot, hyphen or %-escape before it, and
# no word char, hyphen or dot-then-word after it (a sentence's final dot is fine).
_BEFORE = r"(?<![\w.%-])"
_AFTER = r"(?![\w-]|\.\w)"
_IP = re.compile(r"^[0-9.]+$|^\[.*\]$")


class _Named(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def endpoint(self) -> str: ...


def _port(endpoint: str) -> str | None:
    _, sep, port = endpoint.rpartition(":")
    return port if sep and port.isdigit() else None


def _host(endpoint: str) -> str | None:
    """The endpoint's host when it is a name (an IP is covered by the port forms)."""
    host, sep, port = endpoint.rpartition(":")
    if not sep or not port.isdigit() or not host or _IP.match(host):
        return None
    return host


def _literal_pattern(endpoint: str, with_host: bool) -> re.Pattern[str]:
    forms = [_BEFORE + re.escape(endpoint) + _AFTER]
    host = _host(endpoint) if with_host else None
    if host is not None:
        forms.append(_BEFORE + re.escape(host) + _AFTER)
    return re.compile("|".join(f"(?:{form})" for form in forms))


def _port_pattern(port: str) -> re.Pattern[str]:
    tail = re.escape(":" + port) + r"(?!\d)"
    forms = [
        # grpc-core prints resolved IPv6 with brackets as %5B / %5D
        r"ipv6:(?:%5[Bb]|\[)[^\]%]*(?:%25[^\]%]*)?(?:%5[Dd]|\])" + tail,
        r"ipv6:\[[^\]]*\]" + tail,
        r"ipv4:[0-9.]+" + tail,
        r"\[[0-9A-Za-z:.%]*\]" + tail,
        # a hostname or dotted IP, not the tail of a longer token such as `ipv4:` or a timestamp
        _BEFORE + r"[A-Za-z0-9][A-Za-z0-9.-]*" + tail,
    ]
    return re.compile("|".join(f"(?:{form})" for form in forms))


def _replace(pattern: re.Pattern[str], text: str, label: str) -> str:
    # A function, not a template, so a name like `r\1` is inserted as written (spec Z4).
    return pattern.sub(lambda _: label, text)


def sanitise(text: str | None, recipe: str, endpoint: str | None) -> str | None:
    """Text that belongs to `recipe`: a run's failure_reason or a probe error."""
    if not text or not endpoint:
        return text
    text = _replace(_literal_pattern(endpoint, with_host=True), text, recipe)
    port = _port(endpoint)
    if port is not None:
        text = _replace(_port_pattern(port), text, recipe)
    return text


def sanitise_all(text: str | None, recipes: Iterable[_Named]) -> str | None:
    """Text not tied to one recipe, such as an error detail (spec A8)."""
    named = [r for r in recipes if r.endpoint]
    if not text or not named:
        return text
    hosts = [_host(r.endpoint) for r in named]
    for recipe, host in zip(named, hosts):
        # A host two recipes share (`localhost` on the host stack) names neither: only the
        # literal endpoint is replaced then.
        unique_host = host is not None and hosts.count(host) == 1
        text = _replace(_literal_pattern(recipe.endpoint, with_host=unique_host), text, recipe.name)
    by_port: dict[str, list[str]] = {}
    for recipe in named:
        port = _port(recipe.endpoint)
        if port is not None:
            by_port.setdefault(port, []).append(recipe.name)
    for port, names in by_port.items():
        text = _replace(_port_pattern(port), text, _label(names))
    return text


def _label(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else SHARED_PORT_LABEL
