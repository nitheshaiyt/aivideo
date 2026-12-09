"""Drawing primitives in theme style: text, cards, glow strokes, arrows, mascot, backgrounds, overlays."""
from __future__ import annotations

import math
import random
from contextlib import contextmanager

import numpy as np
import skia

from .easing import clamp, ease, easeOutBack, lerp

AA = dict(AntiAlias=True)


# ----------------------------------------------------------------------------- transforms
@contextmanager
def xform(canvas, x=0.0, y=0.0, scale=1.0, rot=0.0, alpha=1.0, bounds: skia.Rect | None = None, sx=None, sy=None):
    canvas.save()
    canvas.translate(x, y)
    if rot:
        canvas.rotate(rot)
    if scale != 1.0 or sx is not None:
        canvas.scale(sx if sx is not None else scale, sy if sy is not None else scale)
    layered = alpha < 0.995
    if layered:
        canvas.saveLayerAlpha(bounds, int(clamp(alpha) * 255))
    try:
        yield
    finally:
        if layered:
            canvas.restore()
        canvas.restore()


def entrance(theme, t: float, start: float, style: str | None = None, dur: float | None = None) -> dict:
    """Return transform params for an element that appears at `start` (scene-local seconds)."""
    style = style or theme.motion.get("entrance", "pop")
    dur = dur or theme.motion.get("entrance_duration", 0.45)
    p = clamp((t - start) / dur)
    if p <= 0:
        return {"alpha": 0.0, "scale": 0.0, "dx": 0.0, "dy": 0.0, "rot": 0.0, "p": 0.0}
    if style == "pop":
        return {"alpha": clamp(p * 3), "scale": max(0.0, easeOutBack(p, 2.2)), "dx": 0, "dy": 0,
                "rot": (1 - p) * -12, "p": p}
    if style == "slide_up":
        e = ease("easeOutCubic", p)
        return {"alpha": clamp(p * 2), "scale": 0.92 + 0.08 * e, "dx": 0, "dy": (1 - e) * 140, "rot": (1 - e) * 4, "p": p}
    if style == "flicker_zoom":
        e = ease("easeOutExpo", p)
        flick = 1.0 if p > 0.55 else (1.0 if math.sin(p * 70) > -0.2 else 0.25)
        return {"alpha": clamp(p * 4) * flick, "scale": 0.55 + 0.45 * e, "dx": 0, "dy": 0, "rot": 0, "p": p}
    e = ease("easeOutCubic", p)  # fade_zoom
    return {"alpha": p, "scale": 0.8 + 0.2 * e, "dx": 0, "dy": 0, "rot": 0, "p": p}


def idle(theme, t: float, phase: float = 0.0, u: float = 1.0) -> dict:
    kind = theme.motion.get("idle", "float")
    a = theme.motion.get("idle_amplitude", 1.0)
    if kind == "hover":
        return {"dy": math.sin(t * 2.4 + phase) * 7 * u * a, "rot": math.sin(t * 1.7 + phase) * 1.2 * a, "s": 1 + 0.015 * math.sin(t * 3 + phase)}
    if kind == "sway":
        return {"dy": math.sin(t * 1.4 + phase) * 4 * u * a, "rot": math.sin(t * 1.1 + phase) * 3 * a, "s": 1.0}
    return {"dy": math.sin(t * 2.1 + phase) * 10 * u * a, "rot": math.sin(t * 1.5 + phase) * 2.5 * a,
            "s": 1 + 0.02 * math.sin(t * 2.6 + phase)}


# ----------------------------------------------------------------------------- text
def baseline_for_center(font: skia.Font, cy: float) -> float:
    m = font.getMetrics()
    return cy - (m.fAscent + m.fDescent) / 2


def measure(font, s: str) -> float:
    """Text width; Malayalam (complex script) is measured shaped, as gfx.text draws it."""
    if needs_shaping(s):
        return shaped_width(s, font.getSize() * 0.82)
    return font.measureText(s)


def fit_size(theme, kind: str, s: str, max_w: float, size: float, min_size: float = 18) -> float:
    f = theme.font(kind, size)
    w = measure(f, s)
    if w <= max_w:
        return size
    return max(min_size, size * max_w / max(1, w))


def wrap(font, s: str, max_w: float, max_lines: int = 4) -> list[str]:
    words, lines, cur = s.split(), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if cur and measure(font, trial) > max_w:
            lines.append(cur)
            cur = w
        else:
            cur = trial
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(".,;:") + "\u2026"
    return lines


def fit_lines(make_font, s: str, max_w: float, max_lines: int, size: float, min_size: float, step: float = 0.9):
    """Shrink the font until s fits in max_lines lines of max_w (the ellipsis is only a last resort at min_size).
    Returns (font, lines, size)."""
    f = make_font(size)
    lines = wrap(f, s, max_w, 99)
    while (len(lines) > max_lines or any(measure(f, ln) > max_w for ln in lines)) and size * step >= min_size:
        size *= step
        f = make_font(size)
        lines = wrap(f, s, max_w, 99)
    return f, wrap(f, s, max_w, max_lines), size


# ----------------------------------------------------------------------------- fix-8: complex-script text
# skia's drawString does no shaping, so Malayalam conjuncts (ക്ഷ, ശ്രീ, ...) would break. Such text goes through
# SkParagraph (HarfBuzz shaping + ICU) with the bundled Noto Sans Malayalam font.
ML_FAMILY = "Noto Sans Malayalam"
LATIN_FALLBACK = ("Poppins", "Anton")
import re as _re
_SHAPE_RE = _re.compile("[\u0D00-\u0D7F\u0900-\u0DFF]")
_FC = {}


def needs_shaping(s: str) -> bool:
    return bool(_SHAPE_RE.search(s or ""))


def _collection():
    if "fc" not in _FC:
        from ..config import FONTS_DIR
        tl = skia.textlayout
        prov = tl.TypefaceFontProvider()
        for f in sorted(FONTS_DIR.glob("*.ttf")):
            tf = skia.Typeface.MakeFromFile(str(f))
            if tf is not None:
                prov.registerTypeface(tf)
        fc = tl.FontCollection()
        fc.setDefaultFontManager(prov)
        _FC["fc"], _FC["u"] = fc, skia.Unicodes.ICU.Make()
    return _FC["fc"], _FC["u"]


def paragraph(s: str, size: float, paint: skia.Paint, family: str = "Noto Sans Malayalam", bold: bool = True,
              width: float = 100000.0, align: str = "left", fallback_family: str | None = None):
    tl = skia.textlayout
    fc, uni = _collection()
    ts = tl.TextStyle()
    ts.setFontSize(size)
    fams = [family] + ([fallback_family] if fallback_family else [])
    if family == ML_FAMILY:                          # fix-8b: Noto Sans Malayalam has NO Latin letters (tofu boxes) -
        fams += [f for f in LATIN_FALLBACK if f not in fams]   # Latin names / licences fall back to Poppins / Anton
    ts.setFontFamilies(fams)
    ts.setFontStyle(skia.FontStyle.Bold() if bold else skia.FontStyle.Normal())
    ts.setForegroundPaint(paint)
    ps = tl.ParagraphStyle()
    ps.setTextStyle(ts)
    ps.setTextAlign({"center": tl.TextAlign.kCenter, "right": tl.TextAlign.kRight}.get(align, tl.TextAlign.kLeft))
    b = tl.ParagraphBuilder(ps, fc, uni)
    b.pushStyle(ts)
    b.addText(s)
    p = b.Build()
    p.layout(width)
    return p


def shaped_width(s: str, size: float, family: str = "Noto Sans Malayalam") -> float:
    return paragraph(s, size, skia.Paint(), family).LongestLine


def _shaped_text(canvas, theme, s, x, y, font, fill, align, stroke, stroke_w, glow, glow_color, shadow):
    size = font.getSize() * 0.82                      # Malayalam glyphs are taller than Latin display fonts
    col = lambda c: c if isinstance(c, int) else theme.color(c)
    probe = paragraph(s, size, skia.Paint())
    w, h = probe.LongestLine, probe.Height
    bx = x - w / 2 if align == "center" else (x - w if align == "right" else x)
    by = y - h / 2
    layers = []
    if shadow:
        layers.append((skia.Paint(**AA, Color=theme.color(theme.stroke.get("shadow_color", "#00000040"))), shadow))
    if glow:
        layers.append((skia.Paint(**AA, Color=col(glow_color or "primary"),
                                  MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, glow)), 0))
    if stroke is not None and stroke_w > 0:
        layers.append((skia.Paint(**AA, Color=col(stroke), Style=skia.Paint.kStroke_Style, StrokeWidth=stroke_w,
                                  StrokeJoin=skia.Paint.kRound_Join), 0))
    layers.append((skia.Paint(**AA, Color=col(fill if fill is not None else "text")), 0))
    for paint, dy in layers:
        paragraph(s, size, paint).paint(canvas, bx, by + dy)
    return w


def text(canvas, theme, s: str, x: float, y: float, font: skia.Font, fill=None, align: str = "center",
         stroke=None, stroke_w: float = 0.0, glow: float = 0.0, glow_color=None, shadow: float = 0.0):
    """Draw text vertically centred on y. fill/stroke are theme colour refs or skia colours."""
    if not s:
        return
    if needs_shaping(s):
        return _shaped_text(canvas, theme, s, x, y, font, fill, align, stroke, stroke_w, glow, glow_color, shadow)
    w = measure(font, s)
    bx = x - w / 2 if align == "center" else (x - w if align == "right" else x)
    by = baseline_for_center(font, y)
    col = lambda c: c if isinstance(c, int) else theme.color(c)
    if shadow:
        sp = skia.Paint(**AA, Color=theme.color(theme.stroke.get("shadow_color", "#00000040")))
        canvas.drawString(s, bx, by + shadow, font, sp)
    if glow:
        gp = skia.Paint(**AA, Color=col(glow_color or "primary"),
                        MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, glow))
        canvas.drawString(s, bx, by, font, gp)
    if stroke is not None and stroke_w > 0:
        sp = skia.Paint(**AA, Color=col(stroke), Style=skia.Paint.kStroke_Style, StrokeWidth=stroke_w,
                        StrokeJoin=skia.Paint.kRound_Join)
        canvas.drawString(s, bx, by, font, sp)
    canvas.drawString(s, bx, by, font, skia.Paint(**AA, Color=col(fill if fill is not None else "text")))
    return w


def display_text(canvas, theme, s, x, y, font, fill=None, align="center", scale_stroke=1.0):
    """Big headline text using the theme's text_style (fill + outline + optional glow)."""
    ts = theme.d.get("text_style", {})
    return text(canvas, theme, s, x, y, font, fill=fill or ts.get("fill", "#FFFFFF"), align=align,
                stroke=ts.get("stroke", "ink"), stroke_w=font.getSize() * ts.get("stroke_width", 0.1) * scale_stroke,
                glow=ts.get("glow", 0), glow_color=ts.get("glow_color", "primary"),
                shadow=theme.stroke.get("shadow_offset", 0) * font.getSize() / 120)


# ----------------------------------------------------------------------------- shapes
def card(canvas, theme, rect: skia.Rect, fill="card", radius=None, stroke=True, stroke_col=None, u=1.0):
    r = (radius if radius is not None else theme.stroke.get("corner_radius", 30)) * u
    so = theme.stroke.get("shadow_offset", 0) * u
    col = lambda c: c if isinstance(c, int) else theme.color(c)
    if so:
        canvas.drawRoundRect(rect.makeOffset(0, so), r, r, skia.Paint(**AA, Color=theme.color(theme.stroke.get("shadow_color", "#00000030"))))
    glow = theme.stroke.get("glow", 0)
    if glow:
        canvas.drawRoundRect(rect, r, r, skia.Paint(**AA, Color=col(stroke_col or theme.stroke.get("color", "primary")),
                                                    Style=skia.Paint.kStroke_Style, StrokeWidth=theme.stroke["width"] * u * 2,
                                                    MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, glow * u)))
    canvas.drawRoundRect(rect, r, r, skia.Paint(**AA, Color=col(fill)))
    if stroke and theme.stroke.get("width", 0) > 0:
        canvas.drawRoundRect(rect, r, r, skia.Paint(**AA, Color=col(stroke_col or theme.stroke.get("color", "ink")),
                                                    Style=skia.Paint.kStroke_Style, StrokeWidth=theme.stroke["width"] * u))


def stroke_paint(theme, color=None, width=None, u=1.0, cap_round=True) -> skia.Paint:
    p = skia.Paint(**AA, Style=skia.Paint.kStroke_Style,
                   Color=color if isinstance(color, int) else theme.color(color or theme.stroke.get("color", "ink")),
                   StrokeWidth=(width or theme.stroke.get("width", 6)) * u)
    if cap_round:
        p.setStrokeCap(skia.Paint.kRound_Cap)
        p.setStrokeJoin(skia.Paint.kRound_Join)
    return p


def glow_path(canvas, theme, path: skia.Path, paint: skia.Paint, u=1.0):
    g = theme.stroke.get("glow", 0)
    if g:
        gp = skia.Paint(paint)
        gp.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, g * u))
        gp.setStrokeWidth(paint.getStrokeWidth() * 1.8)
        canvas.drawPath(path, gp)
    canvas.drawPath(path, paint)


def partial_path(points: list[tuple[float, float]], p: float) -> skia.Path:
    path = skia.Path()
    if len(points) < 2 or p <= 0:
        return path
    seg = [math.dist(points[i], points[i + 1]) for i in range(len(points) - 1)]
    total = sum(seg) * clamp(p)
    path.moveTo(*points[0])
    acc = 0.0
    for i, L in enumerate(seg):
        if acc + L >= total:
            f = (total - acc) / L if L else 0
            path.lineTo(lerp(points[i][0], points[i + 1][0], f), lerp(points[i][1], points[i + 1][1], f))
            break
        path.lineTo(*points[i + 1])
        acc += L
    return path


def arrow(canvas, theme, x1, y1, x2, y2, p, color=None, width=None, u=1.0):
    if p <= 0:
        return
    x2p, y2p = lerp(x1, x2, p), lerp(y1, y2, p)
    sp = stroke_paint(theme, color, width, u)
    path = skia.Path()
    path.moveTo(x1, y1)
    path.lineTo(x2p, y2p)
    glow_path(canvas, theme, path, sp, u)
    ang = math.atan2(y2 - y1, x2 - x1)
    L = 26 * u
    head = skia.Path()
    head.moveTo(x2p - L * math.cos(ang - 0.5), y2p - L * math.sin(ang - 0.5))
    head.lineTo(x2p, y2p)
    head.lineTo(x2p - L * math.cos(ang + 0.5), y2p - L * math.sin(ang + 0.5))
    glow_path(canvas, theme, head, sp, u)


def burst(canvas, theme, cx, cy, r, t, color="accent", rays=14, alpha=0.35):
    p = skia.Paint(**AA, Color=theme.color(color, alpha))
    rot = t * 18
    path = skia.Path()
    for i in range(rays):
        a0 = math.radians(rot + i * 360 / rays)
        a1 = a0 + math.radians(360 / rays / 2)
        path.moveTo(cx, cy)
        path.lineTo(cx + r * math.cos(a0), cy + r * math.sin(a0))
        path.lineTo(cx + r * math.cos(a1), cy + r * math.sin(a1))
        path.close()
    canvas.drawPath(path, p)


def ring(canvas, theme, cx, cy, r, p, color="primary", width=18, u=1.0, track="track"):
    tp = stroke_paint(theme, track, width, u)
    canvas.drawCircle(cx, cy, r, tp)
    if p > 0:
        sp = stroke_paint(theme, color, width, u)
        path = skia.Path()
        path.addArc(skia.Rect.MakeLTRB(cx - r, cy - r, cx + r, cy + r), -90, 360 * clamp(p))
        glow_path(canvas, theme, path, sp, u)


# ----------------------------------------------------------------------------- mascot
def mascot(canvas, theme, cx, cy, size, t, emotion="happy", talking=False, look=0.0):
    """Procedural cartoon blob character with blinking eyes, waving arms and a talking mouth."""
    ch = theme.d.get("character", {})
    body = theme.color(ch.get("body", "primary"))
    belly = theme.color(ch.get("belly", "#FFFFFF"))
    ink = theme.color(ch.get("outline", "ink"))
    cheeks = theme.color(ch.get("cheeks", "#FF8FAB"), 0.7)
    s = size
    bounce = abs(math.sin(t * 3.2)) * 0.05 * s
    squash = 1 + 0.035 * math.sin(t * 6.4)
    sw = max(3.0, s * 0.028)
    canvas.save()
    canvas.translate(cx, cy - bounce)
    canvas.scale(1 / squash, squash)
    # arms
    wave = math.sin(t * (7 if emotion in ("surprised", "excited", "scared") else 4)) * 25
    for side in (-1, 1):
        a = math.radians(-35 + wave * side) if side == 1 else math.radians(-145 - wave)
        x0, y0 = side * s * 0.36, s * 0.05
        x1, y1 = x0 + math.cos(a) * s * 0.32, y0 + math.sin(a) * s * 0.32
        path = skia.Path()
        path.moveTo(x0, y0)
        path.quadTo((x0 + x1) / 2 + side * s * 0.05, (y0 + y1) / 2 + s * 0.06, x1, y1)
        canvas.drawPath(path, skia.Paint(**AA, Color=ink, Style=skia.Paint.kStroke_Style, StrokeWidth=sw * 2.6,
                                         StrokeCap=skia.Paint.kRound_Cap))
        canvas.drawPath(path, skia.Paint(**AA, Color=body, Style=skia.Paint.kStroke_Style, StrokeWidth=sw * 1.4,
                                         StrokeCap=skia.Paint.kRound_Cap))
        canvas.drawCircle(x1, y1, s * 0.055, skia.Paint(**AA, Color=body))
        canvas.drawCircle(x1, y1, s * 0.055, skia.Paint(**AA, Color=ink, Style=skia.Paint.kStroke_Style, StrokeWidth=sw))
    # body
    rect = skia.Rect.MakeLTRB(-s * 0.4, -s * 0.45, s * 0.4, s * 0.45)
    canvas.drawRoundRect(rect, s * 0.38, s * 0.42, skia.Paint(**AA, Color=body))
    canvas.drawOval(skia.Rect.MakeLTRB(-s * 0.26, -s * 0.02, s * 0.26, s * 0.4), skia.Paint(**AA, Color=belly))
    canvas.drawRoundRect(rect, s * 0.38, s * 0.42, skia.Paint(**AA, Color=ink, Style=skia.Paint.kStroke_Style, StrokeWidth=sw))
    # feet
    for side in (-1, 1):
        canvas.drawOval(skia.Rect.MakeXYWH(side * s * 0.2 - s * 0.11, s * 0.4, s * 0.22, s * 0.11), skia.Paint(**AA, Color=ink))
    # eyes
    blink = (t % 3.1) < 0.12
    eye_r = s * (0.095 if emotion == "surprised" else 0.08)
    lx = math.sin(t * 0.9) * 0.4 + look
    for side in (-1, 1):
        ex, ey = side * s * 0.15, -s * 0.18
        if blink:
            canvas.drawLine(ex - eye_r, ey, ex + eye_r, ey, skia.Paint(**AA, Color=ink, StrokeWidth=sw, StrokeCap=skia.Paint.kRound_Cap))
        else:
            canvas.drawCircle(ex, ey, eye_r, skia.Paint(**AA, Color=skia.ColorWHITE))
            canvas.drawCircle(ex, ey, eye_r, skia.Paint(**AA, Color=ink, Style=skia.Paint.kStroke_Style, StrokeWidth=sw * 0.7))
            canvas.drawCircle(ex + lx * eye_r * 0.4, ey + eye_r * 0.1, eye_r * 0.5, skia.Paint(**AA, Color=ink))
            canvas.drawCircle(ex + lx * eye_r * 0.4 - eye_r * 0.18, ey - eye_r * 0.12, eye_r * 0.15, skia.Paint(**AA, Color=skia.ColorWHITE))
        # brows
        tilt = {"thinking": 0.25 * side, "scared": -0.3 * side, "surprised": 0.0}.get(emotion, -0.1 * side)
        by = ey - eye_r * (1.9 if emotion == "surprised" else 1.5)
        canvas.drawLine(ex - eye_r * 0.8, by + tilt * eye_r * side, ex + eye_r * 0.8, by - tilt * eye_r * side,
                        skia.Paint(**AA, Color=ink, StrokeWidth=sw * 1.1, StrokeCap=skia.Paint.kRound_Cap))
        canvas.drawCircle(side * s * 0.25, -s * 0.05, s * 0.045, skia.Paint(**AA, Color=cheeks))
    # mouth
    my = -s * 0.03
    open_amt = (0.5 + 0.5 * abs(math.sin(t * 16))) if talking else 0.0
    if emotion in ("surprised", "scared") or open_amt > 0.05:
        h = s * (0.07 + 0.06 * open_amt) if talking else s * 0.1
        canvas.drawOval(skia.Rect.MakeXYWH(-s * 0.06, my - h / 2, s * 0.12, h), skia.Paint(**AA, Color=ink))
    else:
        path = skia.Path()
        path.moveTo(-s * 0.08, my - s * 0.01)
        curve = -s * 0.03 if emotion == "thinking" else s * 0.07
        path.quadTo(0, my + curve, s * 0.08, my - s * 0.01)
        canvas.drawPath(path, skia.Paint(**AA, Color=ink, Style=skia.Paint.kStroke_Style, StrokeWidth=sw, StrokeCap=skia.Paint.kRound_Cap))
    canvas.restore()


# ----------------------------------------------------------------------------- backgrounds
class Background:
    def __init__(self, theme, W, H, seed=7):
        self.t, self.W, self.H = theme, W, H
        self.cfg = theme.d.get("background", {})
        self.style = self.cfg.get("style", "blobs")
        rng = random.Random(seed)
        n = int(self.cfg.get("count", 10))
        cols = theme.pal.get("bg_shapes") or ["#FFFFFF"]
        self.items = [dict(x=rng.random(), y=rng.random(), r=rng.uniform(0.04, 0.16), z=rng.uniform(0.3, 1.0),
                           ph=rng.uniform(0, 6.28), sp=rng.uniform(0.5, 1.5), col=theme.color(rng.choice(cols)),
                           kind=rng.choice(["circle", "ring", "plus", "squiggle"])) for _ in range(n)]
        self.grad = skia.Paint(Shader=skia.GradientShader.MakeLinear(
            [skia.Point(0, 0), skia.Point(W * 0.3, H)], [theme.color("bg_top"), theme.color("bg_bottom")]))
        if self.style == "stars":
            self.stars = np.array([[rng.random(), rng.random(), rng.uniform(0.2, 1.0), rng.uniform(0, 6.28)] for _ in range(n)])
        if self.style == "paper":
            self.specks = [(rng.random() * W, rng.random() * H, rng.uniform(0.5, 2.5)) for _ in range(900)]
            self.paper = self._paper_texture(rng)

    def _paper_texture(self, rng):
        surf = skia.Surface(self.W, self.H)
        c = surf.getCanvas()
        c.clear(skia.ColorTRANSPARENT)
        ink = self.t.color("ink", 0.05)
        for x, y, r in self.specks:
            c.drawCircle(x, y, r, skia.Paint(**AA, Color=ink))
        p = skia.Paint(**AA, Color=self.t.color("ink", 0.035), Style=skia.Paint.kStroke_Style, StrokeWidth=2)
        for i in range(0, self.H, 64):
            c.drawLine(0, i + 30, self.W, i + 30, p)
        return surf.makeImageSnapshot()

    def draw(self, canvas, T):
        W, H = self.W, self.H
        u = min(W, H) / 1080
        canvas.drawPaint(self.grad)
        sp = self.cfg.get("speed", 0.3)
        op = self.cfg.get("opacity", 0.3)
        if self.style == "stars":
            neb = skia.Paint(**AA)
            for i, (cx, cy, col) in enumerate([(0.2, 0.25, "secondary"), (0.8, 0.6, "primary"), (0.4, 0.9, "#7B2FF7")]):
                r = max(W, H) * (0.45 + 0.05 * math.sin(T * 0.3 + i))
                neb.setShader(skia.GradientShader.MakeRadial(skia.Point(W * (cx + 0.03 * math.sin(T * 0.1 + i)), H * cy), r,
                                                             [self.t.color(col, 0.28), self.t.color(col, 0.0)]))
                canvas.drawPaint(neb)
            gp = skia.Paint(**AA, Color=self.t.color("primary", 0.10), StrokeWidth=1.5 * u)
            # perspective grid floor (synthwave)
            if self.cfg.get("pattern") == "grid":
                hor = H * 0.86
                for k in range(-12, 13):
                    canvas.drawLine(W / 2 + k * W * 0.04, hor, W / 2 + k * W * 0.4, H, gp)
                off = (T * 0.6) % 1
                for k in range(8):
                    f = ((k + off) / 8) ** 2
                    canvas.drawLine(0, hor + f * (H - hor), W, hor + f * (H - hor), gp)
            p = skia.Paint(**AA)
            for x, y, z, ph in self.stars:
                yy = (y + T * 0.012 * sp * z) % 1.0
                tw = 0.55 + 0.45 * math.sin(T * 3 * z + ph)
                p.setColor(skia.Color(255, 255, 255, int(255 * tw * z * op * 1.6 if op < 0.6 else 255 * tw * z)))
                canvas.drawCircle(x * W, yy * H, (1.0 + 2.6 * z) * u, p)
            return
        if self.style == "paper":
            canvas.drawImage(self.paper, 0, 0)
            p = skia.Paint(**AA, Style=skia.Paint.kStroke_Style, StrokeWidth=3 * u)
            for it in self.items[:8]:
                p.setColor(self.t.color("ink", 0.06))
                x = it["x"] * W + math.sin(T * 0.2 * it["sp"] + it["ph"]) * 30 * u
                y = it["y"] * H + math.cos(T * 0.15 * it["sp"] + it["ph"]) * 30 * u
                canvas.drawCircle(x, y, it["r"] * W, p)
            return
        # blobs (flat-cartoon)
        if self.cfg.get("pattern") == "dots":
            dp = skia.Paint(**AA, Color=skia.Color(255, 255, 255, 46))
            step = 72 * u
            off = (T * 14 * u) % step
            y = -step
            row = 0
            while y < H + step:
                x = -step + (step / 2 if row % 2 else 0) + off
                while x < W + step:
                    canvas.drawCircle(x, y + off, 4 * u, dp)
                    x += step
                y += step
                row += 1
        p = skia.Paint(**AA)
        for it in self.items:
            x = (it["x"] + 0.04 * math.sin(T * 0.25 * it["sp"] * sp * 3 + it["ph"])) * W
            y = ((it["y"] - T * 0.01 * sp * it["z"]) % 1.2 - 0.1) * H
            r = it["r"] * W * (1 + 0.08 * math.sin(T * it["sp"] + it["ph"]))
            p.setColor(it["col"])
            p.setAlphaf(op * it["z"])
            if it["kind"] == "circle":
                p.setStyle(skia.Paint.kFill_Style)
                canvas.drawCircle(x, y, r, p)
            elif it["kind"] == "ring":
                p.setStyle(skia.Paint.kStroke_Style)
                p.setStrokeWidth(r * 0.22)
                canvas.drawCircle(x, y, r * 0.8, p)
            elif it["kind"] == "plus":
                p.setStyle(skia.Paint.kStroke_Style)
                p.setStrokeWidth(r * 0.25)
                p.setStrokeCap(skia.Paint.kRound_Cap)
                a = T * 30 * it["sp"]
                canvas.save(); canvas.translate(x, y); canvas.rotate(a)
                canvas.drawLine(-r * 0.5, 0, r * 0.5, 0, p); canvas.drawLine(0, -r * 0.5, 0, r * 0.5, p)
                canvas.restore()
            else:
                p.setStyle(skia.Paint.kStroke_Style)
                p.setStrokeWidth(r * 0.18)
                p.setStrokeCap(skia.Paint.kRound_Cap)
                path = skia.Path()
                path.moveTo(x - r, y)
                for k in range(1, 9):
                    path.lineTo(x - r + k * r / 4, y + math.sin(k * 1.6 + T * 2 * it["sp"]) * r * 0.25)
                canvas.drawPath(path, p)
            p.setAlphaf(1)
        p.setStyle(skia.Paint.kFill_Style)


# ----------------------------------------------------------------------------- overlays
class Overlay:
    def __init__(self, theme, W, H, seed=3):
        self.cfg = theme.d.get("overlay", {})
        self.W, self.H = W, H
        rng = np.random.default_rng(seed)
        self.vig = None
        v = self.cfg.get("vignette", 0)
        if v:
            self.vig = skia.Paint(Shader=skia.GradientShader.MakeRadial(
                skia.Point(W / 2, H / 2), max(W, H) * 0.75,
                [skia.Color(0, 0, 0, 0), skia.Color(0, 0, 0, 0), skia.Color(0, 0, 0, int(255 * v))], [0.0, 0.55, 1.0]))
        self.grain = []
        if self.cfg.get("grain", 0):
            gw, gh = W // 5, H // 5   # soft film grain (full-res noise would explode the bitrate)
            for _ in range(4):
                n = rng.integers(0, 255, (gh, gw), dtype=np.uint8)
                rgba = np.dstack([n, n, n, np.full_like(n, 255)])
                self.grain.append(skia.Image.fromarray(rgba, colorType=skia.ColorType.kRGBA_8888_ColorType))
        self.scan = None
        if self.cfg.get("scanlines", 0):
            surf = skia.Surface(W, H)
            c = surf.getCanvas()
            c.clear(skia.ColorTRANSPARENT)
            p = skia.Paint(Color=skia.Color(0, 0, 0, int(255 * self.cfg["scanlines"] * 3)))
            for y in range(0, H, 6):
                c.drawRect(skia.Rect.MakeXYWH(0, y, W, 2), p)
            self.scan = surf.makeImageSnapshot()
        s = self.cfg.get("sepia", 0)
        self.sepia_paint = None
        if s:
            ident = np.eye(4, 5).flatten()
            sep = np.array([0.393, 0.769, 0.189, 0, 0, 0.349, 0.686, 0.168, 0, 0, 0.272, 0.534, 0.131, 0, 0, 0, 0, 0, 1, 0])
            m = (ident * (1 - s) + sep * s).tolist()
            self.sepia_paint = skia.Paint(ColorFilter=skia.ColorFilters.Matrix(m))

    def begin(self, canvas):
        if self.sepia_paint:
            canvas.saveLayer(None, self.sepia_paint)

    def end(self, canvas, T, fi):
        if self.sepia_paint:
            canvas.restore()
        if self.scan:
            canvas.drawImage(self.scan, 0, 0)
        if self.grain:
            p = skia.Paint(BlendMode=skia.BlendMode.kOverlay)
            p.setAlphaf(self.cfg["grain"] * 2.2)
            canvas.drawImageRect(self.grain[(fi // 3) % len(self.grain)], skia.Rect.MakeWH(self.W, self.H),
                                 skia.SamplingOptions(skia.FilterMode.kLinear), p)  # grain changes at 10 fps
        if self.cfg.get("flicker"):
            a = self.cfg["flicker"] * (0.5 + 0.5 * math.sin(fi * 2.7) * math.sin(fi * 1.3))
            canvas.drawPaint(skia.Paint(Color=skia.Color(0, 0, 0, int(255 * max(0, a)))))
        if self.vig:
            canvas.drawPaint(self.vig)
