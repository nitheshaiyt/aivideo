"""Long-to-Shorts: cut 2-3 vertical teaser Shorts out of every long video.

The long video's storyboard is re-rendered in 9:16 (same narration audio, same animation specs - every scene is
layout-aware), so clips are sharp and framed for vertical instead of a cropped 16:9. Each clip =
  hook title card (new 2-4 s line) + one self-contained section (<= ~50 s) + "full video" end card,
with captions, music, SFX, watermark, CTA, poster first frame and 0.2 s fades like any Short.
Clips go to the backlog (store kind "clip"); the quota budgeter posts them on later days, each linking to the
long video in its description and first comment."""
from __future__ import annotations

import logging
import re
from pathlib import Path

from . import llm
from .captions import build_ass
from .config import save_json, slugify
from .tts import synthesize

log = logging.getLogger("shortsgen.clips")


def _sections(scenes: list[dict]) -> list[dict]:
    out, cur = [], None
    for i, sc in enumerate(scenes):
        sec = sc.get("section") or "Intro"
        if sec in ("Intro", "Outro"):
            cur = None
            continue
        if cur is None or cur["name"] != sec:
            cur = {"name": sec, "idx": []}
            out.append(cur)
        cur["idx"].append(i)
    for s in out:
        s["dur"] = sum(scenes[i]["audio_duration"] for i in s["idx"])
        s["text"] = " ".join(scenes[i]["text"] for i in s["idx"])
    return out


def choose(scenes: list[dict], script: dict, n: int = 3, max_s: float = 52.0) -> list[dict]:
    secs = _sections(scenes)
    for s in secs:                                   # trim long sections to the first scenes that fit
        dur, keep = 0.0, []
        for i in s["idx"]:
            if dur + scenes[i]["audio_duration"] > max_s and keep:
                break
            keep.append(i)
            dur += scenes[i]["audio_duration"]
        s["idx"], s["dur"] = keep, dur
    secs = [s for s in secs if s["dur"] >= 14]
    if not secs:
        return []
    listing = "\n".join(f"{k + 1}. [{s['name']}] {s['text'][:400]}" for k, s in enumerate(secs))
    prompt = f"""These are sections of a long YouTube video titled "{script['title']}".
{listing}

Pick the {min(n, len(secs))} sections that work best as STANDALONE YouTube Shorts teasers (surprising, self-contained,
make people want the full video). For each give a punchy Shorts title (<= 60 chars, honest, no clickbait lies) and a
3-5 word on-screen hook. Return JSON: {{"clips": [{{"section": <number>, "title": "...", "hook": "..."}}]}}"""
    picks = []
    try:
        d = llm.complete_json(prompt, "You are a YouTube Shorts editor. Strict JSON only.",
                              lambda d: None if isinstance(d.get("clips"), list) and d["clips"] else "need clips list",
                              temperature=0.5, attempts=3)
        for c in d["clips"]:
            try:
                k = int(c.get("section")) - 1
            except (TypeError, ValueError):
                continue
            if 0 <= k < len(secs) and all(p["sec"] is not secs[k] for p in picks):
                picks.append({"sec": secs[k], "title": str(c.get("title") or secs[k]["name"])[:80],
                              "hook": str(c.get("hook") or secs[k]["name"])[:40]})
    except llm.LLMError as e:
        log.warning("clip picker LLM failed (%s) - using the longest sections", e)
    if not picks:
        for s in sorted(secs, key=lambda s: -s["dur"])[:n]:
            picks.append({"sec": s, "title": s["name"], "hook": s["name"]})
    return picks[:n]


def make_clips(workdir: Path, scenes: list[dict], script: dict, settings: dict, theme, world: str, voice_for,
               n: int | None = None, headsup: bool = False) -> list[dict]:
    """Returns [{path, title, hook, duration, poster, script}] (video files rendered in workdir/clips).
    headsup=True: 'heads-up' teasers that promote the long video and tell viewers the full video is linked in the
    description (settings.headsup)."""
    from .anim.planner import cta
    from .anim.renderer import collect_sfx, render_animation
    from .render import render_video
    ccfg = settings.get("headsup" if headsup else "clips", {}) or {}
    n = n or int(ccfg.get("count" if headsup else "per_long", 2 if headsup else 3))
    picks = choose(scenes, script, n, float(ccfg.get("max_seconds", 80 if headsup else 52)))
    out = []
    W, H, fps = settings["short"]["width"], settings["short"]["height"], settings["short"].get("fps", 30)
    gap = settings.get("scene_gap_seconds", 0.12)
    from .pipeline import base_rate
    rate = base_rate(settings)
    voice = settings.get("voice", "en-US-BrianMultilingualNeural")
    for k, p in enumerate(picks):
        cdir = Path(workdir) / "clips" / f"clip{k + 1}"
        cdir.mkdir(parents=True, exist_ok=True)
        hook_line = re.sub(r"\s+", " ", p["hook"]).strip().rstrip(".!?") + "!"
        end_line = (ccfg.get("end_line") or "Want the whole story? Check out the link in the description for the full video!"
                    ) if headsup else "Want the whole story? The full video is on my channel!"
        h_aud = synthesize(hook_line, cdir / "hook.mp3", voice, rate)
        e_aud = synthesize(end_line, cdir / "end.mp3", voice, rate)
        cs = [{"text": hook_line, "keywords": [], "audio": h_aud["path"], "audio_duration": h_aud["duration"],
               "words_rel": h_aud["words"], "anim": {"type": "title", "text": p["hook"].upper(), "bg": world,
                                                     "emoji": "\u2728",
                                                     "subtitle": "NEW FULL VIDEO" if headsup else "FROM THE FULL VIDEO"}}]
        for i in p["sec"]["idx"]:
            sc = scenes[i]
            cs.append({k2: sc.get(k2) for k2 in ("text", "keywords", "audio", "audio_duration", "words_rel", "anim",
                                                 "no_captions")})
        endspec = cta(world)
        endspec["characters"][0]["say"] = "FULL VIDEO: LINK BELOW!" if headsup else "FULL VIDEO ON MY CHANNEL!"
        cs.append({"text": end_line, "keywords": ["full", "video"], "audio": e_aud["path"], "audio_duration": e_aud["duration"],
                   "words_rel": e_aud["words"], "anim": endspec})
        t0 = 0.0
        for sc in cs:
            sc["frames"] = max(1, round((sc["audio_duration"] + sc.get("gap", gap)) * fps))
            sc["start"], sc["end"] = t0, t0 + sc["frames"] / fps
            sc["words"] = [{"word": x["word"], "start": t0 + x["start"], "end": t0 + x["end"]} for x in sc["words_rel"]]
            t0 = sc["end"]
        dur = t0
        c = theme.d.get("caption", {})
        style = {"font": c.get("font", "Anton"), "size": c.get("size_short"), "primary": theme.ass_colour(c.get("primary", "#FFFFFF")),
                 "keyword": theme.ass_colour(c.get("keyword", "#FFE500")), "outline": theme.ass_colour(c.get("outline", "#000000")),
                 "outline_width": c.get("outline_width"), "y_ratio": c.get("y_ratio_short"), "uppercase": c.get("uppercase", True)}
        cta_w = [(max(1.0, dur - cs[-1]["audio_duration"] - 0.2), 3.2)]
        ass = build_ass(cs, cdir / "captions.ass", W, H, "short", settings, hook_text="", hook_seconds=0, style=style,
                        delay=0.85, blackout=[(a, a + d) for a, d in cta_w])
        timeline = [{"spec": sc["anim"], "start": sc["start"], "end": sc["end"], "frames": sc["frames"],
                     "words": sc["words_rel"], "text": sc["text"]} for sc in cs]
        poster = {"title": p["hook"], "emoji": _first_emoji(cs[1]["anim"]) or "\u2728", "env": world,
                  "badge": "FULL VIDEO \u2193" if headsup else "FULL STORY \u2191"}
        raw = render_animation(timeline, theme, W, H, fps, cdir, ["\u2728"], world=world, cta=cta_w, poster=poster)
        events = collect_sfx(timeline, theme, W, H, fps, world, cta_w, poster)
        final = render_video(cs, ass, cdir / f"clip{k + 1}-{slugify(p['title'], 40)}.mp4", cdir, W, H, fps, settings,
                             sfx=True, video_raw=raw, extras={"mood": script.get("mood"), "sfx_events": events,
                                                              "seed": k + 11})
        from .anim.thumbnail import render_png
        thumb = render_png(cdir / "poster.png", theme, W, H, **poster)
        out.append({"path": str(final), "title": p["title"], "hook": p["hook"], "duration": round(dur, 2),
                    "poster": str(thumb), "section": p["sec"]["name"]})
        save_json(cdir / "clip.json", out[-1])
        log.info("Clip %d: %r (%.1fs) -> %s", k + 1, p["title"], dur, final)
    return out


def _first_emoji(spec: dict):
    if not isinstance(spec, dict):
        return None
    if isinstance(spec.get("emoji"), str):
        return spec["emoji"]
    for o in spec.get("objects") or []:
        if isinstance(o, dict) and o.get("emoji"):
            return o["emoji"]
    return None
