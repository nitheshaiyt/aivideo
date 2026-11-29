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


def esc(s) -> str:
    return html.escape(str(s or ""))


def send_video(path: Path, caption: str, fallback_link: str | None = None) -> bool:
    """Send the MP4 if it fits the 50 MB bot limit, else a message with the download link. Returns True if sent."""
    path = Path(path)
    if path.exists() and path.stat().st_size <= MAX_FILE:
        with open(path, "rb") as f:
            res = _api("sendVideo", {"caption": caption[:1000], "parse_mode": "HTML", "supports_streaming": "true"},
                       files={"video": (path.name, f, "video/mp4")}, timeout=300)
        if res and res.get("ok"):
            return True
    if not (DRY or os.getenv("NOTIFY_DRY_RUN") == "1") and not enabled():
        return False
    mb = path.stat().st_size / 1e6 if path.exists() else 0
    why = (f"video is {mb:.0f} MB - over Telegram's 50 MB bot limit" if mb * 1e6 > MAX_FILE
           else "the video could not be attached")
    send(caption + f"\n\n({why})" + (f"\nDownload: {esc(fallback_link)}" if fallback_link else ""))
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
