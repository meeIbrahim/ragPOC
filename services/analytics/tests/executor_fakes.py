"""Helpers for the executor tests (epic 3 #7, plan PD8).

A plain module, not a conftest: a sub-conftest would shadow the top-level `conftest` (#1 gotcha).
A stage script is a list of steps; each call takes the next one. A step is an outcome, an
exception instance (raised), or a callable taking the run (for side effects such as writing
records or editing the golden file) that returns either of those.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from conftest import service_config
from golden_helpers import item
from store.store_helpers import FakeClock, identity

from analytics.collect import Collected
from analytics.config import Config, LintConfig, MatcherConfig, RecipeConfig
from analytics.executor import EvalPaths, RunExecutor
from analytics.golden import GoldenSet, load_golden
from analytics.manifest import Document, corpus_hash, make_manifest, write_atomic
from analytics.readiness import Ready
from analytics.score import Scored
from analytics.store import Run, Store

ENDPOINT = "localhost:50051"  # recipe A's endpoint in conftest.service_config()


def run_step(script: list[Any], run: Run, what: str) -> Any:
    if not script:
        raise AssertionError(f"unexpected {what} call for run {run.id}")
    step = script.pop(0)
    if callable(step):
        step = step(run)
    if isinstance(step, BaseException):
        raise step
    return step


class FakeStages:
    """One object stands for every per-run RecipeStages the factory hands out."""

    def __init__(
        self, prepare: Iterable[Any] = (), collect: Iterable[Any] = ()
    ) -> None:
        self.prepare_script = list(prepare)
        self.collect_script = list(collect)
        self.calls: list[tuple[str, int]] = []
        self.closed = 0

    def prepare(self, run, documents, stop):
        self.calls.append(("prepare", run.id))
        self.stop = stop
        self.documents = list(documents)
        return run_step(self.prepare_script, run, "prepare")

    def collect(self, run, items, stop):
        self.calls.append(("collect", run.id))
        return run_step(self.collect_script, run, "collect")

    def close(self) -> None:
        self.closed += 1


class FakeFactory:
    def __init__(self, stages: FakeStages) -> None:
        self.stages = stages
        self.recipes: list[RecipeConfig] = []

    def __call__(self, recipe: RecipeConfig) -> FakeStages:
        self.recipes.append(recipe)
        return self.stages


class FakeScorer:
    def __init__(self, script: Iterable[Any] = ()) -> None:
        self.script = list(script)
        self.calls: list[int] = []

    def score(self, run, items):
        self.calls.append(run.id)
        return run_step(self.script, run, "score")


# --- files ---


def item_ids(n: int) -> list[str]:
    return [f"q-{i:03d}" for i in range(1, n + 1)]


def golden_lines(
    ids: Sequence[str], unanswerable: Sequence[str] = (), tag: str = ""
) -> str:
    lines = []
    for item_id in ids:
        if item_id in unanswerable:
            raw = item(
                id=item_id,
                question=f"question {item_id}{tag}?",
                type="unanswerable",
                evidence=[],
            )
        else:
            raw = item(id=item_id, question=f"question {item_id}{tag}?")
        lines.append(json.dumps(raw))
    return "\n".join(lines) + "\n"


def write_golden(
    path: Path, ids: Sequence[str], unanswerable: Sequence[str] = (), tag: str = ""
) -> GoldenSet:
    path.write_text(golden_lines(ids, unanswerable, tag), encoding="utf-8")
    return load_golden(path)


def manifest_documents(n: int, tag: str = "") -> list[Document]:
    return [
        Document(
            path=f"doc{i}{tag}.md",
            doc_hash=hashlib.sha256(f"doc{i}{tag}".encode()).hexdigest(),
            source_url=f"https://example.com/{i}",
            license="CC-BY-4.0",
            title=f"Doc {i}",
            text_sha256=hashlib.sha256(f"text{i}{tag}".encode()).hexdigest(),
        )
        for i in range(n)
    ]


def write_manifest(path: Path, documents: Sequence[Document]) -> str:
    manifest = make_manifest("pv-test", documents)
    write_atomic(path, manifest)
    return corpus_hash(manifest)


def make_config(
    recipes: tuple[RecipeConfig, ...] | None = None, **run_changes: int
) -> Config:
    values = service_config()
    if run_changes:
        values["run"] = replace(values["run"], **run_changes)
    if recipes is not None:
        values["recipes"] = recipes
    return Config(
        matcher=MatcherConfig(tau=0.8), lint=LintConfig(1, 2, 3, 4, ()), **values
    )


# --- records ---


def write_records(
    store: Store, run: Run, ids: Sequence[str], errors: Sequence[str] = ()
) -> None:
    """Records while the run is COLLECTING (upsert_record's fence)."""
    for question_id in ids:
        if question_id in errors:
            ok = store.upsert_record(
                run.id,
                question_id,
                error=f"recipe A error: INVALID_ARGUMENT: {question_id}",
                latency_ms=1.0,
            )
        else:
            ok = store.upsert_record(
                run.id, question_id, contexts_json="[]", latency_ms=1.0
            )
        assert ok, "records are only written while COLLECTING"


def collect_writing(
    store: Store, ids: Sequence[str], errors: Sequence[str] = ()
) -> Callable[[Run], Collected]:
    def step(run: Run) -> Collected:
        write_records(store, run, ids, errors)
        return Collected(total=len(ids), errored=len(errors))

    return step


SCORED = Scored(scored=1, errored=0, excluded=0)


# --- the environment ---


@dataclass
class Env:
    tmp_path: Path
    store: Store
    clock: FakeClock
    paths: EvalPaths
    golden: GoldenSet
    corpus_hash: str
    ids: list[str]
    stages: FakeStages = field(default_factory=FakeStages)
    scorer: FakeScorer = field(default_factory=FakeScorer)
    config: Config = field(default_factory=make_config)
    factory: FakeFactory | None = None

    def executor(self) -> RunExecutor:
        self.factory = FakeFactory(self.stages)
        return RunExecutor(
            self.store, self.config, self.paths, self.factory, scorer=self.scorer
        )

    def enqueue(self, recipe_name: str = "A", **overrides) -> Run:
        values = {
            "golden_version": self.golden.golden_version,
            "corpus_hash": self.corpus_hash,
            "endpoint": ENDPOINT,
        }
        values.update(overrides)
        return self.store.enqueue(identity(recipe_name, **values)).run

    def add_recipe(self, name: str, endpoint: str) -> None:
        recipe = RecipeConfig(
            name=name, endpoint=endpoint, stream=f"ingest.{name}", stream_max_len=1000
        )
        self.config = replace(self.config, recipes=(*self.config.recipes, recipe))

    def happy(self, errors: Sequence[str] = ()) -> None:
        """Script one full run: Ready, collect writing every record, Scored."""
        self.stages.prepare_script.append(Ready())
        self.stages.collect_script.append(collect_writing(self.store, self.ids, errors))
        self.scorer.script.append(SCORED)


def make_env(
    tmp_path: Path, n_items: int = 3, unanswerable: Sequence[str] = (), n_docs: int = 2
) -> Env:
    clock = FakeClock()
    store = Store(tmp_path / "analytics.db", now=clock)
    store.migrate()
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    paths = EvalPaths(
        golden=tmp_path / "golden.jsonl",
        manifest=tmp_path / "corpus-manifest.json",
        corpus=corpus,
    )
    ids = item_ids(n_items)
    golden = write_golden(paths.golden, ids, unanswerable)
    digest = write_manifest(paths.manifest, manifest_documents(n_docs))
    return Env(
        tmp_path=tmp_path,
        store=store,
        clock=clock,
        paths=paths,
        golden=golden,
        corpus_hash=digest,
        ids=ids,
    )
