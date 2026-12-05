"""Fix-7: weekly performance report (Sunday, Telegram).

Views (total + gained this week from the daily snapshots), top video, subscribers gained and watch time (YouTube
Analytics when the token has yt-analytics.readonly), and what worked: best topic, best style, best posting time.
Cheap: a few Data API calls (1 unit each) + at most 1 Analytics query. Sent once per week (state file)."""
from __future__ import annotations

import logging
import statistics
from datetime import datetime, timedelta, timezone

from .config import DATA_DIR, IST, load_json, now_ist, save_json

log = logging.getLogger("shortsgen.weekly")
AN = DATA_DIR / "analytics"
STATE = AN / "weekly_report.json"


def _dt(s):
    try:
        t = datetime.fromisoformat(str(s))
        return t if t.tzinfo else t.replace(tzinfo=IST)
    except (TypeError, ValueError):
        return None


def _week_gain(snaps: dict, vid: str, since: datetime) -> int | None:
    pts = snaps.get(vid) or []
    if not pts:
        return None
    old = [p for p in pts if _dt(p[0]) and _dt(p[0]) <= since]
    base = old[-1][1] if old else pts[0][1]
    return max(0, pts[-1][1] - base)


def _best_group(rows: list[dict], key: str) -> tuple[str, float, int] | None:
    g: dict[str, list[float]] = {}
    for r in rows:
        k = r.get(key)
        if k:
            g.setdefault(str(k), []).append(float(r.get("week_views") or 0))
    g = {k: v for k, v in g.items() if v}
    if not g:
        return None
    k = max(g, key=lambda x: statistics.mean(g[x]))
    return k, statistics.mean(g[k]), len(g[k])


def build() -> dict:
    from .history import load_index
    from .uploaders import video_status, youtube_enabled
    from . import besttime
    idx = load_index()
    ids = [v["youtube_id"] for v in idx if v.get("youtube_id")]
    st = {}
    if ids and youtube_enabled():
        try:
            st = video_status(ids)
        except Exception as e:
            log.warning("video stats unavailable: %s", e)
    snaps = load_json(AN / "snapshots.json", {}) or {}
    since = datetime.now(timezone.utc) - timedelta(days=7)
    rows = []
    for v in idx:
        vid = v.get("youtube_id")
        if not vid:
            continue
        s = st.get(vid, {})
        rows.append({"id": vid, "title": s.get("title") or v.get("title"), "topic": v.get("topic"),
                     "style": v.get("render_style") or v.get("style") or v.get("theme"), "mode": v.get("mode"),
                     "views": int(s.get("viewCount", 0) or 0), "week_views": _week_gain(snaps, vid, since),
                     "publish_at": v.get("publish_at") or v.get("date")})
    total_views = sum(r["views"] for r in rows)
    week_views = sum(r["week_views"] or 0 for r in rows) if any(r["week_views"] is not None for r in rows) else None
    top = max(rows, key=lambda r: (r["week_views"] or 0, r["views"]), default=None)
    a_rows, why = besttime.analytics_daily(7)
    subs = sum(int(r.get("subs_gained") or 0) - int(r.get("subs_lost") or 0) for r in a_rows) if a_rows else None
    watch = sum(float(r.get("minutes") or 0) for r in a_rows) if a_rows else None
    a_views = sum(int(r.get("views") or 0) for r in a_rows) if a_rows else None
    pt = besttime.data()
    best_hour = None
    hs = (pt.get("hour_scores") or {}).get("short") or {}
    if hs:
        h = max(hs, key=lambda k: hs[k])
        best_hour = f"{int(h):02d}:00 IST"
    best_dow = None
    ws = pt.get("weekday_scores") or {}
    if ws:
        best_dow = besttime.WEEKDAYS[int(max(ws, key=lambda k: ws[k]))]
    return {"at": now_ist().isoformat(timespec="minutes"), "videos": len(rows), "total_views": total_views,
            "week_views": week_views if week_views is not None else a_views, "top": top,
            "subs_net": subs, "watch_minutes": watch, "analytics_note": why,
            "best_topic": _best_group(rows, "topic"), "best_style": _best_group(rows, "style"),
            "best_hour": best_hour, "best_weekday": best_dow}


def text(rep: dict) -> str:
    from . import notify
    L = [f"\U0001F4C8 <b>Weekly performance</b> - week ending {rep['at'][:10]}"]
    wv = f" (+{rep['week_views']:,} this week)" if rep.get("week_views") is not None else ""
    L.append(f"\U0001F441 {rep['total_views']:,} total views on {rep['videos']} videos{wv}")
    if rep.get("top"):
        t = rep["top"]
        wk = f", +{t['week_views']:,} this week" if t.get("week_views") is not None else ""
        L.append(f"\U0001F3C6 Top video: {notify.esc(t['title'])} ({t['views']:,} views{wk}) https://youtu.be/{t['id']}")
    if rep.get("subs_net") is not None:
        L.append(f"\U0001F465 Subscribers: {rep['subs_net']:+,}")
    if rep.get("watch_minutes") is not None:
        L.append(f"\u23F1 Watch time: {rep['watch_minutes'] / 60:,.1f} h")
    if rep.get("analytics_note"):
        L.append(f"<i>Analytics: {notify.esc(rep['analytics_note'])}</i>")
    worked = []
    if rep.get("best_topic"):
        k, m, n = rep["best_topic"]
        worked.append(f"topic \u201c{notify.esc(k)[:60]}\u201d (~{m:,.0f} views/video)")
    if rep.get("best_style"):
        k, m, n = rep["best_style"]
        worked.append(f"style {notify.esc(k)} (~{m:,.0f} views/video)")
    if rep.get("best_hour"):
        worked.append(f"posting around {rep['best_hour']}")
    if rep.get("best_weekday"):
        worked.append(f"{rep['best_weekday']}s")
    if worked:
        L.append("\u2705 What worked: " + "; ".join(worked))
    return "\n".join(L)


def run(send: bool = True, force: bool = False) -> dict:
    """Send the report once per ISO week (Sunday)."""
    now = now_ist()
    week = f"{now.isocalendar()[0]}-W{now.isocalendar()[1]:02d}"
    state = load_json(STATE, {}) or {}
    if not force and state.get("week") == week:
        log.info("weekly report already sent for %s", week)
        return {"skipped": "already sent", "week": week}
    if not force and now.weekday() != 6:
        return {"skipped": "not Sunday", "week": week}
    rep = build()
    if send:
        from . import notify
        notify.send(text(rep))
    save_json(STATE, {"week": week, "sent": now.isoformat(timespec="minutes"), "report": rep})
    return rep
