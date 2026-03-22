"""
skill/lesson_generator.py — Calls Claude API to generate lesson content.
This is the core of the Latin skill. The curriculum defines WHAT to teach;
Claude generates HOW it appears in context every time.
"""

import json
import os
import re
import httpx
from typing import Optional

ANTHROPIC_API_URL = "https://api.anthropic.com/v1/messages"
MODEL = "claude-sonnet-4-20250514"


def _call_claude(system: str, user: str, max_tokens: int = 1500) -> str:
    """Raw API call. Returns text response."""
    api_key = os.getenv("ANTHROPIC_API_KEY", "")
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    payload = {
        "model": MODEL,
        "max_tokens": max_tokens,
        "system": system,
        "messages": [{"role": "user", "content": user}],
    }
    resp = httpx.post(ANTHROPIC_API_URL, json=payload, headers=headers, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    return data["content"][0]["text"]


def _json_from_response(text: str) -> dict:
    """Extract JSON from Claude's response, stripping markdown fences."""
    text = re.sub(r"```(?:json)?\s*", "", text).strip().rstrip("`").strip()
    return json.loads(text)


# ── Lesson generation ──────────────────────────────────────────────────────────

LESSON_SYSTEM = """You are a Latin language teacher building a micro-lesson for a Telegram bot.
You generate story-based, comprehensible-input lessons following these rules:
- Lessons are set in ancient Rome. The scene is vivid and brief.
- New vocabulary appears NATURALLY inside the story — never as a list first.
- Grammar is embedded and explained after the story, not before.
- Questions test recognition and recall, not trivia.
- Output task forces the learner to PRODUCE Latin.
- Language is plain English for explanations. Latin is simple and classical.
- Keep everything tight — this is a 5-10 minute mobile lesson.
You MUST return valid JSON only. No markdown, no preamble, just the JSON object."""

def generate_lesson(lesson_def: dict, user_level: int, weak_words: list[str] = None) -> dict:
    """
    Generate a full lesson from a curriculum lesson definition.
    Returns a structured dict the bot can walk through step by step.
    
    Returns:
    {
        "passage": "Short Latin story paragraph (4-6 sentences)",
        "passage_translation": "Word-for-word translation",
        "gloss": {"latin_word": "english meaning", ...},
        "grammar_tip": "Plain English explanation of the grammar focus",
        "grammar_examples": ["example 1", "example 2", "example 3"],
        "questions": [
            {"type": "comprehension|translation|fill|scramble|produce",
             "prompt": "...", "answer": "...", "hint": "..."},
            ...  (5 questions)
        ],
        "output_task": {"prompt": "...", "sample_answer": "...", "accept_variations": true}
    }
    """
    weak_note = ""
    if weak_words:
        weak_note = f"\nThe learner struggles with: {', '.join(weak_words[:3])}. Weave these into the passage if natural."

    vocab_list = [f"{v['latin']} ({v['english']})" for v in lesson_def.get("vocab", [])]

    prompt = f"""Generate a Latin micro-lesson with these parameters:

SCENE: {lesson_def['scene']}
GRAMMAR FOCUS: {lesson_def['grammar_focus']}
GRAMMAR EXPLANATION TO EMBED: {lesson_def['grammar_explanation']}
VOCABULARY TO INTRODUCE: {', '.join(vocab_list)}
LEARNER LEVEL: {user_level} (1=beginner, 3=intermediate){weak_note}

Return ONLY this JSON structure (no markdown, no preamble):
{{
  "passage": "4-6 sentence Latin story set in the scene. Use ALL vocab words naturally. Keep sentences short and clear.",
  "passage_translation": "Sentence-by-sentence English translation of the passage.",
  "gloss": {{"each_latin_word": "english meaning"}},
  "grammar_tip": "2-3 sentence plain English explanation of the grammar focus, tied to a specific sentence from the passage.",
  "grammar_examples": ["Latin example 1 — English meaning", "Latin example 2 — English meaning", "Latin example 3 — English meaning"],
  "questions": [
    {{"type": "comprehension", "prompt": "Question about the passage in English", "answer": "...", "hint": "..."}},
    {{"type": "translation", "prompt": "Translate this Latin sentence from the passage: '...'", "answer": "...", "hint": "Think about the verb ending..."}},
    {{"type": "fill", "prompt": "Fill in the blank: Puella ___ (walk) ad forum.", "answer": "ambulat", "hint": "Present tense, 3rd person singular"}},
    {{"type": "scramble", "prompt": "Put these words in a correct Latin order: [est / in / Roma / magna]", "answer": "Roma magna est. (or: Magna est Roma.)", "hint": "Latin word order is flexible but verb often comes last"}},
    {{"type": "produce", "prompt": "Say in Latin: The teacher praises the student.", "answer": "Magister discipulum laudat.", "hint": "Who is the subject (nominative)? Who receives the action (accusative)?"}}
  ],
  "output_task": {{
    "prompt": "Translate this short English paragraph into Latin using today's words: [2-3 simple English sentences]",
    "sample_answer": "The Latin translation.",
    "accept_variations": true
  }}
}}"""

    raw = _call_claude(LESSON_SYSTEM, prompt, max_tokens=2000)
    return _json_from_response(raw)


# ── Boss review generation ─────────────────────────────────────────────────────

BOSS_SYSTEM = """You are generating a BOSS REVIEW lesson for a Latin Telegram bot.
Boss reviews are harder than normal lessons. They mix everything learned so far.
The tone is dramatic — the learner is being tested by Rome itself.
Return valid JSON only."""

def generate_boss_review(lessons_covered: list[dict], weak_words: list[str], weak_patterns: list[str]) -> dict:
    """Generate a boss review that hits the learner's weak points."""
    grammar_list = [l["grammar_focus"] for l in lessons_covered if not l.get("is_boss")]
    vocab_sample = []
    for l in lessons_covered:
        vocab_sample.extend([v["latin"] for v in l.get("vocab", [])])

    prompt = f"""Generate a BOSS REVIEW Latin lesson.

GRAMMAR PATTERNS TO TEST: {', '.join(grammar_list)}
VOCABULARY POOL (pick 8-10): {', '.join(vocab_sample[:30])}
LEARNER'S WEAK WORDS: {', '.join(weak_words[:5]) or 'none identified yet'}
LEARNER'S WEAK GRAMMAR: {', '.join(weak_patterns[:3]) or 'none identified yet'}

The boss review should:
- Open with a dramatic scene (Roman trial, battle, speech in the Senate)
- Use 8 questions mixing all grammar patterns
- Be noticeably harder than regular lessons
- End with a challenging output task

Return ONLY this JSON:
{{
  "intro_text": "Dramatic 2-sentence setup for the boss fight scene",
  "passage": "Longer Latin passage (6-8 sentences) mixing all grammar patterns",
  "passage_translation": "Full English translation",
  "gloss": {{"latin": "english"}},
  "questions": [
    {{"type": "...", "prompt": "...", "answer": "...", "hint": "...", "grammar_tag": "which pattern this tests"}}
    // 8 questions total, varied types
  ],
  "output_task": {{
    "prompt": "Challenging translation task",
    "sample_answer": "...",
    "accept_variations": true
  }},
  "boss_flavor": "Short dramatic remark if they succeed (e.g. 'The Senate applauds. You have spoken like a Roman.')"
}}"""

    raw = _call_claude(BOSS_SYSTEM, prompt, max_tokens=2500)
    return _json_from_response(raw)


# ── Answer checking ────────────────────────────────────────────────────────────

CHECK_SYSTEM = """You are checking a Latin learner's answer. Be generous with correct variations in word order
(Latin is flexible). Accept minor spelling variants. Reject wrong grammar endings or wrong words.
Return JSON only: {"correct": true/false, "feedback": "brief encouraging feedback", "correct_form": "the best answer"}"""

def check_answer(question: dict, user_answer: str, grammar_focus: str) -> dict:
    """Use Claude to intelligently check a learner's Latin answer."""
    prompt = f"""Question type: {question['type']}
Question: {question['prompt']}
Expected answer: {question['answer']}
Grammar being tested: {grammar_focus}
Learner's answer: {user_answer}

Is the learner correct? Consider Latin word order flexibility and minor variants."""

    raw = _call_claude(CHECK_SYSTEM, prompt, max_tokens=200)
    try:
        return _json_from_response(raw)
    except Exception:
        # Fallback: simple string comparison
        correct = user_answer.strip().lower() == question["answer"].strip().lower()
        return {
            "correct": correct,
            "feedback": "Correct!" if correct else f"Not quite. The answer is: {question['answer']}",
            "correct_form": question["answer"]
        }


# ── Drill generation ───────────────────────────────────────────────────────────

DRILL_SYSTEM = """You generate fast Latin drill questions for a Telegram bot.
Each drill is a single rapid-fire question. Return JSON only."""

def generate_drill(word_record: dict, drill_type: str = "auto") -> dict:
    """
    Generate a drill question for a specific word from the user's vocabulary.
    drill_type: "recognition" | "production" | "fill" | "auto"
    """
    if drill_type == "auto":
        # Harder drills for words seen more often
        seen = word_record.get("times_seen", 0)
        if seen < 3:
            drill_type = "recognition"
        elif seen < 7:
            drill_type = "fill"
        else:
            drill_type = "production"

    prompt = f"""Generate a single drill question for this Latin word:
Latin: {word_record['latin_word']}
English: {word_record['english_word']}
Times seen: {word_record.get('times_seen', 0)}
Drill type: {drill_type}

Return JSON:
{{
  "type": "{drill_type}",
  "prompt": "The question prompt",
  "answer": "The expected answer",
  "hint": "A short hint"
}}"""

    raw = _call_claude(DRILL_SYSTEM, prompt, max_tokens=300)
    try:
        return _json_from_response(raw)
    except Exception:
        # Fallback drill
        return {
            "type": "recognition",
            "prompt": f"What does '{word_record['latin_word']}' mean?",
            "answer": word_record["english_word"],
            "hint": "Think about the context you first saw it in."
        }
