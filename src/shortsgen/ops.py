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

from . import notify, quota, store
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
            r = synthesize("Health check.", OUTPUT_DIR / "health_tts.mp3", "en-US-AndrewNeural", retries=2)
            return r["duration"] > 0.3, f"{r['duration']:.1f}s"
        checks.append(_ping("Edge TTS", tts))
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
        out.append({"id": v["youtube_id"], "title": v.get("title"), "result": msg})
        notify.send(f"{'\U0001F527' if fixed else '\u274C'} <b>Visibility check</b>: {notify.esc(v.get('title'))}\n"
                    f"https://youtu.be/{v['youtube_id']} {notify.esc(msg)}")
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
    if kind == "clip" and not pid:     # long video id may only be known now (approved later) - look it up
        pv = next((v for v in reversed(load_index()) if v.get("title") == it.get("parent_title") and v.get("youtube_id")), None)
        if pv:
            pid = pv["youtube_id"]
            meta["description"] = meta["description"].replace("Full video on the channel:",
                                                              f"Full video: https://youtu.be/{pid} -")
            meta["first_comment"] = f"\U0001F3AC The full story: https://youtu.be/{pid}"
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
        h = load_history(it.get("niche") or "Interesting Facts Mix")
        h["videos"] = [v for v in h["videos"] if v.get("pending") != it["id"]]
        save_history(it.get("niche") or "Interesting Facts Mix", h)
        record(it.get("niche") or "Interesting Facts Mix", h, {k: v for k, v in entry.items() if v is not None and k != "pending"})
        store.delete(it)
        yt = res.get("youtube") or {}
        notify.send(f"\u2705 Posted {kind}: <b>{notify.esc(entry['title'])}</b>\n{yt.get('url', '')}" +
                    (f" (public at {str(publish_at)[:16].replace('T', ' ')} IST)" if publish_at else ""))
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
    for name, fn in (("verify_public", verify_public), ("comments", post_pending_comments), ("ab_titles", ab_titles),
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
