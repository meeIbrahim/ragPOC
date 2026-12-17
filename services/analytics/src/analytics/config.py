import tomllib
from dataclasses import dataclass
from pathlib import Path

from analytics.errors import SetupError
from analytics.matcher import N


@dataclass(frozen=True)
class MatcherConfig:
    tau: float


@dataclass(frozen=True)
class LintConfig:
    min_passage_tokens: int
    max_passage_tokens: int
    leakage_ngram: int
    full_coverage_min_overlap: int
    recipe_configs: tuple[Path, ...]  # resolved against the folder of analytics.toml


@dataclass(frozen=True)
class Config:
    matcher: MatcherConfig
    lint: LintConfig


def default_config_path() -> Path:
    # src/analytics/config.py -> services/analytics. Slice 1b's image passes an explicit path.
    return Path(__file__).resolve().parents[2] / "analytics.toml"


def load_config(path: Path) -> Config:
    """Every problem is reported at once; a typo or out-of-range value never falls back to a default."""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as error:
        raise SetupError(f"{path}: cannot read ({error.strerror or error})") from None
    except UnicodeDecodeError:
        raise SetupError(f"{path}: cannot read (not valid UTF-8)") from None
    try:
        data = tomllib.loads(raw)
    except tomllib.TOMLDecodeError as error:
        raise SetupError(f"{path}: not valid TOML ({error})") from None

    problems: list[str] = []
    for key in data:
        if key not in ("matcher", "lint"):
            problems.append(f"unknown table [{key}]")
    tau = _load_matcher(data, problems)
    lint = _load_lint(data, path.parent, problems)
    if problems or tau is None or lint is None:
        raise SetupError(f"{path}: " + "; ".join(problems))
    return Config(matcher=MatcherConfig(tau=tau), lint=lint)


def _table(data: dict, name: str, problems: list[str]) -> dict | None:
    value = data.get(name)
    if name in data and not isinstance(value, dict):
        problems.append(f"{name} must be a table")
    elif not isinstance(value, dict):
        problems.append(f"missing [{name}] table")
    else:
        return value
    return None


def _load_matcher(data: dict, problems: list[str]) -> float | None:
    matcher = _table(data, "matcher", problems)
    if matcher is None:
        return None
    tau: float | None = None
    for key in matcher:
        if key != "tau":
            problems.append(f"unknown key matcher.{key}")
    if "tau" not in matcher:
        problems.append("missing matcher.tau")
    else:
        value = matcher["tau"]
        # bool is an int subclass, but `tau = true` is a typo, not a threshold
        if isinstance(value, bool) or not isinstance(value, int | float):
            problems.append(f"matcher.tau must be a number, got {value!r}")
        elif not 0 < value <= 1:
            problems.append(f"matcher.tau must be in (0, 1], got {value}")
        else:
            tau = float(value)
    return tau


_LINT_INTS = ("min_passage_tokens", "max_passage_tokens", "leakage_ngram", "full_coverage_min_overlap")


def _load_lint(data: dict, base: Path, problems: list[str]) -> LintConfig | None:
    lint = _table(data, "lint", problems)
    if lint is None:
        return None
    before = len(problems)
    for key in lint:
        if key not in (*_LINT_INTS, "recipe_configs"):
            problems.append(f"unknown key lint.{key}")
    ints: dict[str, int] = {}
    for key in _LINT_INTS:
        if key not in lint:
            problems.append(f"missing lint.{key}")
            continue
        value = lint[key]
        # bool is an int subclass, but `leakage_ngram = true` is a typo, not a number
        if isinstance(value, bool) or not isinstance(value, int):
            problems.append(f"lint.{key} must be an integer, got {value!r}")
        else:
            ints[key] = value
    low, high = ints.get("min_passage_tokens"), ints.get("max_passage_tokens")
    if low is not None and low < N:
        problems.append(f"lint.min_passage_tokens must be at least {N}, got {low}")
    if low is not None and high is not None and low > high:
        problems.append(f"lint.min_passage_tokens must not exceed lint.max_passage_tokens ({low} > {high})")
    if ints.get("leakage_ngram", 1) < 1:
        problems.append(f"lint.leakage_ngram must be at least 1, got {ints['leakage_ngram']}")
    if ints.get("full_coverage_min_overlap", 0) < 0:
        problems.append(
            f"lint.full_coverage_min_overlap must be at least 0, got {ints['full_coverage_min_overlap']}"
        )
    recipes = _recipe_configs(lint, base, problems)
    if len(problems) > before or recipes is None:
        return None
    return LintConfig(recipe_configs=recipes, **ints)


def _recipe_configs(lint: dict, base: Path, problems: list[str]) -> tuple[Path, ...] | None:
    if "recipe_configs" not in lint:
        problems.append("missing lint.recipe_configs")
        return None
    value = lint["recipe_configs"]
    if not isinstance(value, list) or not value:
        problems.append("lint.recipe_configs must be a non-empty list of file paths")
        return None
    before = len(problems)
    seen: set[str] = set()
    for index, entry in enumerate(value):
        if not isinstance(entry, str) or not entry:
            problems.append(f"lint.recipe_configs[{index}] must be a non-empty string")
        elif entry in seen:
            problems.append(f"lint.recipe_configs[{index}] is a duplicate: {entry}")
        else:
            seen.add(entry)
    return tuple(base / entry for entry in value) if len(problems) == before else None
