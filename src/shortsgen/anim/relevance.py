"""Fix-6 relevance check: every set, outfit and prop must belong to the topic, and the cast stays calm.

Runs on the planned storyboard before anything is rendered (no extra LLM call, so it also works when every
provider is rate-limited):
  1. the video's main set: the topic's own set wins over an unrelated LLM pick (Tetris -> arcade, not a lab);
  2. each scene's set must be the main set or be justified by that scene's narration, else it falls back to the
     main set (unmatched topics get the calm 'neutral' backdrop, never a default science lab);
  3. each character role must fit the set / topic / line (no lab coat in a video game story, no pharaoh in a
     cooking video); unfit roles become the set's natural role (arcade -> gamer, kitchen -> chef ...) or the narrator;
  4. props: named things without a truthful emoji become drawn props (Tetris pieces instead of a brick) - the
     picture review in subjects.py then upgrades/replaces the rest;
  5. pose budget: big reactions (cheer / gasp) are rare and never back-to-back; harsh camera shake is removed.
"""
from __future__ import annotations

import logging
import re

from .drawn import drawn_for, is_standin
from .world import DEFAULT_ENV, ENVS, env_for_text, env_matches, norm_env

log = logging.getLogger("shortsgen.relevance")

GENERIC_ROLES = {"narrator", "kid"}
GENERIC_ENVS = {"neutral", "sky"}
ENV_ROLE = {"arcade": "gamer", "kitchen": "chef", "stadium": "athlete", "office": "businessperson",
            "classroom": "teacher", "hospital": "doctor", "lab": "scientist", "space": "astronaut", "ocean": "diver",
            "farm": "farmer", "tech": "gamer"}
# where a role belongs (sets) + words that justify it anywhere
ROLE_FIT = {
    "scientist": ({"lab", "space", "classroom", "tech", "hospital", "ocean", "prehistoric", "mountains", "sky", "forest", "jungle"},
                  r"scien|research|experiment|study|studies|laborator|chemi|physic|biolog|invent|discover|nasa|quantum|atom|dna|gene"),
    "explorer": ({"jungle", "forest", "desert", "ruins", "mountains", "prehistoric", "ocean", "beach", "farm", "sky"},
                 r"explor|expedition|adventur|archaeolog|travel|journey|discover|wild|jungle|desert|safari"),
    "astronaut": ({"space"}, r"astronaut|space|nasa|rocket|orbit|moon|mars|planet|satellite|iss\b"),
    "diver": ({"ocean", "beach"}, r"diver|diving|underwater|deep sea|ocean|reef|submarine|shipwreck|titanic"),
    "doctor": ({"hospital", "lab"}, r"doctor|medic|hospital|surgeon|nurse|patient|disease|vaccine|health|body|heart|brain|blood"),
    "engineer": ({"tech", "city", "street", "office", "lab", "space", "farm"},
                 r"engineer|build|construct|machine|bridge|factory|invent|robot|mechanic|repair|design"),
    "king": ({"ruins", "desert", "city", "street"}, r"king|queen|emperor|empress|royal|monarch|throne|kingdom|empire|crown|prince"),
    "pharaoh": ({"desert", "ruins"}, r"pharaoh|egypt|pyramid|nile|mummy|cleopatra|tutankh"),
    "roman": ({"ruins"}, r"roman|rome|greek|greece|caesar|gladiator|philosoph|colosseum|athens|sparta"),
    "knight": ({"ruins", "mountains", "forest"}, r"knight|medieval|castle|crusade|armou?r|sword|middle ages|templar"),
    "pirate": ({"ocean", "beach"}, r"pirate|treasure|sail|ship|captain|navy|buccaneer|caribbean"),
    "caveman": ({"prehistoric", "mountains", "forest"}, r"cave|stone age|prehistor|early human|neanderthal|ice age|mammoth"),
    "viking": ({"mountains", "ocean", "forest", "ruins"}, r"viking|norse|scandinav|odin|thor\b|longship"),
    "gamer": ({"arcade", "home", "tech"}, r"game|gaming|gamer|player|tetris|console|stream|esport|coding|computer|internet|app\b|software"),
    "chef": ({"kitchen", "home", "farm"}, r"chef|cook|food|recipe|kitchen|bak|restaurant|meal|dish|taste|flavou?r|eat"),
    "athlete": ({"stadium"}, r"athlet|sport|player|team|match|race|olympic|football|soccer|cricket|basketball|tennis|run|train"),
    "businessperson": ({"office", "city", "street"}, r"business|company|ceo|money|bank|market|brand|startup|invest|econom|deal|sales|job|work"),
    "teacher": ({"classroom", "home", "neutral"}, r"teacher|school|class|lesson|student|learn|exam|educat|explain"),
    "farmer": ({"farm", "street"}, r"farm|crop|harvest|cattle|cow|village|field|grow|agricultur"),
}
CALM_FOR = {"cheer": "present", "gasp": "think"}


def _txt(*xs) -> str:
    return " ".join(str(x) for x in xs if x)


def main_env(topic_text: str, llm_world: str, whole: str) -> str:
    """The video's main set. A set named by the topic itself wins over an LLM pick the topic doesn't support."""
    w = norm_env(llm_world)
    te = env_for_text(topic_text)
    if te and w != te and not env_matches(w, topic_text):
        log.info("relevance: main set %s -> %s (fits the topic)", w, te)
        return te
    if not te and w not in GENERIC_ENVS and not env_matches(w, whole):
        log.info("relevance: main set %s has nothing to do with this video -> %s", w, DEFAULT_ENV)
        return DEFAULT_ENV
    return w


def scene_env(bg: str, world: str, line: str, topic_text: str) -> str:
    b = norm_env(bg, world)
    if b == world or b in GENERIC_ENVS and world in GENERIC_ENVS:
        return b
    if env_matches(b, line) or env_matches(b, topic_text):   # this sentence / the topic is set there
        return b
    le = env_for_text(line)
    if le and le != b and env_matches(le, _txt(line, topic_text)):
        return le if le in ENVS else world
    return world


def role_fits(role: str, env: str, text: str) -> bool:
    if role in GENERIC_ROLES or role not in ROLE_FIT:
        return True
    envs, rx = ROLE_FIT[role]
    return env in envs or bool(re.search(rx, text or "", re.I))


def _iter_emoji_dicts(obj):
    if isinstance(obj, dict):
        if isinstance(obj.get("emoji"), str):
            yield obj
        for v in obj.values():
            yield from _iter_emoji_dicts(v)
    elif isinstance(obj, list):
        for x in obj:
            yield from _iter_emoji_dicts(x)


def fit_props(specs: list[dict], topic_text: str) -> int:
    """Named things we draw ourselves replace look-alike emojis (🧱 for Tetris -> drawn Tetris pieces)."""
    topic_prop = drawn_for(topic_text)
    n = 0
    for sp in specs:
        for o in _iter_emoji_dicts(sp):
            e = o["emoji"]
            if e.startswith("img:") or e.startswith("draw:"):
                continue
            own = drawn_for(_txt(o.get("subject"), o.get("label")))
            if own:
                o["emoji"], n = own, n + 1
            elif topic_prop and is_standin(e, topic_prop):
                o["emoji"], n = topic_prop, n + 1
    return n


def calm_poses(specs: list[dict]) -> int:
    """At most ~1 big reaction per 7 story shots (min 1), never in two neighbouring shots; no camera shake."""
    story = [sp for sp in specs if sp.get("type") == "story"]
    budget = max(1, round(len(story) / 7))
    used, last, changed = 0, -9, 0
    for i, sp in enumerate(specs):
        if sp.get("camera") == "shake":
            sp["camera"] = "zoom_in"
            changed += 1
        for c in sp.get("characters") or []:
            p = c.get("pose")
            if p in CALM_FOR:
                if used < budget and i - last > 2:
                    used += 1
                    last = i
                else:
                    c["pose"] = CALM_FOR[p]
                    changed += 1
    return changed


def fit_plan(specs: list[dict], script: dict, world: str) -> str:
    """Check/repair the storyboard in place; returns the (possibly corrected) main set."""
    scenes = script.get("scenes") or []
    topic_text = _txt(script.get("topic"), script.get("title"), script.get("category"))
    whole = _txt(topic_text, *[s.get("text") for s in scenes])
    world = main_env(topic_text, world, whole)
    fixed_env = fixed_role = 0
    for i, sp in enumerate(specs):
        line = scenes[i].get("text", "") if i < len(scenes) else ""
        if sp.get("type") == "title" or i == 0:
            sp["bg"] = world
            continue
        nb = scene_env(sp.get("bg") or world, world, line, topic_text)
        if nb != sp.get("bg"):
            fixed_env += sp.get("bg") is not None
            sp["bg"] = nb
        speaker = sp.get("speaker")
        for c in sp.get("characters") or []:
            r = c.get("role") or "narrator"
            if r == speaker or role_fits(r, nb, _txt(line, topic_text)):
                continue
            new = ENV_ROLE.get(nb) if role_fits(ENV_ROLE.get(nb, "narrator"), nb, "") else "narrator"
            new = new or "narrator"
            if new in [x.get("role") for x in sp.get("characters") or []]:
                new = "narrator"
            log.debug("relevance: scene %d role %s -> %s (%s)", i, r, new, nb)
            c["role"] = new
            fixed_role += 1
    props = fit_props(specs, topic_text)
    calm = calm_poses(specs)
    log.info("relevance: main set %s; fixed %d sets, %d outfits, %d props; calmed %d poses/cameras",
             world, fixed_env, fixed_role, props, calm)
    return world
