"""Format scenes: quiz question (+countdown), answer reveal, myth vs fact stamps, Top-N rank slam.
Each scene also reports its sound-effect cues via sfx_events() (scene-local seconds)."""
from __future__ import annotations

import math
import random

import skia

from . import gfx
from .easing import clamp, ease, easeOutBack
from .scenes import Scene

AA = dict(AntiAlias=True)
LETTERS = "ABCD"


def _wrap_fit(th, kind, text, max_w, size, lines=3, u=1.0):
    fs = size
    f = th.font(kind, fs)
    ls = gfx.wrap(f, text, max_w, lines)
    while (len(ls) > lines or any(gfx.measure(f, x) > max_w for x in ls)) and fs > 26 * u:
        fs *= 0.92
        f = th.font(kind, fs)
        ls = gfx.wrap(f, text, max_w, lines)
    return f, fs, ls


def _confetti(c, th, cx, cy, t, t0, W, n=40, seed=3):
    q = t - t0
    if q < 0 or q > 2.2:
        return
    rng = random.Random(seed)
    cols = ["primary", "secondary", "accent", "positive"]
    for k in range(n):
        a = rng.uniform(-math.pi, 0)
        v = rng.uniform(500, 1300)
        x = cx + math.cos(a) * v * q * 0.9
        y = cy + math.sin(a) * v * q + 900 * q * q
        s = rng.uniform(10, 22)
        c.save()
        c.translate(x, y)
        c.rotate(q * rng.uniform(200, 700))
        c.drawRect(skia.Rect.MakeXYWH(-s / 2, -s / 4, s, s / 2), skia.Paint(**AA, Color=th.color(cols[k % 4], clamp(1.6 - q))))
        c.restore()


class QuizScene(Scene):
    """Question card + 2-4 options; a 3-2-1 countdown ring runs in the last seconds of the scene."""
    kind = "data"
    reveal = False

    def _layout(self):
        port = self.c.portrait
        opts = [str(o) for o in (self.s.get("options") or [])][:4]
        return port, opts

    def countdown_start(self) -> float:
        n = int(self.s.get("countdown", 3))
        return max(0.8, self.dur - n - 0.15)

    def sfx_events(self):
        ev = [(0.1, "whoosh")]
        if not self.reveal:
            cs = self.countdown_start()
            ev += [(cs + k, "tick") for k in range(int(self.s.get("countdown", 3)))]
        else:
            ev += [(0.35, "ding"), (0.4, "sparkle")]
        return ev

    def draw(self, canvas, t):
        u, th = self.u, self.th
        port, opts = self._layout()
        W, H = self.c.W, self.c.H
        ans = int(self.s.get("answer", 0) or 0)
        # header pill
        tag = self.s.get("tag") or ("QUIZ TIME!" if not self.reveal else "ANSWER")
        self.pill(canvas, tag, W / 2, H * (0.12 if port else 0.12), t, 0.0, size=56, fill="accent", col="ink")
        # question card
        qtext = str(self.s.get("question") or "").upper()
        cw = W * (0.88 if port else 0.6)
        f, fs, lines = _wrap_fit(th, "title", qtext, cw * 0.88, 86 * u if port else 70 * u, 3, u)
        ch = len(lines) * fs * 1.15 + 80 * u
        qy = H * (0.2 if port else 0.2)
        e = gfx.entrance(th, t, 0.05)
        with gfx.xform(canvas, W / 2, qy + ch / 2, e["scale"], e["rot"] * 0.3, e["alpha"]):
            gfx.card(canvas, th, skia.Rect.MakeXYWH(-cw / 2, -ch / 2, cw, ch), fill="card", u=u)
            for i, ln in enumerate(lines):
                gfx.text(canvas, th, ln, 0, -ch / 2 + 40 * u + fs * 0.58 + i * fs * 1.15, f, fill="primary")
        # emoji / subject picture beside the question
        em = self.s.get("emoji")
        if em:
            ie = gfx.entrance(th, t, 0.25)
            idl = gfx.idle(th, t, 1, u)
            esz = self.S * (0.16 if port else 0.14)
            # sits on the card's top-right corner, above the first text line (never covers the question)
            with gfx.xform(canvas, W / 2 + cw / 2 - esz * 0.4, qy - esz * 0.32 + idl["dy"], ie["scale"], idl["rot"] * 2,
                           ie["alpha"]):
                self.ic.draw(canvas, em, 0, 0, esz)
        # options
        oy0 = qy + ch + (60 if port else 40) * u
        oh = (130 if port else 100) * u
        ow = cw
        gap = 26 * u
        for k, o in enumerate(opts):
            st = self.sync(k, len(opts), o, lo=0.15, hi=0.45) if not self.reveal else 0.05 + k * 0.06
            oe = gfx.entrance(th, t, st, "slide_up" if port else "pop")
            if oe["alpha"] <= 0:
                continue
            y = oy0 + k * (oh + gap) + oh / 2
            correct = k == ans
            fill, txtc, a = "card", "text", oe["alpha"]
            sc = oe["scale"]
            if self.reveal:
                if correct:
                    pulse = 1 + 0.05 * math.sin(t * 8) * math.exp(-t)
                    fill, txtc, sc = "positive", "#FFFFFF", sc * (1.04 * pulse)
                else:
                    a *= 0.35
            with gfx.xform(canvas, W / 2, y + oe["dy"] * u, sc, 0, a):
                gfx.card(canvas, th, skia.Rect.MakeXYWH(-ow / 2, -oh / 2, ow, oh), fill=fill, u=u)
                bx = -ow / 2 + oh * 0.55
                canvas.drawCircle(bx, 0, oh * 0.33, skia.Paint(**AA, Color=th.color("primary" if not (self.reveal and correct) else "#FFFFFF")))
                gfx.text(canvas, th, LETTERS[k], bx, 0, th.font("title", oh * 0.38),
                         fill="text_on_primary" if not (self.reveal and correct) else "positive")
                of, ofs, ol = _wrap_fit(th, "body", o.upper(), ow - oh * 1.4, oh * 0.4, 1, u)
                gfx.text(canvas, th, ol[0] if ol else "", bx + oh * 0.55, 0, of, fill=txtc, align="left")
                if self.reveal and correct:
                    ce = easeOutBack(clamp((t - 0.3) / 0.4), 2.5)
                    canvas.save(); canvas.translate(ow / 2 - oh * 0.55, 0); canvas.scale(ce, ce)
                    canvas.drawCircle(0, 0, oh * 0.36, skia.Paint(**AA, Color=skia.ColorWHITE))
                    p = skia.Path(); p.moveTo(-oh * 0.17, 0); p.lineTo(-oh * 0.04, oh * 0.13); p.lineTo(oh * 0.19, -oh * 0.14)
                    canvas.drawPath(p, skia.Paint(**AA, Style=skia.Paint.kStroke_Style, StrokeWidth=oh * 0.09,
                                                  StrokeCap=skia.Paint.kRound_Cap, Color=th.color("positive")))
                    canvas.restore()
        # countdown ring
        if not self.reveal:
            n = int(self.s.get("countdown", 3))
            cs = self.countdown_start()
            if t >= cs - 0.2:
                q = t - cs
                k = int(clamp(q, 0, n - 0.001))
                num = n - k
                frac = (q - k) if q >= 0 else 0
                R = self.S * (0.13 if port else 0.12)
                cy = oy0 + len(opts) * (oh + gap) + R + 30 * u if port else H * 0.5
                cx = W / 2 if port else W * 0.85
                ce = easeOutBack(clamp((t - cs + 0.2) / 0.35), 2.0)
                with gfx.xform(canvas, cx, cy, ce, 0, 1):
                    canvas.drawCircle(0, 0, R, skia.Paint(**AA, Color=th.color("card")))
                    gfx.ring(canvas, th, 0, 0, R * 0.86, 1 - frac, "accent", 18, u)
                    pop = 1 + 0.25 * math.exp(-frac * 10)
                    canvas.save(); canvas.scale(pop, pop)
                    gfx.display_text(canvas, th, str(num), 0, 0, th.font("number", R * 1.1), fill="accent")
                    canvas.restore()
        else:
            _confetti(canvas, th, W / 2, oy0 + ans * (oh + gap), t, 0.35, W)
            expl = self.s.get("explain")
            if expl:
                yy = oy0 + len(opts) * (oh + gap) + 60 * u
                self.pill(canvas, str(expl), W / 2, yy, t, 0.9, size=44)


class RevealScene(QuizScene):
    reveal = True


class MythFactScene(Scene):
    """A claim on a card; a MYTH (red X) or FACT (green check) stamp slams onto it."""
    kind = "data"

    def stamp_time(self):
        """When the verdict word is spoken: the LAST 'myth'/'fact' (the first is usually 'Myth or fact: ...')."""
        v = self.verdict()
        hits = [w["start"] for w in (self.words or []) if v in str(w.get("word", "")).lower()]
        if len(hits) >= 1 and hits[-1] > 0.6:
            return hits[-1]
        return min(self.dur * 0.55, 1.4)

    def verdict(self):
        return "fact" if str(self.s.get("verdict", self.s.get("type", ""))).lower() in ("fact", "true") else "myth"

    def sfx_events(self):
        return [(0.1, "whoosh"), (self.stamp_time(), "buzz" if self.verdict() == "myth" else "ding")]

    def draw(self, canvas, t):
        u, th = self.u, self.th
        W, H = self.c.W, self.c.H
        port = self.c.portrait
        v = self.verdict()
        col = "#E53935" if v == "myth" else th.pal.get("positive", "#2EB872")
        self.pill(canvas, "MYTH OR FACT?" if t < self.stamp_time() else v.upper(), W / 2, H * 0.12, t, 0.0, size=56,
                  fill="accent" if t < self.stamp_time() else col, col="ink" if t < self.stamp_time() else "#FFFFFF")
        claim = str(self.s.get("claim") or self.s.get("text") or "").strip()
        cw = W * (0.86 if port else 0.62)
        f, fs, lines = _wrap_fit(th, "title", "\u201C" + claim.upper() + "\u201D", cw * 0.86, 84 * u if port else 66 * u, 4, u)
        ch = len(lines) * fs * 1.15 + 110 * u
        cy = H * (0.36 if port else 0.45)
        e = gfx.entrance(th, t, 0.05)
        st = self.stamp_time()
        shake = math.sin((t - st) * 60) * 12 * u * math.exp(-(t - st) * 8) if t > st else 0
        rot = -2 if v == "myth" else 2
        with gfx.xform(canvas, W / 2 + shake, cy, e["scale"], rot * e["p"] if "p" in e else rot, e["alpha"]):
            gfx.card(canvas, th, skia.Rect.MakeXYWH(-cw / 2, -ch / 2, cw, ch), fill="card", u=u)
            for i, ln in enumerate(lines):
                gfx.text(canvas, th, ln, 0, -ch / 2 + 55 * u + fs * 0.58 + i * fs * 1.15, f,
                         fill="text" if t < st or v == "fact" else "#9E9E9E")
            if t > st and v == "myth":   # strike-through
                p = clamp((t - st) / 0.3)
                for i in range(len(lines)):
                    y = -ch / 2 + 55 * u + fs * 0.58 + i * fs * 1.15
                    canvas.drawLine(-cw * 0.42, y, -cw * 0.42 + cw * 0.84 * p, y,
                                    skia.Paint(**AA, StrokeWidth=7 * u, Color=th.color(col, 0.85)))
        if t > st - 0.05:
            q = clamp((t - st + 0.05) / 0.22)
            s = 2.4 - 1.4 * ease("easeOutCubic", q)
            a = clamp(q * 1.5)
            sw, sh = cw * 0.55, 150 * u if port else 120 * u
            sx, sy = W / 2 + cw * 0.18, cy + ch / 2 - sh * 0.1
            canvas.save(); canvas.translate(sx, sy); canvas.rotate(-12); canvas.scale(s, s)
            canvas.saveLayerAlpha(None, int(255 * a))
            rr = skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(-sw / 2, -sh / 2, sw, sh), 22 * u, 22 * u)
            canvas.drawRRect(rr, skia.Paint(**AA, Style=skia.Paint.kStroke_Style, StrokeWidth=12 * u, Color=th.color(col)))
            canvas.drawRRect(rr.makeInset(16 * u, 16 * u) if hasattr(rr, "makeInset") else rr,
                             skia.Paint(**AA, Style=skia.Paint.kStroke_Style, StrokeWidth=4 * u, Color=th.color(col)))
            gfx.text(canvas, th, ("\u2717 MYTH" if v == "myth" else "\u2713 FACT"), 0, 0, th.font("title", sh * 0.55), fill=col)
            canvas.restore(); canvas.restore()
        em = self.s.get("emoji")
        if em:
            ie = gfx.entrance(th, t, 0.3)
            idl = gfx.idle(th, t, 2, u)
            with gfx.xform(canvas, W / 2, cy - ch / 2 - self.S * 0.12 + idl["dy"], ie["scale"], idl["rot"] * 2, ie["alpha"]):
                self.ic.draw(canvas, em, 0, 0, self.S * 0.2)
        if t > st and self.s.get("truth"):
            self.pill(canvas, str(self.s["truth"]), W / 2, cy + ch / 2 + 110 * u, t, st + 0.35, size=44,
                      fill="positive" if v == "myth" else "primary")


class RankScene(Scene):
    """Top-N countdown: a giant '#5' slams in with camera shake, then the item name + picture."""
    kind = "title"

    def sfx_events(self):
        return [(0.05, "whoosh"), (0.32, "pop"), (0.6, "sparkle")]

    def camera(self, t):
        cam = super().camera(t)
        if 0.3 < t < 0.7:
            k = math.exp(-(t - 0.3) * 9)
            cam["x"] = cam["x"] + math.sin(t * 90) * 18 * self.u * k
            cam["y"] = cam.get("y", 0) + math.cos(t * 77) * 14 * self.u * k
        return cam

    def draw(self, canvas, t):
        u, th = self.u, self.th
        W, H = self.c.W, self.c.H
        port = self.c.portrait
        rank = str(self.s.get("rank", "1"))
        total = self.s.get("of")
        gfx.burst(canvas, th, W / 2, H * (0.3 if port else 0.4), max(W, H) * 0.5, t, "accent", rays=16, alpha=0.3)
        q = clamp((t - 0.05) / 0.28)
        s = 3.2 - 2.2 * ease("easeInCubic", q) if q < 1 else 1 + 0.05 * math.exp(-(t - 0.33) * 6)
        a = clamp(q * 2)
        ny = H * (0.27 if port else 0.36)
        fs = (420 if port else 330) * u
        canvas.save(); canvas.translate(W / 2 if port else W * 0.28, ny); canvas.scale(s, s)
        canvas.saveLayerAlpha(None, int(255 * a))
        gfx.display_text(canvas, th, f"#{rank}", 0, 0, th.font("number", fs), fill="accent")
        canvas.restore(); canvas.restore()
        if total:
            self.pill(canvas, f"TOP {total}", W / 2 if port else W * 0.28, ny - fs * 0.62, t, 0.4, size=46)
        name = str(self.s.get("title") or self.s.get("text") or "").upper()
        tx, ty = (W / 2, H * 0.47) if port else (W * 0.28, H * 0.66)
        f, fsz, lines = _wrap_fit(th, "title", name, W * (0.86 if port else 0.46), 96 * u, 2, u)
        for i, ln in enumerate(lines):
            we = gfx.entrance(th, t, 0.45 + i * 0.1, "pop")
            with gfx.xform(canvas, tx, ty + i * fsz * 1.1, we["scale"], we["rot"] * 0.3, we["alpha"]):
                gfx.display_text(canvas, th, ln, 0, 0, f)
        em = self.s.get("emoji")
        if em:
            ie = gfx.entrance(th, t, 0.55)
            idl = gfx.idle(th, t, 3, u)
            ex, ey = (W / 2, H * 0.6 + len(lines) * fsz * 0.6) if port else (W * 0.7, H * 0.45)
            sz = self.S * (0.42 if port else 0.6)
            with gfx.xform(canvas, ex, ey + idl["dy"], ie["scale"], idl["rot"] * 2, ie["alpha"]):
                canvas.drawCircle(0, 0, sz * 0.6, skia.Paint(**AA, Color=th.color("card", 0.9)))
                canvas.drawCircle(0, 0, sz * 0.6, gfx.stroke_paint(th, "accent", 10, u))
                self.ic.draw(canvas, em, 0, 0, sz * 0.85)
