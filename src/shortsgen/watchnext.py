"""Fix-7: "Watch next" for long videos.

YouTube end screens cannot be set through the API, so long videos get a short, soothing animated "Watch next" end card
in their last ~9 s that names the channel's best-performing video (by views, from the daily stats / history index), and
that video's link is added to the description and the first comment (the comment can be pinned in Studio)."""
from __future__ import annotations

import logging
import textwrap

from .config import DATA_DIR, load_json

log = logging.getLogger("shortsgen.watchnext")
END_SECONDS = 9.0


def best_video(exclude_topic: str | None = None) -> dict | None:
    """Best-performing uploaded video by views: daily stats (data/analytics/stats.json) then history index."""
    stats = load_json(DATA_DIR / "analytics" / "stats.json", {}) or {}
    rows = [r for r in (stats.get("videos") or []) if r.get("id")]
    if not rows:
        try:
            from .history import load_index
            rows = [{"id": v.get("youtube_id"), "title": v.get("title"), "views": v.get("views", 0), "topic": v.get("topic")}
                    for v in load_index() if v.get("youtube_id")]
        except Exception:
            rows = []
    rows = [r for r in rows if r.get("id") and (r.get("privacy") in (None, "public"))]
    if exclude_topic:
        rows = [r for r in rows if (r.get("topic") or "") != exclude_topic] or rows
    if not rows:
        return None
    b = max(rows, key=lambda r: int(r.get("views") or 0))
    return {"id": b["id"], "title": b.get("title") or "our most popular video", "views": int(b.get("views") or 0),
            "url": f"https://youtu.be/{b['id']}"}


def window(duration: float, seconds: float = END_SECONDS) -> tuple[float, float] | None:
    if duration < seconds + 20:
        return None
    return (round(duration - seconds, 2), seconds)


def draw(c, th, W: int, H: int, t: float, dur: float, info: dict) -> None:
    """Soothing end card: fades + gently slides in, slow breathing glow. t = seconds since the card started."""
    import math
    import skia
    if t < 0 or t > dur:
        return
    u = min(W, H) / 1080
    fin = min(1.0, t / 0.9)
    fout = min(1.0, (dur - t) / 0.6)
    a = max(0.0, min(fin, fout))
    a = a * a * (3 - 2 * a)                                   # smoothstep
    slide = (1 - a) * 40 * u
    cw, ch = W * 0.46, H * 0.34
    x0 = W - cw - 60 * u
    y0 = H * 0.56 + slide
    breathe = 1 + 0.006 * math.sin(t * 1.4)
    c.save()
    c.translate(x0 + cw / 2, y0 + ch / 2)
    c.scale(breathe, breathe)
    c.translate(-(x0 + cw / 2), -(y0 + ch / 2))
    rect = skia.Rect.MakeXYWH(x0, y0, cw, ch)
    c.drawRoundRect(rect.makeOffset(0, 10 * u), 34 * u, 34 * u, skia.Paint(AntiAlias=True, Color=skia.Color(0, 0, 0, int(70 * a))))
    c.drawRoundRect(rect, 34 * u, 34 * u, skia.Paint(AntiAlias=True, Color=skia.Color(255, 250, 240, int(238 * a))))
    accent = th.color("accent") if hasattr(th, "color") else skia.Color(246, 196, 83)
    ink = th.color("ink") if hasattr(th, "color") else skia.Color(40, 36, 34)

    def font(px, kind="title"):
        try:
            return th.font(kind, px)
        except Exception:
            return skia.Font(skia.Typeface("DejaVu Sans", skia.FontStyle.Bold()), px)

    lab = font(46 * u)
    p = skia.Paint(AntiAlias=True, Color=accent)
    p.setAlphaf(a)
    c.drawString("WATCH NEXT", x0 + 44 * u, y0 + 78 * u, lab, p)
    # play triangle
    tri = skia.Path()
    cx, cy, r = x0 + cw - 90 * u, y0 + ch / 2 + 20 * u, 52 * u
    c.drawCircle(cx, cy, r, p)
    tri.moveTo(cx - r * 0.32, cy - r * 0.45); tri.lineTo(cx + r * 0.5, cy); tri.lineTo(cx - r * 0.32, cy + r * 0.45); tri.close()
    c.drawPath(tri, skia.Paint(AntiAlias=True, Color=skia.Color(255, 255, 255, int(255 * a))))
    tf = font(44 * u)
    tp = skia.Paint(AntiAlias=True, Color=ink)
    tp.setAlphaf(a)
    title = str(info.get("title") or "")
    from .anim.gfx import wrap
    lines = wrap(tf, title, cw - 88 * u - 130 * u, 3)
    yy = y0 + 160 * u
    for ln in lines:
        c.drawString(ln, x0 + 44 * u, yy, tf, tp)
        yy += 58 * u
    c.restore()
