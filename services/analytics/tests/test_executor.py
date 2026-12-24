"""Run executor: dispatch, stage edges, publish, resume, cancel races (epic 3 #7, spec D/X/R/S)."""

import logging

from executor_fakes import SCORED, collect_writing, make_env, write_records
from store.store_helpers import row

from analytics.collect import Collected
from analytics.readiness import Abandoned, Failed, Ready, Stopped
from analytics.score import Scored
from analytics.store import CancelResult, RunStatus

# --- dispatch (D1-D3) ---


def test_d1_idle_store_drives_nothing_and_writes_nothing(tmp_path):
    env = make_env(tmp_path)
    executor = env.executor()
    assert executor.run_once() is False
    assert env.store.list_runs() == []
    assert env.factory.recipes == []


def test_d2_queued_runs_are_driven_oldest_first_each_to_the_end(tmp_path):
    env = make_env(tmp_path)
    env.add_recipe("B", "b:1")
    first = env.enqueue("A")
    second = env.enqueue("B", endpoint="b:1")
    env.happy()
    env.happy()
    executor = env.executor()

    assert executor.run_once() is True
    assert env.store.get_run(first.id).status is RunStatus.COMPLETE
    assert env.store.get_run(second.id).status is RunStatus.QUEUED
    assert executor.run_once() is True
    assert env.store.get_run(second.id).status is RunStatus.COMPLETE
    assert [call for call, _ in env.stages.calls] == ["prepare", "collect"] * 2
    assert [run_id for _, run_id in env.stages.calls] == [first.id] * 2 + [
        second.id
    ] * 2
    assert executor.run_once() is False


def test_d3_the_active_run_is_resumed_before_any_queued_run_is_promoted(tmp_path):
    env = make_env(tmp_path)
    active = env.enqueue("A")
    assert env.store.promote_oldest().id == active.id
    assert env.store.transition(active.id, RunStatus.PREPARING, RunStatus.COLLECTING)
    queued = env.enqueue("A")  # same recipe may queue while its run is active
    env.stages.collect_script.append(collect_writing(env.store, env.ids))
    env.scorer.script.append(SCORED)

    assert env.executor().run_once() is True
    assert env.store.get_run(active.id).status is RunStatus.COMPLETE
    assert env.store.get_run(queued.id).status is RunStatus.QUEUED
    assert env.stages.calls == [("collect", active.id)]


# --- stage edges and publish (X1-X6) ---


def test_x1_happy_path_ends_complete(tmp_path, caplog):
    env = make_env(tmp_path)
    run = env.enqueue()
    env.happy()
    with caplog.at_level(logging.INFO, logger="analytics.executor"):
        assert env.executor().run_once() is True

    done = env.store.get_run(run.id)
    assert done.status is RunStatus.COMPLETE
    assert done.failure_reason is None
    assert done.finished_at is not None
    assert done.all_indexed_at is not None
    assert env.scorer.calls == [run.id]
    assert env.stages.closed == 1
    assert [d.path for d in env.stages.documents] == ["doc0.md", "doc1.md"]
    messages = [r.getMessage() for r in caplog.records]
    for line in (
        f"run {run.id} QUEUED -> PREPARING",
        f"run {run.id} PREPARING -> COLLECTING",
        f"run {run.id} COLLECTING -> SCORING",
        f"run {run.id} SCORING -> COMPLETE",
    ):
        assert line in messages


def test_x2_failed_in_preparing_ends_failed_with_that_reason(tmp_path):
    env = make_env(tmp_path)
    run = env.enqueue()
    env.stages.prepare_script.append(
        Failed("corpus not indexed: 1 FAILED (CORRUPT_FILE): doc0.md")
    )

    assert env.executor().run_once() is True
    done = env.store.get_run(run.id)
    assert done.status is RunStatus.FAILED
    assert done.failure_reason == "corpus not indexed: 1 FAILED (CORRUPT_FILE): doc0.md"
    assert env.stages.calls == [("prepare", run.id)]
    assert env.scorer.calls == []


def test_x3_failed_in_collecting_ends_failed_and_never_scores(tmp_path):
    env = make_env(tmp_path)
    run = env.enqueue()
    env.stages.prepare_script.append(Ready())
    env.stages.collect_script.append(
        Failed("recipe unreachable during COLLECTING: down")
    )

    env.executor().run_once()
    done = env.store.get_run(run.id)
    assert (done.status, done.failure_reason) == (
        RunStatus.FAILED,
        "recipe unreachable during COLLECTING: down",
    )
    assert env.scorer.calls == []


def test_x4_record_errors_publish_incomplete_with_the_count(tmp_path):
    env = make_env(tmp_path, n_items=5)
    run = env.enqueue()
    env.happy(errors=["q-002", "q-004"])

    env.executor().run_once()
    done = env.store.get_run(run.id)
    assert (done.status, done.failure_reason) == (
        RunStatus.INCOMPLETE,
        "2/5 queries errored",
    )


def test_x5_an_errored_unanswerable_item_still_makes_the_run_incomplete(tmp_path):
    env = make_env(tmp_path, n_items=5, unanswerable=["q-005"])
    run = env.enqueue()
    env.happy(errors=["q-005"])

    env.executor().run_once()
    done = env.store.get_run(run.id)
    assert (done.status, done.failure_reason) == (
        RunStatus.INCOMPLETE,
        "1/5 queries errored",
    )


def test_x5b_records_outside_the_golden_set_do_not_count(tmp_path):
    env = make_env(tmp_path, n_items=3)
    run = env.enqueue()
    env.stages.prepare_script.append(Ready())
    env.stages.collect_script.append(
        collect_writing(env.store, [*env.ids, "q-999"], errors=["q-999"])
    )
    env.scorer.script.append(SCORED)

    env.executor().run_once()
    assert env.store.get_run(run.id).status is RunStatus.COMPLETE


def test_x6_abandoned_in_preparing_writes_nothing_and_the_queue_goes_on(tmp_path):
    env = make_env(tmp_path)
    env.add_recipe("B", "b:1")
    first = env.enqueue("A")
    second = env.enqueue("B", endpoint="b:1")

    def prepare_abandons(run):
        # another writer moved the run first; prepare saw a write return False
        assert env.store.transition(
            run.id, RunStatus.PREPARING, RunStatus.FAILED, failure_reason="other writer"
        )
        return Abandoned()

    env.stages.prepare_script.append(prepare_abandons)
    env.happy()
    executor = env.executor()
    assert executor.run_once() is True
    done = env.store.get_run(first.id)
    assert (done.status, done.failure_reason) == (RunStatus.FAILED, "other writer")
    assert executor.run_once() is True
    assert env.store.get_run(second.id).status is RunStatus.COMPLETE


def test_x6_a_transition_that_loses_writes_nothing_more(tmp_path, caplog):
    env = make_env(tmp_path)
    run = env.enqueue()

    def ready_but_moved(r):
        # another writer fails the run between the outcome and the executor's edge
        assert env.store.transition(
            r.id, RunStatus.PREPARING, RunStatus.FAILED, failure_reason="other writer"
        )
        return Ready()

    env.stages.prepare_script.append(ready_but_moved)
    with caplog.at_level(logging.INFO, logger="analytics.executor"):
        assert env.executor().run_once() is True
    done = env.store.get_run(run.id)
    assert (done.status, done.failure_reason) == (RunStatus.FAILED, "other writer")
    assert env.stages.calls == [("prepare", run.id)]
    messages = [r.getMessage() for r in caplog.records]
    assert f"run {run.id} left PREPARING under another writer" in messages
    assert f"run {run.id} PREPARING -> COLLECTING" not in messages


def test_x6_abandoned_from_collecting_and_scoring(tmp_path):
    env = make_env(tmp_path)
    run = env.enqueue()
    env.stages.prepare_script.append(Ready())
    env.stages.collect_script.append(Abandoned())
    env.executor().run_once()
    assert (
        env.store.get_run(run.id).status is RunStatus.COLLECTING
    )  # untouched; resume would retry

    env2 = make_env(tmp_path / "two")
    run2 = env2.enqueue()
    env2.stages.prepare_script.append(Ready())
    env2.stages.collect_script.append(collect_writing(env2.store, env2.ids))
    env2.scorer.script.append(Abandoned())
    env2.executor().run_once()
    assert env2.store.get_run(run2.id).status is RunStatus.SCORING


def test_x_stopped_leaves_the_status(tmp_path):
    env = make_env(tmp_path)
    run = env.enqueue()
    env.stages.prepare_script.append(Stopped())
    assert env.executor().run_once() is True
    assert env.store.get_run(run.id).status is RunStatus.PREPARING
    assert env.stages.closed == 1


# --- resume (R1-R3, R5) ---


def test_r1_a_run_stored_in_preparing_is_driven_without_a_new_promotion(tmp_path):
    env = make_env(tmp_path)
    run = env.enqueue()
    promoted = env.store.promote_oldest()
    env.clock.advance(60)
    env.happy()

    env.executor().run_once()
    done = env.store.get_run(run.id)
    assert done.status is RunStatus.COMPLETE
    assert done.preparing_started_at == promoted.preparing_started_at


def test_r2_a_run_stored_in_collecting_skips_prepare(tmp_path):
    env = make_env(tmp_path)
    run = env.enqueue()
    env.store.promote_oldest()
    env.store.transition(run.id, RunStatus.PREPARING, RunStatus.COLLECTING)
    env.stages.collect_script.append(collect_writing(env.store, env.ids))
    env.scorer.script.append(SCORED)

    env.executor().run_once()
    assert env.store.get_run(run.id).status is RunStatus.COMPLETE
    assert env.stages.calls == [("collect", run.id)]


def test_r3_a_run_stored_in_scoring_is_rescored_and_published_without_a_recipe(
    tmp_path,
):
    env = make_env(tmp_path)
    run = env.enqueue()
    env.store.promote_oldest()
    env.store.transition(run.id, RunStatus.PREPARING, RunStatus.COLLECTING)
    write_records(env.store, run, env.ids, errors=["q-001"])
    env.store.transition(run.id, RunStatus.COLLECTING, RunStatus.SCORING)
    env.scorer.script.append(Scored(scored=2, errored=1, excluded=0))

    env.executor().run_once()
    done = env.store.get_run(run.id)
    assert (done.status, done.failure_reason) == (
        RunStatus.INCOMPLETE,
        "1/3 queries errored",
    )
    assert env.stages.calls == []
    assert env.factory.recipes == []  # plan PD1: SCORING opens no recipe


def test_r5_a_fingerprint_change_reported_on_resume_fails_the_run(tmp_path):
    env = make_env(tmp_path)
    run = env.enqueue()
    env.store.promote_oldest()
    env.store.record_fingerprint(run.id, "fp-old")
    env.stages.prepare_script.append(
        Failed("recipe config changed: fingerprint fp-old -> fp-new")
    )

    env.executor().run_once()
    done = env.store.get_run(run.id)
    assert (done.status, done.failure_reason) == (
        RunStatus.FAILED,
        "recipe config changed: fingerprint fp-old -> fp-new",
    )


# --- cancel races (S2, S3) ---


def test_s2_a_cancelled_queued_run_is_never_promoted_the_next_one_is(tmp_path):
    env = make_env(tmp_path)
    env.add_recipe("B", "b:1")
    doomed = env.enqueue("A")
    kept = env.enqueue("B", endpoint="b:1")
    assert env.store.cancel(doomed.id) is CancelResult.REMOVED
    env.happy()

    env.executor().run_once()
    assert env.store.get_run(doomed.id) is None
    assert env.store.get_run(kept.id).status is RunStatus.COMPLETE
    assert env.stages.calls[0] == ("prepare", kept.id)


def test_s3_cancel_after_promotion_loses_and_the_run_completes(tmp_path):
    env = make_env(tmp_path)
    run = env.enqueue()
    answers = []

    def cancel_then_ready(r):
        answers.append(env.store.cancel(r.id))
        return Ready()

    env.stages.prepare_script.append(cancel_then_ready)
    env.stages.collect_script.append(collect_writing(env.store, env.ids))
    env.scorer.script.append(SCORED)

    env.executor().run_once()
    assert answers == [CancelResult.NOT_QUEUED]
    assert row(env.store, run.id)["status"] == "COMPLETE"


def test_collected_counts_are_not_used_for_publish(tmp_path):
    # A3: publish counts records, so a stage that miscounts cannot make an errored run COMPLETE.
    env = make_env(tmp_path)
    run = env.enqueue()
    env.stages.prepare_script.append(Ready())

    def lying_collect(r):
        write_records(env.store, r, env.ids, errors=["q-003"])
        return Collected(total=3, errored=0)

    env.stages.collect_script.append(lying_collect)
    env.scorer.script.append(SCORED)
    env.executor().run_once()
    assert env.store.get_run(run.id).status is RunStatus.INCOMPLETE
