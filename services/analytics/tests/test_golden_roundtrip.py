"""The committed golden set and the real corpus, with no infra (spec G1, G2).

Runs with 0 items today; it must not skip then, because the chunker/matcher agreement over the
real corpus is checked whether or not any item exists yet (epic Decision 13)."""

import os
import subprocess
import sys
from pathlib import Path

from analytics import corpus, extractor, matcher, roundtrip
from analytics.config import default_config_path, load_config
from analytics.golden import load_golden
from analytics.paths import CorpusPaths

REPO = Path(__file__).resolve().parents[3]
EVALS = REPO / "evals"
ANALYTICS = REPO / "services" / "analytics"


def test_g1_committed_golden_loads_and_every_chunk_config_round_trips_on_the_real_corpus():
    config = load_config(default_config_path())
    chunk_configs = roundtrip.load_chunk_configs(config.lint.recipe_configs)
    assert chunk_configs, "no recipe config to check"

    golden = load_golden(EVALS / "golden.jsonl")
    paths = CorpusPaths(corpus=EVALS / "corpus", manifest=EVALS / "corpus-manifest.json")
    verified = corpus.verify_corpus(paths, extractor.reference_parser_version(), lambda *a: None)
    assert verified.problems == []

    by_hash = verified.manifest.by_hash()
    for chunk_config in chunk_configs:
        for document in verified.manifest.documents:
            text = verified.texts_by_path[document.path]
            tokens = matcher.normalize(text)
            chunks = roundtrip.split_document(text, document.path, chunk_config)
            # Every chunk of every document must be placeable: a PlacementError here is the chunker
            # and the matcher disagreeing, and slice 1b would score against wrong spans.
            placed = roundtrip.place_chunks(text, tokens, chunks, chunk_config.overlap)
            assert placed, document.path
            for item in golden.items:
                for evidence in item.evidence:
                    if by_hash[evidence.doc_hash].path != document.path:
                        continue
                    passage = matcher.prepare_passage(evidence.text)
                    occurrences = matcher.containment(passage, tokens).occurrences
                    assert occurrences, f"{item.id}: not contained in {document.path}"
                    problems = roundtrip.roundtrip_problems(
                        passage, occurrences, placed, chunk_config, config.matcher.tau,
                        config.lint.full_coverage_min_overlap,
                    )
                    assert problems == [], f"{item.id}: {problems}"


def test_g2_golden_lint_on_the_real_repo_exits_0_with_the_empty_set_warning():
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    for folder in (ANALYTICS, REPO):
        result = subprocess.run(
            [sys.executable, "-m", "analytics", "golden", "lint"],
            cwd=folder, capture_output=True, text=True, env=env,
        )
        assert result.returncode == 0, (folder, result.stderr)
        assert "warning: golden.jsonl has 0 items" in result.stderr
        assert "golden_version" in result.stdout
