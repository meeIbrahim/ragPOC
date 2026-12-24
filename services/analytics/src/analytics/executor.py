"""The run executor (epic 3 #7): one worker thread that dispatches and drives eval runs.

Each pass resumes the active run, if there is one, or promotes the oldest QUEUED run, then drives
it stage by stage from its stored status: PREPARING (#4), COLLECTING (#5), SCORING (#6), publish.
The stages return outcomes and never change status (#4 D4, #5 A1, #6 A5); this module applies
every edge, each as Store.transition on the status it just read, so a stale writer loses (False)
instead of overwriting a newer state.

What makes a restart safe lives in the store and the recipe, not here: a run is driven from the
status on its row, so resume and a fresh promotion share one path (spec A2).

Failure policy (spec D3): an exception a stage raises fails the run with "analytics error: ..."
and the queue moves on. If even that write fails, run_once logs CRITICAL and returns False, so the
worker waits one dispatch_poll_s and the next pass resumes the run. run_once never raises.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn, Protocol

from analytics.collect import Collected, CollectOutcome, Collector
from analytics.config import Config, MinioCredentials, RecipeConfig
from analytics.errors import SetupError
from analytics.golden import GoldenItem, GoldenSet, load_golden
from analytics.ingest_driver import IngestDriver, build_minio_client, build_redis_client
from analytics.manifest import Document, Manifest, corpus_hash, load_manifest
from analytics.paths import GOLDEN_NAME, resolve_corpus_paths
from analytics.readiness import (
    Abandoned,
    Failed,
    PrepareOutcome,
    Ready,
    ReadinessLoop,
    StopSignal,
    Stopped,
    clip_reason,
)
from analytics.recipe_client import RecipeClient
from analytics.score import Scored, Scorer, ScoreOutcome
from analytics.store import Run, RunStatus, Store
from analytics.store.models import ACTIVE

logger = logging.getLogger(__name__)


# --- failure reasons (spec A9, plan PD6) ---


def _first_line(error: Exception) -> str:
    text = str(error).strip()
    return text.splitlines()[0] if text else type(error).__name__


def golden_changed_reason(enqueued: str, on_disk: str) -> str:
    return clip_reason(f"golden set changed since enqueue: {enqueued} -> {on_disk}")


def corpus_changed_reason(enqueued: str, on_disk: str) -> str:
    return clip_reason(f"corpus changed since enqueue: {enqueued} -> {on_disk}")


def golden_invalid_reason(error: Exception) -> str:
    return clip_reason(f"golden set invalid: {_first_line(error)}")


def manifest_invalid_reason(error: Exception) -> str:
    return clip_reason(f"corpus manifest invalid: {_first_line(error)}")


def recipe_missing_reason(name: str) -> str:
    return clip_reason(f"recipe not configured: {name}")


def analytics_error_reason(error: BaseException) -> str:
    return clip_reason(f"analytics error: {type(error).__name__}: {error}")


def incomplete_reason(errored: int, total: int) -> str:
    return clip_reason(f"{errored}/{total} queries errored")


# --- collaborators ---


@dataclass(frozen=True)
class EvalPaths:
    golden: Path
    manifest: Path
    corpus: Path

    @classmethod
    def discover(cls, cwd: Path) -> EvalPaths:
        corpus = resolve_corpus_paths(None, None, cwd)
        # corpus.corpus is <root>/evals/corpus, and the golden file sits next to it
        return cls(
            golden=corpus.corpus.parent / GOLDEN_NAME,
            manifest=corpus.manifest,
            corpus=corpus.corpus,
        )


class RecipeStages(Protocol):
    """The two stages that call a recipe, built per run for one configured recipe (plan PD2)."""

    def prepare(
        self, run: Run, documents: Sequence[Document], stop: StopSignal
    ) -> PrepareOutcome: ...

    def collect(
        self, run: Run, items: Sequence[GoldenItem], stop: StopSignal
    ) -> CollectOutcome: ...

    def close(self) -> None: ...


StageFactory = Callable[[RecipeConfig], RecipeStages]


class ScoreStage(Protocol):
    def score(self, run: Run, items: Sequence[GoldenItem]) -> ScoreOutcome: ...


class _RecipeRun:
    """The real RecipeStages for one run: one recipe client shared by readiness and collect."""

    def __init__(
        self, client: RecipeClient, readiness: ReadinessLoop, collector: Collector
    ) -> None:
        self._client = client
        self._readiness = readiness
        self._collector = collector

    def prepare(
        self, run: Run, documents: Sequence[Document], stop: StopSignal
    ) -> PrepareOutcome:
        return self._readiness.prepare(run, documents, stop)

    def collect(
        self, run: Run, items: Sequence[GoldenItem], stop: StopSignal
    ) -> CollectOutcome:
        return self._collector.collect(run, items, stop)

    def close(self) -> None:
        self._client.close()


class ProductionStages:
    """The StageFactory the service uses (plan PD2). MinIO and Redis clients are built once and
    shared by every run (creating them makes no request); each run gets its own recipe client.
    Tests pass bucket and Redis stand-ins instead of credentials."""

    def __init__(
        self,
        store: Store,
        config: Config,
        corpus_dir: Path,
        *,
        credentials: MinioCredentials | None = None,
        bucket_client: Any = None,
        redis_client: Any = None,
    ) -> None:
        if bucket_client is None:
            if credentials is None:
                raise ValueError(
                    "ProductionStages needs MinIO credentials or a bucket client"
                )
            bucket_client = build_minio_client(config.minio, credentials, config.run)
        self._store = store
        self._config = config
        self._corpus_dir = corpus_dir
        self._bucket = bucket_client
        self._redis = (
            redis_client
            if redis_client is not None
            else build_redis_client(config.redis, config.run)
        )

    def __call__(self, recipe: RecipeConfig) -> RecipeStages:
        client = RecipeClient(recipe, self._config.run)
        try:
            driver = IngestDriver(
                recipe, self._config.minio, self._bucket, self._redis, self._corpus_dir
            )
            return _RecipeRun(
                client,
                ReadinessLoop(self._store, client, driver, self._config.run),
                Collector(self._store, client, self._config.run),
            )
        except BaseException:
            client.close()  # its channel would otherwise outlive the failed run
            raise


class _OpenedStages:
    """The recipe stages of the run being driven: opened on first use, closed once at the end."""

    def __init__(self) -> None:
        self.stages: RecipeStages | None = None

    def close(self, run_id: int) -> None:
        if self.stages is None:
            return
        try:
            self.stages.close()
        except Exception:
            logger.warning(
                "run %d: closing the recipe stages failed", run_id, exc_info=True
            )


class _Done(Exception):
    """The run left this executor's hands; _drive stops without a further write."""


# --- the executor ---


class RunExecutor:
    def __init__(
        self,
        store: Store,
        config: Config,
        paths: EvalPaths,
        stages: StageFactory,
        *,
        scorer: ScoreStage | None = None,
    ) -> None:
        self._store = store
        self._config = config
        self._paths = paths
        self._stages = stages
        self._scorer = (
            scorer if scorer is not None else Scorer(store, config.matcher.tau)
        )
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    # --- lifecycle (spec A5) ---

    def start(self) -> None:
        with self._lock:
            if self._thread is not None:
                raise RuntimeError("executor already started")
            self._thread = threading.Thread(
                target=self._work, name="run-executor", daemon=True
            )
            self._thread.start()

    def wake(self) -> None:
        """A run was queued: look now instead of at the next poll. Safe from any thread."""
        self._wake.set()

    def stop(self, timeout: float | None = None) -> bool:
        """Ask the worker to stop and wait for it. The current run stays in its stage (stages return
        Stopped) and the next start resumes it. True when no worker thread is left running."""
        self._stop.set()
        self._wake.set()
        with self._lock:
            thread = self._thread
        if thread is None:
            return True
        thread.join(timeout)
        return not thread.is_alive()

    def _work(self) -> None:
        logger.info("run executor started")
        while not self._stop.is_set():
            if not self.run_once():
                # Cleared after the wait: a wake() during a pass makes this wait return at once,
                # and a run queued during the wait is seen by the next pass's promote.
                self._wake.wait(self._config.run.dispatch_poll_s)
                self._wake.clear()
        logger.info("run executor stopped")

    # --- one pass (plan PD3) ---

    def run_once(self) -> bool:
        """Drive one run, resumed or promoted. True when a run was driven; False when there was
        nothing to do, stop was asked for, or the store failed (logged CRITICAL)."""
        if self._stop.is_set():
            return False
        try:
            run = self._next_run()
            if run is None:
                return False
            self._drive(run)
            return True
        except Exception:
            logger.critical(
                "executor pass failed; retrying in %d s",
                self._config.run.dispatch_poll_s,
                exc_info=True,
            )
            return False

    def _next_run(self) -> Run | None:
        active = self._store.runs_in_status(*ACTIVE)
        if active:
            run = active[0]  # one_active_run: at most one
            logger.info("resuming run %d in %s", run.id, run.status.value)
            return run
        run = self._store.promote_oldest()
        if run is not None:
            logger.info("run %d QUEUED -> PREPARING", run.id)
        return run

    # --- driving a run (spec A2, plan PD4) ---

    def _drive(self, run: Run) -> None:
        opened = _OpenedStages()
        try:
            while not self._stop.is_set():
                current = self._store.get_run(run.id)
                if current is None or current.status not in ACTIVE:
                    return
                try:
                    self._step(current, opened)
                except _Done:
                    return
                except Exception as error:
                    logger.exception(
                        "run %d %s: unexpected error", current.id, current.status.value
                    )
                    self._fail_current(current.id, analytics_error_reason(error))
                    return
        finally:
            opened.close(run.id)

    def _step(self, run: Run, opened: _OpenedStages) -> None:
        """One stage of an active `run`. Returns when the run advanced to its next stage; raises
        _Done when it left this executor (terminal, stopped or moved by another writer)."""
        golden = self._checked_golden(run)
        match run.status:
            case RunStatus.PREPARING:
                manifest = self._checked_manifest(run)
                outcome = self._recipe_stages(run, opened).prepare(
                    run, manifest.documents, self._stop
                )
                if not isinstance(outcome, Ready):
                    self._end_on(run, outcome)
                self._move(run, RunStatus.COLLECTING)
            case RunStatus.COLLECTING:
                outcome = self._recipe_stages(run, opened).collect(
                    run, golden.items, self._stop
                )
                if not isinstance(outcome, Collected):
                    self._end_on(run, outcome)
                self._move(run, RunStatus.SCORING)
            case RunStatus.SCORING:
                outcome = self._scorer.score(run, golden.items)
                if not isinstance(outcome, Scored):
                    self._end_on(run, outcome)
                self._publish(run, golden.items)
                raise _Done
            case _:  # _drive passes only active runs
                raise AssertionError(f"run {run.id}: no stage for {run.status.value}")

    def _end_on(self, run: Run, outcome: object) -> NoReturn:
        """Apply a non-advancing outcome; always raises _Done."""
        if isinstance(outcome, Failed):
            self._fail(run, outcome.reason)
        elif isinstance(outcome, Stopped):
            logger.info(
                "run %d stopped in %s; resume continues it", run.id, run.status.value
            )
        elif isinstance(outcome, Abandoned):
            logger.info("run %d left %s under another writer", run.id, run.status.value)
        else:
            raise TypeError(f"unexpected {run.status.value} outcome: {outcome!r}")
        raise _Done

    # --- stage entry (spec D4, D5) ---

    def _checked_golden(self, run: Run) -> GoldenSet:
        try:
            golden = load_golden(self._paths.golden)
        except SetupError as error:
            self._fail(run, golden_invalid_reason(error))
            raise _Done from error
        if golden.golden_version != run.golden_version:
            self._fail(
                run, golden_changed_reason(run.golden_version, golden.golden_version)
            )
            raise _Done
        return golden

    def _checked_manifest(self, run: Run) -> Manifest:
        try:
            manifest = load_manifest(self._paths.manifest)
        except SetupError as error:
            self._fail(run, manifest_invalid_reason(error))
            raise _Done from error
        on_disk = corpus_hash(manifest)
        if on_disk != run.corpus_hash:
            self._fail(run, corpus_changed_reason(run.corpus_hash, on_disk))
            raise _Done
        return manifest

    def _recipe_stages(self, run: Run, opened: _OpenedStages) -> RecipeStages:
        if opened.stages is not None:
            return opened.stages
        recipe = self._config.recipe(run.recipe_name)
        if recipe is None:
            self._fail(run, recipe_missing_reason(run.recipe_name))
            raise _Done
        if recipe.endpoint != run.endpoint:
            logger.warning(
                "run %d: recipe %s endpoint is %s in the config, %s at enqueue; using the config",
                run.id,
                recipe.name,
                recipe.endpoint,
                run.endpoint,
            )
        opened.stages = self._stages(recipe)
        return opened.stages

    # --- writes ---

    def _move(self, run: Run, new: RunStatus) -> None:
        if not self._store.transition(run.id, run.status, new):
            logger.info("run %d left %s under another writer", run.id, run.status.value)
            raise _Done
        logger.info("run %d %s -> %s", run.id, run.status.value, new.value)

    def _publish(self, run: Run, items: Sequence[GoldenItem]) -> None:
        """COMPLETE when no golden item's record holds an error, else INCOMPLETE (spec A3). Counted
        from the store, so a run resumed in SCORING publishes the same way."""
        wanted = {item.id for item in items}
        errored = sum(
            1
            for record in self._store.records(run.id)
            if record.question_id in wanted and record.error
        )
        if errored == 0:
            self._move(run, RunStatus.COMPLETE)
            return
        reason = incomplete_reason(errored, len(items))
        if self._store.transition(
            run.id, run.status, RunStatus.INCOMPLETE, failure_reason=reason
        ):
            logger.info("run %d %s -> INCOMPLETE: %s", run.id, run.status.value, reason)
        else:
            logger.info("run %d left %s under another writer", run.id, run.status.value)

    def _fail(self, run: Run, reason: str) -> None:
        reason = clip_reason(reason)
        if self._store.transition(
            run.id, run.status, RunStatus.FAILED, failure_reason=reason
        ):
            logger.info("run %d %s -> FAILED: %s", run.id, run.status.value, reason)
        else:
            logger.info("run %d left %s under another writer", run.id, run.status.value)

    def _fail_current(self, run_id: int, reason: str) -> None:
        """Fail the run in whatever active status it has now (an exception may follow an edge)."""
        current = self._store.get_run(run_id)
        if current is not None and current.status in ACTIVE:
            self._fail(current, reason)
