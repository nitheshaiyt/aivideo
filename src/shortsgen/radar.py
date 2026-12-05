"""Fix-7: Trending topic radar - a cheap daily job (no rendering).

Collects rising topics that fit the channel niche from free sources (Google Trends RSS, Wikipedia pageviews,
Google News RSS, Reddit - see trends.py) plus YouTube's most-popular chart (Data API videos.list, 1 quota unit per
region/category; never search.list which costs 100). An LLM keeps only safe, niche-fitting items and gives each a
short "why trending". Result: data/trends/YYYY-MM-DD.json (+ index.json for the dashboard). The Telegram message
carries one-tap buttons "Make Short" / "Make Long" per topic; the Netlify /api/telegram webhook dispatches manual.yml
with that topic, which the pipeline locks (fix-7 user-topic lock).
"""
from __future__ import annotations

import html
import json
import logging
import re
from datetime import timedelta

from .config import DATA_DIR, load_json, load_niche, load_settings, now_ist, save_json

log = logging.getLogger("shortsgen.radar")
TRENDS_DIR = DATA_DIR / "trends"
KEEP_DAYS = 14


def youtube_popular(regions=("IN", "US"), categories=("27", "28"), n: int = 25) -> list[dict]:
    """YouTube mostPopular chart (videos.list chart=mostPopular: 1 unit each). Education (27) + Science & Tech (28).
    Skipped silently when YouTube credentials are missing."""
    from .uploaders import youtube_enabled, yt_client
    if not youtube_enabled():
        return []
    out = []
    try:
        yt = yt_client()
    except Exception as e:
        log.info("YouTube mostPopular unavailable: %s", e)
        return []
    for reg in regions:
        for cat in categories:
            try:
                r = yt.videos().list(part="snippet,statistics", chart="mostPopular", regionCode=reg,
                                     videoCategoryId=cat, maxResults=n).execute()
            except Exception as e:
                log.info("YouTube mostPopular %s/%s failed: %s", reg, cat, str(e)[:160])
                continue
            for it in r.get("items", []):
                sn = it.get("snippet", {})
                out.append(dict(title=sn.get("title", ""), source=f"YouTube trending {reg}",
                                traffic=str((it.get("statistics") or {}).get("viewCount", "")),
                                url=f"https://youtu.be/{it.get('id')}", snippet=", ".join(sn.get("tags", [])[:6])))
    return out


def _dedupe(items: list[dict]) -> list[dict]:
    from .trends import UNSAFE
    seen, out = set(), []
    for it in items:
        k = re.sub(r"\W+", " ", str(it.get("title", "")).lower()).strip()
        if not k or k in seen or UNSAFE.search(it["title"] + " " + it.get("snippet", "")):
            continue
        seen.add(k)
        out.append(it)
    return out


def pick_topics(niche: dict, items: list[dict], max_out: int = 6) -> list[dict]:
    """LLM filter: safe, niche-fitting topics with a 'why trending' line. Falls back to keyword matching on failure."""
    from . import llm
    from .trends import POLICY, UNSAFE
    listing = "\n".join(f"{i}. {it['title'][:110]} [{it['source']}]" + (f" (traffic {it['traffic']})" if it.get("traffic") else "")
                        + (f" - {it['snippet'][:100]}" if it.get("snippet") else "") for i, it in enumerate(items[:100]))
    prompt = f"""Channel niche: {niche['niche']} - {niche.get('description') or ''}
Categories: {', '.join(niche.get('categories') or []) or niche['niche']}

Today's trending items:
{listing}

{POLICY}

Pick up to {max_out} DIFFERENT items that pass all safety rules and fit this niche for an evergreen fact video.
For each give: a short topic (2-8 words, the subject itself - not a clickbait rewrite), why it is trending (one short
sentence), and a suggested angle. Return JSON:
{{"picks": [{{"i": 0, "topic": "...", "why": "...", "angle": "..."}}]}}"""
    try:
        d = llm.complete_json(prompt, "You are a careful, policy-aware YouTube editor. Reply with strict JSON only.",
                              lambda d: None if isinstance(d.get("picks"), list) else "missing 'picks'",
                              temperature=0.3, attempts=2)
        picks = d["picks"]
    except Exception as e:
        log.warning("radar LLM filter failed (%s) - using source order", e)
        picks = [{"i": i, "topic": it["title"][:80], "why": f"trending on {it['source']}", "angle": ""}
                 for i, it in enumerate(items[:max_out])]
    out = []
    for p in picks[:max_out]:
        try:
            it = items[int(p["i"])]
        except (KeyError, ValueError, IndexError, TypeError):
            continue
        topic = re.sub(r"\s+", " ", str(p.get("topic") or it["title"])).strip()[:120]
        if not topic or UNSAFE.search(topic):
            continue
        out.append({"id": len(out) + 1, "topic": topic, "why": html.unescape(str(p.get("why") or ""))[:220],
                    "angle": html.unescape(str(p.get("angle") or ""))[:220], "source": it.get("source"),
                    "source_title": it.get("title"), "traffic": it.get("traffic") or "", "url": it.get("url") or ""})
    return out


def run(send: bool = True, max_out: int = 6) -> dict:
    from .trends import fetch_trends
    settings = load_settings()
    niche = load_niche()
    tcfg = settings.get("trends", {}) or {}
    items = []
    try:
        items += fetch_trends({**tcfg, "sources": tcfg.get("radar_sources", ["google_trends", "wikipedia", "google_news"])})
    except Exception as e:
        log.warning("trend sources failed: %s", e)
    try:
        items += youtube_popular()
    except Exception as e:
        log.warning("YouTube popular failed: %s", e)
    items = _dedupe(items)
    topics = pick_topics(niche, items, max_out) if items else []
    day = now_ist().date().isoformat()
    data = {"date": day, "at": now_ist().isoformat(timespec="minutes"), "niche": niche["niche"],
            "sources_checked": len(items), "topics": topics}
    TRENDS_DIR.mkdir(parents=True, exist_ok=True)
    save_json(TRENDS_DIR / f"{day}.json", data)
    _update_index()
    if send:
        send_telegram(data)
    return data


def _update_index() -> None:
    days = sorted(p.stem for p in TRENDS_DIR.glob("????-??-??.json"))
    for old in days[:-KEEP_DAYS]:
        try:
            (TRENDS_DIR / f"{old}.json").unlink()
        except OSError:
            pass
    days = days[-KEEP_DAYS:]
    save_json(TRENDS_DIR / "index.json", {"days": list(reversed(days)), "updated": now_ist().isoformat(timespec="minutes")})


def telegram_text(data: dict) -> str:
    from . import notify
    ts = data.get("topics") or []
    if not ts:
        return f"\U0001F4E1 <b>Trending radar</b> - {data['date']}: no safe niche-fitting trends today."
    lines = [f"\U0001F4E1 <b>Trending radar</b> - {data['date']} ({notify.esc(data.get('niche'))})"]
    for t in ts:
        why = f" - {notify.esc(t['why'])}" if t.get("why") else ""
        lines.append(f"{t['id']}. <b>{notify.esc(t['topic'])}</b>{why} <i>[{notify.esc(t.get('source'))}]</i>")
    lines.append("\nTap a button to make a video about that topic (the topic is locked).")
    return "\n".join(lines)


def telegram_buttons(data: dict) -> dict:
    rows = []
    day = data["date"].replace("-", "")
    for t in data.get("topics") or []:
        label = t["topic"][:22]
        rows.append([{"text": f"\u25B6 Short: {label}", "callback_data": f"ts:{day}:{t['id']}"},
                     {"text": f"\U0001F3AC Long: {label}", "callback_data": f"tl:{day}:{t['id']}"}])
    return {"inline_keyboard": rows}


def send_telegram(data: dict) -> None:
    from . import notify
    payload = {"text": telegram_text(data)[:4000], "parse_mode": "HTML", "disable_web_page_preview": "true"}
    kb = telegram_buttons(data)
    if kb["inline_keyboard"]:
        payload["reply_markup"] = json.dumps(kb)
    notify._api("sendMessage", payload)
