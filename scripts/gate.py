#!/usr/bin/env python3
"""Cheap pre-check (stdlib only, runs BEFORE the pip install) so a cron run with nothing to do stops in seconds.
GitHub bills every job rounded UP to a whole minute; skipping the setup step saves 2-4 min per idle run.

  python scripts/gate.py short|long|maintenance   -> writes due=true|false (+ reason) to $GITHUB_OUTPUT

short/long : automation switched on in the NS Control Panel AND a slot is due (3/4/5 Shorts a day, 2/3/4 long a week)
maintenance: something to do - a posted video waiting for its public check / deferred comment / log post,
             a heads-up Short or follow-up due, or the daily stats run.
workflow_dispatch (manual "Run workflow") always passes."""
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from shortsgen import config as C  # noqa: E402
from shortsgen import control  # noqa: E402


def out(due: bool, reason: str) -> int:
    print(f"due={'true' if due else 'false'} ({reason})")
    gh = os.getenv("GITHUB_OUTPUT")
    if gh:
        with open(gh, "a") as f:
            f.write(f"due={'true' if due else 'false'}\nreason={reason}\n")
    return 0


def _json(p: Path, default):
    try:
        return json.loads(p.read_text()) if p.exists() else default
    except Exception:
        return default


def _t(v):
    for k in ("publish_at", "date"):
        try:
            t = datetime.fromisoformat(str(v.get(k))) if v.get(k) else None
        except ValueError:
            t = None
        if t:
            return t if t.tzinfo else t.replace(tzinfo=C.IST)
    return None


def maintenance_due(now: datetime) -> tuple[bool, str]:
    idx = (_json(C.HISTORY_DIR / "_index.json", {}) or {}).get("videos", [])
    for v in idx[-300:]:
        if not v.get("youtube_id"):
            continue
        t = _t(v)
        if v.get("verified") in (None, False) and t and now >= t + timedelta(minutes=20):
            return True, f"public check {v['youtube_id']}"
        if v.get("verified") is True and (v.get("log_pending") or v.get("playlist_pending")):
            return True, f"log/playlist {v['youtube_id']}"
    cdir = C.DATA_DIR / "schedule" / "comments"
    for f in (cdir.glob("*.json") if cdir.exists() else []):
        d = _json(f, {}) or {}
        t = _t(d) if d.get("publish_at") else None
        if t is None or now >= t:
            return True, "deferred first comment"
    ab = _json(C.DATA_DIR / "analytics" / "ab.json", {}) or {}
    if any(isinstance(r, dict) and r.get("phase") not in ("done", None) for r in ab.values()):
        return True, "A/B title test running"
    items = (_json(C.DATA_DIR / "store" / "index.json", {}) or {}).get("items", [])
    if any(x.get("kind") in ("headsup", "followup", "clip") for x in items):
        return True, "queued heads-up/follow-up/clip"
    if _json(C.DATA_DIR / "pending" / "facebook.json", []):
        return True, "facebook follow-up"
    return False, "nothing to do"


def main() -> int:
    kind = (sys.argv[1] if len(sys.argv) > 1 else "short").lower()
    if os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch" or os.getenv("FORCE_RUN") == "1":
        return out(True, "manual run")
    now = C.now_ist()
    try:
        if kind in ("short", "long"):
            if not control.automation_enabled(now):
                return out(False, "automation is OFF in the NS Control Panel")
            from shortsgen import schedule
            settings = _json(C.SETTINGS_FILE, {})
            slot = schedule.next_slot(kind, settings, now)
            return out(bool(slot), f"slot {slot['date']} #{slot['slot']}" if slot else "no slot due")
        due, why = maintenance_due(now)
        return out(due, why)
    except Exception as e:            # when in doubt, run (the real job has full error handling)
        return out(True, f"gate error: {e}")


if __name__ == "__main__":
    sys.exit(main())
