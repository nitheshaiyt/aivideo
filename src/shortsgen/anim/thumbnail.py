"""Auto-thumbnails (16:9 long videos) and the thumbnail-style first frame ("poster") for Shorts, plus the
animated Subscribe / Follow call-to-action overlay used in both 9:16 and 16:9.

A thumbnail = bright illustrated world + sunburst + big character with an expressive pose + the subject picture
(sticker) + a huge 2-4 word title with heavy outline. All drawn with the same skia engine and theme as the video.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import skia

from . import gfx
from .easing import clamp, ease, easeOutBack
from .icons import IconBank
from .rig import Character
from .theme import Theme
from .world import get_world, ground_y

AA = dict(AntiAlias=True)


def short_title(text: str, n: int = 4) -> str:
    w = [x for x in str(text or "").replace("#Shorts", "").split() if x]
    return " ".join(w[:n]).upper()


def draw_poster(c: skia.Canvas, th: Theme, icons: IconBank, W: int, H: int, title: str, emoji: str = "\u2728",
                role: str = "narrator", env: str = "sky", seed: int = 7, expression: str = "surprised",
                pose: str = "gasp", badge: str | None = None) -> None:
    u = min(W, H) / 1080
    port = H > W
    get_world(env, th, W, H, seed).draw(c, 0.0, dict(zoom=1.0, x=0, y=0, fx=W / 2, fy=H / 2))
    # brighten + punchy radial burst behind the subject
    c.drawRect(skia.Rect.MakeWH(W, H), skia.Paint(Color=skia.Color(255, 255, 255, 30)))
    sx, sy = (W * 0.63, H * 0.29) if port else (W * 0.73, H * 0.43)
    gfx.burst(c, th, sx, sy, max(W, H) * 0.55, 0.0, "accent", rays=18, alpha=0.45)
    # character
    ch = Character(th, role, pose, expression, seed=seed, facing=-1 if not port else 1)
    gy = ground_y(W, H)
    if port:
        ch.draw(c, W * 0.22, H * 0.56, H * 0.34, 3.0, enter=-5)
    else:
        ch.draw(c, W * 0.2, gy + H * 0.12, H * 0.5, 3.0, enter=-5)
    # subject sticker
    ssz = (W * 0.56) if port else (H * 0.62)
    c.drawCircle(sx, sy, ssz * 0.56, skia.Paint(**AA, Color=th.color("card", 0.92)))
    c.drawCircle(sx, sy, ssz * 0.56, gfx.stroke_paint(th, "ink", 14, u))
    icons.draw(c, emoji or "\u2728", sx, sy, ssz * 0.82, rot=-6)
    # huge title
    title = (title or "").upper()
    maxw = W * (0.92 if port else 0.6)
    fs = (190 if port else 150) * u
    f = th.font("title", fs)
    lines = gfx.wrap(f, title, maxw, 3)
    while (len(lines) > 3 or any(f.measureText(l) > maxw for l in lines)) and fs > 40 * u:
        fs *= 0.92
        f = th.font("title", fs)
        lines = gfx.wrap(f, title, maxw, 3)
    lh = fs * 1.02
    if port:
        x0, y0, align = W / 2, H * 0.64, "center"
    else:
        x0, y0, align = W * 0.04, H * 0.2, "left"
    for i, line in enumerate(lines):
        y = y0 + i * lh
        stroke = skia.Paint(**AA, Style=skia.Paint.kStroke_Style, StrokeWidth=fs * 0.2, Color=th.color("ink"),
                            StrokeJoin=skia.Paint.kRound_Join)
        fill = th.color("accent") if i == len(lines) - 1 else skia.ColorWHITE
        xx = x0 - f.measureText(line) / 2 if align == "center" else x0
        base = gfx.baseline_for_center(f, y)
        c.drawString(line, xx + fs * 0.05, base + fs * 0.07, f, skia.Paint(**AA, Color=skia.Color(0, 0, 0, 120)))
        c.drawString(line, xx, base, f, stroke)
        c.drawString(line, xx, base, f, skia.Paint(**AA, Color=fill))
    if badge:   # e.g. "PART 2", "QUIZ", "TOP 5"
        bf = th.font("title", 64 * u)
        bw = bf.measureText(badge) + 60 * u
        bx, by = (W - bw - 40 * u, 40 * u) if not port else (W / 2 - bw / 2, H * 0.08)
        gfx.card(c, th, skia.Rect.MakeXYWH(bx, by, bw, 100 * u), fill="primary", radius=26, u=u)
        gfx.text(c, th, badge, bx + bw / 2, by + 50 * u, bf, fill="text_on_primary")


def render_png(path: Path, theme: Theme, W: int, H: int, **kw) -> Path:
    arr = np.zeros((H, W, 4), np.uint8)
    surf = skia.Surface(arr, colorType=skia.kRGBA_8888_ColorType, alphaType=skia.kPremul_AlphaType)
    c = surf.getCanvas()
    c.clear(skia.ColorWHITE)
    draw_poster(c, theme, IconBank(theme), W, H, **kw)
    surf.flushAndSubmit()
    img = surf.makeImageSnapshot()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = img.encodeToData(skia.kJPEG if path.suffix.lower() in (".jpg", ".jpeg") else skia.kPNG, 92)
    path.write_bytes(bytes(data))
    return path


def poster_image(theme: Theme, icons: IconBank, W: int, H: int, **kw) -> skia.Image:
    surf = skia.Surface(W, H)
    c = surf.getCanvas()
    c.clear(skia.ColorWHITE)
    draw_poster(c, theme, icons, W, H, **kw)
    return surf.makeImageSnapshot()


# ------------------------------------------------------------------ CTA overlay
def _yt_logo(c, x, y, s):
    c.drawRRect(skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(x - s * 0.7, y - s * 0.5, s * 1.4, s), s * 0.28, s * 0.28),
                skia.Paint(**AA, Color=skia.Color(255, 0, 0)))
    p = skia.Path()
    p.moveTo(x - s * 0.18, y - s * 0.26); p.lineTo(x + s * 0.3, y); p.lineTo(x - s * 0.18, y + s * 0.26); p.close()
    c.drawPath(p, skia.Paint(**AA, Color=skia.ColorWHITE))


def _fb_logo(c, th, x, y, s):
    c.drawCircle(x, y, s * 0.55, skia.Paint(**AA, Color=skia.Color(24, 119, 242)))
    f = th.font("title", s * 0.9)
    gfx.text(c, th, "f", x + s * 0.05, y + s * 0.06, f, fill="#FFFFFF")


def _hand(c, x, y, s, press):
    """Simple pointing-hand cursor."""
    c.save()
    c.translate(x, y)
    c.scale(1 - 0.12 * press, 1 - 0.12 * press)
    body = skia.Path()
    body.addRoundRect(skia.Rect.MakeXYWH(-s * 0.12, -s * 0.05, s * 0.5, s * 0.45), s * 0.16, s * 0.16)
    body.addRoundRect(skia.Rect.MakeXYWH(-s * 0.12, -s * 0.5, s * 0.17, s * 0.55), s * 0.08, s * 0.08)
    c.drawPath(body, skia.Paint(**AA, Color=skia.ColorWHITE))
    c.drawPath(body, skia.Paint(**AA, Style=skia.Paint.kStroke_Style, StrokeWidth=s * 0.045, Color=skia.Color(30, 30, 40)))
    c.restore()


def draw_cta(c: skia.Canvas, th: Theme, W: int, H: int, t: float, dur: float = 3.2, subscribed_label: str = "SUBSCRIBED") -> None:
    """t = local time since the CTA started. Two buttons pop in, a hand taps Subscribe, then Follow."""
    if t < 0 or t > dur:
        return
    u = min(W, H) / 1080
    port = H > W
    a = clamp(t / 0.25) * clamp((dur - t) / 0.3)
    cy = H * (0.735 if port else 0.12)   # portrait: below the captions, above the Shorts UI; clear of speech bubbles
    bw, bh = (W * 0.4, 112 * u) if port else (W * 0.19, 92 * u)
    gap = 26 * u
    xs = [W / 2 - gap / 2 - bw / 2, W / 2 + gap / 2 + bw / 2]
    tap1, tap2 = 0.9, 1.9
    f = th.font("title", bh * 0.36)
    for k, x in enumerate(xs):
        e = easeOutBack(clamp((t - 0.08 * k) / 0.45), 2.2)
        c.saveLayerAlpha(None, int(255 * a))
        c.save()
        c.translate(x, cy)
        tp = tap1 if k == 0 else tap2
        press = math.exp(-((t - tp) / 0.08) ** 2)
        s = e * (1 - 0.08 * press)
        c.scale(s, s)
        done = t > tp
        col = (skia.Color(255, 0, 0) if not done else skia.Color(90, 90, 100)) if k == 0 else \
              (skia.Color(24, 119, 242) if not done else skia.Color(90, 90, 100))
        rr = skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(-bw / 2, -bh / 2, bw, bh), bh / 2, bh / 2)
        c.drawRRect(rr.makeOffset(0, 8 * u), skia.Paint(**AA, Color=skia.Color(0, 0, 0, 70)))
        c.drawRRect(rr, skia.Paint(**AA, Color=col))
        c.drawRRect(rr, skia.Paint(**AA, Style=skia.Paint.kStroke_Style, StrokeWidth=5 * u, Color=skia.ColorWHITE))
        lx = -bw / 2 + bh * 0.62
        if k == 0:
            c.drawCircle(lx, 0, bh * 0.36, skia.Paint(**AA, Color=skia.ColorWHITE))
            _yt_logo(c, lx, 0, bh * 0.42)
            label = subscribed_label if done else "SUBSCRIBE"
        else:
            _fb_logo(c, th, lx, 0, bh * 0.62)
            label = "FOLLOWING" if done else "FOLLOW"
        gfx.text(c, th, label, lx + bh * 0.42 + (bw - bh * 1.04) / 2, 0, f, fill="#FFFFFF")
        if done and k == 0:   # bell wiggle
            ang = math.sin((t - tp) * 25) * 20 * math.exp(-(t - tp) * 3)
            c.save(); c.translate(bw / 2 - 6 * u, -bh * 0.5); c.rotate(ang)
            b = skia.Path()
            r = bh * 0.2
            b.moveTo(-r, r * 0.6); b.quadTo(-r, -r, 0, -r); b.quadTo(r, -r, r, r * 0.6); b.close()
            c.drawPath(b, skia.Paint(**AA, Color=th.color("accent")))
            c.drawCircle(0, r * 0.8, r * 0.25, skia.Paint(**AA, Color=th.color("accent")))
            c.restore()
        c.restore()
        c.restore()
        # sparkles on tap
        q = t - tp
        if 0 < q < 0.5:
            for j in range(8):
                ang = j * math.tau / 8
                r = bw * 0.35 + q * 260 * u
                c.drawCircle(x + math.cos(ang) * r, cy + math.sin(ang) * r * 0.5, 9 * u * (1 - q * 2),
                             skia.Paint(**AA, Color=th.color("accent")))
    # the hand moves from button 1 to button 2
    if t > 0.45:
        p = ease("easeInOutCubic", clamp((t - 1.2) / 0.5))
        hx = xs[0] + (xs[1] - xs[0]) * p + bw * 0.18
        hy = cy + bh * 0.55 + 40 * u * (1 - clamp((t - 0.45) / 0.3))
        press = max(math.exp(-((t - tap1) / 0.08) ** 2), math.exp(-((t - tap2) / 0.08) ** 2))
        c.saveLayerAlpha(None, int(255 * a))
        _hand(c, hx, hy, 140 * u, press)
        c.restore()
