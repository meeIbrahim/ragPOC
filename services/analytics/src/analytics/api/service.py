"""The analytics API's logic, without HTTP (epic 3 #8, plan PD1).

Routes in app.py stay thin: they call EvalService and map its NotFound / Conflict /
StoredDataUnreadable to 404 / 409 / 500. The store is the only SQL; the executor (#7) owns every
status edge except QUEUED -> PREPARING, which the trigger also attempts (spec A1): one_active_run
lets at most one promotion win, and the executor resumes an active run before it promotes.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from analytics.api.errors import Conflict, NotFound, StoredDataUnreadable
from analytics.api.views import ProbeResult, question_entry, recipe_entry
from analytics.compare import Side, build_comparison
from analytics.config import Config
from analytics.errors import SetupError
from analytics.executor import EvalPaths, golden_invalid_reason, manifest_invalid_reason
from analytics.golden import GoldenItem, GoldenSet, load_golden
from analytics.manifest import Manifest, corpus_hash, load_manifest
from analytics.paths import DRAFTS_NAME
from analytics.recipe_client import RecipeError
from analytics.score import (
    RunMetrics,
    ScoreDataError,
    question_scores,
    rescore_complete_runs,
    scorer_version,
    summarize,
)
from analytics.store import CancelResult, Run, RunIdentity, RunStatus, Store

logger = logging.getLogger(__name__)


class ExecutorLike(Protocol):
    def start(self) -> None: ...

    def wake(self) -> None: ...

    def stop(self, timeout: float | None = None) -> bool: ...


class Prober(Protocol):
    def probe(self) -> str: ...

    def close(self) -> None: ...


MetricsStatus = Literal["current", "stale", "none"]
_WITH_METRICS = frozenset({RunStatus.COMPLETE, RunStatus.INCOMPLETE})


@dataclass(frozen=True)
class TriggerResult:
    run: Run
    created: bool
    queue_position: int | None


@dataclass(frozen=True)
class RunListItem:
    run: Run
    queue_position: int | None


@dataclass(frozen=True)
class RunDetail:
    run: Run
    queue_position: int | None
    scorer_version: str
    metrics_status: MetricsStatus
    metrics: RunMetrics | None


@dataclass(frozen=True)
class QuestionsView:
    run_id: int
    scorer_version: str
    metrics_status: MetricsStatus
    golden_available: bool
    questions: list[dict[str, Any]]


# Fields two runs must share to be compared (spec A5 step 4), in the order a refusal names them.
_PAIR_FIELDS = ("golden_version", "corpus_hash", "k")

# SQLite INTEGER is signed 64-bit: a larger Python int raises OverflowError before the query runs.
SQLITE_MAX_INT = 2**63 - 1


def _valid_run_id(run_id: int) -> bool:
    return 0 < run_id <= SQLITE_MAX_INT


class EvalService:
    def __init__(
        self,
        store: Store,
        config: Config,
        paths: EvalPaths,
        executor: ExecutorLike,
        analytics_sha: str,
    ) -> None:
        self._store = store
        self._config = config
        self._paths = paths
        self._executor = executor
        self._analytics_sha = analytics_sha

    # --- writes ---

    def trigger(self, recipe_name: str) -> TriggerResult:
        """Spec A1-A3 / plan PD7. Every check runs before any write (Decision 17)."""
        recipe = self._config.recipe(recipe_name)
        if recipe is None:
            raise NotFound(f"recipe not configured: {recipe_name}")
        golden = self._golden_for_trigger()
        manifest = self._manifest_for_trigger()
        enqueued = self._store.enqueue(
            RunIdentity(
                recipe_name=recipe.name,
                endpoint=recipe.endpoint,
                golden_version=golden.golden_version,
                corpus_hash=corpus_hash(manifest),
                analytics_sha=self._analytics_sha,
                k=self._config.run.k,
            )
        )
        run = enqueued.run
        if enqueued.created:
            # May promote an older queued run instead (FIFO); ours then stays QUEUED.
            self._store.promote_oldest()
            # None only if a cancel won in between; report what was enqueued.
            run = self._store.get_run(run.id) or run
            self._executor.wake()
        return TriggerResult(
            run=run,
            created=enqueued.created,
            queue_position=self.queue_positions().get(run.id),
        )

    def cancel(self, run_id: int) -> CancelResult:
        if not _valid_run_id(run_id):
            raise NotFound(f"run {run_id} not found")
        result = self._store.cancel(run_id)
        if result is CancelResult.NOT_FOUND:
            raise NotFound(f"run {run_id} not found")
        if result is CancelResult.NOT_QUEUED:
            run = self._store.get_run(run_id)
            assert run is not None  # only a QUEUED row is ever deleted
            raise Conflict(
                f"run {run_id} is {run.status.value}; only QUEUED runs can be cancelled"
            )
        return result

    # --- reads ---

    def queue_positions(self) -> dict[int, int]:
        """1-based FIFO positions of the QUEUED runs, computed at read time (A5, PD8)."""
        return {
            run.id: index
            for index, run in enumerate(self._store.queued_runs(), start=1)
        }

    def list_runs(self, recipe: str | None) -> list[RunListItem]:
        positions = self.queue_positions()
        return [
            RunListItem(run, positions.get(run.id))
            for run in self._store.list_runs(recipe)
        ]

    def run_detail(self, run_id: int) -> RunDetail:
        run = self._run(run_id)
        version = self._scorer_version()
        status = self._metrics_status(run, version)
        metrics = None
        if status == "current":
            try:
                metrics = summarize(
                    run,
                    self._store.scores(run.id, version),
                    self._store.records(run.id),
                )
            except ScoreDataError as error:
                raise _unreadable_scores(run.id, error) from error
        return RunDetail(
            run, self.queue_positions().get(run.id), version, status, metrics
        )

    def questions(self, run_id: int) -> QuestionsView:
        """Spec A9: one entry per stored record."""
        run = self._run(run_id)
        version = self._scorer_version()
        status = self._metrics_status(run, version)
        items = self._golden_items_for(run)
        rows = (
            {row.question_id: row for row in self._store.scores(run.id, version)}
            if status == "current"
            else {}
        )
        records = self._store.records(run.id)  # question_id order
        if items is not None:
            order = {item_id: index for index, item_id in enumerate(items)}
            records.sort(
                key=lambda record: (
                    order.get(record.question_id, len(order)),
                    record.question_id,
                )
            )
        entries = []
        for record in records:
            row = rows.get(record.question_id)
            try:
                scores = None if row is None else question_scores(run, row)
            except ScoreDataError as error:
                raise _unreadable_scores(run.id, error) from error
            item = None if items is None else items.get(record.question_id)
            entries.append(question_entry(run.id, record, item, scores))
        return QuestionsView(run.id, version, status, items is not None, entries)

    def recipes(self, probers: Mapping[str, Prober]) -> list[dict[str, Any]]:
        """Configured recipes in config order, probed concurrently (D4), then recipes that only
        exist in run history, by name (S20)."""
        latest = self._store.latest_complete_by_recipe()
        configured = self._config.recipes
        with ThreadPoolExecutor(
            max_workers=max(1, len(configured)), thread_name_prefix="probe"
        ) as pool:
            probes = list(
                pool.map(lambda recipe: _probe(probers[recipe.name]), configured)
            )
        entries = [
            recipe_entry(recipe.name, recipe.endpoint, probe, latest.get(recipe.name))
            for recipe, probe in zip(configured, probes, strict=True)
        ]
        names = {recipe.name for recipe in configured}
        entries.extend(
            recipe_entry(name, None, None, latest.get(name))
            for name in self._store.recipe_names_in_history()
            if name not in names
        )
        return entries

    def compare(self, a_id: int, b_id: int) -> dict[str, Any]:
        """Spec A5, plan PD6: the checks run in this order, `a` before `b` at each step."""
        runs = (self._run(a_id), self._run(b_id))
        for run in runs:
            if run.status is not RunStatus.COMPLETE:
                raise Conflict(
                    f"run {run.id} is {run.status.value}; only COMPLETE runs are compared"
                )
        run_a, run_b = runs
        differing = [
            f"{field} differs ({getattr(run_a, field)} vs {getattr(run_b, field)})"
            for field in _PAIR_FIELDS
            if getattr(run_a, field) != getattr(run_b, field)
        ]
        if differing:
            raise Conflict(f"runs are not comparable: {'; '.join(differing)}")
        version = self._scorer_version()
        for run in runs:
            # D2: no fallback to an older or shared version (Decision 8).
            if version not in self._store.scorer_versions(run.id):
                raise Conflict(
                    f"run {run.id} has no scores under the current scorer version {version}"
                )
        side_a, side_b = (
            Side(run, self._store.scores(run.id, version), self._store.records(run.id))
            for run in runs
        )
        try:
            return build_comparison(
                side_a,
                side_b,
                scorer_version=version,
                # Both runs share the golden version, so one lookup serves both (PD4).
                items=self._golden_items_for(run_a),
            )
        except ScoreDataError as error:
            raise StoredDataUnreadable(
                f"stored scores unreadable for runs {run_a.id}, {run_b.id}: {error}"
            ) from error

    # --- read helpers ---

    def _run(self, run_id: int) -> Run:
        run = self._store.get_run(run_id) if _valid_run_id(run_id) else None
        if run is None:
            raise NotFound(f"run {run_id} not found")
        return run

    def _scorer_version(self) -> str:
        return scorer_version(self._config.matcher.tau)

    def _metrics_status(self, run: Run, version: str) -> MetricsStatus:
        """Spec D3 / plan PD6. Only the current version is ever shown (Decision 8)."""
        if run.status not in _WITH_METRICS:
            return "none"
        versions = self._store.scorer_versions(run.id)
        if version in versions:
            return "current"
        return "stale" if versions else "none"

    def _golden_items_for(self, run: Run) -> dict[str, GoldenItem] | None:
        """The on-disk golden items in file order, or None when they are not the run's version."""
        try:
            golden = load_golden(self._paths.golden)
        except SetupError:
            return None
        if golden.golden_version != run.golden_version:
            return None
        return {item.id: item for item in golden.items}

    # --- trigger checks (A2) ---

    def _golden_for_trigger(self) -> GoldenSet:
        try:
            golden = load_golden(self._paths.golden)
        except SetupError as error:
            raise Conflict(golden_invalid_reason(error)) from error
        drafts = _draft_count(self._paths.golden.parent / DRAFTS_NAME)
        if drafts:
            raise Conflict(f"golden set invalid: drafts file holds {drafts} items")
        return golden

    def _manifest_for_trigger(self) -> Manifest:
        try:
            return load_manifest(self._paths.manifest)
        except SetupError as error:
            raise Conflict(manifest_invalid_reason(error)) from error


def _draft_count(path: Path) -> int:
    """Non-blank lines in the drafts file; an absent file holds none (the compose image has none)."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return 0
    return sum(1 for line in text.splitlines() if line.strip())


def _probe(prober: Prober) -> ProbeResult:
    try:
        return ProbeResult(reachable=True, fingerprint=prober.probe(), error=None)
    except RecipeError as error:
        return ProbeResult(reachable=False, fingerprint=None, error=str(error))


def _unreadable_scores(run_id: int, error: ScoreDataError) -> StoredDataUnreadable:
    return StoredDataUnreadable(f"stored scores unreadable for run {run_id}: {error}")


def rescore_on_start(store: Store, golden_path: Path, tau: float) -> None:
    """Decision 20 / plan PD4: before the API serves. A golden file that does not load matches no
    stored run's version anyway, so re-scoring is skipped instead of blocking the start."""
    try:
        golden = load_golden(golden_path)
    except SetupError as error:
        logger.warning("re-score skipped: %s", golden_invalid_reason(error))
        return
    report = rescore_complete_runs(store, golden, tau)
    logger.info(
        "re-score on start: %d re-scored, %d skipped, %d failed",
        len(report.rescored),
        len(report.skipped),
        len(report.failed),
    )
