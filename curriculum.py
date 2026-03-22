"""
skill/curriculum.py — Loads curriculum JSON and handles progression logic.
"""

import json
from pathlib import Path
from typing import Optional

CURRICULUM_PATH = Path(__file__).parent.parent / "curriculum" / "curriculum.json"

_curriculum: dict = None


def load() -> dict:
    global _curriculum
    if _curriculum is None:
        _curriculum = json.loads(CURRICULUM_PATH.read_text())
    return _curriculum


def get_lesson(lesson_id: str) -> Optional[dict]:
    """Find a lesson def by ID like 'L1-3'."""
    c = load()
    for level in c["levels"]:
        for lesson in level["lessons"]:
            if lesson["id"] == lesson_id:
                return lesson
    return None


def get_level(level_num: int) -> Optional[dict]:
    c = load()
    for level in c["levels"]:
        if level["level"] == level_num:
            return level
    return None


def next_lesson_id(current_lesson_id: str) -> Optional[str]:
    """Return the ID of the next lesson, or None if at end of curriculum."""
    c = load()
    all_lessons = []
    for level in c["levels"]:
        for lesson in level["lessons"]:
            all_lessons.append(lesson["id"])

    try:
        idx = all_lessons.index(current_lesson_id)
        if idx + 1 < len(all_lessons):
            return all_lessons[idx + 1]
    except ValueError:
        pass
    return None


def get_level_for_lesson(lesson_id: str) -> int:
    c = load()
    for level in c["levels"]:
        for lesson in level["lessons"]:
            if lesson["id"] == lesson_id:
                return level["level"]
    return 1


def lessons_for_boss_review(current_lesson_id: str) -> list[dict]:
    """Get all non-boss lessons that led up to the current boss lesson."""
    c = load()
    level_num = get_level_for_lesson(current_lesson_id)
    level = get_level(level_num)
    if not level:
        return []
    return [l for l in level["lessons"] if not l.get("is_boss")]


def xp_for_lesson(score_pct: int, is_boss: bool = False) -> int:
    """Calculate XP earned. Boss lessons give more."""
    base = 20 if not is_boss else 50
    bonus = int((score_pct / 100) * (30 if not is_boss else 70))
    return base + bonus


def xp_threshold(level: int) -> int:
    c = load()
    thresholds = c["xp_thresholds"]
    if level - 1 < len(thresholds):
        return thresholds[level - 1]
    return thresholds[-1]


def check_level_up(current_xp: int, current_level: int) -> Optional[int]:
    """Return new level if user leveled up, else None."""
    c = load()
    thresholds = c["xp_thresholds"]
    for i, threshold in enumerate(thresholds):
        new_level = i + 1
        if new_level > current_level and current_xp >= threshold:
            continue
        elif new_level > current_level and current_xp < threshold:
            return None
    # Check if we beat last threshold
    max_threshold = thresholds[-1]
    if current_xp >= max_threshold:
        return len(thresholds)
    return None


def should_trigger_boss(lesson_id: str) -> bool:
    lesson = get_lesson(lesson_id)
    return lesson.get("is_boss", False) if lesson else False


def get_srs_intervals() -> list[int]:
    return load()["srs_intervals_days"]


def total_lessons() -> int:
    c = load()
    return sum(len(level["lessons"]) for level in c["levels"])


def get_all_lesson_ids() -> list[str]:
    c = load()
    ids = []
    for level in c["levels"]:
        for lesson in level["lessons"]:
            ids.append(lesson["id"])
    return ids
