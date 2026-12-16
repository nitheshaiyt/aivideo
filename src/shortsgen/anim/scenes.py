"""Scene library. Each scene animates continuously in theme style and syncs key moments to word timings."""
from __future__ import annotations

import math
import random
import re

import skia

from . import gfx
from .easing import clamp, ease, easeOutBack, lerp, prog
from .geo import draw_globe, screen_point, slerp_path

AA = dict(AntiAlias=True)
NUMWORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
            "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "twenty": 20, "hundred": 100, "thousand": 1000,
            "million": 10**6, "billion": 10**9}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


class Ctx:
    def __init__(self, W, H, theme, icons, fps=30, specs=None, world="sky", seed=7):
        self.W, self.H, self.theme, self.icons, self.fps = W, H, theme, icons, fps
        self.specs = specs or []
        self.world = world
        self.seed = seed
        self._init_box(W, H)

    def cast_seed(self, role) -> int:
        """Same role -> same look (skin, hair) in every scene of a video."""
        return (sum(ord(ch) for ch in str(role or "narrator")) * 13 + self.seed) % 10007

    def _init_box(self, W, H):
        self.portrait = H > W
        self.u = min(W, H) / 1080
        if self.portrait:
            self.box = (W / 2, H * 0.37, W * 0.9, H * 0.54)
        else:
            self.box = (W / 2, H * 0.41, W * 0.84, H * 0.66)


class Scene:
    def __init__(self, spec: dict, ctx: Ctx, dur: float, words: list[dict], text: str, index: int):
        self.s, self.c, self.dur, self.words, self.text, self.i = spec, ctx, dur, words, text, index
        self.th, self.ic, self.u = ctx.theme, ctx.icons, ctx.u
        self.cx, self.cy, self.bw, self.bh = ctx.box
        self.S = min(self.bw, self.bh)
        self.rng = random.Random(index * 7919 + 13)
        self.stag = self.th.motion.get("stagger", 0.14)
        from .world import norm_env
        self.bg = norm_env(spec.get("bg"), ctx.world)
        wcfg = self.th.d.get("world", {})
        self.dim = float(wcfg.get("dim_data", 0.42)) if self.kind == "data" else (0.18 if self.kind == "title" else 0.0)

    kind = "data"
    env: list | None = None          # fix-12: this scene's voice loudness envelope (lipsync.RATE per second)

    def mouth_at(self, t) -> tuple[float, float]:
        """fix-12: (open, round) for the speaking character - from the voice envelope (any language), else words."""
        from .lipsync import mouth
        from .quality import of
        return mouth(self.env, self.words, t, of(self.th.d)["lipsync"])

    def voice_at(self, t) -> float:
        from .lipsync import level
        from .host import speaking_level
        return level(self.env, t) if self.env else 0.6 * speaking_level(self.words, t)

    def camera(self, t) -> dict:
        """Default camera for data scenes: theme preset (drift / push / pan) with gentle parallax."""
        m = self.th.motion
        cz = m.get("camera_zoom", 0.05)
        k = m.get("camera", "drift")
        u, W = self.u, self.c.W
        from .quality import of as _quality
        if _quality(self.th.d).get("camera") == "cinematic":
            # fix-12: every scene gets a slow, eased camera move - push-in, lateral pan or gentle pull-back in turn
            p = ease("easeInOutSine", prog(t, 0, self.dur))
            d = 1 if self.i % 2 else -1
            move = self.i % 3
            if move == 0:
                z, x = 1 + cz * (0.3 + 1.1 * p), d * (p - 0.5) * 0.012 * W
            elif move == 1:
                z, x = 1 + cz * 0.8, d * (p - 0.5) * 0.045 * W
            else:
                z, x = 1 + cz * (1.4 - 1.0 * p), -d * (p - 0.5) * 0.02 * W
            return dict(zoom=z, x=x, y=math.sin(t * 0.4 + self.i) * 7 * u, sx=0.0, sy=0.0, rot=0.0,
                        fx=self.c.W / 2, fy=self.c.H * 0.4)
        if k == "push":
            z, x = 1 + cz * ease("easeInOutSine", prog(t, 0, self.dur)), 0.0
        elif k == "pan":                                  # fix-12: eased (was linear)
            z, x = 1 + cz, (0.5 - ease("easeInOutSine", prog(t, 0, self.dur))) * cz * W * (1 if self.i % 2 else -1)
        else:
            z = 1 + cz * 0.5 * (0.5 + 0.5 * math.sin(t * 0.6 + self.i))
            x = math.sin(t * 0.5 + self.i) * 14 * u
        return dict(zoom=z, x=x, y=math.cos(t * 0.4 + self.i) * 10 * u, sx=0.0, sy=0.0, rot=0.0,
                    fx=self.c.W / 2, fy=self.c.H * 0.4)

    # --- timing helpers
    def wt(self, needle, default: float) -> float:
        """Scene-local time when `needle` (word/number/phrase) is spoken; default if not found."""
        if needle is None or not self.words:
            return default
        toks = [_norm(x) for x in str(needle).split() if _norm(x)]
        if not toks:
            return default
        tok = toks[0]
        for w in self.words:
            n = _norm(w["word"])
            if not n:
                continue
            if n == tok or (len(tok) >= 4 and (n.startswith(tok[:5]) or tok.startswith(n) and len(n) >= 4)):
                return max(0.0, w["start"])
        return default

    def number_time(self, value, default):
        sval = _norm(f"{value:g}" if isinstance(value, (int, float)) else value)
        for w in self.words:
            n = _norm(w["word"])
            if n and (n == sval or (sval and n.startswith(sval[:3]) and n[:1].isdigit())):
                return w["start"]
            if n in NUMWORDS and isinstance(value, (int, float)) and NUMWORDS[n] == value:
                return w["start"]
        return default

    def spread(self, i, n, lo=0.12, hi=0.7):
        return self.dur * lerp(lo, hi, i / max(1, n - 1)) if n > 1 else self.dur * lo

    def sync(self, i: int, n: int, needle, lo=0.06, hi=0.45) -> float:
        """Appear time for item i of n: when its word is spoken, but never much later than an even schedule
        (so scenes never sit half-empty) and the first item always shows almost immediately."""
        d = self.spread(i, n, lo, hi)
        w = self.wt(needle, d)
        w = min(w, d + 0.12 * self.dur)
        if i == 0:
            w = min(w, 0.5)
        return max(0.0, w)

    def talking(self, t) -> bool:
        return any(w["start"] - 0.03 <= t <= w["end"] + 0.03 for w in self.words)

    def emoji(self, key="emoji", default="\u2728"):
        e = self.s.get(key) or default
        return e if isinstance(e, str) else default

    def sfx_events(self):
        """Sound cues (scene-local seconds): a pop when the main element appears."""
        return [(0.15, "pop")] if self.kind == "data" else ([(0.2, "sparkle")] if self.kind == "title" else [])

    def draw(self, canvas, t):  # pragma: no cover - overridden
        raise NotImplementedError

    # common: label pill
    def pill(self, canvas, label, x, y, t, start, max_w=None, size=58, fill="primary", col="text_on_primary"):
        if not label:
            return
        e = gfx.entrance(self.th, t, start)
        if e["alpha"] <= 0:
            return
        max_w = max_w or self.bw * 0.95
        fs = gfx.fit_size(self.th, "body", label.upper(), max_w - 70 * self.u, size * self.u)
        f = self.th.font("body", fs)
        w = gfx.measure(f, label.upper()) + 70 * self.u
        h = fs * 1.75
        with gfx.xform(canvas, x, y + e["dy"] * self.u, e["scale"], e["rot"] * 0.3, e["alpha"]):
            gfx.card(canvas, self.th, skia.Rect.MakeXYWH(-w / 2, -h / 2, w, h), fill=fill, radius=h / 2 / self.u, u=self.u)
            gfx.text(canvas, self.th, label.upper(), 0, 0, f, fill=col)


# ============================================================================ scene types
class TitleScene(Scene):
    kind = "title"

    def draw(self, canvas, t):
        u, th = self.u, self.th
        title = (self.s.get("text") or "").upper()
        port = self.c.portrait
        ey = self.cy - self.bh * (0.24 if port else 0.14)
        esz = self.S * (0.36 if port else 0.36)
        gfx.burst(canvas, th, self.cx, ey, self.S * 0.75, t, "accent", alpha=0.28 * clamp(t * 3))
        e = gfx.entrance(th, t, 0.0)
        idl = gfx.idle(th, t, 0, u)
        rp = clamp(t / 0.6)
        gfx.ring(canvas, th, self.cx, ey, esz * 0.62 * (1 + 0.04 * math.sin(t * 4)), rp, "secondary", 14, u, track=th.pal.get("track"))
        host = getattr(self.c, "host", None)
        if host is not None and host.on and host.card is not None:      # fix-9: the sheet's portrait hosts the intro
            host.draw_card(canvas, th, self.cx, ey, esz * 1.55, t, u)
        else:
            with gfx.xform(canvas, self.cx, ey + idl["dy"], e["scale"] * idl["s"], e["rot"] + idl["rot"], e["alpha"]):
                self.ic.draw(canvas, self.emoji(), 0, 0, esz)
        # title words pop one by one
        maxw = self.bw * (0.96 if port else 0.9)
        fs = 150 * u if port else 120 * u
        # shrink to fit 3 lines instead of cutting words off ("VOLCANOES CREATE GIANT...")
        f, lines, fs = gfx.fit_lines(lambda z: th.font("title", z), title, maxw, 3, fs, 56 * u, 0.92)
        lh = fs * 1.08
        ty0 = self.cy + self.bh * (0.2 if port else 0.24) - (len(lines) - 1) * lh / 2
        k = 0
        for li, line in enumerate(lines):
            words = line.split()
            space = gfx.measure(f, " ")
            widths = [gfx.measure(f, w) for w in words]
            x = self.cx - (sum(widths) + space * (len(words) - 1)) / 2
            for wi, w in enumerate(words):
                st = 0.15 + k * self.stag
                we = gfx.entrance(th, t, st, "pop")
                if we["alpha"] > 0:
                    wob = math.sin(t * 3 + k) * 2
                    with gfx.xform(canvas, x + widths[wi] / 2, ty0 + li * lh, we["scale"], we["rot"] * 0.5 + wob, we["alpha"]):
                        fill = "accent" if (k == len(title.split()) - 1 and th.name != "vintage-history") else None
                        gfx.display_text(canvas, th, w, 0, 0, f, fill=fill)
                x += widths[wi] + space
                k += 1
        sub = self.s.get("subtitle")
        if sub:
            self.pill(canvas, sub, self.cx, ty0 + len(lines) * lh + 30 * u, t, 0.5 + k * self.stag, size=46)


class CounterScene(Scene):
    def draw(self, canvas, t):
        u, th = self.u, self.th
        try:
            value = float(str(self.s.get("value", 0)).replace(",", ""))
        except ValueError:
            value = 0.0
        dec = int(self.s.get("decimals", 0 if value == int(value) else 1))
        t0 = 0.15
        t1 = min(self.dur * 0.85, max(t0 + 0.9, self.number_time(self.s.get("value"), self.dur * 0.45) + 0.25))
        p = ease("easeOutCubic", prog(t, t0, t1 - t0))
        cur = value * p
        num = f"{cur:,.{dec}f}"
        final = f"{value:,.{dec}f}"
        txt = f"{self.s.get('prefix', '')}{num}"
        port = self.c.portrait
        ny = self.cy + (0.02 * self.bh if port else 0.04 * self.bh)
        R = self.S * 0.34
        e = gfx.entrance(th, t, 0.0)
        # ring
        with gfx.xform(canvas, self.cx, ny, e["scale"], 0, e["alpha"]):
            gfx.ring(canvas, th, 0, 0, R, p, "secondary", 26, u, track=th.pal.get("track"))
            # tick sparkles around ring
            for k in range(12):
                a = math.radians(k * 30 + t * 40)
                rr = R * (1.18 + 0.03 * math.sin(t * 5 + k))
                canvas.drawCircle(rr * math.cos(a), rr * math.sin(a), 6 * u, skia.Paint(**AA, Color=th.color("accent", 0.8)))
        fs = gfx.fit_size(th, "number", f"{self.s.get('prefix', '')}{final}", R * 1.7, 300 * u)
        f = th.font("number", fs)
        pulse = 1 + 0.06 * math.exp(-max(0, t - t1) * 6) if t >= t1 else 1
        with gfx.xform(canvas, self.cx, ny, e["scale"] * pulse, 0, e["alpha"]):
            gfx.display_text(canvas, th, txt, 0, 0, f, fill="accent" if th.name == "flat-cartoon" else None)
        suf = (self.s.get("suffix") or "").strip()
        if suf:
            sf = th.font("title", gfx.fit_size(th, "title", suf.upper(), R * 1.7, 70 * u))
            se = gfx.entrance(th, t, 0.3)
            with gfx.xform(canvas, self.cx, ny + fs * 0.62, se["scale"], 0, se["alpha"]):
                gfx.display_text(canvas, th, suf.upper(), 0, 0, sf)
        # emoji on top
        idl = gfx.idle(th, t, 1, u)
        ey = ny - R - self.S * 0.06
        ee = gfx.entrance(th, t, 0.1)
        with gfx.xform(canvas, self.cx + R * 0.95, ey + idl["dy"] + R * 0.25, ee["scale"], idl["rot"] * 3, ee["alpha"]):
            self.ic.draw(canvas, self.emoji(), 0, 0, self.S * 0.26)
        # repeated icons for small integer counts
        if value == int(value) and 2 <= value <= 10:
            n = int(value)
            sz = min(self.S * 0.16, self.bw * 0.9 / n)
            y = ny + R + sz * 0.9
            for k in range(n):
                tk = t0 + (t1 - t0) * (k + 1) / n * 0.95
                ke = gfx.entrance(th, t, tk, "pop", 0.35)
                if ke["alpha"] > 0:
                    x = self.cx + (k - (n - 1) / 2) * sz * 1.05
                    with gfx.xform(canvas, x, y + math.sin(t * 4 + k) * 5 * u, ke["scale"], 0, ke["alpha"]):
                        self.ic.draw(canvas, self.emoji(), 0, 0, sz * 0.9)
        elif self.s.get("label"):
            self.pill(canvas, self.s["label"], self.cx, ny + R + 90 * u, t, 0.45, size=50)


class BarsScene(Scene):
    def draw(self, canvas, t):
        u, th = self.u, self.th
        items = (self.s.get("items") or [])[:4]
        if not items:
            return
        title = self.s.get("title")
        top = self.cy - self.bh / 2
        if title:
            self.pill(canvas, title, self.cx, top + 50 * u, t, 0.0, size=52, fill="secondary")
            top += 120 * u
        n = len(items)
        area = self.cy + self.bh / 2 - top
        rowh = min(area / n, 230 * u)
        y0 = top + (area - rowh * n) / 2
        vals = []
        for it in items:
            try:
                vals.append(abs(float(str(it.get("value", 1)).replace(",", ""))))
            except ValueError:
                vals.append(1.0)
        vmax = max(vals) or 1
        left = self.cx - self.bw / 2
        isz = rowh * 0.62
        bar_x = left + isz + 40 * u
        bar_wmax = self.bw - (bar_x - left) - 20 * u
        for k, it in enumerate(items):
            st = self.sync(k, n, it.get("label"))
            y = y0 + rowh * k + rowh / 2
            # ghost track + label visible from the start (staggered), bar fills when spoken
            ge = gfx.entrance(th, t, 0.05 + k * self.stag, "fade_zoom")
            if ge["alpha"] > 0:
                bh0 = rowh * 0.3
                with gfx.xform(canvas, 0, 0, 1, 0, ge["alpha"]):
                    canvas.drawRoundRect(skia.Rect.MakeXYWH(bar_x, y + rowh * 0.02, bar_wmax, bh0), bh0 / 2, bh0 / 2,
                                         skia.Paint(**AA, Color=th.color(th.pal.get("track", "#FFFFFF66"))))
                    lf0 = th.font("body", gfx.fit_size(th, "body", str(it.get("label", "")).upper(), bar_wmax * 0.95, 44 * u))
                    gfx.text(canvas, th, str(it.get("label", "")).upper(), bar_x, y - rowh * 0.24, lf0, fill="text", align="left")
            e = gfx.entrance(th, t, st)
            if e["alpha"] <= 0:
                continue
            with gfx.xform(canvas, left + isz / 2, y + math.sin(t * 3 + k) * 4 * u, e["scale"], e["rot"], e["alpha"]):
                self.ic.draw(canvas, it.get("emoji") or "\u2b50", 0, 0, isz)
            gp = ease("easeOutCubic", prog(t, st + 0.1, 0.9))
            frac = max(0.04, vals[k] / vmax)
            bh_ = rowh * 0.3
            vf = th.font("number", bh_ * 1.25)
            room = max(gfx.measure(vf, str(x.get("display") or f"{v:,.1f}")) for x, v in zip(items, vals)) + 22 * u
            w = (bar_wmax - room) * frac * gp          # leave room for the value after the bar
            rect = skia.Rect.MakeXYWH(bar_x, y + rowh * 0.02, max(bh_, w), bh_)
            col = th.series(k)
            gfx.card(canvas, th, rect, fill=col, radius=bh_ / 2 / u, u=u)
            # shimmer
            sx = bar_x + ((t * 0.7 + k * 0.3) % 1.3) * bar_wmax
            if sx < bar_x + w:
                canvas.save()
                canvas.clipRRect(skia.RRect.MakeRectXY(rect, bh_ / 2, bh_ / 2), doAntiAlias=True)
                canvas.drawRect(skia.Rect.MakeXYWH(sx - 20 * u, rect.top(), 40 * u, bh_), skia.Paint(**AA, Color=skia.Color(255, 255, 255, 70)))
                canvas.restore()
            vtxt = it.get("display") or f"{vals[k] * gp:,.{0 if vals[k] >= 10 or vals[k] == int(vals[k]) else 1}f}{it.get('unit', self.s.get('unit', ''))}"
            vx = min(bar_x + max(bh_, w) + 16 * u, bar_x + bar_wmax - gfx.measure(vf, str(vtxt)))
            gfx.text(canvas, th, str(vtxt), vx, y + rowh * 0.02 + bh_ / 2, vf, fill="text", align="left")


class GlobeScene(Scene):
    def draw(self, canvas, t):
        u, th = self.u, self.th
        places = []
        for p in (self.s.get("places") or [])[:3]:
            try:
                places.append((str(p.get("name", "")), math.radians(float(p["lon"])), math.radians(float(p["lat"]))))
            except (KeyError, TypeError, ValueError):
                continue
        if not places:
            places = [("", math.radians(0), math.radians(20))]
        lon_t = math.atan2(sum(math.sin(p[1]) for p in places), sum(math.cos(p[1]) for p in places))
        lat_t = max(-0.6, min(0.6, sum(p[2] for p in places) / len(places)))
        spin = ease("easeInOutCubic", prog(t, 0, 1.8))
        lon0 = lon_t - math.radians(110) * (1 - spin) + math.radians(4) * math.sin(t * 0.4)
        lat0 = lerp(0.1, lat_t, spin)
        R = self.S * 0.44
        e = gfx.entrance(th, t, 0.0, "pop", 0.6)
        cx, cy = self.cx, self.cy - (0.02 * self.bh)
        with gfx.xform(canvas, cx, cy, e["scale"], 0, e["alpha"]):
            draw_globe(canvas, th, 0, 0, R, lon0, lat0, u)
            times = [max(1.2, min(self.wt(n, self.spread(i, len(places), 0.35, 0.65)), self.dur * 0.7))
                     for i, (n, _, _) in enumerate(places)]
            # arcs
            for i in range(len(places) - 1):
                a, b = places[i], places[i + 1]
                pa = prog(t, times[i + 1] - 0.2, 1.0)
                if pa <= 0:
                    continue
                pts3 = slerp_path(a[1], a[2], b[1], b[2], 40)
                pts = []
                for k, (lo, la) in enumerate(pts3):
                    alt = 0.18 * math.sin(math.pi * k / 40)
                    x, y, v = screen_point(lo, la, lon0, lat0, 0, 0, R, alt)
                    if v > -0.15:
                        pts.append((x, y))
                path = gfx.partial_path(pts, ease("easeInOutCubic", pa))
                sp = gfx.stroke_paint(th, "secondary", 9, u)
                sp.setPathEffect(skia.DashPathEffect.Make([28 * u, 16 * u], -t * 90 * u))
                gfx.glow_path(canvas, th, path, sp, u)
                trav = self.s.get("traveler")
                if trav and 0 < pa < 1 and pts:
                    idx = min(len(pts) - 1, int(ease("easeInOutCubic", pa) * (len(pts) - 1)))
                    self.ic.draw(canvas, trav, pts[idx][0], pts[idx][1], 90 * u)
            # pins
            for i, (name, lo, la) in enumerate(places):
                x, y, v = screen_point(lo, la, lon0, lat0, 0, 0, R)
                if v <= 0.05:
                    continue
                st = times[i]
                pe = prog(t, st, 0.5)
                if pe <= 0:
                    continue
                drop = (1 - easeOutBack(pe, 2.5)) * -160 * u
                pr = 30 * u + 60 * u * ((t - st) * 0.8 % 1)
                canvas.drawCircle(x, y, pr, gfx.stroke_paint(th, th.color("accent", 1 - ((t - st) * 0.8 % 1)), 5, u))
                self.ic.draw(canvas, self.s.get("pin_emoji") or "\U0001F4CD", x, y - 45 * u + drop, 100 * u, alpha=clamp(pe * 3))
                if name:
                    f = th.font("body", 40 * u)
                    w = gfx.measure(f, name.upper()) + 40 * u
                    rect = skia.Rect.MakeXYWH(x - w / 2, y + 22 * u, w, 64 * u)
                    with gfx.xform(canvas, 0, 0, 1, 0, clamp(pe * 2)):
                        gfx.card(canvas, th, rect, fill="card", radius=32, u=u)
                        gfx.text(canvas, th, name.upper(), x, y + 54 * u, f, fill="text")
        if self.s.get("label"):
            self.pill(canvas, self.s["label"], self.cx, self.cy + self.bh / 2 - 10 * u, t, 0.6, size=48, fill="secondary")


class TimelineScene(Scene):
    def draw(self, canvas, t):
        u, th = self.u, self.th
        evs = (self.s.get("events") or [])[:5]
        if not evs:
            return
        n = len(evs)
        times = sorted(self.sync(i, n, str(e.get("year", ""))) for i, e in enumerate(evs))
        port = self.c.portrait
        ink = th.stroke.get("color", "ink")
        if port:
            x = self.cx - self.bw * 0.40
            ytop, ybot = self.cy - self.bh * 0.44, self.cy + self.bh * 0.44
            pos = [(x, lerp(ytop + 60 * u, ybot - 60 * u, i / max(1, n - 1))) for i in range(n)]
        else:
            y = self.cy
            xl, xr = self.cx - self.bw * 0.46, self.cx + self.bw * 0.46
            pos = [(lerp(xl + 80 * u, xr - 80 * u, i / max(1, n - 1)), y) for i in range(n)]
        lp = ease("easeInOutCubic", prog(t, 0, 0.6))
        start = (pos[0][0], pos[0][1] - 60 * u) if port else (pos[0][0] - 60 * u, pos[0][1])
        end = (pos[-1][0], pos[-1][1] + 60 * u) if port else (pos[-1][0] + 60 * u, pos[-1][1])
        track = gfx.stroke_paint(th, th.pal.get("track", "#FFFFFF66"), 14, u)
        canvas.drawLine(*start, lerp(start[0], end[0], lp), lerp(start[1], end[1], lp), track)
        # progress follows the latest revealed event
        last = max([i for i in range(n) if t >= times[i]] or [-1])
        target = pos[last] if last >= 0 else start
        sp = gfx.stroke_paint(th, "secondary", 14, u)
        path = skia.Path()
        path.moveTo(*start)
        path.lineTo(*target)
        if last >= 0:
            gfx.glow_path(canvas, th, path, sp, u)
        for i, ev in enumerate(evs):
            e = gfx.entrance(th, t, times[i])
            px, py = pos[i]
            canvas.drawCircle(px, py, 16 * u, skia.Paint(**AA, Color=th.color("card")))
            canvas.drawCircle(px, py, 16 * u, gfx.stroke_paint(th, ink, 6, u))
            if e["alpha"] <= 0:
                continue
            canvas.drawCircle(px, py, 22 * u * e["scale"], skia.Paint(**AA, Color=th.series(i)))
            year = str(ev.get("year", ""))
            label = str(ev.get("label", ""))
            yf = th.font("number", 110 * u if port else 76 * u)
            if port:
                bx = px + 60 * u
                with gfx.xform(canvas, bx, py + e["dy"] * u, 1, 0, e["alpha"]):
                    gfx.display_text(canvas, th, year, 0, -30 * u, yf, align="left")
                    lf = th.font("body", gfx.fit_size(th, "body", label.upper(), self.bw * 0.52, 48 * u))
                    gfx.text(canvas, th, label.upper(), 0, 48 * u, lf, fill="text", align="left")
                with gfx.xform(canvas, self.cx + self.bw * 0.38, py + math.sin(t * 3 + i) * 6 * u, e["scale"], e["rot"], e["alpha"]):
                    self.ic.draw(canvas, ev.get("emoji") or "\u23f3", 0, 0, 160 * u)
            else:
                up = -1 if i % 2 == 0 else 1
                with gfx.xform(canvas, px, py + up * 150 * u, e["scale"], 0, e["alpha"]):
                    gfx.display_text(canvas, th, year, 0, 0, yf)
                    lf = th.font("body", gfx.fit_size(th, "body", label.upper(), self.bw / n * 0.95, 34 * u))
                    gfx.text(canvas, th, label.upper(), 0, 60 * u * (1 if up > 0 else -1) + (0 if up > 0 else 0), lf, fill="text")
                with gfx.xform(canvas, px, py - up * 120 * u + math.sin(t * 3 + i) * 6 * u, e["scale"], e["rot"], e["alpha"]):
                    self.ic.draw(canvas, ev.get("emoji") or "\u23f3", 0, 0, 120 * u)


class IconScene(Scene):
    def draw(self, canvas, t):
        u, th = self.u, self.th
        motion = (self.s.get("motion") or "float").lower()
        hero = self.emoji()
        size = self.S * 0.6
        cx, cy = self.cx, self.cy - self.bh * 0.04
        e = gfx.entrance(th, t, 0.0)
        idl = gfx.idle(th, t, 0, u)
        x, y, rot, sx, sy, flip = cx, cy + idl["dy"], idl["rot"], 1.0, 1.0, False
        if motion == "swim":
            x = cx + math.sin(t * 0.9) * self.bw * 0.22
            y = cy + math.sin(t * 2.2) * 30 * u
            flip = math.cos(t * 0.9) < 0
            rot = math.cos(t * 2.2) * 8
        elif motion == "bounce":
            h = abs(math.sin(t * 3.2))
            y = cy - h * self.S * 0.18 + self.S * 0.05
            sq = 1 - 0.18 * max(0, 0.25 - h) * 4
            sx, sy = 2 - sq, sq
        elif motion == "spin":
            rot = t * 120
        elif motion == "grow":
            g = 0.7 + 0.35 * ease("easeOutCubic", prog(t, 0, self.dur))
            sx = sy = g
        elif motion == "shake":
            rot = math.sin(t * 30) * 6 * (0.5 + 0.5 * math.sin(t * 2))
            x = cx + math.sin(t * 40) * 6 * u
        elif motion in ("fall", "rise"):
            cyc = (t * 0.55) % 1.0
            sgn = 1 if motion == "fall" else -1
            y = cy + sgn * (cyc - 0.5) * self.bh * 0.55
            rot = math.sin(t * 4) * 8
            e = dict(e, alpha=e["alpha"] * clamp(min(cyc, 1 - cyc) * 8))
        elif motion in ("fly", "walk"):
            x = cx + math.sin(t * 0.8) * self.bw * 0.25
            y = cy + (math.sin(t * 5) * 12 * u if motion == "walk" else math.sin(t * 1.6) * 50 * u)
            flip = math.cos(t * 0.8) < 0
            rot = math.sin(t * 10) * 5 if motion == "walk" else math.cos(t * 1.6) * 10
        # glow disc behind hero
        canvas.drawCircle(x, y, size * 0.55 * (1 + 0.03 * math.sin(t * 3)) * e["scale"],
                          skia.Paint(**AA, Color=th.color("card", 0.35)))
        extras = [x_ for x_ in (self.s.get("extras") or []) if isinstance(x_, str)][:3]
        # orbiting extras
        for k, ex in enumerate(extras):
            a = t * (0.9 + 0.2 * k) + k * 2 * math.pi / max(1, len(extras))
            rx, ry = size * 0.78, size * 0.5
            ox, oy = x + math.cos(a) * rx, y + math.sin(a) * ry
            ee = gfx.entrance(th, t, 0.3 + k * self.stag)
            if math.sin(a) < 0:  # behind
                self.ic.draw(canvas, ex, ox, oy, size * 0.28 * ee["scale"], alpha=ee["alpha"])
        with gfx.xform(canvas, x, y, e["scale"] * idl["s"], rot + e["rot"], e["alpha"]):
            self.ic.draw(canvas, hero, 0, 0, size, flip=flip, sx=sx, sy=sy)
        for k, ex in enumerate(extras):
            a = t * (0.9 + 0.2 * k) + k * 2 * math.pi / max(1, len(extras))
            rx, ry = size * 0.78, size * 0.5
            ox, oy = x + math.cos(a) * rx, y + math.sin(a) * ry
            ee = gfx.entrance(th, t, 0.3 + k * self.stag)
            if math.sin(a) >= 0:
                self.ic.draw(canvas, ex, ox, oy, size * 0.3 * ee["scale"], alpha=ee["alpha"])
        # rising particles
        for k in range(10):
            ph = self.rng.random() if False else (k * 0.37) % 1
            py = cy + self.bh * 0.45 - ((t * 0.25 + ph) % 1) * self.bh * 0.9
            px = cx + math.sin(t * 1.5 + k) * self.bw * 0.4 * ((k % 5) / 5 + 0.2)
            canvas.drawCircle(px, py, (6 + k % 4 * 3) * u, skia.Paint(**AA, Color=th.color("card", 0.45)))
        if self.s.get("label"):
            self.pill(canvas, self.s["label"], self.cx, self.cy + self.bh / 2 - 30 * u, t, 0.35, size=54)


class ProcessScene(Scene):
    def draw(self, canvas, t):
        u, th = self.u, self.th
        steps = (self.s.get("steps") or [])[:4]
        if not steps:
            return
        n = len(steps)
        port = self.c.portrait
        times = [self.sync(i, n, s_.get("label")) for i, s_ in enumerate(steps)]
        rects = []
        if port:
            gap = 60 * u
            h = min(220 * u, (self.bh - gap * (n - 1)) / n)
            w = self.bw * 0.86
            y0 = self.cy - (h * n + gap * (n - 1)) / 2
            rects = [skia.Rect.MakeXYWH(self.cx - w / 2, y0 + i * (h + gap), w, h) for i in range(n)]
        else:
            gap = 80 * u
            w = min(420 * u, (self.bw - gap * (n - 1)) / n)
            h = self.bh * 0.62
            x0 = self.cx - (w * n + gap * (n - 1)) / 2
            rects = [skia.Rect.MakeXYWH(x0 + i * (w + gap), self.cy - h / 2, w, h) for i in range(n)]
        for i in range(n - 1):
            a, b = rects[i], rects[i + 1]
            pa = prog(t, times[i + 1] - 0.25, 0.4)
            if port:
                x1, y1, x2, y2 = a.centerX(), a.bottom() + 6 * u, b.centerX(), b.top() - 6 * u
            else:
                x1, y1, x2, y2 = a.right() + 6 * u, a.centerY(), b.left() - 6 * u, b.centerY()
            gfx.arrow(canvas, th, x1, y1, x2, y2, pa, "secondary", 8, u)
        for i, (st, r) in enumerate(zip(steps, rects)):
            e = gfx.entrance(th, t, times[i])
            if e["p"] < 1:  # dashed ghost slot until the step pops in
                gp_ = gfx.stroke_paint(th, th.pal.get("track", "#FFFFFF66"), 5, u)
                gp_.setPathEffect(skia.DashPathEffect.Make([22 * u, 14 * u], t * 40 * u))
                rr = th.stroke.get("corner_radius", 30) * u
                canvas.drawRoundRect(r, rr, rr, gp_)
                gfx.text(canvas, th, str(i + 1), r.centerX(), r.centerY(), th.font("number", 70 * u), fill=th.color("track"))
            if e["alpha"] <= 0:
                continue
            bob = math.sin(t * 2.5 + i) * 5 * u
            with gfx.xform(canvas, r.centerX(), r.centerY() + bob + e["dy"] * u, e["scale"], e["rot"] * 0.4, e["alpha"]):
                rr = skia.Rect.MakeXYWH(-r.width() / 2, -r.height() / 2, r.width(), r.height())
                gfx.card(canvas, th, rr, fill="card", u=u)
                lab = str(st.get("label", "")).upper()
                badge = th.series(i)
                if port:
                    isz = r.height() * 0.62
                    self.ic.draw(canvas, st.get("emoji") or "\u2699\ufe0f", rr.left() + isz * 0.75, math.sin(t * 3 + i) * 4 * u, isz,
                                 rot=math.sin(t * 2 + i) * 6)
                    lf = th.font("body", 46 * u)
                    lines = gfx.wrap(lf, lab, r.width() - isz * 1.7, 2)
                    for li, ln in enumerate(lines):
                        gfx.text(canvas, th, ln, rr.left() + isz * 1.45, (li - (len(lines) - 1) / 2) * 54 * u, lf, fill="text", align="left")
                    canvas.drawCircle(rr.right() - 34 * u, rr.top() + 34 * u, 24 * u, skia.Paint(**AA, Color=badge))
                    gfx.text(canvas, th, str(i + 1), rr.right() - 34 * u, rr.top() + 34 * u, th.font("number", 32 * u), fill="#FFFFFF")
                else:
                    isz = r.width() * 0.5
                    self.ic.draw(canvas, st.get("emoji") or "\u2699\ufe0f", 0, rr.top() + isz * 0.75, isz, rot=math.sin(t * 2 + i) * 6)
                    lf = th.font("body", 40 * u)
                    lines = gfx.wrap(lf, lab, r.width() * 0.88, 3)
                    for li, ln in enumerate(lines):
                        gfx.text(canvas, th, ln, 0, rr.top() + isz * 1.55 + li * 48 * u, lf, fill="text")


class ScaleScene(Scene):
    def draw(self, canvas, t):
        u, th = self.u, self.th
        small = self.s.get("small") or {}
        big = self.s.get("big") or {}
        try:
            ratio = max(1.0, float(big.get("size", 10)) / max(1e-9, float(small.get("size", 1))))
        except (TypeError, ValueError):
            ratio = 10.0
        S = self.S
        cx, cy = self.cx, self.cy
        tz = min(self.wt(big.get("label"), self.dur * 0.35), self.dur * 0.42)
        pz = ease("easeInOutCubic", prog(t, max(0.6, tz - 0.2), 1.1))
        s_small0 = S * 0.5
        s_small1 = S * max(0.07, min(0.26, 0.5 / math.sqrt(ratio)))
        ssz = lerp(s_small0, s_small1, pz)
        bsz = lerp(S * 0.1, S * 0.72, pz)
        sx = lerp(cx, cx - S * 0.4, pz)
        sy = lerp(cy, cy - S * 0.3, pz)
        e = gfx.entrance(th, t, 0.0)
        if pz > 0:
            idl = gfx.idle(th, t, 2, u)
            with gfx.xform(canvas, cx + S * 0.08 * pz, cy + S * 0.06 + idl["dy"], 1, idl["rot"] * 0.5, clamp(pz * 3)):
                canvas.drawCircle(0, 0, bsz * 0.56, skia.Paint(**AA, Color=th.color("card", 0.3)))
                self.ic.draw(canvas, big.get("emoji") or "\u2600\ufe0f", 0, 0, bsz)
        with gfx.xform(canvas, sx, sy + math.sin(t * 3) * 6 * u, e["scale"], math.sin(t * 2) * 4, e["alpha"]):
            self.ic.draw(canvas, small.get("emoji") or "\U0001F30D", 0, 0, ssz)
        if pz > 0.6:
            gfx.arrow(canvas, th, sx + ssz * 0.6 + 70 * u, sy - 80 * u, sx + ssz * 0.6 + 8 * u, sy - 8 * u, prog(t, tz + 0.9, 0.3), "ink", 7, u)
        # labels
        self.pill(canvas, small.get("label"), self.cx - self.bw * 0.22, self.cy - self.bh / 2 + 40 * u, t, 0.2, max_w=self.bw * 0.5, size=44, fill="secondary")
        if pz > 0.3:
            self.pill(canvas, big.get("label"), self.cx + self.bw * 0.22, self.cy + self.bh / 2 - 40 * u, t, tz + 0.4, max_w=self.bw * 0.5, size=44)
            cnt = ratio * ease("easeOutCubic", prog(t, tz + 0.3, 1.0))
            times_sign = "\u00d7" if th.font("number", 10).getTypeface().unicharToGlyph(0xD7) else "x"
            txt = self.s.get("ratio_text") or f"{times_sign}{cnt:,.0f}"
            f = th.font("number", gfx.fit_size(th, "number", str(txt), self.bw * 0.5, 150 * u))
            ee = gfx.entrance(th, t, tz + 0.3, "pop")
            with gfx.xform(canvas, self.cx + self.bw * 0.24, self.cy - self.bh * 0.33, ee["scale"], -6 + math.sin(t * 3) * 3, ee["alpha"]):
                gfx.display_text(canvas, th, str(txt), 0, 0, f, fill="accent" if th.name != "vintage-history" else None)


class FactCardScene(Scene):
    def draw(self, canvas, t):
        u, th = self.u, self.th
        port = self.c.portrait
        w = self.bw * (0.94 if port else 0.7)
        head = str(self.s.get("headline", "")).upper()
        body = str(self.s.get("body", ""))
        hf = th.font("title", 92 * u if port else 80 * u)
        hl = gfx.wrap(hf, head, w * 0.86, 3)
        bf = th.font("body", 50 * u)
        bl = gfx.wrap(bf, body, w * 0.86, 5)
        h = 170 * u + len(hl) * 100 * u + len(bl) * 64 * u + 60 * u
        h = min(h, self.bh * 1.0)
        e = gfx.entrance(th, t, 0.0, "slide_up", 0.6)
        tilt = (1 - e["p"]) * -8 + math.sin(t * 1.3) * 1.2
        with gfx.xform(canvas, self.cx, self.cy + e["dy"] * u + math.sin(t * 2) * 6 * u, e["scale"], tilt, e["alpha"]):
            rect = skia.Rect.MakeXYWH(-w / 2, -h / 2, w, h)
            gfx.card(canvas, th, rect, fill="card", u=u)
            # accent strip
            canvas.save()
            canvas.clipRRect(skia.RRect.MakeRectXY(rect, th.stroke.get("corner_radius", 30) * u, th.stroke.get("corner_radius", 30) * u), doAntiAlias=True)
            canvas.drawRect(skia.Rect.MakeXYWH(-w / 2, -h / 2, w, 22 * u), skia.Paint(**AA, Color=th.color("secondary")))
            canvas.restore()
            y = -h / 2 + 150 * u
            for k, ln in enumerate(hl):
                we = gfx.entrance(th, t, 0.25 + k * self.stag, "pop")
                with gfx.xform(canvas, 0, y + k * 100 * u, we["scale"], 0, we["alpha"]):
                    gfx.text(canvas, th, ln, 0, 0, hf, fill="primary" if th.name != "neon-space" else "accent")
            y += len(hl) * 100 * u + 10 * u
            total = sum(len(l) for l in bl)
            shown = int(total * prog(t, 0.6, max(0.8, self.dur * 0.55)))
            for k, ln in enumerate(bl):
                if shown <= 0:
                    break
                part = ln[:shown]
                shown -= len(ln)
                gfx.text(canvas, th, part, -w * 0.43, y + k * 64 * u, bf, fill="text", align="left")
            be = gfx.entrance(th, t, 0.15, "pop")
            with gfx.xform(canvas, w * 0.36, -h / 2 + 10 * u, be["scale"], math.sin(t * 4) * 10, be["alpha"]):
                canvas.drawCircle(0, 0, 95 * u, skia.Paint(**AA, Color=th.color("accent")))
                canvas.drawCircle(0, 0, 95 * u, gfx.stroke_paint(th, None, None, u))
                self.ic.draw(canvas, self.emoji(default="\U0001F4A1"), 0, 0, 120 * u)


class CharacterScene(Scene):
    def draw(self, canvas, t):
        u, th = self.u, self.th
        port = self.c.portrait
        size = self.S * (0.62 if port else 0.6)
        mx = self.cx - self.bw * (0.2 if port else 0.25)
        my = self.cy + self.bh * (0.16 if port else 0.08)
        e = gfx.entrance(th, t, 0.0, "pop")
        with gfx.xform(canvas, mx, my, e["scale"], 0, e["alpha"]):
            gfx.mascot(canvas, th, 0, 0, size, t, self.s.get("emotion", "surprised"), self.talking(t))
        say = str(self.s.get("say", "")).upper()
        if say:
            be = gfx.entrance(th, t, 0.3, "pop")
            bw = self.bw * (0.58 if port else 0.42)
            f, lines, _ = gfx.fit_lines(lambda z: th.font("title", z), say, bw * 0.84, 3, 84 * u, 40 * u)
            bh = len(lines) * f.getSize() * 1.1 + 70 * u
            bx = self.cx + self.bw * (0.18 if port else 0.12)
            by = self.cy - self.bh * (0.24 if port else 0.2)
            with gfx.xform(canvas, bx, by + math.sin(t * 2.4) * 8 * u, be["scale"], math.sin(t * 1.7) * 2, be["alpha"]):
                rect = skia.Rect.MakeXYWH(-bw / 2, -bh / 2, bw, bh)
                tail = skia.Path()
                tail.moveTo(-bw * 0.25, bh / 2 - 4 * u)
                tail.lineTo(-bw * 0.42, bh / 2 + 80 * u)
                tail.lineTo(-bw * 0.05, bh / 2 - 4 * u)
                tail.close()
                canvas.drawPath(tail, skia.Paint(**AA, Color=th.color("card")))
                canvas.drawPath(tail, gfx.stroke_paint(th, None, None, u))
                gfx.card(canvas, th, rect, fill="card", radius=50, u=u)
                canvas.drawRect(skia.Rect.MakeXYWH(-bw * 0.25 + 4 * u, bh / 2 - 14 * u, bw * 0.2 - 8 * u, 18 * u), skia.Paint(**AA, Color=th.color("card")))
                for k, ln in enumerate(lines):
                    gfx.text(canvas, th, ln, 0, (k - (len(lines) - 1) / 2) * f.getSize() * 1.1, f, fill="primary" if th.name != "neon-space" else "accent")
        em = self.s.get("emoji")
        if em:
            ee = gfx.entrance(th, t, 0.5, "pop")
            a = t * 1.4
            with gfx.xform(canvas, mx - size * 0.28 + math.cos(a) * 30 * u, my - size * 0.72 + math.sin(a) * 20 * u, ee["scale"], math.sin(t * 3) * 12, ee["alpha"]):
                self.ic.draw(canvas, em, 0, 0, size * 0.36)


class VersusScene(Scene):
    def draw(self, canvas, t):
        u, th = self.u, self.th
        L = self.s.get("left") or {}
        Rt = self.s.get("right") or {}
        port = self.c.portrait
        sides = [(L, "primary", -1), (Rt, "secondary", 1)]
        ve0 = gfx.entrance(th, t, 0.5, "pop", 0.5)
        if ve0["alpha"] > 0:  # burst sits behind the panels
            gfx.burst(canvas, th, self.cx, self.cy, self.S * 0.62 * ve0["scale"], t, "accent", 14, 0.45)
        for k, (it, col, sgn) in enumerate(sides):
            st = 0.1 if k == 0 else min(self.wt(it.get("label"), self.dur * 0.35), self.dur * 0.45)
            e = gfx.entrance(th, t, st, "slide_up")
            if e["alpha"] <= 0:
                continue
            if port:
                w, h = self.bw * 0.92, self.bh * 0.44
                x, y = self.cx, self.cy + sgn * self.bh * 0.26
                slide = (1 - e["p"]) * sgn * self.bw
                x += slide * (1 - ease("easeOutCubic", e["p"]))
            else:
                w, h = self.bw * 0.44, self.bh * 0.86
                x, y = self.cx + sgn * self.bw * 0.26, self.cy
            with gfx.xform(canvas, x, y, 1, sgn * -2 + math.sin(t * 1.5 + k) * 1.2, e["alpha"]):
                gfx.card(canvas, th, skia.Rect.MakeXYWH(-w / 2, -h / 2, w, h), fill=col, u=u)
                isz = min(w, h) * 0.55
                b = abs(math.sin(t * 3 + k * 1.5)) * 18 * u
                ix = -w * 0.22 if port else 0
                iy = 0 if port else -h * 0.12
                self.ic.draw(canvas, it.get("emoji") or "\u2753", ix, iy - b, isz)
                lab = str(it.get("label", "")).upper()
                f = th.font("title", gfx.fit_size(th, "title", lab, (w * 0.45 if port else w * 0.9), 80 * u))
                fill = "text_on_primary" if th.name == "vintage-history" else None
                if port:
                    gfx.display_text(canvas, th, lab, w * 0.22, 0, f, fill=fill)
                else:
                    gfx.display_text(canvas, th, lab, 0, h * 0.3, f, fill=fill)
        ve = gfx.entrance(th, t, 0.5, "pop", 0.5)
        if ve["alpha"] > 0:
            with gfx.xform(canvas, self.cx, self.cy, ve["scale"] * (1 + 0.05 * math.sin(t * 6)), ve["rot"] * 3 + math.sin(t * 2) * 6, ve["alpha"]):
                canvas.drawCircle(0, 0, 105 * u, skia.Paint(**AA, Color=th.color("accent")))
                canvas.drawCircle(0, 0, 105 * u, gfx.stroke_paint(th, None, 8, u))
                gfx.text(canvas, th, "VS", 0, 0, th.font("title", 100 * u), fill="ink")


SCENE_TYPES = {
    "title": TitleScene, "counter": CounterScene, "bars": BarsScene, "globe": GlobeScene, "map": GlobeScene,
    "timeline": TimelineScene, "icon": IconScene, "process": ProcessScene, "diagram": ProcessScene,
    "scale": ScaleScene, "fact_card": FactCardScene, "quote": FactCardScene, "character": CharacterScene,
    "versus": VersusScene,
}


# ============================================================================ fix-8: real photo scene
class PhotoScene(Scene):
    """A real, openly licensed photo as a framed card: soft drop shadow, white frame, slow Ken Burns move inside the
    frame, a gentle float, the subject cut-out popping over the corner when there is one, label pill + credit."""
    kind = "data"
    _cache: dict = {}

    def _img(self):
        f = self.s.get("photo")
        if f not in PhotoScene._cache:
            img = None
            try:
                from .assets import LIB
                img = skia.Image.MakeFromEncoded(skia.Data.MakeWithCopy((LIB / f).read_bytes()))
            except Exception:
                img = None
            PhotoScene._cache[f] = img
        return PhotoScene._cache[f]

    def camera(self, t) -> dict:                      # slow push-in on the world behind the card (parallax)
        z = 1.02 + 0.05 * ease("easeInOutSine", prog(t, 0, self.dur))
        return dict(zoom=z, x=math.sin(t * 0.3 + self.i) * 10 * self.u, y=0.0, sx=0.0, sy=0.0, rot=0.0,
                    fx=self.c.W / 2, fy=self.c.H * 0.4)

    def sfx_events(self):
        return [(0.12, "whoosh")]

    def draw(self, canvas, t):
        img, u, th = self._img(), self.u, self.th
        if img is None:
            return IconScene({**self.s, "emoji": "\u2728"}, self.c, self.dur, self.words, self.text, self.i).draw(canvas, t)
        port = self.c.portrait
        cw = self.bw * (0.96 if port else 0.66)
        ch = cw * (1.2 if port else 0.62)
        ch = min(ch, self.bh * 0.92)
        cx, cy = self.cx, self.cy - (0 if port else self.bh * 0.02)
        pin = clamp(t / 0.55)
        e = easeOutBack(pin) if pin < 1 else 1.0
        alpha = clamp(t / 0.25) * clamp((self.dur - t) / 0.3 + 0.0001)
        float_y = math.sin(t * 1.1 + self.i) * 6 * u
        tilt = (-2.2 if self.i % 2 else 2.0) * (1 - 0.35 * ease("easeInOutSine", prog(t, 0, self.dur)))
        with gfx.xform(canvas, cx, cy + float_y + (1 - e) * 60 * u, 0.86 + 0.14 * e, tilt, alpha):
            r = skia.Rect.MakeXYWH(-cw / 2, -ch / 2, cw, ch)
            rad = 26 * u
            sh = skia.Paint(AntiAlias=True, Color=skia.Color(0, 0, 0, 90),
                            MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 22 * u))
            canvas.drawRRect(skia.RRect.MakeRectXY(r.makeOffset(0, 18 * u), rad, rad), sh)      # soft shadow
            canvas.drawRRect(skia.RRect.MakeRectXY(r, rad, rad), skia.Paint(AntiAlias=True, Color=skia.ColorWHITE))
            inner = r.makeInset(14 * u, 14 * u)
            canvas.save()
            canvas.clipRRect(skia.RRect.MakeRectXY(inner, rad * 0.7, rad * 0.7), True)
            # Ken Burns: slow zoom 1.0 -> 1.14 with a diagonal drift, alternating direction per scene
            k = ease("easeInOutSine", prog(t, 0, self.dur))
            zoom = 1.0 + 0.14 * k
            iw, ih = img.width(), img.height()
            scale = max(inner.width() / iw, inner.height() / ih) * zoom
            dw, dh = iw * scale, ih * scale
            dirx = 1 if self.i % 2 else -1
            ox = inner.centerX() - dw / 2 + dirx * (dw - inner.width()) * 0.5 * (k - 0.5)
            oy = inner.centerY() - dh / 2 + (dh - inner.height()) * 0.35 * (0.5 - k)
            canvas.drawImageRect(img, skia.Rect.MakeXYWH(ox, oy, dw, dh),
                                 skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear), skia.Paint(AntiAlias=True))
            # soft top light + bottom vignette for depth
            vg = skia.Paint(Shader=skia.GradientShader.MakeLinear(
                [skia.Point(0, inner.top()), skia.Point(0, inner.bottom())],
                [skia.Color(255, 255, 255, 26), skia.Color(0, 0, 0, 0), skia.Color(0, 0, 0, 70)], [0.0, 0.55, 1.0]))
            canvas.drawRect(inner, vg)
            canvas.restore()
            if self.s.get("credit"):
                f = th.font("body", 20 * u)
                gfx.text(canvas, th, f"{self.s.get('credit_prefix') or 'Photo'}: {self.s['credit']}"[:70], inner.right() - 10 * u, inner.bottom() - 18 * u, f,
                         fill=skia.Color(255, 255, 255, 220), align="right", stroke=skia.Color(0, 0, 0, 150), stroke_w=3 * u)
        cut = self.s.get("cutout")
        if cut:                                        # the subject cut-out pops out over the corner
            pc = clamp((t - 0.35) / 0.45)
            if pc > 0:
                sz = min(cw, ch) * 0.46 * (easeOutBack(pc) if pc < 1 else 1.0)
                self.ic.draw(canvas, cut, cx + cw * 0.38, cy + ch * 0.36 + float_y, sz, rot=-5 + 3 * math.sin(t))
        label = self.s.get("label")
        if label:
            self.pill(canvas, label, cx, cy - ch / 2 - (40 if port else 30) * u, t, 0.25, max_w=cw * 0.9, size=50)


SCENE_TYPES["photo"] = PhotoScene

POSE_FOR_EMOTION = {"surprised": "gasp", "scared": "gasp", "thinking": "think", "happy": "wave", "excited": "cheer"}


def character_to_story(spec: dict) -> dict:
    emo = str(spec.get("emotion") or "happy").lower()
    sp = {"type": "story", "bg": spec.get("bg"), "label": spec.get("label"),
          "characters": [{"role": spec.get("role") or "narrator", "pose": spec.get("pose") or POSE_FOR_EMOTION.get(emo, "present"),
                          "expression": emo, "say": spec.get("say", "")}],
          "camera": spec.get("camera") or "zoom_in"}
    if spec.get("emoji"):
        sp["objects"] = [{"emoji": spec["emoji"], "action": "orbit"}]
    return sp


def make_scene(spec, ctx, dur, words, text, index) -> Scene:
    t = str(spec.get("type", "icon")).lower()
    if t == "dialogue":                                   # fix-10: Story videos
        from .dialogue import DialogueScene
        return DialogueScene(spec, ctx, dur, words, text, index)
    if t in ("story", "character"):
        from .story import StoryScene
        return StoryScene(spec if t == "story" else character_to_story(spec), ctx, dur, words, text, index)
    if t in ("quiz", "reveal", "myth", "fact", "myth_fact", "rank"):
        from . import formats as F
        cls = {"quiz": F.QuizScene, "reveal": F.RevealScene, "rank": F.RankScene}.get(t, F.MythFactScene)
        if t in ("myth", "fact"):
            spec = {**spec, "verdict": t}
        return cls(spec, ctx, dur, words, text, index)
    cls = SCENE_TYPES.get(t, IconScene)
    return cls(spec, ctx, dur, words, text, index)
