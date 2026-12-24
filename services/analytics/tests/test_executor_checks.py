"""Run executor: golden and corpus checks at stage entry, recipe lookup (epic 3 #7, spec V/C, D4, D5)."""

import logging

from executor_fakes import (
    SCORED,
    collect_writing,
    make_env,
    manifest_documents,
    write_golden,
    write_manifest,
    write_records,
)

from analytics.readiness import Ready
from analytics.store import RunStatus


def failed_with(env, run_id):
    done = env.store.get_run(run_id)
    assert done.status is RunStatus.FAILED
    return done.failure_reason


# --- golden and corpus (V1-V6) ---


def test_v1_golden_changed_before_preparing_fails_without_calling_a_stage(tmp_path):
    env = make_env(tmp_path)
    run = env.enqueue()
    changed = write_golden(env.paths.golden, env.ids, tag=" edited")

    env.executor().run_once()
    assert failed_with(env, run.id) == (
        f"golden set changed since enqueue: {env.golden.golden_version} -> {changed.golden_version}"
    )
    assert env.stages.calls == []
    assert env.factory.recipes == []


def test_v2_corpus_changed_before_preparing_fails(tmp_path):
    env = make_env(tmp_path)
    run = env.enqueue()
    changed = write_manifest(env.paths.manifest, manifest_documents(3))

    env.executor().run_once()
    assert (
        failed_with(env, run.id)
        == f"corpus changed since enqueue: {env.corpus_hash} -> {changed}"
    )
    assert env.stages.calls == []


def test_v3_golden_changed_during_preparing_fails_at_collecting_entry(tmp_path):
    env = make_env(tmp_path)
    run = env.enqueue()
    versions = []

    def ready_after_edit(r):
        versions.append(
            write_golden(env.paths.golden, env.ids, tag=" edited").golden_version
        )
        return Ready()

    env.stages.prepare_script.append(ready_after_edit)
    env.executor().run_once()
    assert (
        failed_with(env, run.id)
        == f"golden set changed since enqueue: {env.golden.golden_version} -> {versions[0]}"
    )
    assert env.stages.calls == [("prepare", run.id)]  # collect never called
    assert (
        env.store.get_run(run.id).all_indexed_at is not None
    )  # it did reach COLLECTING


def test_v3b_corpus_edited_after_preparing_is_not_checked_again(tmp_path):
    # D4: the corpus is read only in PREPARING
    env = make_env(tmp_path)
    run = env.enqueue()

    def ready_after_edit(r):
        write_manifest(env.paths.manifest, manifest_documents(3))
        return Ready()

    env.stages.prepare_script.append(ready_after_edit)
    env.stages.collect_script.append(collect_writing(env.store, env.ids))
    env.scorer.script.append(SCORED)
    env.executor().run_once()
    assert env.store.get_run(run.id).status is RunStatus.COMPLETE


def test_v4_golden_changed_under_a_scoring_run_fails_it_from_scoring(tmp_path):
    env = make_env(tmp_path)
    run = env.enqueue()
    env.store.promote_oldest()
    env.store.transition(run.id, RunStatus.PREPARING, RunStatus.COLLECTING)
    write_records(env.store, run, env.ids)
    env.store.transition(run.id, RunStatus.COLLECTING, RunStatus.SCORING)
    changed = write_golden(env.paths.golden, env.ids, tag=" edited")

    env.executor().run_once()
    assert failed_with(env, run.id) == (
        f"golden set changed since enqueue: {env.golden.golden_version} -> {changed.golden_version}"
    )
    assert env.scorer.calls == []


def test_v5_unparseable_golden_fails_with_its_first_error(tmp_path):
    env = make_env(tmp_path)
    run = env.enqueue()
    env.paths.golden.write_text('{"id": "q-001"}\nnot json\n', encoding="utf-8")

    env.executor().run_once()
    reason = failed_with(env, run.id)
    assert reason.startswith("golden set invalid: golden.jsonl:")
    assert "\n" not in reason


def test_v5_missing_golden_file_fails_as_invalid(tmp_path):
    env = make_env(tmp_path)
    run = env.enqueue()
    env.paths.golden.unlink()

    env.executor().run_once()
    assert (
        failed_with(env, run.id)
        == f"golden set invalid: golden file not found: {env.paths.golden}"
    )


def test_v5_unparseable_manifest_fails_with_its_first_error(tmp_path):
    env = make_env(tmp_path)
    run = env.enqueue()
    env.paths.manifest.write_text("{", encoding="utf-8")

    env.executor().run_once()
    reason = failed_with(env, run.id)
    assert reason.startswith("corpus manifest invalid: ")
    assert "\n" not in reason
    assert env.stages.calls == []


def test_v6_a_drafts_file_does_not_fail_a_run(tmp_path):
    env = make_env(tmp_path)
    run = env.enqueue()
    (env.paths.golden.parent / "golden.drafts.jsonl").write_text(
        '{"id": "draft-001"}\n', encoding="utf-8"
    )
    env.happy()

    env.executor().run_once()
    assert env.store.get_run(run.id).status is RunStatus.COMPLETE


# --- recipe config (C1, C2, plan PD1) ---


def test_c1_a_recipe_missing_from_the_config_fails_and_the_next_run_follows(tmp_path):
    env = make_env(tmp_path)
    gone = env.enqueue("retired", endpoint="old:1")
    kept = env.enqueue("A")
    env.happy()
    executor = env.executor()

    executor.run_once()
    assert failed_with(env, gone.id) == "recipe not configured: retired"
    assert env.factory.recipes == []
    executor.run_once()
    assert env.store.get_run(kept.id).status is RunStatus.COMPLETE


def test_c1b_a_run_resumed_in_scoring_needs_no_configured_recipe(tmp_path):
    env = make_env(tmp_path)
    run = env.enqueue("retired", endpoint="old:1")
    env.store.promote_oldest()
    env.store.transition(run.id, RunStatus.PREPARING, RunStatus.COLLECTING)
    write_records(env.store, run, env.ids)
    env.store.transition(run.id, RunStatus.COLLECTING, RunStatus.SCORING)
    env.scorer.script.append(SCORED)

    env.executor().run_once()
    assert env.store.get_run(run.id).status is RunStatus.COMPLETE


def test_c2_a_changed_endpoint_uses_the_config_and_warns(tmp_path, caplog):
    env = make_env(tmp_path)
    run = env.enqueue(endpoint="rag-server:50051")
    env.happy()

    with caplog.at_level(logging.WARNING, logger="analytics.executor"):
        env.executor().run_once()
    assert env.store.get_run(run.id).status is RunStatus.COMPLETE
    assert [recipe.endpoint for recipe in env.factory.recipes] == ["localhost:50051"]
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == [
        f"run {run.id}: recipe A endpoint is localhost:50051 in the config, rag-server:50051 at enqueue; using the config"
    ]


def test_c2b_the_recipe_stages_are_opened_once_per_run(tmp_path):
    env = make_env(tmp_path)
    env.enqueue()
    env.happy()
    env.executor().run_once()
    assert len(env.factory.recipes) == 1
    assert env.stages.closed == 1
