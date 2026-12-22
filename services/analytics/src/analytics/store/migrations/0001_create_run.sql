-- Applied by analytics.store.migrate, one transaction per file. Write each statement on its own
-- line(s) and end it with a semicolon; two statements on one line are rejected by sqlite3.
CREATE TABLE run (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    recipe_name          TEXT    NOT NULL,
    endpoint             TEXT    NOT NULL,
    golden_version       TEXT    NOT NULL,
    corpus_hash          TEXT    NOT NULL,
    analytics_sha        TEXT    NOT NULL,
    k                    INTEGER NOT NULL CHECK (k > 0),
    fingerprint          TEXT,
    status               TEXT    NOT NULL CHECK (status IN (
        'QUEUED', 'PREPARING', 'COLLECTING', 'SCORING', 'COMPLETE', 'INCOMPLETE', 'FAILED'
    )),
    failure_reason       TEXT,
    progress_indexed     INTEGER CHECK (progress_indexed >= 0),
    progress_total       INTEGER CHECK (progress_total >= 0),
    created_at           TEXT    NOT NULL,
    preparing_started_at TEXT,
    progress_changed_at  TEXT,
    first_xadd_at        TEXT,
    all_indexed_at       TEXT,
    finished_at          TEXT,
    CHECK ((failure_reason IS NOT NULL) = (status IN ('FAILED', 'INCOMPLETE'))),
    CHECK ((finished_at IS NOT NULL) = (status IN ('COMPLETE', 'INCOMPLETE', 'FAILED'))),
    CHECK ((preparing_started_at IS NULL) = (status = 'QUEUED')),
    CHECK (progress_indexed IS NULL OR progress_total IS NULL OR progress_indexed <= progress_total)
);

-- S19: at most one active run, so two runs never share Ollama
CREATE UNIQUE INDEX one_active_run ON run((1))
    WHERE status IN ('PREPARING', 'COLLECTING', 'SCORING');

-- at most one queued run per recipe; a second trigger gets the existing run
CREATE UNIQUE INDEX one_queued_per_recipe ON run(recipe_name) WHERE status = 'QUEUED';

-- history reads and the latest COMPLETE run per recipe
CREATE INDEX idx_run_recipe_name_status ON run(recipe_name, status);
