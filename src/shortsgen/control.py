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


def find_sheet(ref: str | None, kind: str | None = None) -> dict | None:
    """A saved preset by id or (case-insensitive) name. kind: 'character' | 'style' | None (either)."""
    ref = str(ref or "").strip()
    if not ref:
        return None
    sh = load().get("sheets") or {}
    for lst in (("characters",) if kind == "character" else ("styles",) if kind == "style" else ("characters", "styles")):
        items = sh.get(lst) or []
        hit = next((x for x in items if x.get("id") == ref), None) or next((x for x in items if str(x.get("name", "")).lower() == ref.lower()), None)
        if hit:
            return hit
    return None


def active_sheets(mode: str, now: datetime | None = None, override: dict | None = None) -> dict:
    """{'character': {...} | None, 'style': {...} | None} for this video (mode 'short'/'long'/'clip').
    fix-9: `override` = {"character": id|name, "style": id|name} from a manual run (dashboard / Telegram 'Preset'):
    a chosen preset replaces the active-period preset of that type for this one video; an empty type keeps the default
    behaviour (active period preset for this mode, else normal automatic styling)."""
    sh = load().get("sheets") or {}
    act = sh.get("active")
    out = {"character": None, "style": None}
    if _live(act, now) and not (act.get("modes") and (mode if mode != "clip" else "short") not in act["modes"]):
        find = lambda lst, i: next((x for x in (sh.get(lst) or []) if x.get("id") == i), None)  # noqa: E731
        out = {"character": find("characters", act.get("character")), "style": find("styles", act.get("style"))}
    for kind in ("character", "style"):
        if (override or {}).get(kind):
            hit = find_sheet(override[kind], kind)
            if hit:
                out[kind] = hit
            else:
                log.warning("preset %r (%s) not found - using the default", override[kind], kind)
    return out


def sheet_images(sheet: dict | None) -> list[Path]:
    out = []
    for p in (sheet or {}).get("images") or []:
        f = (C.ROOT / str(p)).resolve()
        if str(f).startswith(str((C.DATA_DIR / "control").resolve())) and f.exists():
            out.append(f)
    return out




# ------------------------------------------------------------------ fix-6: style schedule (per-day styles)
RENDER_STYLES = {
    "stickman": "Stickman",
    "paper-cut": "Paper-cut",
    "clay": "Claymation",
}
STYLE_ALIASES = {"stick": "stickman", "stick-man": "stickman", "papercut": "paper-cut", "paper": "paper-cut",
                 "claymation": "clay", "clay-mation": "clay"}


def norm_style(s) -> str | None:
    n = str(s or "").strip().lower().replace("_", "-").replace(" ", "-")
    n = STYLE_ALIASES.get(n, n)
    return n if n in RENDER_STYLES else None


def style_rules(now: datetime | None = None) -> list[dict]:
    """Live style rules from data/control/control.json ("style_schedule": {"rules": [...]}).
    A rule: {"id", "style", "dates": ["YYYY-MM-DD", ...], "weekdays": [0-6 Mon-Sun], "shorts": n, "from", "until"}.
    'until' is exclusive, like schedule presets (the rule expires by itself)."""
    rules = ((load().get("style_schedule") or {}).get("rules")) or []
    out = []
    for r in rules:
        if not isinstance(r, dict) or not norm_style(r.get("style")):
            continue
        if not _live(r, now):
            continue
        out.append({**r, "style": norm_style(r.get("style"))})
    return out


def _rule_on(rule: dict, day: date) -> bool:
    ds = day.isoformat()
    if rule.get("from") and ds < str(rule["from"])[:10]:
        return False
    if rule.get("until") and ds >= str(rule["until"])[:10]:
        return False
    dates = [str(d)[:10] for d in rule.get("dates") or []]
    wds = [int(w) for w in rule.get("weekdays") or [] if str(w).isdigit()]
    if dates or wds:
        return ds in dates or day.weekday() in wds
    return True                                   # no day filter: every day inside from..until


def style_slots_for_day(day: date, shorts_per_day: int, now: datetime | None = None) -> dict[int, str]:
    """{slot number: style} for the Shorts of `day`. Rules are applied in saved order; each rule claims up to its
    `shorts` slots, starting from slot 1, skipping slots already claimed. Never more than the day's Shorts."""
    claimed: dict[int, str] = {}
    for r in style_rules(now):
        if not _rule_on(r, day):
            continue
        n = max(0, int(r.get("shorts", 1) or 0))
        for slot in range(1, shorts_per_day + 1):
            if n <= 0:
                break
            if slot in claimed:
                continue
            claimed[slot] = r["style"]
            n -= 1
    return claimed


def style_for_slot(slot: dict, mode: str, now: datetime | None = None) -> str | None:
    """Style scheduled for this scheduled slot (Shorts only), or None for the usual style."""
    if mode != "short":
        return None
    try:
        day = date.fromisoformat(str(slot["date"])[:10])
        spd = counts(datetime.combine(day, datetime.min.time(), C.IST))["shorts_per_day"]
        return style_slots_for_day(day, spd, datetime.combine(day, datetime.min.time(), C.IST)).get(int(slot["slot"]))
    except Exception as e:                        # never stop a scheduled video over a style rule
        log.warning("style schedule ignored: %s", e)
        return None
