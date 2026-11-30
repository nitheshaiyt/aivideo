"""Dashboard-controlled state (NS Control Panel), stored in the repo at data/control/control.json so it survives
redeploys and is never reset by a run: the dashboard writes it through the GitHub Contents API, workflows only READ it
(expiry of a temporary preset/sheet is computed at read time, so no workflow ever has to rewrite the file).

{
  "automation": {"enabled": true, "changed_at": "...", "note": "..."},
  "schedule": {"presets": [{"name": "Busy week", "shorts_per_day": 5, "long_per_week": 4}],
               "active": {"name": "Busy week", "shorts_per_day": 5, "long_per_week": 4,
                          "from": "2026-12-01", "until": "2026-12-08"}},
  "sheets": {"characters": [{"id": "...", "name": "...", "text": "...", "images": ["data/control/sheets/x.png"]}],
             "styles": [...],
             "active": {"character": "<id>", "style": "<id>", "modes": ["short", "long"], "until": "2026-12-15"}}
}
Stdlib only (scripts/gate.py imports it before any pip install)."""
from __future__ import annotations

import json
import logging
from datetime import date, datetime
from pathlib import Path

from . import config as C

log = logging.getLogger("shortsgen.control")

DEFAULT_COUNTS = {"shorts_per_day": 4, "long_per_week": 3}
# IST windows per Shorts-per-day count (4 = the original 09-12, 12-15, 15-18, 18-21)
SHORT_WINDOWS = {
    3: [["09:00", "13:00"], ["13:00", "17:00"], ["17:00", "21:00"]],
    4: [["09:00", "12:00"], ["12:00", "15:00"], ["15:00", "18:00"], ["18:00", "21:00"]],
    5: [["09:00", "11:30"], ["11:30", "14:00"], ["14:00", "16:30"], ["16:30", "19:00"], ["19:00", "21:30"]],
}
# Python weekday numbers (Mon=0 ... Sun=6); 3 = the original Sun / Wed / Fri
LONG_DAYS = {2: [2, 6], 3: [6, 2, 4], 4: [6, 1, 3, 5]}


def path() -> Path:
    return C.DATA_DIR / "control" / "control.json"


def load() -> dict:
    try:
        p = path()
        return json.loads(p.read_text()) if p.exists() else {}
    except Exception as e:                 # a broken file must never stop a video: fall back to defaults
        log.warning("control.json unreadable (%s) - using defaults", e)
        return {}


def _today(now: datetime | None) -> date:
    return (now or C.now_ist()).astimezone(C.IST).date()


def _live(block: dict | None, now: datetime | None) -> bool:
    if not block:
        return False
    d = _today(now)
    try:
        if block.get("from") and d < date.fromisoformat(str(block["from"])[:10]):
            return False
        if block.get("until") and d >= date.fromisoformat(str(block["until"])[:10]):
            return False                    # 'until' is exclusive: back to default on that day
    except ValueError:
        return False
    return True


def automation_enabled(now: datetime | None = None) -> bool:
    a = load().get("automation") or {}
    if a.get("enabled", True):
        return True
    if a.get("resume_on"):                 # optional auto-resume date
        try:
            return _today(now) >= date.fromisoformat(str(a["resume_on"])[:10])
        except ValueError:
            pass
    return False


def counts(now: datetime | None = None) -> dict:
    """{'shorts_per_day', 'long_per_week', 'source', 'until'} - active temporary preset or the default."""
    act = (load().get("schedule") or {}).get("active")
    if _live(act, now):
        spd = int(act.get("shorts_per_day", 4))
        lpw = int(act.get("long_per_week", 3))
        if spd in SHORT_WINDOWS and lpw in LONG_DAYS:
            return {"shorts_per_day": spd, "long_per_week": lpw, "source": act.get("name") or "custom",
                    "until": act.get("until")}
    return {**DEFAULT_COUNTS, "source": "default", "until": None}


def schedule_overrides(now: datetime | None = None) -> dict:
    """Overrides for schedule.cfg(): only when a non-default preset is live (default keeps settings.json as is)."""
    c = counts(now)
    out = {}
    if c["shorts_per_day"] != DEFAULT_COUNTS["shorts_per_day"]:
        out["short_windows"] = SHORT_WINDOWS[c["shorts_per_day"]]
    if c["long_per_week"] != DEFAULT_COUNTS["long_per_week"]:
        out["long_days"] = LONG_DAYS[c["long_per_week"]]
    return out


def active_sheets(mode: str, now: datetime | None = None) -> dict:
    """{'character': {...} | None, 'style': {...} | None} for this video (mode 'short'/'long'/'clip')."""
    sh = load().get("sheets") or {}
    act = sh.get("active")
    if not _live(act, now) or (act.get("modes") and (mode if mode != "clip" else "short") not in act["modes"]):
        return {"character": None, "style": None}
    find = lambda lst, i: next((x for x in (sh.get(lst) or []) if x.get("id") == i), None)  # noqa: E731
    return {"character": find("characters", act.get("character")), "style": find("styles", act.get("style"))}


def sheet_images(sheet: dict | None) -> list[Path]:
    out = []
    for p in (sheet or {}).get("images") or []:
        f = (C.ROOT / str(p)).resolve()
        if str(f).startswith(str((C.DATA_DIR / "control").resolve())) and f.exists():
            out.append(f)
    return out


