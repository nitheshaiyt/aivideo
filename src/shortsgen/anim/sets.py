"""More illustrated sets (fix-6: visual relevance). Every topic gets a set that belongs to it: a gaming / arcade room
for video games, a living room for everyday life, a stadium for sport, a kitchen for food, a small-town street, an
office, a classroom (distinct from the lab), a hospital ward, a farm, a beach, a stage for music / film / TV, a server
room for computers / the internet, and a calm neutral backdrop as the default (instead of a science lab).

Same contract as world.World's built-in sets: static layers are pre-rendered once (cheap blits per frame), only a few
small details are drawn live. Palettes are deliberately soft and uncluttered so the character and props read first."""
from __future__ import annotations

import math
import random

import skia

AA = dict(AntiAlias=True)


def _rr(x, y, w, h, r):
    p = skia.Path()
    p.addRoundRect(skia.Rect.MakeXYWH(x, y, w, h), r, r)
    return p


def _rect(x, y, w, h):
    p = skia.Path()
    p.addRect(skia.Rect.MakeXYWH(x, y, w, h))
    return p


TETRO = [[(0, 0), (1, 0), (2, 0), (3, 0)], [(0, 0), (1, 0), (0, 1), (1, 1)], [(0, 0), (1, 0), (2, 0), (1, 1)],
         [(0, 0), (0, 1), (1, 1), (2, 1)], [(2, 0), (0, 1), (1, 1), (2, 1)], [(1, 0), (2, 0), (0, 1), (1, 1)],
         [(0, 0), (1, 0), (1, 1), (2, 1)]]
TCOLS = ["#4DD0E1", "#FFD54F", "#BA68C8", "#5C6BC0", "#FF8A65", "#81C784", "#E57373"]


class Sets:
    """Mixin for world.World: _build_<env>() for the extra environments."""

    # ------------------------------------------------------------- shared interior pieces
    def _wall_floor(self, floor, floor_line=None, plank=0, skirting="#00000022"):
        u, gy, H = self.u, self.gy, self.H

        def fl(c):
            c.drawRect(skia.Rect.MakeLTRB(0, gy, self.LW, H), skia.Paint(**AA, Color=self.P.col(floor)))
            if plank:
                for k in range(int(self.LW / (plank * u)) + 2):
                    c.drawLine(k * plank * u, gy, k * plank * u - 160 * u, H,
                               skia.Paint(**AA, Color=self.P.col(floor_line or floor, 0.5), StrokeWidth=3 * u))
            c.drawRect(skia.Rect.MakeLTRB(0, gy - 10 * u, self.LW, gy + 4 * u), skia.Paint(**AA, Color=self.P.col("#000000", 0.10)))
        return fl

    def _window(self, c, x, y, w, h, sky=("#9ED8FF", "#E3F5FF"), frame="#FFFFFF", skyline=False):
        u = self.u
        win = _rr(x, y, w, h, 14 * u)
        c.save()
        c.clipPath(win, True)
        c.drawPaint(skia.Paint(Shader=skia.GradientShader.MakeLinear(
            [skia.Point(x, y), skia.Point(x, y + h)], [self.P.col(sky[0]), self.P.col(sky[1])])))
        if skyline:
            rng = random.Random(4)
            bx = x
            while bx < x + w:
                bw, bh = rng.uniform(0.12, 0.22) * w, rng.uniform(0.25, 0.6) * h
                c.drawRect(skia.Rect.MakeLTRB(bx, y + h - bh, bx + bw, y + h), skia.Paint(**AA, Color=self.P.col("#A9C1DC")))
                bx += bw + 4 * u
        else:
            from .world import cloud_path
            c.drawPath(cloud_path(x + w * 0.35, y + h * 0.35, w * 0.25), skia.Paint(**AA, Color=self.P.col("#FFFFFF", 0.85)))
        c.restore()
        self.P.fill(c, win, frame, alpha=0.0, u=u)
        st = skia.Paint(**AA, Color=self.P.col(frame), Style=skia.Paint.kStroke_Style, StrokeWidth=12 * u)
        c.drawPath(win, st)
        c.drawLine(x + w / 2, y, x + w / 2, y + h, skia.Paint(**AA, Color=self.P.col(frame), StrokeWidth=8 * u))

    def _plant(self, c, x, base, h):
        u = self.u
        pot = skia.Path()
        pot.moveTo(x - h * 0.16, base - h * 0.28); pot.lineTo(x + h * 0.16, base - h * 0.28)
        pot.lineTo(x + h * 0.12, base); pot.lineTo(x - h * 0.12, base); pot.close()
        for k in range(7):
            a = math.radians(-160 + k * 23)
            lf = skia.Path()
            ex, ey = x + math.cos(a) * h * 0.42, base - h * 0.3 + math.sin(a) * h * 0.62
            lf.moveTo(x, base - h * 0.3)
            lf.quadTo((x + ex) / 2 + 20 * u, (base - h * 0.3 + ey) / 2, ex, ey)
            lf.quadTo((x + ex) / 2 - 20 * u, (base - h * 0.3 + ey) / 2, x, base - h * 0.3)
            self.P.fill(c, lf, "#5DAE6B" if k % 2 else "#4C9A5C", u=u)
        self.P.fill(c, pot, "#E07A5F", u=u)

    # ------------------------------------------------------------- neutral (default)
    def _build_neutral(self):
        """Calm, topic-agnostic backdrop: soft gradient, a few big blurred light circles, a gentle floor glow."""
        pal = self.th.pal
        top = pal.get("bg_top", "#EAF2FF") if isinstance(pal.get("bg_top"), str) and pal.get("bg_top", "").startswith("#") else "#EAF2FF"
        self.sky = ("#E9F1FB", "#F7F1EA")
        rng, u, gy, H = self.rng, self.u, self.gy, self.H

        def far(c):
            for k in range(6):
                x, y = self.X(rng.random()), rng.uniform(0.08, 0.6) * H
                r = rng.uniform(120, 300) * u
                p = skia.Paint(**AA, Color=self.P.col(rng.choice(["#FFFFFF", "#DCE8F8", "#F8E3D3", "#E3F3EA"]), 0.55))
                p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 40 * u))
                c.drawCircle(x, y, r, p)
        self.layer(0.1, far)

        def floor(c):
            c.drawRect(skia.Rect.MakeLTRB(0, gy, self.LW, H), skia.Paint(Shader=skia.GradientShader.MakeLinear(
                [skia.Point(0, gy), skia.Point(0, H)], [self.P.col("#DCE3EE"), self.P.col("#C9D3E2")])))
            c.drawOval(skia.Rect.MakeLTRB(self.SX(0.05), gy - 20 * u, self.SX(0.95), gy + 60 * u),
                       skia.Paint(**AA, Color=self.P.col("#FFFFFF", 0.35)))
        self.layer(0.85, floor)
        motes = [(rng.random(), rng.uniform(0.1, 0.65), rng.uniform(6, 14), rng.uniform(0, 6.28)) for _ in range(8)]

        def live(c, T, ox):
            p = skia.Paint(**AA)
            for fx, fy, r, ph in motes:
                p.setColor(self.P.col("#FFFFFF", 0.35 + 0.2 * math.sin(T * 0.7 + ph)))
                c.drawCircle(fx * self.LW + ox + math.sin(T * 0.2 + ph) * 30 * u, fy * H + math.cos(T * 0.25 + ph) * 20 * u, r * u, p)
        self.live.append((0.2, live))
        _ = top

    # ------------------------------------------------------------- gaming / arcade room
    def _build_arcade(self):
        self.sky = ("#2A2350", "#3E2F6B")
        rng, u, gy, H, W = self.rng, self.u, self.gy, self.H, self.W
        port = H > W
        screens = []

        def wall(c):
            for k, col in enumerate(("#FF4FA3", "#4DD0E1")):          # two soft neon strips
                y = H * (0.06 + 0.035 * k)
                p = skia.Paint(**AA, Color=self.P.col(col, 0.55), StrokeWidth=7 * u)
                p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 6 * u))
                c.drawLine(0, y, self.LW, y, p)
                c.drawLine(0, y, self.LW, y, skia.Paint(**AA, Color=self.P.col(col, 0.9), StrokeWidth=3 * u))
            # pixel-art posters
            for k in range(3):
                px, py = self.SX(0.08 + k * 0.36), H * (0.14 if port else 0.15)
                pw, ph = 150 * u, 200 * u
                self.P.fill(c, _rr(px, py, pw, ph, 8 * u), "#1C1838", u=u)
                cell = pw / 10
                shape = TETRO[(k * 3) % 7]
                for (gx, gy_) in shape:
                    c.drawRect(skia.Rect.MakeXYWH(px + (3 + gx) * cell, py + (4 + gy_) * cell, cell - 2 * u, cell - 2 * u),
                               skia.Paint(**AA, Color=self.P.col(TCOLS[(k * 2) % 7])))
        self.layer(0.2, wall)

        def cabinets(c):
            n = int(self.LW / (330 * u)) + 1
            for k in range(n):
                x = k * 330 * u + 40 * u
                w, h = 210 * u, (0.34 if port else 0.5) * H
                y = gy - h
                body = skia.Path()
                body.moveTo(x, gy); body.lineTo(x, y + h * 0.12); body.lineTo(x + w * 0.1, y); body.lineTo(x + w * 0.9, y)
                body.lineTo(x + w, y + h * 0.12); body.lineTo(x + w, gy); body.close()
                self.P.fill(c, body, ["#5B3FA0", "#2F6FB0", "#B0407A"][k % 3], u=u)
                c.drawRect(skia.Rect.MakeXYWH(x + w * 0.12, y + h * 0.04, w * 0.76, h * 0.08), skia.Paint(**AA, Color=self.P.col("#FFE082")))
                sx, sy, sw, sh = x + w * 0.15, y + h * 0.17, w * 0.7, h * 0.3
                self.P.fill(c, _rr(sx, sy, sw, sh, 10 * u), "#0E0C1F", u=u)
                screens.append((sx, sy, sw, sh, k))
                cp = skia.Path(); cp.moveTo(x, y + h * 0.55); cp.lineTo(x + w, y + h * 0.55); cp.lineTo(x + w * 1.05, y + h * 0.63)
                cp.lineTo(x - w * 0.05, y + h * 0.63); cp.close()
                self.P.fill(c, cp, "#3A2B66", u=u)
                c.drawCircle(x + w * 0.3, y + h * 0.57, 9 * u, skia.Paint(**AA, Color=self.P.col("#FF5252")))
                c.drawCircle(x + w * 0.62, y + h * 0.58, 8 * u, skia.Paint(**AA, Color=self.P.col("#FFD54F")))
                c.drawCircle(x + w * 0.74, y + h * 0.58, 8 * u, skia.Paint(**AA, Color=self.P.col("#4DD0E1")))
        self.layer(0.45, cabinets)

        def floor(c):
            c.drawRect(skia.Rect.MakeLTRB(0, gy, self.LW, H), skia.Paint(**AA, Color=self.P.col("#231C40")))
            for k in range(int(self.LW / (70 * u)) + 2):
                for j in range(8):
                    if (k + j) % 2 == 0:
                        c.drawRect(skia.Rect.MakeXYWH(k * 70 * u, gy + j * 60 * u, 70 * u, 60 * u),
                                   skia.Paint(**AA, Color=self.P.col("#2C2450")))
        self.layer(0.85, floor)

        def live(c, T, ox):            # slow falling blocks on every screen + a soft screen glow
            for (sx, sy, sw, sh, k) in screens:
                x0 = sx + ox
                cell = sw / 8
                c.save()
                c.clipRect(skia.Rect.MakeXYWH(x0, sy, sw, sh))
                c.drawRect(skia.Rect.MakeXYWH(x0, sy + sh - cell * 2, sw, cell * 2), skia.Paint(**AA, Color=self.P.col("#3949AB", 0.8)))
                shape = TETRO[k % 7]
                fall = ((T * 0.35 + k * 0.37) % 1.0) * (sh - cell * 2)
                for (gx, gy_) in shape:
                    c.drawRect(skia.Rect.MakeXYWH(x0 + (2 + gx) * cell, sy + fall + gy_ * cell - cell, cell - 2 * u, cell - 2 * u),
                               skia.Paint(**AA, Color=self.P.col(TCOLS[k % 7])))
                c.restore()
                c.drawRect(skia.Rect.MakeXYWH(x0, sy, sw, sh), skia.Paint(**AA, Color=self.P.col("#80DEEA", 0.06 + 0.03 * math.sin(T * 2 + k))))
        self.live.append((0.45, live))

    # ------------------------------------------------------------- home / living room
    def _build_home(self):
        self.sky = ("#F4E6D4", "#EAD6BF")
        rng, u, gy, H, W = self.rng, self.u, self.gy, self.H, self.W
        port = H > W

        def wall(c):
            for k in range(int(self.LW / (60 * u)) + 1):     # soft wallpaper stripes
                c.drawRect(skia.Rect.MakeXYWH(k * 60 * u, 0, 22 * u, gy), skia.Paint(**AA, Color=self.P.col("#E9D6BE", 0.55)))
            c.drawRect(skia.Rect.MakeLTRB(0, gy - (0.12 if port else 0.17) * H, self.LW, gy), skia.Paint(**AA, Color=self.P.col("#D9BFA0")))
            ww, wh = (300 if port else 340) * u, (360 if port else 330) * u
            self._window(c, self.SX(0.62), H * 0.1, ww, wh)
            for side in (0, 1):                                # curtains
                cx = self.SX(0.62) + (-40 * u if side == 0 else ww - 10 * u)
                self.P.fill(c, _rr(cx, H * 0.08, 50 * u, wh + 70 * u, 20 * u), "#C9705A", u=u)
            for k, col in enumerate(("#8FB8DE", "#F2C14E")):    # framed pictures
                fx, fy = self.SX(0.08 + k * 0.2), H * (0.16 + 0.04 * k)
                self.P.fill(c, _rr(fx, fy, 120 * u, 90 * u, 6 * u), "#FFFFFF", u=u)
                c.drawRect(skia.Rect.MakeXYWH(fx + 12 * u, fy + 12 * u, 96 * u, 66 * u), skia.Paint(**AA, Color=self.P.col(col)))
        self.layer(0.2, wall)

        def furniture(c):
            sx, sw = self.SX(0.02), (520 if port else 600) * u
            sh = (0.13 if port else 0.2) * H
            self.P.fill(c, _rr(sx, gy - sh, sw, sh * 0.6, 30 * u), "#5C7FA3", u=u)                 # sofa back
            self.P.fill(c, _rr(sx - 20 * u, gy - sh * 0.55, sw + 40 * u, sh * 0.45, 24 * u), "#6D90B5", u=u)
            for k in range(2):
                self.P.fill(c, _rr(sx + 30 * u + k * sw * 0.48, gy - sh * 0.85, sw * 0.4, sh * 0.32, 20 * u), "#F2C14E" if k else "#E07A5F", u=u)
            lx = self.SX(0.95)
            c.drawLine(lx, gy, lx, gy - (0.3 if port else 0.42) * H, skia.Paint(**AA, Color=self.P.col("#6D5B4B"), StrokeWidth=8 * u))
            shade = skia.Path(); top = gy - (0.3 if port else 0.42) * H
            shade.moveTo(lx - 50 * u, top); shade.lineTo(lx + 50 * u, top); shade.lineTo(lx + 80 * u, top + 90 * u); shade.lineTo(lx - 80 * u, top + 90 * u); shade.close()
            glow = skia.Paint(**AA, Color=self.P.col("#FFF1C1", 0.45)); glow.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 40 * u))
            c.drawCircle(lx, top + 100 * u, 120 * u, glow)
            self.P.fill(c, shade, "#FFE7A8", u=u)
            self._plant(c, self.SX(0.45), gy, (0.16 if port else 0.24) * H)
        self.layer(0.45, furniture)
        self.layer(0.85, self._rug_floor("#C9A27E", "#B88F6A", "#8FB8DE"))

    def _rug_floor(self, floor, line, rug):
        base = self._wall_floor(floor, line, plank=140)
        u, gy, H = self.u, self.gy, self.H

        def fl(c):
            base(c)
            c.drawOval(skia.Rect.MakeLTRB(self.SX(0.12), gy + 30 * u, self.SX(0.88), min(H, gy + 230 * u)),
                       skia.Paint(**AA, Color=self.P.col(rug, 0.8)))
        return fl

    # ------------------------------------------------------------- stadium / sports
    def _build_stadium(self):
        self.sky = ("#4F8FE0", "#BFE3FF")
        rng, u, gy, H, W = self.rng, self.u, self.gy, self.H, self.W
        top = gy - (0.2 if H > W else 0.3) * H
        crowd = []

        def stands(c):
            c.drawRect(skia.Rect.MakeLTRB(0, top, self.LW, gy), skia.Paint(**AA, Color=self.P.col("#3B4A6B")))
            rows = 7
            for r in range(rows):
                y = top + (gy - top) * r / rows
                c.drawRect(skia.Rect.MakeLTRB(0, y, self.LW, y + 4 * u), skia.Paint(**AA, Color=self.P.col("#2C3854")))
                x = rng.uniform(0, 20) * u
                while x < self.LW:
                    col = rng.choice(["#F6C9A7", "#E3A87F", "#8D5A3B", "#FFD54F", "#E57373", "#64B5F6", "#FFFFFF"])
                    c.drawCircle(x, y + (gy - top) / rows * 0.5, 9 * u, skia.Paint(**AA, Color=self.P.col(col, 0.85)))
                    if rng.random() < 0.04:
                        crowd.append((x, y + (gy - top) / rows * 0.5))
                    x += rng.uniform(22, 34) * u
            for fx in (0.1, 0.9):                                   # floodlight towers
                x = self.SX(fx)
                c.drawLine(x, top, x, top - 0.16 * H, skia.Paint(**AA, Color=self.P.col("#8A96A8"), StrokeWidth=10 * u))
                self.P.fill(c, _rr(x - 60 * u, top - 0.16 * H - 50 * u, 120 * u, 50 * u, 8 * u), "#ECEFF1", u=u)
                g = skia.Paint(**AA, Color=self.P.col("#FFFDE7", 0.55)); g.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 30 * u))
                c.drawCircle(x, top - 0.16 * H - 25 * u, 80 * u, g)
        self.layer(0.25, stands)

        def pitch(c):
            c.drawRect(skia.Rect.MakeLTRB(0, gy, self.LW, H), skia.Paint(**AA, Color=self.P.col("#4CAF50")))
            for k in range(int(self.LW / (160 * u)) + 2):
                if k % 2:
                    p = skia.Path(); x = k * 160 * u
                    p.moveTo(x, gy); p.lineTo(x + 160 * u, gy); p.lineTo(x + 60 * u, H); p.lineTo(x - 100 * u, H); p.close()
                    c.drawPath(p, skia.Paint(**AA, Color=self.P.col("#43A047")))
            wl = skia.Paint(**AA, Color=self.P.col("#FFFFFF", 0.85), Style=skia.Paint.kStroke_Style, StrokeWidth=6 * u)
            c.drawLine(0, gy + 40 * u, self.LW, gy + 40 * u, wl)
            c.drawOval(skia.Rect.MakeLTRB(self.SX(0.3), gy + 70 * u, self.SX(0.7), gy + 220 * u), wl)
            c.drawRect(skia.Rect.MakeLTRB(0, gy - 26 * u, self.LW, gy), skia.Paint(**AA, Color=self.P.col("#1E88E5")))
        self.layer(0.85, pitch)

        def live(c, T, ox):          # a few fans wave flags in slow rhythm
            for k, (x, y) in enumerate(crowd[:24]):
                s = math.sin(T * 2.2 + k)
                if s > 0.2:
                    c.drawCircle(x + ox, y - 14 * u * s, 8 * u, skia.Paint(**AA, Color=self.P.col(TCOLS[k % 7], 0.9)))
        self.live.append((0.25, live))

    # ------------------------------------------------------------- kitchen / food
    def _build_kitchen(self):
        self.sky = ("#E7F3EE", "#D8ECE4")
        rng, u, gy, H, W = self.rng, self.u, self.gy, self.H, self.W
        port = H > W
        ctop = gy - (0.13 if port else 0.2) * H
        pots = []

        def wall(c):
            t = 54 * u
            for k in range(int(self.LW / t) + 1):
                c.drawLine(k * t, ctop - 0.12 * H, k * t, ctop, skia.Paint(**AA, Color=self.P.col("#C6DED4"), StrokeWidth=2 * u))
            for j in range(int(0.12 * H / t) + 1):
                y = ctop - j * t
                c.drawLine(0, y, self.LW, y, skia.Paint(**AA, Color=self.P.col("#C6DED4"), StrokeWidth=2 * u))
            k = 0
            x = self.SX(-0.1)
            while x < self.LW:                                   # upper cabinets
                self.P.fill(c, _rr(x, H * 0.05, 200 * u, (0.15 if port else 0.24) * H, 10 * u), "#F7F3EA", u=u)
                c.drawCircle(x + 180 * u, H * 0.05 + (0.13 if port else 0.21) * H, 6 * u, skia.Paint(**AA, Color=self.P.col("#9E9E9E")))
                x += 220 * u
                k += 1
            for k in range(3):                                    # hanging pans
                px = self.SX(0.55 + k * 0.12)
                c.drawLine(px, ctop - 0.13 * H, px, ctop - 0.09 * H, skia.Paint(**AA, Color=self.P.col("#8D6E63"), StrokeWidth=4 * u))
                c.drawCircle(px, ctop - 0.09 * H + 40 * u, 40 * u - k * 6 * u, skia.Paint(**AA, Color=self.P.col(["#B87333", "#607D8B", "#B87333"][k])))
        self.layer(0.2, wall)

        def counter(c):
            c.drawRect(skia.Rect.MakeLTRB(0, ctop, self.LW, gy), skia.Paint(**AA, Color=self.P.col("#86B3A0")))
            for k in range(int(self.LW / (200 * u)) + 1):
                c.drawRect(skia.Rect.MakeXYWH(k * 200 * u + 8 * u, ctop + 30 * u, 184 * u, gy - ctop - 40 * u),
                           skia.Paint(**AA, Color=self.P.col("#7AA894")))
            c.drawRect(skia.Rect.MakeLTRB(0, ctop - 16 * u, self.LW, ctop + 8 * u), skia.Paint(**AA, Color=self.P.col("#F2EDE4")))
            sx = self.SX(0.7)                                     # stove + pot with steam (live)
            self.P.fill(c, _rr(sx - 80 * u, ctop - 70 * u, 160 * u, 60 * u, 12 * u), "#E57373", u=u)
            pots.append((sx, ctop - 70 * u))
            self.P.fill(c, _rr(self.SX(0.2), ctop - 40 * u, 140 * u, 28 * u, 10 * u), "#D7A86E", u=u)   # cutting board
            for k, col in enumerate(("#FF7043", "#66BB6A", "#FFCA28")):
                c.drawCircle(self.SX(0.2) + 30 * u + k * 40 * u, ctop - 52 * u, 16 * u, skia.Paint(**AA, Color=self.P.col(col)))
        self.layer(0.45, counter)

        def floor(c):
            c.drawRect(skia.Rect.MakeLTRB(0, gy, self.LW, H), skia.Paint(**AA, Color=self.P.col("#ECE6DA")))
            s = 70 * u
            for k in range(int(self.LW / s) + 2):
                for j in range(int((H - gy) / s) + 1):
                    if (k + j) % 2 == 0:
                        c.drawRect(skia.Rect.MakeXYWH(k * s, gy + j * s, s, s), skia.Paint(**AA, Color=self.P.col("#D9D1C2")))
        self.layer(0.85, floor)

        def steam(c, T, ox):
            for (x, y) in pots:
                for k in range(4):
                    ph = (T * 0.35 + k / 4) % 1
                    c.drawCircle(x + ox + math.sin(ph * 5 + k) * 18 * u, y - ph * 150 * u, (14 + ph * 24) * u,
                                 skia.Paint(**AA, Color=self.P.col("#FFFFFF", 0.5 * (1 - ph))))
        self.live.append((0.45, steam))

    # ------------------------------------------------------------- street / small town
    def _build_street(self):
        self.sky = ("#8CCBF5", "#FCE9D2")
        self._sun(self.W * 0.8, self.H * 0.12, 70 * self.u, "#FFD36E")
        rng, u, gy, H, W = self.rng, self.u, self.gy, self.H, self.W
        self._clouds_live(3, 0.05, 0.2, depth=0.12)
        from .world import round_tree

        def houses(c):
            x = -30 * u
            cols = ["#F4A261", "#E9C46A", "#90BE6D", "#8AB6D6", "#E5989B", "#B5838D"]
            while x < self.LW:
                w = rng.uniform(190, 260) * u
                h = rng.uniform(0.14, 0.24) * H
                col = rng.choice(cols)
                self.P.fill(c, _rect(x, gy - h, w, h + 4), col, u=u)
                roof = skia.Path(); roof.moveTo(x - 12 * u, gy - h); roof.lineTo(x + w / 2, gy - h - 70 * u); roof.lineTo(x + w + 12 * u, gy - h); roof.close()
                self.P.fill(c, roof, "#8D5A4B", u=u)
                aw = skia.Path(); ay = gy - h * 0.42
                aw.moveTo(x + 14 * u, ay); aw.lineTo(x + w - 14 * u, ay); aw.lineTo(x + w - 4 * u, ay + 34 * u); aw.lineTo(x + 4 * u, ay + 34 * u); aw.close()
                c.save(); c.clipPath(aw, True)
                for k in range(12):
                    c.drawRect(skia.Rect.MakeXYWH(x + k * 26 * u, ay, 13 * u, 40 * u), skia.Paint(**AA, Color=self.P.col("#FFFFFF", 0.85)))
                c.restore()
                c.drawPath(aw, skia.Paint(**AA, Color=self.P.col("#E76F51", 0.55)))
                for wx in (0.18, 0.62):
                    self.P.fill(c, _rr(x + w * wx, gy - h * 0.85, w * 0.22, h * 0.26, 6 * u), "#FFF6D5", u=u)
                self.P.fill(c, _rr(x + w * 0.4, gy - h * 0.3, w * 0.2, h * 0.3, 6 * u), "#6D4C41", u=u)
                x += w + rng.uniform(10, 40) * u
        self.layer(0.4, houses)

        def near(c):
            c.drawRect(skia.Rect.MakeLTRB(0, gy, self.LW, gy + 60 * u), skia.Paint(**AA, Color=self.P.col("#C9C3B8")))
            c.drawRect(skia.Rect.MakeLTRB(0, gy + 60 * u, self.LW, self.H), skia.Paint(**AA, Color=self.P.col("#6E7380")))
            for k in range(int(self.LW / (180 * u)) + 1):
                c.drawRect(skia.Rect.MakeXYWH(k * 180 * u, gy + 150 * u, 90 * u, 10 * u), skia.Paint(**AA, Color=self.P.col("#F5F5F5", 0.8)))
            for k in range(int(self.LW / (420 * u)) + 1):
                x = k * 420 * u + 120 * u
                c.drawLine(x, gy + 20 * u, x, gy - 0.22 * H, skia.Paint(**AA, Color=self.P.col("#37474F"), StrokeWidth=9 * u))
                c.drawCircle(x, gy - 0.22 * H, 20 * u, skia.Paint(**AA, Color=self.P.col("#FFF3B0")))
                t, cr = round_tree(x + 210 * u, gy + 10 * u, 150 * u, rng)
                self.P.fill(c, t, "#8D5A3B", u=u)
                self.P.fill(c, cr, "#6CBF6A", u=u)
        self.layer(0.85, near)

    # ------------------------------------------------------------- office
    def _build_office(self):
        self.sky = ("#EEF2F7", "#E0E7F0")
        rng, u, gy, H, W = self.rng, self.u, self.gy, self.H, self.W
        port = H > W
        mons = []

        def wall(c):
            self._window(c, self.SX(0.04), H * 0.08, (420 if port else 560) * u, (0.22 if port else 0.36) * H, skyline=True)
            bx = self.SX(0.6)
            self.P.fill(c, _rr(bx, H * 0.1, 300 * u, 200 * u, 10 * u), "#FFFFFF", u=u)          # whiteboard + chart
            pts = [(0, 0.8), (0.25, 0.6), (0.5, 0.65), (0.75, 0.35), (1.0, 0.2)]
            path = skia.Path(); path.moveTo(bx + 30 * u + pts[0][0] * 240 * u, H * 0.1 + pts[0][1] * 170 * u)
            for px, py in pts[1:]:
                path.lineTo(bx + 30 * u + px * 240 * u, H * 0.1 + py * 170 * u)
            c.drawPath(path, skia.Paint(**AA, Color=self.P.col("#43A047"), Style=skia.Paint.kStroke_Style, StrokeWidth=7 * u,
                                        StrokeCap=skia.Paint.kRound_Cap, StrokeJoin=skia.Paint.kRound_Join))
        self.layer(0.2, wall)

        def desks(c):
            n = int(self.LW / (520 * u)) + 1
            for k in range(n):
                x = k * 520 * u + 60 * u
                dh = (0.1 if port else 0.15) * H
                self.P.fill(c, _rr(x, gy - dh, 360 * u, 20 * u, 6 * u), "#B08968", u=u)
                for lx in (x + 16 * u, x + 330 * u):
                    c.drawRect(skia.Rect.MakeXYWH(lx, gy - dh + 20 * u, 14 * u, dh - 20 * u), skia.Paint(**AA, Color=self.P.col("#7F5539")))
                mx, my = x + 110 * u, gy - dh - 130 * u
                self.P.fill(c, _rr(mx, my, 150 * u, 100 * u, 8 * u), "#37474F", u=u)
                c.drawRect(skia.Rect.MakeXYWH(mx + 70 * u, my + 100 * u, 10 * u, 30 * u), skia.Paint(**AA, Color=self.P.col("#37474F")))
                mons.append((mx + 10 * u, my + 10 * u, 130 * u, 80 * u, k))
            self._plant(c, self.SX(0.97), gy, (0.15 if port else 0.24) * H)
        self.layer(0.45, desks)
        self.layer(0.85, self._wall_floor("#B7C3D0", "#A9B6C4"))

        def live(c, T, ox):
            for (x, y, w, h, k) in mons:
                c.drawRect(skia.Rect.MakeXYWH(x + ox, y, w, h), skia.Paint(**AA, Color=self.P.col("#90CAF9")))
                for j in range(3):
                    lw = w * (0.4 + 0.4 * (0.5 + 0.5 * math.sin(T * 0.8 + j + k)))
                    c.drawRect(skia.Rect.MakeXYWH(x + ox + 10 * u, y + 14 * u + j * 20 * u, lw - 20 * u, 8 * u),
                               skia.Paint(**AA, Color=self.P.col("#FFFFFF", 0.85)))
        self.live.append((0.45, live))

    # ------------------------------------------------------------- classroom
    def _build_classroom(self):
        self.sky = ("#FFF4D6", "#F5E6BF")
        rng, u, gy, H, W = self.rng, self.u, self.gy, self.H, self.W
        port = H > W
        clock = []

        def wall(c):
            bx, by = self.SX(0.18), H * (0.1 if port else 0.08)
            bw, bh = (560 if port else 820) * u, (0.17 if port else 0.32) * H
            self.P.fill(c, _rr(bx - 16 * u, by - 16 * u, bw + 32 * u, bh + 32 * u, 10 * u), "#A47148", u=u)
            c.drawRect(skia.Rect.MakeXYWH(bx, by, bw, bh), skia.Paint(**AA, Color=self.P.col("#2F5D50")))
            chalk = skia.Paint(**AA, Color=self.P.col("#FFFFFF", 0.75), Style=skia.Paint.kStroke_Style, StrokeWidth=5 * u,
                               StrokeCap=skia.Paint.kRound_Cap)
            for k in range(3):                                  # handwriting-like squiggles (no real letters)
                p = skia.Path(); y = by + 50 * u + k * 60 * u
                p.moveTo(bx + 40 * u, y)
                for j in range(1, 14):
                    p.lineTo(bx + 40 * u + j * 24 * u, y + (8 if j % 2 else -8) * u)
                c.drawPath(p, chalk)
            c.drawCircle(bx + bw - 110 * u, by + bh * 0.5, 60 * u, chalk)
            for k in range(int(self.LW / (80 * u))):            # bunting
                x = k * 80 * u
                tri = skia.Path(); tri.moveTo(x, H * 0.035); tri.lineTo(x + 60 * u, H * 0.035); tri.lineTo(x + 30 * u, H * 0.035 + 50 * u); tri.close()
                c.drawPath(tri, skia.Paint(**AA, Color=self.P.col(TCOLS[k % 7], 0.9)))
            cx, cy = self.SX(0.88), H * 0.12
            self.P.fill(c, _rr(cx - 55 * u, cy - 55 * u, 110 * u, 110 * u, 55 * u), "#FFFFFF", u=u)
            clock.append((cx, cy))
        self.layer(0.2, wall)

        def desks(c):
            for k in range(int(self.LW / (300 * u)) + 1):
                x = k * 300 * u + 30 * u
                dh = (0.07 if port else 0.11) * H
                self.P.fill(c, _rr(x, gy - dh, 200 * u, 18 * u, 6 * u), "#E3B23C", u=u)
                for lx in (x + 14 * u, x + 172 * u):
                    c.drawRect(skia.Rect.MakeXYWH(lx, gy - dh + 18 * u, 12 * u, dh - 18 * u), skia.Paint(**AA, Color=self.P.col("#607D8B")))
                self.P.fill(c, _rr(x + 40 * u, gy - dh - 34 * u, 60 * u, 34 * u, 4 * u), ["#E57373", "#64B5F6", "#81C784"][k % 3], u=u)
        self.layer(0.45, desks)
        self.layer(0.85, self._wall_floor("#C8A27A", "#B88F66", plank=120))

        def live(c, T, ox):
            for (x, y) in clock:
                x += ox
                for L, sp, w in ((38, 0.5, 6), (26, 0.04, 8)):
                    a = T * sp * math.tau / 6 - math.pi / 2
                    c.drawLine(x, y, x + math.cos(a) * L * u, y + math.sin(a) * L * u,
                               skia.Paint(**AA, Color=self.P.col("#37474F"), StrokeWidth=w * u, StrokeCap=skia.Paint.kRound_Cap))
        self.live.append((0.2, live))

    # ------------------------------------------------------------- hospital / clinic
    def _build_hospital(self):
        self.sky = ("#EAF6F7", "#D7EDEF")
        rng, u, gy, H, W = self.rng, self.u, self.gy, self.H, self.W
        port = H > W
        mon = []

        def wall(c):
            c.drawRect(skia.Rect.MakeLTRB(0, gy - 0.08 * H, self.LW, gy), skia.Paint(**AA, Color=self.P.col("#BFE0E3")))
            cx, cy = self.SX(0.12), H * 0.13
            for (x, y, w, h) in ((cx - 18 * u, cy - 55 * u, 36 * u, 110 * u), (cx - 55 * u, cy - 18 * u, 110 * u, 36 * u)):
                c.drawRect(skia.Rect.MakeXYWH(x, y, w, h), skia.Paint(**AA, Color=self.P.col("#E57373")))
            c.drawLine(self.SX(0.35), H * 0.06, self.SX(1.05), H * 0.06, skia.Paint(**AA, Color=self.P.col("#90A4AE"), StrokeWidth=6 * u))
            for k in range(6):                                   # curtain folds
                self.P.fill(c, _rr(self.SX(0.78) + k * 36 * u, H * 0.06, 40 * u, (0.4 if port else 0.6) * H, 18 * u),
                            "#A5D6D9" if k % 2 else "#B9E2E4", edge=False, u=u)
            mx, my = self.SX(0.52), H * (0.16 if port else 0.14)
            self.P.fill(c, _rr(mx, my, 200 * u, 130 * u, 12 * u), "#263238", u=u)
            mon.append((mx + 12 * u, my + 12 * u, 176 * u, 106 * u))
        self.layer(0.2, wall)

        def bed(c):
            bx, bw = self.SX(0.5), 460 * u
            bh = (0.09 if port else 0.14) * H
            self.P.fill(c, _rr(bx, gy - bh, bw, bh * 0.45, 14 * u), "#FFFFFF", u=u)
            self.P.fill(c, _rr(bx + 10 * u, gy - bh - 26 * u, 120 * u, 40 * u, 18 * u), "#E3F2FD", u=u)
            self.P.fill(c, _rr(bx + 130 * u, gy - bh - 6 * u, bw - 140 * u, 30 * u, 12 * u), "#80CBC4", u=u)
            for lx in (bx + 20 * u, bx + bw - 34 * u):
                c.drawRect(skia.Rect.MakeXYWH(lx, gy - bh * 0.55, 14 * u, bh * 0.55), skia.Paint(**AA, Color=self.P.col("#90A4AE")))
        self.layer(0.45, bed)
        self.layer(0.85, self._wall_floor("#DDE7E9", "#CCD9DC"))

        def live(c, T, ox):           # calm heartbeat line
            for (x, y, w, h) in mon:
                p = skia.Path()
                x0 = x + ox
                for j in range(41):
                    f = j / 40
                    ph = (f * 2 - T * 0.6) % 1
                    yy = y + h * 0.55 - (h * 0.35 if 0.48 < ph < 0.52 else (h * 0.1 if 0.44 < ph < 0.48 else 0))
                    (p.moveTo if j == 0 else p.lineTo)(x0 + f * w, yy)
                c.drawPath(p, skia.Paint(**AA, Color=self.P.col("#69F0AE"), Style=skia.Paint.kStroke_Style, StrokeWidth=4 * u))
        self.live.append((0.2, live))

    # ------------------------------------------------------------- farm / countryside
    def _build_farm(self):
        self.sky = ("#7EC8F5", "#E4F6FF")
        self._sun(self.W * 0.2, self.H * 0.12, 80 * self.u)
        rng, u, gy, H, W = self.rng, self.u, self.gy, self.H, self.W
        self._clouds_live(4, 0.05, 0.25, depth=0.12)
        from .world import wave_path

        def far(c):
            self.P.fill(c, wave_path(0, self.LW, gy - 0.12 * H, 30 * u, rng, H), "#A7D387", edge=False, u=u)
            self.P.fill(c, wave_path(0, self.LW, gy - 0.06 * H, 20 * u, rng, H), "#C9DE8A", edge=False, u=u)
            for k in range(14):                                 # crop rows
                y = gy - 0.05 * H + k * 9 * u
                c.drawLine(0, y, self.LW, y, skia.Paint(**AA, Color=self.P.col("#B2C96F", 0.6), StrokeWidth=3 * u))
        self.layer(0.15, far)

        def barn(c):
            bx, bw, bh = self.SX(0.66), 300 * u, 0.15 * H
            body = skia.Path(); body.moveTo(bx, gy); body.lineTo(bx, gy - bh); body.lineTo(bx + bw / 2, gy - bh - 110 * u)
            body.lineTo(bx + bw, gy - bh); body.lineTo(bx + bw, gy); body.close()
            self.P.fill(c, body, "#C0392B", u=u)
            self.P.fill(c, _rect(bx + bw * 0.33, gy - bh * 0.6, bw * 0.34, bh * 0.6), "#F5E6CA", u=u)
            wl = skia.Paint(**AA, Color=self.P.col("#C0392B"), StrokeWidth=8 * u)
            c.drawLine(bx + bw * 0.33, gy - bh * 0.6, bx + bw * 0.67, gy, wl)
            c.drawLine(bx + bw * 0.67, gy - bh * 0.6, bx + bw * 0.33, gy, wl)
            self.P.fill(c, _rr(bx + bw + 20 * u, gy - bh - 60 * u, 90 * u, bh + 60 * u, 40 * u), "#B0BEC5", u=u)
            for k in range(int(self.LW / (60 * u)) + 1):         # fence
                x = k * 60 * u
                c.drawRect(skia.Rect.MakeXYWH(x, gy - 70 * u, 12 * u, 70 * u), skia.Paint(**AA, Color=self.P.col("#F5F5F5")))
            for y in (gy - 55 * u, gy - 25 * u):
                c.drawRect(skia.Rect.MakeLTRB(0, y, self.LW, y + 9 * u), skia.Paint(**AA, Color=self.P.col("#F5F5F5")))
        self.layer(0.45, barn)

        def near(c):
            self._ground(c, "#7CC45E", "#6DB352", 5)
            for k in range(10):
                c.drawCircle(self.X(rng.random()), gy + rng.uniform(30, 140) * u, rng.uniform(5, 9) * u,
                             skia.Paint(**AA, Color=self.P.col(rng.choice(["#FFFFFF", "#FFE066", "#FF8FAB"]))))
        self.layer(0.85, near)

    # ------------------------------------------------------------- beach / seaside (above water)
    def _build_beach(self):
        self.sky = ("#55C3F0", "#E2F6FF")
        self._sun(self.W * 0.78, self.H * 0.12, 85 * self.u)
        rng, u, gy, H, W = self.rng, self.u, self.gy, self.H, self.W
        sea_y = gy - (0.1 if H > W else 0.15) * H
        self._clouds_live(3, 0.04, 0.2, depth=0.1)

        def sea(c):
            c.drawRect(skia.Rect.MakeLTRB(0, sea_y, self.LW, gy), skia.Paint(Shader=skia.GradientShader.MakeLinear(
                [skia.Point(0, sea_y), skia.Point(0, gy)], [self.P.col("#2F9FD8"), self.P.col("#6FD3E8")])))
        self.layer(0.15, sea)
        from .world import palm_tree

        def sand(c):
            from .world import wave_path
            self.P.fill(c, wave_path(0, self.LW, gy, 8 * u, rng, H), "#F3DDA6", u=u)
            for k in range(2):
                x = self.SX(0.08 + k * 0.84)
                trunk, fronds = palm_tree(x, gy + 10 * u, (0.3 if H > W else 0.45) * H, (-1 if k else 1) * 0.18, rng)
                self.P.fill(c, trunk, "#9C6B3F", u=u)
                self.P.fill(c, fronds, "#3FA34D", u=u)
            ux = self.SX(0.62)
            c.drawLine(ux, gy + 30 * u, ux - 30 * u, gy - 0.15 * H, skia.Paint(**AA, Color=self.P.col("#FFFFFF"), StrokeWidth=7 * u))
            um = skia.Path(); top = gy - 0.15 * H
            um.addArc(skia.Rect.MakeLTRB(ux - 30 * u - 150 * u, top - 70 * u, ux - 30 * u + 150 * u, top + 70 * u), 180, 180); um.close()
            self.P.fill(c, um, "#FF6F61", u=u)
        self.layer(0.85, sand)

        def waves(c, T, ox):
            for k in range(3):
                y = sea_y + (gy - sea_y) * (0.25 + 0.25 * k)
                p = skia.Path()
                for j in range(30):
                    x = j / 29 * self.W
                    yy = y + math.sin(x / (90 * u) + T * (0.8 + 0.2 * k) + k) * 5 * u
                    (p.moveTo if j == 0 else p.lineTo)(x, yy)
                c.drawPath(p, skia.Paint(**AA, Color=self.P.col("#FFFFFF", 0.45), Style=skia.Paint.kStroke_Style, StrokeWidth=4 * u))
        self.live.append((0.0, waves))

    # ------------------------------------------------------------- stage / studio (music, film, TV, celebrities)
    def _build_studio(self):
        self.sky = ("#211C33", "#342A4D")
        rng, u, gy, H, W = self.rng, self.u, self.gy, self.H, self.W

        def back(c):
            for side in (0, 1):
                for k in range(7):
                    x = (self.SX(-0.05) + k * 34 * u) if side == 0 else (self.SX(1.05) - (k + 1) * 34 * u)
                    self.P.fill(c, _rr(x, 0, 40 * u, gy, 18 * u), "#8E2C48" if k % 2 else "#A3354F", edge=False, u=u)
            c.drawRect(skia.Rect.MakeLTRB(0, 0, self.LW, 70 * u), skia.Paint(**AA, Color=self.P.col("#7A2540")))
        self.layer(0.2, back)

        def stage(c):
            c.drawRect(skia.Rect.MakeLTRB(0, gy, self.LW, H), skia.Paint(**AA, Color=self.P.col("#8A5A3C")))
            for k in range(int(self.LW / (120 * u)) + 2):
                c.drawLine(k * 120 * u, gy, k * 120 * u, H, skia.Paint(**AA, Color=self.P.col("#74492F"), StrokeWidth=3 * u))
            c.drawRect(skia.Rect.MakeLTRB(0, gy, self.LW, gy + 14 * u), skia.Paint(**AA, Color=self.P.col("#5E3A25")))
        self.layer(0.85, stage)

        def lights(c, T, ox):          # two slow, soft spotlights
            for k in range(2):
                x = self.W * (0.3 + 0.4 * k) + math.sin(T * 0.35 + k * 2) * 60 * u
                p = skia.Path()
                p.moveTo(x - 30 * u, 0); p.lineTo(x + 30 * u, 0); p.lineTo(x + 220 * u, gy + 40 * u); p.lineTo(x - 220 * u, gy + 40 * u); p.close()
                c.drawPath(p, skia.Paint(**AA, Color=self.P.col("#FFF4C9", 0.10)))
                c.drawOval(skia.Rect.MakeLTRB(x - 220 * u, gy - 10 * u, x + 220 * u, gy + 70 * u), skia.Paint(**AA, Color=self.P.col("#FFF4C9", 0.18)))
        self.live.append((0.0, lights))

    # ------------------------------------------------------------- server room (computers, internet, AI, cloud)
    def _build_tech(self):
        self.sky = ("#14233A", "#1D3354")
        rng, u, gy, H, W = self.rng, self.u, self.gy, self.H, self.W
        port = H > W
        leds = []

        def racks(c):
            n = int(self.LW / (260 * u)) + 1
            for k in range(n):
                x = k * 260 * u + 20 * u
                h = (0.42 if port else 0.62) * H
                self.P.fill(c, _rr(x, gy - h, 210 * u, h, 10 * u), "#22344F", u=u)
                rows = int(h / (46 * u)) - 1
                for r in range(rows):
                    y = gy - h + 20 * u + r * 46 * u
                    c.drawRect(skia.Rect.MakeXYWH(x + 14 * u, y, 182 * u, 34 * u), skia.Paint(**AA, Color=self.P.col("#2D4566")))
                    for j in range(3):
                        leds.append((x + 150 * u + j * 14 * u, y + 17 * u, rng.uniform(0, 6.28), rng.choice(["#69F0AE", "#40C4FF", "#FFD740"])))
        self.layer(0.35, racks)

        def floor(c):
            c.drawRect(skia.Rect.MakeLTRB(0, gy, self.LW, H), skia.Paint(**AA, Color=self.P.col("#2A3E5C")))
            s = 90 * u
            for k in range(int(self.LW / s) + 2):
                c.drawLine(k * s, gy, k * s - 120 * u, H, skia.Paint(**AA, Color=self.P.col("#3B5478"), StrokeWidth=3 * u))
            for j in range(int((H - gy) / s) + 1):
                c.drawLine(0, gy + j * s, self.LW, gy + j * s, skia.Paint(**AA, Color=self.P.col("#3B5478"), StrokeWidth=3 * u))
        self.layer(0.85, floor)
        leds = leds[:160]

        def live(c, T, ox):
            p = skia.Paint(**AA)
            for (x, y, ph, col) in leds:
                if math.sin(T * 1.3 + ph) > -0.3:
                    p.setColor(self.P.col(col, 0.9))
                    c.drawCircle(x + ox, y, 4 * u, p)
        self.live.append((0.35, live))
