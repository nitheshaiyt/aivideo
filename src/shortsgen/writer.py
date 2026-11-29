"""Topic selection and script writing (short + long-form) via free LLMs."""
from __future__ import annotations

import datetime as dt
import os
import logging
import random
import re

from . import formats as F
from . import llm
from .config import now_ist
from .history import find_duplicate, keywords

log = logging.getLogger("shortsgen.writer")

SYSTEM = ("You are an expert scriptwriter for 'NidhiVerse Simplified', a faceless English YouTube channel of "
          "mind-blowing facts. You write accurate, surprising, punchy, conversational narration that "
          "keeps viewers watching to the end. You always reply with strict, valid JSON only.")


def words(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9']+", text or ""))


# --------------------------------------------------------------------------- topics
RUBRIC = ("curiosity", "wow", "hook", "appeal", "visual")


def next_category(niche: dict, history: dict) -> str | None:
    cats = niche.get("categories") or []
    if not cats:
        return None
    if niche.get("category_mode") == "random":
        return random.choice(cats)
    idx = int(history.get("category_index", 0)) % len(cats)
    return cats[idx]


def category_plan(niche: dict, history: dict, window: int = 10) -> tuple[list[str], str | None, dict]:
    """Categories ordered by how rarely they were used in the last `window` videos; never the last one again."""
    cats = niche.get("categories") or []
    vids = history.get("videos", [])
    last = vids[-1].get("category") if vids else None
    used: dict = {c: 0 for c in cats}
    for v in vids[-window:]:
        if v.get("category") in used:
            used[v["category"]] += 1
    order = sorted(cats, key=lambda c: (used[c], random.random()))
    allowed = [c for c in order if c != last] or order
    return allowed, last, used


def _parse_date(s):
    try:
        return dt.datetime.fromisoformat(str(s))
    except (TypeError, ValueError):
        return None


def subject_cooldown(subject: str, topic: str, history: dict, weeks: int) -> str | None:
    """Same core subject (e.g. 'tardigrade') covered within `weeks`? Returns the past title if so."""
    keys = keywords(subject or "") or set()
    if not keys:
        return None
    cutoff = now_ist() - dt.timedelta(weeks=weeks)
    for v in reversed(history.get("videos", [])):
        d = _parse_date(v.get("date"))
        if d is not None and d.tzinfo is None:
            d = d.replace(tzinfo=cutoff.tzinfo)
        if d is not None and d < cutoff:
            continue
        past = keywords(" ".join(str(v.get(k) or "") for k in ("subject", "topic", "title")))
        if keys <= past or (len(keys) == 1 and keys & past):
            return v.get("title") or v.get("topic")
    return None


def trend_quota_left(history: dict, settings: dict, mode: str) -> int:
    cfg = settings.get("trends", {})
    if not cfg.get("enabled", True):
        return 0
    now = now_ist()
    n = 0
    for v in history.get("videos", []):
        d = _parse_date(v.get("date"))
        if not v.get("trend") or d is None or v.get("mode", "short") != mode:
            continue
        if (mode == "short" and d.date() == now.date()) or (mode != "short" and (now.date() - d.date()).days < 7):
            n += 1
    cap = cfg.get("max_per_day_short", 2) if mode == "short" else cfg.get("max_per_week_long", 1)
    return max(0, cap - n)


def _generate(niche, allowed, avoid, n, length_hint) -> list[dict]:
    avoid_txt = "\n".join(f"- {t}" for t in avoid[-120:]) or "- (none yet)"
    cats = ", ".join(allowed) if allowed else niche["niche"]
    prompt = f"""Channel niche: {niche['niche']}
Niche description: {niche.get('description') or 'n/a'}
Language: {niche.get('language', 'English')}
Categories to choose from (spread the ideas across them, favour the first ones): {cats}

Brainstorm {n} fresh, SPECIFIC, scroll-stopping topics for {length_hint}.
Each must have a strong curiosity gap or a "wait, WHAT?" fact that is TRUE (or a scientifically grounded what-if),
be easy to show visually, and appeal to a broad audience. Good: "The animal that survived space without a suit",
"Why octopuses have three hearts and blue blood". Bad (vague): "Animal facts".
All ideas must be different from each other and from these already-covered topics:
{avoid_txt}

Return JSON: {{"topics": [{{"topic": "...", "angle": "the surprising angle in one sentence",
  "category": "one of the categories", "subject": "core subject in 1-3 words (e.g. 'tardigrade')"}}]}}"""

    def _v(d):
        t = d.get("topics") or d.get("items")
        return None if isinstance(t, list) and len(t) >= 3 else "need a 'topics' list with at least 3 items"
    data = llm.complete_json(prompt, SYSTEM, _v, temperature=1.0)
    out = []
    for t in data.get("topics") or data.get("items"):
        if isinstance(t, str):
            t = {"topic": t}
        if isinstance(t, dict) and str(t.get("topic") or "").strip():
            t["topic"] = str(t["topic"]).strip()
            out.append(t)
    return out


def score_candidates(cands: list[dict], niche: dict) -> None:
    """LLM rubric: curiosity gap, surprise/wow, hook strength, broad appeal, visual potential (0-10 each)."""
    listing = "\n".join(f"{i}. {c['topic']} - {c.get('angle', '')}" for i, c in enumerate(cands))
    prompt = f"""Rate each video topic for a YouTube Shorts / Facebook Reels facts channel ({niche['niche']}).
Score 0-10 on: curiosity (curiosity gap - do I NEED to know?), wow (surprise factor), hook (can the first 3 seconds
stop the scroll?), appeal (broad, global audience), visual (easy to animate clearly). Be harsh: 9-10 is rare.

{listing}

Return JSON: {{"scores": [{{"i": 0, "curiosity": 0, "wow": 0, "hook": 0, "appeal": 0, "visual": 0}}]}}"""
    try:
        d = llm.complete_json(prompt, "You are a ruthless viral-content strategist. Reply with strict JSON only.",
                              lambda d: None if isinstance(d.get("scores"), list) else "missing 'scores'", temperature=0.2)
        for sc in d["scores"]:
            try:
                c = cands[int(sc["i"])]
            except (KeyError, ValueError, IndexError, TypeError):
                continue
            parts = {k: max(0.0, min(10.0, float(sc.get(k, 0) or 0))) for k in RUBRIC}
            c["rubric"] = parts
            c["score"] = round(sum(parts.values()) / len(parts), 2)
    except (llm.LLMError, ValueError) as e:
        log.warning("topic scoring failed (%s); using neutral scores", e)
    for c in cands:
        c.setdefault("score", 5.0)


FORMAT_TOPIC_HINT = {
    "quiz": "a QUIZ (3 guessable questions with surprising answers about one subject)",
    "myth_fact": "a MYTH VS FACT video (a subject with several popular misconceptions)",
    "top_list": "a TOP-N COUNTDOWN (a ranked list, e.g. '5 Strangest ...', '7 Biggest ...')",
    "what_if": "a WHAT IF scenario answered with real science",
    "versus": "a VERSUS head-to-head comparison of two things with real numbers",
}


def pick_topic(niche: dict, history: dict, settings: dict, mode: str = "short",
               forced_topic: str | None = None, fmt: str = "standard") -> dict:
    tcfg = settings.get("topics", {})
    allowed, last_cat, used = category_plan(niche, history, tcfg.get("category_window", 10))
    category = allowed[0] if allowed else next_category(niche, history)
    if forced_topic:
        dup = find_duplicate(forced_topic, history, settings)
        if dup:
            log.warning("Forced topic looks similar to a past video (%s) - using it anyway", dup)
        return {"topic": forced_topic, "angle": "", "category": category or niche["niche"], "subject": None}

    weeks = tcfg.get("history_weeks_same_subject", 8)
    recent = [v.get("topic", "") for v in history.get("videos", [])][-settings.get("similarity", {}).get("avoid_recent", 80):]
    length_hint = ("a 60-90 second YouTube Short" if mode == "short"
                   else "a 5-8 minute YouTube video with 5-7 sections (needs enough depth)")
    if fmt in FORMAT_TOPIC_HINT:
        length_hint += f", written as {FORMAT_TOPIC_HINT[fmt]} - topics must suit that format"
    pool: list[dict] = []
    force_trend = os.getenv("TREND_FORCE") == "1"        # dashboard "viral news topic"
    if force_trend or trend_quota_left(history, settings, mode) > 0:
        from .trends import trend_candidates
        try:
            pool += trend_candidates(niche, settings.get("trends", {}), allowed)
        except Exception as e:                       # trends are a bonus, never a failure
            log.warning("trend sourcing failed: %s", e)
    from .history import load_index
    everything = {"videos": history.get("videos", []) + load_index()}   # cooldown across all niches + modes
    rejected: list[str] = []
    for round_ in range(3):
        if round_ or len(pool) < tcfg.get("candidates", 12):
            try:
                pool += _generate(niche, allowed, recent + rejected, tcfg.get("candidates", 12), length_hint)
            except llm.LLMError as e:
                if not pool:
                    raise
                log.warning("topic brainstorm failed: %s", e)
        fresh = []
        seen_texts: list[str] = []
        for c in pool:
            if c.get("_checked"):
                if not c.get("_bad"):
                    fresh.append(c)
                continue
            c["_checked"] = True
            why = None
            dup = find_duplicate(c["topic"], history, settings, extra_texts=rejected + seen_texts)
            if dup:
                why = f"similar to {dup['match']!r}"
            elif subject_cooldown(c.get("subject") or "", c["topic"], everything, weeks):
                why = f"same subject '{c.get('subject')}' within {weeks} weeks"
            elif allowed and c.get("category") not in allowed:
                if c.get("category") == last_cat and len(allowed) > 0:
                    why = f"same category as last video ({last_cat})"
                else:
                    c["category"] = category
            if why:
                c["_bad"] = True
                rejected.append(c["topic"])
                log.info("Rejected topic %r: %s", c["topic"], why)
                continue
            seen_texts.append(c["topic"])
            fresh.append(c)
        if fresh:
            break
    if not fresh:
        raise llm.LLMError("Could not find a unique topic after several rounds")
    score_candidates(fresh, niche)
    bonus = settings.get("trends", {}).get("timeliness_bonus", 1.5) + (5.0 if force_trend else 0.0)
    rarest = min(used.values()) if used else 0
    for c in fresh:
        c["final"] = c["score"] + (bonus if c.get("trend") else 0) + (0.4 if used.get(c.get("category"), 0) == rarest else 0)
    fresh.sort(key=lambda c: c["final"], reverse=True)
    for c in fresh[:6]:
        log.info("  candidate %.2f%s [%s] %s", c["final"], " (trend)" if c.get("trend") else "", c.get("category"), c["topic"])
    best = fresh[0]
    log.info("Picked topic (score %.2f, category %s): %s", best["score"], best.get("category"), best["topic"])
    return {k: best.get(k) for k in ("topic", "angle", "category", "subject", "score", "rubric", "trend", "context", "sources")} | \
        {"category": best.get("category") or category or niche["niche"]}


def advance_category(history: dict, niche: dict) -> None:
    if niche.get("categories"):
        history["category_index"] = (int(history.get("category_index", 0)) + 1) % len(niche["categories"])


# --------------------------------------------------------------------------- scene validation
HOOK_RULES = """Title & hook craft (punchy but NEVER a lie - everything promised must be delivered in the video):
- Title: max 70 characters, curiosity gap + concrete detail. Proven patterns: a number ("3 Hearts, Blue Blood:
  Meet the Octopus"), a contradiction ("This Animal Survived Space Without a Suit"), a challenge ("You Won't Believe
  What Lives in Your Eyelashes" - only if it truly is surprising and true), "Why ..."/"How ..." questions. No ALL
  CAPS titles, no fake urgency, no "gone wrong"/"shocking" bait, no claims the video doesn't prove.
- hook_text: 3-6 words on screen, a bold claim or question that is literally true ("IT SURVIVED OPEN SPACE").
- Scene 1 (spoken hook) must create the curiosity gap within 3 seconds; answer it by the end."""


def _grounding(topic: dict) -> str:
    if not topic.get("context"):
        return ""
    return ("\nSOURCE FACTS (this topic is trending; base every specific claim - names, numbers, dates - ONLY on these "
            "sources, keep wording neutral and factual, say 'reportedly' / 'according to' for news details, and never "
            "speculate about people):\n" + topic["context"][:2500] + "\n")


def _clean_scene(s) -> dict | None:
    if isinstance(s, str):
        s = {"text": s}
    if not isinstance(s, dict):
        return None
    text = (s.get("text") or s.get("narration") or "").strip()
    if not text:
        return None
    kws = s.get("keywords") or []
    if isinstance(kws, str):
        kws = [k.strip() for k in kws.split(",")]
    out = {
        "text": re.sub(r"\s+", " ", text),
        "image_prompt": (s.get("image_prompt") or s.get("visual") or text).strip(),
        "keywords": [str(k).strip() for k in kws if str(k).strip()][:4],
    }
    for k in F.BEAT_KEYS:                     # format beats (quiz/myth/rank) + character speaker survive cleaning
        if s.get(k) not in (None, "", []):
            out[k] = s[k]
    if out.get("speaker"):
        sp = str(out["speaker"]).lower().strip()
        out["speaker"] = sp if sp in F.ROLES_SPEAKING else "narrator"
    return out


def _validate_scenes(scenes, lo_scenes, hi_scenes, lo_words, hi_words):
    if not isinstance(scenes, list) or not scenes:
        return "missing 'scenes' list"
    cleaned = [c for c in (_clean_scene(s) for s in scenes) if c]
    if not (lo_scenes <= len(cleaned) <= hi_scenes):
        return f"need {lo_scenes}-{hi_scenes} scenes, got {len(cleaned)}"
    total = sum(words(c["text"]) for c in cleaned)
    if total < lo_words:
        return f"total narration is only {total} words; it MUST be {lo_words}-{hi_words} words. Add more facts and detail."
    if total > hi_words:
        return f"total narration is {total} words; it MUST be {lo_words}-{hi_words} words. Shorten it."
    return None


# --------------------------------------------------------------------------- short script
SPEAKER_RULE = (f"- Optional \"speaker\" per scene: who says the line, one of {F.ROLES_SPEAKING[1:]} (default narrator). Use a "
                "character voice for at most 1 in 4 scenes, only where a character naturally speaks (the scientist explains, the "
                "pirate exclaims); the narrator keeps the rest.")


def length_words(seconds: float) -> tuple[int, int]:
    """Words for a target narration length (Edge-TTS at +8% speaks ~2.6 words/s)."""
    w = int(seconds * 2.6)
    return max(40, int(w * 0.9)), max(60, int(w * 1.08))


def write_short(topic: dict, niche: dict, settings: dict, fmt: str = "standard", seconds: float | None = None) -> dict:
    cfg = settings["short"]
    lo_s, hi_s = cfg.get("scenes", [12, 18])
    lo_w, hi_w = cfg.get("min_words", 165), cfg.get("max_words", 265)     # ~62-102 s of narration (60-110 s Short)
    if seconds:                                   # manual trigger "length"
        lo_w, hi_w = length_words(seconds)
        lo_s, hi_s = max(4, int(seconds / 6.5)), max(6, int(seconds / 3.6))
    if fmt == "quiz":
        hi_s += 4
    target = f"{lo_w + (lo_w // 12)}-{hi_w - (hi_w // 14)}"
    secs_txt = f"about {int(seconds)} seconds" if seconds else "about 65-100 seconds"
    prompt = f"""Write a YouTube Short script.
Topic: {topic['topic']}
Angle: {topic.get('angle') or 'the most surprising angle'}
Category: {topic['category']}   Niche: {niche['niche']}   Language: {niche.get('language', 'English')}
{_grounding(topic)}
{HOOK_RULES}

Rules:
- Total spoken narration: {target} words ({secs_txt}). This length is mandatory.
- {lo_s + 1}-{hi_s - 1} scenes. Each scene is ONE short sentence or two (8-20 words) shown over one image.
- Scene 1 is the HOOK, max 14 words, spoken in the first 3 seconds; shocking or curiosity-driven (e.g. "Your body glows in the dark, and you can't see it.").
- Middle scenes: specific, accurate facts with real numbers, names and places; build curiosity; short punchy sentences; no filler like "in this video".
- The LAST scene is the call to action: ask the viewer a question about the topic and end with "Tell me in the comments!".
- For uncertain claims say "scientists think" etc. Never invent fake statistics.
- image_prompt: a vivid, concrete visual description for an AI image generator (subject, setting, camera angle, lighting). One clear subject. No text, letters or logos in the image. Keep a consistent cinematic style.
- keywords: 1-3 exact words from that scene's text to highlight in yellow (numbers, names, the most surprising word).
{SPEAKER_RULE}
{F.rules(fmt, "short")}
Return JSON exactly in this shape (scenes may carry the extra format fields described above):
{{
  "title": "punchy curiosity-gap title following the craft rules, max 70 characters, no hashtags",
  "alt_title": "a DIFFERENT title for an A/B test (another proven pattern, same honesty rules, max 70 chars)",
  "hook_text": "3-6 word on-screen hook title that creates instant curiosity, e.g. 'OCTOPUSES HAVE 3 HEARTS' or 'THIS SPOON WEIGHS A MOUNTAIN'",
  "scenes": [{{"text": "...", "image_prompt": "...", "keywords": ["..."]}}],
  "description": "2-3 sentence YouTube description summarising the facts",
  "hashtags": ["#Shorts", "#facts", "..."],
  "tags": ["8-15 search keywords"]
}}"""

    def _v(d):
        err = _validate_scenes(d.get("scenes"), lo_s, hi_s, lo_w, hi_w) or F.validate_short(fmt, d.get("scenes") or [])
        if err:
            return err
        last = _clean_scene(d["scenes"][-1])["text"].lower()
        if "comment" not in last:
            return "the last scene must ask a question and end with 'Tell me in the comments!'"
        if not d.get("title"):
            return "missing title"
        return None

    data = llm.complete_json(prompt, SYSTEM, _v, temperature=0.85, attempts=5)
    return _finalize(data, topic, "short", fmt)


# --------------------------------------------------------------------------- long-form script
def write_long(topic: dict, niche: dict, settings: dict, max_sections: int | None = None, fmt: str = "standard",
               seconds: float | None = None) -> dict:
    cfg = settings["long"]
    lo_sec, hi_sec = cfg.get("sections", [5, 6])
    lo_w, hi_w = cfg.get("words_per_section", [150, 175])
    if seconds and not max_sections:              # manual trigger "length": ~1 section per 70 s
        n = max(2, min(14, round((seconds - 50) / 70)))
        lo_sec = hi_sec = n
    if max_sections:
        lo_sec = hi_sec = max_sections
    outline_prompt = f"""Plan a {'5-8 minute' if not max_sections else 'short test'} faceless YouTube video (16:9).
Topic: {topic['topic']}
Angle: {topic.get('angle') or 'the most surprising angle'}
Niche: {niche['niche']}   Language: {niche.get('language', 'English')}
{_grounding(topic)}
{HOOK_RULES}
{F.rules(fmt, "long")}
Return JSON:
{{
  "title": "punchy curiosity-gap title following the craft rules, max 70 chars",
  "alt_title": "a DIFFERENT title for an A/B test (another pattern, same honesty rules, max 70 chars)",
  "hook_text": "2-5 word on-screen hook title",
  "intro": [{{"text": "...", "image_prompt": "...", "keywords": ["..."]}}],
  "sections": [{{"heading": "short chapter title (2-5 words)", "points": ["key fact to cover", "..."]}}],
  "outro": [{{"text": "...", "image_prompt": "...", "keywords": ["..."]}}],
  "description": "3-4 sentence YouTube description",
  "hashtags": ["#facts", "..."],
  "tags": ["10-15 search keywords"]
}}
Rules: intro = 3-5 scenes, 45-80 words total, starting with a shocking hook line. Exactly {lo_sec}{'' if lo_sec == hi_sec else f'-{hi_sec}'} sections, each with 3-5 concrete points (real facts, numbers, names).
outro = 2-3 scenes that recap and end with a question plus "Tell me in the comments!".
image_prompt: vivid concrete visual for an AI image generator, wide cinematic 16:9 shot, no text in image."""

    def _v_outline(d):
        secs = d.get("sections")
        if not isinstance(secs, list) or not (lo_sec <= len(secs) <= hi_sec):
            return f"need {lo_sec}-{hi_sec} sections"
        if not d.get("intro") or not d.get("outro"):
            return "intro and outro scene lists are required"
        return None

    outline = llm.complete_json(outline_prompt, SYSTEM, _v_outline, temperature=0.85)
    sections = []
    for i, sec in enumerate(outline["sections"]):
        heading = (sec.get("heading") or f"Part {i + 1}").strip()
        points = sec.get("points") or []
        beat_rule = ""
        if fmt == "top_list":
            beat_rule = (f'\nThe FIRST scene must have "beat": "rank", "rank": {len(outline["sections"]) - i}, "of": {len(outline["sections"])}, '
                         f'"title": "<= 5 word item name", narration starting "Number {len(outline["sections"]) - i}: ...".')
        elif fmt == "myth_fact":
            beat_rule = ('\nThe FIRST scene must have "beat": "myth" or "fact", "claim": "<= 10 words", "truth": "<= 8 words"; '
                         'its narration asks "Myth or fact: <claim>?" and then says the verdict word alone ("Myth!" / "Fact!").')
        sp = f"""Write narration for section {i + 1} of a YouTube video titled "{outline.get('title')}".
Section heading: {heading}
Cover these points: {points}{beat_rule}
{SPEAKER_RULE}
Rules: {lo_w}-{hi_w} words total, split into 6-12 scenes (1-2 sentences each). Conversational, accurate, specific.
Do NOT greet or say "welcome back". Flow naturally from the previous section.
image_prompt: vivid concrete visual for an AI image generator, wide cinematic 16:9 shot, no text.
keywords: 1-3 exact words from each scene to highlight.
Return JSON: {{"scenes": [{{"text": "...", "image_prompt": "...", "keywords": ["..."]}}]}}"""
        sec_data = llm.complete_json(sp, SYSTEM, lambda d: _validate_scenes(d.get("scenes"), 4, 14, int(lo_w * 0.85), int(hi_w * 1.25)),
                                     temperature=0.8)
        sections.append({"heading": heading, "scenes": [c for c in (_clean_scene(s) for s in sec_data["scenes"]) if c]})

    data = {
        "title": outline.get("title"),
        "alt_title": outline.get("alt_title"),
        "hook_text": outline.get("hook_text"),
        "intro": [c for c in (_clean_scene(s) for s in outline.get("intro", [])) if c],
        "sections": sections,
        "outro": [c for c in (_clean_scene(s) for s in outline.get("outro", [])) if c],
        "description": outline.get("description", ""),
        "hashtags": outline.get("hashtags", []),
        "tags": outline.get("tags", []),
    }
    if not any("comment" in s["text"].lower() for s in data["outro"]):
        data["outro"].append({"text": "Which fact surprised you the most? Tell me in the comments!",
                              "image_prompt": "cinematic wide shot of a glowing question mark in a vast starry sky",
                              "keywords": ["comments"]})
    # flatten to scenes with section markers
    scenes = []
    for s in data["intro"]:
        scenes.append({**s, "section": "Intro"})
    for sec in sections:
        for j, s in enumerate(sec["scenes"]):
            scenes.append({**s, "section": sec["heading"], "section_start": j == 0})
    for s in data["outro"]:
        scenes.append({**s, "section": "Outro"})
    data["scenes"] = scenes
    return _finalize(data, topic, "long", fmt)


def _finalize(data: dict, topic: dict, mode: str, fmt: str = "standard") -> dict:
    scenes = data.get("scenes")
    if mode == "short":
        scenes = [c for c in (_clean_scene(s) for s in scenes) if c]
    title = re.sub(r"\s+", " ", str(data.get("title") or topic["topic"])).strip().strip('"')
    hook = re.sub(r"\s+", " ", str(data.get("hook_text") or title)).strip().strip('"')
    if words(hook) > 6:
        hook = " ".join(hook.split()[:6])
    tags = data.get("hashtags") or []
    if isinstance(tags, str):
        tags = tags.split()
    hashtags = []
    for h in tags:
        h = "#" + re.sub(r"[^A-Za-z0-9]", "", str(h))
        if len(h) > 1 and h.lower() not in [x.lower() for x in hashtags]:
            hashtags.append(h)
    if mode == "short" and "#shorts" not in [h.lower() for h in hashtags]:
        hashtags.insert(0, "#Shorts")
    kw = data.get("tags") or []
    if isinstance(kw, str):
        kw = [k.strip() for k in kw.split(",")]
    return {
        "mode": mode,
        "format": fmt,
        "topic": topic["topic"],
        "category": topic.get("category"),
        "subject": topic.get("subject"),
        "score": topic.get("score"),
        "trend": topic.get("trend"),
        "sources": topic.get("sources") or [],
        "title": title[:95],
        "alt_titles": [re.sub(r"\s+", " ", str(data["alt_title"])).strip().strip('"')[:95]]
        if data.get("alt_title") and str(data["alt_title"]).strip().lower() != title.lower() else [],
        "hook_text": hook,
        "scenes": scenes,
        "sections": data.get("sections"),
        "description": str(data.get("description") or ""),
        "hashtags": hashtags[:10],
        "tags": [str(k) for k in kw][:20],
        "word_count": sum(words(s["text"]) for s in scenes),
    }
