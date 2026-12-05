"""Fix-7: best time to post.

Weekly (not every run) analysis that shifts scheduled upload TIMES toward when the channel's viewers are active.
The NUMBER of daily uploads is never changed here (that stays the dashboard preset).

Data:
- YouTube Analytics API (yt-analytics.readonly): channel views / watch time / subscribers per DAY for the last 28 days
  -> weekday activity. NOTE: the Analytics API has no hour-of-day dimension ("When your viewers are on YouTube" is a
  Studio-only report), so hour-of-day is learned from the channel's own videos: views of each video relative to the
  median of its mode, grouped by the IST hour it went public (the existing data/analytics/best_times.json logic).
- If the token lacks the analytics scope / credentials are missing: falls back to the publish-hour learning only and
  logs that the owner should re-run get_youtube_token.py.

Result: data/analytics/posting_times.json. The scheduler (schedule.pick_time / long slot) reads it when the dashboard
toggle "Best time to post" is ON (data/control/control.json "best_time": {"enabled": true}). Times always stay inside
the slot's own window, and only windows reachable by the existing crons (no new cron runs = no extra Actions minutes).
"""
from __future__ import annotations

import logging
import statistics
from datetime import date, datetime, time, timedelta

from .config import DATA_DIR, IST, load_json, now_ist, save_json

log = logging.getLogger("shortsgen.besttime")
OUT = DATA_DIR / "analytics" / "posting_times.json"
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def enabled() -> bool:
    try:
        from .control import load
        return ((load().get("best_time") or {}).get("enabled", True)) is not False
    except Exception:
        return True


def analytics_daily(days: int = 28) -> tuple[list[dict], str | None]:
    """[(date, views, minutes_watched, subs_gained, subs_lost)] from YouTube Analytics, or ([], reason)."""
    from .uploaders import youtube_enabled, yt_client
    if not youtube_enabled():
        return [], "YouTube credentials missing (YOUTUBE_CLIENT_ID / SECRET / REFRESH_TOKEN)"
    end = now_ist().date() - timedelta(days=2)          # analytics lags ~2 days
    start = end - timedelta(days=days - 1)
    try:
        ya = yt_client("youtubeAnalytics", "v2")
        r = ya.reports().query(ids="channel==MINE", startDate=start.isoformat(), endDate=end.isoformat(),
                               metrics="views,estimatedMinutesWatched,subscribersGained,subscribersLost",
                               dimensions="day", sort="day").execute()
    except Exception as e:
        msg = str(e)
        hint = ""
        if "insufficient" in msg.lower() or "scope" in msg.lower() or "403" in msg:
            hint = " - the token may lack yt-analytics.readonly: re-run get_youtube_token.py and update the secret"
        return [], f"YouTube Analytics unavailable: {msg[:160]}{hint}"
    rows = []
    for row in r.get("rows") or []:
        rows.append({"day": row[0], "views": row[1], "minutes": row[2], "subs_gained": row[3], "subs_lost": row[4]})
    return rows, None


def weekday_scores(rows: list[dict]) -> dict[str, float]:
    by: dict[int, list[float]] = {}
    for r in rows:
        d = date.fromisoformat(r["day"])
        by.setdefault(d.weekday(), []).append(float(r.get("views") or 0))
    if not by:
        return {}
    means = {k: statistics.mean(v) for k, v in by.items()}
    avg = statistics.mean(means.values()) or 1.0
    return {str(k): round(v / avg, 3) for k, v in sorted(means.items())}


def update(force: bool = False, weekly_days: int = 7) -> dict:
    """Recompute posting_times.json at most once a week (unless force)."""
    prev = load_json(OUT, {}) or {}
    if not force and prev.get("updated"):
        try:
            if now_ist() - datetime.fromisoformat(prev["updated"]) < timedelta(days=weekly_days):
                return prev
        except ValueError:
            pass
    from .history import load_index
    from .ops import learn_best_times
    from .uploaders import video_status, youtube_enabled
    idx = load_index()
    ids = [v["youtube_id"] for v in idx if v.get("youtube_id")]
    st = {}
    if ids and youtube_enabled():
        try:
            st = video_status(ids)
        except Exception as e:
            log.warning("video stats unavailable: %s", e)
    hours = learn_best_times(idx, st) if st else {}
    rows, why = analytics_daily()
    if why:
        log.warning("best-time: %s", why)
    out = {"updated": now_ist().isoformat(timespec="minutes"),
           "analytics_ok": bool(rows), "analytics_note": why,
           "hour_scores": {m: hours.get(m) for m in ("short", "long") if hours.get(m)},
           "weekday_scores": weekday_scores(rows),
           "analytics_days": len(rows)}
    save_json(OUT, out)
    return out


def data() -> dict:
    return load_json(OUT, {}) or {}


def hour_scores(mode: str) -> dict[int, float]:
    d = data().get("hour_scores") or {}
    src = d.get(mode) or {}
    if not src:                                   # fall back to the older daily-learned file
        from .schedule import best_hours
        return best_hours(mode)
    return {int(k): float(v) for k, v in src.items()}


def long_time(day: date, default: str, earliest: datetime | None, latest: datetime | None) -> datetime:
    """Long-video publish time: the best-scoring hour inside [earliest, latest] (the window the 17:00 IST cron can
    still reach), else the default 20:00."""
    base = datetime.combine(day, time(*map(int, default.split(":"))), IST)
    if not enabled():
        return base
    scores = hour_scores("long")
    if not scores:
        return base
    lo = earliest or base - timedelta(hours=2)
    hi = latest or base + timedelta(hours=1, minutes=30)
    cands = []
    t = lo.replace(minute=0, second=0, microsecond=0)
    if t < lo:
        t += timedelta(hours=1)
    while t <= hi:
        cands.append(t)
        t += timedelta(hours=1)
    if not cands:
        return base
    avg = sum(scores.values()) / len(scores)
    best = max(cands, key=lambda c: (scores.get(c.hour, avg), -abs((c - base).total_seconds())))
    if scores.get(best.hour, avg) <= avg * 1.05:       # no clearly better hour -> keep the default time
        return base if lo <= base <= hi else best
    return best.replace(minute=base.minute if best.hour == base.hour else 0)
