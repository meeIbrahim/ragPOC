import pytest
from conftest import SERVICE_TOML, service_config

from analytics.config import (
    Config,
    LintConfig,
    MatcherConfig,
    MinioCredentials,
    RecipeConfig,
    StoreConfig,
    ApiConfig,
    default_config_path,
    load_config,
    load_minio_credentials,
)
from analytics.errors import SetupError


LINT = """
[lint]
min_passage_tokens = 15
max_passage_tokens = 80
leakage_ngram = 5
full_coverage_min_overlap = 50
recipe_configs = ["recipes/a.toml"]
"""


def write(tmp_path, body: str, service: str | None = SERVICE_TOML):
    """Writes body plus the service tables (pass service=None to leave them out)."""
    path = tmp_path / "analytics.toml"
    path.write_text(body + (service or ""))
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
        **{**service_config(), "store": StoreConfig(path=tmp_path / "data" / "analytics.db")},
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


# --- Service tables (epic 3 #2: [run], [minio], [redis], [[recipes]]) and credentials ---

MATCHER_LINT = "[matcher]\ntau = 0.8\n" + LINT

SERVICE_VALUES = {
    "run": {
        "k": "10",
        "max_attempts": "3",
        "progress_window_s": "300",
        "readiness_timeout_s": "420",
        "unreachable_streak": "3",
        "index_status_deadline_s": "5",
        "retrieve_deadline_s": "75",
        "io_deadline_s": "30",
        "readiness_poll_s": "5",
        "dispatch_poll_s": "5",
    },
    "minio": {"endpoint": '"localhost:9000"', "secure": "false", "ingestion_bucket": '"ingestion-bucket"'},
    "redis": {"host": '"localhost"', "port": "6379"},
    "store": {"path": '"data/analytics.db"'},
    "api": {"host": '"127.0.0.1"', "port": "8090", "shutdown_timeout_s": "10"},
}
RECIPE_A = {"name": '"A"', "endpoint": '"localhost:50051"', "stream": '"ingest.docs"', "stream_max_len": "324000"}


def service(recipes: list[dict] | None = None, drop: tuple[str, ...] = (), **changes: str | None) -> str:
    """The service tables with values replaced: service(run__k="0"); a value of None drops the key;
    drop=("redis",) leaves a whole table out; recipes=[] writes no [[recipes]]."""
    tables = {name: dict(values) for name, values in SERVICE_VALUES.items()}
    for dotted, value in changes.items():
        table, key = dotted.split("__")
        if value is None:
            tables[table].pop(key, None)
        else:
            tables[table][key] = value
    text = ""
    for name, values in tables.items():
        if name not in drop:
            text += f"\n[{name}]\n" + "".join(f"{k} = {v}\n" for k, v in values.items())
    for recipe in [RECIPE_A] if recipes is None else recipes:
        text += "\n[[recipes]]\n" + "".join(f"{k} = {v}\n" for k, v in recipe.items())
    return text


def recipe_with(**changes: str | None) -> dict:
    values = dict(RECIPE_A)
    values.update({k: v for k, v in changes.items() if v is not None})
    for key, value in changes.items():
        if value is None:
            del values[key]
    return values


def load_service(tmp_path, text: str) -> Config:
    return load_config(write(tmp_path, MATCHER_LINT, service=text))


def problems(tmp_path, text: str) -> str:
    with pytest.raises(SetupError, match="analytics.toml") as error:
        load_service(tmp_path, text)
    return str(error.value)


def test_svc_c1_all_tables_load_in_file_order(tmp_path):
    second = recipe_with(name='"recipe-b"', endpoint='"localhost:50052"', stream='"ingest.docs.recipe-b"')
    config = load_service(tmp_path, service(recipes=[RECIPE_A, second]))
    expected = service_config()
    assert config.run == expected["run"]
    assert config.minio == expected["minio"]
    assert config.redis == expected["redis"]
    assert [r.name for r in config.recipes] == ["A", "recipe-b"]
    assert config.recipes[1] == RecipeConfig(
        name="recipe-b", endpoint="localhost:50052", stream="ingest.docs.recipe-b", stream_max_len=324000
    )
    assert config.recipe("A") == expected["recipes"][0]
    assert config.recipe("Z") is None


def test_svc_c2_committed_config_carries_the_host_service_values():
    config = load_config(default_config_path())
    run = config.run
    assert (run.k, run.max_attempts, run.unreachable_streak) == (10, 3, 3)
    assert (run.progress_window_s, run.readiness_timeout_s) == (300, 480)  # Decision 1, recipe B (#10)
    assert (run.index_status_deadline_s, run.retrieve_deadline_s) == (5, 75)  # A4
    assert run.io_deadline_s == 30  # epic 3 #3, D2
    assert config.recipe("A") == RecipeConfig(
        name="A", endpoint="localhost:50051", stream="ingest.docs", stream_max_len=324000
    )
    assert config.minio.endpoint == "localhost:9000"


def test_svc_c3_every_missing_table_is_listed_at_once(tmp_path):
    message = problems(tmp_path, service(recipes=[], drop=("run", "minio", "redis")))
    for fragment in ("missing [run] table", "missing [minio] table", "missing [redis] table", "missing [[recipes]]"):
        assert fragment in message


@pytest.mark.parametrize(
    "text, fragment",
    [
        (service(run__extra="1"), "unknown key run.extra"),
        (service(minio__region='"x"'), "unknown key minio.region"),
        (service(redis__db="0"), "unknown key redis.db"),
        (service(recipes=[recipe_with(extra="1")]), "unknown key recipes[0].extra"),
        (service(run__k=None), "missing run.k"),
        (service(minio__ingestion_bucket=None), "missing minio.ingestion_bucket"),
        (service(recipes=[recipe_with(stream=None)]), "missing recipes[0].stream"),
    ],
)
def test_svc_c4_unknown_and_missing_keys_are_reported(tmp_path, text, fragment):
    assert fragment in problems(tmp_path, text)


@pytest.mark.parametrize(
    "text, fragment",
    [
        (service(run__k="true"), "run.k must be an integer"),
        (service(run__k='"10"'), "run.k must be an integer"),
        (service(run__retrieve_deadline_s="7.5"), "run.retrieve_deadline_s must be an integer"),
        (service(run__k="0"), "run.k must be at least 1"),
        (service(run__unreachable_streak="-1"), "run.unreachable_streak must be at least 1"),
        (service(redis__port="0"), "redis.port must be in 1-65535"),
        (service(redis__port="65536"), "redis.port must be in 1-65535"),
        (service(redis__port='"6379"'), "redis.port must be an integer"),
        (service(redis__host='""'), "redis.host must be a non-empty string"),
        (service(minio__secure='"no"'), "minio.secure must be true or false"),
        (service(minio__ingestion_bucket='""'), "minio.ingestion_bucket must be a non-empty string"),
        (service(recipes=[recipe_with(stream_max_len="0")]), "recipes[0].stream_max_len must be at least 1"),
        (service(recipes=[recipe_with(stream='""')]), "recipes[0].stream must be a non-empty string"),
    ],
)
def test_svc_c5_wrong_types_and_ranges_are_reported(tmp_path, text, fragment):
    assert fragment in problems(tmp_path, text)


@pytest.mark.parametrize(
    "text, fragment",
    [
        (service(recipes=[RECIPE_A, recipe_with(endpoint='"localhost:50052"')]), "duplicate recipe name 'A'"),
        (service(recipes=[]), "missing [[recipes]]"),
        (service(recipes=[recipe_with(name='"-a"')]), "recipes[0].name"),
        (service(recipes=[recipe_with(name='"a b"')]), "recipes[0].name"),
        (service(recipes=[recipe_with(name='"' + "a" * 65 + '"')]), "recipes[0].name"),
    ],
)
def test_svc_c6_recipe_names_are_unique_and_well_formed(tmp_path, text, fragment):
    assert fragment in problems(tmp_path, text)


RECIPE_B = recipe_with(name='"B"', endpoint='"localhost:50052"', stream='"ingest.docs.recipe-b"')


def test_recipe_b_c1_a_shared_stream_names_both_recipes_and_the_stream(tmp_path):
    # B's ingest events would go to A's consumer and B's readiness would time out (epic 3 #10, A5)
    shared = recipe_with(name='"B"', endpoint='"localhost:50052"')
    message = problems(tmp_path, service(recipes=[RECIPE_A, shared]))
    assert "recipe 'B' (recipes[1]).stream 'ingest.docs' is already used by recipe 'A'" in message


def test_recipe_b_c2_a_shared_endpoint_names_both_recipes_and_the_endpoint(tmp_path):
    # one recipe evaluated under two names (epic 3 #10, A5)
    shared = recipe_with(name='"B"', stream='"ingest.docs.recipe-b"')
    message = problems(tmp_path, service(recipes=[RECIPE_A, shared]))
    assert "recipe 'B' (recipes[1]).endpoint 'localhost:50051' is already used by recipe 'A'" in message


def test_recipe_b_c1_c2_every_later_duplicate_names_the_first_owner(tmp_path):
    third = recipe_with(name='"C"')
    message = problems(tmp_path, service(recipes=[RECIPE_A, RECIPE_B, third]))
    assert "recipe 'C' (recipes[2]).stream 'ingest.docs' is already used by recipe 'A'" in message
    assert "recipe 'C' (recipes[2]).endpoint 'localhost:50051' is already used by recipe 'A'" in message
    assert "recipes[1]" not in message


def test_recipe_b_c3_distinct_names_streams_and_endpoints_load_in_file_order(tmp_path):
    third = recipe_with(name='"C"', endpoint='"localhost:50053"', stream='"ingest.docs.recipe-c"')
    config = load_service(tmp_path, service(recipes=[RECIPE_A, RECIPE_B, third]))
    assert [(r.name, r.endpoint, r.stream) for r in config.recipes] == [
        ("A", "localhost:50051", "ingest.docs"),
        ("B", "localhost:50052", "ingest.docs.recipe-b"),
        ("C", "localhost:50053", "ingest.docs.recipe-c"),
    ]


def test_svc_c6_recipes_must_be_an_array_of_tables(tmp_path):
    # a top-level key must come before any table header
    with pytest.raises(SetupError) as error:
        load_config(write(tmp_path, 'recipes = "A"\n' + MATCHER_LINT, service=service(recipes=[])))
    assert "recipes must be an array of tables" in str(error.value)


@pytest.mark.parametrize("endpoint", ["localhost", "localhost:", "localhost:port", "http://rag-server:50051",
                                      "rag-server:50051/v1", ":50051", "rag-server:0", "rag-server:70000"])
def test_svc_c7_endpoints_must_be_host_port(tmp_path, endpoint):
    recipe_message = problems(tmp_path, service(recipes=[recipe_with(endpoint=f'"{endpoint}"')]))
    assert "recipes[0].endpoint must be host:port" in recipe_message
    minio_message = problems(tmp_path, service(minio__endpoint=f'"{endpoint}"'))
    assert "minio.endpoint must be host:port" in minio_message


@pytest.mark.parametrize("endpoint", ["rag_server_b:50052", "10.0.0.5:9000", "rag-server.local:50051"])
def test_svc_c7_compose_names_and_ips_are_valid_endpoints(tmp_path, endpoint):
    config = load_service(tmp_path, service(recipes=[recipe_with(endpoint=f'"{endpoint}"')]))
    assert config.recipes[0].endpoint == endpoint


@pytest.mark.parametrize("timeout", ["300", "120"])
def test_svc_c8_readiness_timeout_must_exceed_the_progress_window(tmp_path, timeout):
    message = problems(tmp_path, service(run__readiness_timeout_s=timeout))
    assert "run.readiness_timeout_s must be greater than run.progress_window_s" in message


@pytest.mark.parametrize(
    "text, key",
    [
        (service(minio__access_key='"s3cret-access"'), "minio.access_key"),
        (service(minio__secret_key='"s3cret-value"'), "minio.secret_key"),
        (service(redis__password='"s3cret-redis"'), "redis.password"),
    ],
)
def test_svc_c9_credentials_in_the_file_are_rejected_without_echoing_them(tmp_path, text, key):
    message = problems(tmp_path, text)
    assert f"{key}: credentials come from the environment" in message
    assert "ANALYTICS_MINIO_ACCESS_KEY" in message
    assert "s3cret" not in message


def test_svc_c3_service_problems_are_listed_with_matcher_problems(tmp_path):
    with pytest.raises(SetupError) as error:
        load_config(write(tmp_path, '[matcher]\ntau = "x"\n' + LINT, service=service(run__k="0", redis__port="0")))
    message = str(error.value)
    assert "matcher.tau" in message
    assert "run.k" in message
    assert "redis.port" in message


ACCESS = "ANALYTICS_MINIO_ACCESS_KEY"
SECRET = "ANALYTICS_MINIO_SECRET_KEY"


def test_svc_s1_credentials_come_from_the_environment():
    credentials = load_minio_credentials({ACCESS: "access-value", SECRET: "secret-value", "OTHER": "x"})
    assert credentials == MinioCredentials(access_key="access-value", secret_key="secret-value")


@pytest.mark.parametrize(
    "environ, missing",
    [
        ({}, [ACCESS, SECRET]),
        ({ACCESS: "access-value"}, [SECRET]),
        ({SECRET: "secret-value"}, [ACCESS]),
        ({ACCESS: "", SECRET: "secret-value"}, [ACCESS]),
    ],
)
def test_svc_s2_missing_variables_are_named_and_values_never_shown(environ, missing):
    with pytest.raises(SetupError) as error:
        load_minio_credentials(environ)
    message = str(error.value)
    for name in (ACCESS, SECRET):
        assert (name in message) == (name in missing)
    assert "access-value" not in message
    assert "secret-value" not in message


def test_svc_s3_repr_masks_the_secret():
    text = repr(MinioCredentials(access_key="access-value", secret_key="secret-value"))
    assert "secret-value" not in text
    assert "access-value" in text


def test_svc_s2_load_config_never_reads_the_environment(tmp_path, monkeypatch):
    monkeypatch.delenv(ACCESS, raising=False)
    monkeypatch.delenv(SECRET, raising=False)
    assert load_service(tmp_path, service()).recipe("A") is not None


# --- epic 3 #3: [run].io_deadline_s (D2) ---


def test_ingest_c1_io_deadline_problems_are_reported_with_the_others(tmp_path):
    for value, fragment in (
        (None, "missing run.io_deadline_s"),
        ("0", "run.io_deadline_s must be at least 1"),
        ("true", "run.io_deadline_s must be an integer"),
        ('"30"', "run.io_deadline_s must be an integer"),
    ):
        message = problems(tmp_path, service(run__io_deadline_s=value, redis__port="0"))
        assert fragment in message
        assert "redis.port must be in 1-65535" in message  # all problems at once


# --- epic 3 #4: [run].readiness_poll_s (A1) ---


def test_readiness_c1_poll_problems_are_reported_with_the_others(tmp_path):
    for value, fragment in (
        (None, "missing run.readiness_poll_s"),
        ("0", "run.readiness_poll_s must be at least 1"),
        ("true", "run.readiness_poll_s must be an integer"),
        ('"5"', "run.readiness_poll_s must be an integer"),
        ("300", "run.readiness_poll_s must be less than run.progress_window_s (300 >= 300)"),
        ("301", "run.readiness_poll_s must be less than run.progress_window_s (301 >= 300)"),
    ):
        message = problems(tmp_path, service(run__readiness_poll_s=value, redis__port="0"))
        assert fragment in message
        assert "redis.port must be in 1-65535" in message  # all problems at once


def test_readiness_c1_committed_config_polls_every_5_s():
    assert load_config(default_config_path()).run.readiness_poll_s == 5


# --- epic 3 #7: [run].dispatch_poll_s (A6) ---


def test_executor_a6_dispatch_poll_problems_are_reported_with_the_others(tmp_path):
    for value, fragment in (
        (None, "missing run.dispatch_poll_s"),
        ("0", "run.dispatch_poll_s must be at least 1"),
        ("true", "run.dispatch_poll_s must be an integer"),
        ('"5"', "run.dispatch_poll_s must be an integer"),
    ):
        message = problems(tmp_path, service(run__dispatch_poll_s=value, redis__port="0"))
        assert fragment in message
        assert "redis.port must be in 1-65535" in message  # all problems at once


def test_executor_a6_committed_config_polls_the_queue_every_5_s():
    assert load_config(default_config_path()).run.dispatch_poll_s == 5


# --- epic 3 #8: [store] and [api] (spec A12, plan PD12) ---


def test_api_f1_store_and_api_tables_load_with_the_path_resolved_against_the_toml_folder(tmp_path):
    config = load_service(tmp_path, service())
    assert config.store == StoreConfig(path=tmp_path / "data" / "analytics.db")
    assert config.api == ApiConfig(host="127.0.0.1", port=8090, shutdown_timeout_s=10)


def test_api_f1_committed_config_serves_on_8090_with_the_store_under_data():
    config = load_config(default_config_path())
    assert config.store.path == default_config_path().parent / "data" / "analytics.db"
    assert config.api == ApiConfig(host="127.0.0.1", port=8090, shutdown_timeout_s=10)


def test_api_f1_missing_tables_are_listed_with_the_others(tmp_path):
    message = problems(tmp_path, service(drop=("store", "api", "redis")))
    for fragment in ("missing [store] table", "missing [api] table", "missing [redis] table"):
        assert fragment in message


@pytest.mark.parametrize(
    "text, fragment",
    [
        (service(store__path=None), "missing store.path"),
        (service(store__extra="1"), "unknown key store.extra"),
        (service(store__path='""'), "store.path must be a non-empty string"),
        (service(store__path="3"), "store.path must be a non-empty string"),
        (service(api__host=None), "missing api.host"),
        (service(api__port=None), "missing api.port"),
        (service(api__shutdown_timeout_s=None), "missing api.shutdown_timeout_s"),
        (service(api__workers="2"), "unknown key api.workers"),
        (service(api__host='""'), "api.host must be a non-empty string"),
        (service(api__port="0"), "api.port must be in 1-65535"),
        (service(api__port="65536"), "api.port must be in 1-65535"),
        (service(api__port='"8090"'), "api.port must be an integer"),
        (service(api__shutdown_timeout_s="0"), "api.shutdown_timeout_s must be at least 1"),
        (service(api__shutdown_timeout_s="true"), "api.shutdown_timeout_s must be an integer"),
    ],
)
def test_api_f1_bad_store_and_api_values_are_reported(tmp_path, text, fragment):
    assert fragment in problems(tmp_path, text)


def test_api_f1_every_problem_is_listed_at_once(tmp_path):
    message = problems(tmp_path, service(api__port="0", store__path='""', redis__port="0"))
    for fragment in ("api.port must be in 1-65535", "store.path must be a non-empty string", "redis.port must be in 1-65535"):
        assert fragment in message
