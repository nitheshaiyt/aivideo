"""Uploaders. Each one disables itself when its secrets are missing.

YouTube   : YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN (scopes: youtube.upload, youtube.force-ssl,
            yt-analytics.readonly - see get_youtube_token.py)
Facebook  : FB_PAGE_ID, FB_PAGE_TOKEN (Page Reels <= 90 s, else normal Page video)
Instagram : IG_USER_ID + FB_PAGE_TOKEN (or IG_ACCESS_TOKEN); needs a public video URL (the Facebook-hosted copy)

UPLOAD_MOCK=1 replaces every network call with a recorder (output/mock_uploads.json) - used by tests / dry runs.

What the upload sets on YouTube: title, description (with hashtags, sources, credits, AI disclosure), tags,
category, language, privacy (private + status.publishAt when scheduled, else public), selfDeclaredMadeForKids=false,
containsSyntheticMedia=true ("altered or synthetic content" = Yes), custom thumbnail (thumbnails.set), first comment.
"""
from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

from . import quota
from .config import DATA_DIR, load_json, save_json

log = logging.getLogger("shortsgen.upload")
GRAPH = f"https://graph.facebook.com/{os.getenv('FB_GRAPH_VERSION', 'v23.0')}"
SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.force-ssl",
          "https://www.googleapis.com/auth/yt-analytics.readonly"]


def mock() -> bool:
    return os.getenv("UPLOAD_MOCK", "").lower() in ("1", "true", "yes")


def _mock_log(kind: str, **kw) -> dict:
    from .config import OUTPUT_DIR
    p = OUTPUT_DIR / "mock_uploads.json"
    data = json.loads(p.read_text()) if p.exists() else []
    rid = f"MOCK{len(data) + 1:04d}"
    data.append({"id": rid, "kind": kind, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **kw})
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2, default=str))
    log.info("[mock] %s -> %s", kind, rid)
    return {"id": rid}


def retry(fn, what: str, tries: int = 4, base: float = 4.0):
    """Retry transient failures (network, 5xx, 429) with exponential backoff; 4xx client errors fail fast."""
    last = None
    for i in range(tries):
        try:
            return fn()
        except Exception as e:     # noqa: BLE001
            last = e
            code = getattr(getattr(e, "resp", None), "status", None) or getattr(getattr(e, "response", None), "status_code", None)
            if code and 400 <= int(code) < 500 and int(code) not in (408, 429):
                raise
            log.warning("%s failed (%s), retry %d/%d", what, str(e)[:200], i + 1, tries)
            time.sleep(base * (2 ** i))
    raise last


# ------------------------------------------------------------------ YouTube
def youtube_enabled() -> bool:
    return mock() or all(os.getenv(k) for k in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"))


def yt_credentials():
    from google.oauth2.credentials import Credentials
    return Credentials(None, refresh_token=os.environ["YOUTUBE_REFRESH_TOKEN"],
                       client_id=os.environ["YOUTUBE_CLIENT_ID"], client_secret=os.environ["YOUTUBE_CLIENT_SECRET"],
                       token_uri="https://oauth2.googleapis.com/token", scopes=SCOPES)


def yt_client(api: str = "youtube", version: str = "v3"):
    from googleapiclient.discovery import build
    return build(api, version, credentials=yt_credentials(), cache_discovery=False)


def _rfc3339(dt_iso: str) -> str:
    return datetime.fromisoformat(dt_iso).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def youtube_body(meta: dict, settings: dict, publish_at: str | None) -> dict:
    ycfg = settings.get("youtube", {})
    status = {"privacyStatus": ycfg.get("privacy", "public"),
              "selfDeclaredMadeForKids": bool(ycfg.get("made_for_kids", False)),
              "embeddable": True, "publicStatsViewable": True}
    syn = ycfg.get("contains_synthetic_media", True)
    status["containsSyntheticMedia"] = bool(syn is True or syn == "true" or (syn == "auto" and meta.get("synthetic")))
    if publish_at and datetime.fromisoformat(publish_at) > datetime.now(timezone.utc).astimezone():
        status["privacyStatus"] = "private"          # required for publishAt; YouTube flips it to public on time
        status["publishAt"] = _rfc3339(publish_at)
    return {
        "snippet": {"title": meta["title"][:100], "description": meta["description"][:4990], "tags": meta["tags"],
                    "categoryId": str(ycfg.get("category_id", "27")),
                    # fix-8: the video's real language (Malayalam videos are marked "ml" on YouTube)
                    "defaultLanguage": meta.get("language") or "en",
                    "defaultAudioLanguage": meta.get("language") or "en"},
        "status": status,
    }


def upload_youtube(video: Path, meta: dict, settings: dict, publish_at: str | None = None,
                   thumbnail: Path | None = None, comment: str | None = None, priority: str = "scheduled") -> dict:
    body = youtube_body(meta, settings, publish_at)
    if not quota.can(settings, "videos.insert", priority=priority):
        raise RuntimeError(f"YouTube quota budget exhausted for today ({quota.used()} units used)")
    out: dict = {"publish_at": publish_at, "privacy": body["status"]["privacyStatus"]}
    if mock():
        out.update(_mock_log("youtube.videos.insert", file=str(video), body=body))
        quota.spend("videos.insert", note=meta["title"][:60])
    else:
        from googleapiclient.http import MediaFileUpload
        yt = yt_client()
        media = MediaFileUpload(str(video), mimetype="video/mp4", resumable=True, chunksize=8 * 1024 * 1024)
        req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
        resp, tries = None, 0
        while resp is None:
            try:
                _, resp = req.next_chunk()
            except Exception as e:
                tries += 1
                if tries > 6:
                    raise
                log.warning("YouTube chunk failed (%s), retrying", e)
                time.sleep(5 * tries)
        quota.spend("videos.insert", note=meta["title"][:60])
        out["id"] = resp["id"]
    vid = out["id"]
    out["url"] = f"https://youtu.be/{vid}"
    log.info("YouTube upload OK: %s (%s%s)", out["url"], out["privacy"], f", publishAt {publish_at}" if publish_at else "")
    # custom thumbnail (needs a verified channel; Shorts: API accepts it but the Shorts feed shows a video frame)
    if thumbnail and Path(thumbnail).exists():
        if quota.can(settings, "thumbnails.set", priority="critical"):   # thumbnail matters more than reserve
            try:
                out["thumbnail"] = set_thumbnail(vid, Path(thumbnail))
                log.info("Thumbnail set OK for %s (%s)", vid, Path(thumbnail).name)
            except Exception as e:
                log.warning("thumbnails.set failed: %s", e)
                out["thumbnail_error"] = str(e)[:300]
        else:
            log.warning("Thumbnail skipped for %s: daily API quota budget too low", vid)
            out["thumbnail_error"] = "skipped: quota budget"
    else:
        log.warning("Thumbnail skipped for %s: no thumbnail file (%s)", vid, thumbnail)
    if comment:
        if body["status"]["privacyStatus"] != "public":
            # YouTube refuses comments on private/scheduled videos (403) -> post it once the video is public
            queue_comment(vid, comment, publish_at)
            out["comment_pending"] = True
        elif quota.can(settings, "commentThreads.insert", priority="normal"):
            try:
                out["comment_id"] = post_comment(vid, comment)
                out["comment_note"] = "posted as the channel; pin it manually (the API cannot pin comments)"
            except Exception as e:
                log.warning("first comment failed (%s) - queued for the maintenance job", str(e)[:200])
                queue_comment(vid, comment, publish_at)
                out["comment_pending"] = True
        else:
            queue_comment(vid, comment, publish_at)
            out["comment_pending"] = True
    return out


COMMENTS_DIR = DATA_DIR / "schedule" / "comments"     # one small file per video (no git conflicts)


def queue_comment(video_id: str, text: str, publish_at: str | None = None) -> None:
    COMMENTS_DIR.mkdir(parents=True, exist_ok=True)
    save_json(COMMENTS_DIR / f"{video_id}.json", {"video_id": video_id, "text": text, "publish_at": publish_at,
                                                  "tries": 0})


def pending_comments() -> list[dict]:
    out = []
    for p in sorted(COMMENTS_DIR.glob("*.json")) if COMMENTS_DIR.exists() else []:
        d = load_json(p, None)
        if d:
            out.append({**d, "_path": str(p)})
    return out


def is_permission_error(e) -> bool:
    t = str(e).lower()
    return "403" in t or "insufficient" in t or "forbidden" in t or "permission" in t


def set_thumbnail(video_id: str, path: Path) -> str:
    if path.stat().st_size > 2 * 1024 * 1024:            # API limit 2 MB
        from PIL import Image
        jpg = path.with_suffix(".yt.jpg")
        Image.open(path).convert("RGB").save(jpg, quality=86)
        path = jpg
    if mock():
        _mock_log("youtube.thumbnails.set", video=video_id, file=str(path))
    else:
        from googleapiclient.http import MediaFileUpload
        retry(lambda: yt_client().thumbnails().set(videoId=video_id, media_body=MediaFileUpload(str(path))).execute(),
              "thumbnails.set")
    quota.spend("thumbnails.set", note=video_id)
    return "set"


def post_comment(video_id: str, text: str) -> str:
    body = {"snippet": {"videoId": video_id, "topLevelComment": {"snippet": {"textOriginal": text[:9000]}}}}
    if mock():
        r = _mock_log("youtube.commentThreads.insert", body=body)
    else:
        r = retry(lambda: yt_client().commentThreads().insert(part="snippet", body=body).execute(), "commentThreads.insert")
    quota.spend("commentThreads.insert", note=video_id)
    return r["id"]


def update_video(video_id: str, snippet: dict | None = None, status: dict | None = None, settings: dict | None = None,
                 priority: str = "normal") -> dict:
    """videos.update (50 units). snippet needs title + categoryId; we read-modify-write so nothing is lost."""
    if settings is not None and not quota.can(settings, "videos.update", "videos.list", priority=priority):
        raise RuntimeError("quota budget")
    if mock():
        quota.spend("videos.update", note=video_id)
        return _mock_log("youtube.videos.update", video=video_id, snippet=snippet, status=status)
    yt = yt_client()
    cur = yt.videos().list(part="snippet,status", id=video_id).execute()["items"][0]
    quota.spend("videos.list")
    parts, body = [], {"id": video_id}
    if snippet:
        sn = {k: cur["snippet"].get(k) for k in ("title", "description", "tags", "categoryId", "defaultLanguage")
              if cur["snippet"].get(k) is not None}
        sn.update(snippet)
        body["snippet"] = sn
        parts.append("snippet")
    if status:
        st = {k: cur["status"].get(k) for k in ("privacyStatus", "selfDeclaredMadeForKids", "embeddable",
                                                  "publicStatsViewable", "containsSyntheticMedia", "publishAt")
              if cur["status"].get(k) is not None}
        st.update(status)
        if st.get("privacyStatus") == "public":
            st.pop("publishAt", None)
        body["status"] = st
        parts.append("status")
    r = retry(lambda: yt.videos().update(part=",".join(parts), body=body).execute(), "videos.update")
    quota.spend("videos.update", note=video_id)
    return r


def video_status(ids: list[str]) -> dict[str, dict]:
    """privacy/upload status + stats for up to 50 ids per call (1 unit)."""
    out: dict[str, dict] = {}
    if mock():
        for i in ids:
            out[i] = {"privacyStatus": "public", "uploadStatus": "processed", "viewCount": 0, "likeCount": 0}
        return out
    yt = yt_client()
    for k in range(0, len(ids), 50):
        chunk = ids[k:k + 50]
        r = retry(lambda: yt.videos().list(part="status,statistics,snippet", id=",".join(chunk)).execute(), "videos.list")
        quota.spend("videos.list")
        for it in r.get("items", []):
            st, sx = it.get("status", {}), it.get("statistics", {})
            out[it["id"]] = {"privacyStatus": st.get("privacyStatus"), "uploadStatus": st.get("uploadStatus"),
                             "rejectionReason": st.get("rejectionReason"), "publishAt": st.get("publishAt"),
                             "madeForKids": st.get("madeForKids"), "title": it.get("snippet", {}).get("title"),
                             "viewCount": int(sx.get("viewCount", 0)), "likeCount": int(sx.get("likeCount", 0)),
                             "commentCount": int(sx.get("commentCount", 0))}
    return out


def youtube_keepalive() -> dict:
    """Refresh the OAuth token + 1-unit channels.list. Proves the refresh token still works."""
    if mock():
        return {"ok": True, "channel": "MOCK", "mock": True}
    from google.auth.transport.requests import Request
    creds = yt_credentials()
    creds.refresh(Request())
    yt = yt_client()
    r = yt.channels().list(part="snippet,statistics", mine=True).execute()
    quota.spend("channels.list")
    ch = (r.get("items") or [{}])[0]
    return {"ok": True, "channel": ch.get("snippet", {}).get("title"), "subscribers": ch.get("statistics", {}).get("subscriberCount"),
            "expires_in": int((creds.expiry - datetime.utcnow()).total_seconds()) if creds.expiry else None}


# ------------------------------------------------------------------ Facebook
def facebook_enabled() -> bool:
    return mock() or bool(os.getenv("FB_PAGE_ID") and os.getenv("FB_PAGE_TOKEN"))


def _fb_post(url, **kw):
    r = requests.post(url, **kw)
    if not r.ok:
        raise requests.HTTPError(f"{r.status_code}: {r.text[:400]}", response=r)
    return r.json()


FB_REEL_MAX_SECONDS = 90.0      # Reels Publishing API: 3-90 s (error 1363128 outside that range)
FB_REEL_MIN_SECONDS = 3.0


def _probe_video(video: Path) -> dict:
    """{duration, width, height} of the file itself (the stored duration can differ by rounding / a poster tail)."""
    import json as _json
    import subprocess
    try:
        info = _json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                           "stream=width,height:format=duration", "-of", "json", str(video)],
                                          capture_output=True, text=True, timeout=60).stdout)
        st = (info.get("streams") or [{}])[0]
        return {"duration": float(info["format"]["duration"]), "width": int(st.get("width") or 0),
                "height": int(st.get("height") or 0)}
    except Exception:
        return {}


def _fb_error_text(e) -> str:
    r = getattr(e, "response", None)
    txt = str(e)
    if r is not None:
        try:
            err = r.json().get("error", {})
            txt = f"{r.status_code}: {err.get('message', r.text[:300])}" + (
                f" (code {err.get('code')}{', subcode ' + str(err['error_subcode']) if err.get('error_subcode') else ''})")
        except Exception:
            txt = f"{r.status_code}: {r.text[:300]}"
    return txt


FB_REEL_MAX_BYTES = 1024 ** 3          # Reels: 1 GB
FB_VIDEO_MAX_BYTES = 10 * 1024 ** 3    # Page videos: 10 GB (chunked upload; 240 min)
FB_SIMPLE_MAX_BYTES = 25 * 1024 ** 2   # a single multipart POST above this size can be refused with "413" -> chunked only
FB_CHUNK_TRIES = 4


def _fmt_mb(n: int) -> str:
    return f"{n / 1024 ** 2:.1f} MB"


def _fb_size_check(video: Path, limit: int, what: str) -> int:
    size = Path(video).stat().st_size
    if size <= 0:
        raise RuntimeError(f"{what}: the video file is empty ({video})")
    if size > limit:
        raise RuntimeError(f"{what}: file is {_fmt_mb(size)}, Facebook's limit is {_fmt_mb(limit)} - "
                           f"lower the bitrate/length (render.crf) or turn off Facebook for long videos")
    return size


def _fb_explain(e) -> str:
    """Readable error text; 413 means the request body was too large for a one-shot upload."""
    txt = _fb_error_text(e)
    if txt.startswith("413"):
        txt += " - request too large for a single upload (payload too large)"
    return txt


def _fb_reel(video: Path, meta: dict, ts: int | None) -> dict:
    """Reels Publishing API: start -> upload to rupload.facebook.com (resumable: on a broken transfer the status call
    tells how many bytes arrived and the rest is sent from that offset) -> finish."""
    page, token = os.environ["FB_PAGE_ID"], os.environ["FB_PAGE_TOKEN"]
    size = _fb_size_check(video, FB_REEL_MAX_BYTES, "Facebook Reel")
    start = retry(lambda: _fb_post(f"{GRAPH}/{page}/video_reels", data={"upload_phase": "start", "access_token": token},
                                   timeout=60), "fb reel start")
    vid, upload_url = start["video_id"], start["upload_url"]

    def _sent() -> int:
        try:
            r = requests.get(f"{GRAPH}/{vid}", params={"fields": "status", "access_token": token}, timeout=30).json()
            return int(((r.get("status") or {}).get("uploading_phase") or {}).get("bytes_transferred") or 0)
        except Exception:
            return 0

    offset, last = 0, None
    for attempt in range(FB_CHUNK_TRIES):
        try:
            with open(video, "rb") as f:
                f.seek(offset)
                _fb_post(upload_url, data=f, timeout=900,
                         headers={"Authorization": f"OAuth {token}", "offset": str(offset), "file_size": str(size)})
            last = None
            break
        except Exception as e:      # noqa: BLE001
            last = e
            code = getattr(getattr(e, "response", None), "status_code", None)
            if code and 400 <= int(code) < 500 and int(code) not in (408, 429):
                raise
            offset = _sent()
            log.warning("fb reel transfer failed (%s) - resuming at byte %d of %d", str(e)[:160], offset, size)
            time.sleep(3 * (attempt + 1))
    if last is not None:
        raise last
    data = {"upload_phase": "finish", "video_id": vid, "description": meta["social_caption"], "access_token": token}
    data.update({"video_state": "SCHEDULED", "scheduled_publish_time": str(ts)} if ts else {"video_state": "PUBLISHED"})
    retry(lambda: _fb_post(f"{GRAPH}/{page}/video_reels", data=data, timeout=120), "fb reel finish")
    log.info("Facebook Reel %s: video_id=%s (%s)", "scheduled" if ts else "published", vid, _fmt_mb(size))
    return {"id": vid, "type": "reel", "scheduled": bool(ts)}


def _fb_video_fields(meta: dict, ts: int | None, token: str) -> dict:
    data = {"title": meta["plain_title"][:250], "description": meta["social_caption"], "access_token": token}
    if ts:
        data.update(published="false", scheduled_publish_time=str(ts))
    return data


def _fb_page_video_chunked(video: Path, meta: dict, ts: int | None, thumbnail: Path | None) -> dict:
    """fix-8: chunked upload on the Page videos edge (upload_phase start -> transfer* -> finish) on graph.facebook.com
    (Meta deprecated the graph-video.facebook.com host). Facebook decides each chunk's byte range
    (start_offset/end_offset), so no single request is large -> no more '413 payload too large'."""
    page, token = os.environ["FB_PAGE_ID"], os.environ["FB_PAGE_TOKEN"]
    size = _fb_size_check(video, FB_VIDEO_MAX_BYTES, "Facebook Page video")
    url = f"{GRAPH}/{page}/videos"
    st = retry(lambda: _fb_post(url, data={"upload_phase": "start", "file_size": str(size), "access_token": token},
                                timeout=60), "fb video start")
    sess, vid = st["upload_session_id"], st.get("video_id")
    start, end = int(st["start_offset"]), int(st["end_offset"])
    chunks = 0
    with open(video, "rb") as f:
        while start < end:
            f.seek(start)
            blob = f.read(end - start)

            def _transfer(blob=blob, start=start):
                return _fb_post(url, timeout=600, data={"upload_phase": "transfer", "upload_session_id": sess,
                                                        "start_offset": str(start), "access_token": token},
                                files={"video_file_chunk": ("chunk.bin", blob, "application/octet-stream")})
            r = retry(_transfer, f"fb video chunk @{start}", tries=FB_CHUNK_TRIES)
            start, end = int(r["start_offset"]), int(r["end_offset"])
            chunks += 1
            if chunks > 10000:
                raise RuntimeError("Facebook chunked upload did not converge")
    data = {"upload_phase": "finish", "upload_session_id": sess, **_fb_video_fields(meta, ts, token)}
    files = {}
    if thumbnail and Path(thumbnail).exists():
        files["thumb"] = (Path(thumbnail).name, Path(thumbnail).read_bytes(), "image/png")
    r = retry(lambda: _fb_post(url, timeout=180, data=data, files=files or None), "fb video finish")
    if r.get("success") is False:
        raise RuntimeError(f"Facebook finish phase returned success=false: {str(r)[:200]}")
    vid = vid or r.get("video_id") or r.get("id")
    log.info("Facebook Page video %s (chunked, %d chunks, %s): %s", "scheduled" if ts else "published", chunks, _fmt_mb(size), vid)
    return {"id": vid, "type": "video", "scheduled": bool(ts), "upload": "chunked", "chunks": chunks}


def _fb_page_video_resumable(video: Path, meta: dict, ts: int | None, thumbnail: Path | None) -> dict:
    """Second route: Resumable Upload API (/{app-id}/uploads -> upload:<session> with file_offset -> file handle),
    then publish the handle with fbuploader_video_file_chunk. Needs FB_APP_ID; resumes from the server's file_offset."""
    page, token, app = os.environ["FB_PAGE_ID"], os.environ["FB_PAGE_TOKEN"], os.environ["FB_APP_ID"]
    size = _fb_size_check(video, FB_VIDEO_MAX_BYTES, "Facebook Page video")
    sess = retry(lambda: _fb_post(f"{GRAPH}/{app}/uploads", timeout=60, params={
        "file_name": Path(video).name, "file_length": str(size), "file_type": "video/mp4", "access_token": token}),
        "fb resumable session")["id"]
    offset, handle = 0, None
    for attempt in range(FB_CHUNK_TRIES):
        try:
            with open(video, "rb") as f:
                f.seek(offset)
                handle = _fb_post(f"{GRAPH}/{sess}", data=f, timeout=1800,
                                  headers={"Authorization": f"OAuth {token}", "file_offset": str(offset)})["h"]
            break
        except Exception as e:      # noqa: BLE001
            code = getattr(getattr(e, "response", None), "status_code", None)
            if code and 400 <= int(code) < 500 and int(code) not in (408, 429):
                raise
            try:
                offset = int(requests.get(f"{GRAPH}/{sess}", headers={"Authorization": f"OAuth {token}"},
                                          timeout=30).json().get("file_offset") or 0)
            except Exception:
                offset = 0
            log.warning("fb resumable upload broke (%s) - resuming at byte %d", str(e)[:160], offset)
            time.sleep(3 * (attempt + 1))
    if not handle:
        raise RuntimeError("Facebook resumable upload did not return a file handle")
    files = {}
    if thumbnail and Path(thumbnail).exists():
        files["thumb"] = (Path(thumbnail).name, Path(thumbnail).read_bytes(), "image/png")
    r = retry(lambda: _fb_post(f"{GRAPH}/{page}/videos", timeout=180, files=files or None,
                               data={"fbuploader_video_file_chunk": handle, **_fb_video_fields(meta, ts, token)}),
              "fb video publish handle")
    log.info("Facebook Page video %s (resumable): %s", "scheduled" if ts else "published", r.get("id"))
    return {"id": r.get("id"), "type": "video", "scheduled": bool(ts), "upload": "resumable"}


def _fb_page_video_simple(video: Path, meta: dict, ts: int | None, thumbnail: Path | None) -> dict:
    """Old one-shot multipart POST - only used for small files as a last resort (large ones get HTTP 413)."""
    page, token = os.environ["FB_PAGE_ID"], os.environ["FB_PAGE_TOKEN"]
    size = Path(video).stat().st_size
    if size > FB_SIMPLE_MAX_BYTES:
        raise RuntimeError(f"one-shot upload skipped: {_fmt_mb(size)} is above {_fmt_mb(FB_SIMPLE_MAX_BYTES)}")

    def _video():
        files = {"source": (Path(video).name, open(video, "rb"), "video/mp4")}
        if thumbnail and Path(thumbnail).exists():
            files["thumb"] = (Path(thumbnail).name, open(thumbnail, "rb"), "image/png")
        try:
            return _fb_post(f"{GRAPH}/{page}/videos", timeout=1800, data=_fb_video_fields(meta, ts, token), files=files)
        finally:
            for f in files.values():
                f[1].close()
    r = retry(_video, "fb page video")
    log.info("Facebook Page video %s (one-shot): %s", "scheduled" if ts else "published", r.get("id"))
    return {"id": r.get("id"), "type": "video", "scheduled": bool(ts), "upload": "simple"}


def _fb_page_video(video: Path, meta: dict, ts: int | None, thumbnail: Path | None) -> dict:
    """Page video: chunked upload first, then the Resumable Upload API (if FB_APP_ID is set), then a one-shot POST
    for small files. Every failed route is listed in the error."""
    routes = [("chunked", _fb_page_video_chunked)]
    if os.getenv("FB_APP_ID"):
        routes.append(("resumable", _fb_page_video_resumable))
    routes.append(("one-shot", _fb_page_video_simple))
    errs = []
    for name, fn in routes:
        try:
            r = fn(video, meta, ts, thumbnail)
            if errs:
                r["fallback_errors"] = errs
            return r
        except Exception as e:      # noqa: BLE001
            if str(e).startswith(("Facebook Page video: file is", "Facebook Page video: the video file is empty")):
                raise          # size problem - no other route can help
            errs.append(f"{name}: {_fb_explain(e)}")
            log.warning("Facebook Page video %s upload failed: %s", name, errs[-1])
    raise RuntimeError("; ".join(errs))


def upload_facebook(video: Path, meta: dict, duration: float, mode: str, publish_at: str | None = None,
                    thumbnail: Path | None = None) -> dict:
    """Reels (3-90 s, vertical) or Page video. Scheduled via scheduled_publish_time (10 min - 30 days ahead).
    fix-6: the REAL file duration decides Reel vs Page video, and a failed Reel upload falls back to the Page video
    endpoint (which accepts any length / orientation), so a manual Short is never silently missing on Facebook."""
    ts = None
    if publish_at:
        t = datetime.fromisoformat(publish_at).timestamp()
        if t - time.time() >= 11 * 60:
            ts = int(t)
    info = _probe_video(Path(video)) if not mock() else {}
    real = info.get("duration") or float(duration or 0)
    vertical = (info.get("height", 0) > info.get("width", 0)) if info.get("width") else mode in ("short", "clip")
    reel = mode in ("short", "clip") and vertical and FB_REEL_MIN_SECONDS <= real <= FB_REEL_MAX_SECONDS - 0.5
    if mock():
        r = _mock_log("facebook." + ("reel" if reel else "video"), file=str(video), scheduled_publish_time=ts,
                      caption=meta["social_caption"][:200], thumbnail=str(thumbnail) if thumbnail else None)
        return {"id": r["id"], "type": "reel" if reel else "video", "scheduled": bool(ts), "publish_at": publish_at}
    attempts = []
    if reel:
        try:
            return {**_fb_reel(video, meta, ts), "publish_at": publish_at}
        except Exception as e:
            attempts.append("reel: " + _fb_explain(e))
            log.warning("Facebook Reel upload failed (%s) - retrying as a Page video", attempts[-1])
    try:
        return {**_fb_page_video(video, meta, ts, thumbnail), "publish_at": publish_at,
                **({"reel_error": attempts[0]} if attempts else {})}
    except Exception as e:
        attempts.append("page video: " + str(e))
        raise RuntimeError(" | ".join(attempts)) from e


def facebook_keepalive() -> dict:
    """debug_token tells whether the Page token is valid and when it expires (0 = never)."""
    if mock():
        return {"ok": True, "expires_at": 0, "mock": True}
    token = os.environ["FB_PAGE_TOKEN"]
    app = os.getenv("FB_APP_ID") and os.getenv("FB_APP_SECRET")
    if app:
        r = requests.get(f"{GRAPH}/debug_token", timeout=30, params={
            "input_token": token, "access_token": f"{os.environ['FB_APP_ID']}|{os.environ['FB_APP_SECRET']}"}).json()
        d = r.get("data", {})
        return {"ok": bool(d.get("is_valid")), "expires_at": d.get("expires_at"), "scopes": d.get("scopes"),
                "data_access_expires_at": d.get("data_access_expires_at"), "error": (d.get("error") or {}).get("message")}
    r = requests.get(f"{GRAPH}/{os.environ['FB_PAGE_ID']}", params={"fields": "name,followers_count", "access_token": token},
                     timeout=30)
    return {"ok": r.ok, "page": r.json().get("name") if r.ok else None, "error": None if r.ok else r.text[:300]}


def facebook_source_url(video_id: str) -> str | None:
    token = os.getenv("FB_PAGE_TOKEN")
    for _ in range(20):  # processing can take a minute or two
        try:
            r = requests.get(f"{GRAPH}/{video_id}", params={"fields": "source,status", "access_token": token}, timeout=30)
            src = r.json().get("source")
            if src:
                return src
        except Exception:
            pass
        time.sleep(15)
    return None


# ------------------------------------------------------------------ Instagram
def instagram_enabled() -> bool:
    return bool(os.getenv("IG_USER_ID") and (os.getenv("IG_ACCESS_TOKEN") or os.getenv("FB_PAGE_TOKEN")))


def upload_instagram(video_url: str, meta: dict) -> dict:
    if mock():
        return _mock_log("instagram.reel", url=video_url)
    ig = os.environ["IG_USER_ID"]
    token = os.getenv("IG_ACCESS_TOKEN") or os.environ["FB_PAGE_TOKEN"]
    cid = _fb_post(f"{GRAPH}/{ig}/media", timeout=60, data={
        "media_type": "REELS", "video_url": video_url, "caption": meta["social_caption"],
        "share_to_feed": "true", "access_token": token})["id"]
    for _ in range(40):
        st = requests.get(f"{GRAPH}/{cid}", params={"fields": "status_code,status", "access_token": token}, timeout=30).json()
        code = st.get("status_code")
        if code == "FINISHED":
            break
        if code == "ERROR":
            raise RuntimeError(f"Instagram processing error: {st}")
        time.sleep(10)
    mid = _fb_post(f"{GRAPH}/{ig}/media_publish", data={"creation_id": cid, "access_token": token}, timeout=60).get("id")
    log.info("Instagram Reel published: %s", mid)
    return {"id": mid}


def _report_facebook(results: dict, meta: dict, mode: str, publish_at: str | None) -> None:
    """fix-6: a Facebook problem is logged clearly and reported to the Telegram log channel (never silent)."""
    from . import notify
    why = results.get("facebook_error") or results.get("facebook_skipped")
    title = (meta or {}).get("plain_title") or (meta or {}).get("title") or ""
    log.error("FACEBOOK NOT POSTED (%s): %s", mode, why)
    try:
        notify.log_channel(f"\u26A0\uFE0F <b>Facebook not posted</b> ({notify.esc(mode)})\n<b>{notify.esc(title)}</b>\n"
                           f"Reason: {notify.esc(str(why)[:600])}"
                           + (f"\nPlanned publish: {notify.esc(str(publish_at)[:16].replace('T', ' '))} IST" if publish_at else ""))
    except Exception as e:
        log.warning("could not report the Facebook problem to Telegram: %s", e)


# ------------------------------------------------------------------ orchestrator
def upload_all(video: Path, meta: dict, duration: float, mode: str, settings: dict, publish_at: str | None = None,
               thumbnail: Path | None = None, comment: str | None = None, priority: str = "scheduled") -> dict:
    results: dict = {}
    if youtube_enabled():
        try:
            results["youtube"] = upload_youtube(video, meta, settings, publish_at, thumbnail if mode == "long" or
                                                settings.get("youtube", {}).get("shorts_thumbnail", True) else None,
                                                comment, priority=priority)
        except Exception as e:
            log.error("YouTube upload failed: %s", e)
            results["youtube_error"] = str(e)[:500]
    else:
        log.info("YouTube upload skipped (secrets not set)")

    fb_ok = settings.get("facebook", {}).get("enabled", True) and facebook_enabled()
    fb_long = settings.get("facebook", {}).get("post_longform", True) or os.getenv("FB_POST_LONGFORM", "").lower() == "true"
    if not facebook_enabled():
        results["facebook_skipped"] = "FB_PAGE_ID / FB_PAGE_TOKEN not available in this workflow"
        log.warning("Facebook upload skipped: FB_PAGE_ID / FB_PAGE_TOKEN not set in this workflow's environment")
    elif not settings.get("facebook", {}).get("enabled", True):
        results["facebook_skipped"] = "facebook.enabled=false in settings"
    if fb_ok and (mode in ("short", "clip") or fb_long):
        try:
            results["facebook"] = upload_facebook(video, meta, duration, mode, publish_at, thumbnail if mode == "long" else None)
        except Exception as e:
            log.error("Facebook upload failed: %s", e)
            results["facebook_error"] = str(e)[:500]
            if publish_at:        # scheduling refused -> the maintenance job posts it at publish time
                results["facebook_pending"] = True
    elif fb_ok:
        results["facebook_skipped"] = "long-form posting to Facebook is disabled"
        log.info("Facebook upload skipped (long-form disabled)")
    if results.get("facebook_error") or results.get("facebook_skipped"):
        _report_facebook(results, meta, mode, publish_at)

    if mode == "short" and settings.get("instagram", {}).get("enabled", True) and instagram_enabled():
        # Instagram's API cannot schedule: maintenance posts it at publish time from the Facebook-hosted copy
        results["instagram_pending"] = True
    return results
