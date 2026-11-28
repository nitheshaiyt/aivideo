#!/usr/bin/env python3
"""Re-render an existing run in another animation theme, reusing its script, voiceover and animation plan
(no LLM / TTS calls). Great for trying or designing themes.

  python retheme.py output/runs/<run-folder> --theme neon-space
  python retheme.py output/runs/<run-folder> --theme vintage-history --seconds 18 --out output/clip.mp4
"""
import argparse
import logging
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from shortsgen.anim.icons import prefetch  # noqa: E402
from shortsgen.anim.renderer import render_animation  # noqa: E402
from shortsgen.anim.theme import Theme  # noqa: E402
from shortsgen.captions import build_ass  # noqa: E402
from shortsgen.config import load_json, load_settings  # noqa: E402
from shortsgen.pipeline import _collect_emojis  # noqa: E402
from shortsgen.render import render_video  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--theme", required=True)
    ap.add_argument("--seconds", type=float, help="only render the scenes in the first N seconds")
    ap.add_argument("--out")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    run = Path(a.run_dir)
    tl = load_json(run / "timeline.json")
    if not tl:
        sys.exit(f"{run}/timeline.json not found (only animated-mode runs can be re-themed)")
    scenes = tl["scenes"]
    if a.seconds:
        keep = [sc for sc in scenes if sc["start"] < a.seconds]
        scenes = keep or scenes[:1]
    settings = load_settings()
    th = Theme(a.theme)
    W, H, fps, mode = tl["width"], tl["height"], tl["fps"], tl["mode"]
    work = run / f"retheme-{th.name}"
    work.mkdir(exist_ok=True)
    prefetch(_collect_emojis([sc["anim"] for sc in scenes]) + tl.get("ambient", []))
    c = th.d.get("caption", {})
    style = {"font": c.get("font", "Anton"), "size": c.get("size_short" if mode == "short" else "size_long"),
             "primary": th.ass_colour(c.get("primary", "#FFFFFF")), "keyword": th.ass_colour(c.get("keyword", "#FFE500")),
             "outline": th.ass_colour(c.get("outline", "#000000")), "outline_width": c.get("outline_width"),
             "y_ratio": c.get("y_ratio_short"), "uppercase": c.get("uppercase", True)}
    ass = build_ass(scenes, work / "captions.ass", W, H, mode, settings, hook_text="", style=style)
    timeline = [{"spec": sc["anim"], "start": sc["start"], "end": sc["end"], "frames": sc["frames"],
                 "words": sc["words_rel"], "text": sc["text"]} for sc in scenes]
    raw = render_animation(timeline, th, W, H, fps, work, tl.get("ambient", []), world=tl.get("world"))
    out = Path(a.out) if a.out else run / f"{run.name}-{th.name}.mp4"
    final = render_video(scenes, ass, work / "final_out.mp4", work, W, H, fps, settings, video_raw=raw)
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(final, out)
    print("written:", out)


if __name__ == "__main__":
    main()
