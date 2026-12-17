import pytest

from analytics.config import Config, LintConfig, MatcherConfig, default_config_path, load_config
from analytics.errors import SetupError


LINT = """
[lint]
min_passage_tokens = 15
max_passage_tokens = 80
leakage_ngram = 5
full_coverage_min_overlap = 50
recipe_configs = ["recipes/a.toml"]
"""


def write(tmp_path, body: str):
    path = tmp_path / "analytics.toml"
    path.write_text(body)
    return path


def lint_with(**changes) -> str:
    """The [lint] table with some values replaced; a value of None drops the key."""
    values = {
        "min_passage_tokens": "15",
        "max_passage_tokens": "80",
        "leakage_ngram": "5",
        "full_coverage_min_overlap": "50",
        "recipe_configs": '["recipes/a.toml"]',
    }
    values.update({k: v for k, v in changes.items() if v is not None})
    for key, value in changes.items():
        if value is None:
            del values[key]
    return "[lint]\n" + "".join(f"{k} = {v}\n" for k, v in values.items())


def test_k1_committed_config_loads():
    path = default_config_path()
    assert path.name == "analytics.toml"
    assert path.parent.name == "analytics"
    config = load_config(path)
    assert config.matcher == MatcherConfig(tau=0.8)
    assert config.lint.min_passage_tokens == 15


def test_c1_lint_table_loads_with_recipe_configs_resolved_against_the_toml_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path.parent)
    config = load_config(write(tmp_path, "[matcher]\ntau = 0.8\n" + LINT))
    assert config == Config(
        matcher=MatcherConfig(tau=0.8),
        lint=LintConfig(
            min_passage_tokens=15,
            max_passage_tokens=80,
            leakage_ngram=5,
            full_coverage_min_overlap=50,
            recipe_configs=(tmp_path / "recipes" / "a.toml",),
        ),
    )


def test_c3_committed_config_recipe_configs_exist():
    config = load_config(default_config_path())
    assert config.lint.recipe_configs
    for recipe in config.lint.recipe_configs:
        assert recipe.is_file(), recipe


@pytest.mark.parametrize(
    "body, fragment",
    [
        ("[matcher\ntau = 0.8", "not valid TOML"),
        (LINT, "[matcher]"),
        ("[matcher]\n" + LINT, "tau"),
        ("[matcher]\ntau = 0.8\ntua = 1\n" + LINT, "tua"),
        ('[matcher]\ntau = "0.8"\n' + LINT, "number"),
        ("[matcher]\ntau = true\n" + LINT, "number"),
        ("[matcher]\ntau = 0\n" + LINT, "(0, 1]"),
        ("[matcher]\ntau = 1.01\n" + LINT, "(0, 1]"),
        ("matcher = 5\n" + LINT, "must be a table"),
        ("[matcher]\ntau = 0.8\n[other]\nx = 1\n" + LINT, "other"),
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
        load_config(write(tmp_path, '[matcher]\ntau = "x"\ntua = 1\n[extra]\n' + LINT))
    message = str(error.value)
    assert "number" in message
    assert "tua" in message
    assert "extra" in message


def test_k3_tau_one_accepted_and_int_becomes_float(tmp_path):
    config = load_config(write(tmp_path, "[matcher]\ntau = 1\n" + LINT))
    assert config.matcher.tau == 1.0
    assert isinstance(config.matcher.tau, float)


def test_k2_invalid_utf8(tmp_path):
    path = tmp_path / "analytics.toml"
    path.write_bytes(b"[matcher]\ntau=\xff\n")
    with pytest.raises(SetupError, match="UTF-8"):
        load_config(path)


@pytest.mark.parametrize(
    "lint, fragment",
    [
        (None, "missing [lint] table"),
        ("lint = 5\n", "lint must be a table"),
        (lint_with(min_passage_tokens=None), "missing lint.min_passage_tokens"),
        (lint_with() + "extra = 1\n", "unknown key lint.extra"),
        (lint_with(min_passage_tokens="true"), "lint.min_passage_tokens must be an integer"),
        (lint_with(max_passage_tokens="80.0"), "lint.max_passage_tokens must be an integer"),
        (lint_with(min_passage_tokens="90"), "min_passage_tokens must not exceed"),
        (lint_with(min_passage_tokens="2"), "min_passage_tokens must be at least 3"),
        (lint_with(leakage_ngram="0"), "leakage_ngram must be at least 1"),
        (lint_with(full_coverage_min_overlap="-1"), "full_coverage_min_overlap must be at least 0"),
        (lint_with(recipe_configs="[]"), "recipe_configs must be a non-empty list"),
        (lint_with(recipe_configs='"a.toml"'), "recipe_configs must be a non-empty list"),
        (lint_with(recipe_configs='["a.toml", "a.toml"]'), "duplicate"),
        (lint_with(recipe_configs='[""]'), "non-empty string"),
        (lint_with(recipe_configs="[1]"), "non-empty string"),
    ],
)
def test_c2_bad_lint_table_raises(tmp_path, lint, fragment):
    matcher = "[matcher]\ntau = 0.8\n"
    # a top-level key must come before any table header
    body = lint + matcher if lint is not None and lint.startswith("lint =") else matcher + (lint or "")
    with pytest.raises(SetupError, match="analytics.toml") as error:
        load_config(write(tmp_path, body))
    assert fragment in str(error.value)


def test_c2_every_lint_problem_is_listed_at_once(tmp_path):
    body = "[matcher]\ntau = 0.8\n" + lint_with(
        min_passage_tokens="true", leakage_ngram="0", recipe_configs="[]"
    )
    with pytest.raises(SetupError) as error:
        load_config(write(tmp_path, body))
    message = str(error.value)
    assert "min_passage_tokens" in message
    assert "leakage_ngram" in message
    assert "recipe_configs" in message
