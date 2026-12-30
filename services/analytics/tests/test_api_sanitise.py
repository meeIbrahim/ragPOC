"""sanitise (epic 4 #2, spec D2/A8, Z1-Z4, plan PD3): no internal address reaches an API response."""

import pytest

from analytics.api.sanitise import sanitise, sanitise_all
from analytics.config import RecipeConfig

ENDPOINT = "rag-a:50051"


@pytest.mark.parametrize(
    ("stored", "returned"),
    [
        ("could not connect to rag-a:50051 now", "could not connect to A now"),
        (
            "last error: UNAVAILABLE: ipv4:172.18.0.5:50051: Connection refused",
            "last error: UNAVAILABLE: A: Connection refused",
        ),
        ("dial ipv6:[::1]:50051 failed", "dial A failed"),
        ("dial ipv6:[fe80::1%eth0]:50051 failed", "dial A failed"),
        ("peer [2001:db8::7]:50051 reset", "peer A reset"),
        ("dial 127.0.0.1:50051 failed", "dial A failed"),
        ("host rag-a.internal:50051 down", "host A down"),
        ("redis at 127.0.0.1:6379 is fine", "redis at 127.0.0.1:6379 is fine"),
        ("port 500512 is not ours: h:500512", "port 500512 is not ours: h:500512"),
        ("started 10:00:00 and stopped 10:05:00", "started 10:00:00 and stopped 10:05:00"),
        ("no address in here", "no address in here"),
        ("two: rag-a:50051 and 10.0.0.2:50051", "two: A and A"),
        ("dial ipv6:%5Bfd00::5%5D:50051 failed", "dial A failed"),
        ("dial ipv6:%5bfd00::5%5d:50051 failed", "dial A failed"),
        ("target dns:rag-a:50051 down", "target dns:A down"),
        ("DNS resolution failed for name=rag-a: no records", "DNS resolution failed for name=A: no records"),
        ("cannot reach rag-a:50051.", "cannot reach A."),
        ("rag-ab and rag-a.local and xrag-a stay", "rag-ab and rag-a.local and xrag-a stay"),
    ],
    ids=[
        "literal endpoint",
        "resolved ipv4",
        "resolved ipv6",
        "ipv6 with zone",
        "bracketed ipv6",
        "bare ip",
        "other hostname same port",
        "other port",
        "longer port",
        "timestamps",
        "no address",
        "two addresses",
        "url-encoded ipv6",
        "url-encoded ipv6 lower case",
        "dns target prefix",
        "bare host in a dns failure",
        "sentence-final dot",
        "longer names keep their host",
    ],
)
def test_z1_sanitising_table(stored, returned):
    assert sanitise(stored, "A", ENDPOINT) == returned


def test_z2_ipv6_literal_endpoint_is_replaced():
    assert sanitise("connect [::1]:50051 refused", "A", "[::1]:50051") == "connect A refused"


def test_z3_none_and_empty_pass_through():
    assert sanitise(None, "A", ENDPOINT) is None
    assert sanitise("", "A", ENDPOINT) == ""


def test_z3_no_endpoint_leaves_text_unchanged():
    assert sanitise("dial 127.0.0.1:50051", "A", None) == "dial 127.0.0.1:50051"
    assert sanitise("dial 127.0.0.1:50051", "A", "") == "dial 127.0.0.1:50051"


def test_z3_endpoint_without_port_replaces_only_the_literal():
    assert sanitise("unix:/tmp/rag.sock gone, 127.0.0.1:50051", "A", "unix:/tmp/rag.sock") == (
        "A gone, 127.0.0.1:50051"
    )


def test_z3_endpoint_without_port_is_replaced_only_as_a_whole_token():
    assert sanitise("rag-api up, rag down, rag.", "A", "rag") == "rag-api up, A down, A."


def test_ip_endpoint_has_no_bare_host_form():
    # the host part is an IP: only the port forms apply, so a lone "10.0.0.5" is not touched here
    assert sanitise("10.0.0.5:50051 and 10.0.0.5", "A", "10.0.0.5:50051") == "A and 10.0.0.5"


def test_z4_recipe_name_with_regex_metacharacters_is_inserted_literally():
    assert sanitise("dial 127.0.0.1:50051", r"r\1$&", ENDPOINT) == r"dial r\1$&"


def recipe(name, endpoint):
    return RecipeConfig(name=name, endpoint=endpoint, stream=f"s-{name}", stream_max_len=10)


def test_sanitise_all_recipes_sharing_a_port_keep_their_own_literal_names():
    # compose: rag-server:50051 and rag-server-b:50051
    recipes = (recipe("A", "rag-server:50051"), recipe("B", "rag-server-b:50051"))
    text = "rag-server-b:50051 failed; rag-server:50051 ok; ipv4:10.0.0.7:50051 refused"

    assert sanitise_all(text, recipes) == "B failed; A ok; recipe endpoint refused"


def test_sanitise_all_bare_hosts_are_named_only_when_unique():
    unique = (recipe("A", "rag-server:50051"), recipe("B", "rag-server-b:50051"))
    assert sanitise_all("name=rag-server-b and name=rag-server", unique) == "name=B and name=A"
    shared = (recipe("A", "localhost:50051"), recipe("B", "localhost:50052"))
    assert sanitise_all("localhost:50052 down, localhost up", shared) == "B down, localhost up"


def test_sanitise_all_applies_each_configured_recipe():
    recipes = (
        RecipeConfig(name="A", endpoint="rag-a:50051", stream="s-a", stream_max_len=10),
        RecipeConfig(name="B", endpoint="rag-b:50052", stream="s-b", stream_max_len=10),
    )
    text = "a at ipv4:10.0.0.1:50051, b at ipv4:10.0.0.2:50052"

    assert sanitise_all(text, recipes) == "a at A, b at B"
    assert sanitise_all(None, recipes) is None
