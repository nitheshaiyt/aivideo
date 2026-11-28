"""Theme ("style sheet") loading. Themes live in themes/<name>.json; missing keys fall back to flat-cartoon."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import skia

from ..config import FONTS_DIR, ROOT

THEMES_DIR = ROOT / "themes"
DEFAULT_THEME = "flat-cartoon"


def list_themes() -> list[str]:
    return sorted(p.stem for p in THEMES_DIR.glob("*.json"))


def _merge(base: dict, extra: dict) -> dict:
    out = dict(base)
    for k, v in (extra or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_theme_data(name: str | None) -> dict:
    base = json.loads((THEMES_DIR / f"{DEFAULT_THEME}.json").read_text(encoding="utf-8"))
    name = (name or DEFAULT_THEME).strip()
    path = Path(name) if name.endswith(".json") else THEMES_DIR / f"{name}.json"
    if not path.exists():
        raise FileNotFoundError(f"Theme not found: {path} (available: {', '.join(list_themes())})")
    return _merge(base, json.loads(path.read_text(encoding="utf-8")))


def hex_to_rgba(h: str) -> tuple[int, int, int, int]:
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    a = int(h[6:8], 16) if len(h) >= 8 else 255
    return r, g, b, a


@lru_cache(maxsize=64)
def _typeface(file: str) -> skia.Typeface:
    p = FONTS_DIR / file
    tf = skia.Typeface.MakeFromFile(str(p)) if p.exists() else None
    return tf or skia.Typeface.MakeFromFile(str(FONTS_DIR / "Anton-Regular.ttf"))


class Theme:
    def __init__(self, name: str | None = None, data: dict | None = None):
        self.d = data or load_theme_data(name)
        self.name = self.d.get("name", name or DEFAULT_THEME)
        self.pal = self.d["palette"]
        self.motion = self.d["motion"]
        self.stroke = self.d["stroke"]

    def rgba(self, ref, alpha: float | None = None) -> tuple[int, int, int, int]:
        if ref is None:
            ref = "ink"
        if isinstance(ref, str) and not ref.startswith("#"):
            ref = self.pal.get(ref, "#000000")
            if isinstance(ref, list):
                ref = ref[0]
        r, g, b, a = hex_to_rgba(ref)
        if alpha is not None:
            a = int(a * alpha)
        return r, g, b, a

    def color(self, ref, alpha: float | None = None) -> int:
        return skia.Color(*self.rgba(ref, alpha))

    def series(self, i: int) -> int:
        s = self.pal.get("series") or [self.pal["primary"]]
        return self.color(s[i % len(s)])

    def font(self, kind: str, size: float) -> skia.Font:
        f = skia.Font(_typeface(self.d["fonts"].get(kind) or self.d["fonts"]["title"]), max(4.0, size))
        f.setEdging(skia.Font.Edging.kAntiAlias)
        f.setSubpixel(True)
        return f

    def ass_colour(self, ref) -> str:
        r, g, b, a = self.rgba(ref)
        return f"&H{255 - a:02X}{b:02X}{g:02X}{r:02X}"
