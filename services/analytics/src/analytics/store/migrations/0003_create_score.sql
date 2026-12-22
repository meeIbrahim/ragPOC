-- Per-question metrics under a scorer version; a new version re-scores stored records (E9).
CREATE TABLE score (
    run_id         INTEGER NOT NULL,
    scorer_version TEXT    NOT NULL,
    question_id    TEXT    NOT NULL,
    metrics_json   TEXT    NOT NULL,
    created_at     TEXT    NOT NULL,
    UNIQUE (run_id, scorer_version, question_id)
);
