"""Where the eval corpus and its manifest live. Pure: no rag import, no file contents read."""

from dataclasses import dataclass
from pathlib import Path

from analytics.errors import SetupError

CORPUS_RELATIVE = Path("evals") / "corpus"
MANIFEST_NAME = "corpus-manifest.json"
GOLDEN_NAME = "golden.jsonl"
DRAFTS_NAME = "golden.drafts.jsonl"


@dataclass(frozen=True)
class CorpusPaths:
    corpus: Path
    manifest: Path


def find_eval_root(start: Path) -> Path | None:
    """The first of start and its ancestors that holds evals/corpus/, so commands work from the
    repo root, from services/analytics and from any folder in between."""
    for folder in (start, *start.parents):
        if (folder / CORPUS_RELATIVE).is_dir():
            return folder
    return None


def resolve_corpus_paths(corpus: Path | None, manifest: Path | None, cwd: Path) -> CorpusPaths:
    cwd = cwd.resolve()
    if corpus is None:
        root = find_eval_root(cwd)
        if root is None:
            raise SetupError("corpus not found, pass --corpus")
        corpus_dir = root / CORPUS_RELATIVE
    else:
        corpus_dir = (cwd / corpus).resolve()
        if not corpus_dir.is_dir():
            raise SetupError(f"corpus directory not found: {corpus_dir}")

    # The manifest sits next to the corpus directory, never in it.
    manifest_path = corpus_dir.parent / MANIFEST_NAME if manifest is None else (cwd / manifest).resolve()
    if manifest_path.is_relative_to(corpus_dir):
        raise SetupError(
            f"manifest must be outside the corpus directory; run_eval would ingest it: {manifest_path}"
        )
    if not manifest_path.parent.is_dir():
        raise SetupError(f"manifest directory not found: {manifest_path.parent}")
    return CorpusPaths(corpus=corpus_dir, manifest=manifest_path)
