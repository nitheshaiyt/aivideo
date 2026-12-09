"""fix-9: character & style sheets - turn the owner's JSON / free text / reference images into things the renderer,
the narrator voice and the writer actually use.

Everything here is fail-safe and free (no model calls, no keys): colour names, outfit words, species, voice words,
palette extraction from images and portrait detection use plain Python / Pillow / numpy (+ OpenCV when installed).

Supported sheet keys are listed in SUPPORTED_KEYS (shown in the dashboard "Show supported keys" box)."""
from __future__ import annotations

import colorsys
import json
import logging
import re
from pathlib import Path

log = logging.getLogger("shortsgen.sheets")

# ----------------------------------------------------------------------------- documented keys (dashboard help)
SUPPORTED_KEYS = {
    "character": {
        "name / role / age": "name goes to the writer brief; role/age are brief-only",
        "species": "human (default) or owl, cat, fox, dog, bear, rabbit, panda (drawn as an animal head on the host); "
                   "other animals get round ears + muzzle in the given colour",
        "appearance.hair / hair": "colour word(s) + style words: bun, ponytail, curly, wavy, spiky, bob, short, long, bald",
        "appearance.skin / skin": "tone words (fair, warm, tan, olive, brown, dark) or a colour/hex; 'freckles' draws freckles",
        "appearance.accessories / accessories": "glasses, hat/cap/straw/crown/chef hat, beard/mustache, flower (any colour), "
                                                "headphones, scarf, backpack, headband",
        "outfit": "free text or object: '<colour> <garment>' pairs - sweater/shirt/top/dress, jacket/coat/cardigan/tweed, "
                  "skirt, pants/jeans/shorts, shoes/boots, scarf, tie, apron; 'plaid/checked/tartan', 'off-shoulder', "
                  "'tweed' (brown) and 'denim' (blue) are understood",
        "skin, hair, shirt, pants, skirt, shoes, coat, collar, backpack, sash, belt, stripes": "a hex colour OR a colour name",
        "hair_style, hat, beard": "bald|short|spiky|bob|curly|bun, a hat name, mustache|full",
        "palette": "list or object of colours (hex or names): shirt colour fallback for the character",
        "voice": "narration voice: male/female, soft/gentle/soothing/calm, warm, deep, energetic/upbeat, slow/fast, "
                 "british/indian/australian, or an exact name like en-US-AvaNeural (Malayalam videos: gender picks "
                 "Sobhana/Midhun)",
        "personality, catchphrases, tone": "lists or text -> the writer's brief (catchphrases used sparingly, English only)",
        "consistency": "the look is the same in every video while the sheet is active (always on) + shown to the writer",
        "host_mode": "'image' (default when a reference image exists): the portrait from your image is also shown as on-screen "
                     "host (intro card + corner avatar) next to the drawn host; 'cartoon': drawn host only",
        "portrait": "which uploaded image (1-4) holds the portrait; or portrait_box [x,y,w,h] as fractions of that image",
    },
    "style": {
        "palette": "list (primary, secondary, accent, ...) or object {primary, secondary, accent, ink, text, bg_top, "
                   "bg_bottom}; hex or colour names. 5 colours are sorted automatically (lightest = background, "
                   "darkest = ink/text, then by saturation)",
        "caption": "{primary, keyword, outline} colours",
        "mood / visual_style / pacing / background_world / captions / music": "words go to the writer; 'background_world' "
                                                                              "words also pick the scene world when it matches one",
        "texture": "'auto' (default with images) | 'off' - blurred background texture from your reference image",
        "images": "up to 4 reference images: a palette is extracted when the JSON has none; a soft blurred texture and a "
                  "colour tint of the backgrounds are derived from them",
    },
}

# ----------------------------------------------------------------------------- colours
COLORS = {
    "black": "#1E1B1A", "white": "#FFFFFF", "grey": "#9E9E9E", "gray": "#9E9E9E", "silver": "#C0C4C8", "charcoal": "#37474F",
    "red": "#E53935", "crimson": "#C62828", "maroon": "#7B1F2B", "burgundy": "#6D1B2F", "pink": "#F48FB1", "rose": "#E57394",
    "blush": "#F4B6C2", "magenta": "#D81B8F", "purple": "#7E57C2", "violet": "#7C4DFF", "lavender": "#B9A5E6", "lilac": "#C8A8E0",
    "orange": "#FB8C00", "coral": "#FF7F6B", "peach": "#FFBE98", "apricot": "#FFC08A", "yellow": "#FDD835", "mustard": "#D9A520",
    "gold": "#E0B22E", "golden": "#E0B22E", "blonde": "#D9A441", "blond": "#D9A441", "ginger": "#C8662B", "auburn": "#A23E2B",
    "green": "#43A047", "olive": "#7C8B3A", "lime": "#9CCC2F", "mint": "#9AE0C0", "sage": "#9CAF88", "emerald": "#1E9E6A",
    "teal": "#1F9E9A", "turquoise": "#2EC4C0", "cyan": "#26C6DA", "aqua": "#4DD0E1", "blue": "#3D5AFE", "navy": "#1F2A5A",
    "sky": "#6BB8F0", "azure": "#3FA0F0", "indigo": "#3F51B5", "denim": "#3A5F8F",
    "brown": "#7A4A24", "chestnut": "#7B4A2B", "chocolate": "#4E2E1B", "tan": "#C8A165", "beige": "#E0C9A6", "khaki": "#C3B27C",
    "cream": "#F3E3C3", "ivory": "#F8F1DC", "sand": "#DCC9A0", "camel": "#C19A6B", "tweed": "#8B6B4A", "copper": "#B8693A",
    "rust": "#B5481F", "wine": "#722F37", "raven": "#1E1B1A", "jet": "#1E1B1A", "platinum": "#E6E1D0", "ash": "#A9A39A",
}
_MODS = {"light": ("#FFFFFF", 0.38), "pale": ("#FFFFFF", 0.5), "soft": ("#FFFFFF", 0.25), "pastel": ("#FFFFFF", 0.5),
         "dusty": ("#9E9E9E", 0.3), "dark": ("#000000", 0.38), "deep": ("#000000", 0.3), "bright": ("#FFFFFF", 0.0)}
_NAME_RE = re.compile(r"\b(?:(light|pale|soft|pastel|dusty|dark|deep|bright)[ -])?(" +
                      "|".join(sorted(COLORS, key=len, reverse=True)) + r")\b", re.I)
HEX = re.compile(r"^#(?:[0-9A-Fa-f]{6}|[0-9A-Fa-f]{3})$")


def _rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _hex(rgb) -> str:
    return "#{:02X}{:02X}{:02X}".format(*(max(0, min(255, int(round(v)))) for v in rgb))


def mix(a: str, b: str, k: float) -> str:
    ra, rb = _rgb(a), _rgb(b)
    return _hex([ra[i] + (rb[i] - ra[i]) * k for i in range(3)])


def lum(h: str) -> float:
    r, g, b = (v / 255 for v in _rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def sat(h: str) -> float:
    r, g, b = (v / 255 for v in _rgb(h))
    return colorsys.rgb_to_hsv(r, g, b)[1]


def to_hex(v) -> str | None:
    """'#7a4b2a' | '#abc' | 'dark brown' | 'cream' -> '#RRGGBB' (None when not a colour)."""
    if not isinstance(v, str):
        return None
    v = v.strip()
    if HEX.match(v):
        return _hex(_rgb(v))
    found = find_colors(v)
    return found[0] if found and len(v.split()) <= 3 else None


def find_colors(text: str) -> list[str]:
    """All colours named in a text, in order ('dark brown hair, cream sweater' -> [dark brown, cream])."""
    out = []
    for m in _NAME_RE.finditer(text or ""):
        base = COLORS[m.group(2).lower()]
        mod = (m.group(1) or "").lower()
        if mod in _MODS and _MODS[mod][1]:
            base = mix(base, *_MODS[mod])
        out.append(base)
    out += [_hex(_rgb(h)) for h in re.findall(r"#(?:[0-9A-Fa-f]{6})\b", text or "")]
    return out


# ----------------------------------------------------------------------------- text -> look
SKIN_TONES = [(r"\b(porcelain|very fair|pale|fair)\b", "#FFDCC2"), (r"\b(light)\b", "#F6C9A7"),
              (r"\b(warm|golden|peach|natural|tan(?:ned)?|olive|wheat)\b", "#E3A87F"),
              (r"\b(medium|brown|caramel|bronze)\b", "#C68A62"), (r"\b(dark|deep|ebony|espresso)\b", "#6B4226")]
HAIR_STYLES = [(r"\bbald|shaved head\b", "bald"), (r"\bbun|top ?knot|updo\b", "bun"), (r"\bcurl|afro|coil|frizz\b", "curly"),
               (r"\bspik(y|ed)|mohawk|messy short\b", "spiky"), (r"\bbob|pigtail|ponytail|braid|long|wavy|shoulder\b", "bob"),
               (r"\bshort|crew|buzz|pixie|cropped\b", "short")]
HATS = [(r"\bstraw hat|sun ?hat|farmer", "straw"), (r"\b(safari|explorer|pith)\b", "safari"), (r"\b(hard ?hat|helmet)\b", "hardhat"),
        (r"\b(crown|tiara)\b", "crown"), (r"\b(chef|toque)\b", "toque"), (r"\bviking\b", "viking"), (r"\bpirate|tricorn", "tricorn"),
        (r"\b(cap|baseball|beanie|beret|bonnet|hat)\b", "cap")]
SPECIES = [(r"\bowl\b", "owl"), (r"\b(cat|kitten|kitty|feline)\b", "cat"), (r"\b(fox|vixen)\b", "fox"),
           (r"\b(dog|puppy|pup|wolf|canine)\b", "dog"), (r"\b(bear|teddy)\b", "bear"), (r"\b(rabbit|bunny|hare)\b", "rabbit"),
           (r"\bpanda\b", "panda"), (r"\b(mouse|rat|hamster|squirrel|monkey|lion|tiger|raccoon|penguin|bird|animal|creature|"
                                      r"robot|dragon)\b", "generic")]
FUR = {"owl": "#8D6E4A", "cat": "#D9A066", "fox": "#E8772E", "dog": "#C9A074", "bear": "#7A5230", "rabbit": "#EDEDED",
       "panda": "#FAFAFA", "generic": "#B58B5C"}
# garment word -> rig slot
GARMENTS = [(r"\b(sweater|jumper|pullover|hoodie|sweatshirt|t-?shirt|tee|shirt|blouse|top|tank|polo|dress|kurta|tunic|gown)\b", "shirt"),
            (r"\b(jacket|coat|blazer|cardigan|tweed|parka|raincoat|waistcoat|vest|lab coat)\b", "coat"),
            (r"\bskirt\b", "skirt"), (r"\b(pants|trousers|jeans|leggings|shorts|slacks|chinos)\b", "pants"),
            (r"\b(shoes|boots|sneakers|trainers|sandals|heels|loafers)\b", "shoes"),
            (r"\b(scarf|shawl|sash|stole)\b", "sash"), (r"\b(tie|bow ?tie)\b", "tie"), (r"\bapron\b", "apron"),
            (r"\bbelt\b", "belt"), (r"\b(backpack|rucksack|satchel)\b", "backpack"), (r"\b(collar)\b", "collar")]
MATERIAL = {"tweed": "#8B6B4A", "denim": "#3A5F8F", "leather": "#5D4037", "wool": "#D8C8B0", "knit": None}


def _first(rules, text):
    for rx, val in rules:
        if re.search(rx, text or "", re.I):
            return val
    return None


def _flat(v) -> str:
    if isinstance(v, str):
        return v
    if isinstance(v, (list, tuple)):
        return ", ".join(_flat(x) for x in v)
    if isinstance(v, dict):
        return ", ".join(f"{k}: {_flat(x)}" for k, x in v.items())
    return "" if v is None else str(v)


def parse_outfit(text: str) -> dict:
    """'cream knitted off-shoulder sweater and brown plaid skirt' -> {shirt, skirt, plaid:'skirt', offshoulder: True}.
    Each comma / 'and' / 'with' clause is read as '<colour> ... <garment>' (colour before the garment word, else after)."""
    o: dict = {}
    t = (text or "").lower()
    if re.search(r"off[- ]the[- ]shoulder|off[- ]shoulder|bare shoulder", t):
        o["offshoulder"] = True
    for clause in re.split(r",|;|\band\b|\bwith\b|&|\+|\bover\b", t):
        clause = clause.strip()
        if not clause:
            continue
        slot = _first(GARMENTS, clause)
        if not slot:
            continue
        cols = find_colors(clause)
        mat = next((v for k, v in MATERIAL.items() if v and re.search(rf"\b{k}\b", clause)), None)
        col = cols[0] if cols else mat
        if slot == "coat" and re.search(r"\btweed\b", clause) and not cols:
            col = MATERIAL["tweed"]
        if col and slot not in o:
            o[slot] = col
        if re.search(r"\b(plaid|checked|check|tartan|gingham|flannel)\b", clause):
            o["plaid"] = slot
        if re.search(r"\bstriped?\b", clause) and slot == "shirt":
            o["stripes"] = mix(col or "#FFFFFF", "#FFFFFF", 0.7)
        if re.search(r"\bglasses|spectacles\b", clause):
            o["glasses"] = True
    if re.search(r"\b(glasses|spectacles|eyeglasses)\b", t):
        o["glasses"] = True
    hat = _first(HATS, t)
    if hat and re.search(r"\b(hat|cap|beanie|beret|crown|tiara|toque|helmet|bonnet)\b", t):
        o["hat"] = hat
    if re.search(r"\b(beard|goatee)\b", t):
        o["beard"] = "full"
    elif re.search(r"\b(mustache|moustache)\b", t):
        o["beard"] = "mustache"
    if re.search(r"\bheadphones?\b", t):
        o["headphones"] = "#212121"
    if re.search(r"\bheadband\b", t):
        o["headband"] = "#FFFFFF"
    return o


def character_profile(sheet: dict | None) -> dict:
    """Normalised, renderer-ready look + writer/voice info for a character sheet. {} when the sheet is empty."""
    if not sheet:
        return {}
    raw = (sheet.get("text") or "").strip()
    d: dict = {}
    if raw.startswith("{"):
        try:
            j = json.loads(raw)
            d = j if isinstance(j, dict) else {}
        except ValueError:
            d = {}
    ap = d.get("appearance") if isinstance(d.get("appearance"), dict) else {}
    get = lambda *keys: next((x for k in keys for x in (ap.get(k), d.get(k)) if x not in (None, "", [], {})), None)  # noqa: E731
    free = "" if d else raw                       # plain-text sheet: scan the whole text for look words
    look: dict = {}
    # --- species
    sp_txt = _flat(get("species", "type")) + " " + (free if not d else "")
    species = None
    if sp_txt.strip() and not re.search(r"\bhuman|person|man\b|woman|girl|boy\b", sp_txt, re.I):
        species = _first(SPECIES, sp_txt)
    if species:
        look["species"] = species
    # --- hair / skin / accessories
    hair_t = _flat(get("hair")) or (free if free else "")
    skin_t = _flat(get("skin", "complexion")) or ""
    if hair_t and not (species and species != "generic" and not get("hair")):
        hc = find_colors(hair_t if d else " ".join(re.findall(r"[^.,;]*\bhair\b[^.,;]*", free, re.I)))
        if hc:
            look["hair"] = hc[0]
        hs = _first(HAIR_STYLES, hair_t if d else " ".join(re.findall(r"[^.,;]*\bhair\b[^.,;]*", free, re.I)))
        if hs:
            look["hair_style"] = hs
    st = skin_t + (" " + free if free else "")
    if skin_t or free:
        hx = to_hex(skin_t) if skin_t and not re.search(r"warm|fair|pale|natural|complexion|tone", skin_t, re.I) else None
        tone = _first(SKIN_TONES, skin_t or "")
        if hx or tone:
            look["skin"] = hx or tone
        if re.search(r"freckle", st, re.I):
            look["freckles"] = True
    acc_t = _flat(get("accessories", "accessory")) + " " + _flat(d.get("outfit")) + " " + free
    fl = re.search(r"([\w -]{0,24})\bflowers?\b", acc_t, re.I)
    if fl:
        cs = find_colors(fl.group(1))
        look["flower"] = cs[-1] if cs else "#FFFFFF"
    # --- outfit text (+ appearance/accessories words like 'round glasses')
    of_t = _flat(d.get("outfit")) if d else ""
    parsed = parse_outfit(of_t + ", " + _flat(get("accessories", "accessory")) + ", " + free)
    look.update({k: v for k, v in parsed.items() if v})
    # --- explicit keys win (hex or colour name)
    for k in ("skin", "hair", "shirt", "pants", "skirt", "shoes", "coat", "collar", "backpack", "sash", "belt", "stripes",
              "tie", "apron", "headphones", "headband", "fur"):
        v = to_hex(d.get(k)) if k in d else None
        if v:
            look[k if k != "fur" else "skin"] = v
    if d.get("hair_style") in ("short", "spiky", "bob", "curly", "bun", "bald"):
        look["hair_style"] = d["hair_style"]
    if d.get("hat") in ("cap", "safari", "hardhat", "crown", "tricorn", "viking", "laurel", "nemes", "knight", "toque", "straw"):
        look["hat"] = d["hat"]
    if d.get("beard") in ("mustache", "full"):
        look["beard"] = d["beard"]
    if d.get("glasses") in (True, "true", "yes"):
        look["glasses"] = True
    # --- palette colours (hex or names) as fallbacks
    pal = _palette_list(d.get("palette"))
    if pal and "shirt" not in look:
        look["shirt"] = pal[0]
    # --- derived rig details
    if look.get("skirt") and "pants" not in look:
        look["pants"] = look.get("skin") or "#E3A87F"            # bare legs under a skirt
    if species:
        look["skin"] = look.get("skin") if (d.get("skin") or d.get("fur")) else FUR.get(species, FUR["generic"])
        look["hair_style"] = "bald"
        look.pop("beard", None)
    if re.search(r"\b(female|woman|girl|she|her|feminine|lady)\b", " ".join([_flat(d.get("gender")), _flat(d.get("voice")), _flat(d.get("role")), free])
                 , re.I) or look.get("skirt"):
        look["lashes"] = True
    vt = _flat(d.get("voice")) if d else _flat(re.findall(r"voice[^.\n]*", free, re.I))
    out = {
        "name": str(d.get("name") or sheet.get("name") or "")[:60],
        "look": {k: v for k, v in look.items() if v not in (None, "", False) or k in ("freckles",)},
        "voice": vt,
        "personality": _as_list(d.get("personality"), split=True)[:10],
        "catchphrases": _as_list(d.get("catchphrases") or d.get("catchphrase") or d.get("catch_phrases")),
        "host_mode": str(d.get("host_mode") or "").lower(),
        "portrait": d.get("portrait"), "portrait_box": d.get("portrait_box"),
        "consistency": _flat(d.get("consistency")),
        "role": _flat(d.get("role")), "age": _flat(d.get("age")), "tone": _flat(d.get("tone")),
        "description": raw[:600] if not d else "",
        "gender": ("female" if look.get("lashes") else ("male" if re.search(r"\b(male|man|boy|he|his|masculine)\b", _flat(d.get("gender")) + " " + vt, re.I) else "")),
        "appearance_text": "; ".join(x for x in (_flat(ap) if ap else "", _flat(d.get("outfit")), _flat(d.get("species"))) if x),
    }
    return out


def _as_list(v, split: bool = False) -> list[str]:
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    if isinstance(v, str) and v.strip():
        return [x.strip() for x in (re.split(r"[,;]", v) if split else [v]) if x.strip()]
    return []


def _palette_list(pal) -> list[str]:
    if isinstance(pal, dict):
        pal = list(pal.values())
    if isinstance(pal, str):
        pal = re.split(r"[,;/]| and ", pal)
    out = []
    for v in (pal if isinstance(pal, list) else []):
        h = to_hex(str(v)) if isinstance(v, str) else None
        if h:
            out.append(h)
    return out


def character_overrides(sheet: dict | None, image_colors: dict | None = None) -> dict | None:
    """Outfit overrides for the rig - None when the sheet has no usable look."""
    prof = character_profile(sheet)
    look = dict((prof or {}).get("look") or {})
    for k, v in (image_colors or {}).items():            # reference-image colours only fill what the sheet left open
        if k not in look and k in ("skin", "hair", "shirt") and v:
            look[k] = v
    ov = {k: v for k, v in look.items() if v not in (None, "")}
    return ov or None


# ----------------------------------------------------------------------------- style sheet
def _luma_sorted(cols):
    return sorted(cols, key=lum)


def theme_palette_from(colors: list[str]) -> dict:
    """Map 2-6 arbitrary colours to theme roles: lightest -> background, darkest -> ink/text, the rest by how strong
    (saturation x brightness) they are -> primary / secondary / accent."""
    cols = list(dict.fromkeys(colors))
    if not cols:
        return {}
    if len(cols) == 1:
        c = cols[0]
        cols = [c, mix(c, "#FFFFFF", 0.7), mix(c, "#000000", 0.6)]
    by_l = _luma_sorted(cols)
    ink, bg = by_l[0], by_l[-1]
    rest = [c for c in cols if c not in (ink, bg)] or [by_l[len(by_l) // 2]]
    rest.sort(key=lambda c: -(sat(c) * (0.35 + lum(c))))
    primary = rest[0]
    secondary = rest[1] if len(rest) > 1 else mix(primary, "#FFFFFF", 0.35)
    accent = rest[2] if len(rest) > 2 else mix(secondary, bg, 0.4)
    return {"primary": primary, "secondary": secondary, "accent": accent, "ink": ink, "text": ink,
            "bg_top": bg, "bg_bottom": mix(bg, accent, 0.4),
            "text_on_primary": "#FFFFFF" if lum(primary) < 0.55 else ink, "bg_shapes": [bg, secondary, accent, primary][:4],
            "series": [primary, secondary, accent, mix(primary, ink, 0.3), mix(secondary, bg, 0.3), mix(accent, ink, 0.2)]}


def style_profile(sheet: dict | None) -> dict:
    """{palette: {role: hex}, caption: {...}, world: str|None, texture: 'auto'|'off', notes} from a style sheet's JSON."""
    raw = ((sheet or {}).get("text") or "").strip()
    d: dict = {}
    if raw.startswith("{"):
        try:
            j = json.loads(raw)
            d = j if isinstance(j, dict) else {}
        except ValueError:
            d = {}
    out: dict = {"palette": {}, "caption": {}, "texture": str(d.get("texture") or "auto").lower(), "world": None}
    pal = d.get("palette")
    if not pal and not d and raw:
        pal = find_colors(raw)[:6] or None            # plain text: colour words in it
    if isinstance(pal, dict):
        roles = {}
        for k, v in pal.items():
            h = to_hex(v) if isinstance(v, str) else None
            if h:
                roles[str(k)] = h
        out["palette"] = roles
    else:
        cols = _palette_list(pal)
        if len(cols) >= 4:
            out["palette"] = theme_palette_from(cols)
        elif cols:
            out["palette"] = dict(zip(("primary", "secondary", "accent"), cols))
    cap = d.get("caption") if isinstance(d.get("caption"), dict) else {}
    for k in ("primary", "keyword", "outline"):
        h = to_hex(cap.get(k)) if isinstance(cap.get(k), str) else None
        if h:
            out["caption"][k] = h
    wtxt = _flat(d.get("background_world") or d.get("world") or "")
    if wtxt:
        try:
            from .anim.world import ENVS, ENV_ALIASES
            for w in re.findall(r"[a-z_]+", wtxt.lower()):
                if w in ENVS or w in ENV_ALIASES:
                    out["world"] = ENV_ALIASES.get(w, w)
                    break
        except Exception:
            pass
    return out


# ----------------------------------------------------------------------------- voices
EN_VOICES = {("female", "soft"): "en-US-AvaNeural", ("female", "warm"): "en-US-JennyNeural", ("female", "bright"): "en-US-AriaNeural",
             ("female", "calm"): "en-US-AvaNeural", ("female", None): "en-US-AriaNeural",
             ("male", "deep"): "en-US-ChristopherNeural", ("male", "warm"): "en-US-AndrewNeural", ("male", "soft"): "en-US-GuyNeural",
             ("male", "bright"): "en-US-GuyNeural", ("male", "calm"): "en-US-AndrewNeural", ("male", None): "en-US-BrianNeural"}
ACCENTS = {"british": ("en-GB-SoniaNeural", "en-GB-RyanNeural"), "uk": ("en-GB-SoniaNeural", "en-GB-RyanNeural"),
           "indian": ("en-IN-NeerjaNeural", "en-IN-PrabhatNeural"), "australian": ("en-AU-NatashaNeural", "en-AU-WilliamMultilingualNeural"),
           "irish": ("en-IE-EmilyNeural", "en-IE-ConnorNeural"), "canadian": ("en-CA-ClaraNeural", "en-CA-LiamNeural")}


def voice_from_text(text: str, gender_hint: str = "") -> dict:
    """'Soft, gentle, soothing female voice' -> {voice, rate, pitch, gender, edge: bool}. {} when nothing recognised."""
    t = (text or "").lower()
    if not t.strip() and not gender_hint:
        return {}
    exact = re.search(r"\b([a-z]{2}-[A-Z]{2}-[A-Za-z]+Neural)\b", text or "")
    g = "female" if re.search(r"\b(female|woman|girl|feminine|lady)\b", t) else \
        "male" if re.search(r"\b(male|man|boy|masculine|guy)\b", t) else (gender_hint or "")
    soft = bool(re.search(r"soft|gentle|soothing|calm|whisper|asmr|relax|quiet|sleep|serene|mellow", t))
    warm = bool(re.search(r"warm|friendly|kind|cozy|cosy", t))
    deep = bool(re.search(r"deep|low|bass|gravel|rich|authorit|baritone", t))
    energ = bool(re.search(r"energetic|excited|upbeat|lively|enthusiastic|bubbly|cheerful|playful", t))
    bright = bool(re.search(r"bright|high|young|sweet|clear", t))
    rate = 0
    pitch = 0
    if soft:
        rate, pitch = -8, -2
    if re.search(r"\bslow", t):
        rate = min(rate, -10)
    if energ:
        rate, pitch = max(rate, 0) + 8, 3
    if re.search(r"\b(fast|quick|brisk)\b", t):
        rate = max(rate, 10)
    if deep:
        pitch -= 6
    if bright and not soft:
        pitch += 3
    if warm and not soft and not energ:
        rate -= 3
    out = {"gender": g, "rate": rate, "pitch": pitch}
    if exact:
        out["voice"] = exact.group(1)
        out["edge"] = True
        return out
    if not (g or soft or warm or deep or energ or bright or any(a in t for a in ACCENTS)):
        return {}
    acc = next((v for k, v in ACCENTS.items() if re.search(rf"\b{k}\b", t)), None)
    if acc:
        out["voice"] = acc[0] if g == "female" else acc[1]
    else:
        style = "soft" if soft else "warm" if warm else "deep" if deep else "bright" if (energ or bright) else None
        if not g:
            return out | {"voice": None}           # no gender word: keep the default voice, still adjust pace/pitch
        out["voice"] = EN_VOICES.get((g, style)) or EN_VOICES[(g, None)]
    out["edge"] = True
    return out


def apply_voice(settings: dict, prof: dict, lang: str, explicit_voice: str | None = None) -> dict:
    """Return settings with the character sheet's voice words applied (copy). Malayalam keeps its ml-IN voices
    (the gender word picks Sobhana / Midhun); English picks an edge-tts voice + rate/pitch."""
    if not prof or not (prof.get("voice") or prof.get("gender")):
        return settings
    v = voice_from_text(prof.get("voice", ""), prof.get("gender", ""))
    if not v:
        return settings
    import copy
    s = copy.deepcopy(settings)
    if lang == "ml":
        if not explicit_voice and v.get("gender") in ("female", "male"):
            from .language import ml_voice
            s["voice"] = ml_voice(v["gender"])
        try:                                   # the natural-Malayalam tuning belongs to the voice that is actually used
            from . import mlvoice
            if mlvoice.enabled():
                s["voice_pitch"] = mlvoice.CFG["pitch_female" if "Sobhana" in s["voice"] else "pitch_male"]
        except Exception:
            pass
    elif v.get("voice"):
        s["voice"] = v["voice"]
    if v.get("rate") or v.get("pitch"):
        cur = int(re.sub(r"[^\d+-]", "", str(s.get("voice_rate", "+0%"))) or 0)
        curp = int(re.sub(r"[^\d+-]", "", str(s.get("voice_pitch", "+0Hz"))) or 0)
        dr, dp = v.get("rate", 0), v.get("pitch", 0)
        if lang == "ml":                       # Malayalam is already slowed for naturalness: only half of the extra softness
            dr, dp = dr // 2, dp // 2
        s["voice_rate"] = f"{max(-12, cur + dr):+d}%" if lang == "ml" else f"{cur + dr:+d}%"
        s["voice_pitch"] = f"{curp + dp:+d}Hz"
    s.setdefault("character_voices", {})["enabled"] = False       # one narrator voice for the whole video
    s["pace"] = "normal"                                           # the sheet's rate replaces the pace preset
    return s


# ----------------------------------------------------------------------------- writer brief
def brief(sheets: dict, lang: str = "en") -> str:
    """Writer prompt text for the active sheets. Catchphrases are English-only and used sparingly."""
    out = []
    ch = (sheets or {}).get("character")
    if ch:
        p = character_profile(ch)
        parts = [f"HOST CHARACTER '{p.get('name') or ch.get('name')}'"]
        if p.get("role"):
            parts.append(f"role: {p['role']}")
        if p.get("appearance_text"):
            parts.append(f"look: {p['appearance_text'][:300]}")
        if p.get("personality"):
            parts.append("personality: " + ", ".join(p["personality"]))
        if p.get("voice"):
            parts.append(f"narration voice/tone: {p['voice']}")
        if p.get("tone"):
            parts.append(f"tone: {p['tone']}")
        if p.get("description"):
            parts.append(p["description"])
        txt = "; ".join(parts)
        if p.get("catchphrases") and lang != "ml":
            cp = "; ".join(f'"{c}"' for c in p["catchphrases"][:5])
            txt += (f"\nCATCH-PHRASES: {cp}. Use at most TWO of them across the whole script, naturally - for example the "
                    "first as the opening greeting of the hook and another as a gentle sign-off before the closing question. "
                    "Never in every scene. Keep the facts accurate; the character only shapes tone and voice.")
        if p.get("consistency"):
            txt += f"\nCONSISTENCY: {p['consistency'][:300]}"
        out.append(txt)
    st = (sheets or {}).get("style")
    if st and st.get("text"):
        out.append(f"STYLE SHEET '{st.get('name')}': {str(st['text'])[:1200]}")
    return "\n".join(out)


# ----------------------------------------------------------------------------- images: palette, portrait, texture
def _pil():
    from PIL import Image
    return Image


def _dense_regions(im, min_frac=0.01):
    """Boxes (x, y, w, h) in image pixels of photo-like panels on a flat-coloured sheet/collage, largest first.
    A 'panel' is a region where pixels differ from the sheet's background colour over a solid area (text and thin
    line art are sparse and drop out)."""
    import numpy as np
    W, H = im.size
    s = max(1, round(max(W, H) / 400))
    sm = np.asarray(im.convert("RGB").resize((max(8, W // s), max(8, H // s))), dtype=np.int32)
    q = (sm // 16).reshape(-1, 3)
    keys, cnt = np.unique(q, axis=0, return_counts=True)
    bg = keys[cnt.argmax()] * 16 + 8
    d = np.abs(sm - bg).sum(axis=2)
    raw = (d > 45).astype(np.uint8)
    try:
        import cv2
        k = max(5, int(min(sm.shape[:2]) * 0.045) | 1)
        dense = cv2.dilate(cv2.erode(raw, np.ones((k, k), np.uint8)), np.ones((k, k), np.uint8))
        n, _, st, _ = cv2.connectedComponentsWithStats(dense)
        boxes = [(int(st[i, 0] * s), int(st[i, 1] * s), int(st[i, 2] * s), int(st[i, 3] * s), int(st[i, 4]))
                 for i in range(1, n) if st[i, 4] * s * s >= min_frac * W * H]
    except Exception:                         # no OpenCV: whole image
        return [(0, 0, W, H)]
    boxes.sort(key=lambda b: -b[4])
    return [b[:4] for b in boxes]


def _skin_mask(arr):
    import numpy as np
    r, g, b = (arr[..., i].astype(np.int32) for i in range(3))
    mx, mn = np.maximum(np.maximum(r, g), b), np.minimum(np.minimum(r, g), b)
    return (r > 95) & (g > 40) & (b > 20) & (mx - mn > 15) & (abs(r - g) > 12) & (r > g) & (r > b) & (r - b > 25) & (r < 255) & (g > b)


def _face_center(crop):
    """(cx, cy, size) of the most face-like thing in a crop: Haar cascade over a few rotations, else the skin-colour
    centroid of the upper part. None when nothing is found."""
    try:
        import cv2
        import numpy as np
        a = np.asarray(crop.convert("RGB"))
        g = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY)
        scale = 640 / max(g.shape)
        gs = cv2.resize(g, None, fx=scale, fy=scale) if scale < 1 else g
        sc = scale if scale < 1 else 1.0
        best = None
        for name in ("haarcascade_frontalface_alt2.xml", "haarcascade_frontalface_default.xml"):
            casc = cv2.CascadeClassifier(cv2.data.haarcascades + name)
            for ang in (0, -20, 20, -35, 35):
                M = cv2.getRotationMatrix2D((gs.shape[1] / 2, gs.shape[0] / 2), ang, 1.0)
                rg = cv2.warpAffine(gs, M, (gs.shape[1], gs.shape[0])) if ang else gs
                for f in casc.detectMultiScale(rg, 1.08, 4, minSize=(int(min(gs.shape) * 0.18),) * 2):
                    x, y, w, h = (float(v) for v in f)
                    cx, cy = x + w / 2, y + h / 2
                    if ang:
                        Mi = cv2.invertAffineTransform(M)
                        cx, cy = Mi @ np.array([cx, cy, 1.0])
                    if best is None or w > best[2]:
                        best = (cx / sc, cy / sc, w / sc)
            if best:
                return best
    except Exception as e:
        log.debug("face detect failed: %s", e)
    return None


def prepare_host(sheet: dict | None, images: list[Path], out_dir: Path) -> dict | None:
    """Portrait for the on-screen host from the character sheet's reference images.
    -> {"card": png (framed portrait card source), "avatar": png (square face crop), "box": ..., "mode": host_mode} or None."""
    prof = character_profile(sheet)
    if not images:
        return None
    mode = (prof.get("host_mode") or "image").lower().replace("-", "_")
    if mode in ("cartoon", "off", "none", "drawn"):
        return None
    try:
        Image = _pil()
        idx = prof.get("portrait")
        i = int(idx) - 1 if isinstance(idx, (int, float, str)) and str(idx).strip().isdigit() else 0
        path = images[i if 0 <= i < len(images) else 0]
        im = Image.open(path).convert("RGB")
        W, H = im.size
        box = None
        pb = prof.get("portrait_box")
        if isinstance(pb, list) and len(pb) == 4 and all(isinstance(v, (int, float)) for v in pb):
            if all(0 <= v <= 1 for v in pb):
                box = (int(pb[0] * W), int(pb[1] * H), int(pb[2] * W), int(pb[3] * H))
        if box is None:
            regs = _dense_regions(im, 0.02)
            top = regs[0] if regs else (0, 0, W, H)
            if top[2] * top[3] > 0.7 * W * H:
                box = (0, 0, W, H)
            else:                              # collage panel: trim the edge where sheet labels / UI chips usually overlap
                bx, by, bw, bh = top
                box = (bx + int(bw * 0.01), by + int(bh * 0.01), int(bw * 0.9), int(bh * 0.97))
        x, y, w, h = box
        card = im.crop((x, y, x + w, y + h))
        fc = _face_center(card)
        if fc:
            cx, cy, fs = fc
            side = int(min(min(w, h), max(fs * 2.6, min(w, h) * 0.55)))
            ax, ay = int(min(max(cx - side / 2, 0), w - side)), int(min(max(cy - side * 0.46, 0), h - side))
        else:
            side = min(w, h)
            ax, ay = (w - side) // 2, 0
        avatar = card.crop((ax, ay, ax + side, ay + side))
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        cp, ap = out_dir / "host_card.png", out_dir / "host_avatar.png"
        card.save(cp)
        avatar.resize((min(512, side), min(512, side)), Image.LANCZOS).save(ap)
        return {"card": str(cp), "avatar": str(ap), "box": [x, y, w, h], "mode": "image",
                "face": [round(v) for v in fc] if fc else None, "name": prof.get("name") or ""}
    except Exception as e:
        log.warning("host portrait skipped: %s", e)
        return None


def palette_from_images(images: list[Path], k: int = 5) -> list[str]:
    """Dominant, distinct, usable colours of reference images (photo panels only on collage sheets)."""
    try:
        import numpy as np
        Image = _pil()
        pix = []
        for p in images[:4]:
            im = Image.open(p).convert("RGB")
            regs = _dense_regions(im, 0.015)
            if regs and not (regs[0][2] * regs[0][3] > 0.7 * im.size[0] * im.size[1]):
                for (x, y, w, h) in regs[:8]:
                    pix.append(np.asarray(im.crop((x, y, x + w, y + h)).resize((64, 64))).reshape(-1, 3))
            else:
                pix.append(np.asarray(im.resize((96, 96))).reshape(-1, 3))
        if not pix:
            return []
        a = np.concatenate(pix)
        q = Image.fromarray(a.reshape(1, -1, 3).astype("uint8")).quantize(colors=12, method=Image.Quantize.MEDIANCUT)
        pal = q.getpalette()[:36]
        counts = sorted(q.getcolors(), reverse=True)
        cols = []
        for n, idx in counts:
            c = _hex(pal[idx * 3: idx * 3 + 3])
            if lum(c) < 0.06 and sat(c) < 0.3:          # near-black UI / vignette
                continue
            if all(sum(abs(x - y) for x, y in zip(_rgb(c), _rgb(o))) > 60 for o in cols):
                cols.append(c)
            if len(cols) >= k:
                break
        return cols
    except Exception as e:
        log.warning("palette extraction failed: %s", e)
        return []


def make_texture(images: list[Path], out: Path, size=(540, 960)) -> str | None:
    """Soft blurred background texture from the most colourful photo panel of the reference images."""
    try:
        import numpy as np
        from PIL import ImageEnhance, ImageFilter
        Image = _pil()
        best, bs = None, -1
        for p in images[:4]:
            im = Image.open(p).convert("RGB")
            regs = _dense_regions(im, 0.015)
            cands = [im] if not regs or regs[0][2] * regs[0][3] > 0.7 * im.size[0] * im.size[1] else \
                [im.crop((x, y, x + w, y + h)) for (x, y, w, h) in (regs[1:] if len(regs) >= 4 else regs)][:8]
            for c in cands:
                a = np.asarray(c.resize((48, 48)).convert("HSV"))
                score = float(a[..., 1].mean())
                if score > bs:
                    best, bs = c, score
        if best is None:
            return None
        W, H = size
        r = max(W / best.size[0], H / best.size[1])
        im = best.resize((int(best.size[0] * r) + 1, int(best.size[1] * r) + 1), Image.LANCZOS)
        im = im.crop(((im.size[0] - W) // 2, (im.size[1] - H) // 2, (im.size[0] - W) // 2 + W, (im.size[1] - H) // 2 + H))
        im = im.filter(ImageFilter.GaussianBlur(26))
        im = ImageEnhance.Color(im).enhance(1.15)
        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        im.save(out, quality=88)
        return str(out)
    except Exception as e:
        log.warning("texture skipped: %s", e)
        return None


def image_character_colors(host: dict | None) -> dict:
    """Skin / hair / top colours estimated from the host portrait (only used for keys the sheet does not set)."""
    try:
        import numpy as np
        Image = _pil()
        im = Image.open(host["card"]).convert("RGB")
        im.thumbnail((200, 200))
        a = np.asarray(im)
        m = _skin_mask(a)
        out = {}
        if m.sum() > 40:
            out["skin"] = _hex(np.median(a[m], axis=0))
        h = a.shape[0]
        top = a[: int(h * 0.4)]
        tm = ~_skin_mask(top)
        dark = top.mean(axis=2) < 120
        if (tm & dark).sum() > 40:
            out["hair"] = _hex(np.median(top[tm & dark], axis=0))
        bot = a[int(h * 0.6):]
        bm = ~_skin_mask(bot)
        if bm.sum() > 40:
            out["shirt"] = _hex(np.median(bot[bm], axis=0))
        return out
    except Exception:
        return {}
