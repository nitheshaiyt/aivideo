"""Subject asset resolver: real pictures for specific subjects (a tardigrade, the Colosseum, a mantis shrimp) that no
emoji depicts correctly. Free sources only, in priority order:

1. AI cutout via Pollinations (theme-styled prompt, plain background -> keyed out). ONLY in a manual run with the
   "AI cartoon subjects" style (ASSET_AI_RUN=1) and POLLINATIONS_TOKEN (gen.pollinations.ai, sk_ key), or
   ASSET_AI_ANON=1 for the anonymous endpoint. No other run ever sends the token.
2. Openly licensed images from Wikimedia Commons and Openverse (CC0 / public domain / CC BY / CC BY-SA only;
   attribution is stored and appended to the video description). Backgrounds are removed with the free u2netp
   model (4.6 MB ONNX, onnxruntime) or by keying a solid background.
3. Nothing: the caller only keeps an emoji when the subject is generic (fire, clock, rocket).

Every result passes a quality gate (alpha coverage, one main blob, not cut off at the edges) and, when a free
vision model is available (GEMINI_API_KEY; POLLINATIONS_TOKEN only in cartoon runs), a "does this picture show
<subject>?" check.
Results live in assets/library/<slug>.<style>.webp + .json, which the workflows commit back so recurring subjects
look the same in every video.
"""
from __future__ import annotations

import base64
import io
import json
import logging
import os
import re
import time
from collections import deque
from pathlib import Path
from urllib.parse import quote

import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFilter

from .. import llm
from ..config import ASSETS_DIR, DATA_DIR

log = logging.getLogger("shortsgen.assets")
LIB = ASSETS_DIR / "library"
MODEL_DIR = DATA_DIR / "models"
U2NETP_URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx"
from ..config import wiki_headers  # noqa: E402

UA = wiki_headers("pictures")
MAX_PX = 512
OK_LICENSE = re.compile(r"^(cc0|pdm?|public domain|cc[ -]?by(-sa)?([ -]?\d(\.\d)?)?( [a-z]{2,})?|by|by-sa)$", re.I)
BAD_TITLE = re.compile(r"\b(map|distribution|range|logo|diagram|chart|graph|stamp|coin|flag|coat of arms|skeleton|"
                       r"label(l)?ed|text|poster|cover|icon|svg|comparison|size|scale bar|plate|book|page|drawing of)\b", re.I)


def slugify(s: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")
    return s[:60] or "subject"


# ------------------------------------------------------------------ library

def _meta_path(slug: str, style: str) -> Path:
    return LIB / f"{slug}.{style}.json"


def lookup(subject: str, style: str, aliases=()) -> dict | None:
    """A cached asset for this subject: same style first, then a real photo (style 'photo').
    AI (Pollinations) drawings are only returned in an 'AI cartoon subjects' run."""
    if not LIB.exists():
        return None
    slugs = [slugify(subject)] + [slugify(a) for a in aliases if a]
    ok = (lambda m: ai_run() or m.get("source") != "pollinations")
    for st in (style, "photo"):
        for sl in slugs:
            p = _meta_path(sl, st)
            if p.exists() and (LIB / json.loads(p.read_text())["file"]).exists() and ok(json.loads(p.read_text())):
                return json.loads(p.read_text())
    wanted = set(slugs)
    for p in LIB.glob("*.json"):   # alias index (e.g. "water bear" -> tardigrade)
        try:
            m = json.loads(p.read_text())
        except Exception:
            continue
        if m.get("style") in (style, "photo") and ok(m) and wanted & {slugify(a) for a in m.get("aliases", [])}:
            if (LIB / m["file"]).exists():
                return m
    return None


def _save(img: Image.Image, subject: str, style: str, meta: dict, aliases=()) -> dict:
    LIB.mkdir(parents=True, exist_ok=True)
    slug = slugify(subject)
    name = f"{slug}.{style}.webp"            # lossy WebP with alpha: ~20-60 KB, keeps the repo small
    img = finalize(img)
    out = LIB / name
    img.save(out, "WEBP", quality=88, method=6)
    if out.stat().st_size > 150_000:
        img.thumbnail((384, 384), Image.LANCZOS)
        img.save(out, "WEBP", quality=80, method=6)
    meta = dict(meta, subject=subject, slug=slug, style=style, file=name,
                aliases=sorted({a.lower() for a in aliases if a}), created=time.strftime("%Y-%m-%d"),
                size=list(img.size))
    _meta_path(slug, style).write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
    return meta


# ------------------------------------------------------------------ background removal

_session = None


def _u2netp():
    global _session
    if _session is None:
        import onnxruntime as ort   # optional dependency
        p = MODEL_DIR / "u2netp.onnx"
        if not p.exists():
            MODEL_DIR.mkdir(parents=True, exist_ok=True)
            r = requests.get(U2NETP_URL, timeout=120)
            r.raise_for_status()
            p.write_bytes(r.content)
        so = ort.SessionOptions()
        so.intra_op_num_threads = 2
        _session = ort.InferenceSession(str(p), so, providers=["CPUExecutionProvider"])
    return _session


def u2net_mask(img: Image.Image) -> np.ndarray:
    s = _u2netp()
    x = np.asarray(img.convert("RGB").resize((320, 320), Image.LANCZOS), np.float32) / 255.0
    x = (x - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
    x = x.transpose(2, 0, 1)[None].astype(np.float32)
    d = s.run(None, {s.get_inputs()[0].name: x})[0][0, 0]
    d = (d - d.min()) / max(1e-6, d.max() - d.min())
    m = Image.fromarray((d * 255).astype(np.uint8)).resize(img.size, Image.LANCZOS)
    a = np.asarray(m, np.float32) / 255.0
    return np.clip((a - 0.15) / 0.7, 0, 1)            # crisper edge


def _border(arr: np.ndarray) -> np.ndarray:
    return np.concatenate([arr[0], arr[-1], arr[:, 0], arr[:, -1]])


def key_mask(img: Image.Image, tol: float = 34.0) -> np.ndarray | None:
    """Flood-fill a solid/near-solid background from the image border. None if the border isn't uniform."""
    rgb = np.asarray(img.convert("RGB"), np.float32)
    b = _border(rgb)
    med = np.median(b, axis=0)
    if np.mean(np.linalg.norm(b - med, axis=1) < tol) < 0.85:
        return None
    dist = np.linalg.norm(rgb - med, axis=2)
    bg = Image.fromarray(((dist < tol) * 255).astype(np.uint8))
    h, w = rgb.shape[:2]
    for x, y in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1), (w // 2, 0), (w // 2, h - 1), (0, h // 2), (w - 1, h // 2)]:
        if bg.getpixel((x, y)) == 255:
            ImageDraw.floodfill(bg, (x, y), 128)
    m = (np.asarray(bg) != 128).astype(np.float32)
    soft = np.asarray(Image.fromarray((m * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.2)), np.float32) / 255
    return soft


def cutout(img: Image.Image, prefer_key: bool = False) -> tuple[Image.Image, str]:
    img = img.convert("RGBA")
    a0 = np.asarray(img)[..., 3]
    if (a0 < 20).mean() > 0.08:                       # already transparent (Commons PNG cutouts)
        return keep_main(img), "alpha"
    m = key_mask(img) if prefer_key else None
    how = "key"
    if m is None or not (0.04 < m.mean() < 0.9):
        try:
            m, how = u2net_mask(img), "u2netp"
        except Exception as e:                        # onnxruntime missing / offline
            log.warning("u2netp unavailable (%s); keying instead", e)
            m, how = key_mask(img, tol=48) if m is None else m, "key"
            if m is None:
                return img, "none"
    arr = np.asarray(img).copy()
    arr[..., 3] = (np.minimum(arr[..., 3] / 255.0, m) * 255).astype(np.uint8)
    return keep_main(Image.fromarray(arr)), how


def _components(mask: np.ndarray) -> list[np.ndarray]:
    """4-connected components of a small boolean mask, biggest first."""
    seen = np.zeros_like(mask)
    comps = []
    h, w = mask.shape
    for y0, x0 in zip(*np.nonzero(mask)):
        if seen[y0, x0]:
            continue
        q, pts = deque([(y0, x0)]), []
        seen[y0, x0] = True
        while q:
            y, x = q.popleft()
            pts.append((y, x))
            for yy, xx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if 0 <= yy < h and 0 <= xx < w and mask[yy, xx] and not seen[yy, xx]:
                    seen[yy, xx] = True
                    q.append((yy, xx))
        comps.append(np.array(pts))
    return sorted(comps, key=len, reverse=True)


def keep_main(img: Image.Image, rel: float = 0.1) -> Image.Image:
    """Drop small detached bits (figure letters, labels, specks) and keep the main subject blob(s)."""
    arr = np.asarray(img).copy()
    a = arr[..., 3]
    S = 256
    sc = min(1.0, S / max(a.shape))
    sh = (max(1, int(a.shape[1] * sc)), max(1, int(a.shape[0] * sc)))
    small = np.asarray(Image.fromarray(a).resize(sh, Image.BILINEAR)) > 90
    comps = _components(small)
    if len(comps) < 2:
        return img
    keep = np.zeros_like(small)
    for c in comps:
        if len(c) >= rel * len(comps[0]):
            keep[c[:, 0], c[:, 1]] = True
    km = Image.fromarray(keep.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(3)).resize(a.shape[::-1], Image.BILINEAR)
    arr[..., 3] = (a * (np.asarray(km) / 255.0)).astype(np.uint8)
    return Image.fromarray(arr)


def finalize(img: Image.Image) -> Image.Image:
    a = np.asarray(img)[..., 3]
    ys, xs = np.nonzero(a > 12)
    if len(xs):
        img = img.crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))
    img.thumbnail((MAX_PX, MAX_PX), Image.LANCZOS)
    return img


# ------------------------------------------------------------------ quality gate

ROUND = re.compile(r"\b(planet|earth|moon|sun|mercury|venus|mars|jupiter|saturn|uranus|neptune|pluto|ceres|star|"
                   r"asteroid|comet|ball|sphere|orb|globe|coin|cell|egg|bubble|eye|wheel|pizza|donut|doughnut|orange|"
                   r"cookie|plate|clock|button|pearl|marble|ring|disc|disk|round|spherical)s?\b", re.I)


def quality(img: Image.Image, round_ok: bool = False) -> tuple[float, str]:
    """0..1 score from alpha only (no vision model): one solid main blob, sensible coverage, not cut off.
    round_ok: the subject IS round (a planet, a cell, a coin), so a disc shape is not a red flag."""
    a = np.asarray(img.convert("RGBA"))[..., 3] > 100
    cov = a.mean()
    if cov < 0.04:
        return 0.0, f"almost empty ({cov:.0%})"
    if cov > 0.92:
        return 0.0, "background not removed"
    small = np.asarray(Image.fromarray(a.astype(np.uint8) * 255).resize((96, 96), Image.NEAREST)) > 0
    seen = np.zeros_like(small)
    best = 0
    for y0, x0 in zip(*np.nonzero(small)):
        if seen[y0, x0]:
            continue
        q, n = deque([(y0, x0)]), 0
        seen[y0, x0] = True
        while q:
            y, x = q.popleft()
            n += 1
            for yy, xx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if 0 <= yy < 96 and 0 <= xx < 96 and small[yy, xx] and not seen[yy, xx]:
                    seen[yy, xx] = True
                    q.append((yy, xx))
        best = max(best, n)
    main = best / max(1, small.sum())
    edges = sum(float(e.mean() > 0.35) for e in (a[0], a[-1], a[:, 0], a[:, -1]))
    ys, xs = np.nonzero(a)
    bw, bh = xs.max() - xs.min() + 1, ys.max() - ys.min() + 1
    fill = a.sum() / float(bw * bh)                       # 1.0 = a rectangle chunk of background
    ell = a.sum() / (np.pi / 4 * bw * bh)                 # ~1.0 = a disc (microscope field, porthole, badge)
    shape = 1.0
    if 0.94 < ell < 1.06 and 0.85 < bw / bh < 1.18 and not round_ok:
        shape = 0.2
    elif fill > 0.9:
        shape = 0.45
    elif fill > 0.8:
        shape = 0.8
    score = min(1.0, main) * (1 - 0.22 * edges) * (1.0 if 0.12 < cov < 0.8 else 0.75) * shape
    return score, f"coverage {cov:.0%}, main blob {main:.0%}, cut edges {int(edges)}, fill {fill:.2f}, disc {ell:.2f}"


def _small_jpeg_b64(img: Image.Image, px: int = 256) -> str:
    im = Image.new("RGB", img.size, (255, 255, 255))
    im.paste(img, mask=img.split()[-1] if img.mode == "RGBA" else None)
    im.thumbnail((px, px))
    bio = io.BytesIO()
    im.save(bio, "JPEG", quality=70)
    return base64.b64encode(bio.getvalue()).decode()


def vision_check(img: Image.Image, subject: str, context: str = "", era: str | None = None) -> bool | None:
    """True/False from a free vision model when a key is configured, else None (unknown). Strict: the picture must
    clearly show EXACTLY the subject as its main content (not an associated thing), and a modern-era subject must look
    modern."""
    q = (f"Video context: {context[:200]}\n" if context else "") + (
        f"Does this picture clearly and unmistakably show exactly a {subject} as its main subject - the whole thing, "
        "recognisable, not a related or associated object, not a part, not a symbol, not text, a diagram or a person? "
        + ("The context is present-day: answer modern=false if it looks clearly outdated (CRT TV, rotary phone, "
           "old car for a modern topic). " if era == "modern" else "")
        + 'Reply JSON only: {"match": true or false, "exact": true or false, "modern": true or false, "shows": "few words"}')
    if os.getenv("ASSET_VISION") == "off":
        return None
    try:
        txt = None
        if os.getenv("GEMINI_API_KEY"):
            models = [m for m in (os.getenv("GEMINI_VISION_MODEL") or "").split(",") if m] + [
                "gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-flash-lite-latest"]
            for model in dict.fromkeys(models):
                r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                  headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]}, timeout=60,
                                  json={"contents": [{"parts": [{"text": q}, {"inline_data": {
                                      "mime_type": "image/jpeg", "data": _small_jpeg_b64(img)}}]}],
                                        "generationConfig": {"responseMimeType": "application/json", "temperature": 0}})
                if r.status_code in (404, 429, 500, 503):     # retired / busy model: try the next one
                    continue
                r.raise_for_status()
                txt = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"]
                              if not p.get("thought"))
                break
        elif ai_run() and os.getenv("POLLINATIONS_TOKEN"):
            # the token is only spent inside the manually chosen "AI cartoon subjects" style
            r = requests.post("https://gen.pollinations.ai/v1/chat/completions", timeout=60,
                              headers={"Authorization": f"Bearer {os.environ['POLLINATIONS_TOKEN']}"},
                              json={"model": os.getenv("POLLINATIONS_VISION_MODEL", "openai"), "messages": [{"role": "user", "content": [
                                  {"type": "text", "text": q},
                                  {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + _small_jpeg_b64(img)}}]}]})
            r.raise_for_status()
            txt = r.json()["choices"][0]["message"]["content"]
        if not txt:
            return None
        d = llm.parse_json(txt)
        ok = bool(d.get("match")) and d.get("exact", True) is not False and not (era == "modern" and d.get("modern") is False)
        log.info("vision check '%s': %s (%s%s)", subject, ok, d.get("shows"),
                 "; outdated for a modern topic" if era == "modern" and d.get("modern") is False else "")
        return ok
    except Exception as e:
        log.warning("vision check failed (%s); skipping vision checks for this run", e)
        os.environ["ASSET_VISION"] = "off"
        return None


# ------------------------------------------------------------------ sources

def _get_image(url: str, timeout: int = 60) -> Image.Image:
    for k in range(3):
        r = requests.get(url, headers=UA, timeout=timeout)
        if r.status_code != 429:
            break
        time.sleep(2 + 3 * k)                          # Wikimedia rate limit: back off politely
    r.raise_for_status()
    if not r.headers.get("content-type", "").startswith("image"):
        raise RuntimeError(f"not an image ({r.headers.get('content-type')}): {r.text[:160]}")
    img = Image.open(io.BytesIO(r.content))
    img.load()
    return img


def ai_run() -> bool:
    """True ONLY for a manual dashboard run where the user explicitly chose the 'AI cartoon subjects' style.
    The pipeline sets ASSET_AI_RUN=1 in that single case; scheduled runs and every other style never do, so they
    never call Pollinations for drawings nor reuse AI drawings from the library."""
    return os.getenv("ASSET_AI_RUN") == "1"


def ai_enabled() -> bool:
    return ai_run() and (bool(os.getenv("POLLINATIONS_TOKEN")) or os.getenv("ASSET_AI_ANON") == "1")


def ai_cutouts(subject: str, look: str, style_hint: str, n: int = 2) -> list[tuple[Image.Image, dict]]:
    prompt = (f"{style_hint or 'cute flat vector cartoon'} of a {subject}" + (f" ({look})" if look else "") +
              ", single full-body subject centered, isolated on a plain solid white background, no text, no frame, "
              "no shadow, sticker style, accurate anatomy")
    out = []
    tok = os.getenv("POLLINATIONS_TOKEN") if ai_run() else None     # never spent outside the cartoon style
    if not ai_run():
        return []
    for k in range(n):
        seed = 1000 + k * 7919 + sum(map(ord, subject))
        params = {"width": 768, "height": 768, "seed": seed, "nologo": "true", "private": "true", "enhance": "false"}
        if tok:
            url = "https://gen.pollinations.ai/image/" + quote(prompt[:900])
            params["model"] = os.getenv("POLLINATIONS_ASSET_MODEL", "flux")
        else:
            url = "https://image.pollinations.ai/prompt/" + quote(prompt[:900])
        try:
            r = requests.get(url, params=params, timeout=180,
                             headers={**UA, **({"Authorization": f"Bearer {tok}"} if tok else {})})
            if r.status_code in (401, 402, 403):
                raise RuntimeError(f"Pollinations refused the token (HTTP {r.status_code}): {r.text[:200]} - check the "
                                   "key's balance/permissions at https://enter.pollinations.ai")
            if r.status_code in (429, 503):
                time.sleep(12)
                r = requests.get(url, params=params, timeout=180, headers={**UA, **({"Authorization": f"Bearer {tok}"} if tok else {})})
            r.raise_for_status()
            img = Image.open(io.BytesIO(r.content))
            img.load()
            if not tok:   # crop the classic-API watermark corner band
                w, h = img.size
                img = img.crop((0, 0, w, int(h * 0.93)))
            out.append((img, {"source": "pollinations", "license": "AI-generated (Pollinations)", "prompt": prompt,
                              "model": (img.getexif().get(271) if hasattr(img, "getexif") else None) or params.get("model", "classic")}))
        except Exception as e:
            log.warning("Pollinations asset failed for '%s': %s", subject, e)
    return out


def _clean_html(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s or "")).strip()


def commons_search(query: str, limit: int = 12) -> list[dict]:
    try:
        r = requests.get("https://commons.wikimedia.org/w/api.php", headers=UA, timeout=30, params=dict(
            action="query", format="json", generator="search", gsrsearch=f"{query} filetype:bitmap", gsrnamespace=6,
            gsrlimit=limit, prop="imageinfo", iiprop="url|extmetadata|size|mime", iiurlwidth=800))
        pages = (r.json().get("query") or {}).get("pages", {}).values()
    except Exception as e:
        log.warning("Commons search failed: %s", e)
        return []
    out = []
    for p in sorted(pages, key=lambda p: p.get("index", 99)):
        ii = (p.get("imageinfo") or [{}])[0]
        m = ii.get("extmetadata", {})
        lic = _clean_html(m.get("LicenseShortName", {}).get("value", ""))
        if not OK_LICENSE.match(lic.lower().replace("public domain mark", "pdm")) or ii.get("mime") not in ("image/jpeg", "image/png", "image/webp"):
            continue
        if min(ii.get("width", 0), ii.get("height", 0)) < 250:
            continue
        out.append(dict(source="wikimedia-commons", title=p["title"].removeprefix("File:"), url=ii.get("thumburl") or ii["url"],
                        page=ii.get("descriptionurl", ""), license=lic, license_url=m.get("LicenseUrl", {}).get("value", ""),
                        author=_clean_html(m.get("Artist", {}).get("value", ""))[:120] or "unknown",
                        desc=_clean_html(m.get("ImageDescription", {}).get("value", ""))[:200], mime=ii.get("mime")))
    return out


def openverse_search(query: str, limit: int = 10) -> list[dict]:
    try:
        r = requests.get("https://api.openverse.org/v1/images/", headers=UA, timeout=30,
                         params=dict(q=query, license="cc0,pdm,by,by-sa", page_size=limit, mature="false"))
        res = r.json().get("results", [])
    except Exception as e:
        log.warning("Openverse search failed: %s", e)
        return []
    out = []
    for x in res:
        lic = f"{'CC ' if x.get('license') not in ('cc0', 'pdm') else ''}{x.get('license', '').upper()} {x.get('license_version') or ''}".strip()
        out.append(dict(source=f"openverse/{x.get('source')}", title=x.get("title") or "", url=x.get("url"),
                        page=x.get("foreign_landing_url") or "", license=lic, license_url=x.get("license_url") or "",
                        author=(x.get("creator") or "unknown")[:120], desc=", ".join(t.get("name", "") for t in (x.get("tags") or [])[:8])))
    return out


def _saturation(img: Image.Image) -> float:
    hsv = np.asarray(img.convert("RGB").resize((64, 64)).convert("HSV"), dtype=np.float32)
    return float(hsv[..., 1].mean() / 255.0)


def _card_from(ranked: list[dict], subject: str, src: str, vc=None) -> dict | None:
    dull = None
    for k, c in enumerate(ranked[:4]):
        try:
            img = _get_image(c["url"])
        except Exception as e:
            log.debug("download failed %s: %s", c["url"], e)
            continue
        if min(img.size) < 300 or img.size[0] < img.size[1] * 0.7:    # scenery: landscape-ish photos only
            continue
        if _saturation(img) < 0.12 and k < len(ranked[:4]) - 1:       # grey/black-and-white: keep looking
            dull = dull or c
            continue
        if (vc or (lambda im: vision_check(im, subject)))(img.convert("RGBA")) is False:
            continue
        log.info("asset '%s': %s photo card '%s' (%s)", subject, src, c["title"][:60], c["license"])
        meta = {k: c[k] for k in ("source", "title", "page", "license", "license_url", "author")}
        return _save(photo_card(img), subject, "card", dict(meta, cutout="card", quality=0.7), [])
    return None


def _best_list(d) -> list | None:
    """The ranker's pick list. Models often answer a bare list ([3, 0, 5] -> parsed as {"items": [...]}), an int, or
    use another key ("indices", "picks") - all of these are fine (this was the 'missing best' warning)."""
    if not isinstance(d, dict):
        return None
    for k in ("best", "items", "indices", "index", "picks", "selected", "order"):
        v = d.get(k)
        if isinstance(v, (int, str)) and str(v).strip().isdigit():
            v = [v]
        if isinstance(v, list):
            out = []
            for x in v:
                if isinstance(x, dict):
                    x = x.get("index", x.get("i"))
                if x is not None and str(x).strip().isdigit():
                    out.append(int(str(x).strip()))
            if out or k == "best":
                return out
    return None


def _rank(subject: str, look: str, cands: list[dict], scenic: bool = False, era: str | None = None) -> list[dict]:
    """Prefer titles that name the subject and aren't maps/diagrams; let the LLM pick the best few by text."""
    words = [w for w in re.findall(r"[a-z]{3,}", subject.lower())]

    def h(c):
        t = (c["title"] + " " + c["desc"]).lower()
        s = sum(w in t for w in words) / max(1, len(words))
        s -= 0.6 * bool(BAD_TITLE.search(c["title"]))
        s += 0.15 * (c.get("mime") == "image/png")
        return s
    need = 0.99 if len(words) <= 2 else 0.66            # every word of a short name must appear (no "Rosetta" for "European spacecraft")
    if scenic:
        need = 0.5                                       # "ocean wave": "Ocean waves at sunset.jpg" is fine
    strict = sorted([c for c in cands if h(c) + 0.6 * bool(BAD_TITLE.search(c["title"])) - 0.15 * (c.get("mime") == "image/png") >= need
                     and h(c) > 0.2], key=h, reverse=True)[:14]
    if not strict and cands and len(words) >= 2:
        # nothing names every word (e.g. "cloud infrastructure"): keep the closest titles; the vision check still
        # has to confirm the picture before it is used
        strict = sorted([c for c in cands if h(c) >= 0.5], key=h, reverse=True)[:6]
    cands = strict
    if len(cands) <= 2:
        return cands
    listing = "\n".join(f"{i}. {c['title'][:90]} | {c['desc'][:110]}" for i, c in enumerate(cands))
    try:
        d = llm.complete_json(
            f"We need ONE clear picture of a {subject}" + (f" ({look})" if look else "") +
            (" to show as a framed photo in an animated explainer video. Prefer a beautiful, typical, well-lit photo "
             "of it." if scenic else " to cut out and show in an animated explainer video.") + " From these openly licensed image files, pick up to 4 that most likely show the "
            "whole subject clearly, alone, as a photo, render or illustration (NOT a map, diagram, chart, text, "
            "skeleton, specimen label, close-up of a part, or a different thing). Best first." +
            (" The video is about the PRESENT DAY: prefer a modern, current-looking example (e.g. a flat-screen TV, "
             "not a CRT)." if era == "modern" else "") + "\n\n" + listing +
            '\n\nReturn JSON: {"best": [index, ...]}',
            "You are a meticulous photo editor. Reply with strict JSON only.",
            lambda d: None if _best_list(d) is not None else "missing 'best'", temperature=0.1, attempts=2)
        order = [int(i) for i in _best_list(d) if str(i).isdigit() and int(i) < len(cands)]
        return [cands[i] for i in dict.fromkeys(order)] + [c for i, c in enumerate(cands) if i not in order][:2]
    except Exception as e:
        log.debug("LLM rank failed: %s", e)
        return cands


# ------------------------------------------------------------------ photo cards (scenery, or no clean cutout)

def photo_card(img: Image.Image, aspect: float = 4 / 3, size: int = 640) -> Image.Image:
    """A real photo as a framed card: centre crop, rounded corners (alpha), so the theme's sticker outline frames it.
    Used for scenery (ocean, desert, volcano) that can't be cut out, and as a fallback for specific subjects."""
    img = img.convert("RGB")
    w, h = img.size
    if w / h > aspect:
        nw = int(h * aspect)
        img = img.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
    else:
        nh = int(w / aspect)
        top = max(0, (h - nh) // 3)                    # keep a bit more of the top (sky/head) than the bottom
        img = img.crop((0, top, w, top + nh))
    img = img.resize((size, int(size / aspect)), Image.LANCZOS)
    mask = Image.new("L", img.size, 0)
    from PIL import ImageDraw
    r = int(min(img.size) * 0.09)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.size[0] - 1, img.size[1] - 1), r, fill=255)
    out = img.convert("RGBA")
    out.putalpha(mask)
    return out


# ------------------------------------------------------------------ main entry

def resolve(subject: str, look: str = "", style: str = "cartoon", style_hint: str = "", aliases=(),
            min_quality: float = 0.55, scenic: bool = False, context: str = "", era: str | None = None,
            exclude=()) -> dict | None:
    """Return library metadata for a picture of `subject` (cached, AI cutout or openly licensed photo), or None.
    scenic=True: a place/landscape/phenomenon (ocean, desert, lightning) -> a framed photo card instead of a cutout.
    Specific subjects without a clean cutout also fall back to a photo card of the best verified photo."""
    hit = lookup(subject, style, aliases) or (lookup(subject, "card", aliases) if not ai_run() else None)
    if hit and hit.get("file") in set(exclude or ()):
        hit = None
    if hit and era == "modern" and not hit.get("modern_ok"):
        try:                                       # cached picture from an older topic: must look modern here
            if vision_check(Image.open(LIB / hit["file"]).convert("RGBA"), subject, context, era) is False:
                log.info("asset library hit for '%s' looks outdated for this topic - searching again", subject)
                hit = None
        except Exception:
            pass
    if hit:
        log.info("asset library hit: %s -> %s", subject, hit["file"])
        return hit
    vc = lambda im: vision_check(im, subject, context, era)       # noqa: E731
    order = [s.strip() for s in (os.getenv("ASSET_SOURCES") or "ai,commons,openverse").split(",") if s.strip()]
    tried = []
    for src in order:
        if src == "ai":
            if not ai_enabled() or scenic:
                continue
            cands = ai_cutouts(subject, look, style_hint)
            for img, meta in cands:
                cut, how = cutout(img, prefer_key=True)
                q, why = quality(cut)
                tried.append(f"ai:{q:.2f}")
                if q >= min_quality and vc(cut) is not False:
                    log.info("asset '%s': AI cutout (%s, q=%.2f, %s)", subject, how, q, why)
                    return _save(cut, subject, style, dict(meta, cutout=how, quality=round(float(q), 2)), aliases)
        elif src in ("commons", "openverse"):
            search = commons_search if src == "commons" else openverse_search
            cands = (search(f"modern {subject}") if era == "modern" else []) + search(subject)
            best = None
            ranked = _rank(subject, look, cands, scenic=scenic, era=era)
            if scenic:
                card = _card_from(ranked, subject, src, vc)
                if card:
                    return card
                continue
            round_ok = bool(ROUND.search(f"{subject} {look}"))
            fallback = None
            for c in ranked[:5]:
                try:
                    img = _get_image(c["url"])
                except Exception as e:
                    log.debug("download failed %s: %s", c["url"], e)
                    continue
                if min(img.size) < 200:
                    continue
                img.thumbnail((900, 900), Image.LANCZOS)
                fallback = fallback or (img.copy(), c)
                cut, how = cutout(img)
                q, why = quality(cut, round_ok=round_ok)
                q += 0.08 * (how == "alpha")                  # a ready-made transparent cutout is the safest
                tried.append(f"{src}:{q:.2f}")
                log.info("candidate %s '%s': q=%.2f (%s; %s)", src, c["title"][:50], q, how, why)
                if q < min_quality or (best and q <= best[0]):
                    continue
                if vc(cut) is False:
                    continue
                best = (q, c, cut, how)
                if q > 0.9:
                    break
            if best:
                q, c, cut, how = best
                log.info("asset '%s': %s '%s' (%s, %s, q=%.2f)", subject, src, c["title"][:60], c["license"], how, q)
                meta = {k: c[k] for k in ("source", "title", "page", "license", "license_url", "author")}
                return _save(cut, subject, "photo", dict(meta, cutout=how, quality=round(float(q), 2)), aliases)
            if fallback and os.getenv("ASSET_CARD_FALLBACK", "1") == "1":
                img, c = fallback                      # no clean cutout: show the real photo as a framed card instead
                if vc(img.convert("RGBA")) is not False:
                    log.info("asset '%s': %s photo card '%s' (no clean cutout)", subject, src, c["title"][:60])
                    meta = {k: c[k] for k in ("source", "title", "page", "license", "license_url", "author")}
                    return _save(photo_card(img), subject, "card", dict(meta, cutout="card", quality=0.6), aliases)
    if tried:
        log.warning("no acceptable picture for '%s' (tried %s)", subject, ", ".join(tried))
    else:
        log.info("no picture for '%s': no openly licensed image is named after it (a drawn shape/emoji is used)", subject)
    return None


def credit_line(meta: dict) -> str | None:
    if meta.get("source") == "pollinations":
        return None
    return f"\"{meta.get('title', meta['subject'])}\" by {meta.get('author', 'unknown')}, {meta.get('license')}, " \
           f"via {'Wikimedia Commons' if 'commons' in meta.get('source', '') else 'Openverse'}: {meta.get('page', '')}"
