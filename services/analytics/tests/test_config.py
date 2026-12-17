import pytest

from analytics.config import Config, MatcherConfig, default_config_path, load_config
from analytics.errors import SetupError


def write(tmp_path, body: str):
    path = tmp_path / "analytics.toml"
    path.write_text(body)
    return path


def test_k1_committed_config_loads():
    path = default_config_path()
    assert path.name == "analytics.toml"
    assert path.parent.name == "analytics"
    assert load_config(path) == Config(matcher=MatcherConfig(tau=0.8))


@pytest.mark.parametrize(
    "body, fragment",
    [
        ("[matcher\ntau = 0.8", "not valid TOML"),
        ("", "[matcher]"),
        ("[matcher]\n", "tau"),
        ("[matcher]\ntau = 0.8\ntua = 1\n", "tua"),
        ('[matcher]\ntau = "0.8"\n', "number"),
        ("[matcher]\ntau = true\n", "number"),
        ("[matcher]\ntau = 0\n", "(0, 1]"),
        ("[matcher]\ntau = 1.01\n", "(0, 1]"),
        ("matcher = 5\n", "must be a table"),
        ("[matcher]\ntau = 0.8\n[other]\nx = 1\n", "other"),
    ],
)
def test_k2_bad_config_raises(tmp_path, body, fragment):
    with pytest.raises(SetupError, match="analytics.toml") as error:
        load_config(write(tmp_path, body))
    assert fragment in str(error.value)


def test_k2_missing_file(tmp_path):
    with pytest.raises(SetupError, match="cannot read"):
        load_config(tmp_path / "nope.toml")


def test_k2_every_problem_is_listed(tmp_path):
    with pytest.raises(SetupError) as error:
        load_config(write(tmp_path, '[matcher]\ntau = "x"\ntua = 1\n[extra]\n'))
    message = str(error.value)
    assert "number" in message
    assert "tua" in message
    assert "extra" in message


def test_k3_tau_one_accepted_and_int_becomes_float(tmp_path):
    config = load_config(write(tmp_path, "[matcher]\ntau = 1\n"))
    assert config.matcher.tau == 1.0
    assert isinstance(config.matcher.tau, float)


def test_k2_invalid_utf8(tmp_path):
    path = tmp_path / "analytics.toml"
    path.write_bytes(b"[matcher]\ntau=\xff\n")
    with pytest.raises(SetupError, match="UTF-8"):
        load_config(path)
