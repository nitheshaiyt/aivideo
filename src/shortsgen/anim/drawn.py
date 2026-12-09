"""Drawn props for named things that have no fitting emoji (fix-6: visual relevance).

"draw:<key>" in any emoji field is rendered here instead of a Twemoji: Tetris pieces instead of a brick, a server
rack for "cloud infrastructure", a microchip for semiconductors, a Rubik's cube, an arcade cabinet, a pixel heart.
"draw:badge:<NAME>" is a clean name medallion for a brand / person / game we must not picture (copyright, likeness)
and that no emoji depicts. Everything is plain vector drawing - free, offline, no licences involved."""
from __future__ import annotations

from . import gfx  # noqa: E402

import math
import re

import skia

DRAW_PREFIX = "draw:"
AA = dict(AntiAlias=True)

# text -> drawn prop (named things with no truthful emoji)
LEXICON = [
    ("tetris", r"tetris|tetromino|falling[- ]block|block puzzle"),
    ("rubik", r"rubik"),
    ("server", r"\bservers?\b|data ?cent(?:er|re)s?|server room|cloud (?:infrastructure|architecture|computing|storage)|"
               r"\bthe cloud\b|\baws\b|azure|google cloud"),
    ("chip", r"micro ?chips?|semiconductor|processor|\bcpu|\bgpu|transistor|silicon chip|integrated circuit"),
    ("arcade", r"arcade|pac-?man|space invaders|retro (?:video )?games?|game cabinet"),
    ("pixel", r"pixel|8-bit|8 bit|sprite|retro graphics"),
]
_LEX = [(k, re.compile(p, re.I)) for k, p in LEXICON]
# emojis that are only stand-ins for a drawn prop's subject (a brick or coloured squares for Tetris, ...)
STANDINS = {
    "tetris": set("\U0001F9F1\U0001F7E5\U0001F7E7\U0001F7E8\U0001F7E9\U0001F7E6\U0001F7EA\u2B1B\u2B1C\U0001F532\U0001F533"
                  "\U0001F9E9\U0001F3B2\U0001F4E6\U0001F9CA"),
    "rubik": set("\U0001F9CA\U0001F3B2\U0001F9E9\U0001F7E5\U0001F7E9\U0001F7E6"),
    "server": set("\u2601\U0001F4BE\U0001F5C4\U0001F4C1\U0001F5A5"),
    "chip": set("\U0001F4BE\U0001F9EE\U0001F50C\U0001F5A5"),
    "arcade": set("\U0001F47E\U0001F3B0"),
    "pixel": set("\U0001F7E5\U0001F7E9\U0001F7E6\u2B1B"),
}


def drawn_for(text: str) -> str | None:
    """'draw:<key>' when the text names something we draw ourselves, else None."""
    for k, rx in _LEX:
        if rx.search(str(text or "")):
            return DRAW_PREFIX + k
    return None


def is_standin(emoji: str, key: str) -> bool:
    e = str(emoji or "").replace("\ufe0f", "")
    return bool(e) and e in STANDINS.get(key.removeprefix(DRAW_PREFIX), set())


def badge_for(name: str) -> str:
    words = [w for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9'&.-]*", str(name or ""))]
    txt = " ".join(words[:2]).upper()[:12] or "?"
    return f"{DRAW_PREFIX}badge:{txt}"


def is_drawn(e) -> bool:
    return isinstance(e, str) and e.startswith(DRAW_PREFIX)


# ------------------------------------------------------------------ drawing (into a px x px square)
TCOLS = ["#29B6F6", "#FFCA28", "#AB47BC", "#5C6BC0", "#FF7043", "#66BB6A", "#EF5350"]
TETRO = {"I": [(0, 0), (1, 0), (2, 0), (3, 0)], "O": [(0, 0), (1, 0), (0, 1), (1, 1)], "T": [(0, 0), (1, 0), (2, 0), (1, 1)],
         "L": [(0, 0), (0, 1), (0, 2), (1, 2)], "S": [(1, 0), (2, 0), (0, 1), (1, 1)], "Z": [(0, 0), (1, 0), (1, 1), (2, 1)],
         "J": [(1, 0), (1, 1), (1, 2), (0, 2)]}


def _block(c, x, y, s, col):
    r = skia.Rect.MakeXYWH(x, y, s, s)
    c.drawRoundRect(r, s * 0.12, s * 0.12, skia.Paint(**AA, Color=_c(col)))
    c.drawRoundRect(skia.Rect.MakeXYWH(x + s * 0.14, y + s * 0.14, s * 0.72, s * 0.3), s * 0.08, s * 0.08,
                    skia.Paint(**AA, Color=skia.Color(255, 255, 255, 80)))
    c.drawRoundRect(r, s * 0.12, s * 0.12, skia.Paint(**AA, Color=skia.Color(0, 0, 0, 60), Style=skia.Paint.kStroke_Style,
                                                       StrokeWidth=max(1.0, s * 0.06)))


def _c(h, a=255):
    h = h.lstrip("#")
    return skia.Color(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a)


def draw(c: skia.Canvas, key: str, px: int, font=None) -> None:
    key = key.removeprefix(DRAW_PREFIX)
    if key == "tetris":                     # a small, neat stack of four tetrominoes
        s = px / 6.2
        ox, oy = px * 0.5 - 2.5 * s, px * 0.5 - 2.4 * s
        stack = [("I", 0, 4, 0), ("O", 3, 2, 1), ("T", 0, 2, 2), ("L", 4, 0, 4), ("S", 0, 0.6, 5)]
        for name, gx, gy, col in stack:
            for (bx, by) in TETRO[name]:
                if gx + bx <= 4.6 and gy + by <= 4.6:
                    _block(c, ox + (gx + bx) * s, oy + (gy + by) * s, s * 0.96, TCOLS[col])
    elif key == "tetromino":
        s = px / 4.2
        for (bx, by) in TETRO["T"]:
            _block(c, px * 0.5 - 1.5 * s + bx * s, px * 0.5 - s + by * s, s * 0.96, TCOLS[2])
    elif key == "rubik":
        s = px * 0.72
        x0, y0 = (px - s) / 2, (px - s) / 2
        c.drawRoundRect(skia.Rect.MakeXYWH(x0, y0, s, s), s * 0.1, s * 0.1, skia.Paint(**AA, Color=_c("#212121")))
        cols = ["#EF5350", "#66BB6A", "#29B6F6", "#FFCA28", "#FFFFFF", "#FF7043"]
        g = s / 3
        for i in range(3):
            for j in range(3):
                c.drawRoundRect(skia.Rect.MakeXYWH(x0 + i * g + g * 0.08, y0 + j * g + g * 0.08, g * 0.84, g * 0.84), g * 0.15, g * 0.15,
                                skia.Paint(**AA, Color=_c(cols[(i * 2 + j * 3) % 6])))
    elif key == "server":
        w, h = px * 0.52, px * 0.82
        x0, y0 = (px - w) / 2, (px - h) / 2
        c.drawRoundRect(skia.Rect.MakeXYWH(x0, y0, w, h), w * 0.08, w * 0.08, skia.Paint(**AA, Color=_c("#37474F")))
        for k in range(5):
            y = y0 + h * 0.06 + k * h * 0.18
            c.drawRoundRect(skia.Rect.MakeXYWH(x0 + w * 0.08, y, w * 0.84, h * 0.14), w * 0.04, w * 0.04, skia.Paint(**AA, Color=_c("#546E7A")))
            for j, col in enumerate(("#69F0AE", "#40C4FF", "#FFD740")):
                c.drawCircle(x0 + w * (0.62 + j * 0.1), y + h * 0.07, w * 0.035, skia.Paint(**AA, Color=_c(col)))
            c.drawRect(skia.Rect.MakeXYWH(x0 + w * 0.14, y + h * 0.055, w * 0.34, h * 0.03), skia.Paint(**AA, Color=_c("#263238")))
        cl = skia.Path()                      # a small cloud badge: "the cloud" is someone else's server
        cx, cy, r = x0 + w * 0.95, y0 + h * 0.02, px * 0.09
        for dx, dy, k in ((-0.9, 0.2, 0.8), (0, -0.2, 1.1), (0.9, 0.2, 0.8)):
            cl.addCircle(cx + dx * r, cy + dy * r, r * k)
        c.drawPath(cl, skia.Paint(**AA, Color=_c("#E3F2FD")))
    elif key == "chip":
        s = px * 0.56
        x0, y0 = (px - s) / 2, (px - s) / 2
        pin = skia.Paint(**AA, Color=_c("#B0BEC5"))
        for k in range(5):
            o = s * (0.14 + k * 0.18)
            for (x, y, w, h) in ((x0 + o - s * 0.03, y0 - s * 0.14, s * 0.06, s * 0.14), (x0 + o - s * 0.03, y0 + s, s * 0.06, s * 0.14),
                                 (x0 - s * 0.14, y0 + o - s * 0.03, s * 0.14, s * 0.06), (x0 + s, y0 + o - s * 0.03, s * 0.14, s * 0.06)):
                c.drawRect(skia.Rect.MakeXYWH(x, y, w, h), pin)
        c.drawRoundRect(skia.Rect.MakeXYWH(x0, y0, s, s), s * 0.08, s * 0.08, skia.Paint(**AA, Color=_c("#263238")))
        c.drawRoundRect(skia.Rect.MakeXYWH(x0 + s * 0.25, y0 + s * 0.25, s * 0.5, s * 0.5), s * 0.05, s * 0.05, skia.Paint(**AA, Color=_c("#455A64")))
        c.drawCircle(x0 + s * 0.15, y0 + s * 0.15, s * 0.04, skia.Paint(**AA, Color=_c("#90A4AE")))
    elif key == "arcade":
        w, h = px * 0.5, px * 0.86
        x0, y0 = (px - w) / 2, (px - h) / 2
        body = skia.Path()
        body.moveTo(x0, y0 + h); body.lineTo(x0, y0 + h * 0.1); body.lineTo(x0 + w * 0.12, y0); body.lineTo(x0 + w * 0.88, y0)
        body.lineTo(x0 + w, y0 + h * 0.1); body.lineTo(x0 + w, y0 + h); body.close()
        c.drawPath(body, skia.Paint(**AA, Color=_c("#5E35B1")))
        c.drawRect(skia.Rect.MakeXYWH(x0 + w * 0.12, y0 + h * 0.04, w * 0.76, h * 0.08), skia.Paint(**AA, Color=_c("#FFD54F")))
        c.drawRoundRect(skia.Rect.MakeXYWH(x0 + w * 0.14, y0 + h * 0.17, w * 0.72, h * 0.3), w * 0.05, w * 0.05, skia.Paint(**AA, Color=_c("#0D0B1E")))
        s = w * 0.1
        for (bx, by) in TETRO["T"]:
            _block(c, x0 + w * 0.35 + bx * s, y0 + h * 0.27 + by * s, s * 0.95, TCOLS[0])
        c.drawRect(skia.Rect.MakeXYWH(x0 - w * 0.04, y0 + h * 0.52, w * 1.08, h * 0.08), skia.Paint(**AA, Color=_c("#4527A0")))
        for k, col in enumerate(("#EF5350", "#FFCA28", "#29B6F6")):
            c.drawCircle(x0 + w * (0.3 + k * 0.2), y0 + h * 0.56, w * 0.05, skia.Paint(**AA, Color=_c(col)))
    elif key == "pixel":
        heart = ["0110110", "1111111", "1111111", "0111110", "0011100", "0001000"]
        s = px / 9
        x0, y0 = (px - 7 * s) / 2, (px - 6 * s) / 2
        for j, row in enumerate(heart):
            for i, ch in enumerate(row):
                if ch == "1":
                    c.drawRect(skia.Rect.MakeXYWH(x0 + i * s, y0 + j * s, s * 0.94, s * 0.94), skia.Paint(**AA, Color=_c("#EF5350")))
    elif key.startswith("badge:"):
        txt = key[6:] or "?"
        r = px * 0.44
        c.drawCircle(px / 2, px / 2, r, skia.Paint(**AA, Color=_c("#3D5AFE")))
        c.drawCircle(px / 2, px / 2, r * 0.86, skia.Paint(**AA, Color=_c("#FFFFFF"), Style=skia.Paint.kStroke_Style,
                                                             StrokeWidth=px * 0.025))
        f = font or skia.Font(skia.Typeface("DejaVu Sans", skia.FontStyle.Bold()), px * 0.2)
        size = px * 0.3
        f.setSize(size)
        while gfx.measure(f, txt) > r * 1.55 and size > px * 0.08:
            size *= 0.9
            f.setSize(size)
        wdt = gfx.measure(f, txt)
        c.drawString(txt, px / 2 - wdt / 2, px / 2 + size * 0.36, f, skia.Paint(**AA, Color=_c("#FFFFFF")))
    else:                                     # unknown key: a calm neutral orb, never a random emoji
        c.drawCircle(px / 2, px / 2, px * 0.38, skia.Paint(**AA, Color=_c("#90A4AE")))
        c.drawCircle(px * 0.42, px * 0.4, px * 0.12, skia.Paint(**AA, Color=skia.Color(255, 255, 255, 90)))
    _ = math
