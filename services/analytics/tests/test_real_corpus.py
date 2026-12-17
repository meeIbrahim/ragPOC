"""Integration with the committed eval corpus (no infra)."""

from pathlib import Path

from analytics import corpus
from analytics.readme_table import read_readme

REPO = Path(__file__).resolve().parents[3]
CORPUS = REPO / "evals" / "corpus"


def test_real_readme_table_names_exactly_the_corpus_files():  # C7
    rows, problems = read_readme(CORPUS / "README.md")

    assert problems == []
    assert sorted(rows) == [p.name for p in corpus.corpus_files(CORPUS)]
    assert len(rows) == 4
    assert all(row.source_url.startswith("https://") for row in rows.values())
