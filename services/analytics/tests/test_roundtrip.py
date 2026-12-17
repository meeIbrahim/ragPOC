import subprocess
import sys
import textwrap

import pytest

from analytics.config import default_config_path, load_config
from analytics.errors import SetupError
from analytics.matcher import normalize
from analytics.roundtrip import ChunkConfig, PlacementError, load_chunk_configs, place_chunks, split_document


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


def real_split(text: str, name: str, size: int, overlap: int) -> list[str]:
    return split_document(text, name, ChunkConfig("test.toml", size, overlap))


def words(prefix: str, count: int) -> str:
    return " ".join(f"{prefix}{i}" for i in range(count))


def test_x1_real_split_output_is_placed_in_order_and_covers_every_token():
    markdown = "# Title\n\n" + "\n\n".join(f"## Part {n}\n\n{words(f'm{n}w', 40)}." for n in range(6))
    plain = "\n\n".join(words(f"p{n}w", 35) + "." for n in range(6))
    for name, text in (("doc.md", markdown), ("doc.txt", plain)):
        tokens = normalize(text)
        chunks = real_split(text, name, 200, 30)
        assert len(chunks) > 3
        placed = place_chunks(text, tokens, chunks)
        assert [c.index for c in placed] == list(range(len(chunks)))
        starts = [c.start for c in placed]
        assert starts == sorted(starts) and len(set(starts)) == len(starts)
        covered = set()
        for c in placed:
            assert tokens[c.start : c.end] == normalize(chunks[c.index])
            covered.update(range(c.start, c.end))
        assert covered == set(range(len(tokens)))


def test_x2_repeated_text_places_the_second_chunk_on_the_second_occurrence():
    paragraph = "the same paragraph repeats here with enough words to matter"
    text = paragraph + "\n\n" + paragraph
    placed = place_chunks(text, normalize(text), [paragraph, paragraph])
    n = len(normalize(paragraph))
    assert [(c.start, c.end) for c in placed] == [(0, n), (n, 2 * n)]


def test_x2_tokenless_chunk_is_skipped_and_keeps_its_index_gap():
    text = "alpha beta gamma delta\n\n!!!\n\nepsilon zeta eta theta"
    placed = place_chunks(text, normalize(text), ["alpha beta gamma delta", "!!!", "epsilon zeta eta theta"])
    assert [c.index for c in placed] == [0, 2]


CUT_TEXT = "the quick brown fox jumped over the lazy dog because the infor-\nmation about the fence was wrong today"


def test_x3_a_cut_edge_token_is_placed():
    chunks = ["the quick brown fox jumped over the lazy dog because the infor-", "mation about the fence was wrong today"]
    tokens = normalize(CUT_TEXT)
    assert "information" in tokens
    placed = place_chunks(CUT_TEXT, tokens, chunks)
    assert [(c.start, c.end) for c in placed] == [(0, 12), (11, 18)]


def test_x3_a_foreign_token_inside_a_chunk_raises_with_the_chunk_index():
    chunks = ["the quick brown fox jumped over the lazy dog because the infor-", "mation about the fence was wrong today"]
    tokens = normalize(CUT_TEXT)
    tokens[tokens.index("fence")] = "gate"
    with pytest.raises(PlacementError) as error:
        place_chunks(CUT_TEXT, tokens, chunks)
    assert error.value.index == 1
    assert "chunk 1" in str(error.value) and "do not match" in str(error.value)


def test_x3_a_cut_edge_must_be_a_prefix_or_suffix_of_the_document_token():
    chunks = ["the quick brown fox jumped over the lazy dog because the XYZ-", "mation about the fence was wrong today"]
    with pytest.raises(PlacementError):
        place_chunks(CUT_TEXT, normalize(CUT_TEXT), chunks)


def test_x3_a_chunk_that_is_not_in_the_text_raises():
    with pytest.raises(PlacementError, match="chunk 0.*not found in the text"):
        place_chunks("alpha beta gamma", normalize("alpha beta gamma"), ["delta epsilon zeta"])
