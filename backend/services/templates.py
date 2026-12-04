"""Story templates (roadmap #6, after OpenArt's template gallery): one click fills the Create form with a proven prompt
structure, channel, mode, length and look. The owner types only the topic; {topic} is replaced in the prompt.

A template never charges or renders by itself — it is a pre-filled CreateBody. The story records which template made it
(story.template) so the dashboard can compare how templates perform.
"""

TEMPLATES = [
    {"id": "puranic_legend", "name": "Puranic legend", "emoji": "🔱", "channel_key": "mythology", "mode": "clip",
     "clip_coverage": "mix", "length_seconds": 90, "render": {"captions": "karaoke", "music": "auto"},
     "topic_hint": "e.g. Dhundhumar — King Kuvalashva slays the demon Dhundhu",
     "blurb": "Dramatic devotional Short: hook question, the conflict, the turning point, the divine climax, the lesson.",
     "prompt": ("{topic}. Tell this Puranic legend faithfully to the scriptures as a gripping devotional Short: open with a "
                "shocking question or image, introduce every key character by name, build the conflict, show the turning "
                "point and the climax vividly, and end with the lesson in one line and a call to follow. Vary the camera: "
                "a wide establishing shot, close-ups for emotion, a low-angle shot for the divine climax.")},
    {"id": "kids_moral", "name": "Kids moral fable", "emoji": "🦊", "channel_key": "vt-kids_fables", "mode": "storyboard",
     "length_seconds": 60, "render": {"captions": "karaoke", "music": "auto"},
     "topic_hint": "e.g. The clever crow and the pitcher",
     "blurb": "Gentle Panchatantra-style fable for ages 5-9 with a clear moral and friendly animal characters.",
     "prompt": ("{topic}. A gentle, funny fable for children aged 5-9: friendly animal characters with distinct colours, "
                "simple words, one problem, one clever solution, no scary images, and a one-line moral at the end.")},
    {"id": "folk_mystery", "name": "Folk mystery", "emoji": "🏮", "channel_key": "folk_ghost", "mode": "clip",
     "clip_coverage": "mix", "length_seconds": 90, "render": {"captions": "karaoke", "music": "auto"},
     "topic_hint": "e.g. The Brahmadaitya of the banyan tree",
     "blurb": "Thakurmar Jhuli-style village mystery: eerie build-up, a twist, a warm resolution.",
     "prompt": ("{topic}. A Bengali folk mystery in the Thakurmar Jhuli tradition: a village at dusk, an eerie sign, rising "
                "suspense, a surprising twist about who the spirit really is, and a warm, wise resolution. Spooky but never gory.")},
    {"id": "deity_facts", "name": "5 facts about…", "emoji": "✨", "channel_key": "mythology", "mode": "storyboard",
     "length_seconds": 60, "render": {"captions": "karaoke", "music": "auto"},
     "topic_hint": "e.g. Lord Ganesha",
     "blurb": "List-style Short: five lesser-known, scripture-sourced facts with a striking image each.",
     "prompt": ("Five lesser-known facts about {topic}, each from a named scripture (Purana, Itihasa or Upanishad). Open with "
                "\"Did you know…\", one fact per scene with a striking image, end with a question that invites comments.")},
    {"id": "news_explainer", "name": "News explainer", "emoji": "📰", "channel_key": "public_interest", "mode": "stock",
     "length_seconds": 45, "render": {"captions": "karaoke", "music": "auto"},
     "topic_hint": "e.g. What the new UPI rules mean for you",
     "blurb": "45-second explainer on real stock footage: what happened, why it matters, what to do.",
     "prompt": ("{topic}. A neutral 45-second public-interest explainer: what happened in one line, why it matters to an "
                "ordinary person, two concrete facts with numbers, and what the viewer should do next. No speculation.")},
    {"id": "life_lesson", "name": "Motivational story", "emoji": "🔥", "channel_key": "vt-motivational", "mode": "storyboard",
     "length_seconds": 60, "render": {"captions": "karaoke", "music": "auto"},
     "topic_hint": "e.g. The farmer who planted mango trees he would never eat from",
     "blurb": "Short parable with an emotional turn and a punchy takeaway line.",
     "prompt": ("{topic}. A short motivational parable: a relatable struggle, a moment of doubt, an unexpected turn, and a "
                "punchy one-line takeaway the viewer will remember. Emotional, cinematic, hopeful.")},
    {"id": "series_episode", "name": "Series episode", "emoji": "🎬", "channel_key": "mythology", "mode": "clip",
     "clip_coverage": "mix", "length_seconds": 90, "render": {"captions": "karaoke", "music": "auto"},
     "topic_hint": "e.g. Episode 3: Hanuman reaches Lanka",
     "blurb": "Next episode of a series — pick the recurring cast from your character library so they look the same.",
     "prompt": ("{topic}. One episode of an ongoing series: open with a 1-line recap hook, advance the story with the same "
                "recurring characters, end on a cliff-hanger that makes the viewer want the next episode."),
     "use_library": True},
    {"id": "festival_greeting", "name": "Festival greeting", "emoji": "🪔", "channel_key": "mythology", "mode": "clip",
     "clip_coverage": "full", "length_seconds": 30, "render": {"captions": "karaoke", "music": "auto"},
     "topic_hint": "e.g. Diwali — Rama returns to Ayodhya",
     "blurb": "30-second animated greeting: the legend behind the festival in three beautiful scenes and a blessing.",
     "prompt": ("{topic}. A 30-second festival greeting: the legend behind the festival in three luminous scenes, then a warm "
                "blessing to the viewer and their family. Joyful, colourful, devotional.")},
]
# Ages of India episode (owner-approved plan 2026-11-21, claude.ai/artifact/AtVEXQpUTidTj3XqceaHAU, sections 2, 4, 5)
TEMPLATES.append(
    {"id": "history_episode", "name": "History episode (Ages of India)", "emoji": "🏛", "channel_key": "vt-history_documentary",
     "mode": "clip", "clip_coverage": "mix", "length_seconds": 720, "render": {"captions": "karaoke", "music": "auto"},
     "topic_hint": "e.g. Vijayanagara: the richest city on Earth and its six-month fall",
     "blurb": "10-14 minute English history episode from a cited facts sheet: cold open, map and dates, three acts, legacy.",
     "prompt": (
         "{topic}. An English history documentary episode of about 12 minutes for Indian and world viewers, told like a "
         "film and checked like a textbook.\n"
         "STRUCTURE: (1) 0:00-0:20 cold open — the most dramatic moment or paradox, present tense, no greeting, no "
         "channel name, no 'subscribe'; (2) 0:20-0:40 the promise — what the viewer will understand by the end; "
         "(3) 0:40-2:00 where and when — the place, the date, the 2-4 main people with their roles; (4) 2:00-5:00 act "
         "one, the rise, ending on an open question; (5) 5:00-8:30 act two, the conflict, a re-hook about every 90 "
         "seconds; (6) 8:30-10:30 act three, the turning point (most vivid scenes); (7) 10:30-11:40 legacy — what it "
         "changed, what survives today, one surprising fact; (8) 11:40-12:00 one line pointing to the next episode.\n"
         "FACTS: use ONLY the facts in the FACTS SHEET below; every scene names the fact ids it relies on (e.g. "
         "[F3, F7]); legends are introduced as 'According to legend…', disputed points as disputed. Never invent a date, "
         "number, name or quotation.\n"
         "STYLE: spoken English, sentences of at most 22 words, active voice, dates spoken naturally ('fifteen "
         "sixty-five'), scenes of 6-10 seconds; no filler ('in this video', 'let's dive in').\n"
         "RULES: no communal framing and no modern political commentary; battles shown as armies, smoke and aftermath, "
         "never gore; prophets, Sikh Gurus and deities are never drawn as people (symbols, architecture or text instead)."
     )})
BY_ID = {t["id"]: t for t in TEMPLATES}


def fill(template_id: str, topic: str) -> str:
    t = BY_ID.get(template_id)
    return t["prompt"].replace("{topic}", topic.strip()) if t else topic
