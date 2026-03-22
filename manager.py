"""
db/manager.py — All database operations for the Latin bot.
"""

import sqlite3
import json
import os
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Optional

DB_PATH = os.getenv("DB_PATH", "latin_bot.db")
SCHEMA_PATH = Path(__file__).parent / "schema.sql"


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    """Create tables from schema if they don't exist."""
    with get_conn() as conn:
        conn.executescript(SCHEMA_PATH.read_text())
    print(f"[DB] Initialized at {DB_PATH}")


# ── Users ──────────────────────────────────────────────────────────────────────

def get_or_create_user(telegram_id: int, username: str = "", first_name: str = "") -> dict:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)
        ).fetchone()
        if row:
            conn.execute(
                "UPDATE users SET last_active = CURRENT_TIMESTAMP WHERE telegram_id = ?",
                (telegram_id,)
            )
            return dict(row)
        conn.execute(
            """INSERT INTO users (telegram_id, username, first_name)
               VALUES (?, ?, ?)""",
            (telegram_id, username, first_name)
        )
        row = conn.execute(
            "SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)
        ).fetchone()
        return dict(row)


def update_user(telegram_id: int, **kwargs):
    if not kwargs:
        return
    sets = ", ".join(f"{k} = ?" for k in kwargs)
    vals = list(kwargs.values()) + [telegram_id]
    with get_conn() as conn:
        conn.execute(f"UPDATE users SET {sets} WHERE telegram_id = ?", vals)


def get_session(telegram_id: int) -> dict:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT session_data FROM users WHERE telegram_id = ?", (telegram_id,)
        ).fetchone()
        if row:
            return json.loads(row["session_data"] or "{}")
        return {}


def set_session(telegram_id: int, data: dict):
    with get_conn() as conn:
        conn.execute(
            "UPDATE users SET session_data = ? WHERE telegram_id = ?",
            (json.dumps(data), telegram_id)
        )


# ── Streak ─────────────────────────────────────────────────────────────────────

def update_streak(telegram_id: int) -> int:
    """Update streak and return new streak count."""
    user = get_or_create_user(telegram_id)
    today = date.today()
    last = user.get("last_lesson_date")

    if last:
        last_date = date.fromisoformat(last) if isinstance(last, str) else last
        diff = (today - last_date).days
        if diff == 0:
            return user["streak_days"]  # already done today
        elif diff == 1:
            new_streak = user["streak_days"] + 1
        else:
            new_streak = 1
    else:
        new_streak = 1

    update_user(telegram_id, streak_days=new_streak, last_lesson_date=today.isoformat())
    return new_streak


# ── XP ─────────────────────────────────────────────────────────────────────────

def add_xp(telegram_id: int, amount: int) -> tuple[int, int]:
    """Add XP. Returns (new_total, old_total)."""
    user = get_or_create_user(telegram_id)
    old = user["xp"]
    new = old + amount
    update_user(telegram_id, xp=new)
    return new, old


# ── Words / SRS ────────────────────────────────────────────────────────────────

def upsert_word(telegram_id: int, latin: str, english: str, lesson_id: str):
    """Add a word to the user's vocabulary if not already there."""
    with get_conn() as conn:
        conn.execute(
            """INSERT OR IGNORE INTO word_records
               (telegram_id, latin_word, english_word, lesson_id)
               VALUES (?, ?, ?, ?)""",
            (telegram_id, latin, english, lesson_id)
        )


def record_answer(telegram_id: int, latin: str, correct: bool, response_ms: int = 0):
    """Update SRS fields after the user answers a question about a word."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM word_records WHERE telegram_id = ? AND latin_word = ?",
            (telegram_id, latin)
        ).fetchone()
        if not row:
            return

        row = dict(row)
        times_seen = row["times_seen"] + 1
        times_correct = row["times_correct"] + (1 if correct else 0)
        times_missed = row["times_missed"] + (0 if correct else 1)
        ease = row["ease_factor"]
        interval = row["interval_days"]

        # SM2-inspired scheduling
        if correct:
            if interval == 0:
                interval = 1
            elif interval == 1:
                interval = 3
            else:
                interval = round(interval * ease)
            ease = max(1.3, ease + 0.1)
        else:
            interval = 0  # back to today
            ease = max(1.3, ease - 0.2)

        next_review = (datetime.now() + timedelta(days=interval)).isoformat()

        # Rolling average of response time
        old_avg = row["avg_response_ms"] or 0
        new_avg = int((old_avg * (times_seen - 1) + response_ms) / times_seen)

        conn.execute(
            """UPDATE word_records SET
               times_seen=?, times_correct=?, times_missed=?,
               ease_factor=?, interval_days=?, next_review=?,
               last_seen=CURRENT_TIMESTAMP, avg_response_ms=?
               WHERE telegram_id=? AND latin_word=?""",
            (times_seen, times_correct, times_missed,
             ease, interval, next_review, new_avg,
             telegram_id, latin)
        )


def get_due_words(telegram_id: int, limit: int = 10) -> list[dict]:
    """Get words due for review, prioritizing most overdue and most missed."""
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT * FROM word_records
               WHERE telegram_id = ? AND next_review <= CURRENT_TIMESTAMP
               ORDER BY times_missed DESC, next_review ASC
               LIMIT ?""",
            (telegram_id, limit)
        ).fetchall()
        return [dict(r) for r in rows]


def get_weak_words(telegram_id: int, limit: int = 5) -> list[dict]:
    """Get words the user struggles with most."""
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT * FROM word_records
               WHERE telegram_id = ? AND times_seen > 1
               ORDER BY (CAST(times_missed AS REAL) / times_seen) DESC
               LIMIT ?""",
            (telegram_id, limit)
        ).fetchall()
        return [dict(r) for r in rows]


def get_total_words(telegram_id: int) -> int:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) as c FROM word_records WHERE telegram_id = ?",
            (telegram_id,)
        ).fetchone()
        return row["c"] if row else 0


# ── Lessons ────────────────────────────────────────────────────────────────────

def record_lesson_complete(telegram_id: int, lesson_id: str, xp: int, score_pct: int, is_boss: bool = False):
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO lesson_history (telegram_id, lesson_id, xp_earned, score_pct, is_boss)
               VALUES (?, ?, ?, ?, ?)""",
            (telegram_id, lesson_id, xp, score_pct, 1 if is_boss else 0)
        )


def has_completed_lesson(telegram_id: int, lesson_id: str) -> bool:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM lesson_history WHERE telegram_id = ? AND lesson_id = ?",
            (telegram_id, lesson_id)
        ).fetchone()
        return row is not None


# ── Grammar patterns ──────────────────────────────────────────────────────────

def record_grammar_miss(telegram_id: int, pattern: str):
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO missed_patterns (telegram_id, grammar_pattern, miss_count)
               VALUES (?, ?, 1)
               ON CONFLICT(telegram_id, grammar_pattern) DO UPDATE SET
               miss_count = miss_count + 1, last_missed = CURRENT_TIMESTAMP""",
            (telegram_id, pattern)
        )


def get_weak_patterns(telegram_id: int) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT * FROM missed_patterns WHERE telegram_id = ?
               ORDER BY miss_count DESC LIMIT 5""",
            (telegram_id,)
        ).fetchall()
        return [dict(r) for r in rows]


# ── Stats ─────────────────────────────────────────────────────────────────────

def get_full_stats(telegram_id: int) -> dict:
    user = get_or_create_user(telegram_id)
    total_words = get_total_words(telegram_id)
    due_count = len(get_due_words(telegram_id))
    weak_words = get_weak_words(telegram_id)
    weak_patterns = get_weak_patterns(telegram_id)

    with get_conn() as conn:
        lessons_done = conn.execute(
            "SELECT COUNT(*) as c FROM lesson_history WHERE telegram_id = ?",
            (telegram_id,)
        ).fetchone()["c"]

    return {
        "user": user,
        "total_words": total_words,
        "due_for_review": due_count,
        "weak_words": weak_words,
        "weak_patterns": weak_patterns,
        "lessons_done": lessons_done,
    }
