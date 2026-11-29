"""Paths, settings and niche persistence."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
HISTORY_DIR = DATA_DIR / "history"
ASSETS_DIR = ROOT / "assets"
FONTS_DIR = ASSETS_DIR / "fonts"
OUTPUT_DIR = ROOT / "output"
NICHE_FILE = CONFIG_DIR / "niche.json"
SETTINGS_FILE = CONFIG_DIR / "settings.json"
IST = timezone(timedelta(hours=5, minutes=30))


def user_agent(purpose: str = "bot") -> str:
    """Wikimedia's User-Agent policy wants a descriptive agent with a way to contact the operator; generic agents
    (python-requests) and agents without contact info get 403 or are throttled from cloud IPs such as GitHub runners.
    Set WIKI_CONTACT (an email or URL) to add your own contact; the repo URL is used by default."""
    repo = os.getenv("GITHUB_REPOSITORY")
    contact = os.getenv("WIKI_CONTACT") or (f"https://github.com/{repo}" if repo else "https://github.com/nidhiverse")
    return f"NidhiVerseShortsBot/2.0 ({contact}; educational facts videos; {purpose}) python-requests"


def wiki_headers(purpose: str = "bot") -> dict:
    return {"User-Agent": user_agent(purpose), "Accept": "application/json", "Api-User-Agent": user_agent(purpose)}


def now_ist() -> datetime:
    return datetime.now(IST)


def slugify(text: str, max_len: int = 60) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (s[:max_len].rstrip("-")) or "default"


def load_json(path: Path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path: Path, data) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def _deep_merge(base: dict, extra: dict) -> dict:
    out = dict(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_settings() -> dict:
    s = load_json(SETTINGS_FILE, {}) or {}
    # Env overrides (handy in GitHub Actions without editing files)
    if os.getenv("TTS_VOICE"):
        s["voice"] = os.environ["TTS_VOICE"]
    if os.getenv("TTS_RATE"):
        s["voice_rate"] = os.environ["TTS_RATE"]
    if os.getenv("YOUTUBE_PRIVACY"):
        s.setdefault("youtube", {})["privacy"] = os.environ["YOUTUBE_PRIVACY"]
    return s


DEFAULT_NICHE = {
    "niche": "Interesting Facts Mix",
    "description": "",
    "categories": [],
    "category_mode": "rotate",
    "language": "English",
}


def load_niche() -> dict:
    n = load_json(NICHE_FILE, None) or {}
    return _deep_merge(DEFAULT_NICHE, n)


def save_niche(niche: str, description: str = "", categories: list[str] | None = None,
               language: str = "English", theme: str | None = None, visual_mode: str | None = None) -> dict:
    old = load_niche() if NICHE_FILE.exists() else {}
    data = {
        "niche": niche.strip(),
        "description": description.strip(),
        "categories": [c.strip() for c in (categories or []) if c.strip()],
        "category_mode": "rotate",
        "language": language or "English",
        "updated_at": now_ist().isoformat(timespec="seconds"),
    }
    # optional per-niche look; keep previous values unless changed ("" clears -> use settings.json)
    for k, v in (("theme", theme), ("visual_mode", visual_mode)):
        val = old.get(k) if v is None else v
        if val:
            data[k] = val
    save_json(NICHE_FILE, data)
    return data
