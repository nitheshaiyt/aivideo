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


BEAT_KEYS = ("beat", "question", "options", "answer", "explain", "claim", "truth", "rank", "of", "title", "speaker",
             "mood")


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


# ------------------------------------------------------------------ storytelling angles (item 15)
# The visual FORMAT (standard / top_list / myth_fact / what_if / versus) decides special animated scenes; the STORY
# angle decides the narrative shape. Both rotate; neither repeats back-to-back (history keeps "story").
STORY_FORMATS = {
    "what_would_happen": ("What would happen if...?", "Pose a vivid hypothetical, then walk through what science says happens step by step."),
    "hidden_truth": ("The hidden truth behind...", "Start from what everyone believes, then reveal the lesser-known real explanation."),
    "nobody_expected": ("Nobody expected this...", "Set up a normal situation, then the unexpected turn, then why it happened."),
    "before_after": ("Before and after...", "Contrast how something was before with how it is after a key change."),
    "most_extraordinary": ("The world's most extraordinary...", "Showcase one record-level example and make its scale tangible with comparisons."),
    "how_it_works": ("How does it actually work?", "Explain the mechanism in clear steps with a simple analogy, ending with the 'aha'."),
    "fact_vs_fiction": ("Fact vs fiction", "Separate popular claims from evidence, ending with the most surprising true fact."),
    "mystery_of": ("The mystery of...", "Present the puzzle, the clues and leading explanations; be clear what is still unknown."),
    "surprising_reason": ("The surprising reason why...", "Ask an everyday 'why', tease wrong guesses, then reveal the real reason."),
    "what_happens_next": ("What happens next?", "Follow a process forward in time with clear stages and a payoff at the end."),
    "untold_story": ("The untold story of...", "Tell the little-known human/historical story behind something familiar."),
    "science_behind": ("The science behind...", "Unpack the science of a striking phenomenon with concrete numbers."),
    "biggest_mistake": ("The biggest mistake in...", "Tell the story of a famous error, its consequences and the lesson."),
    "discovery_changed": ("The discovery that changed...", "Who found it, how, and what changed because of it."),
    "five_things": ("Five things you probably didn't know", "Five escalating surprising facts about one subject, best last."),
    "changed_over_time": ("How something changed over time", "A short timeline of transformations with one memorable detail each."),
    "real_story": ("The real story behind...", "Correct the popular version of a story with what actually happened."),
    "could_it_happen": ("Could this actually happen?", "Test a dramatic idea against real science and give an honest verdict."),
    "extreme_comparison": ("Extreme comparisons", "Make huge/tiny numbers tangible by comparing them with familiar things."),
}

# Discovery categories (item 15): used only when they genuinely fit the channel niche
DISCOVERY_CATEGORIES = [
    "Unsolved Mysteries", "What If Scenarios", "Mind-Blowing Facts", "Hidden History", "Space and the Universe",
    "Extreme Nature and the Unknown", "Future Technology and Innovation", "Psychology and Human Perception",
    "Engineering and Mega Structures", "Strange Places and Discoveries", "Extreme Comparisons",
    "Origins and Hidden Explanations", "Forgotten Inventions", "Extraordinary Discoveries", "Myth vs Reality",
    "Rare Events and Phenomena", "Unexpected Connections", "Historical Turning Points",
    "Survival and Extreme Environments", "Unusual Scientific Experiments", "Record-Breaking Achievements",
    "Everyday Things Explained", "Future Possibilities", "Unusual Animal Abilities", "Unexplained Historical Events",
]

# formats that fit a named subject (a TV show, a person, a news event) - no what-if/myth/quiz/versus forced on them
NAMED_KINDS = ("media", "person", "news")
NAMED_FORMATS = ("standard", "top_list")
NAMED_STORIES = ("five_things", "untold_story", "real_story", "how_it_works", "before_after", "changed_over_time",
                 "nobody_expected", "hidden_truth")


def fit_format(fmt: str, kind: str, explicit: bool, mode: str) -> str:
    """A topic that is a named work/person/event gets a factual explainer or a list of facts, unless the user
    explicitly asked for a format."""
    if explicit or kind not in NAMED_KINDS or fmt in NAMED_FORMATS:
        return fmt
    return "standard"


def pick_story(history: dict, kind: str = "general", seed=None, fmt: str = "standard") -> str:
    """Least-recently-used storytelling angle, never the same as the last one. Named topics only get angles that suit
    real subjects; some formats imply an angle."""
    implied = {"top_list": "five_things", "myth_fact": "fact_vs_fiction", "what_if": "what_would_happen",
               "versus": "extreme_comparison"}
    if fmt in implied:
        return implied[fmt]
    keys = list(NAMED_STORIES if kind in NAMED_KINDS else STORY_FORMATS)
    past = [v.get("story") for v in history.get("videos", []) if v.get("story")]
    last = past[-1] if past else None
    keys = [k for k in keys if k != last] or keys
    age = {k: (len(past) - 1 - max(i for i, p in enumerate(past) if p == k)) if k in past else 10**6 for k in keys}
    oldest = max(age.values())
    pool = [k for k in keys if age[k] >= oldest * 0.6] or keys
    rng = random.Random(seed)
    return rng.choice(pool)


def story_rules(story: str | None) -> str:
    if not story or story not in STORY_FORMATS:
        return ""
    name, how = STORY_FORMATS[story]
    return (f"\nSTORYTELLING ANGLE: \"{name}\" - {how} Build tension toward a clear, satisfying payoff (the answer/"
            f"reveal lands near the end, before the closing question). Do not literally start every video with the "
            f"angle's wording.\n")
