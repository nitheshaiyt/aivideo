"""Fix-6 render styles: Stickman, Paper-cut and Claymation looks on top of the skia engine.

A style is chosen with the theme (themes/stickman.json, themes/paper-cut.json, themes/clay.json carry
"render_style": "stickman" | "paper" | "clay"); everything else keeps the default rich 2D look.

  * stickman  - line-figure rig (rig.Character._stickman) on a clean minimal backdrop: paper-white, a single ground
                line and a faint horizon; props/labels stay readable.
  * paper     - layered cut-paper look: each world layer and the foreground get a soft drop shadow (as if cut from
                paper and stacked), a paper-grain texture, slightly muted colours, stop-motion timing (drawn on twos:
                15 unique drawings per second at 30 fps) with a tiny per-step jitter.
  * clay      - plasticine look: soft top-left lighting + rounded shading, a fingerprint-like smudge texture,
                stop-motion timing (12 drawings per second) with a subtle wobble.
The output stays 30 fps; only the animation is sampled at the lower step rate (classic stop-motion)."""
from __future__ import annotations

import math
import random

import numpy as np
import skia

AA = dict(AntiAlias=True)

STEP_FPS = {"paper": 15, "clay": 12}          # unique drawings per second (stop-motion)


def style_of(theme) -> str:
    d = getattr(theme, "d", theme) or {}
    return str(d.get("render_style") or "default").lower()


def stepped_time(T: float, style: str) -> float:
    step = STEP_FPS.get(style)
    if not step:
        return T
    return math.floor(T * step + 1e-6) / step


def jitter(T: float, style: str, u: float = 1.0) -> tuple[float, float, float]:
    """(dx, dy, rot_deg) tiny stop-motion wobble that changes once per step."""
    if style not in STEP_FPS:
        return 0.0, 0.0, 0.0
    k = int(math.floor(T * STEP_FPS[style] + 1e-6))
    rng = random.Random(k * 7919 + (1 if style == "paper" else 2))
    amp = 1.6 if style == "paper" else 2.4
    return rng.uniform(-amp, amp) * u, rng.uniform(-amp, amp) * u, rng.uniform(-0.12, 0.12) * (1 if style == "paper" else 1.6)


# ------------------------------------------------------------------ textures
def _noise_image(w: int, h: int, scale: int, seed: int, alpha: int, blur: float = 0.0) -> skia.Image:
    rng = np.random.default_rng(seed)
    n = rng.integers(0, 255, (max(1, h // scale), max(1, w // scale)), dtype=np.uint8)
    rgba = np.dstack([n, n, n, np.full_like(n, alpha)])
    img = skia.Image.fromarray(np.ascontiguousarray(rgba), colorType=skia.ColorType.kRGBA_8888_ColorType)
    surf = skia.Surface(w, h)
    c = surf.getCanvas()
    c.clear(skia.ColorTRANSPARENT)
    p = skia.Paint()
    if blur:
        p.setImageFilter(skia.ImageFilters.Blur(blur, blur))
    c.drawImageRect(img, skia.Rect.MakeWH(w, h), skia.SamplingOptions(skia.FilterMode.kLinear), p)
    return surf.makeImageSnapshot()


def paper_texture(w: int, h: int) -> skia.Image:
    """Paper grain: fine noise + a few fibres."""
    base = _noise_image(w, h, 2, 11, 255)
    surf = skia.Surface(w, h)
    c = surf.getCanvas()
    c.clear(skia.ColorTRANSPARENT)
    c.drawImage(base, 0, 0)
    rng = random.Random(3)
    p = skia.Paint(**AA, Color=skia.Color(90, 70, 50, 26), Style=skia.Paint.kStroke_Style, StrokeWidth=max(1.0, w / 900))
    for _ in range(int(w * h / 9000)):
        x, y = rng.random() * w, rng.random() * h
        a = rng.random() * math.pi
        L = rng.uniform(6, 26) * w / 1080
        c.drawLine(x, y, x + math.cos(a) * L, y + math.sin(a) * L, p)
    return surf.makeImageSnapshot()


def clay_texture(w: int, h: int) -> skia.Image:
    """Fingerprint-ish plasticine texture: soft blotchy noise (low frequency) + fine grain."""
    blotch = _noise_image(w, h, 14, 5, 255, blur=w / 260)
    fine = _noise_image(w, h, 3, 9, 255)
    surf = skia.Surface(w, h)
    c = surf.getCanvas()
    c.clear(skia.ColorTRANSPARENT)
    c.drawImage(blotch, 0, 0)
    p = skia.Paint()
    p.setAlphaf(0.35)
    c.drawImage(fine, 0, 0, skia.SamplingOptions(), p)
    return surf.makeImageSnapshot()


class StyleFX:
    """Per-frame style post-processing and helpers (one per render worker)."""

    def __init__(self, theme, W: int, H: int):
        self.style = style_of(theme)
        self.W, self.H = W, H
        self.u = min(W, H) / 1080
        self.tex = None
        if self.style == "paper":
            self.tex = paper_texture(W, H)
        elif self.style == "clay":
            self.tex = clay_texture(W, H)
        self.light = None
        if self.style == "clay":
            lp = skia.Paint(Shader=skia.GradientShader.MakeLinear(
                [skia.Point(0, 0), skia.Point(W * 0.9, H)],
                [skia.Color(255, 250, 240, 70), skia.Color(255, 255, 255, 0), skia.Color(40, 25, 20, 60)],
                [0.0, 0.5, 1.0]))
            ls = skia.Surface(W, H)                  # bake once: drawing a gradient shader every frame costs ~28 ms
            ls.getCanvas().drawRect(skia.Rect.MakeWH(W, H), lp)
            self.light = ls.makeImageSnapshot()

    @property
    def on(self) -> bool:
        return self.style in ("stickman", "paper", "clay")

    def shadow_filter(self):
        if self.style == "paper":
            return skia.ImageFilters.DropShadow(7 * self.u, 9 * self.u, 3.0 * self.u, 3.0 * self.u,
                                                skia.Color(50, 38, 28, 95))
        if self.style == "clay":
            return skia.ImageFilters.DropShadow(5 * self.u, 8 * self.u, 9.0 * self.u, 9.0 * self.u,
                                                skia.Color(40, 28, 22, 80))
        return None

    def finish(self, c: skia.Canvas) -> None:
        """Texture / lighting overlays on the finished frame (before captions burned by ffmpeg)."""
        if self.style == "paper" and self.tex is not None:
            p = skia.Paint(BlendMode=skia.BlendMode.kMultiply)
            p.setAlphaf(0.30)
            c.drawImage(self.tex, 0, 0, skia.SamplingOptions(), p)
        elif self.style == "clay" and self.tex is not None:
            p = skia.Paint(BlendMode=skia.BlendMode.kOverlay)
            p.setAlphaf(0.5)
            c.drawImage(self.tex, 0, 0, skia.SamplingOptions(), p)
            if self.light is not None:
                c.drawImage(self.light, 0, 0)


def draw_stickman_backdrop(c: skia.Canvas, W: int, H: int, ground: float, env: str = "") -> None:
    """Clean minimal backdrop for the stickman style: paper white with a single hand-drawn ground line."""
    c.drawRect(skia.Rect.MakeWH(W, H), skia.Paint(Color=skia.Color(0xFB, 0xFB, 0xF7)))
    u = min(W, H) / 1080
    ink = skia.Paint(**AA, Color=skia.Color(0x1A, 0x1A, 0x1A), Style=skia.Paint.kStroke_Style, StrokeWidth=5 * u,
                     StrokeCap=skia.Paint.kRound_Cap)
    p = skia.Path()
    p.moveTo(-10, ground)
    n = 24
    for i in range(1, n + 1):
        x = -10 + (W + 20) * i / n
        p.lineTo(x, ground + math.sin(i * 1.7) * 2.2 * u)
    c.drawPath(p, ink)
