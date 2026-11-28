#!/usr/bin/env python3
"""Preview a theme: renders every animated scene type into a contact sheet (and optionally a short clip).

  python preview_theme.py --theme neon-space                 # -> output/theme-previews/neon-space.png
  python preview_theme.py --theme my-theme --clip            # + output/theme-previews/my-theme.mp4
  python preview_theme.py --theme flat-cartoon --landscape   # 16:9 layout
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

import numpy as np  # noqa: E402
import skia  # noqa: E402
from PIL import Image  # noqa: E402

from shortsgen.anim.icons import prefetch  # noqa: E402
from shortsgen.anim.renderer import FrameDrawer, render_animation  # noqa: E402
from shortsgen.anim.theme import Theme, list_themes  # noqa: E402
from shortsgen.config import OUTPUT_DIR  # noqa: E402

DEMO = [
    {"type": "title", "text": "Octopuses have 3 hearts", "emoji": "\U0001F419"},
    {"type": "counter", "value": 3, "suffix": "hearts", "emoji": "\u2764\ufe0f"},
    {"type": "bars", "title": "Hearts per animal", "items": [
        {"label": "Human", "value": 1, "emoji": "\U0001F9CD"}, {"label": "Octopus", "value": 3, "emoji": "\U0001F419"},
        {"label": "Earthworm", "value": 5, "emoji": "\U0001FAB1"}]},
    {"type": "globe", "places": [{"name": "Oregon", "lat": 44, "lon": -119}, {"name": "Tokyo", "lat": 35.7, "lon": 139.7}],
     "traveler": "\u2708\ufe0f"},
    {"type": "timeline", "events": [{"year": "1912", "label": "Titanic sinks", "emoji": "\U0001F6A2"},
                                    {"year": "1969", "label": "Moon landing", "emoji": "\U0001F315"},
                                    {"year": "1997", "label": "Dolly the sheep", "emoji": "\U0001F411"}]},
    {"type": "icon", "emoji": "\U0001F988", "motion": "swim", "extras": ["\U0001FAE7", "\U0001F41F"], "label": "Older than trees"},
    {"type": "process", "steps": [{"label": "Water evaporates", "emoji": "\u2600\ufe0f"},
                                  {"label": "Clouds form", "emoji": "\u2601\ufe0f"},
                                  {"label": "Rain falls", "emoji": "\U0001F327\ufe0f"}]},
    {"type": "scale", "small": {"label": "Earth", "emoji": "\U0001F30D", "size": 1}, "big": {"label": "Sun", "emoji": "\u2600\ufe0f", "size": 109}},
    {"type": "fact_card", "headline": "Honey never spoils", "body": "Archaeologists found 3,000-year-old honey in Egyptian tombs that was still edible.", "emoji": "\U0001F36F"},
    {"type": "character", "emotion": "surprised", "say": "Wait, what?!", "emoji": "\u2753"},
    {"type": "versus", "left": {"label": "Shark", "emoji": "\U0001F988"}, "right": {"label": "Orca", "emoji": "\U0001F40B"}},
]


STORY = [
    {"type": "story", "bg": "ocean", "characters": [{"role": "diver", "pose": "point", "expression": "surprised", "say": "Three hearts!"}],
     "effects": ["fish", "bubbles"], "objects": [{"emoji": "\U0001F419", "action": "show", "label": "Octopus"}], "camera": "zoom_in"},
    {"type": "story", "bg": "lab", "characters": [{"role": "scientist", "pose": "present", "expression": "happy"}],
     "effects": ["dna", "sparkles"], "camera": "pan", "label": "Inside your cells"},
    {"type": "story", "bg": "space", "characters": [{"role": "astronaut", "pose": "wave", "expression": "happy", "say": "Hi from orbit"}],
     "effects": ["orbit"], "camera": "zoom_out"},
    {"type": "story", "bg": "prehistoric", "characters": [{"role": "caveman", "pose": "gasp", "expression": "surprised"}],
     "effects": ["volcano", "embers"], "camera": "shake"},
    {"type": "story", "bg": "jungle", "characters": [{"role": "explorer", "pose": "walk", "expression": "happy"}],
     "effects": ["birds", "leaves"], "objects": [{"emoji": "\U0001F98B", "action": "fly"}]},
    {"type": "story", "bg": "ruins", "characters": [{"role": "roman", "pose": "think", "expression": "thinking"},
                                                    {"role": "pharaoh", "pose": "shrug", "expression": "worried", "say": "Who built it?"}]},
    {"type": "story", "bg": "city", "characters": [{"role": "kid", "pose": "cheer", "expression": "happy", "say": "No way!"}],
     "effects": ["rain"], "objects": [{"emoji": "\u2602\ufe0f", "action": "hold"}]},
    {"type": "story", "bg": "forest", "characters": [{"role": "narrator", "pose": "point", "expression": "happy"}],
     "effects": ["plant", "sparkles"], "label": "Trees talk"},
    {"type": "story", "bg": "desert", "characters": [{"role": "engineer", "pose": "hold", "expression": "worried"}],
     "effects": ["tornado", "dust"]},
    {"type": "story", "bg": "mountains", "characters": [{"role": "king", "pose": "present", "expression": "happy"}],
     "effects": ["snow"], "objects": [{"emoji": "\U0001F451", "action": "fall", "label": "Lost crown"}]},
    {"type": "story", "bg": "sky", "characters": [{"role": "pirate", "pose": "idle", "expression": "thinking", "say": "Lightning?"}],
     "effects": ["lightning", "wind"]},
    {"type": "story", "bg": "ruins", "characters": [{"role": "knight", "pose": "point", "expression": "surprised"}],
     "effects": ["fire", "smoke"], "objects": [{"emoji": "\U0001F409", "action": "grow"}], "camera": "zoom_in"},
]
SAMPLE_WORDS = "did you know that an octopus has three hearts and blue blood moving through its body".split()


def fake_words(dur):
    out, t = [], 0.2
    for w in SAMPLE_WORDS:
        d = 0.12 + 0.05 * len(w)
        if t + d > dur - 0.1:
            break
        out.append({"word": w, "start": t, "end": t + d})
        t += d + 0.06
    return out


FORMATS = [
    {"type": "quiz", "question": "Which animal has three hearts?", "options": ["Shark", "Octopus", "Frog"], "answer": 1,
     "emoji": "\U0001F914", "bg": "ocean"},
    {"type": "reveal", "question": "Which animal has three hearts?", "options": ["Shark", "Octopus", "Frog"], "answer": 1,
     "explain": "2 pump blood to the gills!", "bg": "ocean"},
    {"type": "myth", "claim": "Goldfish only remember for 3 seconds", "truth": "They remember for months", "emoji": "\U0001F41F", "bg": "ocean"},
    {"type": "fact", "claim": "Honey never spoils", "truth": "3000-year-old honey is still edible", "emoji": "\U0001F36F", "bg": "forest"},
    {"type": "rank", "rank": 3, "of": 5, "title": "The mantis shrimp punch", "emoji": "\U0001F990", "bg": "ocean"},
]


def build_timeline(fps, dur=2.6, only=None):
    tl, t = [], 0.0
    specs = {"story": STORY, "data": DEMO, "formats": FORMATS}.get(only, STORY + DEMO)
    for i, spec in enumerate(specs):
        frames = int(dur * fps)
        tl.append({"spec": spec, "start": t, "end": t + frames / fps, "frames": frames, "words": fake_words(dur), "text": ""})
        t += frames / fps
    return tl


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--theme", default="flat-cartoon", help=f"one of {list_themes()} or a path to a .json")
    ap.add_argument("--landscape", action="store_true")
    ap.add_argument("--clip", action="store_true", help="also render an MP4 of all scenes")
    ap.add_argument("--at", type=float, default=1.9, help="scene-local time (s) to snapshot")
    ap.add_argument("--only", choices=["story", "data", "formats"], help="only story (cartoon) or data scenes")
    a = ap.parse_args()
    W, H = (1920, 1080) if a.landscape else (1080, 1920)
    fps = 30
    th = Theme(a.theme)
    emojis = [v for s in DEMO + STORY for v in _emojis(s)] + [v for s in FORMATS for v in _emojis(s)] + ["\u2728", "\U0001F4CD"]
    prefetch(emojis)
    tl = build_timeline(fps, only=a.only)
    job = {"W": W, "H": H, "fps": fps, "theme": th.d, "ambient": ["\u2728"], "world": "forest",
           "scenes": [{k: s[k] for k in ("spec", "start", "end", "words", "text")} for s in tl]}
    d = FrameDrawer(job)
    arr = np.zeros((H, W, 4), np.uint8)
    surf = skia.Surface(arr)
    thumbs = []
    for s in tl:
        d.draw(surf.getCanvas(), int((s["start"] + a.at) * fps))
        thumbs.append(Image.fromarray(arr[:, :, :3].copy()).resize((W // 4, H // 4)))
    cols = 6 if not a.landscape else 4
    rows = (len(thumbs) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * W // 4, rows * H // 4), "black")
    for k, im in enumerate(thumbs):
        sheet.paste(im, ((k % cols) * W // 4, (k // cols) * H // 4))
    out = OUTPUT_DIR / "theme-previews"
    out.mkdir(parents=True, exist_ok=True)
    name = Path(a.theme).stem + ("-landscape" if a.landscape else "") + (f"-{a.only}" if a.only else "")
    sheet.save(out / f"{name}.png")
    print("contact sheet:", out / f"{name}.png")
    if a.clip:
        wd = out / f"{name}-work"
        raw = render_animation(tl, th, W, H, fps, wd, ["\u2728"], world="forest")
        dst = out / f"{name}.mp4"
        raw.replace(dst)
        print("clip:", dst)


def _emojis(spec):
    out = []
    for k, v in spec.items():
        if isinstance(v, str) and k in ("emoji", "traveler"):
            out.append(v)
        elif isinstance(v, dict):
            out += _emojis(v)
        elif isinstance(v, list):
            for x in v:
                if isinstance(x, dict):
                    out += _emojis(x)
    return out


if __name__ == "__main__":
    main()
