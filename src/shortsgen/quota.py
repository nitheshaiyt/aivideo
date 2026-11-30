"""YouTube Data API quota budgeter.

The default quota is 10,000 units per project per day, reset at midnight PACIFIC time. Costs we use
(developers.google.com/youtube/v3/determine_quota_cost):
  videos.insert: own bucket since 1 June 2026 (100 uploads/day, 1 unit each) - not part of the 10,000-unit pool
  thumbnails.set 50, videos.update 50, commentThreads.insert 50, videos.list 1, channels.list 1,
  playlistItems.insert 50, search.list 100 (never used).
Every call is logged to data/quota/<pacific-date>.json (committed by the workflows) so all jobs of one Pacific day
share one ledger. Priority when the budget is short: scheduled Shorts > scheduled long video > manual > clips >
A/B swaps / comments / cross-links (nice-to-have)."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from .config import DATA_DIR, load_json, save_json

log = logging.getLogger("shortsgen.quota")
# Since 1 June 2026 videos.insert is charged to its OWN bucket (100 uploads/day, 1 unit each) and no longer to the
# shared 10,000-unit pool (developers.google.com/youtube/v3/determine_quota_cost, checked 2026-11-30).
# Its pool cost is therefore 0 here; uploads are counted separately against UPLOADS_DAILY.
UPLOADS_DAILY = 100
COST = {"videos.insert": 0, "thumbnails.set": 50, "videos.update": 50, "commentThreads.insert": 50,
        "videos.list": 1, "channels.list": 1, "playlistItems.insert": 50, "playlists.insert": 50,
        "playlists.list": 1}
DAILY = 10000
QUOTA_DIR = DATA_DIR / "quota"


def pacific_now() -> datetime:
    """Pacific time with DST (US rules: 2nd Sunday March - 1st Sunday Nov, 02:00 local)."""
    utc = datetime.now(timezone.utc)
    y = utc.year
    mar = datetime(y, 3, 8, 10, tzinfo=timezone.utc)          # 2nd Sunday of March 02:00 PST = 10:00 UTC
    mar += timedelta(days=(6 - mar.weekday()) % 7)
    nov = datetime(y, 11, 1, 9, tzinfo=timezone.utc)          # 1st Sunday of Nov 02:00 PDT = 09:00 UTC
    nov += timedelta(days=(6 - nov.weekday()) % 7)
    off = -7 if mar <= utc < nov else -8
    return utc.astimezone(timezone(timedelta(hours=off)))


def _run_id() -> str:
    import os
    return os.getenv("GITHUB_RUN_ID", "local") + "-" + os.getenv("GITHUB_RUN_ATTEMPT", "1")


def _day(day: str | None = None) -> str:
    return day or pacific_now().date().isoformat()


def _path(day: str | None = None):
    """One ledger file per run (data/quota/<pacific-day>/<run>.json) so parallel jobs never conflict in git."""
    return QUOTA_DIR / _day(day) / f"{_run_id()}.json"


def ledger(day: str | None = None) -> dict:
    """This run's ledger."""
    return load_json(_path(day), None) or {"day": _day(day), "run": _run_id(), "used": 0, "calls": []}


def used(day: str | None = None) -> int:
    """Units used today by ALL runs (sum of every ledger of the Pacific day)."""
    d = QUOTA_DIR / _day(day)
    total = 0
    for f in d.glob("*.json") if d.exists() else []:
        total += int((load_json(f, {}) or {}).get("used", 0))
    return total


def day_summary(day: str | None = None) -> dict:
    d = QUOTA_DIR / _day(day)
    calls = []
    for f in sorted(d.glob("*.json")) if d.exists() else []:
        calls += (load_json(f, {}) or {}).get("calls", [])
    by: dict = {}
    for c in calls:
        by[c["op"]] = by.get(c["op"], 0) + c["cost"]
    return {"day": _day(day), "used": sum(by.values()), "by_op": by, "calls": len(calls)}


def limit(settings: dict) -> int:
    return int(settings.get("quota", {}).get("daily_limit", DAILY))


def remaining(settings: dict) -> int:
    return limit(settings) - used()


def uploads_today(day: str | None = None) -> int:
    d = QUOTA_DIR / _day(day)
    return sum(int((load_json(f, {}) or {}).get("uploads", 0)) for f in (d.glob("*.json") if d.exists() else []))


def spend(op: str, n: int = 1, note: str = "") -> None:
    led = ledger()
    cost = COST.get(op, 1) * n
    if op == "videos.insert":
        led["uploads"] = int(led.get("uploads", 0)) + n
    led["used"] = int(led.get("used", 0)) + cost
    led["calls"].append({"op": op, "n": n, "cost": cost, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                         "note": note[:80]})
    save_json(_path(led["day"]), led)


def can(settings: dict, *ops: str, priority: str = "normal") -> bool:
    """True if all ops fit in today's remaining budget, keeping a reserve for higher-priority work."""
    need = sum(COST.get(o, 1) for o in ops)
    q = settings.get("quota", {})
    reserve = {"critical": 0, "scheduled": int(q.get("reserve_units", 300)),
               "normal": int(q.get("reserve_units", 300)),
               "low": int(q.get("reserve_units", 300)) + int(q.get("low_priority_reserve", 1700))}.get(priority, 300)
    if "videos.insert" in ops and uploads_today() + ops.count("videos.insert") > int(
            settings.get("quota", {}).get("uploads_daily", UPLOADS_DAILY)):
        return False
    return remaining(settings) - need >= reserve


def plan_day(settings: dict, weekday: int, clip_backlog: int) -> dict:
    """Pure function used by the scheduler + README: what fits into one Pacific day.
    weekday: 0=Mon..6=Sun (IST date of the slots)."""
    q = settings.get("quota", {})
    lim = limit(settings)
    shorts = len(settings.get("schedule", {}).get("short_windows", [])) or 4
    long_days = settings.get("schedule", {}).get("long_days", [6, 2, 4])
    per_short = COST["videos.insert"] + COST["commentThreads.insert"] + (
        COST["thumbnails.set"] if settings.get("youtube", {}).get("shorts_thumbnail", True) else 0)
    per_long = COST["videos.insert"] + COST["thumbnails.set"] + COST["commentThreads.insert"]
    per_clip = COST["videos.insert"] + COST["commentThreads.insert"]
    upkeep = int(q.get("upkeep_units", 400))     # stats, status checks, A/B title swaps, cross-links
    budget = lim - upkeep - int(q.get("reserve_units", 300))
    max_clips = int(settings.get("clips", {}).get("max_per_day", 1))
    plan = {"shorts": shorts, "long": 1 if weekday in long_days else 0, "clips": 0, "replaced_short_slots": 0}
    # backlog too big -> a clip takes over a Short slot (max N per day) so every long gets its teasers within a week
    if clip_backlog > int(q.get("clip_backlog_replace_threshold", 3)):
        rep = min(int(q.get("max_clip_replacements_per_day", 1)), clip_backlog, shorts)
        plan["replaced_short_slots"] = rep
        plan["shorts"] -= rep
        clip_backlog -= rep
    left = budget - plan["shorts"] * per_short - plan["long"] * per_long - plan["replaced_short_slots"] * per_clip
    # spare-quota clips (own publish times), capped by clips.max_per_day
    while clip_backlog > 0 and left >= per_clip and plan["clips"] < max_clips:
        plan["clips"] += 1
        clip_backlog -= 1
        left -= per_clip
    plan["units_planned"] = (plan["shorts"] * per_short + plan["long"] * per_long
                             + (plan["clips"] + plan["replaced_short_slots"]) * per_clip + upkeep)
    return plan


def plan_week(settings: dict, backlog: int = 0) -> dict:
    """Simulate Mon..Sun: the backlog drains through spare quota / replaced slots, and each long video adds
    clips.per_long new clips for the following days."""
    per_long = int(settings.get("clips", {}).get("per_long", 3))
    out = {}
    for i, d in enumerate("Mon Tue Wed Thu Fri Sat Sun".split()):
        p = plan_day(settings, i, backlog)
        backlog += -p["clips"] - p["replaced_short_slots"] + (per_long if p["long"] else 0)
        out[d] = {**p, "clip_backlog_after": backlog}
    return out
