"""fix-12: animation quality switches (one place for the defaults).

settings.json "animation" < config/animation.json (dashboard toggles) < ANIM_OPTIONS env (one manual run, from the
dashboard form). The resolved dict travels to the render workers inside the theme (theme.d["quality"])."""
from __future__ import annotations

import json
import os

DEFAULTS = {
    "lipsync": "audio",          # audio = mouth follows the TTS loudness envelope | words = word-timing visemes | off
    "blinks": True,              # natural, irregular blinks (sometimes a double blink)
    "gestures": True,            # small head turns + hand beats driven by the voice
    "camera": "cinematic",       # cinematic = eased push-ins / pans on every scene | classic = theme preset (pre-fix-12)
    "parallax_foreground": True, # a soft, blurred foreground layer that moves faster than the characters
    "living_world": True,        # swaying palms, water shimmer, light rays, drifting clouds
    "transitions": "smooth",     # smooth = eased zoom / wipe / push / match-cut transitions | classic
    "word_captions": "pop",      # pop = each spoken word pops + highlights | highlight = colour only | off
    "scene_art": {               # AI backdrops (free Pollinations) animated with Ken Burns + parallax + particles
        "enabled": False,        # heavier (network, ~5-20 s per image) -> off by default, on per run from the dashboard
        "max_short": 3,
        "max_long": 6,
        "timeout": 45,           # seconds per image request
        "budget": 120,           # stop asking for more images after this many seconds in total
    },
}
CHOICES = {"lipsync": ("audio", "words", "off"), "camera": ("cinematic", "classic"),
           "transitions": ("smooth", "classic"), "word_captions": ("pop", "highlight", "off")}
BOOLS = ("blinks", "gestures", "parallax_foreground", "living_world")


def _merge(base: dict, extra: dict) -> dict:
    out = dict(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        elif k in out:
            out[k] = v
    return out


def clean(d: dict) -> dict:
    """Coerce wrong values back to the defaults (a typo in a toggle must never break a run)."""
    out = _merge(DEFAULTS, d or {})
    for k, allowed in CHOICES.items():
        v = out.get(k)
        if v is True:
            v = allowed[0]
        elif v is False or v is None:
            v = "off" if "off" in allowed else "classic"
        out[k] = str(v).lower() if str(v).lower() in allowed else DEFAULTS[k]
    for k in BOOLS:
        out[k] = bool(out.get(k)) if not isinstance(out.get(k), str) else out[k].lower() in ("1", "true", "yes", "on")
    sa = out["scene_art"] if isinstance(out.get("scene_art"), dict) else dict(DEFAULTS["scene_art"])
    if isinstance(d.get("scene_art") if isinstance(d, dict) else None, bool):
        sa = {**DEFAULTS["scene_art"], "enabled": d["scene_art"]}
    for k, lo, hi in (("max_short", 0, 8), ("max_long", 0, 16), ("timeout", 5, 180), ("budget", 10, 600)):
        try:
            sa[k] = max(lo, min(hi, int(sa.get(k, DEFAULTS["scene_art"][k]))))
        except (TypeError, ValueError):
            sa[k] = DEFAULTS["scene_art"][k]
    sa["enabled"] = bool(sa.get("enabled"))
    out["scene_art"] = sa
    return out


def resolve(settings: dict | None = None) -> dict:
    s = dict((settings or {}).get("animation") or {})
    try:
        from ..config import CONFIG_DIR, load_json
        s = _merge(_merge(DEFAULTS, s), load_json(CONFIG_DIR / "animation.json", {}) or {})
    except Exception:
        pass
    raw = os.getenv("ANIM_OPTIONS", "").strip()
    if raw:
        try:
            run = json.loads(raw)
            if isinstance(run, dict):
                if isinstance(run.get("scene_art"), bool):
                    run["scene_art"] = {"enabled": run["scene_art"]}
                s = _merge(_merge(DEFAULTS, s), run)
        except ValueError:
            pass
    return clean(s)


def of(theme_d: dict | None) -> dict:
    """The resolved switches inside a render worker (falls back to the defaults)."""
    q = (theme_d or {}).get("quality")
    return q if isinstance(q, dict) and "lipsync" in q else clean({})
