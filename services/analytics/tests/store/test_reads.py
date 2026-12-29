from store.store_helpers import identity, run_in

from analytics.store import RunStatus, ScoreRow


def ids(runs):
    return [run.id for run in runs]


def test_list_runs_is_newest_first_and_filters_by_recipe(store):
    a1 = run_in(store, RunStatus.COMPLETE, "A")
    b1 = run_in(store, RunStatus.FAILED, "B")
    a2 = store.enqueue(identity("A")).run.id
    assert ids(store.list_runs()) == [a2, b1, a1]
    assert ids(store.list_runs(recipe="A")) == [a2, a1]
    assert store.list_runs(recipe="nobody") == []


def test_queued_runs_and_runs_in_status_are_oldest_first(store):
    active = run_in(store, RunStatus.COLLECTING, "A")
    q1 = store.enqueue(identity("B")).run.id
    q2 = store.enqueue(identity("C")).run.id
    q3 = store.enqueue(identity("A")).run.id
    assert ids(store.queued_runs()) == [q1, q2, q3]
    assert ids(store.runs_in_status(RunStatus.PREPARING, RunStatus.COLLECTING, RunStatus.SCORING)) == [active]
    assert ids(store.runs_in_status(RunStatus.QUEUED, RunStatus.COLLECTING)) == [active, q1, q2, q3]
    assert store.runs_in_status() == []


def test_latest_complete_by_recipe_picks_the_highest_complete_id(store):
    a_old = run_in(store, RunStatus.COMPLETE, "A")
    a_new = run_in(store, RunStatus.COMPLETE, "A")
    run_in(store, RunStatus.INCOMPLETE, "A")
    run_in(store, RunStatus.FAILED, "B")
    latest = store.latest_complete_by_recipe()
    assert set(latest) == {"A"}
    assert latest["A"].id == a_new != a_old


def test_recipe_names_in_history_includes_recipes_without_a_complete_run(store):
    run_in(store, RunStatus.COMPLETE, "A")
    run_in(store, RunStatus.FAILED, "retired")
    store.enqueue(identity("C"))
    assert store.recipe_names_in_history() == ["A", "C", "retired"]


def test_complete_runs_missing_scores_for_a_version(store):
    scored_v1 = run_in(store, RunStatus.COMPLETE, "A")
    store.upsert_scores(scored_v1, "v1", [ScoreRow("q-1", "{}")])
    scored_both = run_in(store, RunStatus.COMPLETE, "B")
    store.upsert_scores(scored_both, "v1", [ScoreRow("q-1", "{}")])
    store.upsert_scores(scored_both, "v2", [ScoreRow("q-1", "{}")])
    incomplete = run_in(store, RunStatus.INCOMPLETE, "C")
    unscored = run_in(store, RunStatus.COMPLETE, "D")
    missing = ids(store.complete_runs_missing_scores("v2"))
    assert missing == [scored_v1, unscored]
    assert incomplete not in missing


def test_reads_of_an_unknown_run_are_empty(store):
    assert store.get_run(42) is None
    assert store.records(42) == []
    assert store.ok_question_ids(42) == set()
    assert store.scores(42, "v1") == []


def test_scorer_versions_are_the_distinct_versions_with_rows(store):
    # epic 3 #8, D3 / spec M6
    run = run_in(store, RunStatus.COMPLETE, "A")
    other = run_in(store, RunStatus.COMPLETE, "B")
    store.upsert_scores(run, "v1", [ScoreRow("q-1", "{}"), ScoreRow("q-2", "{}")])
    store.upsert_scores(run, "v2", [ScoreRow("q-1", "{}")])
    store.upsert_scores(other, "v3", [ScoreRow("q-1", "{}")])
    assert store.scorer_versions(run) == {"v1", "v2"}
    assert store.scorer_versions(run_in(store, RunStatus.INCOMPLETE, "C")) == set()
    assert store.scorer_versions(42) == set()
