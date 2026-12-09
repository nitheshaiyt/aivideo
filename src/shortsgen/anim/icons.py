"""Emoji icons from Twemoji (graphics CC-BY 4.0, https://github.com/jdecked/twemoji), fetched on demand from
jsDelivr and cached on disk, then rasterised + styled per theme (sticker outline, neon glow, sepia stamp)."""
from __future__ import annotations

import logging
import math
from pathlib import Path

import requests
import skia

from ..config import DATA_DIR

log = logging.getLogger("shortsgen.icons")
CACHE_DIR = DATA_DIR / "icon-cache"
CDNS = ["https://cdn.jsdelivr.net/gh/jdecked/twemoji@latest/assets/svg/{code}.svg",
        "https://cdn.jsdelivr.net/gh/twitter/twemoji@latest/assets/svg/{code}.svg"]
FALLBACK = "\u2728"  # sparkles
IMG_PREFIX = "img:"  # "img:tardigrade.photo.webp" -> a subject cutout from assets/library (see assets.py)
DRAW_PREFIX = "draw:"  # "draw:tetris" -> a drawn prop for a named thing with no fitting emoji (see drawn.py)


def is_special(e) -> bool:
    """Not a Twemoji: a picture cutout or a drawn prop (never fetched from the CDN)."""
    return isinstance(e, str) and (e.startswith(IMG_PREFIX) or e.startswith(DRAW_PREFIX))


def emoji_codes(e: str) -> list[str]:
    cps = [f"{ord(c):x}" for c in e]
    variants = []
    if "200d" not in cps:
        variants.append("-".join(c for c in cps if c != "fe0f"))
    variants.append("-".join(cps))
    stripped = "-".join(c for c in cps if c != "fe0f")
    if stripped not in variants:
        variants.append(stripped)
    return [v for v in variants if v]


def fetch_svg(e: str) -> Path | None:
    if not e:
        return None
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    for code in emoji_codes(e):
        p = CACHE_DIR / f"{code}.svg"
        if p.exists() and p.stat().st_size > 50:
            return p
    for code in emoji_codes(e):
        for cdn in CDNS:
            try:
                r = requests.get(cdn.format(code=code), timeout=20)
                if r.status_code == 200 and b"<svg" in r.content[:200]:
                    p = CACHE_DIR / f"{code}.svg"
                    p.write_bytes(r.content)
                    return p
            except Exception as ex:  # network hiccup -> try next
                log.debug("icon fetch failed %s: %s", code, ex)
    return None


def prefetch(emojis) -> dict[str, bool]:
    out = {}
    for e in set(x for x in emojis if x and not is_special(str(x))):
        out[e] = fetch_svg(e) is not None
    fetch_svg(FALLBACK)
    missing = [e for e, ok in out.items() if not ok]
    if missing:
        log.warning("No Twemoji for %s (will use fallback)", missing)
    return out


def _cm_silhouette(r, g, b):
    return skia.ColorFilters.Matrix([0, 0, 0, 0, r / 255, 0, 0, 0, 0, g / 255, 0, 0, 0, 0, b / 255, 0, 0, 0, 1, 0])


SEPIA = skia.ColorFilters.Matrix([0.393 * 0.8, 0.769 * 0.8, 0.189 * 0.8, 0, 0.06,
                                  0.349 * 0.8, 0.686 * 0.8, 0.168 * 0.8, 0, 0.03,
                                  0.272 * 0.8, 0.534 * 0.8, 0.131 * 0.8, 0, 0.0,
                                  0, 0, 0, 1, 0])


def _saturate(k: float) -> list:
    r, g, b = 0.2126 * (1 - k), 0.7152 * (1 - k), 0.0722 * (1 - k)
    return [r + k, g, b, 0, 0, r, g + k, b, 0, 0, r, g, b + k, 0, 0, 0, 0, 0, 1, 0]


def _duotone(dark, light) -> skia.ColorFilter:
    """Luminance -> dark..light theme colours (keeps alpha): a raw emoji becomes a flat two-tone vector pictogram."""
    rows = []
    for d, l in zip(dark[:3], light[:3]):
        k = (l - d) / 255.0
        rows += [0.2126 * k, 0.7152 * k, 0.0722 * k, 0, d / 255.0]
    return skia.ColorFilters.Matrix(rows + [0, 0, 0, 1, 0])


class IconBank:
    """get(emoji, px) -> skia.Image of roughly px x px (plus styling padding), cached."""

    def __init__(self, theme):
        self.theme = theme
        self.style = theme.d.get("icons", {})
        self._svg: dict[str, skia.SVGDOM | None] = {}
        self._img: dict[tuple, skia.Image] = {}

    def _dom(self, e: str):
        if e not in self._svg:
            p = fetch_svg(e) or fetch_svg(FALLBACK)
            dom = None
            if p:
                try:
                    data = p.read_bytes()
                    dom = skia.SVGDOM.MakeFromStream(skia.MemoryStream(data, True))
                    dom.setContainerSize(skia.Size(36, 36))
                except Exception:
                    dom = None
            self._svg[e] = dom
        return self._svg[e]

    def _cutout(self, e: str):
        if e not in self._svg:
            from .assets import LIB
            img = None
            try:
                img = skia.Image.MakeFromEncoded(skia.Data.MakeWithCopy((LIB / e[len(IMG_PREFIX):]).read_bytes()))
            except Exception as ex:
                log.warning("cutout %s unreadable: %s", e, ex)
            self._svg[e] = img
        return self._svg[e]

    def _raw(self, e: str, px: int) -> skia.Image:
        surf = skia.Surface(px, px)
        c = surf.getCanvas()
        c.clear(skia.ColorTRANSPARENT)
        if e.startswith(DRAW_PREFIX):                 # vector prop drawn in code (Tetris pieces, server rack, badge)
            from .drawn import draw as draw_prop
            try:
                draw_prop(c, e, px, font=self.theme.font("title", px * 0.3))
            except Exception as ex:                   # never let a prop break a frame
                log.warning("drawn prop %s failed: %s", e, ex)
            return surf.makeImageSnapshot()
        if e.startswith(IMG_PREFIX):                  # raster cutout, fitted into the square, slightly bigger
            img = self._cutout(e) or self._cutout(IMG_PREFIX)
            if img is not None:
                k = px * 0.98 / max(img.width(), img.height())
                w, h = img.width() * k, img.height() * k
                c.drawImageRect(img, skia.Rect.MakeXYWH((px - w) / 2, (px - h) / 2, w, h),
                                skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear), skia.Paint(AntiAlias=True))
                return surf.makeImageSnapshot()
            e = FALLBACK
        dom = self._dom(e)
        if dom is not None:
            c.scale(px / 36, px / 36)
            dom.render(c)
        else:  # procedural fallback: a coloured orb
            p = skia.Paint(AntiAlias=True, Color=self.theme.color("secondary"))
            c.drawCircle(px / 2, px / 2, px * 0.42, p)
        return surf.makeImageSnapshot()

    def _vectorize(self, raw: skia.Image, px: int) -> skia.Image:
        th = self.theme
        plate = th.rgba(self.style.get("plate", "card"))
        dark = th.rgba(self.style.get("ink", "primary"))
        light = th.rgba(self.style.get("light", "#FFFFFF"))
        ink = th.rgba("ink")
        dark = tuple(int(a * 0.6 + b * 0.4) for a, b in zip(dark[:3], ink[:3])) + (255,)   # deeper tone = contrast
        if sum(dark[:3]) > 560:                      # a very light "primary" -> use ink for contrast
            dark = ink
        surf = skia.Surface(px, px)
        c = surf.getCanvas()
        c.clear(skia.ColorTRANSPARENT)
        r = px * 0.48
        c.drawCircle(px / 2, px / 2 + px * 0.02, r, skia.Paint(AntiAlias=True, Color=skia.Color(0, 0, 0, 40),
                     MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, px * 0.02)))
        c.drawCircle(px / 2, px / 2, r, skia.Paint(AntiAlias=True, Color=skia.Color(*plate[:3], 255)))
        c.drawCircle(px / 2, px / 2, r * 0.9, skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=px * 0.025,
                                                       Color=skia.Color(*dark[:3], 60)))
        k = 0.66
        p = skia.Paint(AntiAlias=True, ColorFilter=_duotone(dark, light))
        c.drawImageRect(raw, skia.Rect.MakeXYWH(px * (1 - k) / 2, px * (1 - k) / 2, px * k, px * k),
                        skia.SamplingOptions(skia.FilterMode.kLinear), p)
        return surf.makeImageSnapshot()

    def get(self, e: str, px: float) -> skia.Image:
        bucket = int(min(1024, max(96, math.ceil(px / 96) * 96)))
        key = (e, bucket)
        if key in self._img:
            return self._img[key]
        raw = self._raw(e, bucket)
        st = self.style.get("style", "sticker")
        # fix-8: never show a raw emoji. A plain emoji (no licensed cut-out, no drawn prop) is drawn as a flat two-tone
        # vector pictogram in the theme colours on a soft round plate (theme icons.emoji = "color" restores emoji).
        if not is_special(e) and self.style.get("emoji", "vector") == "vector":
            raw = self._vectorize(raw, bucket)
        cut = e.startswith(IMG_PREFIX)
        pad = int(bucket * 0.16)
        size = bucket + pad * 2
        surf = skia.Surface(size, size)
        c = surf.getCanvas()
        c.clear(skia.ColorTRANSPARENT)
        samp = skia.SamplingOptions(skia.FilterMode.kLinear)
        if st in ("sticker", "stamp"):
            ow = max(2.0, bucket * float(self.style.get("outline_width", 0.06)))
            col = self.theme.rgba(self.style.get("outline_color", "#FFFFFF"))
            if self.style.get("shadow") or cut:
                sp = skia.Paint(ColorFilter=_cm_silhouette(0, 0, 0), AntiAlias=True)
                sp.setAlphaf(0.22)
                c.drawImage(raw, pad + ow * 0.4, pad + ow * 1.4, samp, sp)
            op = skia.Paint(ColorFilter=_cm_silhouette(*col[:3]), AntiAlias=True)
            if cut:                                   # ink line outside the white sticker edge, like the cartoon
                ink = self.theme.rgba(self.theme.d.get("rig", {}).get("outline", "ink"))
                ip = skia.Paint(ColorFilter=_cm_silhouette(*ink[:3]), AntiAlias=True)
                for k in range(16):
                    a = 2 * math.pi * k / 16
                    c.drawImage(raw, pad + math.cos(a) * ow * 1.45, pad + math.sin(a) * ow * 1.45, samp, ip)
            for k in range(16):
                a = 2 * math.pi * k / 16
                c.drawImage(raw, pad + math.cos(a) * ow, pad + math.sin(a) * ow, samp, op)
            p = skia.Paint(AntiAlias=True)
            if cut and st != "stamp":
                p.setColorFilter(skia.ColorFilters.Matrix(_saturate(1.25)))
            if st == "stamp" or self.style.get("tint") == "sepia":
                p.setColorFilter(SEPIA)
            c.drawImage(raw, pad, pad, samp, p)
        elif st == "glow":
            col = self.theme.rgba(self.style.get("outline_color", "primary"))
            gp = skia.Paint(ColorFilter=_cm_silhouette(*col[:3]),
                            MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, bucket * 0.05))
            gp.setImageFilter(skia.ImageFilters.Blur(bucket * 0.06, bucket * 0.06))
            c.drawImage(raw, pad, pad, samp, gp)
            c.drawImage(raw, pad, pad, samp, gp)
            c.drawImage(raw, pad, pad, samp, skia.Paint(AntiAlias=True))
        else:
            c.drawImage(raw, pad, pad, samp, skia.Paint(AntiAlias=True))
        img = surf.makeImageSnapshot()
        self._img[key] = img
        return img

    def draw(self, canvas: skia.Canvas, e: str, cx: float, cy: float, size: float, rot: float = 0.0,
             alpha: float = 1.0, flip: bool = False, sx: float = 1.0, sy: float = 1.0) -> None:
        if size < 2 or alpha <= 0.01:
            return
        img = self.get(e, size * max(sx, sy))
        full = size * img.width() / (img.width() / 1.32)  # image includes padding (pad = 16% each side)
        canvas.save()
        canvas.translate(cx, cy)
        if rot:
            canvas.rotate(rot)
        canvas.scale((-1 if flip else 1) * sx, sy)
        p = skia.Paint(AntiAlias=True)
        if alpha < 1:
            p.setAlphaf(alpha)
        canvas.drawImageRect(img, skia.Rect.MakeXYWH(-full / 2, -full / 2, full, full),
                             skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear), p)
        canvas.restore()
