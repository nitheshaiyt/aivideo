"""Scheduled + manual entry points with auto-retry and Telegram alerts."""
from __future__ import annotations

import logging
import time
import traceback

from . import notify, pipeline, schedule
from .config import load_settings, now_ist

log = logging.getLogger("shortsgen.runner")


def _retrying(kw: dict, attempts: int) -> dict:
    last = None
    for i in range(attempts):
        try:
            return pipeline.run(**kw)
        except Exception as e:     # noqa: BLE001  - any failure: alert, wait, retry with a fresh topic
            last = e
            log.error("run attempt %d/%d failed: %s\n%s", i + 1, attempts, e, traceback.format_exc())
            if i + 1 < attempts:
                notify.send(f"\U0001F501 Attempt {i + 1} failed ({notify.esc(str(e)[:200])}) - retrying", silent=True)
                time.sleep(20)
                # fix-7: a user-given topic (manual dashboard run) is never dropped on retry - only an automatic
                # scheduled topic may be replaced by a fresh one
                if not kw.get("calendar_entry") and not (kw.get("manual") and kw.get("topic")):
                    kw = {**kw, "topic": None}
    raise last


def scheduled(mode: str, upload: bool = True, dry: bool = False) -> dict:
    """Cron entry: find the slot this run is for, honour the calendar + clip replacement, render, schedule publish."""
    from . import niches
    settings = load_settings()
    try:
        from .control import automation_enabled
        if not automation_enabled():
            log.info("Video automation is switched OFF in the NS Control Panel - skipping this %s slot", mode)
            return {"skipped": "automation off"}
    except Exception as e:                    # unreadable control state -> behave as before (automation on)
        log.warning("automation switch unreadable: %s", e)
    slot = schedule.next_slot(mode, settings)
    if not slot:
        log.info("No %s slot due now (%s IST) - nothing to do", mode, now_ist().strftime("%a %H:%M"))
        return {"skipped": "no slot due"}
    log.info("Slot: %s", slot)
    # clip backlog too long -> this Short slot posts a teaser clip instead of a fresh render (quota + minutes)
    if mode == "short":
        rep = _maybe_clip_slot(slot, settings)
        if rep:
            return rep
    entry = schedule.calendar_entry(slot, mode)
    niche = niches.choose(mode)
    kw = dict(mode=mode, upload=upload, record_history=not dry, publish_at=slot["publish_at"], slot=slot,
              niche_obj=niche, post="direct")
    if entry:
        log.info("Calendar entry for this slot: %s", entry)
        if entry.get("niche"):
            kw["niche_override"] = entry["niche"]
        kw.update(topic=entry.get("topic") or None, fmt=entry.get("format") or None, theme=entry.get("style") or None,
                  series=entry.get("series") or None, part=int(entry["part"]) if entry.get("part") else None,
                  calendar_entry=entry)
        if kw.get("theme") == pipeline.AI_STYLE:      # never for automated runs
            kw["theme"] = None
    if mode == "short" and not kw.get("theme"):
        try:                                   # fix-6: dashboard style schedule (e.g. 1 Stickman Short on selected days)
            from .control import style_for_slot
            st = style_for_slot(slot, mode)
            if st:
                kw["theme"] = st
                log.info("Style schedule: slot %s #%s uses the %s style", slot["date"], slot["slot"], st)
        except Exception as e:
            log.warning("style schedule ignored: %s", e)
    try:
        summary = _retrying(kw, int(settings.get("retry", {}).get("attempts", 2)))
    except Exception as e:
        notify.error(f"Scheduled {mode} for {slot['date']} slot {slot['slot']}", e)
        raise
    if not dry:
        schedule.mark_slot(slot, {"title": summary["title"], "youtube": (summary["uploads"].get("youtube") or {}).get("id")})
        if entry:
            schedule.mark_calendar(entry, {"title": summary["title"]})
    return summary


def _maybe_clip_slot(slot, settings) -> dict | None:
    from . import ops, store
    q = settings.get("quota", {})
    if int(slot["slot"]) not in [int(x) for x in q.get("clip_replace_slots", [1])]:
        return None
    try:
        backlog = store.list_items("clip")
    except Exception:
        return None
    if len(backlog) <= int(q.get("clip_backlog_replace_threshold", 3)):
        return None
    it = sorted(backlog, key=lambda x: x.get("created", ""))[0]
    log.info("Clip backlog %d > threshold: slot %s posts clip %r", len(backlog), slot["slot"], it.get("title"))
    r = ops._post_stored(it, "clip", settings, publish_at=slot["publish_at"], priority="scheduled")
    schedule.mark_slot(slot, {"clip": it["id"], "title": it.get("title")})
    return {"clip_slot": r}


def manual(mode: str, niche: str | None, topic: str | None, theme: str | None, fmt: str | None, seconds: float | None,
           post: str, trend: bool = False, links: list[str] | None = None, user_script: str | None = None,
           language: str | None = None, captions: str | None = None, voice: str | None = None,
           sheet_override: dict | None = None) -> dict:
    """Dashboard trigger. post = direct | verify. niche '' = default pool; trend=True = pick a viral news topic.
    fix-8: user_script (narrated as given), language en|ml, captions ml|en, voice male|female (Malayalam)."""
    settings = load_settings()
    kw = dict(mode=mode, niche_override=niche or None, topic=topic or None, theme=theme or None, fmt=fmt or None,
              seconds=seconds or None, post=post, manual=True, upload=True, record_history=True, source_links=links or None,
              user_script=user_script or None, language=language or None, captions=captions or None, voice=voice or None,
              sheet_override=sheet_override or None)
    if trend:
        import os
        os.environ["TREND_FORCE"] = "1"
    try:
        s = _retrying(kw, int(settings.get("retry", {}).get("attempts", 2)))
    except Exception as e:
        notify.error(f"Manual {mode}", e)
        raise
    return s
