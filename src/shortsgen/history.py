"""Per-niche topic history + similarity check so videos never repeat."""
from __future__ import annotations

import re
from pathlib import Path

from rapidfuzz import fuzz

from .config import HISTORY_DIR, load_json, now_ist, save_json, slugify

STOPWORDS = set("""a an the of and or in on at to for from by with about into over under is are was were be been
being it its this that these those what why how when where who whom which if than then so as do does did
you your we our they their he she his her i me my not no yes can could would should will just really very
facts fact amazing incredible secret secrets truth true strange weird mind blowing shocking things thing
know did ever most world top ways way much many more""".split())


def history_path(niche_name: str) -> Path:
    return HISTORY_DIR / f"{slugify(niche_name)}.json"


def load_history(niche_name: str) -> dict:
    h = load_json(history_path(niche_name), None) or {}
    h.setdefault("niche", niche_name)
    h.setdefault("category_index", 0)
    h.setdefault("videos", [])
    return h


def save_history(niche_name: str, history: dict) -> None:
    save_json(history_path(niche_name), history)


def keywords(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9']+", text.lower())
    out = set()
    for w in words:
        w = w.strip("'")
        if len(w) < 3 or w in STOPWORDS:
            continue
        if w.endswith("ies") and len(w) > 4:
            w = w[:-3] + "y"
        elif w.endswith("s") and not w.endswith("ss") and len(w) > 3:
            w = w[:-1]
        out.add(w)
    return out


def similarity(a: str, b: str) -> tuple[float, float]:
    """Returns (fuzzy score 0-100, keyword jaccard 0-1)."""
    fz = fuzz.token_set_ratio(a.lower(), b.lower())
    ka, kb = keywords(a), keywords(b)
    jac = len(ka & kb) / len(ka | kb) if ka and kb else 0.0
    return float(fz), jac


def is_similar(candidate: str, prev: str, settings: dict) -> tuple[bool, float, float]:
    """Three signals: fuzzy token-set ratio, keyword Jaccard, and keyword overlap coefficient."""
    sim = settings.get("similarity", {})
    fz_t = sim.get("fuzzy_threshold", 85)
    jac_t = sim.get("keyword_jaccard", 0.6)
    fz, jac = similarity(candidate, prev)
    ka, kb = keywords(candidate), keywords(prev)
    shared = len(ka & kb)
    overlap = shared / min(len(ka), len(kb)) if ka and kb else 0.0
    # token_set_ratio is generous on short strings, so it also needs >=2 shared keywords
    dup = (fz >= fz_t and shared >= 2) or jac >= jac_t or (shared >= 3 and overlap >= 0.6)
    return dup, fz, jac


INDEX = HISTORY_DIR / "_index.json"


def load_index() -> list[dict]:
    """Every video on the channel across ALL niches (shorts, longs, clips): uniqueness + niche rotation."""
    return (load_json(INDEX, {}) or {}).get("videos", [])


def add_index(entry: dict) -> None:
    d = load_json(INDEX, {}) or {"videos": []}
    keep = ("date", "niche", "mode", "format", "topic", "title", "subject", "category", "youtube_id", "facebook_id",
            "instagram_id", "series", "part", "publish_at", "parent", "ab_titles", "duration", "pending", "trend",
            "item_id", "story", "kind", "headsup", "log_pending", "playlist_pending", "verified", "comment_pending",
            "preview", "style")
    d.setdefault("videos", []).append({k: entry.get(k) for k in keep if entry.get(k) is not None})
    save_json(INDEX, d)


def find_duplicate(candidate: str, history: dict, settings: dict, extra_texts: list[str] | None = None):
    """Return info about the past topic/title that is too similar to candidate, or None.
    Checks this niche's history AND the channel-wide index (all niches, shorts + longs + clips)."""
    texts = []
    for v in history.get("videos", []) + load_index():
        texts += [t for t in (v.get("topic"), v.get("title")) if t]
    texts = list(dict.fromkeys(texts))
    for prev in texts + list(extra_texts or []):
        dup, fz, jac = is_similar(candidate, prev, settings)
        if dup:
            return {"match": prev, "fuzzy": fz, "jaccard": round(jac, 2)}
    return None


def record(niche_name: str, history: dict, entry: dict) -> None:
    entry = dict(entry)
    entry.setdefault("date", now_ist().isoformat(timespec="seconds"))
    history["videos"].append(entry)
    save_history(niche_name, history)
    add_index({**entry, "niche": niche_name})


def save_index(videos: list[dict]) -> None:
    save_json(INDEX, {"videos": videos})
