"""LLM planner: turns each narration scene into a structured animation spec from the scene library."""
from __future__ import annotations

import logging
import re

from .. import llm
from .world import norm_env

log = logging.getLogger("shortsgen.planner")

LIBRARY = """Scene library (choose ONE per narration scene). Every scene is drawn as a 2D cartoon on an illustrated set.
- story (DEFAULT, the main tool): a cartoon shot acting out the sentence:
  {"bg": "SET", "characters": [{"role": "ROLE", "pose": "POSE", "expression": "happy|surprised|worried|thinking", "say": "optional <=4 words"}],
   "effects": ["FX", ...], "objects": [{"emoji": "E", "subject": "what it shows, plain English", "specific": true|false, "action": "hold|show|orbit|fall|grow|fly|swim|pop", "label": "optional <=3 words"}],
   "camera": "zoom_in|zoom_out|pan|shake|still", "label": "optional <=4 words on-screen"}
  1-2 characters, 0-2 effects, 0-2 objects.
  SET  = city|street|home|office|classroom|kitchen|arcade|stadium|studio|tech|hospital|farm|beach|ocean|space|forest|jungle|desert|mountains|ruins|lab|sky|prehistoric|neutral
         (street = small town / shops; home = living room; arcade = video-game room; studio = stage for music/film/TV;
          tech = server room for computers/internet/AI; ocean = UNDERWATER; beach = seaside; lab = science lab ONLY;
          neutral = calm plain backdrop when no place fits)
  ROLE = narrator|scientist|explorer|kid|astronaut|diver|doctor|engineer|king|pharaoh|roman|knight|pirate|caveman|viking|gamer|chef|athlete|businessperson|teacher|farmer
  POSE = present|point|think|idle|hold|walk|wave|shrug|gasp|cheer   (calm poses first; gasp/cheer only for 1-2 real "wow" moments per video)
  FX   = waves|fire|explosion|plant|orbit|rain|snow|lightning|wind|fish|birds|bubbles|sparkles|embers|leaves|dust|volcano|meteor|tornado|dino|smoke|gears|dna|atom
- title: {"text": "<=6 words", "emoji": "E", "subtitle": "optional <=4 words"}  -> ONLY for scene 1 (the hook)
- counter: {"value": number, "prefix": "symbol only, e.g. $ or ~ (or empty)", "suffix": "unit <=2 words", "label": "optional", "emoji": "E"}  -> a specific number/statistic is said
- bars: {"title": "<=4 words", "items": [{"label": "<=2 words", "value": number, "emoji": "E", "display": "optional text like '20 km'"}]}  (2-4 items) -> comparing quantities
- globe: {"places": [{"name": "Place", "lat": number, "lon": number}], "traveler": "optional E", "label": "optional"}  (1-3 places, ACCURATE coordinates) -> real places/countries/routes ON EARTH only (never stars, planets or constellations)
- timeline: {"events": [{"year": "1912", "label": "<=3 words", "emoji": "E"}]}  (2-4 events; year <=8 chars e.g. "1912", "66 Mya", "1800s") -> dates, history, sequence in time
- process: {"steps": [{"label": "<=4 words", "emoji": "E"}]}  (2-4 steps) -> how something works, cause -> effect
- scale: {"small": {"label": "", "emoji": "E", "size": number}, "big": {"label": "", "emoji": "E", "size": number}, "ratio_text": "optional e.g. 'x1,000,000'"}  -> size comparisons
- fact_card: {"headline": "<=6 words", "body": "<=18 words", "emoji": "E"}  -> a surprising claim or quote
- versus: {"left": {"label": "", "emoji": "E"}, "right": {"label": "", "emoji": "E"}}  -> A vs B contrast
Any scene may also set "bg": SET (the illustrated set behind it).
E = exactly one standard Unicode emoji (e.g. 🐙 🌋 🚀 🦈 🏛️ 🧠 ☀️ 🌍).
Objects: "subject" names the real thing (e.g. "tardigrade", "mantis shrimp", "Colosseum", "clock"). Set
"specific": true for a particular species, landmark, person, artifact or machine that viewers expect to see
accurately (a real picture will be found for it), false for generic symbols (fire, clock, money, water drop).
The video's main subject should appear as an object in several scenes."""

def _is_when(y) -> bool:
    """A timeline stop must be a real point in time ("1912", "66 Mya", "1800s", "Today"), not a phrase."""
    y = str(y or "").strip().lower()
    return bool(y) and (bool(re.search(r"\d", y)) or y in {"today", "now", "future", "tomorrow", "ancient", "past"})


# square "landscape picture" emojis look like stray tiles when floating in the background
SCENERY = {0x1F30C, 0x1F303, 0x1F304, 0x1F305, 0x1F306, 0x1F307, 0x1F309, 0x1F391, 0x1F3DE, 0x1F5FE, 0x1F301, 0x1F3D9, 0x1F3DC, 0x1F3DD}
ALLOWED = {"title", "counter", "bars", "globe", "timeline", "icon", "process", "scale", "fact_card", "character", "versus", "story"}
DATA_TYPES = {"counter", "bars", "globe", "timeline", "process", "scale", "fact_card", "versus", "icon"}
CAMERAS = {"zoom_in", "zoom_out", "pan", "shake", "still"}
MOTION_TO_ACTION = {"swim": "swim", "fly": "fly", "fall": "fall", "grow": "grow", "spin": "orbit", "rise": "fly", "walk": "show"}
EMOJI_RE = re.compile(r"[^\x00-\x7F]")


def _emoji(v, default="\u2728"):
    if isinstance(v, str):
        v = v.strip()
        if v and len(v) <= 10 and EMOJI_RE.search(v) and not re.search(r"[A-Za-z0-9]", v):
            return v
    return default


_ABBR = [(r"\bmillion years ago\b", "Mya"), (r"\bbillion years ago\b", "Bya"), (r"\bmillion years\b", "M yrs"),
         (r"\bbillion years\b", "B yrs"), (r"\bmillion\b", "M"), (r"\bbillion\b", "B"), (r"\byears ago\b", "ago"),
         (r"\bapproximately\b", "~"), (r"\baround\b", "~")]


def _short(v, n: int, year: bool = False) -> str:
    """Shorten on-screen text without chopping words in half (renderer auto-fits the font size)."""
    t = " ".join(str(v if v is not None else "").split())
    if len(t) <= n:
        return t
    for pat, rep in (_ABBR if year else _ABBR[:4]):
        t = re.sub(pat, rep, t, flags=re.I)
    t = t.replace("~ ", "~")
    if len(t) <= n + (0 if year else 6):  # small overflow is fine - text is auto-fitted
        return t
    words, out = t.split(), ""
    for w in words:
        if len((out + " " + w).strip()) > n + (0 if year else 4):
            break
        out = (out + " " + w).strip()
    return out or t[:n]


def _is_symbol(e) -> bool:
    """Arrows / keycaps render as square 'button' tiles - fine as a hero icon, ugly as floating extras."""
    return isinstance(e, str) and any(0x2190 <= ord(c) <= 0x21FF or 0x2B05 <= ord(c) <= 0x2B07 or ord(c) in (0x27A1, 0x2934, 0x2935, 0x1F53C, 0x1F53D, 0x20E3) for c in e)


def _spec_emojis(sp: dict) -> list:
    out = []
    def walk(v):
        if isinstance(v, dict):
            for k, x in v.items():
                if k == "emoji" and isinstance(x, str) and x:
                    out.append(x)
                else:
                    walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(sp)
    return [e for e in dict.fromkeys(out) if not _is_symbol(e)] or out


def _num(v, default=None):
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return default


def story_from(emoji, label="", idx=0, action="show", role="narrator", bg=None) -> dict:
    poses = ["point", "present", "think", "present", "point", "shrug"]
    exprs = {"point": "happy", "present": "happy", "gasp": "surprised", "think": "thinking", "shrug": "worried", "cheer": "happy"}
    pose = poses[idx % len(poses)]
    sp = {"type": "story", "characters": [{"role": role, "pose": pose, "expression": exprs[pose]}],
          "objects": [{"emoji": emoji, "action": action, "label": label}] if emoji else [], "camera": ["zoom_in", "pan", "zoom_out"][idx % 3]}
    if bg:
        sp["bg"] = bg
    return sp


def sanitize_story(s: dict, kw: str, world: str) -> dict:
    from .fx import norm_fx
    from .rig import EXPR_ALIASES, EXPRESSIONS, POSE_ALIASES, POSES, ROLE_ALIASES, ROLES, norm
    chars = []
    for c in (s.get("characters") or [])[:2]:
        if not isinstance(c, dict):
            continue
        chars.append({"role": norm(c.get("role"), ROLES, ROLE_ALIASES, "narrator"),
                      "pose": norm(c.get("pose"), POSES, POSE_ALIASES, "present"),
                      "expression": norm(c.get("expression"), EXPRESSIONS, EXPR_ALIASES, "happy"),
                      "say": _short(c.get("say") or "", 24)})
    if not chars:
        chars = [{"role": "narrator", "pose": "present", "expression": "happy", "say": ""}]
    fx = []
    for f in (s.get("effects") or [])[:3]:
        nf = norm_fx(f)
        if nf and nf not in fx:
            fx.append(nf)
    objs = []
    for o in (s.get("objects") or [])[:2]:
        if isinstance(o, dict) and (_emoji(o.get("emoji"), "") or o.get("subject")):
            act = str(o.get("action") or "show").lower()
            ob = {"emoji": _emoji(o.get("emoji")), "action": act if act in ("hold", "show", "orbit", "fall", "grow", "fly", "swim", "pop") else "show",
                  "label": _short(o.get("label") or "", 22)}
            if o.get("subject"):
                ob["subject"] = _short(str(o["subject"]), 40)
                ob["specific"] = str(o.get("specific")).lower() in ("true", "1", "yes")
            objs.append(ob)
    out = {"type": "story", "bg": norm_env(s.get("bg"), world), "characters": chars, "effects": fx[:2], "objects": objs}
    cam = str(s.get("camera") or "").lower()
    if cam in CAMERAS:
        out["camera"] = cam
    if s.get("label"):
        out["label"] = _short(s["label"], 28)
    return out


def sanitize(spec: dict, scene: dict, idx: int, n: int, world: str = "sky") -> dict:
    """Validate one spec; repair or fall back to a simple story shot so rendering never fails."""
    kw = (scene.get("keywords") or [""])[0] if scene.get("keywords") else ""
    fb = story_from(_emoji(spec.get("emoji") if isinstance(spec, dict) else None), kw, idx, bg=world)
    if not isinstance(spec, dict):
        return fb
    t = str(spec.get("type", "")).lower().strip()
    if t not in ALLOWED:
        return fb
    s = dict(spec)
    s["type"] = t
    if t == "story":
        try:
            return sanitize_story(s, kw, world)
        except Exception as e:
            log.warning("story spec %d invalid (%s); using fallback", idx, e)
            return fb
    if t == "character":
        from .scenes import character_to_story
        return sanitize_story(character_to_story(s), kw, world)
    if t == "icon":   # plain floating icons look flat next to illustrated shots -> act it out instead
        act = MOTION_TO_ACTION.get(str(s.get("motion", "")).lower(), "show")
        return story_from(_emoji(s.get("emoji")), _short(s.get("label") or "", 22), idx, act, bg=norm_env(s.get("bg"), world))
    s["bg"] = norm_env(s.get("bg"), world)
    if "emoji" in s:
        s["emoji"] = _emoji(s["emoji"])
    try:
        if t == "title":
            s["text"] = _short(s.get("text") or kw, 60)
        elif t == "counter":
            if _num(s.get("value")) is None:
                return fb
            s["value"] = _num(s["value"])
            s["suffix"] = _short(s.get("suffix") or "", 24)
            pre = str(s.get("prefix") or "").strip()
            s["prefix"] = pre if len(pre) <= 2 else ""   # only symbols like $ or ~
        elif t == "bars":
            items = []
            for it in (s.get("items") or [])[:4]:
                if isinstance(it, dict) and _num(it.get("value")) is not None:
                    items.append({"label": _short(it.get("label", ""), 22), "value": _num(it["value"]),
                                  "emoji": _emoji(it.get("emoji"), "\u2b50"), **({"display": _short(it["display"], 14)} if it.get("display") else {})})
            if len(items) < 2:
                return fb
            labels = {it["label"].lower() for it in items}
            for it in items:                 # a bar's display must be its own number, not another item's name
                d = str(it.get("display") or "")
                if d and (not re.search(r"\d", d) or d.lower() in labels - {it["label"].lower()}):
                    it.pop("display", None)
            if len({it["value"] for it in items}) == 1:     # identical values = no data: show a versus card instead
                a, b = items[0], items[1]
                return {**{k: v for k, v in s.items() if k not in ("items", "title")}, "type": "versus",
                        "left": {"label": a["label"], "emoji": a["emoji"]}, "right": {"label": b["label"], "emoji": b["emoji"]}}
            s["items"] = items
        elif t == "globe":
            places = []
            for p in (s.get("places") or [])[:3]:
                if isinstance(p, dict) and _num(p.get("lat")) is not None and _num(p.get("lon")) is not None:
                    places.append({"name": _short(p.get("name", ""), 22), "lat": max(-85, min(85, _num(p["lat"]))),
                                   "lon": ((_num(p["lon"]) + 180) % 360) - 180})
            if not places:
                return fb
            s["places"] = places
            if s.get("traveler"):
                s["traveler"] = _emoji(s["traveler"], "\u2708\ufe0f")
        elif t == "timeline":
            evs = [{"year": _short(e.get("year", ""), 12, year=True), "label": _short(e.get("label", ""), 26), "emoji": _emoji(e.get("emoji"), "\u23f3")}
                   for e in (s.get("events") or [])[:4] if isinstance(e, dict) and _is_when(e.get("year"))]
            if len(evs) < 2:
                return fb
            s["events"] = evs
        elif t == "icon":
            s["extras"] = [_emoji(x) for x in (s.get("extras") or [])[:3] if not _is_symbol(x)]
            s["motion"] = str(s.get("motion", "float")).lower()
        elif t == "process":
            steps = [{"label": _short(x.get("label", ""), 30), "emoji": _emoji(x.get("emoji"), "\u2699\ufe0f")}
                     for x in (s.get("steps") or [])[:4] if isinstance(x, dict)]
            if len(steps) < 2:
                return fb
            s["steps"] = steps
        elif t == "scale":
            for k in ("small", "big"):
                o = s.get(k) if isinstance(s.get(k), dict) else {}
                s[k] = {"label": _short(o.get("label", ""), 20), "emoji": _emoji(o.get("emoji")), "size": _num(o.get("size"), 1.0 if k == "small" else 10.0)}
        elif t == "fact_card":
            s["headline"] = _short(s.get("headline") or kw, 60)
            s["body"] = " ".join(str(s.get("body") or "").split()[:22])
        elif t == "character":
            s["say"] = _short(s.get("say") or "WOW!", 30)
            if s.get("emoji"):
                s["emoji"] = _emoji(s["emoji"])
        elif t == "versus":
            for k in ("left", "right"):
                o = s.get(k) if isinstance(s.get(k), dict) else {}
                s[k] = {"label": _short(o.get("label", ""), 16), "emoji": _emoji(o.get("emoji"), "\u2753")}
    except Exception as e:  # any malformed field -> safe fallback
        log.warning("spec %d invalid (%s); using fallback", idx, e)
        return fb
    return s


def heuristic(scene: dict, idx: int, n: int, hook: str, world: str = "sky") -> dict:
    text = scene["text"]
    if idx == 0:
        return {"type": "title", "text": hook, "emoji": "\u2728", "bg": world}
    if idx == n - 1:
        return cta(world)
    m = re.search(r"\d[\d,\.]*", text)
    if m and _num(m.group()) is not None and idx % 2:
        return {"type": "counter", "value": _num(m.group()), "suffix": "", "emoji": "\u2728", "bg": world}
    kw = (scene.get("keywords") or [""])[0]
    return story_from("\U0001F4A1" if idx % 3 == 0 else None, kw, idx, bg=world)


def cta(world: str) -> dict:
    return {"type": "story", "bg": world, "camera": "zoom_in", "effects": ["sparkles"],
            "characters": [{"role": "narrator", "pose": "wave", "expression": "happy", "say": "COMMENT BELOW!"}], "objects": []}


def diversify(specs: list[dict], scenes: list[dict]) -> list[dict]:
    """Keep data templates as accents: cap each data type, turn the overflow into acted-out story shots."""
    n = len(specs)
    cap = max(1, round(n * 0.14))
    seen: dict = {}
    for i, sp in enumerate(specs):
        t = sp["type"]
        if t not in DATA_TYPES or i in (0, n - 1):
            continue
        seen[t] = seen.get(t, 0) + 1
        if seen[t] > cap:
            ems = _spec_emojis(sp)
            label = (scenes[i].get("keywords") or [""])[0]
            specs[i] = story_from(ems[0] if ems else None, label, i, bg=sp.get("bg"))
            if len(ems) > 1:
                specs[i]["objects"].append({"emoji": ems[1], "action": "orbit", "label": ""})
            log.debug("scene %d: %s over cap -> story", i, t)
    # at least half of the shots should be cartoon story shots
    data_idx = [i for i, sp in enumerate(specs) if sp["type"] in DATA_TYPES and 0 < i < n - 1]
    need = max(0, len(data_idx) - (n - 2) // 2)
    for i in data_idx[::-1][:need] if need else []:
        if specs[i]["type"] in ("fact_card", "versus", "process"):
            ems = _spec_emojis(specs[i])
            specs[i] = story_from(ems[0] if ems else None, (scenes[i].get("keywords") or [""])[0], i, bg=specs[i].get("bg"))
    return specs


def plan(script: dict, niche: dict, chunk: int = 14) -> tuple[list[dict], list[str]]:
    scenes = script["scenes"]
    n = len(scenes)
    specs: list[dict] = []
    ambient: list[str] = []
    world = "neutral"
    for c0 in range(0, n, chunk):
        part = scenes[c0:c0 + chunk]
        listing = "\n".join(f"{c0 + i + 1}. {s['text']}" for i, s in enumerate(part))
        first_note = ("Scene 1 MUST be type 'title' using the on-screen hook text: "
                      f"\"{script.get('hook_text', '')}\".") if c0 == 0 else "Do not use 'title'."
        last_note = ("The final scene is the call to action: a 'story' with the narrator waving and say 'COMMENT BELOW!'."
                     if c0 + chunk >= n else "")
        prompt = f"""Storyboard an animated 2D cartoon explainer video (Kurzgesagt / TED-Ed style, no photos) about: {script['topic']}
Niche: {niche.get('niche')}. For EACH narration scene below choose a visual from the library and fill its fields so the
cartoon clearly ACTS OUT what is being said at that moment.

{LIBRARY}

Rules:
- Return exactly {len(part)} scene specs, in order. {first_note} {last_note}
- Use 'story' for at least HALF of the scenes. Use data visuals (counter/bars/scale/timeline/globe/versus/process) only
  when the narration states numbers, sizes, dates, places or a comparison - and never the same data type twice in a row.
- Pick sets, roles and props that fit the topic and era (e.g. ancient Egypt -> desert/ruins + pharaoh; deep sea ->
  ocean + diver + fish; space -> space + astronaut + orbit; dinosaurs -> prehistoric + caveman/explorer + dino;
  a video game such as Tetris -> arcade + gamer; food -> kitchen + chef; sport -> stadium + athlete; money/business ->
  office + businessperson; school -> classroom + teacher; music/film/TV -> studio; computers/internet -> tech).
  NEVER use a set, outfit or prop that has nothing to do with the sentence (no science lab for a game, no beakers
  for a TV show). If no place fits, use "neutral".
  Keep one recurring main character (usually narrator, scientist or explorer) for continuity; add a second role when
  two sides or a historical figure appear.
- Effects and objects must show the actual subject of the sentence (eruption -> volcano, growth -> plant, storm ->
  lightning/rain, animals -> fish/birds or the animal emoji as an object). Poses and expressions match the emotion.
- Labels should reuse words from the narration (they pop in exactly when spoken). Keep all text short.
- Emojis must depict the actual subject. Avoid arrow/sign/keycap emojis. If NO emoji truly shows a named thing
  (a game, brand, app, person, landmark or machine), still give its exact name in "subject" with "specific": true -
  never substitute a look-alike emoji (no brick for Tetris).
- Also return "world": the main SET for this topic, and "ambient": 2-3 emojis for the setting.

Narration scenes:
{listing}

Return JSON with one spec per numbered scene; each spec carries its scene number "n":
{{"world": "SET", "ambient": ["E", "E"], "scenes": [{{"n": {c0 + 1}, "type": "...", ...fields}}, ...]}}"""

        def _v(d):
            sc = d.get("scenes")
            if not isinstance(sc, list) or not sc:
                return "missing 'scenes' list"
            if len(sc) != len(part) and len(_by_n(sc, c0, len(part))) < len(part) - 1:
                return f"need exactly {len(part)} scenes (n={c0 + 1}..{c0 + len(part)}), got {len(sc)}"
            return None

        try:
            data = llm.complete_json(prompt, "You are a senior animation director and storyboard artist for 2D cartoon "
                                     "explainer videos. Reply with strict JSON only.", _v, temperature=0.7, attempts=3)
            raw = data.get("scenes") or []
            by_n = _by_n(raw, c0, len(part))
            if len(by_n) >= len(part) - 1 and len(raw) != len(part):   # align by scene number, not by position
                raw = [by_n.get(i) for i in range(len(part))]
            if c0 == 0:
                world = norm_env(data.get("world"), "neutral")
            if not ambient:
                ambient = [_emoji(a) for a in (data.get("ambient") or [])[:3]
                           if _emoji(a, "") and not any(ord(ch) in SCENERY for ch in a)]
        except llm.LLMError as e:
            log.warning("Planner LLM failed (%s); using heuristic plan for this chunk", e)
            raw = []
        for i, sc in enumerate(part):
            idx = c0 + i
            spec = raw[i] if i < len(raw) else None
            specs.append(sanitize(spec, sc, idx, n, world) if spec else heuristic(sc, idx, n, script.get("hook_text", ""), world))
    # enforce title first with the hook text, CTA last
    if specs:
        first = specs[0]
        specs[0] = {"type": "title", "text": script.get("hook_text") or script["title"], "bg": first.get("bg") or world,
                    "emoji": first.get("emoji") or _first_emoji(first) or _emoji(None), "subtitle": first.get("subtitle", "")}
    if len(specs) > 2:
        last = specs[-1]
        c = cta(last.get("bg") or world)
        if last.get("type") == "story" and last.get("characters"):   # keep the LLM's role / objects, force the CTA
            c["characters"][0]["role"] = last["characters"][0].get("role", "narrator")
            c["objects"] = [o for o in last.get("objects", []) if o.get("action") != "fall"][:1]
        specs[-1] = c
    specs = diversify(specs, scenes)
    # avoid the same data type 3x in a row
    for i in range(2, len(specs)):
        t = specs[i]["type"]
        if t in DATA_TYPES and t == specs[i - 1]["type"] == specs[i - 2]["type"] and i < len(specs) - 1:
            ems = _spec_emojis(specs[i])
            specs[i] = story_from(ems[0] if ems else None, (scenes[i].get("keywords") or [""])[0], i, bg=specs[i].get("bg"))
    apply_beats(specs, scenes)
    try:                                   # fix-6: sets / outfits / props must fit the topic; calm pose budget
        from .relevance import fit_plan
        world = fit_plan(specs, script, world)
    except Exception as e:                 # never let the check stop a video
        log.warning("relevance check skipped: %s", e)
    from collections import Counter
    log.info("Animation plan (world=%s): %s", world, dict(Counter(s["type"] for s in specs)))
    return specs, ambient or ["\u2728"]


def _by_n(raw: list, c0: int, k: int) -> dict:
    out = {}
    for sp in raw:
        if isinstance(sp, dict):
            try:
                i = int(sp.get("n")) - 1 - c0
            except (TypeError, ValueError):
                continue
            if 0 <= i < k and i not in out:
                out[i] = sp
    return out


def _first_emoji(sp: dict):
    ems = _spec_emojis(sp)
    return ems[0] if ems else None


def apply_beats(specs: list[dict], scenes: list[dict]) -> None:
    """Format beats (quiz / reveal / myth / fact / rank) replace the planner's visual for that scene; character speakers
    become the talking character of story shots."""
    from ..formats import beat_spec
    last_q = None
    for i, (sp, sc) in enumerate(zip(specs, scenes)):
        if sc.get("beat") == "question":
            last_q = sc
        b = beat_spec(sc, last_q)
        if b and 0 < i < len(specs) - 1:
            b["emoji"] = _first_emoji(sp) or _emoji(None)
            b["bg"] = sp.get("bg")
            specs[i] = b
            continue
        role = sc.get("speaker")
        if role and role != "narrator" and sp.get("type") == "story" and sp.get("characters"):
            chars = sp["characters"]
            hit = next((c for c in chars if c.get("role") == role), None)
            if hit is None:
                chars[0]["role"] = role
                hit = chars[0]
            sp["speaker"] = role
