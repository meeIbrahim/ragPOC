import re
import tomllib
from collections.abc import Mapping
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
class RunConfig:
    k: int  # Retrieve k; scoring derives k in {1, 3, 5, 10} from it
    max_attempts: int  # ingest retry cap
    progress_window_s: int  # Decision 1
    readiness_timeout_s: int  # Decision 1
    unreachable_streak: int  # Decision 19
    index_status_deadline_s: int
    retrieve_deadline_s: int
    io_deadline_s: int  # MinIO and Redis connect/read bound for the ingest driver (#3, D2)
    readiness_poll_s: int  # IndexStatus poll interval during PREPARING (#4, A1)
    dispatch_poll_s: int  # executor queue poll, a safety net behind wake() (#7, A6)


@dataclass(frozen=True)
class MinioConfig:
    endpoint: str  # host:port as seen from analytics; never the browser-facing public_url
    secure: bool
    ingestion_bucket: str


@dataclass(frozen=True)
class RedisConfig:
    host: str
    port: int


@dataclass(frozen=True)
class RecipeConfig:
    name: str
    endpoint: str  # gRPC target host:port
    stream: str
    stream_max_len: int


@dataclass(frozen=True)
class StoreConfig:
    path: Path  # SQLite file, resolved against the folder of analytics.toml (#8, A12)


@dataclass(frozen=True)
class ApiConfig:
    host: str
    port: int
    shutdown_timeout_s: int  # bound on executor.stop(); a run left active resumes on the next start


@dataclass(frozen=True)
class Config:
    matcher: MatcherConfig
    lint: LintConfig
    run: RunConfig
    minio: MinioConfig
    redis: RedisConfig
    recipes: tuple[RecipeConfig, ...]  # file order
    store: StoreConfig
    api: ApiConfig

    def recipe(self, name: str) -> RecipeConfig | None:
        return next((recipe for recipe in self.recipes if recipe.name == name), None)


ACCESS_KEY_VAR = "ANALYTICS_MINIO_ACCESS_KEY"
SECRET_KEY_VAR = "ANALYTICS_MINIO_SECRET_KEY"


@dataclass(frozen=True)
class MinioCredentials:
    access_key: str
    secret_key: str

    def __repr__(self) -> str:
        return f"MinioCredentials(access_key={self.access_key!r}, secret_key='***')"


def load_minio_credentials(environ: Mapping[str, str]) -> MinioCredentials:
    """Credentials never live in analytics.toml (spec D2). load_config does not call this, so the
    golden tools run without them; the service entrypoint does."""
    missing = [name for name in (ACCESS_KEY_VAR, SECRET_KEY_VAR) if not environ.get(name)]
    if missing:
        raise SetupError("MinIO credentials: set " + ", ".join(missing) + " in the environment")
    return MinioCredentials(access_key=environ[ACCESS_KEY_VAR], secret_key=environ[SECRET_KEY_VAR])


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
        if key not in ("matcher", "lint", "run", "minio", "redis", "recipes", "store", "api"):
            problems.append(f"unknown table [{key}]")
    tau = _load_matcher(data, problems)
    lint = _load_lint(data, path.parent, problems)
    run = _load_run(data, problems)
    minio = _load_minio(data, problems)
    redis = _load_redis(data, problems)
    recipes = _load_recipes(data, problems)
    store = _load_store(data, path.parent, problems)
    api = _load_api(data, problems)
    if problems or any(part is None for part in (tau, lint, run, minio, redis, recipes, store, api)):
        raise SetupError(f"{path}: " + "; ".join(problems))
    return Config(
        matcher=MatcherConfig(tau=tau),
        lint=lint,
        run=run,
        minio=minio,
        redis=redis,
        recipes=recipes,
        store=store,
        api=api,
    )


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


# --- Service tables (epic 3 #2). Each loader appends to problems and returns None on any problem.

_RUN_INTS = (
    "k",
    "max_attempts",
    "progress_window_s",
    "readiness_timeout_s",
    "unreachable_streak",
    "index_status_deadline_s",
    "retrieve_deadline_s",
    "io_deadline_s",
    "readiness_poll_s",
    "dispatch_poll_s",
)
_CREDENTIAL_KEYS = ("access_key", "secret_key", "password")
_RECIPE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
# host:port with no scheme or path: a URL here is the public_url mistake the spike ran into
# Underscores allowed: compose service names may contain them. IPv6 literals are not supported.
_ENDPOINT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*:([0-9]{1,5})")
_MAX_PORT = 65535


def _keys(table: dict, where: str, allowed: tuple[str, ...], problems: list[str]) -> None:
    for key in table:
        if key in _CREDENTIAL_KEYS and where in ("minio", "redis"):
            problems.append(
                f"{where}.{key}: credentials come from the environment "
                f"({ACCESS_KEY_VAR} / {SECRET_KEY_VAR}); remove it from the file"
            )
        elif key not in allowed:
            problems.append(f"unknown key {where}.{key}")
    for key in allowed:
        if key not in table:
            problems.append(f"missing {where}.{key}")


def _int(table: dict, where: str, key: str, problems: list[str], minimum: int = 1) -> int | None:
    if key not in table:
        return None  # reported by _keys
    value = table[key]
    # bool is an int subclass, but `k = true` is a typo, not a number
    if isinstance(value, bool) or not isinstance(value, int):
        problems.append(f"{where}.{key} must be an integer, got {value!r}")
    elif value < minimum:
        problems.append(f"{where}.{key} must be at least {minimum}, got {value}")
    else:
        return value
    return None


def _port(table: dict, where: str, problems: list[str]) -> int | None:
    if "port" not in table:
        return None
    value = table["port"]
    if isinstance(value, bool) or not isinstance(value, int):
        problems.append(f"{where}.port must be an integer, got {value!r}")
    elif not 1 <= value <= _MAX_PORT:
        problems.append(f"{where}.port must be in 1-{_MAX_PORT}, got {value}")
    else:
        return value
    return None


def _text(table: dict, where: str, key: str, problems: list[str]) -> str | None:
    if key not in table:
        return None
    value = table[key]
    if not isinstance(value, str) or not value:
        problems.append(f"{where}.{key} must be a non-empty string, got {value!r}")
        return None
    return value


def _endpoint(table: dict, where: str, problems: list[str]) -> str | None:
    value = _text(table, where, "endpoint", problems)
    if value is None:
        return None
    match = _ENDPOINT.fullmatch(value)
    if match is None or not 1 <= int(match.group(1)) <= _MAX_PORT:
        problems.append(f"{where}.endpoint must be host:port (no scheme, no path, port 1-{_MAX_PORT}), got {value!r}")
        return None
    return value


def _load_run(data: dict, problems: list[str]) -> RunConfig | None:
    run = _table(data, "run", problems)
    if run is None:
        return None
    before = len(problems)
    _keys(run, "run", _RUN_INTS, problems)
    ints = {key: _int(run, "run", key, problems) for key in _RUN_INTS}
    window, timeout = ints["progress_window_s"], ints["readiness_timeout_s"]
    if window is not None and timeout is not None and timeout <= window:
        # otherwise the timeout always fires before the first re-XADD
        problems.append(
            f"run.readiness_timeout_s must be greater than run.progress_window_s ({timeout} <= {window})"
        )
    poll = ints["readiness_poll_s"]
    if window is not None and poll is not None and poll >= window:
        # otherwise a stall could only be seen after the window had already passed by a whole poll
        problems.append(f"run.readiness_poll_s must be less than run.progress_window_s ({poll} >= {window})")
    if len(problems) > before:
        return None
    return RunConfig(**ints)


def _load_minio(data: dict, problems: list[str]) -> MinioConfig | None:
    minio = _table(data, "minio", problems)
    if minio is None:
        return None
    before = len(problems)
    _keys(minio, "minio", ("endpoint", "secure", "ingestion_bucket"), problems)
    endpoint = _endpoint(minio, "minio", problems)
    secure = minio.get("secure")
    if "secure" in minio and not isinstance(secure, bool):
        problems.append(f"minio.secure must be true or false, got {secure!r}")
    bucket = _text(minio, "minio", "ingestion_bucket", problems)
    if len(problems) > before or endpoint is None or bucket is None or not isinstance(secure, bool):
        return None
    return MinioConfig(endpoint=endpoint, secure=secure, ingestion_bucket=bucket)


def _load_redis(data: dict, problems: list[str]) -> RedisConfig | None:
    redis = _table(data, "redis", problems)
    if redis is None:
        return None
    before = len(problems)
    _keys(redis, "redis", ("host", "port"), problems)
    host = _text(redis, "redis", "host", problems)
    port = _port(redis, "redis", problems)
    if len(problems) > before or host is None or port is None:
        return None
    return RedisConfig(host=host, port=port)


def _load_recipes(data: dict, problems: list[str]) -> tuple[RecipeConfig, ...] | None:
    if "recipes" not in data:
        problems.append("missing [[recipes]] (at least one recipe)")
        return None
    entries = data["recipes"]
    if not isinstance(entries, list) or not entries or not all(isinstance(e, dict) for e in entries):
        problems.append("recipes must be an array of tables ([[recipes]])")
        return None
    before = len(problems)
    recipes: list[RecipeConfig] = []
    seen: set[str] = set()
    # A shared stream sends one recipe's ingest events to the other's consumer; a shared endpoint
    # evaluates one recipe under two names (epic 3 #10, A5). Value -> label of the first recipe using it.
    stream_owner: dict[str, str] = {}
    endpoint_owner: dict[str, str] = {}
    for index, entry in enumerate(entries):
        where = f"recipes[{index}]"
        _keys(entry, where, ("name", "endpoint", "stream", "stream_max_len"), problems)
        name = _text(entry, where, "name", problems)
        if name is not None and _RECIPE_NAME.fullmatch(name) is None:
            problems.append(f"{where}.name must match {_RECIPE_NAME.pattern}, got {name!r}")
            name = None
        elif name is not None and name in seen:
            problems.append(f"duplicate recipe name {name!r} ({where})")
            name = None
        endpoint = _endpoint(entry, where, problems)
        stream = _text(entry, where, "stream", problems)
        max_len = _int(entry, where, "stream_max_len", problems)
        label = f"recipe {name!r}" if name is not None else where
        offender = f"{label} ({where})" if name is not None else where
        for key, value, owners in (("stream", stream, stream_owner), ("endpoint", endpoint, endpoint_owner)):
            if value is None:
                continue
            if value in owners:
                problems.append(f"{offender}.{key} {value!r} is already used by {owners[value]}")
            else:
                owners[value] = label
        if name is not None:
            seen.add(name)
        if None not in (name, endpoint, stream, max_len):
            recipes.append(RecipeConfig(name=name, endpoint=endpoint, stream=stream, stream_max_len=max_len))
    if len(problems) > before:
        return None
    return tuple(recipes)


# --- Service entrypoint tables (epic 3 #8, A12): every key required, no fallback values.


def _load_store(data: dict, base: Path, problems: list[str]) -> StoreConfig | None:
    store = _table(data, "store", problems)
    if store is None:
        return None
    before = len(problems)
    _keys(store, "store", ("path",), problems)
    path = _text(store, "store", "path", problems)
    if len(problems) > before or path is None:
        return None
    return StoreConfig(path=base / path)


def _load_api(data: dict, problems: list[str]) -> ApiConfig | None:
    api = _table(data, "api", problems)
    if api is None:
        return None
    before = len(problems)
    _keys(api, "api", ("host", "port", "shutdown_timeout_s"), problems)
    host = _text(api, "api", "host", problems)
    port = _port(api, "api", problems)
    timeout = _int(api, "api", "shutdown_timeout_s", problems)
    if len(problems) > before or host is None or port is None or timeout is None:
        return None
    return ApiConfig(host=host, port=port, shutdown_timeout_s=timeout)
