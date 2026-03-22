"""
bot/main.py — Latin learning Telegram bot.
Run with: python -m bot.main

Requires env vars:
  TELEGRAM_TOKEN      — from @BotFather
  ANTHROPIC_API_KEY   — from console.anthropic.com
  DB_PATH             — path to SQLite DB file (default: latin_bot.db)
"""

import asyncio
import json
import logging
import os
import time
from datetime import datetime

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)
from telegram.constants import ParseMode

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from db import manager as db
from skill import curriculum as cur
from skill import gamification as gam
from skill.lesson_generator import (
    generate_lesson,
    generate_boss_review,
    check_answer,
    generate_drill,
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
log = logging.getLogger(__name__)

# ── Helpers ────────────────────────────────────────────────────────────────────

def md(text: str) -> str:
    """Escape for MarkdownV2 — we use legacy Markdown mode instead for simplicity."""
    return text


async def send(update: Update, text: str, reply_markup=None, parse_mode=ParseMode.MARKDOWN):
    """Safe send that handles both messages and callback queries."""
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.message.reply_text(
            text, reply_markup=reply_markup, parse_mode=parse_mode
        )
    else:
        await update.message.reply_text(
            text, reply_markup=reply_markup, parse_mode=parse_mode
        )


def get_user(update: Update) -> dict:
    tg = update.effective_user
    return db.get_or_create_user(
        tg.id,
        username=tg.username or "",
        first_name=tg.first_name or ""
    )


def main_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📖 Learn", callback_data="cmd_learn"),
            InlineKeyboardButton("⚡ Drill", callback_data="cmd_drill"),
        ],
        [
            InlineKeyboardButton("🎙️ Speak", callback_data="cmd_speak"),
            InlineKeyboardButton("🔄 Review", callback_data="cmd_review"),
        ],
        [
            InlineKeyboardButton("📊 Stats", callback_data="cmd_stats"),
        ]
    ])


# ── /start ─────────────────────────────────────────────────────────────────────

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = get_user(update)
    name = update.effective_user.first_name or "student"
    is_new = user["lessons_done"] == 0 and user["xp"] == 0

    if is_new:
        text = (
            f"🏛️ *Salve, {name}!*\n\n"
            "Welcome to *Via Latina* — your Latin learning companion.\n\n"
            "You're a newcomer to ancient Rome. You understand nothing. "
            "But Rome is patient.\n\n"
            "Every lesson is a *scene from Roman life* — market, forum, home, temple. "
            "Vocab and grammar come from the story, not a textbook.\n\n"
            "📖 *Learn* — new story lesson (5–10 min)\n"
            "⚡ *Drill* — rapid recall practice\n"
            "🎙️ *Speak* — read aloud prompts\n"
            "🔄 *Review* — spaced repetition for weak words\n"
            "📊 *Stats* — your progress\n\n"
            "_Ready? Start your first lesson._"
        )
    else:
        level_title = gam.level_title(user["current_level"])
        text = (
            f"🏛️ *Salve iterum, {name}!*\n\n"
            f"_{level_title}_\n"
            f"🔥 Streak: *{user['streak_days']} days* | ⚡ XP: *{user['xp']}*\n\n"
            "What do you want to do?"
        )

    await send(update, text, reply_markup=main_keyboard())


# ── /learn ─────────────────────────────────────────────────────────────────────

async def learn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = get_user(update)
    lesson_id = user["current_lesson"]
    lesson_def = cur.get_lesson(lesson_id)

    if not lesson_def:
        await send(update, "🏛️ *Congratulations!* You've completed the current curriculum. More lessons coming soon.\n\n_Omnia vincit amor — and so does persistence._")
        return

    await send(update, f"⏳ _Generating your lesson: {lesson_def['title']}..._")

    try:
        # Get weak words to weave in
        weak = db.get_weak_words(user["telegram_id"])
        weak_words = [w["latin_word"] for w in weak]

        if lesson_def.get("is_boss"):
            # Boss review
            lessons_covered = cur.lessons_for_boss_review(lesson_id)
            weak_patterns = [p["grammar_pattern"] for p in db.get_weak_patterns(user["telegram_id"])]
            lesson_content = generate_boss_review(lessons_covered, weak_words, weak_patterns)
            session = {
                "type": "boss",
                "lesson_id": lesson_id,
                "lesson_def": lesson_def,
                "content": lesson_content,
                "step": "intro",
                "q_index": 0,
                "score": 0,
                "total_q": len(lesson_content.get("questions", [])),
                "start_time": time.time(),
                "new_words": 0,
            }
        else:
            lesson_content = generate_lesson(lesson_def, user["current_level"], weak_words)
            # Register new vocab
            new_words = 0
            for v in lesson_def.get("vocab", []):
                db.upsert_word(user["telegram_id"], v["latin"], v["english"], lesson_id)
                new_words += 1

            session = {
                "type": "lesson",
                "lesson_id": lesson_id,
                "lesson_def": lesson_def,
                "content": lesson_content,
                "step": "passage",  # passage → grammar → questions → output → done
                "q_index": 0,
                "score": 0,
                "total_q": len(lesson_content.get("questions", [])),
                "start_time": time.time(),
                "new_words": new_words,
            }

        db.set_session(user["telegram_id"], session)
        db.update_user(user["telegram_id"], current_mode="learn")

        await deliver_lesson_step(update, context, session)

    except Exception as e:
        log.error(f"Lesson generation error: {e}", exc_info=True)
        await send(update, "⚠️ Something went wrong generating your lesson. Please try /learn again.")


async def deliver_lesson_step(update: Update, context: ContextTypes.DEFAULT_TYPE, session: dict):
    """Deliver the current step of a lesson."""
    content = session["content"]
    step = session["step"]
    tg_id = update.effective_user.id

    if step == "intro" and session["type"] == "boss":
        text = (
            f"⚔️ *BOSS REVIEW*\n\n"
            f"_{content.get('intro_text', 'The trial begins.')}_\n\n"
            f"This is a test of everything you've learned. No hints.\n\n"
            f"_Sending the passage..._"
        )
        await send(update, text)
        session["step"] = "passage"
        db.set_session(tg_id, session)
        await asyncio.sleep(1.5)
        await deliver_lesson_step(update, context, session)

    elif step == "passage":
        lesson_def = session["lesson_def"]
        title = lesson_def.get("title", "Lesson")
        scene = lesson_def.get("scene", "")
        passage = content.get("passage", "")

        text = (
            f"📜 *{title}*\n"
            f"_Scene: {scene}_\n\n"
            f"{passage}\n\n"
            f"Take your time. When you're ready, tap *Continue* to see the translation."
        )
        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton("👁️ Show translation", callback_data="lesson_show_translation"),
            InlineKeyboardButton("📚 Word glossary", callback_data="lesson_show_gloss"),
        ]])
        await send(update, text, reply_markup=keyboard)

    elif step == "translation":
        translation = content.get("passage_translation", "")
        tip = content.get("grammar_tip", "")
        examples = content.get("grammar_examples", [])

        ex_text = "\n".join(f"  • _{e}_" for e in examples)
        text = (
            f"📖 *Translation*\n\n{translation}\n\n"
            f"─────────────────\n"
            f"📐 *Grammar note*\n\n{tip}\n\n"
            f"*Examples:*\n{ex_text}"
        )
        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Got it — start quiz", callback_data="lesson_start_quiz")
        ]])
        await send(update, text, reply_markup=keyboard)

    elif step == "questions":
        q_index = session["q_index"]
        questions = content.get("questions", [])

        if q_index >= len(questions):
            # All questions done — go to output task
            session["step"] = "output"
            db.set_session(tg_id, session)
            await deliver_lesson_step(update, context, session)
            return

        q = questions[q_index]
        num = q_index + 1
        total = len(questions)
        type_labels = {
            "comprehension": "💬 Comprehension",
            "translation": "🔤 Translate",
            "fill": "📝 Fill in the blank",
            "scramble": "🔀 Unscramble",
            "produce": "⚡ Produce Latin",
        }
        label = type_labels.get(q["type"], "❓ Question")

        text = (
            f"*Question {num}/{total}* — {label}\n\n"
            f"{q['prompt']}\n\n"
            f"_Type your answer below._"
        )
        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton("💡 Hint", callback_data=f"lesson_hint_{q_index}")
        ]])
        await send(update, text, reply_markup=keyboard)

    elif step == "output":
        task = content.get("output_task", {})
        text = (
            f"⚡ *Final Output Task*\n\n"
            f"{task.get('prompt', 'Translate the following into Latin:')}\n\n"
            f"_Write your full answer below._"
        )
        await send(update, text)

    elif step == "done":
        await finish_lesson(update, context, session)


async def finish_lesson(update: Update, context: ContextTypes.DEFAULT_TYPE, session: dict):
    tg_id = update.effective_user.id
    user = get_user(update)
    lesson_def = session["lesson_def"]
    total_q = session["total_q"] or 1
    score = session["score"]
    score_pct = int((score / total_q) * 100) if total_q > 0 else 100
    is_boss = session["type"] == "boss"

    # XP
    new_streak = db.update_streak(tg_id)
    xp_earned, xp_bonuses = gam.calc_lesson_xp(score_pct, is_boss, new_streak)
    new_xp, old_xp = db.add_xp(tg_id, xp_earned)

    # Advance lesson
    next_id = cur.next_lesson_id(lesson_def["id"])
    new_level = user["current_level"]
    leveled_up = False

    # Check level up based on lesson progression
    new_lesson_level = cur.get_level_for_lesson(next_id) if next_id else user["current_level"]
    if new_lesson_level > user["current_level"]:
        new_level = new_lesson_level
        leveled_up = True

    db.record_lesson_complete(tg_id, lesson_def["id"], xp_earned, score_pct, is_boss)
    db.update_user(
        tg_id,
        current_lesson=next_id or lesson_def["id"],
        current_level=new_level,
        lessons_done=user["lessons_done"] + 1,
        current_mode="idle",
        session_data="{}"
    )

    # Unlock message
    unlock_msg = lesson_def.get("unlock_message", "")

    summary = gam.format_lesson_complete(
        lesson_def=lesson_def,
        score_pct=score_pct,
        xp_earned=xp_earned,
        xp_bonuses=xp_bonuses,
        new_xp=new_xp,
        new_streak=new_streak,
        level=new_level,
        leveled_up=leveled_up,
        new_words=session.get("new_words", 0),
    )

    if unlock_msg:
        summary = f"🔓 _{unlock_msg}_\n\n" + summary

    await send(update, summary, reply_markup=main_keyboard())


# ── /drill ─────────────────────────────────────────────────────────────────────

async def drill(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = get_user(update)
    tg_id = user["telegram_id"]

    # Prefer due words first, then random from vocab
    due = db.get_due_words(tg_id, limit=10)
    if not due:
        weak = db.get_weak_words(tg_id, limit=10)
        if not weak:
            await send(update, "📖 No vocabulary yet! Complete at least one lesson first.\n\nUse /learn to start.")
            return
        pool = weak
    else:
        pool = due

    import random
    word = random.choice(pool)

    await send(update, "⚡ _Generating drill..._")

    try:
        q = generate_drill(word)
        session = {
            "type": "drill",
            "word": word,
            "question": q,
            "start_time": time.time(),
        }
        db.set_session(tg_id, session)
        db.update_user(tg_id, current_mode="drill")

        text = (
            f"⚡ *Quick Drill*\n\n"
            f"{q['prompt']}\n\n"
            f"_Type your answer._"
        )
        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton("💡 Hint", callback_data="drill_hint"),
            InlineKeyboardButton("⏭️ Skip", callback_data="drill_skip"),
        ]])
        await send(update, text, reply_markup=keyboard)

    except Exception as e:
        log.error(f"Drill error: {e}", exc_info=True)
        await send(update, "⚠️ Error generating drill. Try /drill again.")


# ── /review ────────────────────────────────────────────────────────────────────

async def review(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = get_user(update)
    tg_id = user["telegram_id"]
    due = db.get_due_words(tg_id, limit=15)

    if not due:
        await send(
            update,
            "✅ *Nothing due for review!*\n\n"
            "All your words are fresh. Come back tomorrow or start a new lesson.\n\n"
            "Use /learn to continue.",
            reply_markup=main_keyboard()
        )
        return

    text = (
        f"🔄 *Spaced Review*\n\n"
        f"You have *{len(due)} words* due for review.\n"
        f"Let's work through them.\n\n"
        f"_First word loading..._"
    )
    session = {
        "type": "review",
        "queue": [w["latin_word"] for w in due],
        "index": 0,
        "score": 0,
        "total": len(due),
        "start_time": time.time(),
    }
    db.set_session(tg_id, session)
    db.update_user(tg_id, current_mode="review")
    await send(update, text)
    await deliver_review_card(update, context, session, due[0])


async def deliver_review_card(update, context, session, word_record):
    import random
    drills = ["recognition", "production", "fill"]
    drill_type = random.choice(drills)

    try:
        q = generate_drill(word_record, drill_type=drill_type)
    except Exception:
        q = {
            "type": "recognition",
            "prompt": f"What does *{word_record['latin_word']}* mean?",
            "answer": word_record["english_word"],
            "hint": "Think about where you first saw it."
        }

    tg_id = update.effective_user.id
    session["current_question"] = q
    session["current_word"] = word_record["latin_word"]
    db.set_session(tg_id, session)

    idx = session["index"] + 1
    total = session["total"]
    text = (
        f"🔄 *Review {idx}/{total}*\n\n"
        f"{q['prompt']}\n\n_Type your answer._"
    )
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("💡 Hint", callback_data="review_hint"),
    ]])
    await send(update, text, reply_markup=keyboard)


# ── /speak ─────────────────────────────────────────────────────────────────────

async def speak(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = get_user(update)
    tg_id = user["telegram_id"]
    lesson_id = user["current_lesson"]
    lesson_def = cur.get_lesson(lesson_id)

    # Get current lesson passage or generate a simple one
    session = db.get_session(tg_id)
    passage = None
    if session.get("content"):
        passage = session["content"].get("passage")

    if not passage:
        # Pull a sentence from a previously completed lesson's vocab
        words = db.get_weak_words(tg_id, limit=5)
        if not words:
            await send(update, "📖 Complete a lesson first to get speak prompts!")
            return
        word_list = ", ".join(w["latin_word"] for w in words[:5])
        passage = f"_Using your vocabulary: {word_list}_\n\nRead this aloud in Latin — focus on each syllable clearly.\n\n*Romani in foro ambulant. Puella aquam portat. Magister discipulos laudat.*"

    text = (
        f"🎙️ *Speak Mode*\n\n"
        f"Read the following aloud in Latin. Take it slowly — every syllable counts.\n\n"
        f"📜 {passage}\n\n"
        f"─────────────────\n"
        f"*Latin pronunciation tips:*\n"
        f"• Every vowel is pronounced. No silent letters.\n"
        f"• C is always hard (like K). G is always hard.\n"
        f"• V is pronounced like W.\n"
        f"• AE sounds like 'eye'.\n\n"
        f"When you've read it aloud, reply with what you said or type *done* to continue."
    )
    db.update_user(tg_id, current_mode="speak")
    await send(update, text)


# ── /stats ─────────────────────────────────────────────────────────────────────

async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = get_user(update)
    full_stats = db.get_full_stats(user["telegram_id"])
    text = gam.format_stats(full_stats)
    await send(update, text, reply_markup=main_keyboard())


# ── /help ──────────────────────────────────────────────────────────────────────

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "🏛️ *Via Latina — Commands*\n\n"
        "/start — Main menu\n"
        "/learn — Start or continue a lesson\n"
        "/drill — Quick vocab drill\n"
        "/review — Spaced repetition review\n"
        "/speak — Read aloud practice\n"
        "/stats — Your progress\n"
        "/help — This message\n\n"
        "_Lessons are 5–10 minutes. Do one a day for best results._\n\n"
        "💡 *Tip:* Type your answer directly — no need for special commands during lessons."
    )
    await send(update, text)


# ── Message handler (answers during lessons) ───────────────────────────────────

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = get_user(update)
    tg_id = user["telegram_id"]
    mode = user["current_mode"]
    text_in = update.message.text.strip()
    session = db.get_session(tg_id)

    if mode == "learn":
        await handle_learn_answer(update, context, session, text_in, tg_id)
    elif mode == "drill":
        await handle_drill_answer(update, context, session, text_in, tg_id)
    elif mode == "review":
        await handle_review_answer(update, context, session, text_in, tg_id)
    elif mode == "speak":
        # Any response moves them forward
        if text_in.lower() in ("done", "ok", "next", "✓"):
            await send(update, "✅ _Great work!_ Spoken Latin builds the ear.\n\nUse /learn to continue your lesson or /drill for more practice.", reply_markup=main_keyboard())
        else:
            await send(update, f"🎙️ _Good — you read:_\n\n\"{text_in}\"\n\nKeep practicing the pronunciation. Say it 3 times and then type *done*.")
        db.update_user(tg_id, current_mode="idle")
    else:
        await send(update, "_Not sure what you mean! Use the menu or a command._", reply_markup=main_keyboard())


async def handle_learn_answer(update, context, session, text_in, tg_id):
    step = session.get("step")
    content = session.get("content", {})
    lesson_def = session.get("lesson_def", {})

    if step == "questions":
        q_index = session["q_index"]
        questions = content.get("questions", [])
        if q_index >= len(questions):
            session["step"] = "output"
            db.set_session(tg_id, session)
            await deliver_lesson_step(update, context, session)
            return

        q = questions[q_index]
        start = time.time()
        result = check_answer(q, text_in, lesson_def.get("grammar_focus", ""))
        ms = int((time.time() - start) * 1000)

        # Update SRS for words in the question
        if "latin_word" in q.get("prompt", "").lower():
            pass  # handled separately

        if result["correct"]:
            session["score"] += 1
            feedback = f"✅ *Correct!*\n\n_{result.get('feedback', 'Well done.')}_"
        else:
            feedback = (
                f"❌ *Not quite.*\n\n"
                f"Your answer: _{text_in}_\n"
                f"Correct: *{result.get('correct_form', q['answer'])}*\n\n"
                f"_{result.get('feedback', '')}_"
            )
            # Record grammar miss if pattern known
            if lesson_def.get("grammar_focus"):
                db.record_grammar_miss(tg_id, lesson_def["grammar_focus"])

        session["q_index"] += 1

        # Is this the last question?
        if session["q_index"] >= len(questions):
            feedback += "\n\n_Last question done. Now for the output task..._"
            session["step"] = "output"

        db.set_session(tg_id, session)
        await send(update, feedback)

        if session["step"] == "output":
            await asyncio.sleep(1.5)
            await deliver_lesson_step(update, context, session)

    elif step == "output":
        # Check output task
        task = content.get("output_task", {})
        result = check_answer(
            {"type": "produce", "prompt": task.get("prompt", ""), "answer": task.get("sample_answer", "")},
            text_in,
            lesson_def.get("grammar_focus", "")
        )

        if result["correct"]:
            session["score"] += 1
            feedback = f"⚡ *Output task — Correct!*\n\n_{result.get('feedback', 'Excellent Latin!')}_"
        else:
            sample = task.get("sample_answer", "")
            feedback = (
                f"📝 *Good effort!*\n\n"
                f"Your answer: _{text_in}_\n"
                f"Sample answer: *{sample}*\n\n"
                f"_{result.get('feedback', 'Latin allows variations — keep practicing.')}_"
            )

        session["step"] = "done"
        session["total_q"] = (session.get("total_q") or 0) + 1
        db.set_session(tg_id, session)
        await send(update, feedback)
        await asyncio.sleep(1.5)
        await finish_lesson(update, context, session)

    else:
        await send(update, "_Tap Continue to proceed with your lesson._")


async def handle_drill_answer(update, context, session, text_in, tg_id):
    q = session.get("question", {})
    word = session.get("word", {})

    start_time = session.get("start_time", time.time())
    ms = int((time.time() - start_time) * 1000)

    result = check_answer(q, text_in, "")
    db.record_answer(tg_id, word.get("latin_word", ""), result["correct"], ms)

    if result["correct"]:
        text = f"✅ *Correct!* _{result.get('feedback', 'Good recall.')}_\n\n/drill for another | /learn to continue"
    else:
        text = (
            f"❌ *Not quite.*\n"
            f"Answer: *{result.get('correct_form', q.get('answer', ''))}*\n"
            f"_{result.get('feedback', '')}_\n\n/drill for another | /learn to continue"
        )

    db.update_user(tg_id, current_mode="idle")
    db.set_session(tg_id, {})
    await send(update, text, reply_markup=main_keyboard())


async def handle_review_answer(update, context, session, text_in, tg_id):
    q = session.get("current_question", {})
    latin = session.get("current_word", "")
    start_time = session.get("start_time", time.time())
    ms = int((time.time() - start_time) * 1000)

    result = check_answer(q, text_in, "")
    db.record_answer(tg_id, latin, result["correct"], ms)

    if result["correct"]:
        session["score"] += 1
        fb = f"✅ *Correct!* _{result.get('feedback', '')}_"
    else:
        fb = f"❌ *{result.get('correct_form', q.get('answer', ''))}*\n_{result.get('feedback', '')}_"

    session["index"] += 1
    idx = session["index"]
    total = session["total"]
    queue = session.get("queue", [])

    await send(update, fb)

    if idx >= total:
        # Review done
        score_pct = int((session["score"] / total) * 100) if total > 0 else 0
        text = (
            f"🔄 *Review complete!*\n\n"
            f"Score: *{score_pct}%* ({session['score']}/{total} correct)\n\n"
            f"{'_Great work — your recall is sharp._' if score_pct >= 70 else '_Keep reviewing — repetition is the key._'}"
        )
        db.update_user(tg_id, current_mode="idle")
        db.set_session(tg_id, {})
        await send(update, text, reply_markup=main_keyboard())
    else:
        db.set_session(tg_id, session)
        # Get next word record
        next_latin = queue[idx]
        from db.manager import get_conn
        with get_conn() as conn:
            row = conn.execute(
                "SELECT * FROM word_records WHERE telegram_id=? AND latin_word=?",
                (tg_id, next_latin)
            ).fetchone()
        if row:
            import sqlite3
            word_record = dict(row)
            await asyncio.sleep(0.8)
            await deliver_review_card(update, context, session, word_record)


# ── Callback query handler ────────────────────────────────────────────────────

async def button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data
    tg_id = update.effective_user.id
    user = get_user(update)
    session = db.get_session(tg_id)

    if data == "cmd_learn":
        await learn(update, context)
    elif data == "cmd_drill":
        await drill(update, context)
    elif data == "cmd_speak":
        await speak(update, context)
    elif data == "cmd_review":
        await review(update, context)
    elif data == "cmd_stats":
        await stats(update, context)

    elif data == "lesson_show_translation":
        session["step"] = "translation"
        db.set_session(tg_id, session)
        await deliver_lesson_step(update, context, session)

    elif data == "lesson_show_gloss":
        gloss = session.get("content", {}).get("gloss", {})
        if gloss:
            lines = [f"• *{lat}* — {eng}" for lat, eng in list(gloss.items())[:15]]
            text = "📚 *Word Glossary*\n\n" + "\n".join(lines)
        else:
            text = "No glossary available."
        await query.answer()
        await query.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)

    elif data == "lesson_start_quiz":
        session["step"] = "questions"
        session["q_index"] = 0
        db.set_session(tg_id, session)
        await deliver_lesson_step(update, context, session)

    elif data.startswith("lesson_hint_"):
        q_index = int(data.split("_")[-1])
        questions = session.get("content", {}).get("questions", [])
        if q_index < len(questions):
            hint = questions[q_index].get("hint", "No hint available.")
            await query.answer(f"💡 {hint}", show_alert=True)
        else:
            await query.answer("No hint available.")

    elif data == "drill_hint":
        q = session.get("question", {})
        await query.answer(f"💡 {q.get('hint', 'No hint available.')}", show_alert=True)

    elif data == "drill_skip":
        word = session.get("word", {})
        db.record_answer(tg_id, word.get("latin_word", ""), False, 0)
        db.update_user(tg_id, current_mode="idle")
        db.set_session(tg_id, {})
        await query.answer("Skipped — marked for review.")
        await send(update, f"⏭️ Skipped. *{word.get('latin_word', '')}* = _{word.get('english_word', '')}_\n\n/drill for another", reply_markup=main_keyboard())

    elif data == "review_hint":
        q = session.get("current_question", {})
        await query.answer(f"💡 {q.get('hint', 'No hint available.')}", show_alert=True)


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    db.init_db()

    token = os.getenv("TELEGRAM_TOKEN")
    if not token:
        raise ValueError("TELEGRAM_TOKEN not set in environment")

    app = Application.builder().token(token).build()

    # Commands
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("learn", learn))
    app.add_handler(CommandHandler("drill", drill))
    app.add_handler(CommandHandler("review", review))
    app.add_handler(CommandHandler("speak", speak))
    app.add_handler(CommandHandler("stats", stats))
    app.add_handler(CommandHandler("help", help_cmd))

    # Buttons
    app.add_handler(CallbackQueryHandler(button))

    # Text answers
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    log.info("🏛️ Via Latina bot starting...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
