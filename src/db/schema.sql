-- mt5-research-engine SQLite schema.
--
-- Applied by scripts/init_db.py via src.db.database.init_db().
-- Idempotent: every CREATE uses IF NOT EXISTS.
--
-- Connection-level pragmas (journal_mode=WAL, busy_timeout, foreign_keys,
-- synchronous) are set in src/db/database.py:get_connection(), NOT here,
-- because they apply per-connection. Only journal_mode is sticky at the
-- database-file level and is set there too for safety.
--
-- Date columns are TEXT in ISO 8601 UTC ("YYYY-MM-DDTHH:MM:SS+00:00") so that
-- lexicographic ordering matches chronological ordering.
--
-- Priority convention: SMALLER value = higher priority (Unix nice-style).
-- The dispatcher orders by (priority ASC, id ASC).

-- ---------------------------------------------------------------------------
-- jobs
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS jobs (
    id                         INTEGER PRIMARY KEY AUTOINCREMENT,
    type                       TEXT    NOT NULL
        CHECK (type IN ('optimization','selection','wfa','stress','analysis')),
    strategy                   TEXT    NOT NULL,
    symbol                     TEXT,
    timeframe                  TEXT,
    status                     TEXT    NOT NULL
        CHECK (status IN ('pending','running','done','failed','cancelled')),
    priority                   INTEGER NOT NULL DEFAULT 100,
    parent_id                  INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    group_id                   TEXT    NOT NULL,
    payload                    TEXT,           -- JSON
    retries                    INTEGER NOT NULL DEFAULT 0,
    max_retries                INTEGER NOT NULL DEFAULT 2,
    run_dir                    TEXT,
    mt5_instance_id            TEXT,
    error_message              TEXT,
    created_at                 TEXT    NOT NULL,
    started_at                 TEXT,
    finished_at                TEXT,
    processed_by_orchestrator  INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_jobs_status_priority
    ON jobs(status, priority);
CREATE INDEX IF NOT EXISTS idx_jobs_group_id
    ON jobs(group_id);
CREATE INDEX IF NOT EXISTS idx_jobs_type
    ON jobs(type);
CREATE INDEX IF NOT EXISTS idx_jobs_processed_by_orchestrator
    ON jobs(processed_by_orchestrator);

-- ---------------------------------------------------------------------------
-- results
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS results (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id              INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    group_id            TEXT    NOT NULL,
    strategy            TEXT    NOT NULL,
    symbol              TEXT,
    timeframe           TEXT,
    phase               TEXT    NOT NULL,
    net_profit          REAL,
    gross_profit        REAL,
    gross_loss          REAL,
    profit_factor       REAL,
    expected_payoff     REAL,
    drawdown_abs        REAL,
    drawdown_pct        REAL,
    trades              INTEGER,
    winrate             REAL,
    sharpe              REAL,
    recovery_factor     REAL,
    stability_score     REAL,
    final_score         REAL,
    passed_filters      INTEGER,
    raw_metrics         TEXT,           -- JSON
    equity_curve_path   TEXT,
    report_path         TEXT,
    created_at          TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_results_group_id
    ON results(group_id);
CREATE INDEX IF NOT EXISTS idx_results_job_id
    ON results(job_id);

-- ---------------------------------------------------------------------------
-- optimization_candidates
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS optimization_candidates (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    source_job_id       INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    group_id            TEXT    NOT NULL,
    strategy            TEXT    NOT NULL,
    symbol              TEXT,
    timeframe           TEXT,
    params              TEXT    NOT NULL,    -- JSON
    score               REAL,
    rank                INTEGER,
    selected_for_wfa    INTEGER DEFAULT 0,
    created_at          TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_candidates_group_id
    ON optimization_candidates(group_id);

-- ---------------------------------------------------------------------------
-- wfa_results
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS wfa_results (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id              INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    group_id            TEXT    NOT NULL,
    strategy            TEXT    NOT NULL,
    symbol              TEXT,
    timeframe           TEXT,
    cycle               INTEGER NOT NULL,
    train_start         TEXT,
    train_end           TEXT,
    test_start          TEXT,
    test_end            TEXT,
    params              TEXT,               -- JSON
    oos_net_profit      REAL,
    oos_drawdown_pct    REAL,
    oos_profit_factor   REAL,
    oos_trades          INTEGER,
    is_net_profit       REAL,
    is_drawdown_pct     REAL,
    is_oos_ratio        REAL,
    passed_cycle        INTEGER,
    created_at          TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_wfa_results_group_id
    ON wfa_results(group_id);

-- ---------------------------------------------------------------------------
-- wfa_summary
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS wfa_summary (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id              TEXT NOT NULL,
    strategy              TEXT NOT NULL,
    symbol                TEXT,
    timeframe             TEXT,
    total_cycles          INTEGER,
    profitable_cycles     INTEGER,
    win_cycle_ratio       REAL,
    total_oos_profit      REAL,
    average_oos_profit    REAL,
    worst_cycle_profit    REAL,
    max_oos_drawdown_pct  REAL,
    stability_score       REAL,
    overfit_penalty       REAL,
    final_wfa_score       REAL,
    passed_wfa            INTEGER,
    created_at            TEXT NOT NULL
);

-- ---------------------------------------------------------------------------
-- campaigns
-- ---------------------------------------------------------------------------
-- A campaign groups a batch of optimization jobs created together
-- (e.g. nightly research run). Individual jobs reference their campaign
-- through `jobs.payload.campaign_id` (no FK column to keep jobs unchanged).
CREATE TABLE IF NOT EXISTS campaigns (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT    NOT NULL,
    status       TEXT    NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','running','done','failed','cancelled')),
    config       TEXT,           -- JSON serialization of CampaignConfig
    created_at   TEXT    NOT NULL,
    started_at   TEXT,
    finished_at  TEXT
);

CREATE INDEX IF NOT EXISTS idx_campaigns_status ON campaigns(status);

-- ---------------------------------------------------------------------------
-- system_events
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS system_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    level       TEXT,
    source      TEXT,
    message     TEXT,
    context     TEXT,            -- JSON
    created_at  TEXT NOT NULL
);

-- ---------------------------------------------------------------------------
-- ai_analyses — cached LLM reviews of a group's results.
-- A `prompt_hash` lets the analyzer dedupe identical requests (same group
-- data + same model = same hash → reuse the previous response, save tokens).
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ai_analyses (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id        TEXT    NOT NULL,
    provider        TEXT    NOT NULL,     -- anthropic | openai | openrouter
    model           TEXT    NOT NULL,
    prompt_hash     TEXT    NOT NULL,     -- sha256 of (system + user) prompt
    response_text   TEXT    NOT NULL,
    input_tokens    INTEGER,
    output_tokens   INTEGER,
    cost_usd        REAL,                 -- caller's best estimate
    error_message   TEXT,                 -- non-null if the call failed
    created_at      TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ai_analyses_group ON ai_analyses(group_id);
CREATE INDEX IF NOT EXISTS idx_ai_analyses_hash  ON ai_analyses(prompt_hash);
