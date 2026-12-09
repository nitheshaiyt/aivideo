"""Posting schedule (IST) + content calendar + slot bookkeeping.

Shorts: 4 a day, one per window (default 09-12, 12-15, 15-18, 18-21 IST) at a random minute inside the window -
weighted toward the hours that performed best (learned by analytics into data/analytics/best_times.json).
Long videos: Sun / Wed / Fri at 20:00 IST.

GitHub cron starts the render ~1.5-2.5 h BEFORE a window (cron can be delayed under load); the video is uploaded
PRIVATE with status.publishAt, so YouTube itself publishes it at the exact time. Facebook gets scheduled_publish_time
(allowed 10 min - 30 days ahead); if Facebook rejects scheduling, the post goes into data/pending/facebook.json and
the hourly maintenance job publishes it when the time comes."""
from __future__ import annotations

import logging
import random
from datetime import date, datetime, time, timedelta

from .config import CONFIG_DIR, DATA_DIR, IST, load_json, now_ist, save_json

log = logging.getLogger("shortsgen.schedule")
SLOT_DIR = DATA_DIR / "schedule"
CALENDAR = CONFIG_DIR / "calendar.json"
BEST = DATA_DIR / "analytics" / "best_times.json"

DEFAULT = {"short_windows": [["09:00", "12:00"], ["12:00", "15:00"], ["15:00", "18:00"], ["18:00", "21:00"]],
           "long_days": [6, 2, 4], "long_time": "20:00", "min_lead_minutes": 25}


def cfg(settings: dict, now: datetime | None = None) -> dict:
    """settings.schedule + a live dashboard preset (data/control/control.json: 3/4/5 Shorts a day, 2/3/4 long a week)."""
    c = {**DEFAULT, **(settings.get("schedule") or {})}
    try:
        from .control import schedule_overrides
        c.update(schedule_overrides(now))
    except Exception as e:                  # never let a bad preset stop the schedule
        log.warning("schedule preset ignored: %s", e)
    return c


def _t(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def windows(settings: dict, now: datetime | None = None) -> list[tuple[time, time]]:
    return [(_t(a), _t(b)) for a, b in cfg(settings, now)["short_windows"]]


def best_hours(mode: str) -> dict[int, float]:
    d = load_json(BEST, {}) or {}
    return {int(k): float(v) for k, v in (d.get(mode) or {}).items()}


def pick_time(day: date, win: tuple[time, time], mode: str, rng: random.Random, earliest: datetime | None = None) -> datetime:
    """Random minute in the window; hours that did better get proportionally more weight (min weight 0.5)."""
    a = datetime.combine(day, win[0], IST)
    b = datetime.combine(day, win[1], IST) - timedelta(minutes=10)
    if earliest and earliest > a:
        a = earliest
    if a >= b:
        return a
    scores = best_hours(mode)
    try:                                          # fix-7: dashboard toggle + weekly viewer-activity analysis
        from . import besttime
        if not besttime.enabled():
            scores = {}
        else:
            scores = besttime.hour_scores(mode) or scores
    except Exception as e:
        log.debug("best-time scores unavailable: %s", e)
    mins = list(range(0, int((b - a).total_seconds() // 60) + 1, 5))
    w = []
    avg = (sum(scores.values()) / len(scores)) if scores else 1.0
    for m in mins:
        h = (a + timedelta(minutes=m)).hour
        w.append(max(0.5, scores.get(h, avg) / (avg or 1.0)))
    m = rng.choices(mins, w)[0]
    return (a + timedelta(minutes=m)).replace(second=0, microsecond=0)


def next_slot(mode: str, settings: dict, now: datetime | None = None, horizon_h: float = 5.0) -> dict | None:
    """The slot this run is for: the next window that starts within `horizon_h` hours (or the current one if it still
    has room). None if nothing is due (e.g. a long-video cron on a non-long day)."""
    now = now or now_ist()
    c = cfg(settings, now)
    lead = timedelta(minutes=int(c["min_lead_minutes"]))
    rng = random.Random(f"{now.date()}-{mode}-{now.hour}")
    if mode == "long":
        for d in range(0, 2):
            day = (now + timedelta(days=d)).date()
            at = datetime.combine(day, _t(c["long_time"]), IST)
            try:                                  # fix-7: best-time shift, only inside what the 17:00 cron can reach
                from . import besttime
                at = besttime.long_time(day, c["long_time"], earliest=max(now + lead, at - timedelta(hours=1, minutes=30)),
                                        latest=min(now + timedelta(hours=horizon_h), at + timedelta(hours=1, minutes=30)))
            except Exception as e:
                log.debug("best-time long shift skipped: %s", e)
            if (day.weekday() in c["long_days"] and now + lead <= at <= now + timedelta(hours=horizon_h)
                    and not slot_done({"date": day.isoformat(), "slot": "long"})):
                return {"date": day.isoformat(), "slot": "long", "publish_at": at.isoformat()}
        # fix-8: a late cron run (GitHub delays scheduled runs, sometimes by hours) must not silently drop the long
        # video of the day: until the catch-up deadline it still renders and publishes as soon as it is uploaded.
        day = now.date()
        deadline = datetime.combine(day, _t(str(c.get("long_catchup_until", "23:00"))), IST)
        base = datetime.combine(day, _t(c["long_time"]), IST)
        if (day.weekday() in c["long_days"] and base - lead < now <= deadline
                and not slot_done({"date": day.isoformat(), "slot": "long"})):
            log.warning("Long slot %s is late (now %s IST) - catching up, publishing on upload", day, now.strftime("%H:%M"))
            return {"date": day.isoformat(), "slot": "long", "publish_at": (now + lead).replace(second=0, microsecond=0).isoformat(),
                    "late": True}
        return None
    for d in range(0, 2):
        day = (now + timedelta(days=d)).date()
        for i, w in enumerate(windows(settings, datetime.combine(day, time(12), IST))):
            start = datetime.combine(day, w[0], IST)
            end = datetime.combine(day, w[1], IST) - timedelta(minutes=10)
            if end < now + lead or start > now + timedelta(hours=horizon_h):
                continue
            if slot_done({"date": day.isoformat(), "slot": i + 1}):
                continue
            at = pick_time(day, w, "short", rng, earliest=now + lead)
            return {"date": day.isoformat(), "slot": i + 1, "window": [w[0].strftime("%H:%M"), w[1].strftime("%H:%M")],
                    "publish_at": at.isoformat()}
    return None


# ------------------------------------------------------------------ bookkeeping (idempotent cron runs)
def _slot_dir(day: str):
    return SLOT_DIR / day


def _done(day: str) -> dict:
    d = _slot_dir(day)
    return {f.stem: load_json(f, {}) for f in d.glob("*.json")} if d.exists() else {}


def slot_done(slot: dict) -> dict | None:
    return _done(slot["date"]).get(str(slot["slot"]))


def mark_slot(slot: dict, info: dict) -> None:
    """One file per slot (data/schedule/<date>/<slot>.json): parallel jobs never touch the same file."""
    save_json(_slot_dir(slot["date"]) / f"{slot['slot']}.json", {**info, "publish_at": slot.get("publish_at")})


def remaining_scheduled_units(settings: dict, now: datetime | None = None) -> int:
    """Upload units still needed by scheduled slots in the current Pacific quota day (kept free for them)."""
    from .quota import COST, pacific_now
    pt = pacific_now()
    end_pt = pt.replace(hour=23, minute=59, second=59)
    end_ist = end_pt.astimezone(IST)
    now = now or now_ist()
    units = 0
    day = now.date()
    while datetime.combine(day, time(0), IST) <= end_ist:
        done = _done(day.isoformat())
        for i, w in enumerate(windows(settings)):
            start = datetime.combine(day, w[0], IST) - timedelta(hours=2.5)   # render/upload happens before the window
            if now <= start <= end_ist and str(i + 1) not in done:
                units += COST["videos.insert"] + COST["commentThreads.insert"] + (
                    COST["thumbnails.set"] if settings.get("youtube", {}).get("shorts_thumbnail", True) else 0)
        c = cfg(settings)
        lt = datetime.combine(day, _t(c["long_time"]), IST) - timedelta(hours=2.5)
        if day.weekday() in c["long_days"] and now <= lt <= end_ist and "long" not in done:
            units += COST["videos.insert"] + COST["thumbnails.set"] + COST["commentThreads.insert"]
        day += timedelta(days=1)
    return units


# ------------------------------------------------------------------ content calendar
def calendar() -> list[dict]:
    return (load_json(CALENDAR, {}) or {}).get("entries", [])


def calendar_entry(slot: dict, mode: str) -> dict | None:
    """A pinned plan for this exact slot (date + slot number / 'long'), or the next unscheduled 'any' entry of this mode."""
    entries = calendar()
    for e in entries:
        if e.get("done"):
            continue
        if e.get("date") == slot["date"] and str(e.get("slot", "")) in (str(slot["slot"]), "") and e.get("mode", mode) == mode:
            return e
    for e in entries:
        if not e.get("done") and not e.get("date") and e.get("mode", mode) == mode and e.get("when") == "next":
            return e
    return None


def mark_calendar(entry: dict, result: dict) -> None:
    d = load_json(CALENDAR, {}) or {"entries": []}
    for e in d.get("entries", []):
        if e.get("id") == entry.get("id"):
            e["done"] = True
            e["result"] = result
    save_json(CALENDAR, d)


def add_calendar(entry: dict) -> dict:
    d = load_json(CALENDAR, {}) or {"entries": []}
    entry = {"id": entry.get("id") or f"c{int(datetime.now().timestamp() * 1000) % 10**10}", **entry}
    d.setdefault("entries", []).append(entry)
    save_json(CALENDAR, d)
    return entry
