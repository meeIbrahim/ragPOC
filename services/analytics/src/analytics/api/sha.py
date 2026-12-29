"""The analytics_sha recorded on every run (epic 3 #8, A11; Decision 11).

The compose image sets ANALYTICS_SHA from its GIT_SHA build argument (#9). On the host dev loop it
comes from git, with "-dirty" when the tree has changes. A missing git never stops the service.
"""

import logging
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path

logger = logging.getLogger(__name__)

ENV_VAR = "ANALYTICS_SHA"
UNKNOWN = "unknown"
GIT_TIMEOUT_S = 5

GitRunner = Callable[[list[str], Path], str]


def _run_git(args: list[str], cwd: Path) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=GIT_TIMEOUT_S,
        check=True,
    ).stdout


def resolve_analytics_sha(
    environ: Mapping[str, str], repo_dir: Path, run: GitRunner = _run_git
) -> str:
    from_env = environ.get(ENV_VAR)
    if from_env:
        return from_env
    try:
        sha = run(["rev-parse", "--short", "HEAD"], repo_dir).strip()
        if not sha:
            logger.warning(
                "analytics_sha: git rev-parse printed nothing in %s; recording %r",
                repo_dir,
                UNKNOWN,
            )
            return UNKNOWN
        dirty = run(["status", "--porcelain"], repo_dir).strip()
    except (OSError, subprocess.SubprocessError) as error:
        logger.warning(
            "analytics_sha: git failed in %s (%s); recording %r",
            repo_dir,
            error,
            UNKNOWN,
        )
        return UNKNOWN
    return f"{sha}-dirty" if dirty else sha
