"""Free AI images per scene (Pollinations, no key) with retries, optional Pexels stock fallback,
and a generated placeholder as the last resort."""
from __future__ import annotations

import hashlib
import io
import logging
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageOps


log = logging.getLogger("shortsgen.visuals")
_last_request = [0.0]
MIN_INTERVAL = float(os.getenv("IMAGE_MIN_INTERVAL", "3"))  # polite pacing for the anonymous tier


class Busy(RuntimeError):
    def __init__(self, msg: str, retry_after: float | None = None):
        super().__init__(msg)
        self.retry_after = retry_after


def _fit(img: Image.Image, w: int, h: int, crop_watermark: bool) -> Image.Image:
    img = img.convert("RGB")
    if crop_watermark:
        # Anonymous Pollinations images carry a small logo in the bottom-right corner: trim the bottom strip
        iw, ih = img.size
        img = img.crop((0, 0, iw, int(ih * 0.93)))
    img = ImageOps.fit(img, (w, h), method=Image.LANCZOS, centering=(0.5, 0.45))
    img = img.filter(ImageFilter.UnsharpMask(radius=2, percent=60, threshold=3))
    return img


def _pollinations(prompt: str, w: int, h: int, seed: int, timeout: float = 180) -> Image.Image:
    params = {"width": w, "height": h, "seed": seed, "nologo": "true", "private": "true", "enhance": "false"}
    model = os.getenv("POLLINATIONS_IMAGE_MODEL")
    if model:
        params["model"] = model
    # anonymous on purpose: POLLINATIONS_TOKEN is reserved for the manual "AI cartoon subjects" style
    headers = {"User-Agent": "NidhiVerseShorts/1.0 (https://github.com/; educational video tool)"}
    url = "https://image.pollinations.ai/prompt/" + quote(prompt[:900])
    wait = MIN_INTERVAL - (time.time() - _last_request[0])
    if wait > 0:
        time.sleep(wait)
    _last_request[0] = time.time()
    r = requests.get(url, params=params, headers=headers, timeout=timeout)   # fix-12: scene art passes a shorter one
    if r.status_code in (402, 429, 503):
        ra = r.headers.get("Retry-After")
        try:
            ra = float(ra) if ra else None
        except ValueError:
            ra = None
        raise Busy(f"busy / rate limited ({r.status_code})", ra)
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code}")
    if not r.headers.get("content-type", "").startswith("image"):
        raise RuntimeError(f"not an image: {r.headers.get('content-type')}")
    img = Image.open(io.BytesIO(r.content))
    img.load()
    if min(img.size) < 256:
        raise RuntimeError(f"image too small {img.size}")
    return img


def _pexels(query: str, w: int, h: int) -> Image.Image:
    key = os.getenv("PEXELS_API_KEY")
    if not key:
        raise RuntimeError("no PEXELS_API_KEY")
    orient = "portrait" if h > w else "landscape"
    r = requests.get("https://api.pexels.com/v1/search", params={"query": query[:80], "orientation": orient, "per_page": 10},
                     headers={"Authorization": key}, timeout=30)
    r.raise_for_status()
    photos = r.json().get("photos") or []
    if not photos:
        raise RuntimeError("no pexels results")
    src = random.choice(photos[:5])["src"]["large2x"]
    img = Image.open(io.BytesIO(requests.get(src, timeout=60).content))
    img.load()
    return img


def placeholder(text: str, w: int, h: int, seed: int) -> Image.Image:
    rnd = random.Random(seed)
    c1 = tuple(rnd.randint(10, 60) for _ in range(3))
    c2 = tuple(rnd.randint(60, 140) for _ in range(3))
    img = Image.new("RGB", (w, h), c1)
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / h
        d.line([(0, y), (w, y)], fill=tuple(int(c1[i] * (1 - t) + c2[i] * t) for i in range(3)))
    # soft glowing orbs so a placeholder never looks like a blank slide (no text: captions cover it)
    for _ in range(6):
        r = rnd.randint(int(w * 0.05), int(w * 0.25))
        x, y = rnd.randint(0, w), rnd.randint(0, h)
        col = tuple(min(255, c + rnd.randint(40, 110)) for c in c2)
        d.ellipse([x - r, y - r, x + r, y + r], fill=col)
    return img.filter(ImageFilter.GaussianBlur(int(min(w, h) * 0.04)))


def variant_of(src: Path, out: Path, w: int, h: int, seed: int) -> None:
    """Re-use a neighbouring scene's image with a mirrored, tighter crop (better than a blank card)."""
    rnd = random.Random(seed)
    img = Image.open(src).convert("RGB")
    if rnd.random() < 0.7:
        img = ImageOps.mirror(img)
    z = rnd.uniform(1.25, 1.45)
    cw, ch = int(w / z), int(h / z)
    x, y = rnd.randint(0, w - cw), rnd.randint(0, h - ch)
    img.crop((x, y, x + cw, y + ch)).resize((w, h), Image.LANCZOS).save(out, quality=95)


def fetch_scene_image(prompt: str, out_path: Path, w: int, h: int, seed: int, fallback_query: str = "",
                      retries: int = 6) -> dict:
    out_path = Path(out_path)
    if out_path.exists() and out_path.stat().st_size > 10_000:
        return {"path": str(out_path), "source": "cache"}
    # ask for the target aspect ratio; the service may return a smaller size, we upscale
    req_w, req_h = (1080, 1920) if h > w else (1920, 1080)
    for attempt in range(retries):
        try:
            img = _pollinations(prompt, req_w, req_h, seed + attempt * 7919)
            _fit(img, w, h, crop_watermark=True).save(out_path, quality=95)
            return {"path": str(out_path), "source": "pollinations"}
        except Exception as e:
            wait = min(75, 6 * (2 ** attempt)) + random.random() * 3
            if isinstance(e, Busy) and e.retry_after:
                wait = min(120, e.retry_after + 1 + random.random())
            log.warning("Pollinations image attempt %d failed (%s); retry in %.0fs", attempt + 1, e, wait)
            time.sleep(wait)
    try:
        img = _pexels(fallback_query or prompt, w, h)
        _fit(img, w, h, crop_watermark=False).save(out_path, quality=95)
        return {"path": str(out_path), "source": "pexels"}
    except Exception as e:
        log.warning("Stock fallback unavailable: %s", e)
    placeholder(fallback_query or prompt, w, h, seed).save(out_path, quality=95)
    return {"path": str(out_path), "source": "placeholder"}


def generate_images(scenes: list[dict], workdir: Path, w: int, h: int, style: str, topic: str,
                    workers: int | None = None) -> list[dict]:
    # anonymous Pollinations allows ~1 request at a time; with POLLINATIONS_TOKEN you can raise this
    workers = workers or int(os.getenv("IMAGE_WORKERS", "1"))
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    base_seed = int(hashlib.md5(topic.encode()).hexdigest()[:8], 16) % 10**8
    orient = "vertical 9:16 portrait composition" if h > w else "wide 16:9 cinematic composition"

    def job(i_scene):
        i, sc = i_scene
        prompt = f"{sc['image_prompt']}. {style}, {orient}"
        query = " ".join(sc.get("keywords") or []) or topic
        res = fetch_scene_image(prompt, workdir / f"scene_{i:03d}.jpg", w, h, base_seed + i * 101, query)
        log.info("image %d/%d -> %s", i + 1, len(scenes), res["source"])
        return res

    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(job, enumerate(scenes)))
    good = [i for i, r in enumerate(results) if r["source"] in ("pollinations", "pexels", "cache")]
    if good:
        for i, r in enumerate(results):
            if r["source"] == "placeholder":
                j = min(good, key=lambda g: abs(g - i))
                variant_of(Path(results[j]["path"]), Path(r["path"]), w, h, base_seed + i)
                r["source"] = f"variant-of-{j}"
                log.info("scene %d: reused scene %d image (re-cropped) instead of placeholder", i, j)
    return results
