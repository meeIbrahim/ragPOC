"""epic 3 #8: `analytics serve` (spec S5, S6; A11-A13; plan PD11). uvicorn is never really started."""

import sqlite3

import pytest
from conftest import SERVICE_TOML

from analytics.api.serve import serve
from analytics.cli import main
from analytics.config import default_config_path
from analytics.store import Store

TOML = (
    """
[matcher]
tau = 0.8

[lint]
min_passage_tokens = 15
max_passage_tokens = 80
leakage_ngram = 5
full_coverage_min_overlap = 50
recipe_configs = ["recipes/a.toml"]
"""
    + SERVICE_TOML
)
CREDS = {
    "ANALYTICS_MINIO_ACCESS_KEY": "minio",
    "ANALYTICS_MINIO_SECRET_KEY": "minio-secret",
    "ANALYTICS_SHA": "abc1234",
}


class FakeUvicorn:
    def __init__(self) -> None:
        self.calls: list[tuple[object, dict]] = []

    def __call__(self, app, **kwargs) -> None:
        self.calls.append((app, kwargs))


@pytest.fixture
def setup(tmp_path):
    (tmp_path / "evals" / "corpus").mkdir(parents=True)
    config = tmp_path / "analytics.toml"
    config.write_text(TOML, encoding="utf-8")
    return tmp_path, config


def test_s6_serve_migrates_and_hands_one_worker_to_uvicorn(setup):
    root, config = setup
    uvicorn = FakeUvicorn()
    assert serve(config, environ=CREDS, cwd=root, uvicorn_run=uvicorn) == 0
    ((app, kwargs),) = uvicorn.calls
    assert kwargs == {
        "host": "127.0.0.1",
        "port": 8090,
        "workers": 1,
        "reload": False,
        "log_level": "info",
    }
    assert app.title == "RAG eval analytics"
    assert (
        root / "data" / "analytics.db"
    ).is_file()  # store.path resolved against the toml folder, migrated
    assert Store(root / "data" / "analytics.db").list_runs() == []


@pytest.mark.parametrize(
    "missing", ["ANALYTICS_MINIO_ACCESS_KEY", "ANALYTICS_MINIO_SECRET_KEY"]
)
def test_s5_missing_credentials_exit_2_before_uvicorn(setup, missing, capsys):
    root, config = setup
    uvicorn = FakeUvicorn()
    environ = {k: v for k, v in CREDS.items() if k != missing}
    assert serve(config, environ=environ, cwd=root, uvicorn_run=uvicorn) == 2
    assert uvicorn.calls == []
    err = capsys.readouterr().err
    assert missing in err and "minio-secret" not in err


def test_s5_config_error_exits_2_before_uvicorn(setup, capsys):
    root, config = setup
    config.write_text(TOML.replace("port = 8090", "port = 0"), encoding="utf-8")
    uvicorn = FakeUvicorn()
    assert serve(config, environ=CREDS, cwd=root, uvicorn_run=uvicorn) == 2
    assert uvicorn.calls == []
    assert "api.port must be in 1-65535" in capsys.readouterr().err


def test_s5_schema_too_new_exits_2_before_uvicorn(setup, capsys):
    root, config = setup
    db = root / "data" / "analytics.db"
    Store(db).migrate()
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO schema_version (version, applied_at) VALUES (99, 'x')")
    conn.commit()
    conn.close()
    uvicorn = FakeUvicorn()
    assert serve(config, environ=CREDS, cwd=root, uvicorn_run=uvicorn) == 2
    assert uvicorn.calls == []
    assert "99" in capsys.readouterr().err


def test_s5_no_eval_corpus_above_cwd_exits_2(setup, tmp_path_factory, capsys):
    _, config = setup
    elsewhere = tmp_path_factory.mktemp("elsewhere")
    uvicorn = FakeUvicorn()
    assert serve(config, environ=CREDS, cwd=elsewhere, uvicorn_run=uvicorn) == 2
    assert uvicorn.calls == []
    assert "corpus not found" in capsys.readouterr().err


def test_cli_serve_passes_the_config_path(setup, monkeypatch):
    root, config = setup
    seen = {}

    def fake_serve(path, **kwargs):
        seen["path"] = path
        return 0

    monkeypatch.setattr("analytics.api.serve.serve", fake_serve)
    assert main(["serve", "--config", str(config)]) == 0
    assert seen["path"] == config


def test_cli_serve_defaults_to_the_committed_config(monkeypatch):
    seen = {}
    monkeypatch.setattr(
        "analytics.api.serve.serve",
        lambda path, **kwargs: seen.setdefault("path", path) and 0,
    )
    main(["serve"])
    assert seen["path"] == default_config_path()


def test_s5_unusable_store_path_exits_2_before_uvicorn(setup, capsys):
    root, config = setup
    (root / "data").write_text(
        "a file where the store folder should be", encoding="utf-8"
    )
    uvicorn = FakeUvicorn()
    assert serve(config, environ=CREDS, cwd=root, uvicorn_run=uvicorn) == 2
    assert uvicorn.calls == []
    assert "analytics.db" in capsys.readouterr().err
