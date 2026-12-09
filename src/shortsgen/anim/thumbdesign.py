"""Fix-8: designed, eye-catching thumbnails (replaces the old video-frame style thumbnail).

Layers (1280x720 for long videos, 1080x1920 for Shorts):
1. a REAL openly licensed photo of the subject (Wikimedia Commons / Openverse, optional Pexels/Pixabay keys), cover-
   cropped, colour-punched, softly blurred and darkened on the text side; fallback: a Pollinations AI image (free,
   anonymous endpoint), last resort: the drawn cartoon world of the theme
2. the subject "highlight": its licensed cut-out with a thick white outline + glow (from the subject resolver), or
   the photo itself in a tilted white frame
3. 2-4 BIG words, high contrast: white/yellow with a heavy black outline and glow, the key word on a coloured slab
4. an arrow or a circle pointing at the subject
Text is laid out with SkParagraph (HarfBuzz), so Malayalam thumbnails shape correctly.
"""
from __future__ import annotations

import io
import logging
import math
import os
import re
from pathlib import Path
from urllib.parse import quote

import numpy as np
import requests
import skia
from PIL import Image, ImageEnhance, ImageFilter

from . import gfx

log = logging.getLogger("shortsgen.thumbdesign")
AA = dict(AntiAlias=True)
YELLOW, RED, WHITE, BLACK = skia.Color(255, 222, 0), skia.Color(255, 45, 45), skia.ColorWHITE, skia.Color(0, 0, 0)
_STOPW = {"the", "a", "an", "of", "to", "in", "on", "and", "is", "are", "was", "this", "that", "for", "with", "your"}


def pick_words(text: str, n_max: int = 4) -> tuple[list[str], int]:
    """2-4 punchy words + the index of the key word (a number, else the longest non-stop word)."""
    toks = [w.strip(",.!?:;\"'()") for w in str(text or "").replace("#Shorts", "").split()]
    toks = [w for w in toks if w]
    if len(toks) > n_max:
        keep = [w for w in toks if w.lower() not in _STOPW] or toks
        toks = keep[:n_max]
    while len(toks) > 2 and toks[-1].lower() in _STOPW:      # never end on "the" / "in"
        toks = toks[:-1]
    if not toks:
        toks = ["WOW"]
    key = next((i for i, w in enumerate(toks) if any(ch.isdigit() for ch in w)), None)
    if key is None:
        key = max(range(len(toks)), key=lambda i: (toks[i].lower() not in _STOPW, len(toks[i])))
    return toks, key


def _to_skia(img: Image.Image) -> skia.Image:
    img = img.convert("RGBA")
    return skia.Image.fromarray(np.asarray(img).copy(), colorType=skia.kRGBA_8888_ColorType)


def _cover(img: Image.Image, W: int, H: int, focus_y: float = 0.4) -> Image.Image:
    img = img.convert("RGB")
    w, h = img.size
    k = max(W / w, H / h)
    img = img.resize((max(W, int(w * k + 0.5)), max(H, int(h * k + 0.5))), Image.LANCZOS)
    x = (img.size[0] - W) // 2
    y = int((img.size[1] - H) * focus_y)
    return img.crop((x, y, x + W, y + H))


def pollinations(prompt: str, W: int, H: int) -> Image.Image | None:
    """Free AI picture (anonymous endpoint, no key) - only used when no licensed photo exists."""
    if os.getenv("THUMB_AI_FALLBACK", "1") == "0":
        return None
    url = (f"https://image.pollinations.ai/prompt/{quote(prompt[:300])}?width={min(W, 1280)}&height={min(H, 1280)}"
           f"&nologo=true&seed=7")
    try:
        r = requests.get(url, timeout=90)
        if r.ok and r.headers.get("content-type", "").startswith("image"):
            img = Image.open(io.BytesIO(r.content))
            img.load()
            return img
        log.info("Pollinations thumbnail fallback: HTTP %s", r.status_code)
    except Exception as e:
        log.info("Pollinations thumbnail fallback failed: %s", e)
    return None


def background(topic: str, W: int, H: int, photo: str | None = None, ai_prompt: str | None = None) -> tuple[Image.Image | None, dict]:
    info: dict = {}
    img = None
    if photo and Path(photo).exists():
        img = Image.open(photo)
        info["source"] = "photo"
    if img is None:
        try:
            from .photos import fetch
            ph = fetch(topic, orientation="landscape" if W > H else "any", vision=True)
            if ph:
                img = Image.open(ph["path"])
                info.update(source="licensed", credit=ph.get("credit"), file=ph["file"])
        except Exception as e:
            log.info("thumbnail photo search failed: %s", e)
    if img is None:
        img = pollinations(ai_prompt or f"{topic}, dramatic cinematic photo, vivid colours, high detail, no text", W, H)
        if img is not None:
            info["source"] = "pollinations"
    return img, info


def _arrow(c: skia.Canvas, x0, y0, x1, y1, u, col=RED):
    """Thick curved arrow with white outline."""
    path = skia.Path()
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    nx, ny = -(y1 - y0), (x1 - x0)
    L = math.hypot(nx, ny) or 1
    cx_, cy_ = mx + nx / L * 70 * u, my + ny / L * 70 * u
    path.moveTo(x0, y0)
    path.quadTo(cx_, cy_, x1, y1)
    ang = math.atan2(y1 - cy_, x1 - cx_)
    head = skia.Path()
    hs = 46 * u
    head.moveTo(x1 + math.cos(ang) * hs * 0.6, y1 + math.sin(ang) * hs * 0.6)
    head.lineTo(x1 + math.cos(ang + 2.5) * hs, y1 + math.sin(ang + 2.5) * hs)
    head.lineTo(x1 + math.cos(ang - 2.5) * hs, y1 + math.sin(ang - 2.5) * hs)
    head.close()
    for w, colr in ((30 * u, WHITE), (17 * u, col)):
        p = skia.Paint(**AA, Style=skia.Paint.kStroke_Style, StrokeWidth=w, StrokeCap=skia.Paint.kRound_Cap, Color=colr)
        c.drawPath(path, p)
        hp = skia.Paint(**AA, Color=colr, Style=skia.Paint.kStrokeAndFill_Style, StrokeWidth=w - 17 * u + 2,
                        StrokeJoin=skia.Paint.kRound_Join)
        c.drawPath(head, hp)


def _ring(c, x, y, r, u, col=RED):
    for w, colr in ((22 * u, WHITE), (12 * u, col)):
        c.drawOval(skia.Rect.MakeXYWH(x - r * 1.12, y - r * 0.92, r * 2.24, r * 1.84),
                   skia.Paint(**AA, Style=skia.Paint.kStroke_Style, StrokeWidth=w, Color=colr))


def _outlined(c, img: skia.Image, rect: skia.Rect, u):
    """Cut-out with a thick white sticker outline + soft glow + drop shadow."""
    samp = skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear)
    def sil(r, g, b, a=1.0):
        p = skia.Paint(**AA, ColorFilter=skia.ColorFilters.Matrix([0, 0, 0, 0, r / 255, 0, 0, 0, 0, g / 255, 0, 0, 0, 0, b / 255, 0, 0, 0, a, 0]))
        return p
    sh = sil(0, 0, 0, 0.45)
    sh.setImageFilter(skia.ImageFilters.Blur(18 * u, 18 * u))
    c.drawImageRect(img, rect.makeOffset(10 * u, 16 * u), samp, sh)
    glow = sil(255, 240, 160, 0.9)
    glow.setImageFilter(skia.ImageFilters.Blur(22 * u, 22 * u))
    c.drawImageRect(img, rect, samp, glow)
    ow = 9 * u
    wp = sil(255, 255, 255)
    for k in range(20):
        a = 2 * math.pi * k / 20
        c.drawImageRect(img, rect.makeOffset(math.cos(a) * ow, math.sin(a) * ow), samp, wp)
    p = skia.Paint(**AA, ColorFilter=skia.ColorFilters.Matrix([1.18, 0, 0, 0, -0.03, 0, 1.18, 0, 0, -0.03, 0, 0, 1.18, 0, -0.03, 0, 0, 0, 1, 0]))
    c.drawImageRect(img, rect, samp, p)


def _framed(c, img: skia.Image, rect: skia.Rect, u, tilt=-4):
    samp = skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear)
    c.save()
    c.translate(rect.centerX(), rect.centerY())
    c.rotate(tilt)
    r = skia.Rect.MakeXYWH(-rect.width() / 2, -rect.height() / 2, rect.width(), rect.height())
    c.drawRRect(skia.RRect.MakeRectXY(r.makeOffset(10 * u, 18 * u), 24 * u, 24 * u),
                skia.Paint(**AA, Color=skia.Color(0, 0, 0, 120), MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 18 * u)))
    c.drawRRect(skia.RRect.MakeRectXY(r, 24 * u, 24 * u), skia.Paint(**AA, Color=WHITE))
    inner = r.makeInset(12 * u, 12 * u)
    c.clipRRect(skia.RRect.MakeRectXY(inner, 16 * u, 16 * u), True)
    iw, ih = img.width(), img.height()
    k = max(inner.width() / iw, inner.height() / ih)
    c.drawImageRect(img, skia.Rect.MakeXYWH(inner.centerX() - iw * k / 2, inner.centerY() - ih * k / 2, iw * k, ih * k), samp,
                    skia.Paint(**AA))
    c.restore()


def _text_block(c, words: list[str], key: int, x: float, y: float, max_w: float, max_h: float, u: float,
                align: str = "left", lang: str = "en", accent=YELLOW, dry: bool = False) -> float:
    """Big words, max 2 lines; key word on a coloured slab. Returns the block height."""
    fam = "Noto Sans Malayalam" if lang == "ml" or gfx.needs_shaping(" ".join(words)) else "Anton"
    up = (lambda s: s) if fam != "Anton" else (lambda s: s.upper())
    # split into 2 balanced lines (Malayalam words are long and wide: one word per line, up to 3 lines)
    if fam != "Anton" and 2 <= len(words) <= 3:
        lines = [[i] for i in range(len(words))]
    elif len(words) <= 2:
        lines = [[i] for i in range(len(words))] if sum(len(w) for w in words) > 9 else [list(range(len(words)))]
    else:
        best, bd = 1, 1e9
        for k in range(1, len(words)):
            d = abs(sum(len(w) for w in words[:k]) - sum(len(w) for w in words[k:]))
            if d < bd:
                best, bd = k, d
        lines = [list(range(best)), list(range(best, len(words)))]
    size = max_h / len(lines) / (1.05 if fam == "Anton" else 1.12)
    def width_of(line, sz):
        # (SkParagraph's LongestLine drops trailing spaces - add the word gap explicitly)
        return sum(gfx.paragraph(up(words[i]), sz, skia.Paint(), fam).LongestLine + sz * 0.26 + (sz * 0.22 if i == key else 0)
                   for i in line) - sz * 0.26
    while size > 30 * u and max(width_of(ln, size) for ln in lines) > max_w:
        size *= 0.93
    lh = size * (1.02 if fam == "Anton" else 1.12)
    if dry:
        return len(lines) * lh
    y0 = y
    for li, line in enumerate(lines):
        lw = width_of(line, size)
        xx = x if align == "left" else (x - lw / 2 if align == "center" else x - lw)
        yy = y0 + li * lh
        for i in line:
            s = up(words[i])
            p0 = gfx.paragraph(s, size, skia.Paint(), fam)
            ww, hh = p0.LongestLine, p0.Height
            top = yy + (lh - hh) / 2
            if i == key:
                xx += size * 0.08                                  # coloured slab behind the key word
                slab = skia.Rect.MakeXYWH(xx - 12 * u, top + hh * 0.08, ww + 24 * u, hh * 0.9)
                c.save()
                c.rotate(-2.5, slab.centerX(), slab.centerY())
                c.drawRRect(skia.RRect.MakeRectXY(slab.makeOffset(6 * u, 8 * u), 10 * u, 10 * u), skia.Paint(**AA, Color=BLACK))
                c.drawRRect(skia.RRect.MakeRectXY(slab, 10 * u, 10 * u), skia.Paint(**AA, Color=accent))
                c.restore()
            glow = skia.Paint(**AA, Color=skia.Color(0, 0, 0, 200), MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, size * 0.08))
            gfx.paragraph(s, size, glow, fam).paint(c, xx + size * 0.03, top + size * 0.05)
            stroke = skia.Paint(**AA, Style=skia.Paint.kStroke_Style, StrokeWidth=size * 0.16, Color=BLACK,
                                StrokeJoin=skia.Paint.kRound_Join)
            gfx.paragraph(s, size, stroke, fam).paint(c, xx, top)
            fill = skia.Paint(**AA, Color=BLACK if i == key else (WHITE if li == 0 else accent))
            if i == key:
                fill = skia.Paint(**AA, Color=skia.Color(20, 20, 20))
                gfx.paragraph(s, size, skia.Paint(**AA, Style=skia.Paint.kStroke_Style, StrokeWidth=size * 0.05, Color=WHITE), fam).paint(c, xx, top)
            gfx.paragraph(s, size, fill, fam).paint(c, xx, top)
            xx += ww + size * 0.26 + (size * 0.14 if i == key else 0)
    return len(lines) * lh


def design(path: Path, W: int, H: int, title: str, topic: str, theme=None, cutout: str | None = None,
           photo: str | None = None, lang: str = "en", badge: str | None = None, ai_prompt: str | None = None,
           mark: str = "auto") -> dict:
    """Render a designed thumbnail. cutout: 'img:<file>' library key or a path. Returns info (source, credit)."""
    u = min(W, H) / 720 if W > H else W / 1080
    port = H > W
    surf = skia.Surface(W, H)
    c = surf.getCanvas()
    c.clear(skia.Color(20, 24, 40))
    bg, info = background(topic, W, H, photo, ai_prompt)
    sub_img = None
    if cutout:
        try:
            from .assets import LIB
            p = LIB / cutout[4:] if str(cutout).startswith("img:") else Path(cutout)
            sub_img = Image.open(p).convert("RGBA") if p.exists() else None
        except Exception:
            sub_img = None
    if bg is not None:
        base = _cover(bg, W, H, 0.38)
        base = ImageEnhance.Color(base).enhance(1.3)
        base = ImageEnhance.Contrast(base).enhance(1.12)
        blurred = base.filter(ImageFilter.GaussianBlur(radius=max(3, int((5 if sub_img is not None else 9) * u))))
        if sub_img is None:                           # the sharp photo sits in the frame: push the backdrop back
            blurred = ImageEnhance.Brightness(blurred).enhance(0.72)
        c.drawImage(_to_skia(blurred), 0, 0)
    elif theme is not None:                            # last resort: the drawn world of the theme
        from .world import get_world
        get_world("sky", theme, W, H, 7).draw(c, 0.0, dict(zoom=1.0, x=0, y=0, fx=W / 2, fy=H / 2))
        info["source"] = "drawn"
    # readability gradient on the text side + vignette
    if port:
        g = skia.GradientShader.MakeLinear([skia.Point(0, H * 0.35), skia.Point(0, H)],
                                           [skia.Color(0, 0, 0, 0), skia.Color(0, 0, 0, 215)])
    else:
        g = skia.GradientShader.MakeLinear([skia.Point(0, 0), skia.Point(W * 0.62, 0)],
                                           [skia.Color(0, 0, 0, 210), skia.Color(0, 0, 0, 0)])
    c.drawRect(skia.Rect.MakeWH(W, H), skia.Paint(Shader=g))
    vig = skia.GradientShader.MakeRadial(skia.Point(W / 2, H / 2), max(W, H) * 0.75,
                                         [skia.Color(0, 0, 0, 0), skia.Color(0, 0, 0, 120)], [0.55, 1.0])
    c.drawRect(skia.Rect.MakeWH(W, H), skia.Paint(Shader=vig))
    # subject highlight
    if port:
        srect = skia.Rect.MakeXYWH(W * 0.12, H * 0.14, W * 0.76, H * 0.42)
    else:
        srect = skia.Rect.MakeXYWH(W * 0.5, H * 0.08, W * 0.47, H * 0.86)
    target = (srect.centerX(), srect.centerY())
    if sub_img is not None:
        si = _to_skia(sub_img)
        k = min(srect.width() / si.width(), srect.height() / si.height())
        r = skia.Rect.MakeXYWH(srect.centerX() - si.width() * k / 2, srect.bottom() - si.height() * k, si.width() * k, si.height() * k)
        _outlined(c, si, r, u)
        target = (r.centerX(), r.centerY())
        info["highlight"] = "cutout"
    elif bg is not None:
        fr = srect.makeInset(srect.width() * 0.06, srect.height() * (0.14 if not port else 0.06))
        _framed(c, _to_skia(_cover(bg, int(fr.width()), int(fr.height()), 0.35)), fr, u, tilt=3 if not port else -3)
        target = (fr.centerX(), fr.centerY())
        info["highlight"] = "frame"
    # words
    words, key = pick_words(title, 4)
    if port:
        th_ = _text_block(c, words, key, W / 2, H * 0.6, W * 0.9, H * (0.3 if lang == "ml" else 0.25), u, "center", lang)
        if mark != "none":
            _arrow(c, W * 0.78, H * 0.62, target[0] + W * 0.12, target[1] + H * 0.14, u)
    else:
        bh = _text_block(c, words, key, W * 0.045, 0, W * 0.47, H * 0.78, u, "left", lang, dry=True)
        th_ = _text_block(c, words, key, W * 0.045, max(H * 0.06, (H - bh) / 2 - H * 0.04), W * 0.47, H * 0.78, u, "left", lang)
        if mark == "ring" or (mark == "auto" and sub_img is None and bg is not None):
            _ring(c, target[0], target[1], min(srect.width(), srect.height()) * 0.36, u)
        elif mark != "none":
            _arrow(c, W * 0.47, H * 0.8, target[0] - W * 0.08, target[1] + H * 0.18, u)
    if badge:
        f = skia.Font(skia.Typeface.MakeFromName("DejaVu Sans", skia.FontStyle.Bold()), 34 * u)
        bw = gfx.measure(f, badge) + 40 * u
        bx, by = (W - bw - 24 * u, 24 * u)
        c.drawRRect(skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(bx, by, bw, 60 * u), 14 * u, 14 * u), skia.Paint(**AA, Color=RED))
        if gfx.needs_shaping(badge):                  # Malayalam badge (ഭാഗം 2, ക്വിസ്)
            gfx.text(c, theme, badge, bx + bw / 2, by + 30 * u, f, fill=WHITE)
        else:
            c.drawString(badge, bx + 20 * u, by + 42 * u, f, skia.Paint(**AA, Color=WHITE))
    img = surf.makeImageSnapshot()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(img.encodeToData(skia.kPNG, 92)))
    if path.stat().st_size > 1_900_000:            # YouTube custom thumbnails must be < 2 MB
        Image.open(path).convert("RGB").save(path.with_suffix(".jpg"), "JPEG", quality=88)
        path.with_suffix(".jpg").replace(path)
    info.update(words=words, size=[W, H])
    log.info("Designed thumbnail %dx%d (%s, %s): %s", W, H, info.get("source"), info.get("highlight"), " ".join(words))
    return info
