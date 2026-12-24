"""Collect stage, COLLECTING (epic 3 #5). Test IDs are the spec's (approved 2026-12-24).

A real Store on a temp file and a real RecipeClient against the in-process gRPC FakeRecipe
(plan PD1), so the error mapping and the request fields are the real ones. Per-call answers come
from a Script or a callable behaviour (PD2). Shipped config: k 10, unreachable streak 3.
"""

from __future__ import annotations

import dataclasses
import json
import logging

import grpc
import pytest
from collect_fakes import (
    CountingStop,
    FakeTimer,
    collecting_run,
    hits,
    invalid,
    item,
    items,
    unavailable,
)
from conftest import service_config
from recipe_fake import Abort, FakeRecipe, Script
from store.store_helpers import FakeClock

from analytics.collect import Collected, Collector
from analytics.config import RecipeConfig
from analytics.generated import rag_pb2
from analytics.golden import ItemType
from analytics.readiness import REASON_LIMIT, Abandoned, Failed, Stopped
from analytics.recipe_client import RecipeCallError, RecipeClient, RecipeUnreachable
from analytics.store import Record, RunStatus, Store

RUN = service_config()["run"]


@pytest.fixture
def fake():
    recipe = FakeRecipe().start()
    yield recipe
    recipe.stop()


@pytest.fixture
def client(fake):
    with RecipeClient(
        RecipeConfig(name="A", endpoint=fake.target, stream="s", stream_max_len=10), RUN
    ) as c:
        yield c


# --- the fake's per-call script (plan PD2) ---


def test_a_script_plays_its_steps_in_order_then_repeats_the_last(fake, client):
    fake.servicer.behaviour["Retrieve"] = Script(
        [hits(("a", "h1", 0.5)), unavailable(), hits(("b", "h2", 0.25))]
    )
    assert [hit.text for hit in client.retrieve("q", 10)] == ["a"]
    with pytest.raises(RecipeUnreachable):
        client.retrieve("q", 10)
    assert [hit.text for hit in client.retrieve("q", 10)] == ["b"]
    assert [hit.text for hit in client.retrieve("q", 10)] == ["b"]


def test_a_callable_behaviour_answers_per_request(fake, client):
    fake.servicer.behaviour["Retrieve"] = lambda request: (
        invalid() if request.query == "bad" else hits(("ok", "h", 1.0))
    )
    assert client.retrieve("good", 10)[0].text == "ok"
    with pytest.raises(RecipeCallError) as raised:
        client.retrieve("bad", 10)
    assert raised.value.code == "INVALID_ARGUMENT"


def test_a_script_step_may_be_a_callable(fake, client):
    fake.servicer.behaviour["Retrieve"] = Script(
        [lambda request: Abort(grpc.StatusCode.UNAVAILABLE, request.query)]
    )
    with pytest.raises(RecipeUnreachable) as raised:
        client.retrieve("echo", 10)
    assert raised.value.details == "echo"


# --- the collector ---


class Env:
    def __init__(self, tmp_path, fake: FakeRecipe, run_config=RUN) -> None:
        self.clock = FakeClock()
        self.store = Store(tmp_path / "analytics.db", now=self.clock)
        self.store.migrate()
        self.fake = fake
        self.client = RecipeClient(
            RecipeConfig(name="A", endpoint=fake.target, stream="s", stream_max_len=10),
            RUN,
        )
        self.collector = Collector(
            self.store, self.client, run_config, timer=FakeTimer(0.25)
        )
        self.run = collecting_run(self.store)

    def retrieve(self, behaviour) -> None:
        self.fake.servicer.behaviour["Retrieve"] = behaviour

    def collect(self, golden, stop=None):
        return self.collector.collect(
            self.run, golden, stop if stop is not None else CountingStop()
        )

    def asked(self) -> list[str]:
        return [request.query for request in self.fake.servicer.requests["Retrieve"]]

    def records(self) -> dict[str, Record]:
        return {
            record.question_id: record for record in self.store.records(self.run.id)
        }

    def close(self) -> None:
        self.client.close()


@pytest.fixture
def env(tmp_path, fake):
    environment = Env(tmp_path, fake)
    yield environment
    environment.close()


def answer_by_query(**by_question):
    """A Retrieve behaviour keyed by question text; unknown questions get one default hit."""
    return lambda request: by_question.get(request.query, hits(("t", "h", 0.5)))


# Happy path


def test_h1_every_item_gets_its_hits_as_json_in_rank_order(env, caplog):
    golden = [*items("q1", "q2", "q3"), item("q4", type=ItemType.UNANSWERABLE)]
    env.retrieve(hits(("first", "ha", 0.875), ("second", "hb", 0.5)))
    with caplog.at_level(logging.INFO, logger="analytics.collect"):
        outcome = env.collect(golden)
    assert outcome == Collected(total=4, errored=0)
    records = env.records()
    assert sorted(records) == ["q1", "q2", "q3", "q4"]
    assert json.loads(records["q1"].contexts_json) == [
        {"rank": 1, "text": "first", "doc_hash": "ha", "score": 0.875},
        {"rank": 2, "text": "second", "doc_hash": "hb", "score": 0.5},
    ]
    assert all(record.error is None for record in records.values())
    for request in env.fake.servicer.requests["Retrieve"]:
        assert request.namespace == rag_pb2.NAMESPACE_EVAL
        assert request.min_score == 0.0
        assert request.k == env.run.k
    start = [r.getMessage() for r in caplog.records if "to ask" in r.getMessage()]
    assert start and "4 to ask" in start[0] and "0 skipped" in start[0]
    assert (
        env.store.get_run(env.run.id).status is RunStatus.COLLECTING
    )  # never transitions (A1)


def test_h1_no_question_text_in_any_log_line(env, caplog):
    secret = "SECRET-QUESTION-TEXT"
    golden = [
        item("q1", question=f"{secret} one"),
        item("q2", question=f"{secret} two"),
    ]
    # q1 answers, q2 is unreachable then recovers: covers the DEBUG, WARNING and retry lines
    env.retrieve(Script([hits(("t", "h", 0.5)), unavailable(), hits(("t", "h", 0.5))]))
    with caplog.at_level(logging.DEBUG, logger="analytics.collect"):
        assert env.collect(golden) == Collected(total=2, errored=0)
    logged = [r for r in caplog.records if r.name == "analytics.collect"]
    messages = [r.getMessage() for r in logged]
    assert any("retrying q2" in m for m in messages) and any(
        "unreachable" in m for m in messages
    )
    assert any("hits in" in m for m in messages)  # DEBUG lines were captured
    assert not any(
        secret in r.getMessage() or secret in (r.exc_text or "") for r in logged
    )


def test_h2_latency_is_the_timer_difference_for_successes_and_errors(env):
    env.retrieve(Script([hits(("t", "h", 0.5)), invalid()]))
    env.collect(items("q1", "q2"))
    records = env.records()
    assert records["q1"].latency_ms == 250.0
    assert records["q2"].error is not None and records["q2"].latency_ms == 250.0


def test_h3_items_are_asked_in_id_order(env):
    env.collect(items("q3", "q1", "q2"))
    assert env.asked() == ["question q1", "question q2", "question q3"]


def test_h4_equal_hits_give_byte_identical_contexts_json(tmp_path, fake):
    response = hits(("text é", "h1", 0.123456789), ("two", "h2", 0.1))
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    first, second = Env(tmp_path / "a", fake), None
    try:
        first.retrieve(response)
        first.collect(items("q1"))
        second = Env(tmp_path / "b", fake)
        second.collect(items("q1"))
        one = first.records()["q1"].contexts_json
        assert one == second.records()["q1"].contexts_json
        assert "é" in one and " " not in one.replace(
            "text é", ""
        )  # ensure_ascii off, compact separators
    finally:
        first.close()
        if second is not None:
            second.close()


def test_h5_zero_hits_is_an_error_free_empty_record(env):
    env.retrieve(rag_pb2.RetrieveResponse())
    assert env.collect(items("q1")) == Collected(total=1, errored=0)
    record = env.records()["q1"]
    assert record.contexts_json == "[]" and record.error is None


# Resume and skip (A7)


def test_r1_resume_asks_only_missing_and_errored_questions(env):
    for question_id in ("q1", "q2"):
        assert env.store.upsert_record(
            env.run.id, question_id, contexts_json="[]", latency_ms=1.0
        )
    assert env.store.upsert_record(env.run.id, "q3", error="earlier", latency_ms=1.0)
    assert env.collect(items("q1", "q2", "q3", "q4")) == Collected(total=4, errored=0)
    assert env.asked() == ["question q3", "question q4"]


def test_r2_all_records_present_sends_only_the_probe(env):
    for question_id in ("q1", "q2"):
        assert env.store.upsert_record(
            env.run.id, question_id, contexts_json="[]", latency_ms=1.0
        )
    assert env.collect(items("q1", "q2")) == Collected(total=2, errored=0)
    assert env.asked() == []
    assert len(env.fake.servicer.requests["IndexStatus"]) == 1


def test_r4_records_of_questions_not_in_items_are_ignored_and_left_as_is(env):
    assert env.store.upsert_record(env.run.id, "old-err", error="stale", latency_ms=1.0)
    assert env.store.upsert_record(
        env.run.id, "old-ok", contexts_json="[]", latency_ms=1.0
    )
    before = {qid: env.records()[qid] for qid in ("old-err", "old-ok")}
    assert env.collect(items("q1")) == Collected(total=1, errored=0)
    assert env.asked() == ["question q1"]
    assert {qid: env.records()[qid] for qid in ("old-err", "old-ok")} == before


def test_r3_an_errored_record_that_now_succeeds_is_replaced(env):
    assert env.store.upsert_record(env.run.id, "q1", error="earlier", latency_ms=1.0)
    before = env.records()["q1"]
    env.clock.advance(60)
    env.collect(items("q1"))
    after = env.records()["q1"]
    assert after.error is None and after.contexts_json is not None
    assert (
        after.created_at == before.created_at and after.updated_at > before.updated_at
    )


# Unreachable and retry (D3, A2, A3)


def test_u1_three_unreachable_in_a_row_fail_the_run_after_recording_them(env):
    env.retrieve(unavailable("connection refused"))
    outcome = env.collect(items("q1", "q2", "q3", "q4"))
    assert isinstance(outcome, Failed)
    assert outcome.reason.startswith(
        "recipe unreachable during COLLECTING: recipe A unreachable: UNAVAILABLE"
    )
    assert len(env.asked()) == 3
    assert sorted(env.records()) == ["q1", "q2", "q3"]
    assert all("UNAVAILABLE" in record.error for record in env.records().values())
    assert (
        env.store.get_run(env.run.id).status is RunStatus.COLLECTING
    )  # #7 applies FAILED (A1)


def test_u2_alternating_blips_never_reach_the_streak_and_are_retried(env):
    env.retrieve(
        Script(
            [unavailable(), hits(("t", "h", 0.5)), unavailable(), hits(("t", "h", 0.5))]
        )
    )
    assert env.collect(items("q1", "q2", "q3", "q4")) == Collected(total=4, errored=0)
    assert env.asked() == [
        "question q1",
        "question q2",
        "question q3",
        "question q4",
        "question q1",
        "question q3",
    ]


def test_u3_one_blip_is_recovered_in_the_retry_pass(env):
    env.retrieve(Script([hits(("t", "h", 0.5)), unavailable(), hits(("t", "h", 0.5))]))
    assert env.collect(items("q1", "q2", "q3")) == Collected(total=3, errored=0)
    record = env.records()["q2"]
    assert record.error is None and record.contexts_json is not None


def test_u4_the_streak_carries_into_the_retry_pass(env):
    env.retrieve(Script([hits(("t", "h", 0.5)), hits(("t", "h", 0.5)), unavailable()]))
    outcome = env.collect(
        items("q1", "q2", "q3", "q4")
    )  # q3, q4 down (streak 2), retry of q3 down (3)
    assert isinstance(outcome, Failed) and "during COLLECTING" in outcome.reason
    assert env.asked()[-1] == "question q3" and len(env.asked()) == 5


def test_u5_a_question_down_in_both_passes_keeps_its_error(env):
    env.retrieve(answer_by_query(**{"question q2": unavailable()}))
    assert env.collect(items("q1", "q2", "q3")) == Collected(total=3, errored=1)
    assert env.asked().count("question q2") == 2
    assert "UNAVAILABLE" in env.records()["q2"].error


def test_u6_a_call_error_resets_the_streak(env):
    env.retrieve(
        Script(
            [
                unavailable(),
                unavailable(),
                invalid(),
                unavailable(),
                hits(("t", "h", 0.5)),
            ]
        )
    )
    outcome = env.collect(items("q1", "q2", "q3", "q4"))
    assert isinstance(outcome, Collected)
    assert (
        outcome.errored == 1
    )  # q3's INVALID_ARGUMENT; q1, q2 and q4 recover in the retry pass


# Call errors (A3)


def test_e1_invalid_argument_is_recorded_and_not_retried(env):
    env.retrieve(answer_by_query(**{"question q1": invalid("k too large")}))
    assert env.collect(items("q1", "q2")) == Collected(total=2, errored=1)
    assert (
        env.records()["q1"].error
        == "recipe A call failed: INVALID_ARGUMENT: k too large"
    )
    assert env.asked().count("question q1") == 1


def test_e2_a_protocol_error_is_a_recorded_call_error(env):
    env.retrieve(
        rag_pb2.RetrieveResponse(
            hits=[rag_pb2.RetrieveHit(rank=2, text="t", doc_hash="h", score=0.5)]
        )
    )
    assert env.collect(items("q1")) == Collected(total=1, errored=1)
    assert env.records()["q1"].error.startswith(
        "recipe A sent a malformed response: Retrieve ranks are [2]"
    )


def test_e3_a_long_error_is_clipped(env):
    env.retrieve(invalid("x" * 2000))
    env.collect(items("q1"))
    assert len(env.records()["q1"].error) == REASON_LIMIT


# Fingerprint probe (D2)


def test_f1_a_changed_fingerprint_fails_before_any_retrieve(env):
    env.fake.servicer.behaviour["IndexStatus"] = rag_pb2.IndexStatusResponse(
        fingerprint="fp-new"
    )
    outcome = env.collect(items("q1"))
    assert outcome == Failed("recipe config changed: fingerprint fp-a -> fp-new")
    assert env.asked() == [] and env.records() == {}


def test_f2_an_unreachable_probe_fails_at_once(env):
    env.fake.servicer.behaviour["IndexStatus"] = unavailable("connection refused")
    outcome = env.collect(items("q1"))
    assert isinstance(outcome, Failed)
    assert outcome.reason.startswith(
        "recipe unreachable during COLLECTING: recipe A unreachable: UNAVAILABLE"
    )
    assert env.asked() == [] and env.records() == {}


def test_f3_a_probe_call_error_fails_with_its_text(env):
    env.fake.servicer.behaviour["IndexStatus"] = Abort(grpc.StatusCode.INTERNAL, "boom")
    assert env.collect(items("q1")) == Failed("recipe A call failed: INTERNAL: boom")


def test_f4_the_probe_does_not_count_towards_the_streak(env):
    env.retrieve(Script([unavailable(), unavailable(), hits(("t", "h", 0.5))]))
    assert env.collect(items("q1", "q2", "q3")) == Collected(total=3, errored=0)


# Guards and plumbing


@pytest.mark.parametrize(
    "case",
    ["not collecting", "no fingerprint", "empty", "duplicate ids"],
)
def test_g1_caller_bugs_raise_value_error(env, case):
    run, golden = env.run, items("q1", "q2")
    if case == "not collecting":
        run = dataclasses.replace(run, status=RunStatus.SCORING)
    elif case == "no fingerprint":
        run = dataclasses.replace(run, fingerprint=None)
    elif case == "empty":
        golden = []
    else:
        golden = items("q1", "q1")
    with pytest.raises(ValueError):
        env.collector.collect(run, golden, CountingStop())
    assert env.asked() == []
    assert (
        env.fake.servicer.requests["IndexStatus"] == []
    )  # the guard runs before the probe


def test_g2_a_run_moved_on_by_another_writer_is_abandoned(env):
    def move_then_answer(request):
        if request.query == "question q2":
            assert env.store.transition(
                env.run.id,
                RunStatus.COLLECTING,
                RunStatus.FAILED,
                failure_reason="moved",
            )
        return hits(("t", "h", 0.5))

    env.retrieve(move_then_answer)
    assert env.collect(items("q1", "q2", "q3")) == Abandoned()
    assert env.asked() == ["question q1", "question q2"]
    assert sorted(env.records()) == ["q1"]


def test_g3_stop_between_questions(env):
    assert (
        env.collect(items("q1", "q2", "q3"), stop=CountingStop(trip_after=3))
        == Stopped()
    )
    assert sorted(env.records()) == ["q1", "q2"]
    assert len(env.asked()) == 2


def test_g3_stop_before_the_retry_pass(env):
    env.retrieve(answer_by_query(**{"question q2": unavailable()}))
    # checks 1-3 guard the main pass; the 4th guards the retry of q2
    assert (
        env.collect(items("q1", "q2", "q3"), stop=CountingStop(trip_after=4))
        == Stopped()
    )
    assert env.asked().count("question q2") == 1


def test_g4_an_unanswerable_item_is_asked_and_recorded(env):
    env.collect([item("q1", question="no answer here", type=ItemType.UNANSWERABLE)])
    assert env.asked() == ["no answer here"]
    assert env.records()["q1"].error is None
