import argparse
import subprocess
import sys
from importlib import metadata
from pathlib import Path

import pytest

from analytics import cli
from analytics.extractor import SetupError


def run_main(argv, capsys):
    """Return (exit code, stdout, stderr); argparse's own exits count as return codes."""
    try:
        code = cli.main(argv)
    except SystemExit as exit_:
        code = exit_.code
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_help_exits_0_and_lists_both_groups(capsys):
    code, out, _ = run_main(["--help"], capsys)

    assert code == 0
    assert "Corpus manifest" in out and "Golden set loading" in out


def test_version_prints_the_installed_version(capsys):
    code, out, _ = run_main(["--version"], capsys)

    assert code == 0
    assert out.strip() == f"analytics {metadata.version('analytics')}"


@pytest.mark.parametrize("group", ["corpus", "golden"])
def test_group_help_exits_0(group, capsys):
    code, _, _ = run_main([group, "--help"], capsys)

    assert code == 0


def test_no_arguments_exits_2_with_usage_on_stderr(capsys):
    code, out, err = run_main([], capsys)

    assert code == 2
    assert "usage:" in err
    assert out == ""


@pytest.mark.parametrize("group", ["corpus", "golden"])
def test_bare_group_exits_2_with_usage_on_stderr(group, capsys):
    code, _, err = run_main([group], capsys)

    assert code == 2
    assert f"usage: analytics {group}" in err


def test_unknown_command_exits_2(capsys):
    code, _, _ = run_main(["nope"], capsys)

    assert code == 2


def test_import_boundary_keeps_rag_out_of_the_cli():
    result = subprocess.run(
        [sys.executable, "-c", "import sys, analytics, analytics.cli, analytics.show; assert 'rag' not in sys.modules"],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr


def test_setup_error_from_a_command_exits_2_without_a_traceback(monkeypatch, capsys):
    def failing(args):
        raise SetupError("reference extractor not installed: run `uv sync --group golden`")

    def build_parser():
        parser = argparse.ArgumentParser(prog="analytics")
        sub = parser.add_subparsers(dest="command")
        sub.add_parser("boom").set_defaults(func=failing)
        return parser

    monkeypatch.setattr(cli, "build_parser", build_parser)

    code, _, err = run_main(["boom"], capsys)

    assert code == 2
    assert "uv sync --group golden" in err
    assert "Traceback" not in err


def test_console_script_runs():
    script = Path(sys.executable).parent / "analytics"

    result = subprocess.run([str(script), "--version"], capture_output=True, text=True)

    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("analytics ")


def test_python_dash_m_runs():
    result = subprocess.run([sys.executable, "-m", "analytics", "--version"], capture_output=True, text=True)

    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("analytics ")
