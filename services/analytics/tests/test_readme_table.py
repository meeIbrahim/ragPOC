from analytics.readme_table import NOT_FOUND, ReadmeRow, parse_readme, read_readme

GOOD = """# Corpus

Intro text | with a pipe that is not a table.

| File | Title | Source URL | Licence |
|---|---|---|---|
| `a.md` | Title A | https://example.org/a | MIT |
|  b.txt  |  Title B, with comma  |  http://example.org/b  |  CC BY 4.0, © K  |

Notes after the table.
| not | part | of | it |
"""


def test_reads_rows_strips_backticks_and_trims_cells():
    rows, problems, listed = parse_readme(GOOD)

    assert problems == []
    assert rows == {
        "a.md": ReadmeRow(file="a.md", title="Title A", source_url="https://example.org/a", license="MIT", line=7),
        "b.txt": ReadmeRow(
            file="b.txt", title="Title B, with comma", source_url="http://example.org/b", license="CC BY 4.0, © K", line=8
        ),
    }


def test_missing_table_is_one_not_found_problem():  # E4
    rows, problems, listed = parse_readme("# Corpus\n\nNo table here.\n")

    assert rows == {}
    assert problems == [NOT_FOUND]
    assert "File | Title | Source URL | Licence" in NOT_FOUND


def test_a_table_with_the_old_header_does_not_count():  # E4
    old = "| File | Source | Licence |\n|---|---|---|\n| `a.md` | A, https://x | MIT |\n"

    assert parse_readme(old) == ({}, [NOT_FOUND], frozenset())


def test_every_row_problem_is_reported_together():  # E3
    text = """| File | Title | Source URL | Licence |
|---|---|---|---|
| `a.md` | A | https://x/a | MIT |
| `a.md` | A again | https://x/a2 | MIT |
| `b.md` |  | https://x/b | MIT |
| `c.md` | C | ftp://x/c | MIT |
| `d.md` | D | https://x/d |
"""
    rows, problems, listed = parse_readme(text)

    assert problems == [
        "README line 4: a.md is also in line 3",
        "README line 5 (b.md): empty Title",
        "README line 6 (c.md): Source URL must start with http:// or https://",
        "README line 7: expected 4 cells, found 3",
    ]
    assert list(rows) == ["a.md"]
    assert listed == {"a.md", "b.md", "c.md", "d.md"}  # invalid rows still count as listed


def test_read_readme_missing_file_is_not_found(tmp_path):  # E4
    assert read_readme(tmp_path / "README.md") == ({}, [NOT_FOUND], frozenset())


def test_read_readme_non_utf8_is_not_found(tmp_path):  # E4
    path = tmp_path / "README.md"
    path.write_bytes(b"\xff| File | Title | Source URL | Licence |\n")

    assert read_readme(path) == ({}, [NOT_FOUND], frozenset())
