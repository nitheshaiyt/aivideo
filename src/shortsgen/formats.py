"""Video formats (content variety). Each format adds prompt rules + a validator; 'beat' fields on scenes drive the
special animated scenes (quiz question/reveal, myth/fact stamps, top-N rank slams).

Rotation: weighted random per mode from settings.formats, never the same format twice in a row, and the format is
stored in history so the channel keeps a mix."""
from __future__ import annotations

import random

ROLES_SPEAKING = ["narrator", "scientist", "explorer", "kid", "astronaut", "diver", "doctor", "engineer",
                  "king", "pharaoh", "roman", "knight", "pirate", "caveman", "viking"]

FORMATS = {
    "standard": {"modes": ("short", "long"), "label": "Facts", "rules": ""},
    "quiz": {
        "modes": ("short",), "label": "Quiz",
        "rules": """FORMAT = QUIZ SHORT ("Can you guess?"). Scene 1 is a hook challenging the viewer ("Only 1 in 10 people get all 3 right!").
Then exactly 3 questions about the topic. For EACH question:
  - one scene with "beat": "question", "question": "<= 12 words", "options": ["2-3 word option", "...", "..."] (exactly 3), "answer": index 0-2 of the correct option.
    Its narration reads the question and the three options (A, B or C) and ENDS with "Three, two, one!".
  - the next scene with "beat": "reveal", "explain": "<= 7 word reason", narration starts "It's <letter>, <answer>!" and gives the reason.
  - optionally one more normal scene with a surprising follow-up fact.
Last scene: ask how many they got right and end with "Tell me in the comments!".""",
    },
    "myth_fact": {
        "modes": ("short", "long"), "label": "Myth vs Fact",
        "rules": """FORMAT = MYTH VS FACT. After the hook, present 4-5 popular claims about the topic, a mix of myths and surprising facts.
For EACH claim: one scene with "beat": "myth" or "beat": "fact", "claim": "<= 10 words, the claim as people say it",
"truth": "<= 8 words, the real story". Narration: "Myth or fact: <claim>?" then a short pause sentence, then the verdict word
alone ("Myth!" or "Fact!") and a one-line explanation. Then 0-1 normal scene with the evidence. Never mock people; be factual.""",
        "long_rules": """FORMAT = MYTH VS FACT. Every section is ONE popular claim; heading = the claim (<= 8 words). The first scene of
each section has "beat": "myth" or "fact", "claim", "truth" as described; the remaining scenes explain the evidence.""",
    },
    "top_list": {
        "modes": ("short", "long"), "label": "Top N",
        "rules": """FORMAT = TOP 5 COUNTDOWN. After the hook ("Number 1 will blow your mind"), count down 5 items from #5 to #1, most
amazing last. For EACH item: one scene with "beat": "rank", "rank": 5..1, "of": 5, "title": "<= 5 word item name",
narration starts "Number <rank>: <item>!"; then 1-2 normal scenes with the fact. Keep #1 genuinely the best.""",
        "long_rules": """FORMAT = TOP-N COUNTDOWN (N = the number of sections, title it "Top N ..."). One section per item, counting
down from #N to #1 (most amazing last). Section heading = "#<rank> <item name>". The first scene of each section has "beat": "rank", "rank": <n>,
"of": <total>, "title": "<= 5 word item name" and narration starting "Number <n>: ..."; the rest explain it.""",
    },
    "what_if": {
        "modes": ("short", "long"), "label": "What If",
        "rules": """FORMAT = WHAT IF scenario. Hook asks the question ("What if the Moon disappeared tonight?"). Then walk through
what science says would happen as a timeline ("In the first second...", "After one day...", "A year later..."),
each step one or two scenes, clearly separating established science from speculation ("scientists think").""",
    },
    "versus": {
        "modes": ("short",), "label": "Versus",
        "rules": """FORMAT = VERSUS. Compare two things head to head (size, speed, strength, age...) in 3-4 rounds; each round has a
clear winner with a real number; end with an overall winner and ask viewers who they would pick.""",
    },
}


def pick_format(settings: dict, history: dict, mode: str, forced: str | None = None, seed=None) -> str:
    if forced and forced in FORMATS and mode in FORMATS[forced]["modes"]:
        return forced
    weights = (settings.get("formats", {}) or {}).get(mode) or {"standard": 1}
    weights = {k: float(v) for k, v in weights.items() if k in FORMATS and mode in FORMATS[k]["modes"] and float(v) > 0}
    if not weights:
        return "standard"
    last = next((v.get("format") for v in reversed(history.get("videos", [])) if v.get("mode") == mode), None)
    if len(weights) > 1 and last in weights:
        weights.pop(last)
    rng = random.Random(seed)
    ks = list(weights)
    return rng.choices(ks, [weights[k] for k in ks])[0]


def rules(fmt: str, mode: str) -> str:
    f = FORMATS.get(fmt) or FORMATS["standard"]
    r = f.get("long_rules") if mode == "long" and f.get("long_rules") else f.get("rules", "")
    return ("\n" + r + "\n") if r else ""


def validate_short(fmt: str, scenes: list) -> str | None:
    beats = [s.get("beat") for s in scenes if isinstance(s, dict)]
    if fmt == "quiz":
        qs = [s for s in scenes if isinstance(s, dict) and s.get("beat") == "question"]
        if len(qs) < 2:
            return "quiz format: need 3 scenes with beat 'question' (each followed by a 'reveal' scene)"
        for q in qs:
            if not isinstance(q.get("options"), list) or len(q["options"]) != 3 or not q.get("question"):
                return "quiz format: each question scene needs 'question' and exactly 3 'options'"
            try:
                if int(q.get("answer")) not in (0, 1, 2):
                    return "quiz format: 'answer' must be 0, 1 or 2"
            except (TypeError, ValueError):
                return "quiz format: 'answer' must be 0, 1 or 2"
        if beats.count("reveal") < len(qs):
            return "quiz format: every question scene must be followed by a 'reveal' scene"
    if fmt == "myth_fact" and sum(b in ("myth", "fact") for b in beats) < 3:
        return "myth_fact format: need at least 4 scenes with beat 'myth' or 'fact' (with 'claim' and 'truth')"
    if fmt == "top_list":
        ranks = [s for s in scenes if isinstance(s, dict) and s.get("beat") == "rank"]
        if len(ranks) < 5:
            return "top_list format: need 5 scenes with beat 'rank' (rank 5 down to 1)"
    return None


BEAT_KEYS = ("beat", "question", "options", "answer", "explain", "claim", "truth", "rank", "of", "title", "speaker")


def beat_spec(scene: dict, prev_question: dict | None = None) -> dict | None:
    """Animation spec for a scene with a format beat (None for normal scenes)."""
    b = str(scene.get("beat") or "").lower()
    if b == "question":
        return {"type": "quiz", "question": scene.get("question"), "options": scene.get("options"),
                "answer": scene.get("answer", 0), "countdown": 3}
    if b == "reveal" and prev_question:
        return {"type": "reveal", "question": prev_question.get("question"), "options": prev_question.get("options"),
                "answer": prev_question.get("answer", 0), "explain": scene.get("explain")}
    if b in ("myth", "fact"):
        return {"type": b, "claim": scene.get("claim") or scene.get("text"), "truth": scene.get("truth")}
    if b == "rank":
        return {"type": "rank", "rank": scene.get("rank"), "of": scene.get("of"), "title": scene.get("title")}
    return None
