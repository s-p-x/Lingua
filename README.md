# 🏛️ Via Latina — Latin Learning Telegram Bot

A story-based Latin learning bot built on comprehensible input, spaced repetition, and adaptive recall. Integrated with OpenClaw as a registered skill.

---

## Architecture

```
OpenClaw (registers skill)
    └── Latin Learning Skill (lesson engine, SRS, progress)
            └── Telegram Bot (user-facing, real-time)
```

The bot is fully self-contained. OpenClaw registers it as a skill and can receive progress summaries, but the bot runs independently — no round-trips through OpenClaw during lessons.

---

## Project Structure

```
latin-bot/
├── curriculum/
│   └── curriculum.json        # Full lesson progression (vocab, grammar, scenes)
├── db/
│   ├── schema.sql             # SQLite schema
│   └── manager.py             # All DB operations
├── skill/
│   ├── curriculum.py          # Curriculum loader + progression logic
│   ├── lesson_generator.py    # Claude API calls (lesson/drill/check generation)
│   └── gamification.py        # XP, streaks, levels, formatting
├── bot/
│   └── main.py                # Telegram bot (all handlers + conversation flow)
├── requirements.txt
├── .env.example
└── README.md
```

---

## Setup

### 1. Prerequisites
- Python 3.11+
- A Telegram bot token from [@BotFather](https://t.me/BotFather)
- An Anthropic API key from [console.anthropic.com](https://console.anthropic.com)

### 2. Install dependencies
```bash
cd latin-bot
pip install -r requirements.txt
```

### 3. Configure environment
```bash
cp .env.example .env
# Edit .env with your tokens
```

### 4. Run the bot
```bash
# Load env vars and start
export $(cat .env | xargs)
python -m bot.main
```

The database initializes automatically on first run.

---

## How It Works

### Learning System

Every lesson follows this loop:

```
Story scene → Translation reveal → Grammar note → Quiz (5 questions) → Output task → XP summary
```

**The curriculum JSON** defines:
- Which vocab words to introduce (frequency-ordered)
- Which grammar concept to focus on
- Which scene to set the story in
- The lesson title and unlock message

**Claude generates** (fresh each time):
- The actual Latin story passage
- Natural gloss/translation
- Grammar explanation tied to the passage
- 5 varied questions (comprehension, translation, fill-in, unscramble, produce)
- A final output task

This means the same lesson definition never produces exactly the same lesson twice — the story varies, keeping it fresh on review.

### Four Modes

| Mode | What it does |
|------|-------------|
| **Learn** | New story lesson, 5–10 min, one grammar concept |
| **Drill** | Single rapid-fire vocab question, adaptive difficulty |
| **Speak** | Read-aloud prompts with pronunciation guidance |
| **Review** | Spaced repetition — due words from SRS queue |

### Spaced Repetition (SRS)

Every word has:
- `times_seen`, `times_correct`, `times_missed`
- `ease_factor` (SM2-style, starts at 2.5)
- `interval_days` (1 → 3 → 7 → 14 → 30 days on correct answers)
- `next_review` timestamp

Missed words: interval resets to 0, ease drops by 0.2.
Correct words: interval multiplies by ease factor, ease rises by 0.1.

The Review mode surfaces the most overdue and most-missed words first.

### Adaptive Difficulty

The lesson generator receives:
- Current user level (1–10)
- Their top 3 weak words (by miss rate)
- Their weak grammar patterns

Weak words are woven into the story when natural. Boss reviews specifically target weak patterns.

### Gamification

| Event | XP |
|-------|----|
| Lesson complete | +20 |
| Boss complete | +50 |
| Perfect score | +15 bonus |
| 3-day streak | +10 bonus |
| 7-day streak | +25 bonus |
| 30-day streak | +75 bonus |

Level titles (1–10):
1. Tiro — The Newcomer
2. Hospes — The Guest
3. Civis — The Citizen
4. Scholasticus — The Scholar
5. Orator — The Speaker
6. Philosophus — The Philosopher
7. Senator — Voice of Rome
8. Consul — Leader of Men
9. Imperator — Commander of Legions
10. Pontifex Maximus — Keeper of the Sacred

Boss reviews trigger every 5 lessons. They're harder, award more XP, and use dramatic Roman scene-setting.

---

## Curriculum Design

Lessons follow frequency-first Latin:
1. Core vocab (sum/es/est, basic nouns)
2. Simple sentence structure (nominative + verb)
3. Direct objects (accusative)
4. Location (ablative + prepositions)
5. Present tense verb conjugations
6. Adjective agreement
7. Common prepositions + adverbs
8. Dative (indirect objects)
9. Perfect tense
10. Boss review
11. Possessives + adjective agreement
12. Motion (ad + accusative)
13. Subjunctive introduction
14. Ablative absolute
15. (Continues...)

Story settings cycle through: market, home, forum, school, temple, army camp, road, dinner party, baths, senate, port, farm.

---

## Extending the Curriculum

Add lessons to `curriculum/curriculum.json` following the existing structure:

```json
{
  "id": "L2-3",
  "title": "Lesson display name",
  "scene": "story setting",
  "grammar_focus": "what grammar concept",
  "grammar_explanation": "plain English explanation for Claude to embed",
  "vocab": [
    {"latin": "word", "english": "meaning", "frequency": 2}
  ],
  "unlock_message": "Message shown when lesson is completed"
}
```

For boss lessons, add `"is_boss": true` and leave `vocab` empty.

---

## OpenClaw Integration

To register this as an OpenClaw skill, add a webhook or polling endpoint that:
1. Receives progress events from the bot (lesson complete, level up, streak)
2. Can query user stats via `db.manager.get_full_stats(telegram_id)`

The bot doesn't depend on OpenClaw — it's entirely standalone. OpenClaw just reads from it.

---

## Environment Variables

| Variable | Description |
|----------|-------------|
| `TELEGRAM_TOKEN` | Bot token from @BotFather |
| `ANTHROPIC_API_KEY` | Anthropic API key |
| `DB_PATH` | Path to SQLite database file (default: `latin_bot.db`) |

---

## Running in Production

For a VPS deployment:

```bash
# systemd service (recommended)
# Create /etc/systemd/system/via-latina.service:

[Unit]
Description=Via Latina Telegram Bot
After=network.target

[Service]
WorkingDirectory=/opt/latin-bot
EnvironmentFile=/opt/latin-bot/.env
ExecStart=/usr/bin/python3 -m bot.main
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable via-latina
sudo systemctl start via-latina
sudo journalctl -u via-latina -f
```

---

## What to build next

- **Audio**: Use ElevenLabs or gTTS to generate audio for passages (Speak mode)
- **Images**: Generate scene images with DALL-E for lesson openings
- **Leaderboard**: Optional shared XP board among friends
- **OpenClaw webhook**: POST progress events back to OpenClaw on lesson complete
- **More curriculum**: Extend to 50+ lessons covering all major Latin grammar
- **User settings**: Let users set daily reminder time, lesson length preference

---

*Omnia vincit amor. Et nos cedamus amori. — Vergil*
