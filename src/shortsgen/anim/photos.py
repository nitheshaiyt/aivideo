"""Fix-8: real, openly licensed photos as full scenes ("photo cards") and as thumbnail backgrounds.

Sources (free, in order): Wikimedia Commons, Openverse (no key needed), then Pexels / Pixabay only when the optional
PEXELS_API_KEY / PIXABAY_API_KEY secrets exist. Only CC0 / public domain / CC BY / CC BY-SA (Commons, Openverse) or
the Pexels / Pixabay licences are used; the attribution of every picture is stored next to it and appended to the
video description ("Image credits") when the licence requires it.

Cache: assets/library/<slug>.scene.jpg + .json (committed back by the workflows, max ~250 KB each), so a subject
looks the same in every video and is fetched only once.
A photo is accepted only when its title/description names the query (no random pictures), it is big enough, not a
map/diagram/logo, and - when a free vision model is configured - passes the "does this show <subject>?" check.
"""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path

import requests
from PIL import Image

from .assets import BAD_TITLE, LIB, UA, _get_image, commons_search, openverse_search, slugify, vision_check

log = logging.getLogger("shortsgen.photos")
MAX_SIDE = 1280
_STOP = {"the", "and", "with", "from", "into", "that", "this", "what", "when", "where", "which", "their", "there",
         "about", "these", "those", "have", "has", "was", "were", "are", "is", "its", "for", "you", "your", "they",
         "than", "then", "every", "each", "some", "many", "most", "more", "very", "just", "only", "also", "even"}


def _meta_path(slug: str) -> Path:
    return LIB / f"{slug}.scene.json"


def cached(query: str) -> dict | None:
    slug = slugify(query)
    m = _meta_path(slug)
    if m.exists():
        try:
            d = json.loads(m.read_text())
            if d.get("none"):
                return {"none": True}
            if (LIB / d["file"]).exists():
                return d
        except Exception:
            return None
    return None


def pexels_search(query: str, limit: int = 8) -> list[dict]:
    key = os.getenv("PEXELS_API_KEY")
    if not key:
        return []
    try:
        r = requests.get("https://api.pexels.com/v1/search", headers={"Authorization": key}, timeout=30,
                         params={"query": query, "per_page": limit})
        out = []
        for p in r.json().get("photos", []):
            out.append(dict(source="pexels", title=p.get("alt") or query, url=(p.get("src") or {}).get("large2x") or
                            (p.get("src") or {}).get("large"), page=p.get("url", ""), license="Pexels License",
                            license_url="https://www.pexels.com/license/", author=p.get("photographer") or "unknown",
                            desc=p.get("alt") or ""))
        return out
    except Exception as e:
        log.info("Pexels search failed: %s", e)
        return []


def pixabay_search(query: str, limit: int = 8) -> list[dict]:
    key = os.getenv("PIXABAY_API_KEY")
    if not key:
        return []
    try:
        r = requests.get("https://pixabay.com/api/", timeout=30, params={"key": key, "q": query, "image_type": "photo",
                                                                          "per_page": limit, "safesearch": "true"})
        return [dict(source="pixabay", title=h.get("tags") or query, url=h.get("largeImageURL") or h.get("webformatURL"),
                     page=h.get("pageURL", ""), license="Pixabay Content License",
                     license_url="https://pixabay.com/service/license-summary/", author=h.get("user") or "unknown",
                     desc=h.get("tags") or "") for h in r.json().get("hits", [])]
    except Exception as e:
        log.info("Pixabay search failed: %s", e)
        return []


def _names_query(c: dict, terms: list[str]) -> bool:
    t = f"{c.get('title', '')} {c.get('desc', '')}".lower()
    return all(term.lower() in t for term in terms) if terms else True


def needs_credit(meta: dict) -> bool:
    lic = str(meta.get("license", "")).lower()
    return not (lic.startswith("cc0") or "public domain" in lic or lic.startswith("pd") or "pexels" in lic or "pixabay" in lic)


def credit_line(meta: dict) -> str | None:
    if not needs_credit(meta):
        return None
    src = {"wikimedia-commons": "Wikimedia Commons"}.get(meta.get("source"), "Openverse")
    return f"\"{meta.get('title', '')[:80]}\" by {meta.get('author', 'unknown')}, {meta.get('license')}, via {src}: {meta.get('page', '')}"


def fetch(query: str, must: list[str] | None = None, orientation: str = "any", context: str = "",
          vision: bool = True) -> dict | None:
    """-> {"file", "path", "query", "source", "title", "page", "license", "author", "credit"} or None."""
    query = re.sub(r"\s+", " ", str(query or "")).strip()
    if len(query) < 3:
        return None
    c0 = cached(query)
    if c0:
        return None if c0.get("none") else {**c0, "path": str(LIB / c0["file"])}
    must = must if must is not None else [w for w in re.findall(r"[A-Za-z]{4,}", query) if w.lower() not in _STOP][:2]
    cands = []
    for fn in (commons_search, openverse_search, pexels_search, pixabay_search):
        try:
            got = [c for c in fn(query) if c.get("url") and not BAD_TITLE.search(c.get("title", ""))
                   and _names_query(c, must)]
        except Exception as e:
            log.info("%s failed: %s", fn.__name__, e)
            got = []
        cands += got[:4]
        if len(cands) >= 6:
            break
    slug = slugify(query)
    LIB.mkdir(parents=True, exist_ok=True)
    for c in cands[:6]:
        try:
            img = _get_image(c["url"])
        except Exception as e:
            log.debug("download failed %s: %s", c["url"], e)
            continue
        w, h = img.size
        if min(w, h) < 360:
            continue
        if orientation == "landscape" and w < h * 0.9:
            continue
        if vision and vision_check(img.convert("RGBA"), query, context) is False:
            log.info("photo for %r rejected by vision check: %s", query, c["title"][:60])
            continue
        img = img.convert("RGB")
        k = MAX_SIDE / max(w, h)
        if k < 1:
            img = img.resize((int(w * k), int(h * k)), Image.LANCZOS)
        fname = f"{slug}.scene.jpg"
        for q in (82, 72, 62):
            img.save(LIB / fname, "JPEG", quality=q, optimize=True, progressive=True)
            if (LIB / fname).stat().st_size < 260_000:
                break
        meta = {k: c.get(k, "") for k in ("source", "title", "page", "license", "license_url", "author")}
        meta.update(file=fname, query=query)
        meta["credit"] = credit_line(meta)
        _meta_path(slug).write_text(json.dumps(meta, indent=1))
        log.info("photo for %r: %s '%s' (%s)", query, c["source"], c["title"][:60], c["license"])
        return {**meta, "path": str(LIB / fname)}
    _meta_path(slug).write_text(json.dumps({"none": True, "query": query}))     # remember misses (no re-search)
    log.info("no licensed photo names %r", query)
    return None


# ------------------------------------------------------------------ choosing photo scenes
_PROPER = re.compile(r"(?<![.!?]\s)(?<!^)\b([A-Z][a-z]{2,}(?:\s+(?:of|the|de|del|da)?\s*[A-Z][a-z]{2,})*)")


def scene_query(text_en: str, topic: str) -> tuple[str, list[str]]:
    """Proper names in the line (Madagascar, Western Ghats) are the safest photo subjects; else the topic."""
    names = [n.strip() for n in _PROPER.findall(text_en or "") if n.split()[0].lower() not in _STOP]
    names = [n for n in names if n.lower() not in ("tell", "comments", "scientists", "today", "imagine")]
    if names:
        n = max(names, key=len)
        return n, [w for w in n.split() if len(w) > 2 and w.lower() not in _STOP][:2]
    return topic, None


def _subject_of(key: str) -> tuple[str | None, str | None]:
    """'img:kovalam-lighthouse.card.webp' -> ('Kovalam lighthouse', 'card') from the library metadata."""
    try:
        f = str(key)[4:]
        meta = json.loads((LIB / (f.rsplit(".", 1)[0] + ".json")).read_text())
        return meta.get("subject"), meta.get("style")
    except Exception:
        return None, None


def assign(specs: list[dict], scenes: list[dict], topic: str, mode: str, max_photos: int | None = None,
           texts_en: list[str] | None = None) -> list[str]:
    """Turn some scenes into real-photo scenes (framed card + Ken Burns). Returns credit lines.
    Order of preference: scenes whose subject already has a verified licensed picture (the subject resolver found it,
    so the photo is known to be right), then data scenes that only show pictograms. Never the title scene or quiz /
    myth / rank cards; never two photo scenes in a row; at most ~40% of the video."""
    max_photos = max_photos if max_photos is not None else (4 if mode == "short" else 10)
    max_photos = min(max_photos, max(1, int(len(specs) * 0.4)))
    if max_photos <= 0 or os.getenv("SCENE_PHOTOS", "1") == "0":
        return []
    texts_en = texts_en or [sc.get("text_en") or sc.get("text") or "" for sc in scenes]
    ranked = []
    for i, sp in enumerate(specs):
        t = str(sp.get("type", "icon")).lower()
        if i == 0 or t in ("title", "quiz", "reveal", "myth", "fact", "myth_fact", "rank", "versus"):
            continue
        keys = list(dict.fromkeys(re.findall(r'img:[^"\s]+', json.dumps(sp))))
        subj, style = (None, None)
        for k in keys:
            subj, style = _subject_of(k)
            if subj:
                break
        prio = 0 if subj else (1 if t not in ("story", "character", "map", "timeline", "counter", "compare") else 9)
        if prio < 9:
            ranked.append((prio, i, subj, style, keys[0] if keys else None))
    ranked.sort(key=lambda x: (x[0], x[1]))
    chosen, credits, used = [], [], set()
    for prio, i, subj, style, key in ranked:
        if len(chosen) >= max_photos:
            break
        if any(abs(i - j) < 2 for j in chosen):
            continue
        if subj:
            q, must = subj, [w for w in re.findall(r"[A-Za-z]{4,}", subj) if w.lower() not in _STOP][:2]
        else:
            q, must = scene_query(texts_en[i], topic)
        if q.lower() in used:
            continue
        try:
            ph = fetch(q, must, orientation="any", context=texts_en[i])
        except Exception as e:
            log.info("photo fetch failed for %r: %s", q, e)
            ph = None
        if not ph:
            continue
        used.add(q.lower())
        old = dict(specs[i])
        specs[i] = {"type": "photo", "photo": ph["file"], "label": str(old.get("label") or q)[:40], "bg": old.get("bg"),
                    "credit": f"{str(ph.get('author', ''))[:40]} / {ph.get('license', '')}" if ph.get("credit") else None,
                    "cutout": key if key and style == "photo" else None, "seed": i, "was": old.get("type")}
        chosen.append(i)
        if ph.get("credit") and ph["credit"] not in credits:
            credits.append(ph["credit"])
    if chosen:
        log.info("Real photo scenes: %s", ", ".join(str(i + 1) for i in sorted(chosen)))
    return credits
