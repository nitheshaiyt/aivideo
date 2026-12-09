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


def _from_sheet(sheet: dict, image_colors: dict | None = None) -> dict | None:
    """fix-9: the sheet's look for the rig (colour names or hex, free-text outfit / appearance words, species, glasses,
    skirt, plaid, freckles, flower ...) - see sheets.character_profile. image_colors (skin / hair / shirt estimated from
    the reference image) only fill keys the sheet does not set."""
    from .sheets import character_overrides
    return character_overrides(sheet, image_colors)


def choose(roles: list[str], seed: str, sheet: dict | None = None, record: bool = True, env: str | None = None,
           image_colors: dict | None = None) -> dict:
    """{role: outfit overrides} for this video + 'fingerprint'. Unused combination guaranteed (up to 400 tries)."""
    try:
        if sheet:
            ov = _from_sheet(sheet, image_colors)
            if ov:           # same look in every video while the sheet is active (fixed fingerprint, no rotation)
                out = {r: dict(ov) for r in set(roles) | {"narrator"}}
                out.update({"_fingerprint": "sheet:" + str(sheet.get("id")), "_sheet": sheet.get("name")})
                return out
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


def apply_style_sheet(theme_d: dict, sheet: dict | None, images: list | None = None, workdir=None) -> list[str]:
    """fix-9 style sheet -> theme: palette (list / object, hex or colour names; else extracted from the reference images),
    caption colours, a soft colour tint over the scene backgrounds and (with images) a blurred background texture.
    Returns notes of what changed. Text-only keys (mood, pacing ...) steer the writer."""
    notes: list[str] = []
    if not sheet:
        return notes
    try:
        from . import sheets as SH
        prof = SH.style_profile(sheet)
        pal = dict(prof["palette"])
        from_img = False
        if not pal and images:
            cols = SH.palette_from_images(images)
            if len(cols) >= 2:
                pal = SH.theme_palette_from(cols)
                from_img = True
        tp = theme_d.setdefault("palette", {})
        for k, v in pal.items():
            if k in tp or k in ("bg_shapes", "series"):
                tp[k] = v
                notes.append(f"palette.{k}")
        if from_img:
            notes.append("palette from image")
        cap = dict(prof["caption"])
        if pal and not cap and pal.get("accent"):
            lt = SH.lum(pal["accent"]) > 0.45
            cap = {"keyword": pal["accent"] if lt else (pal.get("bg_top") or "#FFE500"), "outline": pal.get("ink") or "#000000"}
        for k, v in cap.items():
            theme_d.setdefault("caption", {})[k] = v
            notes.append(f"caption.{k}")
        if pal.get("bg_top"):                      # soft mood tint over the illustrated backgrounds
            w = theme_d.setdefault("world", {})
            w["tint"], w["amount"] = pal["bg_top"], 0.28
            notes.append("background tint")
        ch = theme_d.setdefault("character", {})
        if pal.get("primary"):
            ch["body"] = pal["primary"]
        if prof["texture"] != "off" and images and workdir:
            tex = SH.make_texture(images, __import__("pathlib").Path(workdir) / "style_texture.jpg")
            if tex:
                theme_d["texture"] = {"file": tex, "alpha": 0.2}
                notes.append("background texture")
        if prof.get("world"):
            theme_d["_sheet_world"] = prof["world"]
            notes.append(f"world {prof['world']}")
    except Exception as e:
        log.warning("style sheet ignored: %s", e)
    return notes


def sheet_notes(sheets: dict, lang: str = "en") -> str:
    """Prompt text for the writer from the active sheets (personality, catch-phrases, tone; text or JSON)."""
    from .sheets import brief
    return brief(sheets, lang)
