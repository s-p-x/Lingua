"""
skill/gamification.py — XP, streaks, levels, unlocks, boss flavor text.
"""

from skill import curriculum as cur

# ── XP rewards ────────────────────────────────────────────────────────────────

XP_TABLE = {
    "lesson_complete":   20,
    "boss_complete":     50,
    "perfect_score":     15,   # bonus for 100%
    "streak_3":          10,
    "streak_7":          25,
    "streak_30":         75,
    "first_word":         5,
    "words_10":          10,
    "words_50":          30,
    "words_100":         75,
}

LEVEL_TITLES = [
    "",                         # 0 (unused)
    "Tiro — The Newcomer",
    "Hospes — The Guest",
    "Civis — The Citizen",
    "Scholasticus — The Scholar",
    "Orator — The Speaker",
    "Philosophus — The Philosopher",
    "Senator — Voice of Rome",
    "Consul — Leader of Men",
    "Imperator — Commander of Legions",
    "Pontifex Maximus — Keeper of the Sacred",
]

STREAK_MESSAGES = {
    1:  "🔥 First flame lit. Keep going.",
    3:  "🔥🔥 Three days straight. Rome wasn't built in a day, but you're trying.",
    7:  "🔥🔥🔥 Seven days. The gods are watching.",
    14: "🗡️ Fortnight. Steadier than a Roman soldier.",
    30: "🏛️ A full month. Caesar himself would be impressed.",
    60: "⚔️ Two months. You are becoming a scholar.",
    90: "🦅 Three months. The legions salute you.",
}

BOSS_WIN_LINES = [
    "The Senate rises. You have spoken Latin with the authority of a Roman.",
    "Vici. You faced the trial and walked out stronger.",
    "The crowd in the Forum cheers. Another Roman is born.",
    "Your magister nods slowly. For once, he has nothing to correct.",
    "Rome endures. And so, it seems, do you.",
]

BOSS_FAIL_LINES = [
    "You stumble. Rome is patient — try again tomorrow.",
    "The senator raises an eyebrow. Study harder. Return.",
    "The Forum falls silent. You'll need more practice before they listen.",
    "Even Cicero revised his speeches. Go again.",
]


def calc_lesson_xp(score_pct: int, is_boss: bool, streak: int) -> tuple[int, list[str]]:
    """
    Calculate XP for a completed lesson. Returns (total_xp, list of bonus descriptions).
    """
    bonuses = []
    base = XP_TABLE["boss_complete"] if is_boss else XP_TABLE["lesson_complete"]
    total = base

    if score_pct == 100:
        bonus = XP_TABLE["perfect_score"]
        total += bonus
        bonuses.append(f"+{bonus} XP — Perfect score! ✨")

    if streak == 3:
        bonus = XP_TABLE["streak_3"]
        total += bonus
        bonuses.append(f"+{bonus} XP — 3-day streak! 🔥")
    elif streak == 7:
        bonus = XP_TABLE["streak_7"]
        total += bonus
        bonuses.append(f"+{bonus} XP — 7-day streak! 🔥🔥🔥")
    elif streak == 30:
        bonus = XP_TABLE["streak_30"]
        total += bonus
        bonuses.append(f"+{bonus} XP — 30-day streak! 🏛️")

    return total, bonuses


def level_title(level: int) -> str:
    if 0 < level < len(LEVEL_TITLES):
        return LEVEL_TITLES[level]
    return f"Level {level}"


def streak_message(streak: int) -> str:
    for days in sorted(STREAK_MESSAGES.keys(), reverse=True):
        if streak >= days:
            return STREAK_MESSAGES[days]
    return ""


def xp_progress_bar(current_xp: int, level: int) -> str:
    """Return a text progress bar like ▓▓▓▓▓░░░░░ 47%"""
    next_lvl = level + 1
    from_xp = cur.xp_threshold(level)
    to_xp = cur.xp_threshold(next_lvl)
    if to_xp <= from_xp:
        return "MAX LEVEL"
    progress = max(0, min(1.0, (current_xp - from_xp) / (to_xp - from_xp)))
    filled = int(progress * 10)
    bar = "▓" * filled + "░" * (10 - filled)
    pct = int(progress * 100)
    return f"{bar} {pct}% → Level {next_lvl}"


def format_lesson_complete(
    lesson_def: dict,
    score_pct: int,
    xp_earned: int,
    xp_bonuses: list[str],
    new_xp: int,
    new_streak: int,
    level: int,
    leveled_up: bool,
    new_words: int,
) -> str:
    """Format the end-of-lesson summary message."""
    lines = []

    is_boss = lesson_def.get("is_boss", False)

    if is_boss:
        import random
        if score_pct >= 60:
            lines.append(f"⚔️ *BOSS CLEARED!*\n_{random.choice(BOSS_WIN_LINES)}_\n")
        else:
            lines.append(f"💀 *Boss Review — Try again*\n_{random.choice(BOSS_FAIL_LINES)}_\n")
    else:
        lines.append(f"✅ *Lesson complete!*\n")

    lines.append(f"Score: *{score_pct}%*")
    lines.append(f"XP earned: *+{xp_earned}*")

    for bonus in xp_bonuses:
        lines.append(f"  {bonus}")

    if new_words > 0:
        lines.append(f"\n📖 *+{new_words} new words unlocked!*")

    sm = streak_message(new_streak)
    if sm:
        lines.append(f"\n{sm}")
    else:
        lines.append(f"\n🔥 Streak: *{new_streak} day{'s' if new_streak != 1 else ''}*")

    if leveled_up:
        title = level_title(level)
        lines.append(f"\n🏛️ *LEVEL UP! You are now:*\n_{title}_")

    lines.append(f"\n{xp_progress_bar(new_xp, level)}")

    lines.append(f"\nSend /learn to continue, /drill to practice, or /review for spaced repetition.")

    return "\n".join(lines)


def format_stats(stats: dict) -> str:
    user = stats["user"]
    level = user["current_level"]
    xp = user["xp"]
    streak = user["streak_days"]
    words = stats["total_words"]
    due = stats["due_for_review"]
    lessons = stats["lessons_done"]

    lines = [
        f"📊 *Your Latin Progress*\n",
        f"🏛️ *{level_title(level)}* (Level {level})",
        f"⚡ XP: *{xp}*",
        f"{xp_progress_bar(xp, level)}",
        f"\n🔥 Streak: *{streak} day{'s' if streak != 1 else ''}*",
        f"📖 Words learned: *{words}*",
        f"📚 Lessons done: *{lessons}*",
        f"⏰ Due for review: *{due}*",
    ]

    if stats["weak_words"]:
        weak = ", ".join(w["latin_word"] for w in stats["weak_words"][:3])
        lines.append(f"\n⚠️ Focus words: _{weak}_")

    if stats["weak_patterns"]:
        patterns = ", ".join(p["grammar_pattern"] for p in stats["weak_patterns"][:2])
        lines.append(f"⚠️ Grammar to revisit: _{patterns}_")

    return "\n".join(lines)
