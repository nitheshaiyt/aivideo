"""Operations jobs (run by GitHub Actions; all safe to re-run):

  health    - daily: YouTube OAuth refresh + channels.list (keeps the refresh token alive), Facebook token check,
              free-service checks (Pollinations, Edge-TTS, Wikipedia, Wikimedia Commons, Google Trends) -> Telegram
  stats     - views/likes/comments for every video (videos.list = 1 unit per 50 videos) -> data/analytics/stats.json,
              per-niche + top topics for the dashboard, view snapshots, learned best posting hours, daily Telegram report
  maintain  - hourly: verify videos went PUBLIC after publishAt (fix + alert), A/B title swaps, Facebook/Instagram
              follow-ups, clip backlog posting (quota permitting), cross-link series parts
  approve   - post a "verify before post" video from the private store; reject deletes it
"""
from __future__ import annotations

import logging
import os
import statistics
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from . import notify, quota, schedule, store
from .config import DATA_DIR, IST, OUTPUT_DIR, load_json, load_settings, now_ist, save_json, wiki_headers
from .history import load_history, load_index, record, save_history, save_index
from .uploaders import (facebook_enabled, facebook_keepalive, facebook_source_url, instagram_enabled, mock, update_video,
                        upload_all, upload_facebook, upload_instagram, video_status, youtube_enabled, youtube_keepalive)

log = logging.getLogger("shortsgen.ops")
AN = DATA_DIR / "analytics"


def _dt(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=IST)
    except (TypeError, ValueError):
        return None


def _live_time(v) -> datetime | None:
    return _dt(v.get("publish_at")) or _dt(v.get("date"))


# ------------------------------------------------------------------ health
def _ping(name, fn):
    t = datetime.now()
    try:
        ok, info = fn()
    except Exception as e:      # noqa: BLE001
        ok, info = False, str(e)[:200]
    return {"name": name, "ok": bool(ok), "info": info, "ms": int((datetime.now() - t).total_seconds() * 1000)}


def health(send: bool = True) -> dict:
    checks = []
    if youtube_enabled():
        checks.append(_ping("YouTube OAuth", lambda: (lambda r: (r["ok"], f"channel {r.get('channel')}, "
                                                                    f"{r.get('subscribers')} subs"))(youtube_keepalive())))
    else:
        checks.append({"name": "YouTube OAuth", "ok": False, "info": "secrets not set"})
    if facebook_enabled():
        def fb():
            r = facebook_keepalive()
            exp = r.get("expires_at")
            note = "never expires" if exp == 0 else (f"expires {datetime.fromtimestamp(exp, IST):%Y-%m-%d}" if exp else "")
            if exp and exp > 0 and exp - datetime.now().timestamp() < 7 * 86400:
                return False, "token expires within 7 days - renew it! " + note
            return r["ok"], (r.get("page") or "") + " " + note + (f" {r.get('error')}" if r.get("error") else "")
        checks.append(_ping("Facebook Page token", fb))
    if not mock():
        def llm_chain():
            from . import llm
            out = llm.complete('Reply with the word OK.', system="Answer briefly.", retries_per_provider=1)
            miss = llm.missing_keys()
            note = f"order {llm.provider_order()}; skipped: {dict(llm._DISABLED) or 'none'}"
            if miss:      # a missing key is a real problem: Pollinations alone is not reliable
                return False, note + "; MISSING secrets: " + ", ".join(f"{p.upper()}_API_KEY" for p in miss)
            return bool(out.strip()), note
        checks.append(_ping("LLM chain (Gemini -> Groq -> Pollinations)", llm_chain))
        if os.getenv("POLLINATIONS_TOKEN"):
            def poll_balance():      # read-only, costs nothing; the token is only used by the cartoon style
                r = requests.get("https://gen.pollinations.ai/account/balance", timeout=30,
                                 headers={"Authorization": f"Bearer {os.environ['POLLINATIONS_TOKEN']}"})
                if r.status_code in (401, 403) and "permission" in r.text.lower():
                    # fix-11: the key works for images but may not be allowed to read its balance - not a failure
                    return True, "balance not readable (key lacks the 'account:usage' permission) - info only"
                if not r.ok:
                    return False, f"HTTP {r.status_code} {r.text[:120]}"
                bal = r.json().get("balance")
                return (bal or 0) > 0, f"balance {bal} (used only by the 'AI cartoon subjects' style)"
            checks.append(_ping("Pollinations key (cartoon style)", poll_balance))
        checks.append(_ping("Wikipedia", lambda: (lambda r: (r.ok, r.status_code))(
            requests.get("https://en.wikipedia.org/api/rest_v1/page/summary/Octopus", timeout=30,
                         headers=wiki_headers("health")))))
        checks.append(_ping("Wikimedia Commons", lambda: (lambda r: (r.ok, r.status_code))(
            requests.get("https://commons.wikimedia.org/w/api.php?action=query&meta=siteinfo&format=json", timeout=30,
                         headers=wiki_headers("health")))))
        checks.append(_ping("Google Trends RSS", lambda: (lambda r: (r.ok, r.status_code))(
            requests.get("https://trends.google.com/trending/rss?geo=US", timeout=30))))

        def tts():
            from .tts import synthesize
            OUTPUT_DIR.mkdir(parents=True, exist_ok=True)   # fix-11: a fresh checkout has no output/ (ENOENT)
            r = synthesize("Health check.", OUTPUT_DIR / "health_tts.mp3", load_settings().get("voice", "en-US-BrianMultilingualNeural"), retries=2)
            return r["duration"] > 0.3, f"{r['duration']:.1f}s"
        checks.append(_ping("Edge TTS", tts))
    try:                                       # fix-8: were the scheduled long videos of the last 7 days made?
        checks.append(long_schedule_check())
    except Exception as e:
        log.warning("long schedule check failed: %s", e)
    checks.append({"name": "YouTube quota today", "ok": quota.remaining(load_settings()) > 2000,
                   "info": f"{quota.used()} / {quota.limit(load_settings())} units used (Pacific day {quota.pacific_now():%Y-%m-%d})"})
    rep = {"at": now_ist().isoformat(timespec="seconds"), "checks": checks, "ok": all(c["ok"] for c in checks
                                                                                      if c["name"] != "YouTube quota today")}
    save_json(AN / "health.json", rep)
    if send:
        icon = "\u2705" if rep["ok"] else "\u26A0\uFE0F"
        notify.send(f"{icon} <b>Daily health check</b>\n" + "\n".join(
            f"{'\u2705' if c['ok'] else '\u274C'} {notify.esc(c['name'])}: {notify.esc(c.get('info'))}" for c in checks),
            silent=rep["ok"])
    return rep


def long_schedule_check(now: datetime | None = None, days: int = 7) -> dict:
    """Long-video days of the last `days` days (not today) whose slot was never done (missed / failed)."""
    from datetime import timedelta as _td
    now = now or now_ist()
    settings = load_settings()
    missed, due = [], 0
    for k in range(1, days + 1):
        d = (now - _td(days=k)).date()
        c = schedule.cfg(settings, datetime.combine(d, datetime.min.time(), IST).replace(hour=12))
        if d.weekday() not in c["long_days"]:
            continue
        due += 1
        if not schedule.slot_done({"date": d.isoformat(), "slot": "long"}):
            missed.append(d.strftime("%a %d %b"))
    try:
        from .control import automation_enabled
        auto = automation_enabled(now)
    except Exception:
        auto = True
    info = f"{due - len(missed)}/{due} long videos made in the last {days} days"
    if missed:
        info += " - MISSED: " + ", ".join(missed) + ("" if auto else " (automation is OFF)")
    return {"name": "Scheduled long videos", "ok": not missed or not auto, "info": info, "missed": missed}


# ------------------------------------------------------------------ stats + best times
def stats(send: bool = True) -> dict:
    idx = load_index()
    ids = [v["youtube_id"] for v in idx if v.get("youtube_id")]
    st = video_status(ids) if ids and youtube_enabled() else {}
    now = datetime.now(timezone.utc)
    snaps = load_json(AN / "snapshots.json", {}) or {}
    rows = []
    for v in idx:
        s = st.get(v.get("youtube_id"), {})
        if v.get("youtube_id") and s:
            snaps.setdefault(v["youtube_id"], []).append([now.isoformat(timespec="minutes"), s.get("viewCount", 0)])
            snaps[v["youtube_id"]] = snaps[v["youtube_id"]][-200:]
        rows.append({"id": v.get("youtube_id"), "title": s.get("title") or v.get("title"), "niche": v.get("niche"),
                     "mode": v.get("mode"), "format": v.get("format"), "topic": v.get("topic"),
                     "published": (v.get("publish_at") or v.get("date")), "privacy": s.get("privacyStatus"),
                     "views": s.get("viewCount", 0), "likes": s.get("likeCount", 0), "comments": s.get("commentCount", 0)})
    by_niche: dict = {}
    for r in rows:
        n = by_niche.setdefault(r["niche"] or "?", {"videos": 0, "views": 0, "likes": 0, "comments": 0})
        n["videos"] += 1
        for k in ("views", "likes", "comments"):
            n[k] += r[k] or 0
    top = sorted([r for r in rows if r["id"]], key=lambda r: -(r["views"] or 0))[:15]
    out = {"at": now_ist().isoformat(timespec="minutes"), "videos": rows, "by_niche": by_niche, "top": top,
           "totals": {k: sum(r[k] or 0 for r in rows) for k in ("views", "likes", "comments")}, "count": len(rows),
           "by_format": _group(rows, "format")}
    save_json(AN / "stats.json", out)
    save_json(AN / "snapshots.json", snaps)
    learn_best_times(idx, st)
    if send:
        y = _yesterday_gain(snaps)
        lines = [f"\U0001F4CA <b>Daily stats</b> - {out['count']} videos, {out['totals']['views']:,} views, "
                 f"{out['totals']['likes']:,} likes" + (f" (+{y:,} views in 24 h)" if y is not None else "")]
        for r in top[:5]:
            lines.append(f"\u2022 {r['views']:,} \U0001F441 {notify.esc(r['title'])[:70]}")
        for n, d in sorted(by_niche.items(), key=lambda x: -x[1]["views"])[:5]:
            lines.append(f"\U0001F3F7 {notify.esc(n)}: {d['views']:,} views / {d['videos']} videos")
        notify.send("\n".join(lines), silent=True)
    return out


def _group(rows, key):
    g: dict = {}
    for r in rows:
        x = g.setdefault(r.get(key) or "standard", {"videos": 0, "views": 0})
        x["videos"] += 1
        x["views"] += r["views"] or 0
    return g


def _yesterday_gain(snaps) -> int | None:
    cut = datetime.now(timezone.utc) - timedelta(hours=24)
    gain, any_ = 0, False
    for pts in snaps.values():
        old = [p for p in pts if _dt(p[0]) and _dt(p[0]) <= cut]
        if old and pts:
            gain += pts[-1][1] - old[-1][1]
            any_ = True
    return gain if any_ else None


def learn_best_times(idx: list[dict], st: dict) -> dict:
    """Score each IST publish hour by views relative to the median of its mode (videos older than 24 h).
    Scheduler weights the random minute inside each window by these scores (exploration kept: min weight 0.5)."""
    res: dict = {}
    for mode in ("short", "long"):
        vids = [(v, st.get(v.get("youtube_id"), {}).get("viewCount")) for v in idx if v.get("mode") == mode]
        vids = [(v, n) for v, n in vids if n is not None and _live_time(v) and
                datetime.now(timezone.utc) - _live_time(v) > timedelta(hours=24)]
        if len(vids) < 6:
            continue
        med = statistics.median([n for _, n in vids]) or 1
        hours: dict = {}
        for v, n in vids:
            hours.setdefault(_live_time(v).astimezone(IST).hour, []).append(n / med)
        res[mode] = {str(h): round(statistics.mean(x), 3) for h, x in sorted(hours.items())}
        res[mode + "_samples"] = len(vids)
    if res:
        save_json(AN / "best_times.json", {**res, "updated": now_ist().isoformat(timespec="minutes")})
    return res


# ------------------------------------------------------------------ maintenance
def verify_public(settings) -> list[dict]:
    """After publishAt (+20 min) every video must be public; if not, set it public and alert."""
    idx = load_index()
    due = [v for v in idx if v.get("youtube_id") and not v.get("verified") and _live_time(v) and
           datetime.now(timezone.utc) >= _live_time(v) + timedelta(minutes=20)]
    if not due or not youtube_enabled():
        return []
    st = video_status([v["youtube_id"] for v in due])
    out = []
    for v in due:
        s = st.get(v["youtube_id"])
        if not s:
            notify.send(f"\u26A0\uFE0F YouTube video not found: {notify.esc(v.get('title'))} ({v['youtube_id']}) - deleted or rejected?")
            v["verified"] = "missing"
            continue
        if s.get("privacyStatus") == "public" and s.get("uploadStatus") in ("processed", "uploaded", None):
            v["verified"] = True
            v.setdefault("public_at", now_ist().isoformat(timespec="minutes"))
            continue
        fixed = False
        if s.get("uploadStatus") in ("rejected", "failed") or s.get("rejectionReason"):
            msg = f"rejected/failed: {s.get('rejectionReason') or s.get('uploadStatus')}"
        else:
            try:
                update_video(v["youtube_id"], status={"privacyStatus": "public"}, settings=settings, priority="critical")
                after = video_status([v["youtube_id"]]).get(v["youtube_id"], {})
                fixed = after.get("privacyStatus") == "public"
                msg = "was " + str(s.get("privacyStatus")) + (" -> set to PUBLIC" if fixed else " -> still not public")
            except Exception as e:
                msg = f"was {s.get('privacyStatus')}; making it public failed: {e}"
        if not fixed and "still not public" in msg:
            msg += (" (an unverified API project's uploads stay private until Google's API audit is approved - "
                    "see README 'YouTube API audit')")
        v["verified"] = True if fixed else "failed"
        if fixed:
            v.setdefault("public_at", now_ist().isoformat(timespec="minutes"))
        out.append({"id": v["youtube_id"], "title": v.get("title"), "result": msg})
        notify.send(f"{'\U0001F527' if fixed else '\u274C'} <b>Visibility check</b>: {notify.esc(v.get('title'))}\n"
                    f"https://youtu.be/{v['youtube_id']} {notify.esc(msg)}")
    save_index(idx)
    return out


# ------------------------------------------------------------------ after a video is public: log channel + playlists
def _kind_label(v: dict) -> str:
    if v.get("headsup") or v.get("mode") == "clip":
        return "Heads-up Short" if v.get("headsup") else "Short (clip)"
    return "Long video" if v.get("mode") == "long" else "Short"


def _ist_label(ts: str | None) -> str:
    try:
        t = datetime.fromisoformat(str(ts))
        t = (t if t.tzinfo else t.replace(tzinfo=timezone(timedelta(hours=5, minutes=30)))).astimezone(
            timezone(timedelta(hours=5, minutes=30)))
        return t.strftime("%a %d %b %Y, %I:%M %p IST")
    except Exception:
        return str(ts or "?")


def log_public(settings) -> list[dict]:
    """Item 6: one message per video in the PRIVATE log channel (TELEGRAM_LOG_CHAT_ID) once it is public."""
    chat = os.getenv("TELEGRAM_LOG_CHAT_ID", "").strip()
    idx = load_index()
    todo = [v for v in idx if v.get("log_pending") and v.get("verified") is True and v.get("youtube_id")]
    if not todo:
        return []
    if not chat:
        log.info("TELEGRAM_LOG_CHAT_ID is not set - skipping the log channel (harmless; add the secret to enable it)")
    out = []
    for v in todo:
        if chat:
            pl = ", ".join(v.get("playlists") or []) or "-"
            text = (f"\U0001F7E2 <b>{_kind_label(v)} is public</b>\n<b>{notify.esc(v.get('title'))}</b>\n"
                    f"https://youtu.be/{v['youtube_id']}\n"
                    f"\U0001F552 Went public: {_ist_label(v.get('publish_at') or v.get('public_at'))}\n"
                    f"\U0001F4C2 {notify.esc(v.get('niche') or '')}"
                    + (f" \u00B7 {notify.esc(v.get('category'))}" if v.get("category") else "")
                    + (f" \u00B7 {notify.esc(v.get('format'))}" if v.get("format") else "")
                    + (f" \u00B7 {float(v.get('duration')):.0f}s" if v.get("duration") else "")
                    + (f"\n\U0001F517 Full video: https://youtu.be/{v['parent']}" if v.get("parent") else "")
                    + (f"\n\U0001F4FA Facebook: {v['facebook_id']}" if v.get("facebook_id") else "")
                    + f"\n\U0001F4CB Playlists: {notify.esc(pl)}")
            try:
                r = notify._api("sendMessage", {"chat_id": chat, "text": text[:4000], "parse_mode": "HTML",
                                                "disable_web_page_preview": "false"})
                if not (r and r.get("ok")):
                    raise RuntimeError(str((r or {}).get("description") or "no reply"))
            except Exception as e:                   # wrong id / bot not admin: retry twice, then give up (no loop)
                v["log_tries"] = int(v.get("log_tries", 0)) + 1
                log.warning("log channel post failed (%d/3): %s", v["log_tries"], e)
                if v["log_tries"] < 3:
                    continue
        v.pop("log_pending", None)
        v.pop("log_tries", None)
        out.append({"id": v["youtube_id"]})
    save_index(idx)
    return out


PLAYLISTS = AN / "playlists.json"


def _playlist_titles(v: dict, settings) -> list[str]:
    cfg = settings.get("playlists", {}) or {}
    names = []
    if cfg.get("by_type", True):
        names.append(cfg.get("long_title", "Full Videos") if v.get("mode") == "long" else cfg.get("shorts_title", "Shorts"))
    if cfg.get("by_category", True) and v.get("category"):
        names.append(str(v["category"])[:140])
    if cfg.get("by_series", True) and v.get("series"):
        names.append(f"Series: {v['series']}"[:140])
    return names


def _playlist_id(title: str, settings, cache: dict) -> str | None:
    if title in cache:
        return cache[title]
    from .uploaders import mock, yt_client
    if mock():
        cache[title] = "PLMOCK" + str(abs(hash(title)) % 10 ** 8)
        return cache[title]
    yt = yt_client()
    if not cache.get("_listed") and quota.can(settings, "playlists.list", priority="low"):
        tok = None
        for _ in range(4):                           # adopt playlists that already exist (no duplicates)
            r = yt.playlists().list(part="snippet", mine=True, maxResults=50, pageToken=tok).execute()
            quota.spend("playlists.list")
            for p in r.get("items", []):
                cache.setdefault(p["snippet"]["title"], p["id"])
            tok = r.get("nextPageToken")
            if not tok:
                break
        cache["_listed"] = True
        if title in cache:
            return cache[title]
    if not quota.can(settings, "playlists.insert", priority="low"):
        return None
    cfg = settings.get("playlists", {}) or {}
    r = yt.playlists().insert(part="snippet,status", body={
        "snippet": {"title": title, "description": cfg.get("description", "Auto-updated: every new video lands here.")},
        "status": {"privacyStatus": cfg.get("privacy", "public")}}).execute()
    quota.spend("playlists.insert", note=title)
    cache[title] = r["id"]
    return r["id"]


def playlists_add(settings) -> list[dict]:
    """Item 7: auto-create playlists (by type, discovery category, series) and add each video once it is public.
    Needs the youtube.force-ssl scope (same as comments). 50 units per add, low priority (never blocks uploads)."""
    cfg = settings.get("playlists", {}) or {}
    idx = load_index()
    todo = [v for v in idx if v.get("playlist_pending") and v.get("verified") is True and v.get("youtube_id")]
    if not todo:
        return []
    if not cfg.get("enabled", True) or not youtube_enabled():
        for v in todo:
            v.pop("playlist_pending", None)
        save_index(idx)
        return []
    cache = load_json(PLAYLISTS, {}) or {}
    out = []
    from .uploaders import mock, yt_client
    for v in todo:
        done = set(v.get("playlists") or [])
        ok = True
        for title in _playlist_titles(v, settings):
            if title in done:
                continue
            try:
                pid = _playlist_id(title, settings, cache)
                if not pid or not quota.can(settings, "playlistItems.insert", priority="low"):
                    ok = False
                    break
                if not mock():
                    yt_client().playlistItems().insert(part="snippet", body={"snippet": {
                        "playlistId": pid, "resourceId": {"kind": "youtube#video", "videoId": v["youtube_id"]}}}).execute()
                quota.spend("playlistItems.insert", note=title)
                done.add(title)
            except Exception as e:
                from .uploaders import is_permission_error
                if is_permission_error(e):
                    notify.once("yt_playlist_scope", "\u26A0\uFE0F YouTube refused a playlist change (403). Re-run "
                                "<code>python get_youtube_token.py</code> (youtube.force-ssl scope) and update "
                                "YOUTUBE_REFRESH_TOKEN. Videos keep waiting for their playlists.", every_days=7)
                log.warning("playlist %r for %s failed: %s", title, v["youtube_id"], e)
                ok = False
                break
        v["playlists"] = sorted(done)
        if ok:
            v.pop("playlist_pending", None)
            out.append({"id": v["youtube_id"], "playlists": v["playlists"]})
    save_json(PLAYLISTS, cache)
    save_index(idx)
    return out


def post_pending_comments(settings) -> list[dict]:
    """First comments of scheduled/private uploads (YouTube answers 403 on private videos): post them once the video
    is public. A 403 on a PUBLIC video means the refresh token lacks the youtube.force-ssl scope -> one alert."""
    from .uploaders import is_permission_error, pending_comments, post_comment
    items = pending_comments()
    if not items or not youtube_enabled():
        return []
    st = video_status([it["video_id"] for it in items])
    out = []
    for it in items:
        path = Path(it.pop("_path"))
        s = st.get(it["video_id"])
        if s is None:                                   # deleted / rejected video: nothing to comment on
            path.unlink(missing_ok=True)
            continue
        if s.get("privacyStatus") != "public":
            continue
        if not quota.can(settings, "commentThreads.insert", priority="low"):
            break
        try:
            cid = post_comment(it["video_id"], it["text"])
            path.unlink(missing_ok=True)
            out.append({"id": it["video_id"], "comment_id": cid})
        except Exception as e:
            it["tries"] = int(it.get("tries", 0)) + 1
            out.append({"id": it["video_id"], "error": str(e)[:200]})
            if is_permission_error(e):
                notify.once("yt_comment_scope",
                            "⚠️ YouTube refused the first comment on a PUBLIC video (403). The refresh token "
                            "is missing the <b>youtube.force-ssl</b> permission: run <code>python get_youtube_token.py</code> "
                            "again (it asks for upload + force-ssl + analytics) and update the YOUTUBE_REFRESH_TOKEN "
                            "secret. Comments keep waiting until then.", every_days=7)
            if it["tries"] >= 24 * 7:                   # a week of hourly tries: give up on this one
                path.unlink(missing_ok=True)
            else:
                save_json(path, it)
    return out


def ab_titles(settings) -> list[dict]:
    """A/B title test by view velocity (the Data/Analytics APIs do not expose impressions CTR):
    window A = first N hours with the original title, then swap to B for N hours, keep the title with the higher
    views/hour (B's window is discounted by `decay` because early hours are naturally stronger)."""
    cfg = settings.get("ab_test", {})
    if not cfg.get("enabled", True) or not youtube_enabled():
        return []
    n_h = float(cfg.get("hours", 6))
    decay = float(cfg.get("decay", 0.8))
    state = load_json(AN / "ab.json", {}) or {}
    idx = load_index()
    out = []
    now = datetime.now(timezone.utc)
    cands = [v for v in idx if v.get("youtube_id") and v.get("ab_titles") and v.get("verified") is True and
             state.get(v["youtube_id"], {}).get("phase") != "done"]
    if not cands:
        return []
    st = video_status([v["youtube_id"] for v in cands])
    for v in cands:
        vid, s = v["youtube_id"], st.get(v["youtube_id"], {})
        live = _live_time(v)
        rec = state.setdefault(vid, {"phase": "A", "title_a": s.get("title") or v["title"], "title_b": v["ab_titles"][0]})
        views = s.get("viewCount", 0)
        if rec["phase"] == "A" and now >= live + timedelta(hours=n_h):
            if not quota.can(settings, "videos.update", "videos.list", priority="low"):
                continue
            rec.update(views_a=views, rate_a=views / n_h, swapped_at=now.isoformat())
            b = rec["title_b"] + (" #Shorts" if v.get("mode") in ("short", "clip") and "#shorts" not in rec["title_b"].lower() else "")
            update_video(vid, snippet={"title": b[:100]}, settings=settings, priority="low")
            rec["phase"] = "B"
            out.append({"id": vid, "swap": "A->B", "rate_a": round(rec["rate_a"], 1)})
        elif rec["phase"] == "B" and now >= _dt(rec["swapped_at"]) + timedelta(hours=n_h):
            rate_b = (views - rec["views_a"]) / n_h
            rec["rate_b"] = rate_b
            win = "B" if rate_b >= rec["rate_a"] * decay else "A"
            if win == "A":
                if not quota.can(settings, "videos.update", "videos.list", priority="low"):
                    continue
                update_video(vid, snippet={"title": rec["title_a"][:100]}, settings=settings, priority="low")
            rec.update(phase="done", winner=win)
            out.append({"id": vid, "winner": win, "rate_a": round(rec["rate_a"], 1), "rate_b": round(rate_b, 1)})
            notify.send(f"\U0001F9EA A/B title result for https://youtu.be/{vid}\nA: {notify.esc(rec['title_a'])} "
                        f"({rec['rate_a']:.1f} views/h)\nB: {notify.esc(rec['title_b'])} ({rate_b:.1f} views/h, x{decay} adj.)\n"
                        f"Kept: <b>{win}</b>", silent=True)
    save_json(AN / "ab.json", state)
    return out


def followups(settings) -> list[dict]:
    """Facebook posts whose scheduling was refused + Instagram Reels, posted once their publish time arrives."""
    out = []
    try:
        items = store.list_items("followup")
    except Exception as e:
        log.warning("store unavailable: %s", e)
        return out
    now = datetime.now(timezone.utc)
    for it in items:
        at = _dt(it.get("publish_at"))
        if at and now < at:
            continue
        files = store.download(it, OUTPUT_DIR / "followups" / it["id"])
        video = next((f for f in files if f.suffix == ".mp4"), None)
        res = {}
        fb_id = it.get("facebook_id")
        if "facebook" in it.get("platforms", []) and facebook_enabled() and video:
            try:
                r = upload_facebook(video, it["meta"], it.get("duration", 60), it.get("mode", "short"))
                fb_id = r["id"]
                res["facebook"] = r
            except Exception as e:
                res["facebook_error"] = str(e)[:300]
        if "instagram" in it.get("platforms", []) and instagram_enabled() and fb_id:
            try:
                url = facebook_source_url(fb_id)
                if url:
                    res["instagram"] = upload_instagram(url, it["meta"])
            except Exception as e:
                res["instagram_error"] = str(e)[:300]
        if not any(k.endswith("_error") for k in res):
            store.delete(it)
        else:
            notify.send(f"\u26A0\uFE0F Follow-up post problem: {notify.esc(it['meta'].get('plain_title'))}\n{notify.esc(res)}")
        out.append({"id": it["id"], **res})
    return out


def _parent_video(it: dict) -> dict | None:
    """The long video a clip/heads-up belongs to, once it has a YouTube id (direct, scheduled or approved later)."""
    for v in reversed(load_index()):
        if not v.get("youtube_id"):
            continue
        if (it.get("parent_item") and v.get("item_id") == it.get("parent_item")) or v.get("title") == it.get("parent_title"):
            return v
    return None


def post_headsups(settings, now: datetime | None = None) -> list[dict]:
    """Item 1: heads-up Short #1 is uploaded on Day 2 and goes public on Day 4; #2 is uploaded on Day 3 and goes
    public on Day 7 (Day 1 = the long video's publish day). Uploaded PRIVATE with publishAt like every Short."""
    hcfg = settings.get("headsup", {}) or {}
    if not hcfg.get("enabled", True):
        return []
    try:
        from .control import automation_enabled
        if not automation_enabled(now):
            log.info("automation OFF - heads-up Shorts wait")
            return []
    except Exception:
        pass
    try:
        items = sorted(store.list_items("headsup"), key=lambda x: (x.get("created", ""), x.get("n", 0)))
    except Exception as e:
        log.warning("store unavailable: %s", e)
        return []
    now = now or now_ist()
    hh, mm = (hcfg.get("publish_time") or "21:30").split(":")
    out = []
    for it in items:
        pv = _parent_video(it) if not it.get("parent_youtube_id") else {"youtube_id": it["parent_youtube_id"],
                                                                        "publish_at": None}
        if not pv:
            continue                                        # long video not posted/approved yet
        base = it.get("base_date") or str(pv.get("publish_at") or pv.get("date") or now.date().isoformat())[:10]
        try:
            d1 = datetime.fromisoformat(base).date()
        except ValueError:
            d1 = now.date()
        upload_day = d1 + timedelta(days=int(it.get("upload_after_days", 1)))
        if now.date() < upload_day:
            continue
        pub = datetime.combine(d1 + timedelta(days=int(it.get("publish_after_days", 3))),
                               datetime.min.time(), now.tzinfo).replace(hour=int(hh), minute=int(mm))
        if pub < now + timedelta(minutes=45):                   # late upload (job missed): publish soon instead
            pub = (now + timedelta(minutes=60)).replace(second=0, microsecond=0)
        need = quota.COST["videos.insert"] + quota.COST["commentThreads.insert"]
        if quota.remaining(settings) - need < int(settings.get("quota", {}).get("reserve_units", 300)):
            log.info("heads-up: not enough quota now, retrying next run")
            break
        try:
            out.append(_post_stored(it, "headsup", settings, publish_at=pub.isoformat(timespec="minutes"),
                                    priority="scheduled"))
        except Exception as e:
            log.error("heads-up %s failed: %s", it.get("id"), e)
            notify.error("heads-up Short", e)
    return out


def post_clips(settings, force: bool = False) -> list[dict]:
    """Post backlog clips while the quota allows, keeping the units the remaining scheduled slots of this Pacific
    day still need. Clips go public at the next free clip time (settings.schedule.clip_times, IST)."""
    from .schedule import remaining_scheduled_units
    out = []
    try:
        items = sorted(store.list_items("clip"), key=lambda x: x.get("created", ""))
    except Exception as e:
        log.warning("store unavailable: %s", e)
        return out
    per_day = int(settings.get("clips", {}).get("max_per_day", 1))
    for it in items:
        taken = {v.get("publish_at") for v in load_index() if v.get("mode") == "clip" and v.get("publish_at")}
        at = _next_clip_time(settings, taken)
        day = (at or now_ist().isoformat())[:10]
        on_day = sum(1 for v in load_index() if v.get("mode") == "clip"
                     and str(v.get("publish_at") or v.get("date", ""))[:10] == day)
        if not force and on_day >= per_day:
            break
        need = quota.COST["videos.insert"] + quota.COST["commentThreads.insert"]
        if not force and quota.remaining(settings) - need < remaining_scheduled_units(settings) + int(
                settings.get("quota", {}).get("reserve_units", 300)):
            log.info("clip backlog: not enough quota today (%d left, %d reserved for scheduled slots)",
                     quota.remaining(settings), remaining_scheduled_units(settings))
            break
        out.append(_post_stored(it, "clip", settings, publish_at=at))
    return out


def _next_clip_time(settings, taken: set | None = None) -> str | None:
    """Next clip publish time (IST) at least 30 min ahead that no other clip already uses."""
    times = settings.get("schedule", {}).get("clip_times") or []
    now = now_ist()
    for d in range(0, 7):
        for t in times:
            h, m = map(int, t.split(":"))
            at = (now + timedelta(days=d)).replace(hour=h, minute=m, second=0, microsecond=0)
            if at > now + timedelta(minutes=30) and at.isoformat() not in (taken or set()):
                return at.isoformat()
    return None


def _post_stored(it: dict, kind: str, settings, publish_at: str | None = None, priority: str = "low") -> dict:
    files = store.download(it, OUTPUT_DIR / kind / it["id"])
    video = next((f for f in files if f.suffix == ".mp4"), None)
    thumb = next((f for f in files if f.suffix == ".png"), None)
    meta = it["meta"]
    pid = meta.get("parent_youtube_id") or it.get("parent_youtube_id")
    if kind in ("clip", "headsup") and not pid:     # long video id may only be known now (approved later)
        pv = _parent_video(it)
        if pv:
            pid = pv["youtube_id"]
            meta["description"] = meta["description"].replace("Full video on the channel:",
                                                              f"Full video: https://youtu.be/{pid} -").replace(
                "FULL VIDEO: on the channel (link added when it is live)", f"FULL VIDEO: https://youtu.be/{pid}")
            meta["first_comment"] = f"\U0001F3AC Full video: https://youtu.be/{pid}"
            meta["parent_youtube_id"] = pid
    mode = it.get("mode", "short")
    res = upload_all(video, meta, it.get("duration", 60), mode, settings, publish_at=publish_at or it.get("publish_at"),
                     thumbnail=thumb if mode != "clip" else None, comment=meta.get("first_comment"), priority=priority)
    ok = isinstance(res.get("youtube"), dict) and res["youtube"].get("id")
    if ok or (not youtube_enabled() and res.get("facebook")):
        entry = {**(it.get("history") or {}), "title": it.get("title") or meta.get("plain_title"),
                 "topic": (it.get("history") or {}).get("topic") or it.get("title"), "mode": mode,
                 "niche": it.get("niche"), "publish_at": publish_at or it.get("publish_at"), "parent": pid}
        for p in ("youtube", "facebook"):
            if isinstance(res.get(p), dict) and res[p].get("id"):
                entry[f"{p}_id"] = res[p]["id"]
        if entry.get("youtube_id"):
            entry["log_pending"] = entry["playlist_pending"] = True
            if kind == "headsup":
                entry["headsup"] = it.get("n") or True
        h = load_history(it.get("niche") or "Interesting Facts Mix")
        h["videos"] = [v for v in h["videos"] if v.get("pending") != it["id"]]
        save_history(it.get("niche") or "Interesting Facts Mix", h)
        record(it.get("niche") or "Interesting Facts Mix", h, {k: v for k, v in entry.items() if v is not None and k != "pending"})
        store.delete(it)
        yt = res.get("youtube") or {}
        fb = res.get("facebook") or {}
        fb_line = (f"\n\U0001F4FA Facebook: {fb['type']} {fb['id']}" if isinstance(fb, dict) and fb.get("id") else
                   f"\n\u26A0\uFE0F Facebook: not posted - {notify.esc(str(res.get('facebook_error') or res.get('facebook_skipped'))[:300])}"
                   if (res.get("facebook_error") or res.get("facebook_skipped")) else "")
        notify.send(f"\u2705 Posted {kind}: <b>{notify.esc(entry['title'])}</b>\n{yt.get('url', '')}" +
                    (f" (public at {str(publish_at)[:16].replace('T', ' ')} IST)" if publish_at else "") + fb_line)
    else:
        notify.send(f"\u274C Posting {kind} failed: {notify.esc(it.get('title'))}\n{notify.esc(res)}")
    return {"id": it["id"], "result": res}


def crosslink_series(settings) -> list[dict]:
    """When Part N+1 is live, add its link to Part N's description (50 units, low priority)."""
    idx = load_index()
    out = []
    by: dict = {}
    for v in idx:
        if v.get("series") and v.get("youtube_id") and v.get("verified") is True:
            by.setdefault(v["series"], []).append(v)
    for ser, parts in by.items():
        parts.sort(key=lambda v: v.get("part") or 0)
        for a, b in zip(parts, parts[1:]):
            if a.get("linked_next") or not quota.can(settings, "videos.update", "videos.list", priority="low"):
                continue
            try:
                if not mock():
                    from .uploaders import yt_client
                    cur = yt_client().videos().list(part="snippet", id=a["youtube_id"]).execute()["items"][0]["snippet"]
                    quota.spend("videos.list")
                    desc = f"\u25B6 Next: Part {b.get('part')} - https://youtu.be/{b['youtube_id']}\n\n" + cur.get("description", "")
                else:
                    desc = f"\u25B6 Next: Part {b.get('part')} - https://youtu.be/{b['youtube_id']}"
                update_video(a["youtube_id"], snippet={"description": desc[:4990]}, settings=settings, priority="low")
                a["linked_next"] = True
                out.append({"series": ser, "part": a.get("part")})
            except Exception as e:
                log.warning("series cross-link failed: %s", e)
    save_index(idx)
    return out


def maintain() -> dict:
    s = load_settings()
    rep = {}
    for name, fn in (("verify_public", verify_public), ("playlists", playlists_add), ("log_channel", log_public),
                     ("comments", post_pending_comments), ("headsup", post_headsups),
                     ("ab_titles", ab_titles),
                     ("followups", followups),
                     ("clips", post_clips), ("series", crosslink_series)):
        try:
            rep[name] = fn(s)
        except Exception as e:     # one failing job must not stop the others
            log.exception("%s failed", name)
            rep[name] = {"error": str(e)[:300]}
            notify.error(f"maintenance/{name}", e)
    save_json(AN / "maintenance.json", {"at": now_ist().isoformat(timespec="minutes"), **rep})
    return rep


# ------------------------------------------------------------------ approvals
def approvals() -> list[dict]:
    return store.list_items("approval")


def approve(item_id: str, publish_at: str | None = None) -> dict:
    it = store.get("approval", item_id)
    if not it:
        raise SystemExit(f"no pending approval {item_id}")
    return _post_stored(it, "approval", load_settings(), publish_at=publish_at, priority="normal")


def reject(item_id: str) -> None:
    it = store.get("approval", item_id)
    if it:
        store.delete(it)
        n = it.get("niche") or "Interesting Facts Mix"
        h = load_history(n)
        h["videos"] = [v for v in h["videos"] if v.get("pending") != item_id]   # free the topic again
        save_history(n, h)
        notify.send(f"\U0001F5D1 Rejected: {notify.esc(it.get('title'))}")
        try:                                        # its heads-up Shorts go too
            for hu in store.list_items("headsup"):
                if hu.get("parent_item") == item_id:
                    store.delete(hu)
        except Exception as e:
            log.warning("could not remove heads-up Shorts of %s: %s", item_id, e)
