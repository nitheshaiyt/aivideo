"""End-to-end orchestration:
niche -> format -> unique topic -> script -> fact-check -> character voices -> storyboard + subject pictures ->
captions -> render (music, SFX, CTA, poster first frame, watermark, fades) -> thumbnail -> metadata (SEO, links,
disclosures) -> post (direct / verify-before-post / none) -> Long-to-Shorts clips -> history -> Telegram."""
from __future__ import annotations

import logging
import os
import re
import shutil
import time
from pathlib import Path

from . import formats as F
from . import llm, notify, writer
from .captions import build_ass
from .config import OUTPUT_DIR, ROOT, load_niche, load_settings, now_ist, save_json, slugify
from .history import load_history, load_index, record
from .metadata import build_metadata, first_comment
from .render import render_video
from .tts import synthesize
from .uploaders import upload_all
from .visuals import generate_images

log = logging.getLogger("shortsgen.pipeline")
AI_STYLE = "ai-cartoon"                                     # the manual-trigger-only "AI cartoon subjects" style
FORMAT_SCENES = ("quiz", "reveal", "myth", "fact", "rank")  # format cards that show their own text (no captions)


def _collect_emojis(obj) -> list[str]:
    from .anim.icons import IMG_PREFIX
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("emoji", "traveler", "pin_emoji") and isinstance(v, str):
                out.append(v)
            elif k == "extras" and isinstance(v, list):
                out += [x for x in v if isinstance(x, str)]
            else:
                out += _collect_emojis(v)
    elif isinstance(obj, list):
        for x in obj:
            out += _collect_emojis(x)
    return [e for e in out if not e.startswith(IMG_PREFIX) and not e.startswith("draw:")]


def _rate_str(pct: int) -> str:
    return f"{'+' if pct >= 0 else ''}{pct}%"


def _parse_rate(rate: str) -> int:
    m = re.match(r"([+-]?\d+)%", rate or "+0%")
    return int(m.group(1)) if m else 0


# ------------------------------------------------------------------ voices
DEFAULT_VOICES = {"narrator": None, "scientist": "en-GB-RyanNeural", "explorer": "en-AU-WilliamNeural",
                  "kid": "en-US-AnaNeural", "astronaut": "en-US-GuyNeural", "diver": "en-CA-LiamNeural",
                  "doctor": "en-US-JennyNeural", "engineer": "en-IN-PrabhatNeural", "king": "en-GB-ThomasNeural",
                  "pharaoh": "en-GB-ThomasNeural", "roman": "en-GB-RyanNeural", "knight": "en-IE-ConnorNeural",
                  "pirate": "en-IE-ConnorNeural", "caveman": "en-US-ChristopherNeural", "viking": "en-NZ-MitchellNeural"}


def voice_for(role: str | None, settings: dict) -> tuple[str, str]:
    base = settings.get("voice", "en-US-BrianMultilingualNeural"), settings.get("voice_pitch", "+0Hz")
    if not role or role == "narrator" or not settings.get("character_voices", {}).get("enabled", True):
        return base
    v = {**DEFAULT_VOICES, **(settings.get("character_voices", {}).get("map") or {})}.get(role)
    if not v:
        return base
    pitch = {"caveman": "-8Hz", "viking": "-6Hz", "pirate": "-4Hz", "kid": "+6Hz"}.get(role, "+0Hz")
    return v, pitch


# Item 5/8: pace setting + mood-based delivery. (rate %, pitch Hz, pause after the line in seconds)
PACES = {"slow": -10, "relaxed": -4, "normal": 0, "brisk": 5, "fast": 10}
MOOD_PROSODY = {"dramatic": (-6, -2, 0.32), "mysterious": (-8, -3, 0.36), "suspense": (-5, -2, 0.40),
                "serious": (-3, -1, 0.22), "calm": (-4, 0, 0.20), "awe": (-5, 0, 0.30), "curious": (0, 0, 0.14),
                "excited": (6, 2, 0.10), "playful": (4, 3, 0.12)}


def base_rate(settings: dict) -> str:
    """voice_rate (or TTS_RATE) shifted by the pace preset (settings.pace, default 'relaxed')."""
    pace = str(settings.get("pace", "relaxed")).lower()
    return _rate_str(max(-20, min(25, _parse_rate(settings.get("voice_rate", "+0%")) + PACES.get(pace, 0))))


def _hz(p: str) -> int:
    m = re.match(r"([+-]?\d+)Hz", str(p or "+0Hz"))
    return int(m.group(1)) if m else 0


def scene_prosody(sc: dict, rate: str, pitch: str, settings: dict) -> tuple[str, str, float]:
    gap = float(settings.get("scene_gap_seconds", 0.12))
    if not settings.get("mood_prosody", True):
        return rate, pitch, gap
    dr, dp, pause = MOOD_PROSODY.get(str(sc.get("mood") or "").lower(), (0, 0, gap))
    return (_rate_str(max(-20, min(25, _parse_rate(rate) + dr))), f"{'+' if _hz(pitch) + dp >= 0 else ''}{_hz(pitch) + dp}Hz",
            max(gap, pause))


def _is_offline(engine) -> bool:
    return ":" in str(engine or "")


def _voice_pass(scenes: list[dict], workdir: Path, settings: dict, rate: str) -> tuple[float, list[int]]:
    """One pass over all scenes with the narrator voice only (fix-6: one voice for the whole video).
    Returns (total seconds, indexes of scenes the locked voice could not voice)."""
    from .tts import VoiceUnavailable
    narrator = settings.get("voice", "en-US-BrianMultilingualNeural")
    pitch0 = settings.get("voice_pitch", "+0Hz")
    total, failed = 0.0, []
    for i, sc in enumerate(scenes):
        r, pitch, sc["gap"] = scene_prosody(sc, rate, pitch0, settings)
        try:
            res = synthesize(sc["text"], workdir / f"tts_{i:03d}.mp3", narrator, r, pitch)
        except VoiceUnavailable:
            failed.append(i)
            continue
        sc["audio"], sc["audio_duration"], sc["words_rel"], sc["voice"] = res["path"], res["duration"], res["words"], narrator
        sc["tts_engine"] = res.get("voice", narrator)
        total += res["duration"] + sc["gap"]
    return total, failed


def voice_scenes(scenes: list[dict], workdir: Path, settings: dict, rate: str) -> float:
    """fix-6: ONE consistent narrator voice for the whole video.
    Character 'speaker' lines keep their speech bubbles, but the audio is always the narrator voice (the old
    per-character voices made the voice change mid-video). If the narrator voice fails on some line, the WHOLE
    narration is re-voiced in one fallback voice (next similar edge voice, else the offline voice) - never a mix."""
    from .tts import lock_voice, locked_voice, voice_chain
    narrator = settings.get("voice", "en-US-BrianMultilingualNeural")
    if not locked_voice():
        lock_voice(narrator)
    total, failed = _voice_pass(scenes, workdir, settings, rate)
    engines = {str(sc.get("tts_engine")) for i, sc in enumerate(scenes) if i not in failed}
    if not failed and len(engines) <= 1:
        return total
    # something switched voice (locked voice failed, or edge-tts went offline part-way): redo everything in ONE voice
    current = locked_voice()
    candidates = []
    for v in voice_chain(narrator):
        if v != current and v not in engines:
            candidates.append(v)
    offline_only = any(_is_offline(e) for e in engines) and not failed
    log.warning("Narration is not in one voice (engines=%s, failed lines=%s) - re-voicing all %d scenes in one voice",
                sorted(engines), failed, len(scenes))
    if not offline_only:
        for v in candidates[:2]:
            lock_voice(v)
            total, failed = _voice_pass(scenes, workdir, settings, rate)
            engines = {str(sc.get("tts_engine")) for i, sc in enumerate(scenes) if i not in failed}
            if not failed and engines == {v}:
                log.info("Whole narration re-voiced with fallback voice %s", v)
                return total
    # last resort: the offline voice for every scene
    from .tts import offline_synthesize
    lock_voice("offline", offline=True)
    total = 0.0
    for i, sc in enumerate(scenes):
        res = offline_synthesize(sc["text"], workdir / f"tts_{i:03d}.mp3", narrator, rate)
        sc["audio"], sc["audio_duration"], sc["words_rel"], sc["tts_engine"] = res["path"], res["duration"], res["words"], res["voice"]
        sc["voice"] = narrator
        total += res["duration"] + sc.get("gap", settings.get("scene_gap_seconds", 0.12))
    log.info("Whole narration re-voiced with the offline voice")
    return total


MIN_MANUAL_SECONDS = 10.0       # a hook + one line + the call to action; anything shorter cannot be a video


def clamp_seconds(seconds: float, mode: str, settings: dict) -> float:
    """fix-6: a manual length is honoured as asked - no channel window (a 20 s Short or a 15 min video are fine).
    Only a technical floor applies. Scheduled runs never pass `seconds` and keep the 60-110 s / 5-8 min windows."""
    return float(max(MIN_MANUAL_SECONDS, float(seconds)))


def duration_window(mode: str, settings: dict, seconds: float | None = None) -> tuple[float, float]:
    """Narration window. Shorts 60-110 s, long 5-8 min (config). The end card adds ~0.5 s, so Shorts aim a bit lower."""
    cfg = settings["short" if mode == "short" else "long"]
    lo, hi = (cfg.get("min_seconds", 60), cfg.get("max_seconds", 110)) if mode == "short" else \
             (cfg.get("min_seconds", 300), cfg.get("max_seconds", 480))
    if seconds:                     # manual length: aim at the requested length itself (+/- 8 %)
        return float(seconds) * 0.92, float(seconds) * 1.08
    if mode == "short":
        hi -= 1.5
    return float(lo), float(hi)


def pad_pauses(scenes: list[dict], total: float, target: float, max_extra: float = 0.7) -> float:
    """Make up a short narration with longer dramatic beats between lines (<= max_extra s each; section starts and
    dramatic/suspense moods get the longest pauses). Picture and audio both follow sc['gap'], so A/V stay in sync."""
    need = target - total
    idx = list(range(len(scenes) - 1))               # never after the call to action
    if need <= 0 or not idx:
        return total
    weight = {i: (2.0 if scenes[i + 1].get("section_start") else 1.0)
              * (1.4 if scenes[i].get("mood") in ("dramatic", "suspense", "mysterious", "awe") else 1.0) for i in idx}
    wsum = sum(weight.values())
    added = 0.0
    for i in idx:
        extra = min(max_extra, need * weight[i] / wsum)
        scenes[i]["gap"] = scenes[i].get("gap", 0.12) + extra
        added += extra
    log.info("Narration %.1fs short of %.0fs: added %.1fs of pauses across %d scene breaks", total, target, added, len(idx))
    return total + added


def trim_scenes(scenes: list[dict], total: float, hi: float) -> float:
    """Drop middle 'fact' scenes (never the hook, the last/CTA scene or format beats) until total <= hi."""
    gap = 0.12
    while total > hi and len(scenes) > 6:
        cands = [i for i in range(len(scenes) - 2, 1, -1) if not scenes[i].get("beat")]
        if not cands:
            break
        i = max(cands[:4], key=lambda j: scenes[j].get("audio_duration", 0))   # one of the later middle scenes
        total -= scenes[i].get("audio_duration", 0) + scenes[i].get("gap", gap)
        log.info("Trimming scene %d to fit the %.0fs cap: %r", i, hi, scenes[i]["text"][:60])
        scenes.pop(i)
    return total


# ------------------------------------------------------------------ style
def auto_theme(script: dict, niche: dict) -> str:
    """Best animation style for the topic when the user left it blank."""
    t = " ".join(str(x) for x in (script.get("topic"), script.get("category"), niche.get("niche"), script.get("subject"))).lower()
    if re.search(r"space|planet|star|galax|black hole|nasa|moon|mars|astronom|universe|comet|asteroid|robot|future|ai\b|cyber|tech", t):
        return "neon-space"
    if re.search(r"histor|ancient|empire|pharaoh|roman|egypt|medieval|viking|king|queen|war\b|civiliz|mytholog|legend", t):
        return "vintage-history"
    return "flat-cartoon"


def _theme_choice(theme: str | None, niche: dict, settings: dict) -> tuple[str | None, bool]:
    """-> (theme name or None for auto, ai_subjects). Only the explicit manual 'ai-cartoon' style enables AI drawings."""
    raw = (theme or "").strip().lower()
    if raw == AI_STYLE:
        return None, True
    if raw in ("", "auto"):
        fixed = niche.get("theme") or settings.get("theme")
        return (fixed if fixed and fixed != "auto" else None), False
    return raw, False


# ------------------------------------------------------------------ series
def series_links(series: str | None, part: int | None) -> tuple[list[str], dict | None]:
    """Description lines linking earlier parts of the same series (from the channel index)."""
    if not series:
        return [], None
    prev = [v for v in load_index() if v.get("series") == series and v.get("youtube_id")]
    prev.sort(key=lambda v: v.get("part") or 0)
    lines = [f"\u25B6 Part {v.get('part')}: {v.get('title')} - https://youtu.be/{v['youtube_id']}" for v in prev]
    return lines, (prev[-1] if prev else None)


# ------------------------------------------------------------------ main
def _lang_settings(settings: dict, lang: str, voice: str | None = None) -> dict:
    """fix-8: Malayalam videos use ONE Malayalam edge-tts voice, no character voices, mixed-case captions."""
    if lang != "ml":
        return settings
    import copy
    from . import language as LG
    s = copy.deepcopy(settings)
    s["voice"] = LG.ml_voice(voice or (s.get("malayalam") or {}).get("voice"))
    s["voice_pitch"] = "+0Hz"
    try:                                          # fix-9: natural Malayalam delivery (slower rate, gentle pitch tuning, pauses)
        from . import mlvoice
        mlvoice.configure(s.get("malayalam"))
        if mlvoice.enabled():
            s["voice_rate"] = mlvoice.CFG["rate"]
            s["voice_pitch"] = mlvoice.CFG["pitch_female" if "Sobhana" in s["voice"] else "pitch_male"]
            s["pace"] = "normal"
    except Exception as e:
        log.warning("natural Malayalam settings skipped: %s", e)
    s.setdefault("character_voices", {})["enabled"] = False
    s.setdefault("captions", {})["uppercase"] = False
    # t183u: Malayalam channel tag; no "Subscribe on YouTube / Follow on Facebook" anywhere - ONE Malayalam CTA at the
    # end only (no mid-video card, no Watch-next card); description footer + first comment use the Malayalam CTA.
    mcfg = s.get("malayalam") or {}
    s.setdefault("watermark", {})["text"] = mcfg.get("watermark", LG.ML_WATERMARK)
    s["description_footer"] = mcfg.get("description_footer", LG.ML_FOOTER)
    s.setdefault("cta", {}).update(short_positions=["end"], long_positions=["end"])
    s.setdefault("watch_next", {})["enabled"] = False
    s.setdefault("clips", {})["enabled"] = False      # teaser clips/heads-ups are English-packaged - not for ML videos
    s.setdefault("headsup", {})["enabled"] = False
    return s


def run(mode: str = "short", niche_override: str | None = None, topic: str | None = None, upload: bool = True,
        record_history: bool = True, out: str | None = None, max_sections: int | None = None,
        sfx: bool | None = None, music: str | None = None, keep_temp: bool = True,
        visual_mode: str | None = None, theme: str | None = None, fmt: str | None = None,
        seconds: float | None = None, post: str = "direct", publish_at: str | None = None, slot: dict | None = None,
        niche_obj: dict | None = None, series: str | None = None, part: int | None = None, make_clips: bool | None = None,
        manual: bool = False, calendar_entry: dict | None = None, source_links: list[str] | None = None,
        user_script: str | None = None, language: str | None = None, captions: str | None = None,
        voice: str | None = None, sheet_override: dict | None = None, story: dict | None = None) -> dict:
    """post: 'direct' (upload now / scheduled), 'verify' (store privately + Telegram + dashboard Approve & post),
    'none' (render only).
    fix-8: user_script = the user's own narration (authoritative, narrated as given); language 'en' | 'ml';
    captions (Malayalam videos) 'ml' = exact Malayalam narration | 'en' = English translation timed to the speech;
    voice (Malayalam) 'male' | 'female' | an edge-tts ml-IN voice.
    fix-9: sheet_override {"character": preset id/name, "style": preset id/name} = presets chosen for this manual video."""
    from . import language as LG
    settings = load_settings()
    lang = LG.norm_lang(language)
    if user_script and lang == "en" and LG.ml_ratio(user_script) > 0.5:
        lang = "ml"                                  # a Malayalam script is a Malayalam video
    settings = _lang_settings(settings, lang, voice)
    if niche_obj:
        niche = niche_obj
    else:
        niche = load_niche()
    if niche_override:
        niche = {**niche, "niche": niche_override, "description": "", "categories": [], "provider": "manual"}
    visual_mode = (visual_mode or os.getenv("VISUAL_MODE") or niche.get("visual_mode")
                   or settings.get("visual_mode") or "animated").strip().lower()
    if visual_mode not in ("animated", "images"):
        visual_mode = "animated"
    theme_req = theme if theme is not None else os.getenv("THEME")
    theme_name, ai_subjects = _theme_choice(theme_req, niche, settings)
    if ai_subjects and not manual:
        log.warning("'AI cartoon subjects' is only available in a manual dashboard run - ignored")
        ai_subjects = False
    os.environ["ASSET_AI_RUN"] = "1" if ai_subjects else "0"
    history = load_history(niche["niche"])
    cfg = settings[mode]
    w, h, fps = cfg["width"], cfg["height"], cfg.get("fps", 30)
    fmt_explicit = bool(fmt)
    fmt = F.pick_format(settings, history, mode, fmt)
    if lang == "ml" and fmt != "standard":
        log.info("Malayalam video: format %s -> standard (all on-screen writing stays Malayalam)", fmt)
        fmt = "standard"
    log.info("Mode=%s niche=%r (%s, %d past videos) format=%s%s", mode, niche["niche"], niche.get("provider", "default"),
             len(history["videos"]), fmt, "" if fmt_explicit else " (rotation)")

    # 1) topic + script (+ fact-check; a failed check retries once with a fresh script)
    links, prev_part = series_links(series, part)
    sheets = {"character": None, "style": None}
    if story:                                        # fix-10: Story video (story.py built the lines, voices, looks)
        script = story
        lang = script.get("language", lang)
        settings = _lang_settings(settings, lang, voice)
        fmt = "standard"
        t = {"topic": script["topic"], "category": "story", "user_topic": True, "kind": "story", "story": "story_video",
             "sources": []}
    elif user_script:                                  # fix-8: the user's script is authoritative (no writer, no rewrite)
        from .userscript import build as build_user_script
        script = build_user_script(user_script, mode, lang, captions, topic_hint=topic)
        lang = script.get("language", lang)
        settings = _lang_settings(settings, lang, voice)
        fmt = "standard"
        t = {"topic": script["topic"], "category": "user script", "user_topic": True, "kind": "general",
             "story": "user_script", "sources": list(source_links or [])}
        script["sources"] = list(source_links or [])
        try:
            from .control import active_sheets
            sheets = active_sheets(mode, override=sheet_override)
        except Exception:
            pass
    else:
        forced = topic
        if series and part and part > 1 and not forced:
            forced = f"{series} - Part {part}" + (f" (continues '{prev_part['title']}')" if prev_part else "")
        user_sources = None
        links_in = list(source_links or [])           # fix-6: manual source links (NOT the series links above)
        if links_in:                                     # fix-6: manual run with source links -> script grounded in them
            from .sources import fetch_sources
            user_sources = fetch_sources(links_in)
            if not forced and user_sources.get("titles"):
                forced = re.sub(r"\s+[-|–]\s+(Wikipedia|YouTube|Reddit).*$", "", user_sources["titles"][0]).strip() or None
                log.info("Topic taken from the first readable link: %r", forced)
        t = writer.pick_topic(niche, history, settings, mode, forced_topic=forced, fmt=fmt)
        if forced and (manual or calendar_entry):     # fix-7: a user-given topic is authoritative (never diverted)
            from .research import lock_user_topic
            try:
                t = lock_user_topic(t)
            except Exception as e:
                log.warning("user-topic lock skipped: %s", e)
                t = {**t, "user_topic": True}
        if user_sources and user_sources.get("context"):
            t["user_sources"] = user_sources
            t["context"] = ("SOURCES PROVIDED BY THE USER (the script must be based on these; do not add facts that "
                            "contradict them or invent details they do not support):\n" + user_sources["context"]
                            + ("\n\nOther background:\n" + t["context"] if t.get("context") else ""))
            t["sources"] = list(dict.fromkeys(links_in + (t.get("sources") or [])))
            r = t.get("research") or {}
            t["research"] = {**r, "found": True}
        fitted = F.fit_format(fmt, t.get("kind") or "general", fmt_explicit, mode)
        if fitted != fmt:
            log.info("Format %s does not suit a %s topic (%r) - using %s", fmt, t.get("kind"), t["topic"], fitted)
            fmt = fitted
        t["story"] = F.pick_story(history, t.get("kind") or "general", fmt=fmt) if (
            not t.get("story") or fmt in ("top_list", "myth_fact", "what_if", "versus")
            or (t.get("kind") in F.NAMED_KINDS and t["story"] not in F.NAMED_STORIES)) else t["story"]
        log.info("Story angle: %s (%s)", t["story"], F.STORY_FORMATS.get(t["story"], ("?",))[0])
        try:                                       # dashboard character / style sheets for a period (fail-safe)
            from .control import active_sheets
            from .cast import sheet_notes
            sheets = active_sheets(mode, override=sheet_override)
            if sheets.get("character") or sheets.get("style"):
                t["sheet_notes"] = sheet_notes(sheets, lang)
                log.info("Using sheets: character=%s style=%s", (sheets.get("character") or {}).get("name"),
                         (sheets.get("style") or {}).get("name"))
        except Exception as e:
            log.warning("sheets ignored: %s", e)
        from .factcheck import FactCheckError, check
        for attempt in range(2):
            if seconds:                               # manual length: honoured as asked (no 60-110 s / 5-8 min window)
                seconds = clamp_seconds(seconds, mode, settings)
                if mode == "short" and seconds > 180:
                    log.warning("Requested %.0fs Short is longer than YouTube's 3-minute Shorts limit - it will be a "
                                "normal (vertical) video on YouTube", seconds)
            try:
                script = writer.write_short(t, niche, settings, fmt, seconds) if mode == "short" else \
                    writer.write_long(t, niche, settings, max_sections, fmt, seconds)
            except llm.LLMError as e:
                if attempt == 1 or "All LLM providers failed" in str(e):
                    raise
                # the angle/format made the model miss the shape: retry once with the plain explainer shape
                log.warning("script writer failed (%s) - retrying with a plain explainer angle", str(e)[:160])
                t["story"] = "real_story" if t.get("kind") in F.NAMED_KINDS else "how_it_works"
                fmt = "standard" if not fmt_explicit else fmt
                continue
            try:
                check(script, settings)
                break
            except FactCheckError as e:
                log.warning("fact-check rejected the script (%s)%s", e, "; rewriting" if attempt == 0 else "")
                if attempt == 1:
                    raise
        if lang == "ml":                             # fix-8: fluent Malayalam from the fact-checked English script
            script = LG.to_malayalam(script, mode)
    script["series"], script["part"] = series, part
    script["language"] = lang
    if lang == "ml":
        script["scenes"] = LG.ensure_ml_cta(script["scenes"])     # t183u: the Malayalam CTA, narrated, at the end only
        script["captions"] = "en" if str(captions or script.get("captions") or "ml").lower().startswith("en") else "ml"
        if script["captions"] == "en" and any(not sc.get("text_en") for sc in script["scenes"]):
            try:                                     # English captions need an English line per scene
                ens = LG.translate_lines([sc["text"] for sc in script["scenes"]])
                for sc, e in zip(script["scenes"], ens):
                    sc.setdefault("text_en", e)
            except Exception as e:
                log.warning("English caption translation failed (%s) - using Malayalam captions", e)
                script["captions"] = "ml"
    if series and part:
        script["title"] = (script["title"][:80] + f" (Part {part})") if "part" not in script["title"].lower() else script["title"]
    from .audio import pick_mood
    script["mood"] = pick_mood(script)
    if theme_name is None:
        theme_name = auto_theme(script, niche)
    stamp = now_ist().strftime("%Y%m%d-%H%M%S")
    workdir = OUTPUT_DIR / "runs" / f"{stamp}-{mode}-{slugify(script['title'], 40)}"
    workdir.mkdir(parents=True, exist_ok=True)
    save_json(workdir / "script.json", script)
    save_json(workdir / "topic.json", t)
    log.info("Script: %r (%d scenes, %d words, %s, theme %s%s)", script["title"], len(script["scenes"]), script["word_count"],
             fmt, theme_name, ", AI cartoon subjects" if ai_subjects else "")

    # 2) voiceover with character voices (adjust speed to land inside the duration window)
    scenes = script["scenes"]
    try:                                       # fix-9: the character sheet's `voice` words (gender / softness / pace)
        from . import sheets as SH
        if sheets.get("character"):
            new = SH.apply_voice(settings, SH.character_profile(sheets["character"]), lang)
            if new is not settings:
                settings = new
                log.info("Character sheet voice: %s rate %s pitch %s", settings.get("voice"), settings.get("voice_rate"),
                         settings.get("voice_pitch"))
    except Exception as e:
        log.warning("sheet voice ignored: %s", e)
    rate = base_rate(settings)
    if story:                                  # fix-10: every line in its character's own voice
        from .story import voice_lines
        total = voice_lines(scenes, workdir, settings)
    else:
        total = voice_scenes(scenes, workdir, settings, rate)
    lo, hi = duration_window(mode, settings, seconds)
    free_len = bool(max_sections) or bool(user_script) or bool(story)   # fix-8: a user script is narrated as given - any length
    if user_script:
        lo, hi = 0.0, 1e9
        if mode == "short" and total > 180:
            log.warning("The script runs %.0fs - longer than YouTube's 3-minute Shorts limit (vertical video)", total)
    if not free_len and (total < lo or total > hi):
        target = (lo + 3) if total < lo else (hi - 3)
        new_pct = max(-15, min(30, _parse_rate(rate) + int(round((total / target - 1) * 100))))
        log.info("Duration %.1fs outside %.0f-%.0fs; re-voicing at rate %s", total, lo, hi, _rate_str(new_pct))
        total = voice_scenes(scenes, workdir, settings, _rate_str(new_pct))
    if not free_len and mode == "short" and total > hi:
        total = trim_scenes(scenes, total, hi)       # hard cap (Shorts window), drop least important middle scenes
    if not free_len and total < lo and len(scenes) > 2:
        total = pad_pauses(scenes, total, lo + 1.0)  # still short after the slower voice: longer beats between lines
    if not free_len and (total < lo - 2 or total > hi + 2):
        log.warning("Narration %.1fs is outside the %.0f-%.0fs window after re-voicing", total, lo, hi)
    log.info("Narration length: %.1fs", total)

    # 3) visuals
    sources: dict = {}
    anim_theme = None
    ambient: list[str] = []
    world = None
    asset_report: dict = {}
    if visual_mode == "animated":
        from .anim.icons import prefetch
        from .anim.planner import plan
        from .anim.theme import Theme
        try:
            anim_theme = Theme(theme_name)
        except FileNotFoundError as e:
            log.warning("%s - falling back to flat-cartoon", e)
            theme_name = "flat-cartoon"
            anim_theme = Theme(theme_name)
        # fix-8: the storyboard/labels are planned from English (Malayalam videos: the English line of each scene)
        plan_script = script if lang == "en" else {**script, "hook_text": script.get("hook_text_en") or "",
                                                     "scenes": [{**sc, "text": sc.get("text_en") or sc.get("image_prompt") or sc["text"]}
                                                                for sc in scenes]}
        if story:
            specs, ambient = [sc["anim"] for sc in scenes], []
            anim_theme.d["story_cast"] = story.get("story_cast") or {}
        else:
            specs, ambient = plan(plan_script, niche)
        host_cfg = None
        if not story:
            try:                                   # item 9: new look every video, never a repeated combination
                from . import sheets as SH
                from .cast import apply_style_sheet, choose as choose_cast
                from .control import sheet_images
                char_sheet, style_sheet = sheets.get("character"), sheets.get("style")
                ch_imgs = sheet_images(char_sheet)
                if ch_imgs:                        # fix-9: portrait from the reference image = on-screen host (+ colour hints)
                    host_cfg = SH.prepare_host(char_sheet, ch_imgs, workdir / "sheet")
                img_cols = SH.image_character_colors(host_cfg) if host_cfg else {}
                roles = sorted({str(c.get("role") or "narrator") for sp in specs for c in (sp.get("characters") or [])})
                main_set = next((s.get("bg") for s in specs if s.get("bg")), None)
                cast = choose_cast(roles or ["narrator"], f"{script['topic']}|{now_ist().isoformat()}",
                                   sheet=char_sheet, record=record_history, env=main_set, image_colors=img_cols)
                if cast:
                    anim_theme.d["cast"] = {k: v for k, v in cast.items() if not k.startswith("_")}
                    log.info("Cast look %s%s", cast.get("_fingerprint"), f" (sheet {cast['_sheet']})" if cast.get("_sheet") else "")
                    if cast.get("_sheet"):         # the sheet's character is THE host in every scene (one recognisable look)
                        for sp in specs:
                            for c in sp.get("characters") or []:
                                c["role"] = "narrator"
                changed = apply_style_sheet(anim_theme.d, style_sheet, images=sheet_images(style_sheet), workdir=workdir)
                if changed:
                    anim_theme = Theme(data=anim_theme.d)
                    log.info("Style sheet applied: %s", ", ".join(changed))
                    sw = anim_theme.d.get("_sheet_world")
                    if sw:
                        for sp in specs:
                            if not sp.get("bg") or sp.get("bg") == "neutral":
                                sp["bg"] = sw
                if host_cfg:
                    anim_theme.d["host"] = host_cfg
                    log.info("Host portrait from the reference image: box %s face %s", host_cfg.get("box"), host_cfg.get("face"))
            except Exception as e:
                log.warning("cast/style step skipped: %s", e)
        if settings.get("assets", {}).get("enabled", True) and not story:
            from .anim.subjects import resolve_subjects
            t_a = time.time()
            asset_report = resolve_subjects(specs, script["topic"], [sc["text"] for sc in plan_script["scenes"]], anim_theme,
                                            max_subjects=settings.get("assets", {}).get("max_subjects", 6))
            asset_report["seconds"] = round(time.time() - t_a, 1)
        if settings.get("photos", {}).get("enabled", True) and not story:      # fix-8: real licensed photos as framed scenes
            try:
                from .anim.photos import assign as assign_photos
                pcred = assign_photos(specs, scenes, script["topic"], mode,
                                      settings.get("photos", {}).get("max_" + mode),
                                      texts_en=[sc["text"] for sc in plan_script["scenes"]])
                if pcred:
                    asset_report["credits"] = list(dict.fromkeys((asset_report.get("credits") or []) + pcred))
                asset_report["photo_scenes"] = [i for i, sp in enumerate(specs) if sp.get("type") == "photo"]
            except Exception as e:
                log.warning("photo scenes skipped: %s", e)
        if lang == "ml" and not story:         # t183u: every on-screen word in Malayalam (labels, cards, hook, sections)
            n_loc = LG.localize_specs(specs, scenes)
            for sp in specs:
                if sp.get("type") == "photo":
                    sp["credit_prefix"] = "ചിത്രം"
            log.info("Malayalam on-screen text: %d labels translated", n_loc)
        for sc, spec in zip(scenes, specs):
            sc["anim"] = spec
            sc["no_captions"] = spec.get("type") in FORMAT_SCENES or (bool(story) and bool(sc.get("speaker")))
        world = next((s.get("bg") for s in specs if s.get("bg")), "sky")
        # fix-12: animation quality switches (settings < config/animation.json < this run's dashboard options)
        from .anim.quality import resolve as resolve_quality
        quality = resolve_quality(settings)
        anim_theme.d["quality"] = quality
        if quality["scene_art"]["enabled"]:            # AI scene art with motion (falls back to the drawn sets)
            from .anim.sceneart import prepare as prepare_art
            asset_report["scene_art"] = prepare_art(specs, plan_script["scenes"], script["topic"], mode, w, h, workdir, quality)
        save_json(workdir / "animation_plan.json", {"theme": theme_name, "world": world, "ambient": ambient,
                                                    "assets": asset_report, "scenes": specs, "ai_subjects": ai_subjects})
        prefetch(_collect_emojis(specs) + ambient)
        sources = {"animated": len(scenes)}
    else:
        imgs = generate_images(scenes, workdir / "images", w, h, settings.get("image_style", ""), script["topic"])
        for sc, im in zip(scenes, imgs):
            sc["image"] = im["path"]
            sources[im["source"]] = sources.get(im["source"], 0) + 1

    # 4) timeline + captions
    gap = settings.get("scene_gap_seconds", 0.12)
    t0 = 0.0
    for sc in scenes:
        sc["frames"] = max(1, round((sc["audio_duration"] + sc.get("gap", gap)) * fps))
        sc["start"], sc["end"] = t0, t0 + sc["frames"] / fps
        sc["words"] = [{"word": x["word"], "start": t0 + x["start"], "end": t0 + x["end"]} for x in sc["words_rel"]]
        t0 = sc["end"]
    duration = t0
    if story:                                  # fix-10: the camera flows on across the lines of one story scene
        first: dict = {}
        for sc in scenes:
            sp = sc.get("anim") or {}
            first.setdefault(sp.get("scene_no"), sc["start"])
            sp["t_off"] = round(sc["start"] - first[sp.get("scene_no")], 3)
    if lang == "ml" and script.get("captions") == "en":     # fix-8: English captions timed to the Malayalam speech
        for sc in scenes:
            sc["caption_text"] = sc.get("text_en") or ""
            sc["caption_words"] = LG.timed_translation(sc)
            sc["keywords"] = []
    cap_style = None
    if anim_theme is not None:
        c = anim_theme.d.get("caption", {})
        cap_style = {"font": c.get("font", "Anton"), "size": c.get("size_short" if mode == "short" else "size_long"),
                     "primary": anim_theme.ass_colour(c.get("primary", "#FFFFFF")),
                     "keyword": anim_theme.ass_colour(c.get("keyword", "#FFE500")),
                     "outline": anim_theme.ass_colour(c.get("outline", "#000000")),
                     "outline_width": c.get("outline_width"), "y_ratio": c.get("y_ratio_short"),
                     "uppercase": c.get("uppercase", True)}
    if lang == "ml" and script.get("captions") != "en":     # Malayalam captions: Noto Sans Malayalam (HarfBuzz-shaped)
        cap_style = dict(cap_style or {})
        base = cap_style.get("size") or (settings.get("captions", {}).get("short_font_size", 104) if mode == "short"
                                          else settings.get("captions", {}).get("long_font_size", 70))
        cap_style.update(font=LG.ML_FONT, uppercase=False, size=int(base * 0.74))
    if story and cap_style is not None:           # fix-10: narration captions sit below the characters' name tags
        cap_style["y_ratio"] = 0.86 if mode == "short" else 0.9
    # CTA windows + poster known before captions so captions avoid them
    cta_w = []
    if anim_theme is not None:
        from .anim.thumbnail import cta_windows      # Shorts: once (end); long: twice (mid + end) by default
        cta_w = cta_windows(settings, mode, duration, scenes[-1]["start"])
        if lang == "ml" and scenes[-1].get("ml_cta"):   # t183u: Malayalam CTA card over the narrated CTA line only
            st = scenes[-1]["start"] + 0.2
            cta_w = [(round(st, 2), round(max(3.5, duration - st - 0.3), 2))]
    # fix-7: long videos - "Watch next" end card (best-performing video) in the last ~9 s, instead of the end CTA
    wn = None
    if mode == "long" and anim_theme is not None and (settings.get("watch_next") or {}).get("enabled", True):
        try:
            from . import watchnext
            best = watchnext.best_video(exclude_topic=script.get("topic"))
            win = watchnext.window(duration)       # fix-11: was `w = ...`, which overwrote the video WIDTH with a
            if best and win:                       # (start, dur) tuple -> build_ass crashed on every long video
                wn = {"t0": win[0], "dur": win[1], **best}
                cta_w = [(a, d) for a, d in cta_w if a + d <= win[0] + 0.5]
                log.info("Watch next end card: %s (%s)", best["title"], best["url"])
        except Exception as e:
            log.warning("watch-next skipped: %s", e)
    use_poster_flag = anim_theme is not None and mode == "short" and settings.get("poster", {}).get("enabled", True)
    ass = build_ass(scenes, workdir / "captions.ass", w, h, mode, settings,
                    hook_text="" if anim_theme is not None else script["hook_text"],
                    hook_seconds=settings.get("hook_seconds", 3.0), style=cap_style,
                    delay=0.85 if use_poster_flag else 0.0,
                    blackout=[(a, a + d) for a, d in cta_w] if mode == "short" else None,
                    avoid=[(a, a + d) for a, d in cta_w])

    # 5) render
    music_file = music or (settings.get("music", {}).get("file") or None)
    if music_file and not Path(music_file).is_absolute():
        music_file = str(ROOT / music_file)
    use_sfx = settings.get("sfx", {}).get("enabled", True) if sfx is None else sfx
    final_name = f"{stamp}-{mode}-{slugify(script['title'], 50)}.mp4"
    save_json(workdir / "timeline.json", {
        "mode": mode, "width": w, "height": h, "fps": fps, "hook_text": script["hook_text"], "ambient": ambient, "world": world,
        "theme": theme_name,
        "scenes": [{k: sc.get(k) for k in ("text", "keywords", "anim", "audio", "audio_duration", "frames", "start", "end",
                                           "words", "words_rel", "section", "section_start", "speaker", "voice")} for sc in scenes]})
    video_raw, events = None, None
    poster = None
    hero = None
    if anim_theme is not None:
        from .anim.renderer import collect_sfx, render_animation
        timeline = [{"spec": sc["anim"], "start": sc["start"], "end": sc["end"], "frames": sc["frames"],
                     "words": sc["words_rel"], "text": sc["text"]} for sc in scenes]
        if (anim_theme.d.get("quality") or {}).get("lipsync", "audio") == "audio":   # fix-12: voice-driven mouths
            from .anim.lipsync import envelope
            t_env = time.time()
            for item, sc in zip(timeline, scenes):
                item["env"] = envelope(sc["audio"]) if sc.get("audio") else []
            log.info("Lip-sync envelopes for %d scenes in %.1fs", len(timeline), time.time() - t_env)
        hero = _hero(scenes)
        badge = {"quiz": "QUIZ", "myth_fact": "MYTH OR FACT?", "top_list": "TOP 5" if mode == "short" else None}.get(fmt)
        if part:
            badge = f"PART {part}"
        poster_title = script["hook_text"]
        if lang == "ml":                                  # t183u: Malayalam hook (HarfBuzz-shaped poster text)
            poster_title = _thumb_title(script)
            badge = LG.ml_badge(badge)
        poster = {"title": poster_title, "emoji": hero, "env": world, "role": _hero_role(scenes),
                  "badge": badge, "seed": 7}
        use_poster = poster if use_poster_flag else None
        render_t0 = time.time()
        video_raw = render_animation(timeline, anim_theme, w, h, fps, workdir, ambient, world=world, cta=cta_w,
                                     poster=use_poster, watch_next=wn,
                                     cta_extra={"lang": "ml", "ml_lines": list(LG.ML_CTA_LINES)} if lang == "ml" else None)
        events = collect_sfx(timeline, anim_theme, w, h, fps, world, cta_w, use_poster) if use_sfx else []
    else:
        render_t0 = time.time()
    final = render_video(scenes, ass, workdir / final_name, workdir, w, h, fps, settings, music_file=music_file,
                         sfx=use_sfx, seed=hash(script["topic"]) % 10**6, video_raw=video_raw,
                         extras={"mood": script["mood"], "sfx_events": events, "seed": hash(script["topic"]) % 1000})
    render_seconds = round(time.time() - render_t0, 1)
    log.info("Render finished in %.1fs", render_seconds)
    final_out = Path(out) if out else final
    if out:
        final_out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(final, out)

    # 6) thumbnail: long = 16:9 auto-thumbnail; short = the poster frame as 9:16 image
    thumb = None
    if anim_theme is None or not poster:
        log.warning("Thumbnail not rendered: theme=%s poster=%s", anim_theme is not None, bool(poster))
    if anim_theme is not None and poster:
        tw, th_ = (1280, 720) if mode == "long" else (1080, 1920)
        try:                                              # fix-8: designed thumbnail (real photo + cut-out + big words)
            from .anim.thumbdesign import design
            from .anim.assets import LIB
            # the first verified topic photo of the video (e.g. the real lighthouse) beats the hero prop
            tphoto = next((str(LIB / sc["anim"]["photo"]) for sc in scenes if (sc.get("anim") or {}).get("type") == "photo"
                           and sc["anim"].get("photo") and (LIB / sc["anim"]["photo"]).exists()), None)
            tcut = None if tphoto else (hero if str(hero).startswith("img:") else None)
            tinfo = design(workdir / "thumbnail.png", tw, th_, _thumb_title(script), script["topic"], anim_theme,
                           cutout=tcut, photo=tphoto, lang=lang,
                           badge=poster.get("badge"), ai_prompt=(scenes[0].get("image_prompt") if scenes else None))
            thumb = workdir / "thumbnail.png"
            if tinfo.get("credit"):
                asset_report["credits"] = list(dict.fromkeys((asset_report.get("credits") or []) + [tinfo["credit"]]))
            if mode == "short" and settings.get("thumbnail", {}).get("landscape_for_shorts", True):
                design(workdir / "thumbnail_16x9.png", 1280, 720, _thumb_title(script), script["topic"], anim_theme,
                       cutout=tcut, photo=tphoto, lang=lang, badge=poster.get("badge"))
        except Exception as e:
            log.warning("designed thumbnail failed (%s) - drawn poster thumbnail instead", e)
            try:
                from .anim.thumbnail import render_png
                thumb = render_png(workdir / "thumbnail.png", anim_theme, tw, th_, **{**poster, "title": poster_title})
            except Exception as e2:
                log.warning("thumbnail failed: %s", e2)
        if thumb and out:
            shutil.copy(thumb, Path(out).with_suffix(".thumbnail.png"))

    # 7) metadata
    extra = []
    if script.get("sources"):
        extra.append("Sources:\n" + "\n".join(f"- {s}" for s in script["sources"][:5]))
    fc = script.get("factcheck") or {}
    if fc.get("sources"):
        extra.append("Fact-checked against:\n" + "\n".join(f"- {s}" for s in fc["sources"][:4]))
    if asset_report.get("credits"):      # CC BY / BY-SA photos legally need their credit line
        extra.append("Image credits:\n" + "\n".join(f"- {c}" for c in asset_report["credits"]))
    # Optional text lines (both OFF by default; the YouTube "altered or synthetic content" API flag is still set).
    if anim_theme is not None and settings.get("credit_line", False):
        extra.append("Emoji graphics: Twemoji (CC-BY 4.0). Music & sound effects: original, generated for this channel.")
    if settings.get("ai_disclosure", False):
        extra.append("Made with AI assistance: AI-written and AI-fact-checked script, AI narration voices, computer animation.")
    if wn:                                            # fix-7: best video link in the long-video description
        links = list(links or []) + [f"\u25B6 Watch next: {wn['title']} - {wn['url']}"]
    if lang == "ml":                                  # fix-8: bilingual packaging for Malayalam videos
        mcfg = settings.get("malayalam", {}) or {}
        en_t = script.get("title_en")
        if mcfg.get("bilingual_title", True) and en_t and "|" not in script["title"] and len(script["title"]) + len(en_t) + 3 <= 92:
            script["title"] = f"{script['title']} | {en_t}"
        if script.get("description_en") and script["description_en"] not in script.get("description", ""):
            script["description"] = (script.get("description", "") + "\n\n" + script["description_en"]).strip()
        extra.insert(0, "Language: Malayalam (മലയാളം)" + (" - English subtitles burned in" if script.get("captions") == "en" else ""))
    meta = build_metadata(script, scenes, mode, niche=niche, links=links, extra=extra, settings=settings)
    meta["language"] = lang
    meta["synthetic"] = True
    meta["first_comment"] = first_comment(script, mode)
    if wn:
        meta["first_comment"] = (meta["first_comment"] or "") + f"\n\n\u25B6 Watch next: {wn['title']}\n{wn['url']}"
        meta["watch_next"] = {k: wn[k] for k in ("id", "title", "url", "views") if k in wn}
    save_json(workdir / "metadata.json", meta)

    # 8) post
    results: dict = {}
    item_id = f"{stamp}-{mode}"
    preview = None
    if upload and post != "none":
        from .previews import make_preview           # fix-6: small JPEG preview for the dashboard
        preview = make_preview(thumb, item_id)
    if not upload or post == "none":
        results = {"skipped": "no-upload mode"}
    elif post == "verify":
        from . import store
        rec = store.put("approval", item_id, {"mode": mode, "meta": meta, "duration": duration, "title": script["title"],
                                              "preview": preview, "style": anim_theme.name if anim_theme is not None else None,
                                              "niche": niche["niche"], "format": fmt, "publish_at": publish_at,
                                              "history": {**_history_entry(script, mode, duration, fmt, niche, None), "item_id": item_id, "preview": preview},
                                              "created": now_ist().isoformat(timespec="seconds")},
                        [final_out] + ([thumb] if thumb else []))
        results = {"pending_approval": rec["id"]}
        link = os.getenv("DASHBOARD_URL", "").rstrip("/")
        cap = (f"\U0001F440 <b>Review before posting</b> ({mode}, {duration:.0f}s)\n<b>{notify.esc(script['title'])}</b>\n"
               f"Tap a button below, send <code>/approve {rec['id']}</code>, or use the NS Control Panel"
               + (f": {link}/#approvals" if link else "."))
        notify.send_video(final_out, cap, fallback_link=(f"{link}/#approvals" if link else notify.run_url()),
                          buttons=notify.approval_buttons(rec["id"]))
    else:
        results = upload_all(final_out, meta, duration, mode, settings, publish_at=publish_at, thumbnail=thumb,
                             comment=meta["first_comment"] if settings.get("youtube", {}).get("first_comment", True) else None,
                             priority="normal" if manual else "scheduled")
        _queue_followups(results, final_out, meta, duration, mode, publish_at, thumb, item_id)

    # 9a) heads-up Shorts for every long video (Day 2 upload -> public Day 4, Day 3 upload -> public Day 7)
    headsups = []
    hcfg = settings.get("headsup", {}) or {}
    if (mode == "long" and anim_theme is not None and hcfg.get("enabled", True) and post != "none" and upload
            and make_clips is not False):
        try:
            headsups = _make_headsups(workdir, scenes, script, settings, anim_theme, world, results, meta, niche,
                                      item_id, publish_at, post)
        except Exception as e:                      # never fails the long video itself
            log.error("heads-up Shorts failed: %s", e)
            notify.error("Heads-up Shorts", e)

    # 9) Long-to-Shorts clips -> backlog (legacy teaser backlog; off by default now that heads-up Shorts exist)
    clips_out = []
    want_clips = settings.get("clips", {}).get("enabled", True) if make_clips is None else make_clips
    if mode == "long" and anim_theme is not None and want_clips and post != "none" and upload:
        try:
            from .clips import make_clips as _mk
            long_id = (results.get("youtube") or {}).get("id")
            clips_out = _mk(workdir, scenes, script, settings, anim_theme, world, voice_for)
            from . import store
            for k, c in enumerate(clips_out):
                cm = _clip_meta(c, script, meta, long_id, niche)
                store.put("clip", f"{item_id}-c{k + 1}", {"mode": "clip", "meta": cm, "duration": c["duration"],
                                                          "title": c["title"], "parent_title": script["title"],
                                                          "parent_youtube_id": long_id, "niche": niche["niche"],
                                                          "created": now_ist().isoformat(timespec="seconds")},
                          [Path(c["path"]), Path(c["poster"])])
            log.info("Queued %d clips in the backlog", len(clips_out))
        except Exception as e:
            log.error("clip generation failed: %s", e)
            notify.error("Long-to-Shorts clips", e)

    # 10) history
    ok_uploads = [k for k, v in results.items() if isinstance(v, dict) and v.get("id")]
    failed_uploads = [k for k in results if k.endswith("_error")]
    if record_history and failed_uploads and not ok_uploads:
        log.error("All uploads failed (%s); NOT recording topic in history", failed_uploads)
        record_history = False
    if record_history and post != "verify":
        entry = {**_history_entry(script, mode, duration, fmt, niche, results, publish_at), "item_id": item_id,
                 "preview": preview, "style": anim_theme.name if anim_theme is not None else None}
        writer.advance_category(history, niche)
        record(niche["niche"], history, entry)
        log.info("History updated: %s", entry["title"])
    elif record_history and post == "verify":   # reserve the topic so nothing else picks it while waiting
        writer.advance_category(history, niche)
        record(niche["niche"], history, {**_history_entry(script, mode, duration, fmt, niche, None), "pending": item_id,
                                         "preview": preview})

    summary = {"mode": mode, "niche": niche["niche"], "niche_provider": niche.get("provider", "default"), "format": fmt,
               "topic": script["topic"], "title": script["title"], "duration": round(duration, 2),
               "resolution": f"{w}x{h}", "video": str(final_out), "thumbnail": str(thumb) if thumb else None,
               "workdir": str(workdir), "image_sources": sources, "visual_mode": visual_mode, "theme": theme_name,
               "ai_subjects": ai_subjects, "render_seconds": render_seconds, "uploads": results, "publish_at": publish_at,
               "post": post, "slot": slot, "factcheck": {k: fc.get(k) for k in ("checked", "fixed", "flagged", "sources", "skipped")},
               "clips": clips_out, "headsups": headsups, "metadata": meta}
    save_json(workdir / "summary.json", summary)
    save_json(OUTPUT_DIR / "latest.json", summary)
    _alert(summary)
    if not keep_temp:
        for p in list(workdir.glob("shots")) + list(workdir.glob("segments")) + list(workdir.glob("*.wav")):
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
    return summary


# ------------------------------------------------------------------ helpers
GENERIC_EMOJI = set("\u2728\U0001F4A1\u26A1\u2B50\U0001F31F\u2753\u2757\U0001F4AC\U0001F525\U0001F4A5\u2705\u274C\U0001F44D\U0001F440\U0001F914")


def _hero(scenes) -> str:
    from .anim.icons import IMG_PREFIX
    for sc in scenes[1:]:
        sp = sc.get("anim") or {}
        for o in sp.get("objects") or []:
            e = o.get("emoji") if isinstance(o, dict) else None
            if isinstance(e, str) and e.startswith(IMG_PREFIX):
                return e
    for sc in scenes[1:]:                              # a drawn prop of the subject (Tetris pieces) beats an emoji
        for o in (sc.get("anim") or {}).get("objects") or []:
            e = o.get("emoji") if isinstance(o, dict) else None
            if isinstance(e, str) and e.startswith("draw:") and not e.startswith("draw:badge:"):
                return e
    # otherwise the most frequent *specific* emoji in the video (generic symbols like sparkles make weak thumbnails)
    from collections import Counter
    count = Counter(e for e in _collect_emojis([sc.get("anim") or {} for sc in scenes])
                    if e.replace("\ufe0f", "") not in GENERIC_EMOJI)
    if count:
        return count.most_common(1)[0][0]
    return "\u2728"


def _hero_role(scenes) -> str:
    for sc in scenes:
        for c in (sc.get("anim") or {}).get("characters") or []:
            if c.get("role") and c["role"] != "narrator":
                return c["role"]
    return "narrator"


def _thumb_title(script) -> str:
    """2-4 big words: the on-screen hook (Malayalam videos: the Malayalam hook, else the Malayalam title)."""
    if script.get("language") == "ml":
        from .language import ml_ratio                # never an English hook on a Malayalam thumbnail
        h = next((x for x in (script.get("hook_text_ml"), script.get("hook_text")) if x and ml_ratio(x) > 0.5),
                 str(script["title"]).split("|")[0].strip())
    else:
        h = script.get("hook_text") or script["title"]
    return str(h)                                    # thumbdesign.pick_words keeps the 2-4 strongest words


def _history_entry(script, mode, duration, fmt, niche, results, publish_at=None) -> dict:
    e = {"topic": script["topic"], "title": script["title"], "category": script.get("category"),
         "hook": script.get("hook_text"), "subject": script.get("subject"), "score": script.get("score"),
         "trend": script.get("trend"), "format": fmt, "story": script.get("story"), "kind": script.get("kind"),
         "series": script.get("series"), "part": script.get("part"),
         "mode": mode, "duration": round(duration, 1), "keywords": script.get("tags", [])[:10], "publish_at": publish_at,
         "niche": niche["niche"], "language": script.get("language", "en"),
         "user_script": bool(script.get("user_script"))}
    for platform in ("youtube", "facebook", "instagram"):
        if results and isinstance(results.get(platform), dict) and results[platform].get("id"):
            e[f"{platform}_id"] = results[platform]["id"]
    if results and isinstance(results.get("youtube"), dict):
        e["ab_titles"] = script.get("alt_titles")
    if e.get("youtube_id"):                  # done by maintenance once it is public (log channel, playlists)
        e["log_pending"] = e["playlist_pending"] = True
    return {k: v for k, v in e.items() if v is not None}


def _clip_meta(c, script, long_meta, long_id, niche) -> dict:
    s2 = {**script, "title": c["title"], "hook_text": c["hook"], "mode": "clip", "format": "clip"}
    link = f"\u25B6 Full video: {script['title']} - https://youtu.be/{long_id}" if long_id else \
        f"\u25B6 Full video on the channel: {script['title']}"
    m = build_metadata(s2, [{"text": "Watch the full video on the channel!"}], "clip", niche=niche, links=[link])
    m["synthetic"] = True
    m["first_comment"] = f"\U0001F3AC The full story: https://youtu.be/{long_id}" if long_id else "\U0001F3AC Full video on the channel!"
    m["parent_youtube_id"] = long_id
    return m


def _headsup_meta(c, script, long_id, niche, settings, n) -> dict:
    url = f"https://youtu.be/{long_id}" if long_id else None
    s2 = {**script, "title": c["title"], "hook_text": c["hook"], "mode": "clip", "format": "clip"}
    lead = (f"\U0001F449 FULL VIDEO: {url}" if url else "\U0001F449 FULL VIDEO: on the channel (link added when it is live)")
    link = f"\u25B6 Full video: {script['title']} - {url}" if url else f"\u25B6 Full video on the channel: {script['title']}"
    m = build_metadata(s2, [{"text": "Check out the link in the description for the full video!"}], "clip", niche=niche,
                       links=[link], settings=settings)
    cta = "Check out the link in the description for the full video!"
    body = re.sub(r"\n{3,}", "\n\n", m["description"].replace(cta, "")).strip()      # said once, at the top
    m["description"] = lead + "\n" + cta + "\n\n" + body
    m["synthetic"] = True
    m["first_comment"] = (f"\U0001F3AC Full video: {url}" if url else "\U0001F3AC Full video on the channel!")
    m["parent_youtube_id"] = long_id
    m["headsup"] = n
    return m


def _make_headsups(workdir, scenes, script, settings, theme, world, results, meta, niche, item_id, publish_at, post):
    """Render the 2 heads-up Shorts now (the long video's audio + animation are already here, so this costs a few
    render minutes instead of a new run) and park them in the private store with their posting plan."""
    from . import store
    from .clips import make_clips as _mk
    hcfg = settings.get("headsup", {}) or {}
    long_id = (results.get("youtube") or {}).get("id")
    if post != "verify" and not long_id:
        log.warning("long video has no YouTube id (upload failed?) - no heads-up Shorts")
        return []
    clips = _mk(workdir, scenes, script, settings, theme, world, voice_for, n=int(hcfg.get("count", 2)), headsup=True)
    up_days = hcfg.get("upload_after_days", [1, 2])
    pub_days = hcfg.get("publish_after_days", [3, 6])
    base = (publish_at or now_ist().isoformat())[:10] if long_id else None      # Day 1 (unknown until approved)
    out = []
    for k, c in enumerate(clips):
        hm = _headsup_meta(c, script, long_id, niche, settings, k + 1)
        rec = store.put("headsup", f"{item_id}-h{k + 1}", {
            "mode": "clip", "meta": hm, "duration": c["duration"], "title": c["title"], "n": k + 1,
            "parent_title": script["title"], "parent_item": item_id, "parent_youtube_id": long_id, "base_date": base,
            "upload_after_days": int(up_days[min(k, len(up_days) - 1)]),
            "publish_after_days": int(pub_days[min(k, len(pub_days) - 1)]),
            "niche": niche["niche"], "created": now_ist().isoformat(timespec="seconds")},
            [Path(c["path"]), Path(c["poster"])])
        out.append({"id": rec["id"], "title": c["title"], "duration": c["duration"]})
    log.info("Heads-up Shorts parked: %s", [o["title"] for o in out])
    return out


def _queue_followups(results, video, meta, duration, mode, publish_at, thumb, item_id):
    """Facebook scheduling refused / Instagram (no API scheduling) -> store + post at publish time by maintenance."""
    need = [p for p in ("facebook", "instagram") if results.get(f"{p}_pending")]
    if not need:
        return
    from . import store
    try:
        store.put("followup", item_id, {"platforms": need, "mode": mode, "meta": meta, "duration": duration,
                                        "publish_at": publish_at, "facebook_id": (results.get("facebook") or {}).get("id")},
                  [video] + ([thumb] if thumb else []))
    except Exception as e:
        log.error("could not queue follow-up posts: %s", e)


def _alert(summary: dict) -> None:
    up = summary.get("uploads") or {}
    yt = up.get("youtube") or {}
    lines = [f"\U0001F3AC <b>{notify.esc(summary['title'])}</b>",
             f"{summary['mode']} \u00B7 {summary['format']} \u00B7 {summary['duration']:.0f}s \u00B7 {notify.esc(summary['niche'])}"]
    if yt.get("url"):
        lines.append(f"YouTube: {yt['url']}" + (f" (goes public {summary['publish_at'][:16].replace('T', ' ')} IST)"
                                                 if summary.get("publish_at") else ""))
    if (up.get("facebook") or {}).get("id"):
        lines.append(f"Facebook: {up['facebook']['type']} {up['facebook']['id']}" +
                     (" (scheduled)" if up["facebook"].get("scheduled") else ""))
    if yt.get("comment_pending"):
        lines.append("\U0001F4AC First comment queued - posted automatically once the video is public")
    te = str(yt.get("thumbnail_error") or "")
    if te and ("403" in te or "permission" in te.lower()):
        # channel not phone-verified: warn ONCE instead of on every upload
        notify.once("yt_thumbnail_verify",
                    "\u26A0\uFE0F YouTube won't accept custom thumbnails yet (403): the channel isn't verified. "
                    "Verify it once at https://www.youtube.com/verify (phone code), then thumbnails work "
                    "automatically. Until then YouTube picks a frame (Shorts start with a thumbnail-style frame).")
    elif te and not te.startswith("skipped"):
        lines.append(f"\u26A0\uFE0F thumbnail: {notify.esc(te[:200])}")
    for k, v in up.items():
        if k.endswith("_error"):
            lines.append(f"\u26A0\uFE0F {k}: {notify.esc(str(v)[:300])}")
    if summary.get("clips"):
        lines.append(f"\u2702\uFE0F {len(summary['clips'])} teaser clips queued")
    if summary.get("headsups"):
        lines.append(f"\U0001F4E3 {len(summary['headsups'])} heads-up Shorts ready (Day 2 -> live Day 4, Day 3 -> live Day 7)")
    if up.get("pending_approval") or up.get("skipped"):
        return                                     # verify flow sends its own message; dry runs stay quiet
    notify.send("\n".join(lines))
