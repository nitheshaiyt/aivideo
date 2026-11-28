"""Topic animations: procedural vector effects composed into story scenes.

Each effect draws either behind the characters ("back") or in front of them ("front"). Positioned effects use an
anchor that the scene picks so they don't cover the characters. Some effects also ask for camera shake.
Colours go through the world Painter, so effects pick up the theme tint (neon night / vintage sepia)."""
from __future__ import annotations

import math
import random

import skia

from .easing import clamp, easeOutBack

AA = dict(AntiAlias=True)
FRONT = {"rain", "snow", "bubbles", "sparkles", "embers", "leaves", "dust", "wind", "waves"}
ANCHORED = {"fire", "explosion", "plant", "orbit", "volcano", "tornado", "smoke", "gears", "dna", "atom", "lightning"}
EFFECTS = sorted(FRONT | ANCHORED | {"fish", "birds", "meteor", "dino"})
FX_ALIASES = {"water": "waves", "ocean": "waves", "flames": "fire", "campfire": "fire", "boom": "explosion",
              "blast": "explosion", "impact": "explosion", "growth": "plant", "tree": "plant", "flower": "plant",
              "planets": "orbit", "solar_system": "orbit", "storm": "lightning", "thunder": "lightning",
              "breeze": "wind", "school_of_fish": "fish", "flock": "birds", "stars": "sparkles", "magic": "sparkles",
              "glitter": "sparkles", "autumn": "leaves", "sand": "dust", "eruption": "volcano", "asteroid": "meteor",
              "comet": "meteor", "twister": "tornado", "steam": "smoke", "machine": "gears", "technology": "gears",
              "genetics": "dna", "chemistry": "atom", "physics": "atom", "dinosaur": "dino", "snowfall": "snow"}


def norm_fx(v):
    v = str(v or "").lower().strip().replace(" ", "_")
    if v in EFFECTS:
        return v
    return FX_ALIASES.get(v)


class FxCtx:
    def __init__(self, W, H, u, gy, P, theme, seed):
        self.W, self.H, self.u, self.gy, self.P, self.th = W, H, u, gy, P, theme
        self.seed = seed


def _rng(E, k):
    return random.Random(E.seed * 977 + k)


def P(E, hexc, a=1.0):
    return skia.Paint(**AA, Color=E.P.col(hexc, a))


# ----------------------------------------------------------------------------- full-frame effects
def fx_rain(c, E, t, ax, ay, t0):
    r = _rng(E, 1)
    drops = [(r.random(), r.random(), r.uniform(0.8, 1.3)) for _ in range(90)]
    p = skia.Paint(**AA, Color=E.P.col("#9FD3FF", 0.75), StrokeWidth=4 * E.u, StrokeCap=skia.Paint.kRound_Cap)
    for x, y, sp in drops:
        yy = ((y + t * 1.1 * sp) % 1.1 - 0.05) * E.gy
        xx = (x * 1.2 - 0.1) * E.W - yy * 0.12
        c.drawLine(xx, yy, xx - 10 * E.u, yy + 46 * E.u, p)
    for k in range(10):  # splashes
        ph = (t * 1.5 + k * 0.37) % 1
        x = ((k * 0.137 + 0.05) % 1) * E.W
        rr = (6 + ph * 40) * E.u
        c.drawOval(skia.Rect.MakeLTRB(x - rr, E.gy + 30 * E.u - rr * 0.3, x + rr, E.gy + 30 * E.u + rr * 0.3),
                   skia.Paint(**AA, Color=E.P.col("#CFEAFF", 0.6 * (1 - ph)), Style=skia.Paint.kStroke_Style, StrokeWidth=3 * E.u))
    _storm_cloud(c, E, t, E.W * 0.5, E.H * 0.06, 1.6)


def _storm_cloud(c, E, t, x, y, s, col="#8A97A8"):
    for k, (dx, dy, rr) in enumerate(((-0.6, 0.05, 0.3), (-0.25, -0.08, 0.4), (0.15, -0.02, 0.38), (0.5, 0.06, 0.3), (0.85, 0.1, 0.25), (-0.95, 0.1, 0.25))):
        c.drawCircle(x + dx * E.W * 0.4 * s / 1.6 + math.sin(t * 0.5 + k) * 6 * E.u, y + dy * E.W * 0.2,
                     rr * E.W * 0.25 * s / 1.6, P(E, col, 0.97))


def fx_snow(c, E, t, ax, ay, t0):
    r = _rng(E, 2)
    for k in range(70):
        x, y, s, ph = r.random(), r.random(), r.uniform(4, 11), r.uniform(0, 6.28)
        yy = ((y + t * 0.08 * (s / 7)) % 1.05) * E.H
        xx = x * E.W + math.sin(t * 1.2 + ph) * 30 * E.u
        c.drawCircle(xx, yy, s * E.u, P(E, "#FFFFFF", 0.9))


def fx_bubbles(c, E, t, ax, ay, t0):
    r = _rng(E, 3)
    for k in range(26):
        x, ph, s, sp = r.random(), r.random(), r.uniform(8, 26), r.uniform(0.06, 0.14)
        yy = (1 - ((ph + t * sp) % 1)) * E.H
        xx = x * E.W + math.sin(t * 2 + k) * 14 * E.u
        c.drawCircle(xx, yy, s * E.u, skia.Paint(**AA, Color=E.P.col("#E0F7FF", 0.75), Style=skia.Paint.kStroke_Style, StrokeWidth=3 * E.u))
        c.drawCircle(xx - s * 0.35 * E.u, yy - s * 0.35 * E.u, s * 0.22 * E.u, P(E, "#FFFFFF", 0.8))


def _star4(c, x, y, r, paint):
    p = skia.Path()
    p.moveTo(x, y - r); p.quadTo(x, y, x + r, y); p.quadTo(x, y, x, y + r); p.quadTo(x, y, x - r, y); p.quadTo(x, y, x, y - r)
    c.drawPath(p, paint)


def fx_sparkles(c, E, t, ax, ay, t0):
    r = _rng(E, 4)
    for k in range(22):
        x, y, ph, s = r.random(), r.uniform(0.05, 0.65), r.uniform(0, 6.28), r.uniform(14, 34)
        a = clamp(math.sin(t * 3 + ph))
        if a > 0.02:
            _star4(c, x * E.W, y * E.H, s * E.u * (0.5 + a * 0.5), P(E, r.choice(["#FFF59D", "#FFFFFF", "#FFD54F"]), a))


def fx_embers(c, E, t, ax, ay, t0):
    r = _rng(E, 5)
    for k in range(40):
        x, ph, sp = r.random(), r.random(), r.uniform(0.08, 0.2)
        q = (ph + t * sp) % 1
        yy = E.gy - q * E.H * 0.8
        xx = x * E.W + math.sin(t * 3 + k) * 20 * E.u
        c.drawCircle(xx, yy, (3 + 5 * (1 - q)) * E.u, P(E, r.choice(["#FFB300", "#FF7043", "#FFE082"]), 1 - q))


def _leaf(c, x, y, s, rot, paint):
    c.save(); c.translate(x, y); c.rotate(rot)
    p = skia.Path(); p.moveTo(-s, 0); p.quadTo(0, -s * 0.7, s, 0); p.quadTo(0, s * 0.7, -s, 0)
    c.drawPath(p, paint); c.restore()


def fx_leaves(c, E, t, ax, ay, t0):
    r = _rng(E, 6)
    for k in range(18):
        x, y, sp, ph = r.random(), r.random(), r.uniform(0.05, 0.1), r.uniform(0, 6.28)
        yy = ((y + t * sp) % 1.05) * E.H
        xx = (x + 0.06 * math.sin(t * 1.3 + ph)) * E.W
        _leaf(c, xx, yy, 16 * E.u, t * 90 + ph * 57, P(E, r.choice(["#F4A259", "#E76F51", "#8AB17D", "#E9C46A"])))


def fx_dust(c, E, t, ax, ay, t0):
    r = _rng(E, 7)
    for k in range(50):
        x, y, s = r.random(), r.uniform(0.3, 1.0), r.uniform(2, 6)
        xx = ((x + t * 0.03 * s / 4) % 1) * E.W
        c.drawCircle(xx, y * E.H + math.sin(t + k) * 10 * E.u, s * E.u, P(E, "#FFF3D6", 0.5))


def fx_wind(c, E, t, ax, ay, t0):
    r = _rng(E, 8)
    for k in range(7):
        ph = (t * 0.6 + k / 7) % 1
        y = r.uniform(0.1, 0.65) * E.H
        x = (ph * 1.6 - 0.3) * E.W
        p = skia.Path()
        p.moveTo(x - 260 * E.u, y)
        p.cubicTo(x - 120 * E.u, y - 30 * E.u, x - 40 * E.u, y + 30 * E.u, x + 60 * E.u, y)
        p.quadTo(x + 110 * E.u, y - 30 * E.u, x + 70 * E.u, y - 55 * E.u)
        c.drawPath(p, skia.Paint(**AA, Color=E.P.col("#FFFFFF", 0.8 * math.sin(ph * math.pi)), Style=skia.Paint.kStroke_Style,
                                 StrokeWidth=7 * E.u, StrokeCap=skia.Paint.kRound_Cap))
    fx_leaves(c, E, t * 2.5, ax, ay, t0)


def fx_waves(c, E, t, ax, ay, t0):
    base = E.gy + 10 * E.u
    for k, (col, amp, sp, off) in enumerate((("#4FC3F7", 18, 1.4, -10), ("#29B6F6", 22, -1.1, 40), ("#039BE5", 26, 1.7, 100))):
        p = skia.Path()
        y0 = base + off * E.u
        p.moveTo(0, E.H)
        x = 0.0
        while x <= E.W + 20:
            p.lineTo(x, y0 + math.sin(x / (140 * E.u) + t * sp + k) * amp * E.u + math.sin(x / (61 * E.u) - t * 2) * 6 * E.u)
            x += 14 * E.u
        p.lineTo(E.W, E.H)
        p.close()
        c.drawPath(p, P(E, col, 0.92))
        if k == 0:  # foam highlights
            for j in range(9):
                fx_ = ((j * 0.13 + t * 0.05 * sp) % 1) * E.W
                c.drawLine(fx_, y0 - 4 * E.u, fx_ + 50 * E.u, y0 - 6 * E.u,
                           skia.Paint(**AA, Color=E.P.col("#FFFFFF", 0.8), StrokeWidth=6 * E.u, StrokeCap=skia.Paint.kRound_Cap))


# ----------------------------------------------------------------------------- anchored effects
def fx_fire(c, E, t, ax, ay, t0):
    u = E.u
    s = 1.0
    c.drawCircle(ax, ay - 90 * u, 190 * u * (1 + 0.06 * math.sin(t * 13)), P(E, "#FFB74D", 0.22))
    for side in (-1, 1):  # logs
        c.save(); c.translate(ax, ay); c.rotate(side * 18)
        c.drawRoundRect(skia.Rect.MakeLTRB(-90 * u, -16 * u, 90 * u, 16 * u), 16 * u, 16 * u, P(E, "#6D4C41"))
        c.restore()
    for k, (col, sc) in enumerate((("#E53935", 1.0), ("#FF9800", 0.75), ("#FFEB3B", 0.45))):
        for j in range(3):
            fl = 0.85 + 0.25 * math.sin(t * (11 + j * 3) + k + j * 2)
            h = 210 * u * sc * fl * s
            w = 70 * u * sc * s
            x = ax + (j - 1) * 45 * u * sc
            p = skia.Path()
            p.moveTo(x - w, ay - 10 * u)
            p.cubicTo(x - w * 1.1, ay - h * 0.5, x + math.sin(t * 6 + j) * w * 0.5, ay - h * 0.7, x + math.sin(t * 7 + j) * 15 * u, ay - h)
            p.cubicTo(x + w * 0.4, ay - h * 0.6, x + w * 1.1, ay - h * 0.45, x + w, ay - 10 * u)
            p.close()
            c.drawPath(p, P(E, col))
    for k in range(12):
        q = (t * 0.8 + k / 12) % 1
        c.drawCircle(ax + math.sin(k * 3 + t * 2) * 60 * u * q, ay - 120 * u - q * 380 * u, (6 - 4 * q) * u, P(E, "#FFCA28", 1 - q))


def _burst_poly(cx, cy, r, n, inner, rot):
    p = skia.Path()
    for i in range(n * 2):
        rr = r if i % 2 == 0 else r * inner
        a = rot + i * math.pi / n
        (p.moveTo if i == 0 else p.lineTo)(cx + math.cos(a) * rr, cy + math.sin(a) * rr)
    p.close()
    return p


def fx_explosion(c, E, t, ax, ay, t0):
    q = t - t0
    if q < 0:
        return 0.0
    u = E.u
    r = _rng(E, 12)
    if q < 0.12:
        c.drawPaint(P(E, "#FFFFFF", 0.6 * (1 - q / 0.12)))
    e = easeOutBack(clamp(q / 0.35), 1.4)
    fade = clamp(1.4 - q) if q > 0.6 else 1.0
    R = 300 * u
    c.drawCircle(ax, ay, R * 1.5 * clamp(q / 0.5), skia.Paint(**AA, Color=E.P.col("#FFFFFF", 0.7 * (1 - clamp(q / 0.5))),
                                                            Style=skia.Paint.kStroke_Style, StrokeWidth=26 * u * (1 - clamp(q / 0.5)) + 1))
    for col, sc in (("#E53935", 1.0), ("#FF9800", 0.75), ("#FFEB3B", 0.48), ("#FFFFFF", 0.22)):
        if fade > 0:
            c.drawPath(_burst_poly(ax, ay, R * sc * e * fade, 11, 0.62, q * 0.6 + sc), P(E, col, fade))
    for k in range(18):  # debris
        a = r.uniform(0, math.tau)
        v = r.uniform(500, 1100) * u
        x = ax + math.cos(a) * v * q
        y = ay + math.sin(a) * v * q + 900 * u * q * q
        c.drawRect(skia.Rect.MakeXYWH(x, y, 18 * u, 18 * u), P(E, r.choice(["#5D4037", "#FF7043", "#424242"]), clamp(1.6 - q)))
    for k in range(7):  # lingering smoke
        sq = clamp((q - 0.4) / 2.5)
        if sq > 0:
            c.drawCircle(ax + (k - 3) * 60 * u + math.sin(k) * 30 * u, ay - sq * 250 * u - k % 2 * 40 * u, (80 + 90 * sq) * u,
                         P(E, "#9E9E9E", 0.5 * (1 - sq)))
    return 1.0 if q < 0.45 else 0.0


def fx_plant(c, E, t, ax, ay, t0):
    u = E.u
    g = clamp((t - t0) / 2.6)
    if g <= 0:
        return
    H = 520 * u
    sway = math.sin(t * 1.5) * 18 * u * g
    pts = []
    for k in range(25):
        f = k / 24 * g
        pts.append((ax + math.sin(f * 3.2) * 40 * u * f + sway * f * f, ay - f * H))
    path = skia.Path()
    path.moveTo(*pts[0])
    for p_ in pts[1:]:
        path.lineTo(*p_)
    c.drawPath(path, skia.Paint(**AA, Color=E.P.col("#2E7D32"), Style=skia.Paint.kStroke_Style, StrokeWidth=16 * u,
                                StrokeCap=skia.Paint.kRound_Cap, StrokeJoin=skia.Paint.kRound_Join))
    for k in range(5):
        f = (k + 1) / 6
        lp = clamp((g - f) / 0.15)
        if lp > 0:
            x, y = pts[int(min(24, f / g * 24))] if f <= g else pts[-1]
            side = -1 if k % 2 else 1
            _leaf(c, x + side * 55 * u * easeOutBack(lp), y, 55 * u * easeOutBack(lp), side * -25 + math.sin(t * 2 + k) * 6, P(E, "#43A047"))
    bp = clamp((g - 0.9) / 0.1)
    if bp > 0:
        x, y = pts[-1]
        e = easeOutBack(bp, 2.5)
        for k in range(7):
            a = k * math.tau / 7 + t * 0.4
            c.drawCircle(x + math.cos(a) * 42 * u * e, y + math.sin(a) * 42 * u * e, 32 * u * e, P(E, "#FF6F91"))
        c.drawCircle(x, y, 30 * u * e, P(E, "#FFD54F"))


def fx_orbit(c, E, t, ax, ay, t0):
    u = E.u
    R = min(E.W, E.H) * 0.4
    planets = [(0.38, "#90A4AE", 18, 1.6), (0.58, "#FFB74D", 26, 1.1), (0.8, "#42A5F5", 30, 0.8), (1.0, "#EF5350", 24, 0.6)]
    items = []
    for k, (rr, col, sz, sp) in enumerate(planets):
        a = t * sp + k * 1.7
        x, y = ax + math.cos(a) * R * rr, ay + math.sin(a) * R * rr * 0.36
        items.append((math.sin(a), x, y, sz, col, rr))
        c.drawOval(skia.Rect.MakeLTRB(ax - R * rr, ay - R * rr * 0.36, ax + R * rr, ay + R * rr * 0.36),
                   skia.Paint(**AA, Color=E.P.col("#FFFFFF", 0.35), Style=skia.Paint.kStroke_Style, StrokeWidth=3 * u))

    def planet(z, x, y, sz, col, rr):
        s = (1 + 0.25 * z) * sz * u * 1.6
        c.drawCircle(x, y, s, P(E, col))
        c.drawCircle(x - s * 0.3, y - s * 0.3, s * 0.35, P(E, "#FFFFFF", 0.35))
    for it in sorted(items):
        if it[0] < 0:
            planet(*it)
    for k in range(12):
        a = t * 0.3 + k * math.tau / 12
        c.drawLine(ax + math.cos(a) * 95 * u, ay + math.sin(a) * 95 * u, ax + math.cos(a) * 130 * u, ay + math.sin(a) * 130 * u,
                   skia.Paint(**AA, Color=E.P.col("#FFD54F"), StrokeWidth=10 * u, StrokeCap=skia.Paint.kRound_Cap))
    c.drawCircle(ax, ay, 120 * u * (1 + 0.04 * math.sin(t * 3)), P(E, "#FFE082", 0.4))
    c.drawCircle(ax, ay, 80 * u, P(E, "#FFC107"))
    for it in sorted(items):
        if it[0] >= 0:
            planet(*it)


def fx_lightning(c, E, t, ax, ay, t0):
    u = E.u
    _storm_cloud(c, E, t, ax, E.H * 0.07, 1.4, "#6B7686")
    ph = (t - t0) % 1.7
    if 0 <= ph < 0.22 and t >= t0:
        r = random.Random(int((t - t0) / 1.7) + E.seed)
        if ph < 0.06:
            c.drawPaint(P(E, "#FFFFFF", 0.35))
        x, y = ax + r.uniform(-80, 80) * u, E.H * 0.12
        pts = [(x, y)]
        while y < E.gy - 20 * u:
            y += r.uniform(60, 110) * u
            x += r.uniform(-70, 70) * u
            pts.append((x, y))
        p = skia.Path(); p.moveTo(*pts[0])
        for q in pts[1:]:
            p.lineTo(*q)
        a = 1 - ph / 0.22
        c.drawPath(p, skia.Paint(**AA, Color=E.P.col("#FFF59D", a), Style=skia.Paint.kStroke_Style, StrokeWidth=22 * u,
                                 MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 12 * u), StrokeJoin=skia.Paint.kRound_Join))
        c.drawPath(p, skia.Paint(**AA, Color=E.P.col("#FFFFFF", a), Style=skia.Paint.kStroke_Style, StrokeWidth=8 * u, StrokeJoin=skia.Paint.kRound_Join))
        return 0.6 if ph < 0.15 else 0.0
    return 0.0


def fx_volcano(c, E, t, ax, ay, t0):
    u = E.u
    v = skia.Path()
    v.moveTo(ax - 330 * u, ay); v.lineTo(ax - 80 * u, ay - 360 * u); v.lineTo(ax + 80 * u, ay - 360 * u); v.lineTo(ax + 330 * u, ay); v.close()
    c.drawPath(v, P(E, "#795548"))
    E.P.fill(c, v, "#795548", u=u)
    lava = skia.Path(); lava.moveTo(ax - 80 * u, ay - 360 * u); lava.lineTo(ax + 80 * u, ay - 360 * u); lava.lineTo(ax + 30 * u, ay - 250 * u)
    lava.lineTo(ax + 50 * u, ay - 140 * u); lava.lineTo(ax - 10 * u, ay - 230 * u); lava.lineTo(ax - 50 * u, ay - 300 * u); lava.close()
    c.drawPath(lava, P(E, "#FF5722"))
    q = t - t0
    shake = 0.0
    if q > 0:
        r = _rng(E, 14)
        for k in range(16):
            ph = (q * 0.9 + k / 16) % 1.2
            a = math.radians(-90 + r.uniform(-35, 35))
            v0 = r.uniform(700, 1100) * u
            x = ax + math.cos(a) * v0 * ph
            y = ay - 360 * u + math.sin(a) * v0 * ph + 1200 * u * ph * ph
            if y < ay:
                c.drawCircle(x, y, r.uniform(12, 24) * u, P(E, r.choice(["#FF5722", "#FFC107", "#FF7043"])))
        for k in range(6):
            ph = (q * 0.3 + k / 6) % 1
            c.drawCircle(ax + math.sin(ph * 5 + k) * 60 * u, ay - 380 * u - ph * 600 * u, (60 + ph * 140) * u, P(E, "#616161", 0.55 * (1 - ph)))
        shake = 0.35 if q < 0.6 else 0.12
    return shake


def fx_tornado(c, E, t, ax, ay, t0):
    u = E.u
    for k in range(14):
        f = k / 13
        y = ay - f * 620 * u
        w = (40 + 300 * f * f) * u
        x = ax + math.sin(t * 3 + f * 4) * 50 * u * f
        c.drawOval(skia.Rect.MakeLTRB(x - w, y - 18 * u, x + w, y + 18 * u),
                   skia.Paint(**AA, Color=E.P.col("#9EA7B3", 0.85), Style=skia.Paint.kStroke_Style, StrokeWidth=14 * u))
    r = _rng(E, 15)
    for k in range(10):
        a = t * 4 + k
        f = r.random()
        c.drawRect(skia.Rect.MakeXYWH(ax + math.cos(a) * (60 + 260 * f * f) * u, ay - f * 600 * u, 14 * u, 14 * u), P(E, "#6D4C41"))


def fx_smoke(c, E, t, ax, ay, t0):
    u = E.u
    for k in range(9):
        ph = (t * 0.35 + k / 9) % 1
        c.drawCircle(ax + math.sin(ph * 5 + k) * 50 * u, ay - ph * 650 * u, (40 + ph * 120) * u, P(E, "#BDBDBD", 0.55 * (1 - ph)))


def _gear(c, E, x, y, r, teeth, rot, col):
    p = skia.Path()
    n = teeth * 4
    for i in range(n):
        a = rot + i * math.tau / n
        rr = r if (i % 4) in (0, 1) else r * 0.82
        (p.moveTo if i == 0 else p.lineTo)(x + math.cos(a) * rr, y + math.sin(a) * rr)
    p.close()
    hole = skia.Path(); hole.addCircle(x, y, r * 0.3)
    p = skia.Op(p, hole, skia.PathOp.kDifference_PathOp) or p
    E.P.fill(c, p, col, u=E.u)


def fx_gears(c, E, t, ax, ay, t0):
    u = E.u
    _gear(c, E, ax, ay, 150 * u, 10, t * 0.8, "#90A4AE")
    _gear(c, E, ax + 228 * u, ay - 95 * u, 95 * u, 7, -t * 0.8 * 150 / 95 + 0.2, "#FFB300")
    _gear(c, E, ax - 140 * u, ay - 200 * u, 75 * u, 6, -t * 0.8 * 150 / 75, "#4FC3F7")


def fx_dna(c, E, t, ax, ay, t0):
    u = E.u
    Ht = 640 * u
    pts_a, pts_b = [], []
    for k in range(40):
        f = k / 39
        y = ay - Ht / 2 + f * Ht
        a = f * math.tau * 1.6 + t * 1.8
        pts_a.append((ax + math.sin(a) * 110 * u, y, math.cos(a)))
        pts_b.append((ax - math.sin(a) * 110 * u, y, -math.cos(a)))
    for k in range(0, 40, 3):
        (x1, y1, _), (x2, y2, _) = pts_a[k], pts_b[k]
        c.drawLine(x1, y1, x2, y2, skia.Paint(**AA, Color=E.P.col(["#FF7043", "#66BB6A", "#42A5F5", "#FFCA28"][k % 4]), StrokeWidth=10 * u, StrokeCap=skia.Paint.kRound_Cap))
    for pts, col in ((pts_a, "#3D5AFE"), (pts_b, "#FF3D7F")):
        for k in range(39):
            (x1, y1, z1), (x2, y2, _) = pts[k], pts[k + 1]
            c.drawLine(x1, y1, x2, y2, skia.Paint(**AA, Color=E.P.col(col, 0.55 + 0.45 * (z1 + 1) / 2), StrokeWidth=(14 + 6 * z1) * u, StrokeCap=skia.Paint.kRound_Cap))


def fx_atom(c, E, t, ax, ay, t0):
    u = E.u
    R = 230 * u
    for k in range(3):
        c.save(); c.translate(ax, ay); c.rotate(k * 60 + 15)
        c.drawOval(skia.Rect.MakeLTRB(-R, -R * 0.35, R, R * 0.35), skia.Paint(**AA, Color=E.P.col("#4FC3F7"), Style=skia.Paint.kStroke_Style, StrokeWidth=7 * u))
        a = t * (2.2 + k * 0.4) + k * 2
        c.drawCircle(math.cos(a) * R, math.sin(a) * R * 0.35, 22 * u, P(E, "#FFEB3B"))
        c.restore()
    for k, (dx, dy, col) in enumerate(((-18, -12, "#EF5350"), (16, -14, "#42A5F5"), (-10, 16, "#42A5F5"), (18, 12, "#EF5350"))):
        c.drawCircle(ax + dx * u * 1.6, ay + dy * u * 1.6 + math.sin(t * 6 + k) * 2 * u, 30 * u, P(E, col))


# ----------------------------------------------------------------------------- creatures
def _fish(c, x, y, s, flip, wag, paint):
    c.save(); c.translate(x, y); c.scale(flip, 1)
    p = skia.Path()
    p.addOval(skia.Rect.MakeLTRB(-s, -s * 0.45, s * 0.7, s * 0.45))
    tail = skia.Path(); tail.moveTo(-s * 0.85, 0); tail.lineTo(-s * 1.45, -s * 0.5 + wag * s * 0.25); tail.lineTo(-s * 1.45, s * 0.5 + wag * s * 0.25); tail.close()
    c.drawPath(p, paint); c.drawPath(tail, paint)
    c.drawCircle(s * 0.35, -s * 0.08, s * 0.1, skia.Paint(**AA, Color=skia.ColorWHITE))
    c.restore()


def fx_fish(c, E, t, ax, ay, t0):
    r = _rng(E, 20)
    for k in range(9):
        y, sp, ph, s = r.uniform(0.1, 0.6), r.uniform(0.04, 0.09), r.random(), r.uniform(40, 75)
        flip = 1 if k % 3 else -1
        x = ((ph + t * sp) % 1.3 - 0.15) * E.W
        x = x if flip > 0 else E.W - x
        _fish(c, x, y * E.H + math.sin(t * 2 + k) * 14 * E.u, s * E.u, flip, math.sin(t * 10 + k), P(E, r.choice(["#FF8A65", "#FFD54F", "#4DD0E1", "#BA68C8"])))


def fx_birds(c, E, t, ax, ay, t0):
    r = _rng(E, 21)
    base_x = ((t * 0.07) % 1.4 - 0.2) * E.W
    for k in range(7):
        x = base_x - (k % 4) * 70 * E.u - (k // 4) * 40 * E.u
        y = E.H * 0.16 + abs(k - 3) * 30 * E.u + math.sin(t * 2 + k) * 8 * E.u
        flap = math.sin(t * 9 + k * 0.8) * 18 * E.u
        s = 26 * E.u * r.uniform(0.85, 1.15)
        p = skia.Path(); p.moveTo(x - s, y - flap); p.quadTo(x - s * 0.4, y - flap * 0.3 - s * 0.2, x, y); p.quadTo(x + s * 0.4, y - flap * 0.3 - s * 0.2, x + s, y - flap)
        c.drawPath(p, skia.Paint(**AA, Color=E.P.col("#37474F"), Style=skia.Paint.kStroke_Style, StrokeWidth=6 * E.u, StrokeCap=skia.Paint.kRound_Cap))


def fx_meteor(c, E, t, ax, ay, t0):
    r = _rng(E, 22)
    for k in range(5):
        ph = (t * 0.45 + k / 5) % 1
        x0, y0 = r.uniform(0.2, 1.2) * E.W, -0.05 * E.H
        x, y = x0 - ph * E.W * 0.7, y0 + ph * E.H * 0.6
        L = 200 * E.u
        c.drawLine(x, y, x + L, y - L * 0.85, skia.Paint(**AA, Color=E.P.col("#FFCC80", 0.7), StrokeWidth=14 * E.u, StrokeCap=skia.Paint.kRound_Cap,
                                                       MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 6 * E.u)))
        c.drawCircle(x, y, 18 * E.u, P(E, "#8D6E63"))
        c.drawCircle(x, y, 26 * E.u, P(E, "#FF7043", 0.4))


def fx_dino(c, E, t, ax, ay, t0):
    u = E.u
    x = ((t * 0.05) % 1.5 - 0.25) * E.W
    y = E.gy - 30 * u
    s = 1.3 * u
    col = E.P.col("#5D7A3A")
    c.save(); c.translate(x, y + abs(math.sin(t * 3)) * -6 * u); c.scale(s, s)
    body = skia.Path()
    body.moveTo(-260, -120); body.quadTo(-120, -230, 60, -170)
    body.quadTo(130, -260, 160, -380); body.quadTo(175, -420, 215, -410); body.quadTo(235, -395, 200, -360)
    body.quadTo(170, -250, 150, -130); body.quadTo(100, -60, -60, -70); body.quadTo(-200, -60, -380, -40); body.quadTo(-300, -90, -260, -120)
    body.close()
    c.drawPath(body, skia.Paint(**AA, Color=col))
    for k, lx in enumerate((-150, -90, 40, 100)):
        sw = math.sin(t * 3 + (k % 2) * math.pi) * 22
        c.drawRoundRect(skia.Rect.MakeLTRB(lx + sw - 22, -110, lx + sw + 22, 0), 20, 20, skia.Paint(**AA, Color=col))
    c.drawCircle(205, -395, 6, skia.Paint(**AA, Color=skia.ColorWHITE))
    c.restore()


FUNCS = {name[3:]: fn for name, fn in globals().items() if name.startswith("fx_")}


def draw_fx(c, E, name, t, ax, ay, t0=0.3) -> float:
    fn = FUNCS.get(name)
    if not fn:
        return 0.0
    return fn(c, E, t, ax, ay, t0) or 0.0
