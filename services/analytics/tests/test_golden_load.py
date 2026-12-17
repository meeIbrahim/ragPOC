import hashlib
import os
import subprocess
import sys

import pytest

from analytics.errors import SetupError
from analytics.golden import GoldenError, GoldenSet, golden_version, load_golden, parse_golden, read_golden_text

from golden_helpers import item, line, raw_line


def write(tmp_path, content: bytes | str, name: str = "golden.jsonl"):
    path = tmp_path / name
    path.write_bytes(content if isinstance(content, bytes) else content.encode())
    return path


# F1: unreadable inputs raise SetupError naming the file (edges 9, 10).
def test_missing_path_is_a_setup_error(tmp_path):
    with pytest.raises(SetupError, match="golden.jsonl"):
        read_golden_text(tmp_path / "golden.jsonl")


def test_directory_is_a_setup_error(tmp_path):
    (tmp_path / "golden.jsonl").mkdir()

    with pytest.raises(SetupError, match="golden.jsonl"):
        read_golden_text(tmp_path / "golden.jsonl")


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read anything")
def test_unreadable_file_is_a_setup_error(tmp_path):
    path = write(tmp_path, raw_line())
    path.chmod(0)

    try:
        with pytest.raises(SetupError, match="golden.jsonl"):
            read_golden_text(path)
    finally:
        path.chmod(0o644)


def test_invalid_utf8_is_a_setup_error(tmp_path):
    path = write(tmp_path, b'{"id": "\xff"}\n')

    with pytest.raises(SetupError, match="golden.jsonl.*UTF-8"):
        read_golden_text(path)


def test_leading_bom_is_a_setup_error(tmp_path):
    path = write(tmp_path, b"\xef\xbb\xbf" + raw_line().encode())

    with pytest.raises(SetupError, match="golden.jsonl.*BOM"):
        read_golden_text(path)


def test_read_golden_text_returns_the_text(tmp_path):
    assert read_golden_text(write(tmp_path, "é\n")) == "é\n"


def test_load_golden_missing_file_is_a_setup_error(tmp_path):
    with pytest.raises(SetupError):
        load_golden(tmp_path / "nope.jsonl")


# F2: a clean file loads with the version of its items.
def test_clean_file_loads_all_items_and_the_matching_version(tmp_path):
    text = "\n".join([raw_line(id="a-1"), raw_line(id="b-1", type="unanswerable", evidence=[])])
    result = load_golden(write(tmp_path, text))

    assert isinstance(result, GoldenSet)
    assert [i.id for i in result.items] == ["a-1", "b-1"]
    assert result.golden_version == golden_version(parse_golden(text).items)


# F3: any problem raises GoldenError with all of them, one line each with the file name.
def test_problems_raise_golden_error_with_every_problem(tmp_path):
    path = write(tmp_path, "\n".join([raw_line(id="a-1", type="x"), raw_line(id="b-1"), "{", raw_line(id="c-1", tags="t")]))

    with pytest.raises(GoldenError) as caught:
        load_golden(path)

    error = caught.value
    assert isinstance(error, SetupError)
    assert [p.line for p in error.problems] == [1, 3, 4]
    assert str(error).splitlines() == [f"{path.name}:{p}" for p in error.problems]


# F4: the loader never allows draft.
def test_load_golden_rejects_draft_provenance(tmp_path):
    with pytest.raises(GoldenError, match="draft"):
        load_golden(write(tmp_path, raw_line(provenance="draft")))


# F5: empty and blank-only files are valid and empty.
@pytest.mark.parametrize("content", ["", "\n\n  \n", "\r\n"])
def test_empty_or_blank_file_loads_as_zero_items(tmp_path, content):
    result = load_golden(write(tmp_path, content))

    assert result.items == ()
    assert result.golden_version == hashlib.sha256(b"[]").hexdigest()


# U1: the module stays importable without rag and the matcher.
def test_import_leaves_rag_and_matcher_out_of_sys_modules():
    code = "import analytics.golden, sys; assert 'rag' not in sys.modules and 'analytics.matcher' not in sys.modules"

    subprocess.run([sys.executable, "-c", code], check=True)
