"""The PREPARING stage of an eval run (epic 3 #4): get the eval corpus indexed in one recipe.

prepare() polls IndexStatus, sends every document that is not INDEXED through the ingest driver,
resends on a retryable failure or a stall, and returns one outcome. It never moves the run out of
PREPARING (spec D4): #7 applies PREPARING -> COLLECTING on Ready and PREPARING -> FAILED on
Failed. Its only writes are the store's PREPARING-guarded ones, so a run another writer moved on
makes the next write return False and the loop stops (Abandoned).

Everything that must survive a restart lives elsewhere: the timers on the run row (Decision 18),
the index state and the failed attempt numbers in the recipe (PRD S24). What prepare() keeps in
memory (the attempts it last sent, when it last sent a wave, the unreachable streak) is per call
and rebuilt from those sources on resume (spec D1).
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Protocol

from analytics.config import RunConfig
from analytics.ingest_driver import IngestDriver, IngestError
from analytics.manifest import Document
from analytics.recipe_client import (
    FAILED,
    INDEXED,
    NOT_INDEXED,
    DocumentState,
    RecipeCallError,
    RecipeClient,
    RecipeUnreachable,
)
from analytics.store import Run, RunStatus, Store
from analytics.store.models import utc_now

logger = logging.getLogger(__name__)

INDEX_STATUS_MAX = 100  # the proto caps IndexStatus hashes at 100
REASON_LIMIT = 500
NO_PROGRESS = "no progress"


@dataclass(frozen=True)
class Ready:
    """Every manifest document is INDEXED: the run may go to COLLECTING."""


@dataclass(frozen=True)
class Failed:
    reason: str  # ready to store as run.failure_reason

    def __str__(self) -> str:
        return self.reason


@dataclass(frozen=True)
class Stopped:
    """Shutdown was asked for; the run stays PREPARING and resume continues it."""


@dataclass(frozen=True)
class Abandoned:
    """The run left PREPARING under another writer; this loop must not touch it again."""


PrepareOutcome = Ready | Failed | Stopped | Abandoned


class StopSignal(Protocol):
    """threading.Event satisfies this."""

    def wait(self, timeout: float) -> bool: ...

    def is_set(self) -> bool: ...


# --- failure reasons (spec A7) ---


def clip_reason(text: str) -> str:
    return text[:REASON_LIMIT]


def non_retryable_reason(failed: Sequence[tuple[str, str]]) -> str:
    """failed holds (path, recipe reason) in manifest order."""
    reasons = ", ".join(sorted({reason for _, reason in failed}))
    paths = ", ".join(path for path, _ in failed)
    return clip_reason(f"corpus not indexed: {len(failed)} FAILED ({reasons}): {paths}")


def cap_reason(path: str, attempts: int, last: str) -> str:
    return clip_reason(f"corpus not indexed: retry cap reached for {path} (attempts {attempts}, last {last})")


def timeout_reason(timeout_s: int, indexed: int, total: int) -> str:
    # the configured timeout, not the elapsed time: a late poll must not report "after 8 min"
    return clip_reason(f"readiness timeout after {math.ceil(timeout_s / 60)} min ({indexed}/{total} indexed)")


def unreachable_reason(error: RecipeUnreachable, *, stage: str | None) -> str:
    """stage None: the recipe never answered this call; else the stage it went down in."""
    where = f" during {stage}" if stage else ""
    return clip_reason(f"recipe unreachable{where}: {error}")


def fingerprint_reason(old: str, new: str) -> str:
    return clip_reason(f"recipe config changed: fingerprint {old} -> {new}")


# --- the loop ---


class _Fail(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = clip_reason(reason)


class _Abandon(Exception):
    pass


@dataclass
class _CallState:
    """State of one prepare() call; nothing survives the call (spec D1)."""

    last_sent: dict[str, int] = field(default_factory=dict)
    last_wave_at: datetime | None = None  # last initial or stall send; restarts the window
    answered: bool = False  # the recipe has answered once in this call
    streak: int = 0  # consecutive unreachable polls
    first_send_marked: bool = False
    initial_checked: bool = False


class ReadinessLoop:
    def __init__(
        self,
        store: Store,
        client: RecipeClient,
        driver: IngestDriver,
        run_config: RunConfig,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._store = store
        self._client = client
        self._driver = driver
        self._config = run_config
        self._clock = clock

    def prepare(self, run: Run, documents: Sequence[Document], stop: StopSignal) -> PrepareOutcome:
        if run.status is not RunStatus.PREPARING:
            raise ValueError(f"run {run.id} is {run.status.value}, prepare needs PREPARING")
        if not documents:
            raise ValueError("no documents to prepare")
        hashes = [document.doc_hash for document in documents]
        if len(set(hashes)) != len(hashes):
            raise ValueError("duplicate doc_hash in the manifest documents")

        call = _CallState()
        try:
            while not stop.is_set():
                outcome = self._step(run.id, documents, call)
                if outcome is not None:
                    logger.info("run %d PREPARING outcome: %r", run.id, outcome)
                    return outcome
                if stop.wait(self._config.readiness_poll_s):
                    break
        except _Abandon:
            logger.info("run %d left PREPARING under another writer; abandoning", run.id)
            return Abandoned()
        except _Fail as failure:
            logger.info("run %d PREPARING failed: %s", run.id, failure.reason)
            return Failed(failure.reason)
        return Stopped()

    def _step(self, run_id: int, documents: Sequence[Document], call: _CallState) -> PrepareOutcome | None:
        """One poll and what it calls for (spec A6). None means: sleep and poll again."""
        current = self._current(run_id)
        answer = self._poll(documents, call)
        if answer is None:
            return None
        fingerprint, states = answer

        if current.fingerprint is None:
            self._write(self._store.record_fingerprint(run_id, fingerprint))
        elif current.fingerprint != fingerprint:
            raise _Fail(fingerprint_reason(current.fingerprint, fingerprint))

        total = len(documents)
        indexed = sum(state.status == INDEXED for state in states)
        self._write(self._store.set_progress(run_id, indexed, total))
        if indexed == total:
            return Ready()

        failed = [
            (document.path, state.reason)
            for document, state in zip(documents, states, strict=True)
            if state.status == FAILED and not state.retryable
        ]
        if failed:
            raise _Fail(non_retryable_reason(failed))

        now = self._clock()
        current = self._current(run_id)  # set_progress may have moved progress_changed_at
        started = _required(current.preparing_started_at, "preparing_started_at")
        if now - started >= timedelta(seconds=self._config.readiness_timeout_s):
            raise _Fail(timeout_reason(self._config.readiness_timeout_s, indexed, total))

        if not call.initial_checked:
            call.initial_checked = True
            if current.first_xadd_at is None:
                self._initial_send(run_id, documents, states, call, now)
                return None

        self._retry_failures(run_id, documents, states, call)
        self._resend_stalled(run_id, documents, states, call, current, now)
        return None

    def _initial_send(
        self,
        run_id: int,
        documents: Sequence[Document],
        states: Sequence[DocumentState],
        call: _CallState,
        now: datetime,
    ) -> None:
        for document, state in zip(documents, states, strict=True):
            if state.status == INDEXED:
                continue
            if state.status == FAILED:  # retryable: non-retryable ended the step earlier
                self._send(run_id, document, state.attempts + 1, state.reason, "initial", call)
            else:
                self._send(run_id, document, 0, NO_PROGRESS, "initial", call)
        call.last_wave_at = now

    def _retry_failures(
        self, run_id: int, documents: Sequence[Document], states: Sequence[DocumentState], call: _CallState
    ) -> None:
        for document, state in zip(documents, states, strict=True):
            if state.status != FAILED:
                continue
            sent = call.last_sent.get(document.doc_hash)
            if sent is not None and state.attempts < sent:
                continue  # a newer attempt is still in flight; this failure is stale (spec A5)
            self._send(run_id, document, state.attempts + 1, state.reason, "retry", call)

    def _resend_stalled(
        self,
        run_id: int,
        documents: Sequence[Document],
        states: Sequence[DocumentState],
        call: _CallState,
        current: Run,
        now: datetime,
    ) -> None:
        window_start = _required(current.progress_changed_at, "progress_changed_at")
        if call.last_wave_at is not None:
            window_start = max(window_start, call.last_wave_at)
        if now - window_start < timedelta(seconds=self._config.progress_window_s):
            return
        for document, state in zip(documents, states, strict=True):
            if state.status == NOT_INDEXED:
                # after a restart nothing is remembered: count the earlier send as attempt 0
                next_attempts = call.last_sent.get(document.doc_hash, 0) + 1
                self._send(run_id, document, next_attempts, NO_PROGRESS, "stall", call)
        call.last_wave_at = now

    def _send(
        self, run_id: int, document: Document, attempts: int, last: str, cause: str, call: _CallState
    ) -> None:
        if attempts > self._config.max_attempts:
            raise _Fail(cap_reason(document.path, attempts - 1, last))
        try:
            result = self._driver.publish(document, attempts)
        except IngestError as error:
            raise _Fail(str(error)) from error
        call.last_sent[document.doc_hash] = attempts
        logger.info(
            "run %d sent %s (%s) attempts %d, cause %s, entry %s",
            run_id, document.doc_hash, document.path, attempts, cause, result.entry_id,
        )
        if not call.first_send_marked:
            self._write(self._store.mark_first_xadd(run_id))
            call.first_send_marked = True

    def _poll(
        self, documents: Sequence[Document], call: _CallState
    ) -> tuple[str, tuple[DocumentState, ...]] | None:
        """IndexStatus over all documents in batches of 100. None for an unreachable poll that the
        streak still tolerates (spec D3)."""
        hashes = [document.doc_hash for document in documents]
        try:
            results = [
                self._client.index_status(hashes[start : start + INDEX_STATUS_MAX])
                for start in range(0, len(hashes), INDEX_STATUS_MAX)
            ]
        except RecipeUnreachable as error:
            if not call.answered:
                raise _Fail(unreachable_reason(error, stage=None)) from error
            call.streak += 1
            logger.warning("recipe %s unreachable (%d in a row): %s", self._client.name, call.streak, error)
            if call.streak >= self._config.unreachable_streak:
                raise _Fail(unreachable_reason(error, stage="PREPARING")) from error
            return None
        except RecipeCallError as error:
            raise _Fail(str(error)) from error

        call.answered = True
        call.streak = 0
        fingerprints = {result.fingerprint for result in results}
        if len(fingerprints) != 1:
            raise _Fail(f"recipe {self._client.name} sent a malformed response: fingerprint changed between batches")
        states = tuple(state for result in results for state in result.documents)
        logger.debug("IndexStatus: %d/%d INDEXED", sum(s.status == INDEXED for s in states), len(states))
        return fingerprints.pop(), states

    def _current(self, run_id: int) -> Run:
        run = self._store.get_run(run_id)
        if run is None or run.status is not RunStatus.PREPARING:
            raise _Abandon
        return run

    @staticmethod
    def _write(updated: bool) -> None:
        if not updated:
            raise _Abandon


def _required(value: datetime | None, column: str) -> datetime:
    # promote_oldest sets both timers, and the schema ties preparing_started_at to non-QUEUED
    if value is None:
        raise RuntimeError(f"PREPARING run has no {column}")
    return value
