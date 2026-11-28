"""Niche providers.

config/niche.json          = the DEFAULT POOL - always part of the rotation.
config/niches.json         = two GLOBAL providers, one for Shorts and one for Long videos, each with any number of
                             niches. Every global niche has an optional active window ("duration": "3d", "7 days",
                             "14w", "2 weeks"; counted from "start", default = when it was added) and an optional
                             "count" (max videos it gets in that window; 0/empty = unlimited).

How a scheduled run picks its niche (spec: "count 10 over 7 days = 10 random Shorts of the 28 slots use the global
niche, the other 18 the default pool; count 28 = all 28"):
- a global niche WITH a count spreads its remaining videos randomly over the remaining slots of its window: this slot
  uses it with probability remaining_count / remaining_slots (1.0 when they are equal, so the count is always met);
  several such niches add up, and one is picked weighted by what each still needs;
- otherwise the slot is picked at random among the default pool and the global niches WITHOUT a count (unlimited). Topic scoring,
trends, category rotation and the duplicate check run the same way for every niche; duplicates are also checked
against ALL niches (data/history/_index.json) so no two videos on the channel repeat."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from .config import CONFIG_DIR, IST, load_json, load_niche, now_ist, save_json

NICHES_FILE = CONFIG_DIR / "niches.json"


def parse_duration(s) -> timedelta | None:
    if s in (None, "", 0):
        return None
    if isinstance(s, (int, float)):
        return timedelta(days=float(s))
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*(h|hours?|d|days?|w|weeks?|m|months?)?\s*$", str(s).lower())
    if not m:
        return None
    n, u = float(m.group(1)), (m.group(2) or "d")[0]
    return {"h": timedelta(hours=n), "d": timedelta(days=n), "w": timedelta(weeks=n), "m": timedelta(days=30 * n)}[u]


def load() -> dict:
    d = load_json(NICHES_FILE, None) or {}
    d.setdefault("short", [])
    d.setdefault("long", [])
    return d


def save(d: dict) -> None:
    save_json(NICHES_FILE, d)


def _dt(s) -> datetime | None:
    try:
        x = datetime.fromisoformat(str(s))
        return x if x.tzinfo else x.replace(tzinfo=IST)
    except (TypeError, ValueError):
        return None


def window(n: dict) -> tuple[datetime | None, datetime | None]:
    start = _dt(n.get("start")) or _dt(n.get("added_at"))
    dur = parse_duration(n.get("duration"))
    return start, (start + dur if start and dur else None)


def videos_in_window(n: dict, index: list[dict], mode: str | None = None) -> int:
    start, end = window(n)
    k = 0
    for v in index:
        if v.get("niche") != n["niche"] or (mode and v.get("mode") != mode):
            continue
        d = _dt(v.get("date"))
        if start and d and d < start:
            continue
        if end and d and d > end:
            continue
        k += 1
    return k


def is_active(n: dict, index: list[dict], now: datetime | None = None) -> bool:
    if n.get("enabled") is False:
        return False
    now = now or now_ist()
    start, end = window(n)
    if start and now < start:
        return False
    if end and now > end:
        return False
    cnt = int(n.get("count") or 0)
    return not (cnt and videos_in_window(n, index, n.get("_mode")) >= cnt)


def active(mode: str, index: list[dict] | None = None, now: datetime | None = None) -> list[dict]:
    from .history import load_index
    index = load_index() if index is None else index
    return [n for n in ({**x, "_mode": mode} for x in load().get(mode, [])) if n.get("niche") and is_active(n, index, now)]


def slots_left(mode: str, end: datetime | None, now: datetime | None = None, settings: dict | None = None) -> int:
    """Scheduled slots of this mode from now (inclusive of the slot being made) until the window ends."""
    from .config import load_settings
    from . import schedule
    now = now or now_ist()
    settings = settings or load_settings()
    if not end:
        return 10 ** 6
    cfg = schedule.cfg(settings)
    k, day = 0, (now - timedelta(hours=3)).date()
    while datetime.combine(day, datetime.min.time(), IST) <= end:
        if mode == "short":
            starts = [datetime.combine(day, w[0], IST) for w in schedule.windows(settings)]
        else:
            starts = [datetime.combine(day, schedule._t(cfg["long_time"]), IST)] if day.weekday() in cfg["long_days"] else []
        k += sum(1 for st in starts if now - timedelta(hours=1) < st <= end)   # runs start ~2 h before their window
        day += timedelta(days=1)
    return max(1, k)


def choose(mode: str, now: datetime | None = None, rng=None, settings: dict | None = None) -> dict:
    """Default pool + active global niches -> the niche for this slot (see the module docstring)."""
    import random
    from .history import load_index
    rng = rng or random.Random()
    index = load_index()
    default = {**load_niche(), "provider": "default"}
    act = active(mode, index, now)
    counted, unlimited = [], []
    for n in act:
        cnt = int(n.get("count") or 0)
        if cnt:
            need = cnt - videos_in_window(n, index, mode)
            if need > 0:
                counted.append((n, need, slots_left(mode, window(n)[1], now, settings)))
        else:
            unlimited.append(n)
    pick = None
    if counted:
        p = min(1.0, sum(need / left for _, need, left in counted))
        if rng.random() < p:
            ws = [need / left for _, need, left in counted]
            pick = rng.choices([n for n, _, _ in counted], weights=ws)[0]
    if pick is None:
        pick = rng.choice([default] + unlimited)
    pick = {k: v for k, v in pick.items() if k != "_mode"}
    if pick.get("provider") != "default":
        pick["provider"] = f"global-{mode}"
    pick.setdefault("description", "")
    pick.setdefault("categories", [])
    pick.setdefault("language", default.get("language", "English"))
    pick.setdefault("category_mode", "rotate")
    return pick


def add(mode: str, niche: str, description: str = "", categories=None, duration=None, count=None,
        theme: str | None = None, start: str | None = None) -> dict:
    d = load()
    entry = {"niche": niche.strip(), "description": description.strip(),
             "categories": [c.strip() for c in (categories or []) if str(c).strip()],
             "duration": duration or "", "count": int(count or 0),
             "added_at": now_ist().isoformat(timespec="seconds")}
    if start:
        entry["start"] = start
    if theme:
        entry["theme"] = theme
    d[mode] = [n for n in d.get(mode, []) if n.get("niche", "").lower() != entry["niche"].lower()] + [entry]
    save(d)
    return entry


def status(mode: str) -> list[dict]:
    from .history import load_index
    index = load_index()
    out = []
    for n in load().get(mode, []):
        start, end = window(n)
        out.append({**n, "active": is_active(n, index), "videos": videos_in_window(n, index),
                    "ends": end.isoformat(timespec="minutes") if end else None})
    return out
