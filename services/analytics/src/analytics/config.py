import tomllib
from dataclasses import dataclass
from pathlib import Path

from analytics.errors import SetupError


@dataclass(frozen=True)
class MatcherConfig:
    tau: float


@dataclass(frozen=True)
class Config:
    matcher: MatcherConfig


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
        if key != "matcher":
            problems.append(f"unknown table [{key}]")
    matcher = data.get("matcher")
    tau: float | None = None
    if "matcher" in data and not isinstance(matcher, dict):
        problems.append("matcher must be a table")
    elif not isinstance(matcher, dict):
        problems.append("missing [matcher] table")
    else:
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
    if problems or tau is None:
        raise SetupError(f"{path}: " + "; ".join(problems))
    return Config(matcher=MatcherConfig(tau=tau))
