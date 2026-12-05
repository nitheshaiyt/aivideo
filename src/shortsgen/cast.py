"""Item 9: a different-looking cast in every video, never the same character + outfit combination twice.

The look of the main presenter (narrator) is drawn from skin x hair colour x hair style x shirt x trousers x accessory
(cap, collar, backpack, scarf, beard, jacket ...); every other role keeps its costume (a pirate stays a pirate) but gets
its own skin / hair / accent colours. Each combination is fingerprinted and stored in data/history/cast.json; a new
video always picks a fingerprint that has not been used before. An active character sheet (NS Control Panel) wins.
Fail-safe: any error -> the old deterministic look."""
from __future__ import annotations

import hashlib
import json
import logging
import random
import re

from . import config as C

log = logging.getLogger("shortsgen.cast")

SKINS = ["#F6C9A7", "#E3A87F", "#C68A62", "#8D5A3B", "#FFDCC2", "#B57850", "#6B4226", "#D9A27A"]
HAIRS = ["#3B2A20", "#1E1B1A", "#7A4A24", "#D9A441", "#A23E2B", "#4A3B33", "#BDBDBD", "#5C3A6E"]
STYLES = ["short", "spiky", "bob", "curly", "bun"]
SHIRTS = ["#3D5AFE", "#FF3D7F", "#00BFA5", "#FF9100", "#7C4DFF", "#00B0FF", "#E53935", "#43A047", "#FDD835",
          "#6D4C41", "#26C6DA", "#EC407A", "#5C6BC0", "#8D6E63"]
PANTS = ["#283149", "#2E3A59", "#37474F", "#4E342E", "#1B5E20", "#263238", "#5D4037", "#311B92"]
ACCESSORIES = {           # rig features that already render
    "plain": {},
    "collar": {"collar": "#FFFFFF"},
    "cap": {"hat": "cap"},
    "backpack": {"backpack": "#8D6E63"},
    "scarf": {"sash": "#FFC107"},
    "stripes": {"stripes": "#FFFFFF"},
    "jacket": {"coat": "#455A64"},
    "belt": {"belt": "#3E2723"},
    "mustache": {"beard": "mustache"},
    "beard": {"beard": "full"},
    # fix-6: topic accessories (picked when the video's set calls for them, see TOPIC_ACCESSORY)
    "headphones": {"headphones": "#212121"},
    "apron": {"apron": "#FFFFFF"},
    "headband": {"headband": "#FFFFFF"},
    "tie": {"tie": "#C62828", "collar": "#FFFFFF"},
    "glasses": {"glasses": True},
    "hardhat": {"hat": "hardhat"},
    "safari": {"hat": "safari", "backpack": "#8D6E63"},
    "straw": {"hat": "straw"},
}
EVERYDAY = ["plain", "collar", "cap", "backpack", "scarf", "stripes", "jacket", "belt", "mustache", "beard", "glasses"]
# the presenter's accessory follows the video's set (outfit fits the topic); random everyday look otherwise
TOPIC_ACCESSORY = {"arcade": ["headphones", "glasses"], "tech": ["headphones", "glasses", "jacket"],
                   "kitchen": ["apron"], "stadium": ["headband", "cap"], "office": ["tie", "jacket"],
                   "classroom": ["glasses", "jacket", "collar"], "hospital": ["glasses", "collar"],
                   "farm": ["straw", "belt"], "beach": ["cap", "plain"], "studio": ["jacket", "scarf", "collar"],
                   "jungle": ["safari"], "desert": ["safari", "scarf"], "ruins": ["safari", "backpack"],
                   "mountains": ["backpack", "scarf"], "forest": ["backpack", "cap"], "street": ["backpack", "cap", "jacket"],
                   "home": ["plain", "collar", "stripes", "glasses"]}
KEYS = ("skin", "hair", "hair_style", "shirt", "pants", "accessory")
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _path():
    return C.HISTORY_DIR / "cast.json"


def _load() -> dict:
    try:
        p = _path()
        return json.loads(p.read_text()) if p.exists() else {"used": []}
    except Exception:
        return {"used": []}


def fingerprint(look: dict) -> str:
    return hashlib.sha1("|".join(str(look.get(k)) for k in KEYS).encode()).hexdigest()[:12]


def _look(rng: random.Random, env: str | None = None) -> dict:
    acc = rng.choice(TOPIC_ACCESSORY.get(env or "", EVERYDAY))
    return {"skin": rng.choice(SKINS), "hair": rng.choice(HAIRS), "hair_style": rng.choice(STYLES),
            "shirt": rng.choice(SHIRTS), "pants": rng.choice(PANTS), "accessory": acc}


def _outfit(look: dict) -> dict:
    o = {k: look[k] for k in ("skin", "hair", "hair_style", "shirt", "pants") if look.get(k)}
    o.update(ACCESSORIES.get(look.get("accessory"), {}))
    if look.get("hair_style") == "bald":
        o["hair_style"] = "bald"
    return o


def _from_sheet(sheet: dict) -> dict | None:
    """Character sheet JSON keys (all optional): skin, hair, hair_style, shirt, pants, shoes, hat, coat, beard, collar,
    backpack, sash, palette [..]. Plain text sheets only steer the writer (see sheet_notes)."""
    txt = (sheet or {}).get("text") or ""
    try:
        d = json.loads(txt) if txt.strip().startswith("{") else {}
    except ValueError:
        d = {}
    if not d:
        return None
    o = {}
    for k in ("skin", "hair", "shirt", "pants", "shoes", "coat", "collar", "backpack", "sash", "belt", "stripes"):
        if isinstance(d.get(k), str) and HEX.match(d[k]):
            o[k] = d[k]
    if d.get("hair_style") in STYLES + ["bald"]:
        o["hair_style"] = d["hair_style"]
    if d.get("hat") in ("cap", "safari", "hardhat", "crown", "tricorn", "viking", "laurel", "nemes", "knight", "toque", "straw"):
        o["hat"] = d["hat"]
    if d.get("beard") in ("mustache", "full"):
        o["beard"] = d["beard"]
    pal = d.get("palette") if isinstance(d.get("palette"), list) else []
    if pal and "shirt" not in o and isinstance(pal[0], str) and HEX.match(pal[0]):
        o["shirt"] = pal[0]
    return o or None


def choose(roles: list[str], seed: str, sheet: dict | None = None, record: bool = True, env: str | None = None) -> dict:
    """{role: outfit overrides} for this video + 'fingerprint'. Unused combination guaranteed (up to 400 tries)."""
    try:
        if sheet:
            ov = _from_sheet(sheet)
            if ov:
                return {"narrator": ov, "_fingerprint": "sheet:" + str(sheet.get("id")), "_sheet": sheet.get("name")}
        st = _load()
        used = set(st.get("used", []))
        rng = random.Random(seed)
        look = _look(rng, env)
        for _ in range(400):
            if fingerprint(look) not in used:
                break
            look = _look(rng, env)
        fp = fingerprint(look)
        cast = {"narrator": _outfit(look), "_fingerprint": fp, "_look": look}
        for r in sorted(set(roles) - {"narrator"}):
            cast[r] = {"skin": rng.choice(SKINS), "hair": rng.choice(HAIRS)}
        if record:
            st.setdefault("used", []).append(fp)
            st["used"] = st["used"][-3000:]
            st.setdefault("recent", []).append({"fp": fp, "look": look, "seed": str(seed)[:60]})
            st["recent"] = st["recent"][-60:]
            _path().parent.mkdir(parents=True, exist_ok=True)
            _path().write_text(json.dumps(st, indent=1))
        return cast
    except Exception as e:
        log.warning("cast choice failed (%s) - default looks", e)
        return {}


def apply_style_sheet(theme_d: dict, sheet: dict | None) -> list[str]:
    """Style sheet JSON keys (optional): palette {primary, secondary, accent, ...} or [hex, hex, hex], caption
    {primary, keyword}, world. Returns notes of what changed. Text sheets only steer the writer."""
    notes = []
    if not sheet:
        return notes
    try:
        txt = sheet.get("text") or ""
        d = json.loads(txt) if txt.strip().startswith("{") else {}
        pal = d.get("palette")
        if isinstance(pal, list):
            pal = dict(zip(("primary", "secondary", "accent"), pal))
        if isinstance(pal, dict):
            for k, v in pal.items():
                if isinstance(v, str) and HEX.match(v) and k in theme_d.get("palette", {}):
                    theme_d["palette"][k] = v
                    notes.append(f"palette.{k}")
        cap = d.get("caption") if isinstance(d.get("caption"), dict) else {}
        for k in ("primary", "keyword", "outline"):
            if isinstance(cap.get(k), str) and HEX.match(cap[k]):
                theme_d.setdefault("caption", {})[k] = cap[k]
                notes.append(f"caption.{k}")
    except Exception as e:
        log.warning("style sheet ignored: %s", e)
    return notes


def sheet_notes(sheets: dict) -> str:
    """Prompt text for the writer from the active sheets (plain text or JSON)."""
    out = []
    for kind in ("character", "style"):
        sh = (sheets or {}).get(kind)
        if sh and sh.get("text"):
            out.append(f"{kind.upper()} SHEET '{sh.get('name')}': {str(sh['text'])[:1500]}")
    return "\n".join(out)
