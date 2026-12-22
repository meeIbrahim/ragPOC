"""Standard-library I/O helpers shared by every spike script (plan PD5, PD7, PD8).

Never serialize a config object, `docker compose config` output or the process environment here:
they carry the local MinIO and Redis credentials.
"""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn

REPO_ROOT = Path(__file__).resolve().parents[3]
RESULTS_DIR = Path(__file__).resolve().parent / "results"
MANIFEST_PATH = REPO_ROOT / "evals" / "corpus-manifest.json"
CORPUS_DIR = REPO_ROOT / "evals" / "corpus"
GOLDEN_PATH = REPO_ROOT / "evals" / "golden.jsonl"

EXIT_OK = 0
EXIT_ERROR = 2


def fail(message: str) -> NoReturn:
    print(f"error: {message}", file=sys.stderr)
    sys.exit(EXIT_ERROR)


def _run(*cmd: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return subprocess.CompletedProcess(cmd, 127, "", f"{cmd[0]}: command not found")


def git_sha() -> str:
    sha = _run("git", "-C", str(REPO_ROOT), "rev-parse", "--short", "HEAD")
    if sha.returncode != 0:
        return "unknown"
    # The spike's own results files are untracked during a run; they must not mark the tree dirty.
    dirty = _run("git", "-C", str(REPO_ROOT), "status", "--porcelain", "--", ".",
                 f":!{RESULTS_DIR.relative_to(REPO_ROOT)}").stdout.strip()
    return sha.stdout.strip() + ("-dirty" if dirty else "")


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def results_path(name: str) -> Path:
    return RESULTS_DIR / name


def write_json_atomic(path: Path, data: Any, *, force: bool) -> None:
    """Write via a temp file and rename, so a crash never leaves a partial results file (E1)."""
    if path.exists() and not force:
        fail(f"{path} exists; pass --force to overwrite it")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(data, out, indent=2, ensure_ascii=False)
            out.write("\n")
        os.chmod(tmp, 0o644)  # mkstemp creates 0600
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        fail(f"{path} not found; run the earlier step first")


def manifest_documents() -> list[dict[str, str]]:
    """`{path, doc_hash, ...}` per corpus document, in manifest order."""
    return read_json(MANIFEST_PATH)["documents"]


def golden_questions() -> list[dict[str, str]]:
    """`{id, question, type}` per golden item, in file order; plain JSON so any env can read it."""
    items = []
    for line in GOLDEN_PATH.read_text(encoding="utf-8").splitlines():
        if line.strip():
            raw = json.loads(line)
            items.append({"id": raw["id"], "question": raw["question"], "type": raw["type"]})
    return items


def ollama_stop(model: str) -> str:
    """Unload the model so the next embedding call loads it cold. E7: not loaded counts as cold."""
    result = _run("ollama", "stop", model)
    if result.returncode == 0:
        return "stopped"
    if "not running" in (result.stderr + result.stdout).lower():
        return "not_loaded"
    fail(f"ollama stop {model} failed: {result.stderr.strip() or result.stdout.strip()}")


def _ollama_model_id(model: str) -> str | None:
    for line in _run("ollama", "list").stdout.splitlines()[1:]:
        cols = line.split()
        if len(cols) >= 2 and cols[0] == model:
            return cols[1]
    return None


def environment(*, fingerprint: str | None, model: str | None) -> dict[str, Any]:
    """Only these fields reach the results files (PD8)."""
    version = _run("ollama", "--version")
    return {
        "captured_at": utc_now(),
        "git_sha": git_sha(),
        "machine": f"{platform.system()} {platform.machine()}",
        "ollama_version": version.stdout.strip() if version.returncode == 0 else None,
        "embedding_model": model,
        "embedding_model_id": _ollama_model_id(model) if model else None,
        "fingerprint": fingerprint,
    }
