import subprocess
import sys
import textwrap

import pytest

from analytics.config import default_config_path, load_config
from analytics.errors import SetupError
from analytics.roundtrip import ChunkConfig, load_chunk_configs


def recipe(tmp_path, body: str, name: str = "recipe.toml"):
    path = tmp_path / name
    path.write_text(textwrap.dedent(body))
    return path


def test_r1_reads_chunk_size_and_overlap_from_rag_table(tmp_path):
    path = recipe(tmp_path, "[rag]\nchunk_size = 300\nchunk_overlap = 20\nother = 'x'\n")
    configs = load_chunk_configs([path])
    assert [(c.size, c.overlap) for c in configs] == [(300, 20)]
    assert configs[0].source.endswith("recipe.toml")


def test_r1_committed_list_gives_compose_1000_150():
    configs = load_chunk_configs(load_config(default_config_path()).lint.recipe_configs)
    assert configs == [ChunkConfig("deploy/config.compose.toml", 1000, 150)]


@pytest.mark.parametrize(
    "body, fragment",
    [
        ("[rag\nchunk_size = 3", "not valid TOML"),
        ("[other]\nx = 1\n", "missing [rag] table"),
        ("[rag]\nchunk_overlap = 0\n", "missing rag.chunk_size"),
        ("[rag]\nchunk_size = 100\n", "missing rag.chunk_overlap"),
        ("[rag]\nchunk_size = 'a'\nchunk_overlap = 0\n", "rag.chunk_size must be an integer"),
        ("[rag]\nchunk_size = true\nchunk_overlap = 0\n", "rag.chunk_size must be an integer"),
        ("[rag]\nchunk_size = 100\nchunk_overlap = 1.5\n", "rag.chunk_overlap must be an integer"),
        ("[rag]\nchunk_size = 100\nchunk_overlap = 100\n", "chunk_overlap must be less than"),
        ("[rag]\nchunk_size = 100\nchunk_overlap = -1\n", "chunk_overlap must be at least 0"),
        ("[rag]\nchunk_size = 0\nchunk_overlap = 0\n", "chunk_size must be at least 1"),
    ],
)
def test_r2_bad_recipe_config_raises_naming_the_file(tmp_path, body, fragment):
    path = recipe(tmp_path, body, name="bad-recipe.toml")
    with pytest.raises(SetupError, match="bad-recipe.toml") as error:
        load_chunk_configs([path])
    assert fragment in str(error.value)


def test_r2_missing_file_and_every_problem_at_once(tmp_path):
    with pytest.raises(SetupError, match="nope.toml.*cannot read"):
        load_chunk_configs([tmp_path / "nope.toml"])
    path = recipe(tmp_path, "[rag]\nchunk_size = 'a'\nchunk_overlap = -1\n")
    with pytest.raises(SetupError) as error:
        load_chunk_configs([path])
    assert "chunk_size" in str(error.value) and "chunk_overlap" in str(error.value)


def test_u1_matcher_and_roundtrip_do_not_load_rag():
    code = "import sys, analytics.matcher, analytics.roundtrip; assert 'rag' not in sys.modules, 'rag loaded'"
    result = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
