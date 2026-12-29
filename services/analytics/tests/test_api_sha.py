"""epic 3 #8, A11 / plan PD10: analytics_sha resolution (spec X1). git is always faked."""

import logging
import subprocess
from pathlib import Path

import pytest

from analytics.api.sha import UNKNOWN, resolve_analytics_sha

REPO = Path("/repo/services/analytics/src/analytics")


class FakeGit:
    def __init__(
        self,
        sha: str = "6b2f313\n",
        status: str = "",
        error: BaseException | None = None,
    ) -> None:
        self.sha, self.status, self.error = sha, status, error
        self.calls: list[tuple[list[str], Path]] = []

    def __call__(self, args: list[str], cwd: Path) -> str:
        self.calls.append((args, cwd))
        if self.error is not None:
            raise self.error
        return self.sha if args[0] == "rev-parse" else self.status


def test_x1_env_wins_and_git_is_not_called():
    git = FakeGit()
    assert (
        resolve_analytics_sha({"ANALYTICS_SHA": "abc1234"}, REPO, run=git) == "abc1234"
    )
    assert git.calls == []


def test_x1_empty_env_falls_back_to_git():
    assert (
        resolve_analytics_sha({"ANALYTICS_SHA": ""}, REPO, run=FakeGit()) == "6b2f313"
    )


def test_x1_clean_tree_gives_the_short_sha():
    git = FakeGit()
    assert resolve_analytics_sha({}, REPO, run=git) == "6b2f313"
    assert git.calls == [
        (["rev-parse", "--short", "HEAD"], REPO),
        (["status", "--porcelain"], REPO),
    ]


def test_x1_dirty_tree_gets_the_suffix():
    assert (
        resolve_analytics_sha({}, REPO, run=FakeGit(status=" M x.py\n"))
        == "6b2f313-dirty"
    )


@pytest.mark.parametrize(
    "error",
    [
        FileNotFoundError("git"),
        subprocess.CalledProcessError(
            128, ["git"], stderr="fatal: not a git repository"
        ),
        subprocess.TimeoutExpired(["git"], 5),
    ],
)
def test_x1_git_failure_gives_unknown_and_a_warning(error, caplog):
    with caplog.at_level(logging.WARNING, logger="analytics.api.sha"):
        assert (
            resolve_analytics_sha({}, REPO, run=FakeGit(error=error))
            == UNKNOWN
            == "unknown"
        )
    assert any(
        "analytics_sha" in r.getMessage() and r.levelno == logging.WARNING
        for r in caplog.records
    )


def test_x1_empty_rev_parse_output_gives_unknown(caplog):
    with caplog.at_level(logging.WARNING, logger="analytics.api.sha"):
        assert resolve_analytics_sha({}, REPO, run=FakeGit(sha="\n")) == UNKNOWN
    assert caplog.records
