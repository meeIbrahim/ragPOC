from pathlib import Path

import pytest

from analytics.errors import SetupError
from analytics.paths import CorpusPaths, find_eval_root, resolve_corpus_paths


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "evals" / "corpus").mkdir(parents=True)
    (root / "services" / "analytics").mkdir(parents=True)
    return root.resolve()


# P1: defaults resolve the same files from the repo root and from a subfolder.
@pytest.mark.parametrize("start", [".", "services/analytics", "evals", "evals/corpus"])
def test_defaults_walk_up_to_the_first_ancestor_with_evals_corpus(repo, start):
    paths = resolve_corpus_paths(corpus=None, manifest=None, cwd=repo / start)

    assert paths == CorpusPaths(
        corpus=repo / "evals" / "corpus",
        manifest=repo / "evals" / "corpus-manifest.json",
    )


def test_find_eval_root_returns_none_without_an_evals_corpus_ancestor(tmp_path):
    assert find_eval_root(tmp_path) is None


# P2
def test_no_flags_and_no_ancestor_is_a_setup_error(tmp_path):
    with pytest.raises(SetupError, match="corpus not found, pass --corpus"):
        resolve_corpus_paths(corpus=None, manifest=None, cwd=tmp_path)


def test_flags_are_resolved_against_cwd(repo):
    (repo / "out").mkdir()

    paths = resolve_corpus_paths(corpus=Path("evals/corpus"), manifest=Path("out/m.json"), cwd=repo)

    assert paths == CorpusPaths(corpus=repo / "evals" / "corpus", manifest=repo / "out" / "m.json")


def test_corpus_flag_alone_puts_the_manifest_next_to_the_corpus_directory(repo, tmp_path):
    other = tmp_path / "elsewhere" / "docs"
    other.mkdir(parents=True)

    paths = resolve_corpus_paths(corpus=other, manifest=None, cwd=repo)

    assert paths == CorpusPaths(corpus=other.resolve(), manifest=other.resolve().parent / "corpus-manifest.json")


# P3
def test_corpus_flag_that_is_not_a_directory_is_a_setup_error(repo):
    with pytest.raises(SetupError, match="corpus directory not found"):
        resolve_corpus_paths(corpus=Path("nope"), manifest=None, cwd=repo)


@pytest.mark.parametrize("manifest", ["evals/corpus/m.json", "evals/corpus/../corpus/m.json"])
def test_manifest_inside_the_corpus_directory_is_a_setup_error(repo, manifest):
    with pytest.raises(SetupError, match="manifest must be outside the corpus directory"):
        resolve_corpus_paths(corpus=None, manifest=Path(manifest), cwd=repo)


def test_manifest_symlinked_into_the_corpus_directory_is_a_setup_error(repo):
    (repo / "link").symlink_to(repo / "evals" / "corpus")

    with pytest.raises(SetupError, match="manifest must be outside the corpus directory"):
        resolve_corpus_paths(corpus=None, manifest=Path("link/m.json"), cwd=repo)


# R10 (manifest parent)
def test_manifest_whose_parent_directory_is_missing_is_a_setup_error(repo):
    with pytest.raises(SetupError, match="manifest directory not found"):
        resolve_corpus_paths(corpus=None, manifest=Path("missing/m.json"), cwd=repo)


def test_golden_file_names():
    from analytics.paths import DRAFTS_NAME, GOLDEN_NAME

    assert (GOLDEN_NAME, DRAFTS_NAME) == ("golden.jsonl", "golden.drafts.jsonl")
