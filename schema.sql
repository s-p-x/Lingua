-- Latin Bot Database Schema
-- SQLite compatible

CREATE TABLE IF NOT EXISTS users (
    telegram_id     INTEGER PRIMARY KEY,
    username        TEXT,
    first_name      TEXT,
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
    last_active     DATETIME DEFAULT CURRENT_TIMESTAMP,

    -- Progress
    current_level   INTEGER DEFAULT 1,
    current_lesson  TEXT DEFAULT 'L1-1',
    lessons_done    INTEGER DEFAULT 0,
    xp              INTEGER DEFAULT 0,
    streak_days     INTEGER DEFAULT 0,
    last_lesson_date DATE,

    -- State
    current_mode    TEXT DEFAULT 'idle',   -- idle | learn | drill | speak | review | boss
    session_data    TEXT DEFAULT '{}'      -- JSON blob for mid-lesson state
);

CREATE TABLE IF NOT EXISTS word_records (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_id     INTEGER NOT NULL,
    latin_word      TEXT NOT NULL,
    english_word    TEXT NOT NULL,
    lesson_id       TEXT NOT NULL,

    -- SRS fields
    times_seen      INTEGER DEFAULT 0,
    times_correct   INTEGER DEFAULT 0,
    times_missed    INTEGER DEFAULT 0,
    ease_factor     REAL DEFAULT 2.5,       -- SM2 style
    interval_days   INTEGER DEFAULT 0,
    next_review     DATETIME DEFAULT CURRENT_TIMESTAMP,
    last_seen       DATETIME,

    -- Metadata
    avg_response_ms INTEGER DEFAULT 0,      -- track hesitation
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (telegram_id) REFERENCES users(telegram_id),
    UNIQUE (telegram_id, latin_word)
);

CREATE TABLE IF NOT EXISTS lesson_history (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_id     INTEGER NOT NULL,
    lesson_id       TEXT NOT NULL,
    completed_at    DATETIME DEFAULT CURRENT_TIMESTAMP,
    xp_earned       INTEGER DEFAULT 0,
    score_pct       INTEGER DEFAULT 0,      -- 0-100
    is_boss         INTEGER DEFAULT 0,
    FOREIGN KEY (telegram_id) REFERENCES users(telegram_id)
);

CREATE TABLE IF NOT EXISTS missed_patterns (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_id     INTEGER NOT NULL,
    grammar_pattern TEXT NOT NULL,          -- e.g. "ablative absolute"
    miss_count      INTEGER DEFAULT 1,
    last_missed     DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (telegram_id) REFERENCES users(telegram_id),
    UNIQUE (telegram_id, grammar_pattern)
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_word_records_user ON word_records(telegram_id);
CREATE INDEX IF NOT EXISTS idx_word_records_review ON word_records(telegram_id, next_review);
CREATE INDEX IF NOT EXISTS idx_lesson_history_user ON lesson_history(telegram_id);
