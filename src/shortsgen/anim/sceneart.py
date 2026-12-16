"""fix-12: AI scene art with motion.

Free Pollinations images (anonymous endpoint, the same one the "images" visual mode uses; never the paid token and
never the ai-cartoon style) become the backdrop of character / title / story scenes, animated with an eased Ken Burns
move, camera parallax (the art sits far back, characters at 0.85, the blurred foreground at 1.35) and the light
particles. Story videos ask for one image per place (all lines in the same place share it).
Fail-safe: any error, a busy service or the time budget -> that scene keeps its procedural background."""
from __future__ import annotations

import hashlib
import logging
import math
import time
from pathlib import Path

log = logging.getLogger("shortsgen.sceneart")

ART_TYPES = {"title", "story", "character", "dialogue"}
STYLE = ("flat 2D cartoon background painting, soft warm colours, gentle cinematic light, simple shapes, "
         "empty foreground, no people, no characters, no animals in front, no text, no letters, no logos, no watermark")
ENV_WORDS = {
    "kl_house": "a traditional Kerala house with a tiled roof and a verandah, coconut palms",
    "kl_kitchen": "a cosy traditional Kerala kitchen with a wood stove and brass pots",
    "kl_beach": "a Kerala beach with coconut palms, wooden fishing boats and Chinese fishing nets",
    "kl_temple": "a Kerala temple courtyard with brass lamps and a tiled gopuram roof",
    "kl_church": "an old white Kerala church among coconut palms",
    "kl_mosque": "a white Kerala mosque among coconut palms",
    "kl_paddy": "green Kerala paddy fields with a narrow mud path and palms on the horizon",
    "kl_backwaters": "calm Kerala backwaters with a houseboat and coconut palms on the banks",
    "kl_river": "a quiet Kerala river with green banks and coconut palms",
    "kl_market": "a busy Kerala village market street with fruit stalls",
    "kl_school": "a Kerala village school building with a flag pole and a playground",
    "kl_road": "a Kerala village road lined with coconut palms",
    "kl_hills": "misty Munnar tea hills in Kerala",
    "city": "a friendly modern city skyline", "ocean": "a calm blue ocean", "space": "outer space with planets and stars",
    "forest": "a green forest clearing", "jungle": "a lush tropical jungle", "desert": "golden desert dunes",
    "mountains": "majestic mountains and a valley", "ruins": "ancient stone ruins", "lab": "a bright science laboratory",
    "sky": "rolling green hills under a blue sky", "prehistoric": "a prehistoric landscape with volcanoes and ferns",
    "home": "a cosy living room", "kitchen": "a bright kitchen", "office": "a modern office", "classroom": "a classroom",
    "hospital": "a clean hospital corridor", "farm": "a farm with a red barn and fields", "beach": "a sunny beach",
    "street": "a colourful town street", "stadium": "a sports stadium", "studio": "a creative studio",
    "tech": "a futuristic tech room", "arcade": "a retro game arcade",
}
TOD_WORDS = {"morning": "soft morning light", "evening": "golden evening sunset light", "night": "moonlit night"}


def _env_phrase(bg: str | None) -> str:
    from .kerala import split_env
    base, tod, rain = split_env(str(bg or ""))
    s = ENV_WORDS.get(base, "")
    if tod in TOD_WORDS:
        s += f", {TOD_WORDS[tod]}"
    if rain:
        s += ", gentle monsoon rain"
    return s.strip(", ")


def prompt_for(spec: dict, scene: dict, topic: str) -> str:
    env = _env_phrase(spec.get("bg"))
    if spec.get("type") == "dialogue":                 # story: the place IS the picture
        subject = env or topic
    else:
        subject = str(scene.get("image_prompt") or scene.get("text_en") or scene.get("text") or topic)[:300]
        if env:
            subject = f"{subject}. Setting: {env}"
    return f"Background illustration: {subject}. {STYLE}"


def pick(specs: list[dict], limit: int) -> list[int]:
    """Scene indexes that get art (title first, then character / story scenes), at most `limit` distinct images."""
    seen, out = set(), []
    order = sorted(range(len(specs)), key=lambda i: (str(specs[i].get("type")) != "title", i))
    for i in order:
        sp = specs[i]
        if str(sp.get("type", "")).lower() not in ART_TYPES or sp.get("photo"):
            continue
        key = sp.get("bg") if sp.get("type") == "dialogue" else i
        if key in seen:
            out.append(i)                              # same place in a story: shares the image (no extra request)
            continue
        if len(seen) >= limit:
            continue
        seen.add(key)
        out.append(i)
    return sorted(out)


def prepare(specs: list[dict], scenes: list[dict], topic: str, mode: str, W: int, H: int, workdir: Path,
            q: dict, fetch=None) -> dict:
    """Sets spec['art'] = image path for the chosen scenes. Returns a small report (never raises)."""
    cfg = (q or {}).get("scene_art") or {}
    rep = {"enabled": bool(cfg.get("enabled")), "images": 0, "scenes": [], "failed": 0, "seconds": 0.0}
    if not cfg.get("enabled"):
        return rep
    t0 = time.time()
    limit = int(cfg.get("max_short" if mode == "short" else "max_long", 3))
    budget, timeout = float(cfg.get("budget", 120)), float(cfg.get("timeout", 45))
    out_dir = Path(workdir) / "art"
    out_dir.mkdir(parents=True, exist_ok=True)
    fetch = fetch or _fetch
    done: dict[str, str | None] = {}
    try:
        for i in pick(specs, limit):
            sp, sc = specs[i], (scenes[i] if i < len(scenes) else {})
            pr = prompt_for(sp, sc, topic)
            if pr not in done:
                if time.time() - t0 > budget:
                    log.info("scene art: time budget used up - remaining scenes keep their drawn backgrounds")
                    break
                path = out_dir / f"art_{hashlib.md5(pr.encode()).hexdigest()[:10]}.jpg"
                ok = False
                try:
                    ok = fetch(pr, path, W, H, int(hashlib.md5(pr.encode()).hexdigest()[:6], 16), timeout)
                except Exception as e:                  # noqa: BLE001
                    log.warning("scene art for scene %d skipped: %s", i, str(e)[:160])
                done[pr] = str(path) if ok and path.exists() else None
                if done[pr]:
                    rep["images"] += 1
                else:
                    rep["failed"] += 1
                    if rep["failed"] >= 2 and rep["images"] == 0:
                        log.info("scene art: service not answering - using the drawn backgrounds")
                        break
            if done.get(pr):
                sp["art"] = done[pr]
                rep["scenes"].append(i)
    except Exception as e:                              # noqa: BLE001 - never fail a run over decoration
        log.warning("scene art step skipped: %s", e)
    rep["seconds"] = round(time.time() - t0, 1)
    log.info("Scene art: %d image(s) on %d scene(s), %d failed, %.1fs", rep["images"], len(rep["scenes"]), rep["failed"],
             rep["seconds"])
    return rep


def _fetch(prompt: str, path: Path, W: int, H: int, seed: int, timeout: float) -> bool:
    """Pollinations (free, anonymous) -> Pexels stock (when PEXELS_API_KEY is set) -> False."""
    from ..visuals import Busy, _fit, _pexels, _pollinations
    rw, rh = (768, 1344) if H > W else (1344, 768)
    for attempt in range(2):
        try:
            img = _pollinations(prompt, rw, rh, seed + attempt * 7919, timeout=timeout)
            _fit(img, W, H, crop_watermark=True).save(path, quality=92)
            return True
        except Busy as e:
            log.info("scene art: Pollinations busy (%s)", e)
            break
        except Exception as e:                          # noqa: BLE001
            log.info("scene art attempt %d failed: %s", attempt + 1, str(e)[:120])
    try:
        img = _pexels(prompt.split(".")[0].replace("Background illustration:", "")[:80], W, H)
        _fit(img, W, H, crop_watermark=False).save(path, quality=92)
        return True
    except Exception:
        return False


# ----------------------------------------------------------------------------- drawing (render workers)
_IMG: dict = {}


def image(path: str):
    import skia
    if path not in _IMG:
        try:
            _IMG[path] = skia.Image.open(path)
        except Exception:                               # noqa: BLE001
            _IMG[path] = None
    return _IMG[path]


def draw(c, img, W: int, H: int, t: float, dur: float, cam: dict | None, index: int, gy: float) -> None:
    """Ken Burns (eased zoom 1.06 -> 1.16 or back, slow pan) + camera parallax at depth 0.3 + a soft ground shade
    so the characters stand in the picture."""
    import skia
    from .easing import clamp, ease
    cam = cam or {}
    p = ease("easeInOutSine", clamp(t / max(0.1, dur)))
    zin = index % 2 == 0
    z = (1.06 + 0.10 * p) if zin else (1.16 - 0.10 * p)
    d = 1 if index % 4 < 2 else -1
    iw, ih = img.width(), img.height()
    cover = max(W / iw, H / ih) * z
    dw, dh = iw * cover, ih * cover
    x = (W - dw) / 2 + d * (p - 0.5) * W * 0.04 - cam.get("x", 0.0) * 0.3
    y = (H - dh) / 2 - cam.get("y", 0.0) * 0.3 + math.sin(t * 0.35) * 3
    c.drawImageRect(img, skia.Rect.MakeXYWH(x, y, dw, dh), skia.SamplingOptions(skia.FilterMode.kLinear))
    shade = skia.Paint(Shader=skia.GradientShader.MakeLinear(
        [skia.Point(0, gy - H * 0.06), skia.Point(0, H)], [skia.Color(0, 0, 0, 0), skia.Color(0, 0, 0, 120)]))
    c.drawRect(skia.Rect.MakeLTRB(0, gy - H * 0.06, W, H), shade)
