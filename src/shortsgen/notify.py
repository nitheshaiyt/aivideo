"""Telegram alerts (free Bot API). Secrets: TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID. Without them every call is a
no-op that only logs, so runs never fail because of notifications.

Bot API limits that shape the design: sendMessage text <= 4096 chars; bots can SEND files up to 50 MB
(sendVideo/sendDocument multipart). Larger files are not sent - the message carries the GitHub download link instead."""
from __future__ import annotations

import html
import logging
import os
from pathlib import Path

import requests

log = logging.getLogger("shortsgen.notify")
MAX_FILE = 49 * 1024 * 1024
DRY = os.getenv("NOTIFY_DRY_RUN", "").lower() in ("1", "true", "yes")
SENT: list[dict] = []   # recorded in dry-run (tests)


def once(key: str, text: str, every_days: float | None = None) -> bool:
    """Send an alert only once (or once per `every_days`). State: data/analytics/alerts_sent.json (committed by the
    workflows), so the same warning doesn't repeat on every run. Returns True if it was sent now."""
    from datetime import datetime, timezone
    from .config import DATA_DIR, load_json, save_json
    path = DATA_DIR / "analytics" / "alerts_sent.json"
    state = load_json(path, {}) or {}
    last = state.get(key)
    now = datetime.now(timezone.utc)
    if last:
        if every_days is None:
            return False
        try:
            if (now - datetime.fromisoformat(last)).total_seconds() < every_days * 86400:
                return False
        except ValueError:
            pass
    send(text)
    state[key] = now.isoformat(timespec="seconds")
    path.parent.mkdir(parents=True, exist_ok=True)
    save_json(path, state)
    return True


def enabled() -> bool:
    return bool(os.getenv("TELEGRAM_BOT_TOKEN") and os.getenv("TELEGRAM_CHAT_ID"))


def _api(method: str, data: dict, files=None, timeout=60):
    if DRY or os.getenv("NOTIFY_DRY_RUN") == "1":
        SENT.append({"method": method, **{k: v for k, v in data.items() if k != "chat_id"},
                     "files": list(files or {})})
        log.info("[telegram dry-run] %s %s", method, str(data.get("text") or data.get("caption") or "")[:120])
        return {"ok": True, "dry_run": True}
    if not enabled():
        log.info("[telegram off] %s", str(data.get("text") or data.get("caption") or "")[:160])
        return None
    url = f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/{method}"
    for attempt in range(3):
        try:
            r = requests.post(url, data={"chat_id": os.environ["TELEGRAM_CHAT_ID"], **data}, files=files, timeout=timeout)
            if r.status_code == 429:
                import time
                time.sleep(int(r.json().get("parameters", {}).get("retry_after", 3)) + 1)
                continue
            if not r.ok:
                log.warning("Telegram %s failed: %s %s", method, r.status_code, r.text[:200])
            return r.json()
        except Exception as e:     # never let alerts break a run
            log.warning("Telegram %s error: %s", method, e)
    return None


def send(text: str, silent: bool = False) -> None:
    _api("sendMessage", {"text": text[:4000], "parse_mode": "HTML", "disable_web_page_preview": "true",
                         "disable_notification": "true" if silent else "false"})


def log_channel(text: str) -> bool:
    """Post to the PRIVATE Telegram log channel (TELEGRAM_LOG_CHAT_ID). Falls back to the main chat when the log
    channel is not configured. Never raises."""
    chat = os.getenv("TELEGRAM_LOG_CHAT_ID", "").strip()
    data = {"text": text[:4000], "parse_mode": "HTML", "disable_web_page_preview": "true", "disable_notification": "true"}
    if chat:
        data["chat_id"] = chat
    try:
        r = _api("sendMessage", data)
        return bool(r and r.get("ok"))
    except Exception as e:
        log.warning("log channel message failed: %s", e)
        return False


def esc(s) -> str:
    return html.escape(str(s or ""))


def preview_copy(path: Path, limit: int = MAX_FILE) -> Path | None:
    """Telegram bots may upload at most 50 MB (cloud Bot API). A self-hosted Bot API server (2 GB) would need the
    bot logged out of the cloud API, which breaks the dashboard webhook - so for bigger files we send a smaller
    PREVIEW copy (2-pass H.264 sized to fit, 720p) - the full-quality original is what gets posted."""
    import json as _json
    import subprocess
    path = Path(path)
    try:
        info = _json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=width,height",
                                           "-of", "json", str(path)], capture_output=True, text=True, timeout=60).stdout)
        dur = float(info["format"]["duration"])
        st = next((x for x in info.get("streams", []) if x.get("width")), {"width": 1080, "height": 1920})
        portrait = st["height"] > st["width"]
        kbps = int(limit * 8 / 1000 / dur * 0.92) - 96             # leave headroom + 96 kbps audio
        if kbps < 250:
            return None
        out = path.with_name(path.stem + ".preview.mp4")
        scale = "scale=720:-2" if portrait else "scale=-2:720"
        base = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(path), "-vf", scale, "-c:v", "libx264", "-preset", "veryfast",
                "-b:v", f"{kbps}k", "-maxrate", f"{int(kbps * 1.3)}k", "-bufsize", f"{kbps * 2}k"]
        plog = str(path.with_name(path.stem + ".ffpass"))
        subprocess.run(base + ["-pass", "1", "-passlogfile", plog, "-an", "-f", "mp4", os.devnull], check=True, timeout=1800)
        subprocess.run(base + ["-pass", "2", "-passlogfile", plog, "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart",
                               str(out)], check=True, timeout=1800)
        for f in path.parent.glob(path.stem + ".ffpass*"):
            f.unlink(missing_ok=True)
        return out if out.exists() and out.stat().st_size <= limit else None
    except Exception as e:
        log.warning("preview copy failed: %s", e)
        return None


def approval_buttons(item_id: str) -> str:
    """Inline buttons handled by the Netlify /api/telegram webhook (dispatches approve.yml)."""
    import json as _json
    return _json.dumps({"inline_keyboard": [[{"text": "\u2705 Approve & post", "callback_data": f"ap:{item_id}"[:64]},
                                             {"text": "\U0001F5D1 Reject", "callback_data": f"rj:{item_id}"[:64]}]]})


def send_video(path: Path, caption: str, fallback_link: str | None = None, buttons: str | None = None) -> bool:
    """Send the MP4 if it fits the 50 MB bot limit, else a compressed preview copy, else a message with the link.
    Returns True if a video was sent."""
    path = Path(path)
    extra = {"reply_markup": buttons} if buttons else {}
    send_path, note = path, ""
    if path.exists() and path.stat().st_size > MAX_FILE:
        pv = preview_copy(path)
        if pv:
            send_path = pv
            note = f"\n<i>(preview copy, {pv.stat().st_size / 1e6:.0f} MB - the full {path.stat().st_size / 1e6:.0f} MB " \
                   f"original is what gets posted)</i>"
    if send_path.exists() and send_path.stat().st_size <= MAX_FILE:
        with open(send_path, "rb") as f:
            res = _api("sendVideo", {"caption": (caption + note)[:1020], "parse_mode": "HTML", "supports_streaming": "true",
                                     **extra}, files={"video": (path.name, f, "video/mp4")}, timeout=300)
        if res and res.get("ok"):
            return True
    if not (DRY or os.getenv("NOTIFY_DRY_RUN") == "1") and not enabled():
        return False
    mb = path.stat().st_size / 1e6 if path.exists() else 0
    why = (f"video is {mb:.0f} MB - over Telegram's 50 MB bot limit" if mb * 1e6 > MAX_FILE
           else "the video could not be attached")
    _api("sendMessage", {"text": (caption + f"\n\n({why})" + (f"\nDownload: {esc(fallback_link)}" if fallback_link else ""))[:4000],
                         "parse_mode": "HTML", "disable_web_page_preview": "true", **extra})
    return False


def send_photo(path: Path, caption: str) -> None:
    path = Path(path)
    if not path.exists():
        return
    with open(path, "rb") as f:
        _api("sendPhoto", {"caption": caption[:1000], "parse_mode": "HTML"}, files={"photo": (path.name, f)})


def run_url() -> str | None:
    s, r, i = os.getenv("GITHUB_SERVER_URL"), os.getenv("GITHUB_REPOSITORY"), os.getenv("GITHUB_RUN_ID")
    return f"{s}/{r}/actions/runs/{i}" if s and r and i else None


def error(where: str, err) -> None:
    link = run_url()
    send(f"\u274C <b>{esc(where)} failed</b>\n<code>{esc(str(err)[:1500])}</code>" + (f"\n{link}" if link else ""))
