"""The COLLECTING stage of an eval run (epic 3 #5): one Retrieve per golden question, one record each.

collect() checks the recipe's fingerprint, asks every question that lacks an error-free record,
then retries once the questions the recipe was unreachable for (spec D3). It never moves the run
out of COLLECTING (spec A1, as #4 D4): #7 applies COLLECTING -> SCORING on Collected and
COLLECTING -> FAILED on Failed. Its only writes are Store.upsert_record, which is COLLECTING-guarded,
so a run another writer moved on makes the next write return False and the stage stops (Abandoned).

Each record is one upsert, so a restart loses nothing: resume skips the error-free records and asks
the rest again. The unreachable streak (Decision 19) is per call and starts at 0 on resume.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from analytics.config import RunConfig
from analytics.golden import GoldenItem
from analytics.readiness import (
    Abandoned,
    Failed,
    StopSignal,
    Stopped,
    clip_reason,
    fingerprint_reason,
    unreachable_reason,
)
from analytics.recipe_client import (
    Hit,
    RecipeCallError,
    RecipeClient,
    RecipeError,
    RecipeUnreachable,
)
from analytics.store import Run, RunStatus, Store

logger = logging.getLogger(__name__)

STAGE = "COLLECTING"


@dataclass(frozen=True)
class Collected:
    """Every item has a record; errored counts the records that hold an error."""

    total: int
    errored: int


CollectOutcome = Collected | Failed | Stopped | Abandoned


class _Fail(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = clip_reason(reason)


class _Abandon(Exception):
    pass


class _Stop(Exception):
    pass


@dataclass
class _CallState:
    streak: int = 0  # consecutive RecipeUnreachable Retrieves (Decision 19)
    # main-pass questions the recipe was unreachable for: the retry-pass candidates (D3)
    unreachable_ids: list[str] = field(default_factory=list)
    retry_pass: bool = False  # set for the retry pass, which adds no further candidates


def contexts_json(hits: Sequence[Hit]) -> str:
    # Compact and deterministic: equal hits give equal bytes across runs (the 1b "identical
    # metrics" criterion). float repr round-trips the proto's float32 score exactly.
    return json.dumps(
        [
            {
                "rank": hit.rank,
                "text": hit.text,
                "doc_hash": hit.doc_hash,
                "score": hit.score,
            }
            for hit in hits
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )


class Collector:
    def __init__(
        self,
        store: Store,
        client: RecipeClient,
        run_config: RunConfig,
        timer: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._store = store
        self._client = client
        self._config = run_config
        self._timer = timer

    def collect(
        self, run: Run, items: Sequence[GoldenItem], stop: StopSignal
    ) -> CollectOutcome:
        if run.status is not RunStatus.COLLECTING:
            raise ValueError(
                f"run {run.id} is {run.status.value}, collect needs COLLECTING"
            )
        if run.fingerprint is None:
            raise ValueError(f"run {run.id} has no fingerprint; PREPARING records it")
        if not items:
            raise ValueError("no golden items to collect")
        ids = [item.id for item in items]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate id in the golden items")

        ordered = sorted(items, key=lambda item: item.id)
        try:
            self._check_fingerprint(run.fingerprint)
            skip = self._store.ok_question_ids(run.id)
            to_ask = [item for item in ordered if item.id not in skip]
            logger.info(
                "run %d COLLECTING: %d to ask, %d skipped",
                run.id,
                len(to_ask),
                len(ordered) - len(to_ask),
            )
            call = _CallState()
            for item in to_ask:
                self._ask(run, item, call, stop)
            call.retry_pass = True
            by_id = {item.id: item for item in ordered}
            for question_id in call.unreachable_ids:
                logger.info(
                    "run %d retrying %s after an unreachable recipe",
                    run.id,
                    question_id,
                )
                self._ask(run, by_id[question_id], call, stop)
        except _Stop:
            logger.info("run %d COLLECTING stopped; resume continues it", run.id)
            return Stopped()
        except _Abandon:
            logger.info(
                "run %d left COLLECTING under another writer; abandoning", run.id
            )
            return Abandoned()
        except _Fail as failure:
            logger.info("run %d COLLECTING failed: %s", run.id, failure.reason)
            return Failed(failure.reason)

        wanted = set(ids)
        errored = sum(
            1
            for record in self._store.records(run.id)
            if record.question_id in wanted and record.error
        )
        outcome = Collected(total=len(items), errored=errored)
        logger.info("run %d COLLECTING outcome: %r", run.id, outcome)
        return outcome

    def _check_fingerprint(self, recorded: str) -> None:
        try:
            fingerprint = self._client.probe()
        except RecipeUnreachable as error:
            raise _Fail(unreachable_reason(error, stage=STAGE)) from error
        except RecipeCallError as error:
            raise _Fail(str(error)) from error
        if fingerprint != recorded:
            raise _Fail(fingerprint_reason(recorded, fingerprint))

    def _ask(
        self, run: Run, item: GoldenItem, call: _CallState, stop: StopSignal
    ) -> None:
        """One Retrieve and one record. Raises _Stop, _Abandon or _Fail to end the stage."""
        if stop.is_set():
            raise _Stop
        error: RecipeError | None = None
        started = self._timer()
        try:
            hits = self._client.retrieve(item.question, run.k)
        except RecipeError as raised:
            error = raised
        latency_ms = (self._timer() - started) * 1000

        if error is None:
            written = self._store.upsert_record(
                run.id,
                item.id,
                contexts_json=contexts_json(hits),
                latency_ms=latency_ms,
            )
            logger.debug(
                "run %d %s: %d hits in %.1f ms", run.id, item.id, len(hits), latency_ms
            )
        else:
            written = self._store.upsert_record(
                run.id, item.id, error=clip_reason(str(error)), latency_ms=latency_ms
            )
            logger.debug(
                "run %d %s: %s in %.1f ms", run.id, item.id, error.code, latency_ms
            )
        if not written:
            raise _Abandon

        # The record is written before the streak is checked, so a FAILED run still shows which
        # questions failed and why (spec A3).
        if isinstance(error, RecipeUnreachable):
            call.streak += 1
            if not call.retry_pass:
                call.unreachable_ids.append(item.id)
            logger.warning(
                "recipe %s unreachable (%d in a row): %s",
                self._client.name,
                call.streak,
                error,
            )
            if call.streak >= self._config.unreachable_streak:
                raise _Fail(unreachable_reason(error, stage=STAGE))
        else:
            call.streak = 0
