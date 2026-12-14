"""fix-10: Story videos - a SEPARATE feature from the manual explainer (dashboard "Story video", Telegram /story,
/mlstory, the 📖 Story button). English or Malayalam.

Script format (any of it optional; with no script the story is written from an idea):
    Title: Ammumma's lamp
    Characters:
    Ammumma - grandmother, soft voice, white kasavu saree
    Unni - 8 year old boy
    Achan - father, mundu
    [Scene: house, evening]
    Narrator: It was the evening of Onam.
    Unni: Ammumma, tell me a story!
    Ammumma (smiling): Come, sit here.
Lines "Name: text" are dialogue; lines without a name (or "Narrator:") are narration. "[Scene: ...]" / "Scene 2:" /
"# ..." / "രംഗം:" headers start a new scene; the location + time are detected from the header (or the lines) and
carried over (continuity) when nothing new is said. Each character keeps ONE look and ONE voice for the whole video."""
from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path

from . import language as L

log = logging.getLogger("shortsgen.story")

# ----------------------------------------------------------------------------- locations
LOCATIONS = [  # (kerala set, generic set, english words, malayalam stems)
    ("kl_kitchen", "kitchen", r"kitchen|cooking|stove", "അടുക്കള"),
    ("kl_paddy", "farm", r"paddy|rice field|field|farm|fields", "പാട|വയൽ|നെൽ|കൃഷി"),
    ("kl_temple", "kl_temple", r"temple|festival|pooja|puja", "അമ്പല|ക്ഷേത്ര|ഉത്സവ|കാവ്"),
    ("kl_mosque", "kl_mosque", r"mosque|masjid", "മസ്ജിദ്|ജുമാ"),
    ("kl_church", "kl_church", r"church|chapel", "പള്ളി|ചർച്ച്"),
    ("kl_beach", "beach", r"beach|seashore|shore|sea|coast", "കടപ്പുറ|ബീച്ച്|കടൽ|തീര"),
    ("kl_backwaters", "kl_backwaters", r"backwaters?|houseboat|lake|canoe", "കായൽ|ഹൗസ്ബോട്ട്|വള്ള"),
    ("kl_river", "kl_river", r"river|stream|bathing ghat", "പുഴ|ആറ്റ"),
    ("kl_market", "street", r"market|shop|bazaar|town", "ചന്ത|മാർക്കറ്റ്|അങ്ങാടി|കട"),
    ("kl_school", "classroom", r"school|class ?room|teacher's desk", "സ്കൂൾ|സ്കൂള|ക്ലാസ്|പള്ളിക്കൂട"),
    ("kl_road", "street", r"road|bus stop|bus|street", "റോഡ്|ബസ്|വഴി"),
    ("kl_hills", "mountains", r"hills?|tea estate|munnar|mountains?", "മല|തേയില|മൂന്നാർ"),
    ("kl_forest", "forest", r"forest|woods|jungle", "കാട്|വന"),
    ("kl_house", "home", r"house|home|verandah|veranda|courtyard|living room|garden", "വീട്|ഉമ്മറ|മുറ്റ|തറവാട്|തിണ്ണ"),
]
GENERIC_ONLY = [("space", r"space|rocket|planet|moon base"), ("city", r"city|skyscraper|downtown"),
                ("ocean", r"underwater|ocean floor|reef"), ("lab", r"\blab\b|laboratory")]
TIMES = [("morning", r"morning|sunrise|dawn", "രാവിലെ|പുലർച്ചെ|പ്രഭാത"),
         ("evening", r"evening|sunset|dusk", "വൈകുന്നേര|വൈകിട്ട്|സന്ധ്യ|അസ്തമയ"),
         ("night", r"night|midnight|moonlight", "രാത്രി|നിലാവ്|അർദ്ധരാത്രി"),
         ("day", r"afternoon|noon|daytime", "ഉച്ച|പകൽ")]
RAIN = (r"\brain(y|ing)?\b|monsoon|storm", "മഴ|കാലവർഷ")
KERALA_HINT = re.compile(r"kerala|ammumma|achan|amma\b|appooppan|onam|vishu|kasavu|mundu|saree|sadya|unni|kochi|"
                         r"thrissur|kozhikode|chechi|chettan|appu|ammu", re.I)


def detect_place(text: str, kerala: bool = True) -> tuple[str | None, str | None, bool]:
    """-> (set name or None, time of day or None, rain)."""
    s = str(text or "")
    low = s.lower()
    env = None
    for klset, generic, en, ml in LOCATIONS:
        if re.search(rf"\b({en})\b", low) or re.search(ml, s):
            env = klset if kerala else generic
            break
    if env is None and not kerala:
        for g, en in GENERIC_ONLY:
            if re.search(rf"\b({en})\b", low):
                env = g
                break
    tod = next((t for t, en, ml in TIMES if re.search(rf"\b({en})\b", low) or re.search(ml, s)), None)
    rain = bool(re.search(RAIN[0], low) or re.search(RAIN[1], s))
    return env, tod, rain


def env_name(env: str, tod: str | None, rain: bool) -> str:
    if env == "kl_forest":
        env = "jungle"
    suf = ""
    if (tod and tod != "day") or rain:
        suf = "@" + (tod or "day") + ("+rain" if rain else "")
    return env + suf


# ----------------------------------------------------------------------------- characters
KINDS = [  # (kind, gender, english words, malayalam words)
    ("grandmother", "f", r"grand ?mother|grandma|granny|nani|ammachi|ammumma|ammamma|muthassi|old woman|elderly woman",
     "അമ്മൂമ്മ|അമ്മമ്മ|മുത്തശ്ശി|അമ്മച്ചി|വല്യമ്മ"),
    ("grandfather", "m", r"grand ?father|grandpa|appooppan|appachan|muthachan|old man|elderly man",
     "അപ്പൂപ്പൻ|അപ്പാപ്പൻ|മുത്തച്ഛൻ|അപ്പച്ചൻ|വല്യച്ഛൻ"),
    ("girl", "f", r"\bgirl\b|daughter|granddaughter|niece|ammu|chinnu|meenu|little sister|\bmol\b|molu", "മോൾ|മകൾ|അമ്മു|ചിന്നു|മീനു|മോളു|അനിയത്തി"),
    ("boy", "m", r"\bboy\b|\bson\b|grandson|nephew|unni|kuttan|appu|little brother|\bmon\b|monu", "മോൻ|മകൻ|ഉണ്ണി|കുട്ടൻ|അപ്പു|മോനു|അനിയൻ"),
    ("child", "m", r"child|\bkid\b|baby|toddler", "കുട്ടി|വാവ|കുഞ്ഞ്"),
    ("father", "m", r"father|\bdad\b|daddy|\bachan\b|\bappa\b|papa|pappa", "അച്ഛൻ|അപ്പ|പപ്പ|ഉപ്പ"),
    ("mother", "f", r"mother|\bmom\b|mummy|\bamma\b|umma", "അമ്മ|ഉമ്മ|മമ്മി"),
    ("woman", "f", r"woman|lady|aunt|aunty|chechi|teacher|she\b|her\b|female|sister", "ചേച്ചി|ആന്റി|ടീച്ചർ|ഇത്ത|സ്ത്രീ"),
    ("man", "m", r"\bman\b|uncle|chettan|master|mash|he\b|his\b|male|brother|fisherman|farmer",
     "ചേട്ടൻ|മാമൻ|മാഷ്|ഇക്ക|പുരുഷൻ"),
]
NARRATOR_NAMES = re.compile(r"^(narrator|narration|voice ?over|vo|story ?teller|ആഖ്യാതാവ്|കഥാകാരൻ|കഥ പറയുന്നയാൾ|വിവരണം)$", re.I)
CHILD_KINDS = {"girl", "boy", "child"}

# voices: Malayalam has two free neural voices - characters are told apart by pitch / rate presets
ML_VOICE = {"grandmother": ("ml-IN-SobhanaNeural", "-14%", "-24Hz"), "mother": ("ml-IN-SobhanaNeural", "-6%", "-4Hz"),
            "woman": ("ml-IN-SobhanaNeural", "-3%", "+8Hz"), "girl": ("ml-IN-SobhanaNeural", "+6%", "+32Hz"),
            "boy": ("ml-IN-SobhanaNeural", "+6%", "+28Hz"), "child": ("ml-IN-SobhanaNeural", "+6%", "+30Hz"),
            "father": ("ml-IN-MidhunNeural", "-6%", "-20Hz"), "man": ("ml-IN-MidhunNeural", "-2%", "+8Hz"),
            "grandfather": ("ml-IN-MidhunNeural", "-14%", "-28Hz")}
EN_VOICE = {"grandmother": ("en-GB-SoniaNeural", "-10%", "-6Hz"), "mother": ("en-IN-NeerjaNeural", "-4%", "+0Hz"),
            "woman": ("en-US-JennyNeural", "-2%", "+0Hz"), "girl": ("en-US-AnaNeural", "+2%", "+4Hz"),
            "boy": ("en-US-AnaNeural", "+4%", "-6Hz"), "child": ("en-US-AnaNeural", "+2%", "+0Hz"),
            "father": ("en-IN-PrabhatNeural", "-4%", "-2Hz"), "man": ("en-US-GuyNeural", "+0%", "+0Hz"),
            "grandfather": ("en-GB-RyanNeural", "-12%", "-8Hz")}
EXPRESSIONS = {"smil": "happy", "laugh": "happy", "happ": "happy", "excit": "excited", "angr": "angry", "sad": "sad",
               "cry": "sad", "surpris": "surprised", "shock": "surprised", "whisper": "thinking", "think": "thinking",
               "worr": "worried", "scared": "worried", "afraid": "worried",
               "ചിരി": "happy", "സന്തോഷ": "happy", "ദേഷ്യ": "angry", "സങ്കട": "sad", "കരഞ്ഞ": "sad", "അത്ഭുത": "surprised"}


def _h(s: str) -> int:
    return int(hashlib.md5(s.encode("utf-8")).hexdigest()[:8], 16)


def classify(name: str, desc: str = "") -> tuple[str, str]:
    """-> (kind, gender) from the name + description."""
    txt = f"{desc} {name}"
    m = re.search(r"(\d{1,2})\s*[- ]?\s*(years?|yrs?|വയസ്)", txt, re.I)
    for kind, g, en, ml in KINDS:
        if re.search(en, desc, re.I) or re.search(ml, desc):
            break
    else:
        for kind, g, en, ml in KINDS:
            if re.search(en, name, re.I) or re.search(ml, name):
                break
        else:
            kind, g = "man", "m"
    if re.search(r"\b(female|woman|girl|she)\b|സ്ത്രീ|പെൺ", desc, re.I) and g == "m":
        g = "f"
        kind = {"boy": "girl", "man": "woman", "father": "mother", "grandfather": "grandmother"}.get(kind, kind)
    if m and int(m.group(1)) < 14 and kind not in CHILD_KINDS:
        kind = "girl" if g == "f" else "boy"
    if m and int(m.group(1)) >= 65 and kind not in ("grandmother", "grandfather"):
        kind = "grandmother" if g == "f" else "grandfather"
    return kind, g


SKINS = ["#C68A62", "#B57850", "#A86B47", "#D9A27A", "#8D5A3B"]
BRIGHT = ["#E53935", "#1E88E5", "#43A047", "#FB8C00", "#8E24AA", "#00897B", "#F4511E", "#3949AB"]


def look_for(name: str, kind: str, desc: str = "", kerala: bool = True) -> dict:
    """A fixed cartoon look (rig outfit overrides) for one character - same name -> same look in every video."""
    k = _h(name)
    pick = lambda xs, n=0: xs[(k >> n) % len(xs)]  # noqa: E731
    o = dict(skin=pick(SKINS), hair="#1E1B1A", hair_style="short", shirt=pick(BRIGHT), pants="#2E3A59",
             shoes="#5D4037", glasses=False, beard=None, lashes=False, skirt=None, skirt_long=False, skirt_border=None,
             flower=None, scale=1.0, head=1.0)
    if kind == "grandmother":
        o.update(hair="#D7D7D7", hair_style="bun", shirt=pick(["#F3E9D2", "#E8D6B0", "#F1E4C8"]), skirt="#F6EEDC",
                 skirt_long=True, skirt_border="#C9A227", glasses=bool(k & 1), lashes=True, scale=0.94)
    elif kind == "grandfather":
        o.update(hair="#E0E0E0", hair_style=pick(["bald", "short"], 3), beard="mustache", shirt="#FAFAFA",
                 skirt="#FAF7F0" if kerala else None, skirt_long=kerala, skirt_border="#C9A227" if kerala else None,
                 pants="#5D4037", glasses=True, scale=0.96)
    elif kind == "father":
        o.update(hair_style="short", beard="mustache" if kerala else pick([None, "mustache"], 2),
                 shirt=pick(["#90CAF9", "#A5D6A7", "#FFCC80", "#B39DDB", "#80CBC4"]),
                 skirt="#FAF7F0" if kerala else None, skirt_long=kerala, skirt_border="#C9A227" if kerala else None)
    elif kind == "mother":
        o.update(hair_style="bun", flower="#FFFFFF" if kerala else None, lashes=True,
                 shirt=pick(["#C2185B", "#7B1FA2", "#00897B", "#F57C00"]), skirt=pick(["#F8BBD0", "#FFE0B2", "#B2DFDB"], 2),
                 skirt_long=True, skirt_border="#C9A227" if kerala else None)
    elif kind == "woman":
        o.update(hair_style=pick(["bun", "bob"], 1), lashes=True, shirt=pick(BRIGHT, 2), skirt=pick(BRIGHT, 4),
                 skirt_long=kerala)
    elif kind == "girl":
        o.update(hair_style=pick(["bun", "bob"], 1), flower="#FFFFFF" if kerala else None, lashes=True,
                 shirt=pick(["#FFD54F", "#F06292", "#4FC3F7", "#AED581"]), skirt=pick(["#E91E63", "#7E57C2", "#26A69A"], 2),
                 head=1.18, scale=0.70, shoes="#E53935")
    elif kind in ("boy", "child"):
        o.update(hair_style=pick(["spiky", "short", "curly"], 1), shirt=pick(["#FFD54F", "#4FC3F7", "#FF8A65", "#81C784"]),
                 pants=pick(["#1565C0", "#37474F", "#5D4037"], 2), head=1.18, scale=0.70, shoes="#E53935")
    else:                                             # man
        o.update(hair_style=pick(["short", "spiky", "curly"], 1), beard=pick([None, "mustache", "full"], 2),
                 shirt=pick(BRIGHT, 3), skirt="#FAF7F0" if kerala and (k & 4) else None,
                 skirt_long=bool(kerala and (k & 4)))
    d = desc.lower()
    if re.search(r"\b(glasses|spectacles|കണ്ണട)", d + desc):
        o["glasses"] = True
    if re.search(r"saree|sari|സാരി", d + desc):
        o.update(skirt_long=True, skirt=o.get("skirt") or o["shirt"])
    if re.search(r"mundu|dhoti|lungi|മുണ്ട്|കൈലി", d + desc):
        o.update(skirt_long=True, skirt=o.get("skirt") or "#FAF7F0")
    if re.search(r"kasavu|കസവ്", d + desc):
        o["skirt_border"] = "#C9A227"
    try:                                              # explicit colour words in the description win ("red shirt")
        from .sheets import parse_outfit
        for key, val in (parse_outfit(desc) or {}).items():
            if key in ("shirt", "pants", "skirt", "hair", "coat", "shoes") and isinstance(val, str) and val.startswith("#"):
                o[key] = val
    except Exception:
        pass
    if not o.get("skirt"):
        o.pop("skirt", None)
    return o


def voice_for(kind: str, lang: str, explicit: str = "") -> tuple[str, str, str]:
    base = (ML_VOICE if lang == "ml" else EN_VOICE).get(kind) or (ML_VOICE if lang == "ml" else EN_VOICE)["man"]
    v, r, p = base
    ex = str(explicit or "")
    m = re.search(r"\b((?:ml|en)-[A-Z]{2}-\w+Neural)\b", ex)
    if m and (m.group(1).startswith("ml-") == (lang == "ml")):
        v = m.group(1)
    elif lang == "ml" and re.search(r"sobhana|female", ex, re.I):
        v = "ml-IN-SobhanaNeural"
    elif lang == "ml" and re.search(r"midhun|\bmale\b", ex, re.I):
        v = "ml-IN-MidhunNeural"
    m = re.search(r"([+-]\d{1,2})%", ex)
    r = m.group(0) if m else r
    m = re.search(r"([+-]\d{1,2})\s*Hz", ex, re.I)
    p = f"{m.group(1)}Hz" if m else p
    return v, r, p


def _hz(p: str) -> int:
    m = re.match(r"([+-]?\d+)", str(p))
    return int(m.group(1)) if m else 0


EN_POOL = {"f": ["en-US-JennyNeural", "en-US-AriaNeural", "en-GB-SoniaNeural", "en-IN-NeerjaNeural", "en-AU-NatashaNeural",
                 "en-US-AnaNeural"],
           "m": ["en-US-GuyNeural", "en-IN-PrabhatNeural", "en-GB-RyanNeural", "en-US-ChristopherNeural",
                 "en-AU-WilliamNeural", "en-CA-LiamNeural"]}


def distinct_voices(cast: dict) -> None:
    """English: every character gets its own edge-tts voice. Two characters on the same base voice (Malayalam has
    only two) must sound apart: pitch >= 12 Hz or rate >= 6 % from each other."""
    used = set()
    for name, c in cast.items():
        if c["voice"].startswith("en-"):
            if c["voice"] in used:
                c["voice"] = next((v for v in EN_POOL.get(c.get("gender", "m"), EN_POOL["m"]) if v not in used), c["voice"])
            used.add(c["voice"])
    seen: list[tuple[str, int, int]] = []
    for name, c in cast.items():
        v, r, p = c["voice"], int(c["rate"].rstrip("%")), _hz(c["pitch"])
        for _ in range(6):
            clash = [s for s in seen if s[0] == v and abs(s[2] - p) < 12 and abs(s[1] - r) < 6]
            if not clash:
                break
            p += 12 if p >= clash[0][2] else -12
        p = max(-40, min(40, p))
        c["pitch"] = f"{'+' if p >= 0 else ''}{p}Hz"
        seen.append((v, r, p))


# ----------------------------------------------------------------------------- parsing
_HEADER = re.compile(r"^\s*(?:\[\s*(?:scene|രംഗം|location|place)?\s*\d*\s*[:\-–]?\s*(?P<a>[^\]]*)\]|"
                     r"(?:#+\s*|(?:scene|രംഗം|location|ഇടം|സ്ഥലം)\s*\d*\s*[:\-–.]\s*|(?:int|ext)\.\s*)(?P<b>.*))\s*$", re.I)
_LINE = re.compile(r"^\s*(?P<name>[^:：\n]{1,28}?)\s*(?:\((?P<paren>[^)]{1,40})\))?\s*[:：]\s*(?P<text>.+)$")
_CHARS_HDR = re.compile(r"^\s*(characters?|cast|കഥാപാത്രങ്ങൾ|കഥാപാത്രം)\s*[:\-]?\s*$", re.I)
_TITLE = re.compile(r"^\s*(title|ടൈറ്റിൽ|പേര്|തലക്കെട്ട്)\s*[:\-]\s*(.+)$", re.I)


def _expr(paren: str | None, text: str) -> str | None:
    s = f"{paren or ''}"
    for k, v in EXPRESSIONS.items():
        if k in s.lower() or k in s:
            return v
    if re.search(r"!\s*$", text) and not paren:
        return "excited"
    if re.search(r"\?\s*$", text):
        return "thinking"
    return None


def parse(text: str, lang: str = "en") -> dict:
    """Story script -> {"title", "characters": {name: desc}, "scenes": [{"header", "lines": [{speaker, text, expr}]}]}."""
    t = L.nfc(str(text or "")).replace("\r\n", "\n")
    t = re.sub(r"[*_`~]{1,3}", "", t)
    title, chars, scenes = None, {}, []
    cur = {"header": None, "lines": []}
    in_chars = False
    for raw in t.split("\n"):
        ln = raw.strip()
        if not ln:
            in_chars = False
            continue
        m = _TITLE.match(ln)
        if m and title is None and not scenes and not cur["lines"]:
            title = m.group(2).strip()
            continue
        if _CHARS_HDR.match(ln):
            in_chars = True
            continue
        if in_chars and (ln.startswith(("[", "#")) or re.match(r"^(scene|രംഗം)\b", ln, re.I)):
            in_chars = False
        if in_chars:
            m = re.match(r"^\s*[-•*]?\s*([^:\-–(]{1,28}?)\s*(?:[:\-–]|\()\s*(.*?)\)?\s*$", ln)
            if m:
                chars[m.group(1).strip()] = m.group(2).strip()
                continue
            in_chars = False
        h = _HEADER.match(ln)
        kw_hdr = re.match(r"^(scene|രംഗം|location|ഇടം|സ്ഥലം)\s*\d*\s*[:\-–.]", ln, re.I)
        if h and (kw_hdr or ln.startswith(("[", "#")) or not _LINE.match(ln)):
            hdr = (h.group("a") or h.group("b") or "").strip()
            if cur["lines"] or cur["header"]:
                scenes.append(cur)
            cur = {"header": hdr, "lines": []}
            continue
        ln = re.sub(r"^\(([^)]{1,60})\)$", r"[\1]", ln)
        if re.match(r"^\[[^\]]{1,60}\]$", ln):         # stage direction "(at the beach)" -> scene change hint
            hint = ln.strip("[]")
            env, _, _ = detect_place(hint)
            if env:
                if cur["lines"] or cur["header"]:
                    scenes.append(cur)
                cur = {"header": hint, "lines": []}
            continue
        m = _LINE.match(ln)
        if m and len(m.group("name").split()) <= 3 and not re.search(r"https?$", m.group("name")):
            name = m.group("name").strip()
            body = re.sub(r"\[[^\]]{0,60}\]|\([^)]{0,40}\)", "", m.group("text")).strip()
            if not body:
                continue
            spk = None if NARRATOR_NAMES.match(name) else name
            cur["lines"].append({"speaker": spk, "text": body, "expr": _expr(m.group("paren"), body)})
        else:
            cur["lines"].append({"speaker": None, "text": ln, "expr": None})
    if cur["lines"]:
        scenes.append(cur)
    for k in [k for k in chars if NARRATOR_NAMES.match(k) or re.match(r"^narrator\b", chars[k] or "", re.I)]:
        chars.pop(k)                                   # a "Narrator - ..." entry is the narration voice, not a character
    for sc in scenes:
        for x in sc["lines"]:
            if x["speaker"] and (NARRATOR_NAMES.match(x["speaker"]) or x["speaker"] not in chars and False):
                x["speaker"] = None
            if x["speaker"] and x["speaker"] not in chars:
                chars[x["speaker"]] = ""
    return {"title": title, "characters": chars, "scenes": [s for s in scenes if s["lines"]]}


def is_story_script(text: str) -> bool:
    n = sum(1 for ln in str(text or "").splitlines() if _LINE.match(ln) and len(_LINE.match(ln).group("name").split()) <= 3)
    return n >= 2


# ----------------------------------------------------------------------------- planning
def _split_long(text: str, lang: str) -> list[str]:
    hi = 13 if lang == "ml" else 20
    if L.words(text) <= hi:
        return [text]
    parts = [p for p in re.split(r"(?<=[.!?।])\s+", text) if p.strip()]
    out, cur = [], ""
    for p in parts:
        if cur and L.words(cur + " " + p) > hi:
            out.append(cur)
            cur = p
        else:
            cur = f"{cur} {p}".strip()
    if cur:
        out.append(cur)
    return out


def plan(parsed: dict, lang: str = "en", narrator_voice: str | None = None, settings: dict | None = None) -> dict:
    """Parsed story -> {"cast": {name: {...look, voice}}, "lines": [{text, speaker, env, voice, rate, pitch, spec}]}."""
    settings = settings or {}
    all_text = " ".join(x["text"] for s in parsed["scenes"] for x in s["lines"]) + " " + \
        " ".join(f"{k} {v}" for k, v in parsed["characters"].items())
    kerala = lang == "ml" or bool(KERALA_HINT.search(all_text)) or bool(L._ML.search(all_text))
    cast = {}
    for name, desc in parsed["characters"].items():
        kind, g = classify(name, desc)
        v, r, p = voice_for(kind, lang, desc)
        cast[name] = {"name": name, "kind": kind, "gender": g, "desc": desc, "look": look_for(name, kind, desc, kerala),
                      "voice": v, "rate": r, "pitch": p}
    if lang == "ml":
        nv = L.ml_voice(narrator_voice or "male")
        nar = (nv, "-8%", "+12Hz" if "Midhun" in nv else "+16Hz")
    else:
        nar = (settings.get("voice") or "en-US-BrianMultilingualNeural", "-4%", "+0Hz")
    cast_n = {"__narrator__": {"voice": nar[0], "rate": nar[1], "pitch": nar[2], "gender": "m"}, **cast}
    distinct_voices(cast_n)
    order = list(cast)
    env, tod, rain = ("kl_house" if kerala else "home"), None, False
    lines = []
    for si, sc in enumerate(parsed["scenes"]):
        e2, t2, r2 = detect_place(sc.get("header") or "", kerala)
        if not e2 and not sc.get("header"):
            # no header: the first narration line may name the place ("At the temple, ...")
            first = next((x["text"] for x in sc["lines"] if not x["speaker"]), "")
            e2, t2b, r2b = detect_place(first, kerala)
            t2, r2 = t2 or t2b, r2 or r2b
        if sc.get("header") and not e2:
            t2b, r2b = detect_place(sc["header"], kerala)[1:]
            t2, r2 = t2 or t2b, r2 or r2b
        if e2 and e2 != env:
            env, rain = e2, r2                          # a new place: weather resets unless said again
        tod = t2 or tod                                 # time of day carries over (continuity)
        rain = r2 or rain if not e2 else r2
        bg = env_name(env, tod, rain)
        present = [n for n in order if any(x["speaker"] == n for x in sc["lines"])][:3]
        if not present and lines:
            present = lines[-1]["spec"]["cast"]
        for li, x in enumerate(sc["lines"]):
            for k, piece in enumerate(_split_long(x["text"], lang)):
                spk = x["speaker"] if x["speaker"] in cast else None
                vc = cast_n[spk] if spk else cast_n["__narrator__"]
                spec = {"type": "dialogue", "bg": bg, "cast": present, "speaker": spk, "say": piece if spk else "",
                        "expr": x.get("expr"), "scene_no": si, "scene_start": li == 0 and k == 0,
                        "place": (sc.get("header") or "") if li == 0 and k == 0 else ""}
                lines.append({"text": piece, "speaker": spk, "voice": vc["voice"], "rate": vc["rate"],
                              "pitch": vc["pitch"], "spec": spec, "scene_no": si})
    return {"cast": cast, "narrator": cast_n["__narrator__"], "lines": lines, "kerala": kerala}


# ----------------------------------------------------------------------------- writing from an idea
def write_from_idea(idea: str, lang: str = "en", mode: str = "short", seconds: float | None = None) -> str:
    """LLM writes a dialogue story in the script format above (Malayalam: colloquial spoken Malayalam)."""
    from . import llm
    n_lines = 12 if mode == "short" else 40
    if seconds:
        n_lines = max(6, min(60, int(seconds / (6.5 if lang == "ml" else 5.5))))
    places = "house, kitchen, paddy field, temple, church, mosque, beach, backwaters, river, market, school, road, hills"
    ml = lang == "ml"
    prompt = f"""Write a short heart-warming story for a YouTube {'Short' if mode == 'short' else 'video'} as a DIALOGUE script.
Idea: {idea}
Language: {'Malayalam (spoken, colloquial Kerala Malayalam as families really talk - not formal written style; Malayalam script only; character names in Malayalam script)' if ml else 'English (simple, warm, natural spoken lines)'}
2-4 characters. About {n_lines} lines in total, each line max {12 if ml else 18} words. Use 2-4 scenes in places like: {places}.
Return JSON: {{"title": "{'Malayalam title (max 60 chars)' if ml else 'title max 60 chars'}", "title_en": "English title",
 "description": "{'2 Malayalam sentences' if ml else '2 sentences'}", "tags": ["6-10 English keywords"],
 "characters": [{{"name": "...", "desc": "English: who they are (grandmother / 8 year old boy / father ...), clothes"}}],
 "scenes": [{{"place": "one of the places", "time": "morning|day|evening|night", "rain": false,
             "lines": [{{"speaker": "a character name or Narrator", "text": "...", "emotion": "happy|sad|surprised|thinking|excited|"}}]}}]}}
Start with one short Narrator line; end with a warm last line."""

    def _v(d):
        if not isinstance(d.get("scenes"), list) or not d["scenes"]:
            return "scenes missing"
        if not d.get("characters"):
            return "characters missing"
        n = sum(len(s.get("lines") or []) for s in d["scenes"])
        if n < max(4, n_lines // 2):
            return f"only {n} lines - write about {n_lines}"
        if ml and L.ml_ratio(" ".join(str(x.get("text")) for s in d["scenes"] for x in s.get("lines") or [])) < 0.6:
            return "the lines must be in Malayalam script"
        return None
    d = llm.complete_json(prompt, "You are a children's story writer and screenwriter. Strict JSON only.", _v,
                          temperature=0.8, attempts=3, rotate_after=1)
    out = [f"Title: {d.get('title') or idea}", "Characters:"]
    for c in d["characters"]:
        out.append(f"{c.get('name')} - {c.get('desc') or ''}")
    out.append("")
    for s in d["scenes"]:
        out.append(f"[Scene: {s.get('place') or ''}, {s.get('time') or ''}{', rain' if s.get('rain') else ''}]")
        for x in s.get("lines") or []:
            emo = f" ({x['emotion']})" if x.get("emotion") else ""
            out.append(f"{x.get('speaker') or 'Narrator'}{emo}: {x.get('text')}")
    txt = "\n".join(out)
    _PACK["last"] = {k: d.get(k) for k in ("title", "title_en", "description", "tags")}
    return txt


_PACK: dict = {}


# ----------------------------------------------------------------------------- script dict for the pipeline
def build(text: str | None = None, idea: str | None = None, lang: str = "en", mode: str = "short",
          voice: str | None = None, seconds: float | None = None) -> dict:
    """-> pipeline script dict (scenes with per-line voices + dialogue specs) + {"story_cast": looks}."""
    from .config import load_settings
    lang = L.norm_lang(lang)
    if text and L.ml_ratio(text) > 0.5:
        lang = "ml"
    _PACK.clear()
    if not (text and text.strip()):
        if not idea:
            raise ValueError("A story needs a script or an idea")
        text = write_from_idea(idea, lang, mode, seconds)
        log.info("Story written from the idea %r", idea[:80])
    parsed = parse(text, lang)
    if not parsed["scenes"]:
        raise ValueError("The story script has no lines")
    p = plan(parsed, lang, voice, load_settings())
    scenes = []
    for ln in p["lines"]:
        sp = ln["spec"]
        scenes.append({"text": ln["text"], "anim": sp, "voice": ln["voice"], "rate": ln["rate"], "pitch": ln["pitch"],
                       "speaker": ln["speaker"], "keywords": [], "mood": "calm", "story_line": True,
                       "no_captions": bool(ln["speaker"]), "image_prompt": sp["bg"]})
    if lang == "ml":                                   # narrated Malayalam CTA at the end (all characters on screen)
        last = scenes[-1]["anim"]
        nar = p["narrator"]
        scenes.append({"text": L.ML_CTA, "text_en": "Follow for more stories.", "anim": {**last, "speaker": None, "say": "",
                       "scene_start": False, "place": "", "wave": True, "cast": list(p["cast"])[:3]},
                       "voice": nar["voice"], "rate": nar["rate"], "pitch": nar["pitch"], "speaker": None, "keywords": [],
                       "mood": "calm", "story_line": True, "ml_cta": True, "no_captions": False})
    pack = _PACK.get("last") or {}
    title = parsed.get("title") or pack.get("title") or (idea or scenes[0]["text"])[:60]
    topic = (pack.get("title_en") or idea or title)[:100]
    names = ", ".join(p["cast"])
    desc = pack.get("description") or (f"{title} - ഒരു കുഞ്ഞു കഥ." if lang == "ml" else f"{title} - a short animated story.")
    script = {"mode": mode, "format": "standard", "topic": topic, "category": "story", "story": "story_video",
              "kind": "story", "title": title[:95], "alt_titles": [], "hook_text": title[:40], "scenes": scenes,
              "description": desc + (f"\n\n{names}" if names else ""), "hashtags": ["#Shorts", "#Story"] if mode == "short"
              else ["#Story"], "tags": (pack.get("tags") or []) + ["story", "animated story", "kerala"
                                                                    if p["kerala"] else "family story"],
              "sources": [], "language": lang, "captions": "ml" if lang == "ml" else None, "story_video": True,
              "title_en": pack.get("title_en"), "hook_text_en": (pack.get("title_en") or "")[:60] or None,
              "word_count": sum(L.words(s["text"]) for s in scenes), "user_script": True,
              "story_cast": {n: {**c["look"], "_name": n, "_kind": c["kind"]} for n, c in p["cast"].items()},
              "story_voices": {n: {k: c[k] for k in ("voice", "rate", "pitch", "kind")} for n, c in p["cast"].items()},
              "story_text": text}
    script["story_voices"]["Narrator"] = dict(p["narrator"])
    log.info("Story: %r, %d lines, %d scenes, cast %s", title, len(scenes), len(parsed["scenes"]),
             {n: (c["kind"], c["voice"].split("-")[2], c["rate"], c["pitch"]) for n, c in p["cast"].items()})
    return script


def voice_lines(scenes: list[dict], workdir: Path, settings: dict) -> float:
    """Each line in its character's voice (rate / pitch preset). A failing voice falls back to the narrator voice."""
    from .tts import synthesize
    total = 0.0
    prev_scene = None
    for i, sc in enumerate(scenes):
        try:
            res = synthesize(sc["text"], workdir / f"tts_{i:03d}.mp3", sc["voice"], sc.get("rate", "+0%"), sc.get("pitch", "+0Hz"))
        except Exception as e:
            log.warning("line %d voice %s failed (%s) - plain voice", i, sc["voice"], str(e)[:80])
            res = synthesize(sc["text"], workdir / f"tts_{i:03d}.mp3", sc["voice"])
        sc["audio"], sc["audio_duration"], sc["words_rel"] = res["path"], res["duration"], res["words"]
        sc["tts_engine"] = res.get("voice", sc["voice"])
        nxt = scenes[i + 1] if i + 1 < len(scenes) else None
        if nxt is None:
            gap = 0.6
        elif nxt["anim"].get("scene_no") != sc["anim"].get("scene_no"):
            gap = 0.85                                  # scene change: a breath while the place blends over
        elif nxt.get("speaker") != sc.get("speaker"):
            gap = 0.32
        else:
            gap = 0.18
        sc["gap"] = gap
        total += res["duration"] + gap
        prev_scene = sc["anim"].get("scene_no")
    _ = prev_scene
    return total


def run(text: str | None = None, idea: str | None = None, language: str = "en", mode: str = "short",
        voice: str | None = None, post: str = "verify", upload: bool = True, record_history: bool = True,
        theme: str | None = None, seconds: float | None = None, manual: bool = True) -> dict:
    from . import pipeline
    script = build(text, idea, language, mode, voice, seconds)
    return pipeline.run(mode=mode, upload=upload, record_history=record_history, post=post, manual=manual,
                        theme=theme or "flat-cartoon", language=script["language"], story=script,
                        niche_obj={"niche": "Stories", "description": "animated family stories", "categories": [],
                                   "provider": "story"})
