"""epic 3 #8: EvalService without HTTP (plan PD1, PD6-PD8; spec A1-A5, D3, D4, T10)."""

import logging

import pytest
from api_fakes import (
    SHA,
    FakeExecutor,
    FakeProber,
    drafts_path,
    drive,
    in_threads,
    make_service,
)
from executor_fakes import make_env, write_golden
from store.store_helpers import raw

from analytics.api.errors import Conflict, NotFound, StoredDataUnreadable
from analytics.api.service import rescore_on_start
from analytics.recipe_client import RecipeUnreachable
from analytics.score import scorer_version, summarize
from analytics.store import CancelResult, RunStatus

# --- trigger (A1-A3, PD7) ---


def test_trigger_on_an_empty_store_promotes_and_wakes(tmp_path):
    env = make_env(tmp_path)
    executor = FakeExecutor()
    result = make_service(env, executor).trigger("A")
    assert result.created is True
    assert result.run.status is RunStatus.PREPARING
    assert result.run.preparing_started_at is not None
    assert result.queue_position is None
    assert executor.wakes == 1


def test_trigger_stores_the_identity_from_config_and_files(tmp_path):
    env = make_env(tmp_path)
    run = make_service(env).trigger("A").run
    assert run.endpoint == env.config.recipe("A").endpoint
    assert run.golden_version == env.golden.golden_version
    assert run.corpus_hash == env.corpus_hash
    assert run.k == env.config.run.k
    assert run.analytics_sha == SHA


def test_trigger_while_a_run_is_active_queues_with_a_position(tmp_path):
    env = make_env(tmp_path)
    env.add_recipe("B", "localhost:50052")
    service = make_service(env)
    drive(env, RunStatus.PREPARING, "C")
    a = service.trigger("A")
    b = service.trigger("B")
    assert (a.run.status, a.queue_position) == (RunStatus.QUEUED, 1)
    assert (b.run.status, b.queue_position) == (RunStatus.QUEUED, 2)


def test_trigger_behind_an_older_queued_run_promotes_the_older_one_first(tmp_path):
    # edge 3: the executor has not picked up an older run yet; FIFO wins
    env = make_env(tmp_path)
    env.add_recipe("B", "localhost:50052")
    older = env.enqueue("B")
    result = make_service(env).trigger("A")
    assert result.run.status is RunStatus.QUEUED
    assert result.queue_position == 1
    assert env.store.get_run(older.id).status is RunStatus.PREPARING


def test_trigger_twice_for_a_queued_recipe_returns_the_same_run(tmp_path):
    env = make_env(tmp_path)
    executor = FakeExecutor()
    service = make_service(env, executor)
    drive(env, RunStatus.COLLECTING, "C")
    first = service.trigger("A")
    second = service.trigger("A")
    assert (first.created, second.created) == (True, False)
    assert second.run.id == first.run.id
    assert len(env.store.queued_runs()) == 1
    assert executor.wakes == 1  # nothing new to look at the second time


def test_t10_concurrent_triggers_give_one_row_and_one_creator(tmp_path):
    env = make_env(tmp_path)
    drive(
        env, RunStatus.COLLECTING, "C"
    )  # keeps the new run QUEUED, so all 8 race on one_queued_per_recipe
    service = make_service(env)
    results = in_threads(8, lambda: service.trigger("A"))
    assert all(r is not None for r in results)
    assert len({r.run.id for r in results}) == 1
    assert sum(r.created for r in results) == 1
    assert [run.id for run in env.store.queued_runs()] == [results[0].run.id]


def test_t10_two_recipes_racing_on_an_idle_store_get_one_active_run(tmp_path):
    # edge 2: both promote; one_active_run lets one win
    env = make_env(tmp_path)
    env.add_recipe("B", "localhost:50052")
    service = make_service(env)
    names = iter(["A", "B"])
    results = in_threads(2, lambda: service.trigger(next(names)))
    statuses = sorted(r.run.status.value for r in results)
    assert statuses == ["PREPARING", "QUEUED"]
    assert [r.queue_position for r in results if r.run.status is RunStatus.QUEUED] == [
        1
    ]


def test_trigger_of_an_unknown_recipe_is_not_found_and_writes_nothing(tmp_path):
    env = make_env(tmp_path)
    executor = FakeExecutor()
    with pytest.raises(NotFound, match="^recipe not configured: Z$"):
        make_service(env, executor).trigger("Z")
    assert env.store.list_runs() == []
    assert executor.wakes == 0


def test_trigger_refuses_an_invalid_golden_set(tmp_path):
    env = make_env(tmp_path)
    env.paths.golden.write_text('{"id": "x"}\n', encoding="utf-8")
    executor = FakeExecutor()
    with pytest.raises(Conflict) as error:
        make_service(env, executor).trigger("A")
    assert error.value.message.startswith("golden set invalid: ")
    assert "\n" not in error.value.message
    assert env.store.list_runs() == []
    assert executor.wakes == 0


@pytest.mark.parametrize(
    "content, refused",
    [("a\n\n  \nb\n", True), ("", False), ("  \n\n", False), (None, False)],
)
def test_trigger_refuses_while_the_drafts_file_holds_items(tmp_path, content, refused):
    env = make_env(tmp_path)
    if content is not None:
        drafts_path(env).write_text(content, encoding="utf-8")
    service = make_service(env)
    if refused:
        with pytest.raises(
            Conflict, match="^golden set invalid: drafts file holds 2 items$"
        ):
            service.trigger("A")
        assert env.store.list_runs() == []
    else:
        assert service.trigger("A").created


def test_trigger_refuses_an_invalid_manifest(tmp_path):
    env = make_env(tmp_path)
    env.paths.manifest.write_text("{}", encoding="utf-8")
    with pytest.raises(Conflict) as error:
        make_service(env).trigger("A")
    assert error.value.message.startswith("corpus manifest invalid: ")
    assert env.store.list_runs() == []


# --- cancel (A4) ---


def test_cancel_removes_a_queued_run(tmp_path):
    env = make_env(tmp_path)
    drive(env, RunStatus.COLLECTING, "C")
    queued = drive(env, RunStatus.QUEUED, "A")
    assert make_service(env).cancel(queued.id) is CancelResult.REMOVED
    assert env.store.get_run(queued.id) is None


@pytest.mark.parametrize(
    "status", [RunStatus.PREPARING, RunStatus.COMPLETE, RunStatus.FAILED]
)
def test_cancel_of_a_run_that_is_not_queued_is_a_conflict_naming_its_status(
    tmp_path, status
):
    env = make_env(tmp_path)
    run = drive(env, status)
    with pytest.raises(
        Conflict,
        match=f"^run {run.id} is {status.value}; only QUEUED runs can be cancelled$",
    ):
        make_service(env).cancel(run.id)


def test_cancel_of_an_unknown_or_cancelled_run_is_not_found(tmp_path):
    env = make_env(tmp_path)
    drive(env, RunStatus.COLLECTING, "C")
    queued = drive(env, RunStatus.QUEUED, "A")
    service = make_service(env)
    service.cancel(queued.id)
    with pytest.raises(NotFound, match=f"^run {queued.id} not found$"):
        service.cancel(queued.id)
    with pytest.raises(NotFound, match="^run 999 not found$"):
        service.cancel(999)


def test_queue_positions_follow_fifo_order(tmp_path):
    env = make_env(tmp_path)
    env.add_recipe("B", "localhost:50052")
    drive(env, RunStatus.COLLECTING, "C")
    a = env.enqueue("A")
    b = env.enqueue("B")
    assert make_service(env).queue_positions() == {a.id: 1, b.id: 2}


# --- reads: metrics status (D3, PD6) ---


def test_detail_of_a_complete_run_has_current_metrics(tmp_path):
    env = make_env(tmp_path)
    run = drive(env, RunStatus.COMPLETE)
    detail = make_service(env).run_detail(run.id)
    assert detail.metrics_status == "current"
    assert detail.scorer_version == scorer_version(env.config.matcher.tau)
    assert detail.metrics == summarize(
        run, env.store.scores(run.id, detail.scorer_version), env.store.records(run.id)
    )


def test_detail_of_an_incomplete_run_scored_only_under_an_old_version_is_stale(
    tmp_path,
):
    env = make_env(tmp_path)
    run = drive(env, RunStatus.INCOMPLETE, errors=[env.ids[0]], score=False)
    # upsert_scores is fenced to SCORING, so the old-version row goes in with plain SQL
    conn = raw(env.store)
    conn.execute(
        "INSERT INTO score (run_id, scorer_version, question_id, metrics_json, created_at) VALUES (?, ?, ?, ?, ?)",
        (run.id, "s1-m1-tau0.7", env.ids[1], "{}", "2026-12-29T00:00:00.000000Z"),
    )
    conn.close()
    detail = make_service(env).run_detail(run.id)
    assert (detail.metrics_status, detail.metrics) == ("stale", None)


@pytest.mark.parametrize(
    "status", [RunStatus.QUEUED, RunStatus.PREPARING, RunStatus.FAILED]
)
def test_detail_of_a_run_without_results_has_no_metrics(tmp_path, status):
    env = make_env(tmp_path)
    run = drive(env, status)
    detail = make_service(env).run_detail(run.id)
    assert (detail.metrics_status, detail.metrics) == ("none", None)


def test_detail_of_a_complete_run_with_no_rows_and_a_scoring_run_with_rows_have_none(
    tmp_path,
):
    env = make_env(tmp_path)
    unscored = drive(env, RunStatus.COMPLETE, score=False)
    env2 = make_env(tmp_path / "two")
    scoring = drive(env2, RunStatus.SCORING)
    assert env2.store.scores(scoring.id, scorer_version(0.8))  # rows exist
    assert make_service(env).run_detail(unscored.id).metrics_status == "none"
    assert make_service(env2).run_detail(scoring.id).metrics_status == "none"


def test_detail_of_a_queued_run_carries_its_queue_position(tmp_path):
    env = make_env(tmp_path)
    drive(env, RunStatus.COLLECTING, "C")
    queued = env.enqueue("A")
    assert make_service(env).run_detail(queued.id).queue_position == 1


def test_detail_of_an_unknown_run_is_not_found(tmp_path):
    with pytest.raises(NotFound, match="^run 5 not found$"):
        make_service(make_env(tmp_path)).run_detail(5)


def test_detail_with_malformed_stored_scores_is_unreadable(tmp_path):
    env = make_env(tmp_path)
    run = drive(env, RunStatus.COMPLETE)
    conn = raw(env.store)
    conn.execute(
        "UPDATE score SET metrics_json = 'not json' WHERE run_id = ?", (run.id,)
    )
    conn.close()
    with pytest.raises(
        StoredDataUnreadable, match=f"^stored scores unreadable for run {run.id}: "
    ):
        make_service(env).run_detail(run.id)


def test_list_runs_is_newest_first_with_queue_positions(tmp_path):
    env = make_env(tmp_path)
    done = drive(env, RunStatus.COMPLETE)
    active = drive(env, RunStatus.PREPARING, "C")
    queued = env.enqueue("A")
    service = make_service(env)
    listed = service.list_runs(None)
    assert [(item.run.id, item.queue_position) for item in listed] == [
        (queued.id, 1),
        (active.id, None),
        (done.id, None),
    ]
    assert [item.run.id for item in service.list_runs("A")] == [queued.id, done.id]
    assert service.list_runs("nope") == []


# --- reads: per-question view (A9) ---


def test_questions_of_a_complete_run_in_golden_order_with_scores(tmp_path):
    env = make_env(tmp_path, n_items=3, unanswerable=["q-003"])
    run = drive(env, RunStatus.COMPLETE, errors=[])
    view = make_service(env).questions(run.id)
    assert view.golden_available is True
    assert view.metrics_status == "current"
    assert [entry["id"] for entry in view.questions] == env.ids
    answerable, _, unanswerable = view.questions
    assert answerable["question"] == "question q-001?"
    assert answerable["contexts"] == []
    assert set(answerable["scores"]) == {"coverage", "first_hit_rank", "hit", "rr"}
    assert unanswerable["type"] == "unanswerable"
    assert unanswerable["scores"] is None


def test_questions_follow_golden_file_order_and_unknown_ids_sort_last(tmp_path):
    env = make_env(tmp_path, n_items=3)
    env.golden = write_golden(env.paths.golden, ["q-003", "q-001", "q-002"])
    run = drive(env, RunStatus.COLLECTING)
    assert env.store.upsert_record(
        run.id, "a-stray", contexts_json="[]", latency_ms=1.0
    )
    assert env.store.transition(run.id, RunStatus.COLLECTING, RunStatus.SCORING)
    assert env.store.transition(
        run.id, RunStatus.SCORING, RunStatus.FAILED, failure_reason="x"
    )
    view = make_service(env).questions(run.id)
    assert view.golden_available is True
    assert [entry["id"] for entry in view.questions] == [
        "q-003",
        "q-001",
        "q-002",
        "a-stray",
    ]
    assert view.questions[-1]["question"] is None


def test_questions_after_the_golden_set_changed_fall_back_to_id_order(tmp_path):
    env = make_env(tmp_path, n_items=3)
    run = drive(env, RunStatus.COMPLETE)
    write_golden(env.paths.golden, list(reversed(env.ids)), tag=" edited")
    view = make_service(env).questions(run.id)
    assert view.golden_available is False
    assert [entry["id"] for entry in view.questions] == sorted(env.ids)
    assert all(
        entry["question"] is None and entry["type"] is None for entry in view.questions
    )
    assert all(entry["scores"] is not None for entry in view.questions)  # still current


def test_questions_of_a_queued_run_are_empty_and_unknown_is_not_found(tmp_path):
    env = make_env(tmp_path)
    drive(env, RunStatus.COLLECTING, "C")
    assert make_service(env).questions(env.enqueue("A").id).questions == []
    with pytest.raises(NotFound):
        make_service(env).questions(999)


# --- reads: recipes (D4, S20) ---


def test_recipes_configured_first_then_history_only_by_name(tmp_path):
    env = make_env(tmp_path)
    env.add_recipe("B", "localhost:50052")
    drive(env, RunStatus.COMPLETE, "zeta-retired")
    drive(env, RunStatus.FAILED, "alpha-retired")
    complete_a = drive(env, RunStatus.COMPLETE, "A")
    probers = {
        "A": FakeProber("fp-a"),
        "B": FakeProber(error=RecipeUnreachable("B", "UNAVAILABLE", "down")),
    }
    entries = make_service(env).recipes(probers).entries
    assert [e["name"] for e in entries] == ["A", "B", "alpha-retired", "zeta-retired"]
    a, b, alpha, zeta = entries
    assert (a["configured"], a["reachable"], a["fingerprint"], a["probe_error"]) == (
        True,
        True,
        "fp-a",
        None,
    )
    assert a["latest_complete_run"]["id"] == complete_a.id
    assert (b["reachable"], b["fingerprint"]) == (False, None)
    assert b["probe_error"] == str(RecipeUnreachable("B", "UNAVAILABLE", "down"))
    assert b["latest_complete_run"] is None
    assert (alpha["configured"], alpha["latest_complete_run"]) == (False, None)
    assert zeta["latest_complete_run"] is not None


# --- start-up re-score (PD4, Decision 20) ---


def test_rescore_on_start_scores_complete_runs_missing_current_rows(tmp_path):
    env = make_env(tmp_path)
    run = drive(env, RunStatus.COMPLETE, score=False)
    rescore_on_start(env.store, env.paths.golden, env.config.matcher.tau)
    assert env.store.scores(run.id, scorer_version(env.config.matcher.tau))


def test_rescore_on_start_skips_with_a_warning_when_the_golden_set_is_invalid(
    tmp_path, caplog
):
    env = make_env(tmp_path)
    env.paths.golden.write_text("not json\n", encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="analytics.api.service"):
        rescore_on_start(env.store, env.paths.golden, env.config.matcher.tau)
    assert any(
        "re-score skipped" in r.getMessage()
        for r in caplog.records
        if r.levelno == logging.WARNING
    )
