"""Titles, descriptions, hashtags, tags and long-form chapters."""
from __future__ import annotations

import re


def fmt_ts(seconds: float) -> str:
    s = int(seconds)
    h, m, sec = s // 3600, (s % 3600) // 60, s % 60
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def build_chapters(scenes: list[dict], duration: float | None = None) -> list[tuple[float, str]]:
    """Chapter list from the ACTUAL section timings of the rendered scenes (fix-7: real timeline starts).
    YouTube rules: first chapter at 0:00, >= 3 chapters, every chapter (incl. the last one up to the end) >= 10 s."""
    chapters, last = [], None
    for sc in scenes:
        sec = str(sc.get("section") or "Intro").strip()
        if sec != last:
            chapters.append((float(sc.get("start") or 0.0), sec))
            last = sec
    if chapters:
        chapters[0] = (0.0, chapters[0][1])
    if duration is None and scenes:
        duration = max(float(sc.get("end") or 0.0) for sc in scenes)
    cleaned: list[tuple[float, str]] = []
    for t, name in chapters:
        if cleaned and t - cleaned[-1][0] < 10:
            continue
        cleaned.append((t, name))
    while cleaned and duration and duration - cleaned[-1][0] < 10:     # last chapter too short -> merge into previous
        cleaned.pop()
    # timestamps must be strictly increasing whole seconds (YouTube parses m:ss)
    out, seen = [], set()
    for t, name in cleaned:
        k = int(t)
        if k in seen:
            continue
        seen.add(k)
        out.append((float(k), name))
    return out if len(out) >= 3 else []


CHANNEL = "NidhiVerse Simplified"
FORMAT_TAGS = {"quiz": ["quiz", "trivia", "can you guess"], "myth_fact": ["myth vs fact", "myths busted", "true or false"],
               "top_list": ["top 5", "countdown", "ranking"], "what_if": ["what if", "hypothetical"],
               "versus": ["versus", "comparison"]}


def _tagify(s: str) -> str:
    return "#" + re.sub(r"[^A-Za-z0-9]", "", str(s).title())


def smart_tags(script: dict, niche: dict | None = None) -> tuple[list[str], list[str]]:
    """SEO: LLM hashtags/tags + subject, category, niche, format and trend terms; deduped, ordered by specificity.
    YouTube shows the first 3 hashtags above the title and ignores ALL of them if there are more than 60."""
    niche = niche or {}
    subj = script.get("subject") or ""
    fmt = script.get("format") or "standard"
    trend = (script.get("trend") or {}).get("title") if isinstance(script.get("trend"), dict) else script.get("trend")
    tags = [str(t) for t in (script.get("tags") or [])]
    tags += [x for x in (subj, script.get("category"), niche.get("niche"), trend) if x and isinstance(x, str)]
    tags += FORMAT_TAGS.get(fmt, [])
    from .history import STOPWORDS
    raw = re.findall(r"[a-z][a-z'-]{3,}", (script.get("title", "") + " " + script.get("topic", "")).lower())
    weak = {"really", "actually", "these", "those", "things", "stop", "start", "guess", "never", "ever", "every",
            "would", "could", "should", "might", "makes", "made", "really", "truth", "twist", "myths", "facts",
            "about", "secret", "secrets", "surprising", "shocking", "amazing", "strange", "weird", "crazy", "insane"}
    tags += [w for w in dict.fromkeys(raw) if w not in STOPWORDS and w not in weak and len(w) >= 5][:6]
    tags += ["facts", "did you know", "science", "explained", CHANNEL]
    seen, clean = set(), []
    for t in tags:
        t = re.sub(r"[<>#]", "", t).strip()
        if t and t.lower() not in seen and len(t) <= 60:
            seen.add(t.lower())
            clean.append(t)
    hs = []
    first = ["#Shorts"] if script.get("mode") in ("short", "clip") else []
    for h in first + ([_tagify(subj)] if subj else []) + list(script.get("hashtags") or []) + \
            ([_tagify(trend)] if trend else []) + [_tagify(x) for x in FORMAT_TAGS.get(fmt, [])[:1]] + ["#Facts", "#DidYouKnow"]:
        h = "#" + re.sub(r"[^A-Za-z0-9]", "", str(h))
        if len(h) > 2 and h.lower() not in [x.lower() for x in hs]:
            hs.append(h)
    return clean, hs[:8]


def first_comment(script: dict, mode: str) -> str:
    """The question the channel posts as the first comment (pin it in Studio - the API cannot pin)."""
    q = script.get("comment_question")
    if not q:
        last = (script.get("scenes") or [{}])[-1].get("text", "")
        m = re.findall(r"[^.!?]*\?", last)
        q = m[0].strip() if m else "Which fact surprised you the most?"
    extra = {"quiz": " Drop your score: 0, 1, 2 or 3?", "myth_fact": " Which myth did you believe?",
             "top_list": " What should have been number 1?"}.get(script.get("format"), "")
    if script.get("language") == "ml":           # t183u: Malayalam first comment = the Malayalam CTA (+ the question)
        from .language import ML_CTA, ml_ratio
        q2 = ""
        for sc in reversed((script.get("scenes") or [])[-3:]):
            m = [x.strip() for x in re.findall(r"[^.!?]*\?", sc.get("text", "")) if ml_ratio(x) > 0.5]
            if m:
                q2 = m[-1]
                break
        return (f"\U0001F447 {q2}\n\n" if q2 else "") + f"\U0001F514 {ML_CTA}"
    # no posting-frequency promise (the schedule can change from the dashboard)
    tail = "\n\n\U0001F514 Subscribe for more mind-blowing facts!" if mode in ("short", "clip") else \
        "\n\n\U0001F514 Subscribe for more deep dives like this!"
    return f"\U0001F447 {q}{extra}{tail}"


DEFAULT_FOOTER = ["Subscribe us on Youtube :- https://www.youtube.com/@NidhiVerseSimplified",
                  "Follow us on Facebook :- https://www.facebook.com/NidhiVerseSimplified/"]


def description_footer(settings: dict | None = None) -> list[str]:
    """settings.json "description_footer": lines added near the end of every YouTube/Facebook description
    (before the hashtags). [] switches it off."""
    if settings is None:
        from .config import load_settings
        settings = load_settings()
    v = settings.get("description_footer", DEFAULT_FOOTER)
    return [str(x) for x in (v if isinstance(v, list) else [v]) if str(x).strip()]


def build_metadata(script: dict, scenes: list[dict], mode: str, channel: str = CHANNEL, niche: dict | None = None,
                   links: list[str] | None = None, extra: list[str] | None = None,
                   settings: dict | None = None) -> dict:
    """extra: sections (sources, image credits) placed after the text, before the footer links and hashtags."""
    title = script["title"].strip()
    tag_list, hashtags = smart_tags({**script, "mode": mode}, niche)
    script = {**script, "tags": tag_list}
    if mode in ("short", "clip") and len(title) + 8 <= 100 and "#shorts" not in title.lower():
        title_yt = f"{title} #Shorts"
    else:
        title_yt = title[:100]
    cta = scenes[-1]["text"] if scenes else ""
    parts = [script.get("description", "").strip()]
    chapters = []
    if mode == "long":
        chapters = build_chapters(scenes)
        if chapters:
            parts.append("Chapters:\n" + "\n".join(f"{fmt_ts(t)} {name}" for t, name in chapters))
    for ln in links or []:                       # series parts / full video / teaser links
        parts.append(ln)
    if cta:
        parts.append(cta)
    ml = script.get("language") == "ml"
    if ml:                                       # t183u: Malayalam videos - only the Malayalam CTA, no "Subscribe"
        from .language import ML_CTA
        cta = ML_CTA
        parts[-1:] = [p for p in parts[-1:] if p != scenes[-1]["text"]] if scenes and parts else parts[-1:]
        if cta not in parts:
            parts.append(cta)
    else:
        parts.append(f"Subscribe to {channel} for daily mind-blowing facts!")
    parts += [x for x in (extra or []) if x]
    footer = "\n".join(x for x in description_footer(settings) if x.strip() != cta.strip())
    tail = "\n\n".join(x for x in (footer, " ".join(hashtags)) if x)
    body = "\n\n".join(p for p in parts if p)
    description = (body[:4900 - len(tail) - 2] + "\n\n" + tail) if tail else body[:4900]   # footer is never cut off

    tags, total = [], 0
    for t in (script.get("tags") or []) + [h.lstrip("#") for h in hashtags]:
        t = t.replace("<", "").replace(">", "").strip()
        if not t or t.lower() in [x.lower() for x in tags]:
            continue
        if total + len(t) + 2 > 480:
            break
        tags.append(t)
        total += len(t) + 2
    caption = "\n\n".join(x for x in (title, script.get("description", "").strip(), cta, footer, " ".join(hashtags)) if x)
    return {
        "title": title_yt,
        "plain_title": title,
        "description": description,
        "tags": tags,
        "hashtags": hashtags,
        "social_caption": caption[:2150],
        "chapters": [{"start": round(t, 2), "title": n} for t, n in chapters],
    }
