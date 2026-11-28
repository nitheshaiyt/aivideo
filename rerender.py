#!/usr/bin/env python3
"""Re-render a finished run from its saved storyboard + narration (no LLM / TTS calls).
  python rerender.py output/runs/<run> [--out file.mp4] [--start 0 --end 90] [--theme neon-space]"""
import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from shortsgen.anim.renderer import collect_sfx, render_animation  # noqa: E402
from shortsgen.anim.theme import Theme  # noqa: E402
from shortsgen.captions import build_ass  # noqa: E402
from shortsgen.config import load_settings  # noqa: E402
from shortsgen.pipeline import FORMAT_SCENES, _hero, _hero_role, _thumb_title  # noqa: E402
from shortsgen.render import render_video  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--out")
    ap.add_argument("--start", type=float, default=0.0, help="excerpt: first scene starting at/after this second")
    ap.add_argument("--end", type=float, default=0.0, help="excerpt: stop after the scene that crosses this second")
    ap.add_argument("--theme")
    ap.add_argument("--thumbnail", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    run = Path(a.run).resolve()
    tl = json.loads((run / "timeline.json").read_text())
    script = json.loads((run / "script.json").read_text())
    plan = json.loads((run / "animation_plan.json").read_text())
    settings = load_settings()
    theme = Theme(a.theme or tl.get("theme") or plan.get("theme") or "flat-cartoon")
    mode, W, H, fps = tl["mode"], tl["width"], tl["height"], tl["fps"]
    scenes = all_scenes = tl["scenes"]
    if a.start or a.end:
        keep = [s for s in scenes if s["start"] >= a.start - 0.01 and (not a.end or s["start"] < a.end)]
        scenes = keep
    t0 = 0.0
    for sc in scenes:
        sc["start"], sc["end"] = t0, t0 + sc["frames"] / fps
        sc["words"] = [{"word": x["word"], "start": t0 + x["start"], "end": t0 + x["end"]} for x in sc["words_rel"]]
        sc["no_captions"] = (sc.get("anim") or {}).get("type") in FORMAT_SCENES
        t0 = sc["end"]
    out_dir = run / ("rerender" if not (a.start or a.end) else f"excerpt_{int(a.start)}_{int(a.end)}")
    out_dir.mkdir(exist_ok=True)
    c = theme.d.get("caption", {})
    style = {"font": c.get("font", "Anton"), "size": c.get("size_short" if mode == "short" else "size_long"),
             "primary": theme.ass_colour(c.get("primary", "#FFFFFF")), "keyword": theme.ass_colour(c.get("keyword", "#FFE500")),
             "outline": theme.ass_colour(c.get("outline", "#000000")), "outline_width": c.get("outline_width"),
             "y_ratio": c.get("y_ratio_short"), "uppercase": c.get("uppercase", True)}
    cta = [(max(1.0, scenes[-1]["start"] + 0.3), 3.2)]
    if mode == "long" and t0 > 90:
        cta.insert(0, (45.0, 3.2))
    ass = build_ass(scenes, out_dir / "captions.ass", W, H, mode, settings, style=style,
                    delay=0.85 if mode == "short" else 0.0, blackout=[(x, x + d) for x, d in cta] if mode == "short" else None,
                    avoid=[(x, x + d) for x, d in cta])
    timeline = [{"spec": sc["anim"], "start": sc["start"], "end": sc["end"], "frames": sc["frames"], "words": sc["words_rel"],
                 "text": sc["text"]} for sc in scenes]
    world = tl.get("world") or "sky"
    badge = {"quiz": "QUIZ", "myth_fact": "MYTH OR FACT?", "top_list": "TOP 5" if mode == "short" else None}.get(script.get("format"))
    poster = {"title": script["hook_text"], "emoji": _hero(all_scenes), "env": world, "role": _hero_role(all_scenes), "badge": badge, "seed": 7}
    use_poster = poster if mode == "short" else None
    raw = render_animation(timeline, theme, W, H, fps, out_dir, tl.get("ambient") or ["\u2728"], world=world, cta=cta,
                           poster=use_poster)
    events = collect_sfx(timeline, theme, W, H, fps, world, cta, use_poster)
    out = Path(a.out) if a.out else out_dir / "final.mp4"
    render_video(scenes, ass, out, out_dir, W, H, fps, settings, sfx=True, video_raw=raw,
                 extras={"mood": script.get("mood") or "curious", "sfx_events": events, "seed": 3})
    print("video:", out)
    if a.thumbnail:
        from shortsgen.anim.thumbnail import render_png
        tw, th = (1280, 720) if mode == "long" else (1080, 1920)
        p = render_png(out.with_suffix(".thumbnail.png"), theme, tw, th, **{**poster, "title": _thumb_title(script)})
        print("thumbnail:", p)


if __name__ == "__main__":
    main()
