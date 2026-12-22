-- One row per (run, golden question): the retrieved contexts, or the error. No foreign key:
-- cancel deletes only QUEUED runs, which never have records.
CREATE TABLE record (
    run_id        INTEGER NOT NULL,
    question_id   TEXT    NOT NULL,
    contexts_json TEXT,
    latency_ms    REAL    NOT NULL CHECK (latency_ms >= 0),
    error         TEXT,
    created_at    TEXT    NOT NULL,
    updated_at    TEXT    NOT NULL,
    PRIMARY KEY (run_id, question_id),
    CHECK ((contexts_json IS NULL) != (error IS NULL))
);
