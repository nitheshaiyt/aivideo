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
    f, lines, fs = gfx.fit_lines(lambda z: th.font("title", z), title, maxw, 3, fs, 40 * u, 0.92)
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
        if gfx.needs_shaping(line):                    # fix-8: Malayalam title, HarfBuzz-shaped
            gfx.text(c, th, line, x0, y, f, fill=fill, align=align, stroke=th.color("ink"), stroke_w=fs * 0.2,
                     shadow=fs * 0.07)
            continue
        xx = x0 - gfx.measure(f, line) / 2 if align == "center" else x0
        base = gfx.baseline_for_center(f, y)
        c.drawString(line, xx + fs * 0.05, base + fs * 0.07, f, skia.Paint(**AA, Color=skia.Color(0, 0, 0, 120)))
        c.drawString(line, xx, base, f, stroke)
        c.drawString(line, xx, base, f, skia.Paint(**AA, Color=fill))
    if badge:   # e.g. "PART 2", "QUIZ", "TOP 5"
        bf = th.font("title", 64 * u)
        bw = gfx.measure(bf, badge) + 60 * u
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


CTA_DEFAULTS = {"seconds": 4.2, "headline": "ENJOYED THIS?", "youtube": "SUBSCRIBE ON YOUTUBE",
                "facebook": "FOLLOW ON FACEBOOK", "youtube_done": "SUBSCRIBED", "facebook_done": "FOLLOWING",
                "handle": "@NidhiVerseSimplified"}


def _bell(c, x, y, r, col, ring: float = 0.0):
    """Notification bell (original vector drawing) with optional ring waves."""
    b = skia.Path()
    b.moveTo(-r, r * 0.62); b.quadTo(-r * 0.9, -r * 0.95, 0, -r); b.quadTo(r * 0.9, -r * 0.95, r, r * 0.62); b.close()
    c.save(); c.translate(x, y)
    c.drawPath(b, skia.Paint(**AA, Color=col))
    c.drawRect(skia.Rect.MakeXYWH(-r * 1.12, r * 0.55, r * 2.24, r * 0.2), skia.Paint(**AA, Color=col))
    c.drawCircle(0, r * 0.95, r * 0.22, skia.Paint(**AA, Color=col))
    c.drawCircle(0, -r * 1.05, r * 0.14, skia.Paint(**AA, Color=col))
    if ring > 0:
        wp = skia.Paint(**AA, Style=skia.Paint.kStroke_Style, StrokeWidth=r * 0.16, Color=col,
                        StrokeCap=skia.Paint.kRound_Cap)
        wp.setAlphaf(clamp(ring))
        for side in (-1, 1):
            for k in (1, 2):
                rr = r * (1.25 + 0.42 * k)
                c.drawArc(skia.Rect.MakeXYWH(-rr, -rr * 0.9, 2 * rr, 2 * rr),
                          (-35 if side > 0 else 215 - 70) + (0 if side > 0 else 0), 70, False, wp)
    c.restore()


def _check(c, x, y, s, col=skia.ColorWHITE):
    p = skia.Path(); p.moveTo(x - s * 0.5, y); p.lineTo(x - s * 0.12, y + s * 0.38); p.lineTo(x + s * 0.55, y - s * 0.4)
    c.drawPath(p, skia.Paint(**AA, Style=skia.Paint.kStroke_Style, StrokeWidth=s * 0.22, Color=col,
                             StrokeCap=skia.Paint.kRound_Cap, StrokeJoin=skia.Paint.kRound_Join))


def draw_cta(c: skia.Canvas, th: Theme, W: int, H: int, t: float, dur: float = 4.2, subscribed_label: str = "",
             cfg: dict | None = None) -> None:
    """Catchy 'Subscribe on YouTube + Follow on Facebook' card. t = seconds since it started.
    9:16: centred card, stacked buttons. 16:9: compact top banner, buttons side by side.
    Pop-in with bounce, staggered buttons, a hand taps Subscribe (bell rings) then Follow, gentle bob, pop-out.
    Icons are original vector drawings in the platforms' colours (no logo image files)."""
    if t < 0 or t > dur:
        return
    if (cfg or {}).get("lang") == "ml":                 # fix-8 (t183u): Malayalam-only CTA, no platform buttons
        return draw_cta_ml(c, th, W, H, t, dur, (cfg or {}).get("ml_lines"))
    k = {**CTA_DEFAULTS, **(cfg or {})}
    if subscribed_label:
        k["youtube_done"] = subscribed_label
    u = min(W, H) / 1080
    port = H > W
    out = clamp((dur - t) / 0.35)
    pop = easeOutBack(clamp(t / 0.5), 2.6) * (0.6 + 0.4 * out)
    alpha = clamp(t / 0.15) * out
    bob = math.sin(t * 4.2) * 6 * u * clamp((t - 0.6) / 0.4)
    tap1, tap2 = 1.25, 2.35
    red, blue, grey = skia.Color(232, 24, 24), skia.Color(24, 119, 242), skia.Color(84, 88, 100)
    if port:
        cw, bh = W * 0.84, 128 * u
        ch = 175 * u + bh * 2 + 28 * u + 100 * u
        cx, cy = W / 2, H * 0.64
        btn = [(cx, cy - ch / 2 + 175 * u + bh / 2), (cx, cy - ch / 2 + 175 * u + bh * 1.5 + 28 * u)]
        bw = cw - 70 * u
        head_y, handle_y = cy - ch / 2 + 92 * u, cy + ch / 2 - 48 * u
    else:
        cw, bh = W * 0.62, 96 * u
        ch = bh + 170 * u
        cx, cy = W / 2, H * 0.03 + ch / 2
        bw = (cw - 90 * u) / 2
        btn = [(cx - bw / 2 - 15 * u, cy + 26 * u), (cx + bw / 2 + 15 * u, cy + 26 * u)]
        head_y, handle_y = cy - ch / 2 + 50 * u, None
    c.saveLayerAlpha(None, int(255 * alpha))
    c.save()
    c.translate(cx, cy + bob)
    c.scale(pop, pop)
    c.translate(-cx, -cy)
    card = skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(cx - cw / 2, cy - ch / 2, cw, ch), 44 * u, 44 * u)
    c.drawRRect(card.makeOffset(0, 14 * u), skia.Paint(**AA, Color=skia.Color(0, 0, 0, 90)))
    c.drawRRect(card, skia.Paint(**AA, Color=skia.Color(255, 255, 255, 246)))
    c.drawRRect(card, skia.Paint(**AA, Style=skia.Paint.kStroke_Style, StrokeWidth=7 * u, Color=th.color("accent")))
    # headline with a ringing bell
    hf = th.font("title", (64 if port else 52) * u)
    hw = gfx.measure(hf, k["headline"])
    ring_t = t - tap1
    ang = math.sin(ring_t * 26) * 24 * math.exp(-ring_t * 2.2) if ring_t > 0 else math.sin(t * 9) * 6
    bx = cx - hw / 2 - 52 * u
    c.save(); c.translate(bx, head_y); c.rotate(ang)
    _bell(c, 0, 0, 26 * u, skia.Color(255, 176, 0), ring=clamp(1 - ring_t / 1.2) if ring_t > 0 else 0)
    c.restore()
    gfx.text(c, th, k["headline"], cx + 30 * u, head_y, hf, fill=skia.Color(25, 25, 35))
    # buttons
    f = th.font("title", bh * (0.34 if port else 0.33))
    for i, (x, y) in enumerate(btn):
        tp = tap1 if i == 0 else tap2
        e = easeOutBack(clamp((t - 0.22 - 0.14 * i) / 0.45), 3.0)
        press = math.exp(-((t - tp) / 0.09) ** 2)
        done = t > tp + 0.05
        sc = e * (1 - 0.1 * press) * (1 + 0.035 * math.sin(t * 7 + i) * (0 if done else 1) * clamp(t - 0.7))
        c.save(); c.translate(x, y); c.scale(sc, sc)
        rr = skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(-bw / 2, -bh / 2, bw, bh), bh / 2, bh / 2)
        col = grey if done else (red if i == 0 else blue)
        c.drawRRect(rr.makeOffset(0, 7 * u), skia.Paint(**AA, Color=skia.Color(0, 0, 0, 70)))
        c.drawRRect(rr, skia.Paint(**AA, Color=col))
        # shine sweep
        q = (t * 0.7 + i * 0.35) % 1.6
        if q < 1 and not done:
            c.save(); c.clipRRect(rr, True)
            sx = -bw / 2 + q * (bw + bh)
            sp = skia.Path(); sp.moveTo(sx, -bh / 2); sp.lineTo(sx + bh * 0.35, -bh / 2)
            sp.lineTo(sx - bh * 0.15, bh / 2); sp.lineTo(sx - bh * 0.5, bh / 2); sp.close()
            c.drawPath(sp, skia.Paint(**AA, Color=skia.Color(255, 255, 255, 60)))
            c.restore()
        lx = -bw / 2 + bh * 0.58
        ib = 1 + 0.18 * math.exp(-((t - tp - 0.1) / 0.12) ** 2)       # icon bounce on tap
        c.save(); c.translate(lx, 0); c.scale(ib, ib)
        c.drawCircle(0, 0, bh * 0.36, skia.Paint(**AA, Color=skia.ColorWHITE))
        if i == 0:
            _yt_logo(c, 0, 0, bh * 0.4)
        else:
            _fb_logo(c, th, 0, 0, bh * 0.6)
        c.restore()
        label = (k["youtube_done"] if i == 0 else k["facebook_done"]) if done else (k["youtube"] if i == 0 else k["facebook"])
        tx = lx + bh * 0.42 + (bw / 2 - lx - bh * 0.42) / 2
        fs = gfx.fit_size(th, "title", label, bw - bh * 1.25 - (50 * u if done else 0), f.getSize())
        lf = th.font("title", fs)
        gfx.text(c, th, label, tx - (22 * u if done else 0), 0, lf, fill="#FFFFFF")
        if done:
            _check(c, tx + gfx.measure(lf, label) / 2 + 12 * u, 0, bh * 0.28)
        c.restore()
        qq = t - tp
        if 0 < qq < 0.6:                                   # confetti burst on tap
            cols = [th.color("accent"), skia.Color(255, 176, 0), red if i == 0 else blue, skia.Color(40, 200, 120)]
            for j in range(12):
                a2 = j * math.tau / 12 + i
                r = bw * (0.2 if port else 0.3) + qq * 420 * u
                c.drawCircle(x + math.cos(a2) * r, y + math.sin(a2) * r * 0.55, 10 * u * (1 - qq / 0.6),
                             skia.Paint(**AA, Color=cols[j % 4]))
    if handle_y and k.get("handle"):
        gfx.text(c, th, k["handle"], cx, handle_y, th.font("title", 40 * u), fill=skia.Color(90, 90, 105))
    c.restore()
    # hand cursor: slides in, taps Subscribe, moves to Follow, taps
    if t > 0.7:
        p = ease("easeInOutCubic", clamp((t - 1.55) / 0.6))
        hx = btn[0][0] + (btn[1][0] - btn[0][0]) * p + bw * (0.3 if port else 0.22)
        hy = btn[0][1] + (btn[1][1] - btn[0][1]) * p + bh * 0.42 + 60 * u * (1 - clamp((t - 0.7) / 0.35)) + bob
        press = max(math.exp(-((t - tap1) / 0.09) ** 2), math.exp(-((t - tap2) / 0.09) ** 2))
        _hand(c, hx, hy, (150 if port else 120) * u, press)
    c.restore()


def _bubble(c, x, y, s, col):
    """Speech bubble with three dots (comments) - original vector drawing."""
    rr = skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(x - s, y - s * 0.72, s * 2, s * 1.44), s * 0.5, s * 0.5)
    c.drawRRect(rr, skia.Paint(**AA, Color=col))
    tail = skia.Path(); tail.moveTo(x - s * 0.45, y + s * 0.6); tail.lineTo(x - s * 0.75, y + s * 1.05)
    tail.lineTo(x - s * 0.05, y + s * 0.66); tail.close()
    c.drawPath(tail, skia.Paint(**AA, Color=col))
    for i in (-1, 0, 1):
        c.drawCircle(x + i * s * 0.48, y, s * 0.15, skia.Paint(**AA, Color=skia.ColorWHITE))


def draw_cta_ml(c: skia.Canvas, th: Theme, W: int, H: int, t: float, dur: float, lines=None) -> None:
    """Malayalam end card: 'follow for more + share your thoughts in the comments' in Malayalam (HarfBuzz-shaped),
    a ringing bell and a comment bubble. No YouTube/Facebook buttons or English words."""
    from ..language import ML_CTA_LINES
    lines = [x for x in (lines or ML_CTA_LINES) if x][:2]
    u = min(W, H) / 1080
    port = H > W
    out = clamp((dur - t) / 0.4)
    pop = easeOutBack(clamp(t / 0.55), 2.2) * (0.7 + 0.3 * out)
    alpha = clamp(t / 0.2) * out
    bob = math.sin(t * 3.0) * 5 * u * clamp((t - 0.6) / 0.4)
    cw = W * (0.88 if port else 0.66)
    fs0 = (92 if port else 60) * u
    mk = lambda z: th.font("title", z)
    fitted = [gfx.fit_lines(mk, ln, cw - 100 * u, 2 if port else 1, fs0, 30 * u) for ln in lines]
    fs = min(f[2] for f in fitted) if fitted else fs0
    rows = [(i, r) for i, ln in enumerate(lines) for r in gfx.wrap(mk(fs), ln, cw - 100 * u, 2 if port else 1)]
    lh = fs * 1.5
    icon = (84 if port else 64) * u
    ch = 70 * u + icon + 30 * u + lh * len(rows) + 50 * u + 18 * u * (len(lines) - 1)
    cx = W / 2
    cy = H * 0.60 if port else H * 0.04 + ch / 2
    c.saveLayerAlpha(None, int(255 * alpha))
    c.save(); c.translate(cx, cy + bob); c.scale(pop, pop); c.translate(-cx, -cy)
    card = skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(cx - cw / 2, cy - ch / 2, cw, ch), 44 * u, 44 * u)
    c.drawRRect(card.makeOffset(0, 14 * u), skia.Paint(**AA, Color=skia.Color(0, 0, 0, 90)))
    c.drawRRect(card, skia.Paint(**AA, Color=skia.Color(255, 255, 255, 246)))
    c.drawRRect(card, skia.Paint(**AA, Style=skia.Paint.kStroke_Style, StrokeWidth=7 * u, Color=th.color("accent")))
    iy = cy - ch / 2 + 70 * u + icon / 2 - 20 * u
    ring = clamp(1 - (t - 0.9) / 1.2) if t > 0.9 else 0
    ang = math.sin((t - 0.9) * 26) * 22 * math.exp(-(t - 0.9) * 2.2) if t > 0.9 else 0
    c.save(); c.translate(cx - icon * 0.9, iy); c.rotate(ang)
    _bell(c, 0, 0, icon * 0.5, skia.Color(255, 176, 0), ring=ring)
    c.restore()
    bs = 1 + 0.12 * math.exp(-((t - 1.8) / 0.12) ** 2)
    c.save(); c.translate(cx + icon * 0.9, iy); c.scale(bs, bs)
    _bubble(c, 0, 0, icon * 0.48, th.color("accent"))
    c.restore()
    y = iy + icon / 2 + 30 * u + lh / 2
    prev = 0
    for i, ln in rows:
        if i != prev:
            y += 18 * u
            prev = i
        e = easeOutBack(clamp((t - 0.25 - 0.25 * i) / 0.45), 2.0)
        c.save(); c.translate(cx, y); c.scale(e, e)
        gfx.text(c, th, ln, 0, 0, mk(fs), fill=skia.Color(25, 25, 35) if i == 0 else skia.Color(20, 90, 200))
        c.restore()
        y += lh
    c.restore()
    c.restore()


def cta_windows(settings: dict, mode: str, duration: float, last_scene_start: float) -> list[tuple[float, float]]:
    """When the CTA shows. Defaults: Shorts once (end), long videos twice (mid-video + end). settings['cta']:
    enabled, seconds, short_positions, long_positions (each 'end', 'mid', a 0-1 fraction or seconds > 1)."""
    cc = settings.get("cta", {}) or {}
    if not cc.get("enabled", True) or duration < 8:
        return []
    d = float(cc.get("seconds", CTA_DEFAULTS["seconds"]))
    pos = cc.get("short_positions", ["end"]) if mode == "short" else cc.get("long_positions", ["mid", "end"])
    out = []
    for p in pos:
        if p == "end":
            t0 = max(last_scene_start + 0.3, duration - d - 0.25)
        elif p == "mid":
            t0 = duration * 0.5
        else:
            v = float(p)
            t0 = duration * v if v <= 1 else v
        t0 = max(1.0, min(t0, duration - d - 0.1))
        if all(abs(t0 - a) > d + 1 for a, _ in out):
            out.append((round(t0, 2), d))
    return sorted(out)
