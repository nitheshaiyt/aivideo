"""fix-9: the sheet's reference-image portrait as an animated on-screen host.
 - intro: a framed portrait card on the title scene (gentle breathing + slow Ken Burns inside the frame)
 - narration: a small circular corner avatar with a soft ring that pulses while the narrator speaks
Fail-safe: when the files are missing nothing is drawn."""
from __future__ import annotations

import math

import skia

from .easing import clamp

AA = dict(AntiAlias=True)


def _load(path):
    try:
        return skia.Image.open(str(path)) if path else None
    except Exception:
        return None


class HostImages:
    def __init__(self, cfg: dict | None):
        cfg = cfg or {}
        self.card = _load(cfg.get("card"))
        self.avatar = _load(cfg.get("avatar")) or self.card
        self.name = cfg.get("name") or ""
        self.on = self.card is not None

    # -- intro card -------------------------------------------------------------------
    def draw_card(self, c, th, cx, cy, h, t, u):
        """Framed portrait card centred on (cx, cy), height h."""
        if not self.on:
            return
        iw, ih = self.card.width(), self.card.height()
        asp = max(0.8, min(1.3, iw / ih))
        w = h * asp
        e = clamp(t / 0.55)
        e = 1 - (1 - e) ** 3
        br = 1 + 0.012 * math.sin(t * 1.7)
        rect = skia.Rect.MakeXYWH(-w / 2, -h / 2, w, h)
        c.save()
        c.translate(cx, cy + (1 - e) * 40 * u)
        c.scale(br * (0.92 + 0.08 * e), br * (0.92 + 0.08 * e))
        r = 34 * u
        c.drawRoundRect(rect.makeOffset(0, 10 * u), r, r, skia.Paint(**AA, Color=skia.Color(0, 0, 0, int(70 * e)),
                                                                     MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 14 * u)))
        c.drawRoundRect(rect.makeOutset(10 * u, 10 * u), r + 8 * u, r + 8 * u, skia.Paint(**AA, Color=skia.Color(255, 255, 255, int(235 * e))))
        c.save()
        c.clipRRect(skia.RRect.MakeRectXY(rect, r, r), True)
        z = 1.04 + 0.05 * clamp(t / 6.0)                       # slow Ken Burns push-in
        src = skia.Rect.MakeXYWH(iw * (1 - 1 / z) / 2, ih * (1 - 1 / z) * 0.25, iw / z, ih / z)
        p = skia.Paint(**AA)
        p.setAlphaf(e)
        c.drawImageRect(self.card, src, rect, skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear), p)
        c.restore()
        c.drawRoundRect(rect, r, r, skia.Paint(**AA, Color=th.color("secondary", 0.9), Style=skia.Paint.kStroke_Style,
                                               StrokeWidth=5 * u))
        c.restore()

    # -- corner avatar ----------------------------------------------------------------
    def draw_avatar(self, c, th, W, H, T, speaking, appear=1.0):
        if not self.on or appear <= 0.01:
            return
        u = min(W, H) / 1080
        r = (92 if H > W else 70) * u
        x = W - r - 38 * u if H > W else r + 36 * u
        y = H * 0.915 if H > W else H - r - 34 * u
        br = 1 + 0.018 * math.sin(T * 1.6)
        pulse = speaking
        s = (0.8 + 0.2 * appear) * br * (1 + 0.04 * pulse)
        c.save()
        c.translate(x, y)
        c.scale(s, s)
        c.drawCircle(0, 6 * u, r + 6 * u, skia.Paint(**AA, Color=skia.Color(0, 0, 0, int(80 * appear)),
                                                     MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 8 * u)))
        c.drawCircle(0, 0, r + 8 * u, skia.Paint(**AA, Color=skia.Color(255, 255, 255, int(240 * appear))))
        path = skia.Path()
        path.addCircle(0, 0, r)
        c.save()
        c.clipPath(path, skia.ClipOp.kIntersect, True)
        p = skia.Paint(**AA)
        p.setAlphaf(appear)
        c.drawImageRect(self.avatar, skia.Rect.MakeXYWH(-r, -r, 2 * r, 2 * r),
                        skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear), p)
        c.restore()
        col = th.color("secondary", 0.55 + 0.45 * pulse)
        c.drawCircle(0, 0, r + (8 + 6 * pulse) * u, skia.Paint(**AA, Color=col, Style=skia.Paint.kStroke_Style,
                                                               StrokeWidth=(5 + 3 * pulse) * u))
        c.restore()


def speaking_level(words: list[dict], t: float) -> float:
    """0..1: 1 while a word is being spoken, decaying over 0.15 s around it (stateless -> safe for parallel segments)."""
    best = 0.0
    for w in words or []:
        s, e = w.get("start", 0), w.get("end", 0)
        d = 0.0 if s <= t <= e else min(abs(t - s), abs(t - e))
        best = max(best, 1 - d / 0.15)
        if best >= 1:
            break
    return clamp(best)
