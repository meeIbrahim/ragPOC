"""Readiness loop, the PREPARING stage (epic 3 #4). Test IDs are the spec's (approved 2026-12-24).

A real Store on a temp file, a scripted FakeRecipeClient, a FakeDriver that records (hash,
attempts), and FakeStop advancing the one FakeClock that the store and the loop share (PD2).
Default timings come from the shipped config: poll 5 s, window 300 s, timeout 420 s, cap 3,
unreachable streak 3.
"""

from __future__ import annotations

import dataclasses
import logging
import threading
from datetime import timedelta

import pytest
from conftest import service_config
from readiness_fakes import FINGERPRINT, FakeDriver, FakeRecipeClient, FakeStop, docs, status
from store.store_helpers import START, FakeClock, identity

from analytics.readiness import (
    REASON_LIMIT,
    Abandoned,
    Failed,
    ReadinessLoop,
    Ready,
    Stopped,
    cap_reason,
    clip_reason,
    fingerprint_reason,
    non_retryable_reason,
    timeout_reason,
    unreachable_reason,
)
from analytics.recipe_client import RecipeCallError, RecipeProtocolError, RecipeUnreachable
from analytics.store import RunStatus, Store

RUN = service_config()["run"]


def down() -> RecipeUnreachable:
    return RecipeUnreachable("A", "UNAVAILABLE", "connection refused")


class Env:
    def __init__(self, tmp_path, documents=4, run_config=RUN) -> None:
        self.clock = FakeClock()
        self.store = Store(tmp_path / "analytics.db", now=self.clock)
        self.store.migrate()
        self.store.enqueue(identity())
        self.run = self.store.promote_oldest()
        assert self.run is not None
        self.docs = docs(documents)
        self.driver = FakeDriver(clock=self.clock)
        self.run_config = run_config

    def at(self, seconds: float):
        return START + timedelta(seconds=seconds)

    def prepare(self, *script, stop=None, run=None):
        self.client = FakeRecipeClient(list(script))
        loop = ReadinessLoop(self.store, self.client, self.driver, self.run_config, clock=self.clock)
        self.stop = stop if stop is not None else FakeStop(self.clock)
        return loop.prepare(run or self.current(), self.docs, self.stop)

    def current(self):
        return self.store.get_run(self.run.id)

    def status(self, *specs, **kwargs):
        return status(self.docs, *specs, **kwargs)

    def sent_attempts(self):
        return [attempts for _, attempts in self.driver.sent]


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def index_one_per_poll(env, start_after=1):
    """Poll n answers the first n - start_after documents INDEXED, the rest NOT_INDEXED."""
    total = len(env.docs)
    return [
        env.status(*(["INDEXED"] * done + ["NOT_INDEXED"] * (total - done)))
        for done in [0] * start_after + list(range(1, total + 1))
    ]


# --- reason builders (task 2) ---


def test_f1_non_retryable_reason_names_count_reason_and_path():
    assert non_retryable_reason([("d1.md", "CORRUPT_FILE")]) == "corpus not indexed: 1 FAILED (CORRUPT_FILE): d1.md"


def test_f2_non_retryable_reasons_are_distinct_and_sorted():
    reason = non_retryable_reason([("b.md", "EMPTY_TEXT"), ("a.pdf", "CORRUPT_FILE"), ("c.md", "EMPTY_TEXT")])
    assert reason == "corpus not indexed: 3 FAILED (CORRUPT_FILE, EMPTY_TEXT): b.md, a.pdf, c.md"


def test_reason_formats_for_cap_timeout_unreachable_and_fingerprint():
    assert cap_reason("d0.md", 3, "TIMEOUT") == "corpus not indexed: retry cap reached for d0.md (attempts 3, last TIMEOUT)"
    assert timeout_reason(420, 3, 4) == "readiness timeout after 7 min (3/4 indexed)"
    assert timeout_reason(421, 0, 4) == "readiness timeout after 8 min (0/4 indexed)"  # whole minutes, rounded up
    assert unreachable_reason(down(), stage=None) == (
        "recipe unreachable: recipe A unreachable: UNAVAILABLE: connection refused"
    )
    assert unreachable_reason(down(), stage="PREPARING").startswith("recipe unreachable during PREPARING: ")
    assert fingerprint_reason("old", "new") == "recipe config changed: fingerprint old -> new"


def test_g5_unreachable_reason_names_any_stage_and_clip_reason_clips():
    assert unreachable_reason(down(), stage="COLLECTING").startswith("recipe unreachable during COLLECTING: ")
    assert clip_reason("x" * 2000) == "x" * REASON_LIMIT


def test_f8_every_reason_is_clipped_to_the_limit():
    long = "x" * 2000
    reasons = [
        non_retryable_reason([(long, "CORRUPT_FILE")]),
        cap_reason(long, 3, long),
        unreachable_reason(RecipeUnreachable("A", "UNAVAILABLE", long), stage="PREPARING"),
        fingerprint_reason(long, long),
    ]
    assert REASON_LIMIT == 500
    assert all(len(reason) == REASON_LIMIT for reason in reasons)


def test_f8_a_long_error_is_clipped_in_the_outcome(env):
    outcome = env.prepare(env.status("NOT_INDEXED"), RecipeCallError("A", "INTERNAL", "x" * 2000))
    assert isinstance(outcome, Failed)
    assert len(outcome.reason) == REASON_LIMIT


# --- happy path (task 3) ---


def test_h1_fresh_run_sends_all_then_becomes_ready(env, caplog):
    caplog.set_level(logging.INFO, logger="analytics.readiness")
    outcome = env.prepare(*index_one_per_poll(env))
    assert outcome == Ready()
    assert env.driver.sent == [(d.doc_hash, 0) for d in env.docs]  # manifest order, attempts 0
    run = env.current()
    assert run.status is RunStatus.PREPARING  # D4: the transition belongs to #7
    assert run.fingerprint == FINGERPRINT
    assert (run.progress_indexed, run.progress_total) == (4, 4)
    assert run.first_xadd_at == env.at(0)
    assert run.progress_changed_at == env.at(20)  # rose on polls at 5, 10, 15, 20 s
    assert any(env.docs[0].doc_hash in m and "attempts 0" in m and "initial" in m for m in caplog.messages)


def test_h2_everything_indexed_sends_nothing(env):
    assert env.prepare(env.status("INDEXED")) == Ready()
    assert env.driver.sent == []
    assert len(env.client.calls) == 1
    run = env.current()
    assert run.first_xadd_at is None  # Decision 13: "already indexed"
    assert (run.progress_indexed, run.progress_total) == (4, 4)


def test_h3_only_documents_not_indexed_are_sent(env):
    outcome = env.prepare(env.status("INDEXED", "NOT_INDEXED", "INDEXED", "NOT_INDEXED"), env.status("INDEXED"))
    assert outcome == Ready()
    assert env.driver.sent == [(env.docs[1].doc_hash, 0), (env.docs[3].doc_hash, 0)]


def test_h4_prepare_again_after_ready_is_ready_without_sending(env):
    assert env.prepare(*index_one_per_poll(env)) == Ready()
    env.driver = FakeDriver(clock=env.clock)
    assert env.prepare(env.status("INDEXED")) == Ready()
    assert env.driver.sent == []


# --- retries and cap (task 5) ---


def test_r1_retryable_failure_is_resent_at_once_with_the_next_attempt(env):
    retry = ("FAILED", 0, "DEPENDENCY_UNAVAILABLE", True)
    outcome = env.prepare(env.status("NOT_INDEXED"), env.status(retry, "INDEXED", "INDEXED", "INDEXED"), env.status("INDEXED"))
    assert outcome == Ready()
    assert env.driver.sent[4:] == [(env.docs[0].doc_hash, 1)]


def test_r2_retryable_failure_at_the_cap_fails_without_sending(env):
    outcome = env.prepare(env.status(("FAILED", 3, "TIMEOUT", True), "INDEXED", "INDEXED", "INDEXED"))
    assert outcome == Failed("corpus not indexed: retry cap reached for d0.md (attempts 3, last TIMEOUT)")
    assert env.driver.sent == []


def test_r3_three_retries_after_the_first_send_then_the_cap(env):
    def failed(n):
        return env.status(("FAILED", n, "TIMEOUT", True), "INDEXED", "INDEXED", "INDEXED")

    outcome = env.prepare(
        env.status("NOT_INDEXED", "INDEXED", "INDEXED", "INDEXED"), failed(0), failed(1), failed(2), failed(3)
    )
    assert env.sent_attempts() == [0, 1, 2, 3]  # 4 sends in total (D2)
    assert outcome == Failed("corpus not indexed: retry cap reached for d0.md (attempts 3, last TIMEOUT)")


def test_r4_stall_resends_every_not_indexed_document_once_per_window(env):
    outcome = env.prepare(env.status("INDEXED", "NOT_INDEXED", "NOT_INDEXED", "NOT_INDEXED"))
    assert isinstance(outcome, Failed)  # the timeout ends it at 420 s
    stall = env.driver.sent[3:]
    assert stall == [(d.doc_hash, 1) for d in env.docs[1:]]  # one resend at 300 s, none in the next window


def test_r5_stall_resends_count_toward_the_cap(tmp_path):
    long_timeout = dataclasses.replace(RUN, progress_window_s=10, readiness_timeout_s=1000)
    env = Env(tmp_path, documents=1, run_config=long_timeout)
    outcome = env.prepare(env.status("NOT_INDEXED"))
    assert env.sent_attempts() == [0, 1, 2, 3]
    assert outcome == Failed("corpus not indexed: retry cap reached for d0.md (attempts 3, last no progress)")
    assert env.clock() == env.at(40)


def test_r6_a_failure_older_than_the_last_send_is_not_resent(env):
    def failed(n):
        return env.status(("FAILED", n, "TIMEOUT", True), "INDEXED", "INDEXED", "INDEXED")

    outcome = env.prepare(failed(1), failed(1), failed(1), env.status("INDEXED"))
    assert outcome == Ready()
    assert env.sent_attempts() == [2]  # the stale failure for attempt 1 is not answered again


def test_r7_resume_sends_nothing_at_once_and_starts_from_the_recipe_record(env):
    assert env.store.mark_first_xadd(env.run.id)  # the earlier process already sent
    retry = ("FAILED", 2, "TIMEOUT", True)
    outcome = env.prepare(env.status("NOT_INDEXED", retry, "INDEXED", "INDEXED"))
    assert isinstance(outcome, Failed)
    assert env.driver.sent[0] == (env.docs[1].doc_hash, 3)  # recorded 2 + 1, at once
    assert (env.docs[0].doc_hash, 1) in env.driver.sent  # stall: memory lost, so 0 + 1
    assert (env.docs[0].doc_hash, 0) not in env.driver.sent  # no initial send on resume


# --- failures (task 4) ---


def test_f1_non_retryable_failure_ends_the_run_while_others_are_pending(env):
    outcome = env.prepare(env.status("NOT_INDEXED"), env.status("NOT_INDEXED", ("FAILED", 0, "CORRUPT_FILE", False), "NOT_INDEXED", "INDEXED"))
    assert outcome == Failed("corpus not indexed: 1 FAILED (CORRUPT_FILE): d1.md")
    assert env.sent_attempts() == [0, 0, 0, 0]  # no resend


def test_f2_two_non_retryable_failures_are_both_named(env):
    outcome = env.prepare(
        env.status(("FAILED", 0, "EMPTY_TEXT", False), ("FAILED", 1, "CORRUPT_FILE", False), "INDEXED", "INDEXED")
    )
    assert outcome == Failed("corpus not indexed: 2 FAILED (CORRUPT_FILE, EMPTY_TEXT): d0.md, d1.md")
    assert env.driver.sent == []


def test_f3_dead_consumer_gets_one_stall_resend_then_the_timeout(env):
    outcome = env.prepare(env.status("NOT_INDEXED"))
    assert outcome == Failed("readiness timeout after 7 min (0/4 indexed)")
    assert env.sent_attempts() == [0, 0, 0, 0, 1, 1, 1, 1]
    assert env.clock() == env.at(420)


def test_f4_unreachable_first_call_fails_without_sending(env):
    outcome = env.prepare(down())
    assert outcome == Failed("recipe unreachable: recipe A unreachable: UNAVAILABLE: connection refused")
    assert env.driver.sent == []
    assert env.current().fingerprint is None


def test_f5_unreachable_streak_resets_on_an_answer(env):
    pending = env.status("NOT_INDEXED")
    assert env.prepare(pending, down(), down(), pending, down(), down(), env.status("INDEXED")) == Ready()


def test_f5_three_unreachable_polls_in_a_row_fail(env):
    outcome = env.prepare(env.status("NOT_INDEXED"), down(), down(), down())
    assert outcome == Failed(
        "recipe unreachable during PREPARING: recipe A unreachable: UNAVAILABLE: connection refused"
    )
    assert len(env.client.calls) == 4


@pytest.mark.parametrize(
    "error", [RecipeCallError("A", "INTERNAL", "boom"), RecipeProtocolError("A", "empty fingerprint")]
)
def test_f6_call_error_fails_at_once(env, error):
    assert env.prepare(env.status("NOT_INDEXED"), error) == Failed(str(error))


@pytest.mark.parametrize("raise_on", [1, 5])  # 1: initial send; 5: the stall resend
def test_f7_ingest_error_fails_the_run(env, raise_on):
    env.driver.raise_on = raise_on
    outcome = env.prepare(env.status("NOT_INDEXED"))
    assert outcome == Failed("ingest of d0.md to recipe A failed: MinIO put: MaxRetryError: refused")


# --- timers and resume (task 4, task 5) ---


def test_t1_timeout_is_measured_from_the_stored_start(env):
    env.clock.advance(400)  # analytics was down for 400 s after the promote
    outcome = env.prepare(env.status("NOT_INDEXED"))
    assert outcome == Failed("readiness timeout after 7 min (0/4 indexed)")
    assert env.clock() == env.at(420)
    assert env.sent_attempts() == [0, 0, 0, 0]  # the late initial send restarts the window: no stall


def test_t2_stall_window_is_measured_from_the_stored_progress_change(env):
    assert env.store.mark_first_xadd(env.run.id)
    env.clock.advance(100)
    assert env.store.set_progress(env.run.id, 1, 4)  # progress_changed_at = 100 s
    env.clock.advance(250)
    pending = env.status("INDEXED", "NOT_INDEXED", "NOT_INDEXED", "NOT_INDEXED")
    env.prepare(pending, stop=FakeStop(env.clock, set_after=11))
    assert env.driver.sent == [(d.doc_hash, 1) for d in env.docs[1:]]
    # 100 s + 300 s, not 350 s (preparing_started_at + 300 s would already have fired at once)
    assert env.driver.sent_at == [env.at(400)] * 3


def test_t2_a_rise_on_this_poll_restarts_the_window_before_the_stall_check(env):
    assert env.store.mark_first_xadd(env.run.id)
    env.clock.advance(350)  # progress_changed_at is 0 s, so the old window has passed
    env.prepare(env.status("INDEXED", "NOT_INDEXED", "NOT_INDEXED", "NOT_INDEXED"), stop=FakeStop(env.clock, set_after=1))
    assert env.current().progress_changed_at == env.at(350)
    assert env.driver.sent == []  # the rise this poll counts, so no stall resend


def test_t3_timeout_passed_on_resume(env):
    env.clock.advance(500)
    assert env.prepare(env.status("INDEXED")) == Ready()
    assert env.prepare(env.status("INDEXED", "INDEXED", "INDEXED", "NOT_INDEXED")) == Failed(
        "readiness timeout after 7 min (3/4 indexed)"
    )
    assert env.driver.sent == []


def test_t4_a_progress_dip_does_not_reset_the_window(env):
    two = env.status("INDEXED", "INDEXED", "NOT_INDEXED", "NOT_INDEXED")
    one = env.status("INDEXED", "NOT_INDEXED", "NOT_INDEXED", "NOT_INDEXED")
    env.prepare(two, one, stop=FakeStop(env.clock, set_after=61))  # polls at 0, 5, ..., 300 s
    assert env.current().progress_indexed == 2
    assert env.driver.sent_at[:2] == [env.at(0)] * 2  # initial send of d2, d3
    stall = list(zip(env.driver.sent[2:], env.driver.sent_at[2:], strict=True))
    # the dip at 5 s does not restart the window: the stall comes at 0 s + 300 s
    assert stall == [((d.doc_hash, 1), env.at(300)) for d in env.docs[1:]]


# --- guards and plumbing (task 3, task 6) ---


def test_g1_fingerprint_is_recorded_once_and_a_change_fails(env):
    assert env.prepare(env.status("INDEXED")) == Ready()
    assert env.current().fingerprint == FINGERPRINT
    outcome = env.prepare(env.status("NOT_INDEXED", fingerprint="fp-b"))
    assert outcome == Failed("recipe config changed: fingerprint fp-a -> fp-b")
    assert env.driver.sent == []


def test_g2_another_writer_moving_the_run_abandons_the_loop(env):
    def moved(hashes):
        assert env.store.transition(env.run.id, RunStatus.PREPARING, RunStatus.FAILED, failure_reason="other")
        return env.status("NOT_INDEXED")

    outcome = env.prepare(env.status("NOT_INDEXED"), moved)
    assert outcome == Abandoned()
    assert env.sent_attempts() == [0, 0, 0, 0]  # nothing after the move
    assert env.current().failure_reason == "other"


@pytest.mark.parametrize("write", ["record_fingerprint", "set_progress", "mark_first_xadd", "get_run"])
def test_g2_any_refused_write_or_moved_run_abandons(env, monkeypatch, write):
    if write == "get_run":
        real = env.store.get_run
        reads = []

        def moved(run_id):
            reads.append(run_id)
            run = real(run_id)
            return dataclasses.replace(run, status=RunStatus.FAILED) if len(reads) > 1 else run

        monkeypatch.setattr(env.store, "get_run", moved)
    else:
        monkeypatch.setattr(env.store, write, lambda *args: False)
    outcome = env.prepare(env.status("NOT_INDEXED"))
    assert outcome == Abandoned()
    # mark_first_xadd is refused after the first publish; every other case stops before any send
    assert len(env.driver.sent) == (1 if write == "mark_first_xadd" else 0)


def test_g3_stop_returns_stopped_and_leaves_the_run_preparing(env):
    assert env.prepare(env.status("NOT_INDEXED"), stop=FakeStop(env.clock, set_after=2)) == Stopped()
    assert env.current().status is RunStatus.PREPARING
    already = threading.Event()
    already.set()
    assert env.prepare(env.status("NOT_INDEXED"), stop=already) == Stopped()


def test_g4_caller_bugs_raise(env):
    with pytest.raises(ValueError, match="PREPARING"):
        env.prepare(env.status("INDEXED"), run=dataclasses.replace(env.current(), status=RunStatus.QUEUED))
    env.docs = []
    with pytest.raises(ValueError, match="no documents"):
        env.prepare(status([], "INDEXED"))
    env.docs = docs(2) * 2
    with pytest.raises(ValueError, match="duplicate"):
        env.prepare(env.status("INDEXED"))


def test_g5_index_status_is_asked_in_batches_of_100(tmp_path):
    env = Env(tmp_path, documents=150)
    by_hash = {d.doc_hash: d for d in env.docs}

    def answer(hashes):
        return status([by_hash[h] for h in hashes], "INDEXED")

    assert env.prepare(answer) == Ready()
    assert [len(call) for call in env.client.calls] == [100, 50]
    assert env.client.calls[0] + env.client.calls[1] == [d.doc_hash for d in env.docs]
    assert env.current().progress_indexed == 150
