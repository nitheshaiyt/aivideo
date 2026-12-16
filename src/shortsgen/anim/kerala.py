"""fix-10: Kerala-style story sets (world.World mixin) + time-of-day / weather variants.

Sets (env names): kl_house (tiled-roof house, verandah, tulsi thara), kl_kitchen (firewood stove, clay/brass pots),
kl_beach (sea, palms, fishing boats), kl_temple (gopuram roof tiers, brass lamp tower), kl_church, kl_mosque,
kl_paddy (paddy field with bunds), kl_backwaters (kayal + houseboat), kl_river, kl_market, kl_school, kl_road
(bus stop + bus), kl_hills (tea estate). A variant suffix "@evening" / "@night" / "@morning" / "+rain" is applied by
World (sky colours, sun / moon, stars, rain, a soft colour wash) - e.g. "kl_beach@evening", "kl_paddy@day+rain"."""
from __future__ import annotations

import math
import random

import skia

AA = dict(AntiAlias=True)
KL_ENVS = ["kl_house", "kl_kitchen", "kl_beach", "kl_temple", "kl_church", "kl_mosque", "kl_paddy", "kl_backwaters",
           "kl_river", "kl_market", "kl_school", "kl_road", "kl_hills"]
KL_INDOOR = {"kl_kitchen"}
TIMES = ("morning", "day", "evening", "night")
WEATHER = ("rain",)
SKY_FOR = {"morning": ("#FFD3A8", "#D4F0FF"), "evening": ("#F2785C", "#FFD08A"), "night": ("#0B1633", "#2A3D66")}
WASH_FOR = {"evening": ("#FF8A3D", 0.13), "night": ("#0A1430", 0.36), "morning": ("#FFE2B8", 0.06), "rain": ("#5B6B7A", 0.16)}


def split_env(name: str) -> tuple[str, str | None, bool]:
    """'kl_beach@evening+rain' -> ('kl_beach', 'evening', True)."""
    s = str(name or "")
    base, _, var = s.partition("@")
    if "+" in base:
        base, _, extra = base.partition("+")
        var = f"{var}+{extra}"
    toks = [t for t in var.replace("+", " ").split() if t]
    tod = next((t for t in toks if t in TIMES), None)
    return base, tod, "rain" in toks


def variant_suffix(tod: str | None, rain: bool) -> str:
    tod = tod if tod in TIMES and tod != "day" else None
    if not tod and not rain:
        return ""
    return "@" + (tod or "day") + ("+rain" if rain else "")


def _rr(x, y, w, h, r):
    p = skia.Path()
    p.addRoundRect(skia.Rect.MakeXYWH(x, y, w, h), r, r)
    return p


def _poly(pts):
    p = skia.Path()
    p.moveTo(*pts[0])
    for q in pts[1:]:
        p.lineTo(*q)
    p.close()
    return p


class KeralaSets:
    """Mixin for world.World."""

    # ------------------------------------------------------------------ shared pieces
    def _kl_palms(self, c, n, base, hmin, hmax, rng, cols=("#7A5236", "#3F8F3A")):
        from .world import palm_tree
        live = (getattr(self, "q", None) or {}).get("living_world", False)
        for k in range(n):
            x = self.X((k + rng.uniform(0.1, 0.9)) / n)
            h = rng.uniform(hmin, hmax)
            lean = rng.uniform(-0.5, 0.5)
            tr, lv = palm_tree(x, base, h, lean, rng)
            self.P.fill(c, tr, cols[0], u=self.u)
            if live:                                  # fix-12: the crown sways live around the top of the trunk
                from .living import palm_crown
                palm_crown(self, x + lean * h * 0.25, base - h * 0.85, lv, cols[1])
            else:
                self.P.fill(c, lv, cols[1], u=self.u)

    def _kl_far_hills(self, c, base, col, amp=60, rng=None):
        from .world import wave_path
        self.P.fill(c, wave_path(0, self.LW, base, amp * self.u, rng or self.rng, self.H), col, edge=False, u=self.u)

    def _kl_tiled_roof(self, c, x, y, w, h, col="#B5502E", line="#8E3B22"):
        """Kerala sloped terracotta roof: trapezoid with an overhang and tile rows."""
        u = self.u
        roof = _poly([(x - w * 0.08, y + h), (x + w * 0.12, y), (x + w * 0.88, y), (x + w * 1.08, y + h)])
        self.P.fill(c, roof, col, u=u)
        c.save()
        c.clipPath(roof, True)
        for k in range(1, 6):
            yy = y + h * k / 6
            c.drawLine(x - w * 0.1, yy, x + w * 1.1, yy, skia.Paint(**AA, Color=self.P.col(line, 0.6), StrokeWidth=4 * u))
        for k in range(int(w / (26 * u)) + 6):
            xx = x - w * 0.1 + k * 26 * u
            c.drawLine(xx, y, xx - 10 * u, y + h, skia.Paint(**AA, Color=self.P.col(line, 0.25), StrokeWidth=2 * u))
        c.restore()
        c.drawLine(x + w * 0.12, y, x + w * 0.88, y, skia.Paint(**AA, Color=self.P.col(line), StrokeWidth=9 * u))

    def _kl_sky(self, top, bot, sun=True):
        self.sky = (top, bot)
        if sun:
            self._sun(self.W * 0.78, self.H * 0.11, 78 * self.u)

    # ------------------------------------------------------------------ house (verandah + courtyard)
    def _build_kl_house(self):
        self._kl_sky("#7CCBF2", "#DDF3FF")
        rng, u, gy, H = self.rng, self.u, self.gy, self.H
        self._clouds_live(3, 0.04, 0.2, depth=0.1)

        def far(c):
            self._kl_far_hills(c, gy - 0.16 * H, "#9CC7A0", 40, rng)
            self._kl_palms(c, 7, gy - 0.12 * H, 0.18 * H, 0.27 * H, rng, ("#8C6A4A", "#6FAE68"))
        self.layer(0.12, far)

        def house(c):
            x, w = self.SX(0.06), self.W * 0.88
            wall_top, wall_h = gy - 0.24 * H, 0.24 * H
            c.drawRect(skia.Rect.MakeXYWH(x, wall_top, w, wall_h), skia.Paint(**AA, Color=self.P.col("#F4EBDD")))
            c.drawRect(skia.Rect.MakeXYWH(x, gy - 0.035 * H, w, 0.035 * H), skia.Paint(**AA, Color=self.P.col("#B7472F")))  # red-oxide plinth
            # door + window with wooden bars
            dw, dh = w * 0.16, wall_h * 0.72
            self.P.fill(c, _rr(x + w * 0.42, gy - 0.035 * H - dh, dw, dh, 6 * u), "#7B4A2A", u=u)
            c.drawRect(skia.Rect.MakeXYWH(x + w * 0.42 + dw * 0.48, gy - 0.035 * H - dh, 4 * u, dh), skia.Paint(**AA, Color=self.P.col("#4E2E1A")))
            for wx in (x + w * 0.12, x + w * 0.7):
                ww, wh = w * 0.15, wall_h * 0.38
                self.P.fill(c, _rr(wx, wall_top + wall_h * 0.2, ww, wh, 4 * u), "#5A3A24", u=u)
                for k in range(1, 5):
                    c.drawLine(wx + ww * k / 5, wall_top + wall_h * 0.2, wx + ww * k / 5, wall_top + wall_h * 0.2 + wh,
                               skia.Paint(**AA, Color=self.P.col("#C9A06A"), StrokeWidth=5 * u))
            # verandah pillars
            for k in range(5):
                px = x + w * (0.03 + k * 0.235)
                self.P.fill(c, _rr(px, wall_top - 0.01 * H, 16 * u, wall_h - 0.025 * H, 4 * u), "#8A5A35", u=u)
            self._kl_tiled_roof(c, x, wall_top - 0.15 * H, w, 0.15 * H)
        self.layer(0.4, house)

        def court(c):
            self._ground(c, "#D8B98A", "#C9A877", 4)
            # tulsi thara (raised planter) on the right
            tx = self.SX(0.84)
            self.P.fill(c, _rr(tx - 45 * u, gy - 70 * u, 90 * u, 80 * u, 6 * u), "#E9DCC6", u=u)
            self.P.fill(c, _rr(tx - 55 * u, gy - 80 * u, 110 * u, 18 * u, 4 * u), "#B7472F", u=u)
            for k in range(7):
                a = math.radians(-150 + k * 20)
                c.drawLine(tx, gy - 80 * u, tx + math.cos(a) * 55 * u, gy - 80 * u + math.sin(a) * 70 * u,
                           skia.Paint(**AA, Color=self.P.col("#3E8E41"), StrokeWidth=9 * u, StrokeCap=skia.Paint.kRound_Cap))
            for k in range(8):
                c.drawCircle(self.X(rng.random()), gy + rng.uniform(30, 200) * u, rng.uniform(4, 7) * u,
                             skia.Paint(**AA, Color=self.P.col("#B89564")))
        self.layer(0.85, court)

    # ------------------------------------------------------------------ kitchen
    def _build_kl_kitchen(self):
        self.sky = ("#E9D2B0", "#D9BC93")
        rng, u, gy, H, W = self.rng, self.u, self.gy, self.H, self.W

        def wall(c):
            c.drawRect(skia.Rect.MakeLTRB(0, 0, self.LW, gy), skia.Paint(**AA, Color=self.P.col("#E6CBA2")))
            for k in range(int(self.LW / (90 * u)) + 1):          # laterite block lines
                for j in range(int(gy / (50 * u)) + 1):
                    off = 45 * u if j % 2 else 0
                    c.drawRect(skia.Rect.MakeXYWH(k * 90 * u + off, j * 50 * u, 88 * u, 48 * u),
                               skia.Paint(**AA, Color=self.P.col("#D9B88C", 0.45)))
            self._window(c, self.SX(0.62), H * 0.12, 260 * u, 240 * u, frame="#7B4A2A")
            # shelf with brass / steel vessels
            sy = H * 0.2
            c.drawRect(skia.Rect.MakeXYWH(self.SX(0.05), sy, W * 0.42, 14 * u), skia.Paint(**AA, Color=self.P.col("#6D4428")))
            for k in range(5):
                vx = self.SX(0.08) + k * W * 0.08
                col = ["#C9A13B", "#B0B7BF", "#B87333", "#C9A13B", "#B0B7BF"][k]
                v = skia.Path()
                v.addOval(skia.Rect.MakeXYWH(vx, sy - 60 * u, 64 * u, 60 * u))
                self.P.fill(c, v, col, u=u)
        self.layer(0.2, wall)

        def stove(c):
            sx, sw, sh = self.SX(0.04), W * 0.5, H * 0.1
            self.P.fill(c, _rr(sx, gy - sh, sw, sh, 10 * u), "#B7472F", u=u)               # adupu (firewood stove)
            for k in range(2):
                hx = sx + sw * (0.28 + k * 0.44)
                c.drawOval(skia.Rect.MakeXYWH(hx - 60 * u, gy - sh - 14 * u, 120 * u, 28 * u), skia.Paint(**AA, Color=self.P.col("#2B1A12")))
                pot = skia.Path()
                pot.addOval(skia.Rect.MakeXYWH(hx - 70 * u, gy - sh - 110 * u, 140 * u, 110 * u))
                self.P.fill(c, pot, "#7A3B1E" if k == 0 else "#C9A13B", u=u)              # clay pot / brass uruli
            c.drawRect(skia.Rect.MakeXYWH(sx + sw * 0.1, gy - sh * 0.45, sw * 0.2, sh * 0.35), skia.Paint(**AA, Color=self.P.col("#3A1E10")))
        self.layer(0.45, stove)
        self.layer(0.85, self._wall_floor("#A63D2F", "#8C3125", plank=0))
        flames = [(self.SX(0.04) + W * 0.5 * (0.28 + k * 0.44), k) for k in range(2)]

        def live(c, T, ox):
            for fx, k in flames:
                for j in range(3):
                    ph = T * 1.2 + j * 2.1 + k
                    y = gy - H * 0.1 - 120 * u - ((ph * 60) % 160) * u
                    a = 0.25 * (1 - ((ph * 60) % 160) / 160)
                    c.drawCircle(fx + ox + math.sin(ph) * 18 * u, y, (30 + j * 8) * u, skia.Paint(**AA, Color=self.P.col("#FFFFFF", a)))
                fl = skia.Paint(**AA, Color=self.P.col("#FF9F1C", 0.7 + 0.2 * math.sin(T * 9 + k)))
                c.drawCircle(fx + ox, gy - H * 0.1 * 0.3, (14 + 4 * math.sin(T * 11 + k)) * u, fl)
        self.live.append((0.5, live))

    # ------------------------------------------------------------------ beach
    def _build_kl_beach(self):
        self._kl_sky("#69C3F0", "#D8F1FF")
        rng, u, gy, H = self.rng, self.u, self.gy, self.H
        sea_top = gy - 0.13 * H
        self._clouds_live(3, 0.04, 0.2, depth=0.1)

        def far(c):
            c.drawRect(skia.Rect.MakeLTRB(0, sea_top, self.LW, gy - 0.02 * H), skia.Paint(Shader=skia.GradientShader.MakeLinear(
                [skia.Point(0, sea_top), skia.Point(0, gy)], [self.P.col("#1E7FB8"), self.P.col("#4DB6D8")])))
            # fishing nets far right (cheena vala silhouettes)
            for k in range(2):
                nx = self.SX(0.8 + k * 0.12)
                c.drawLine(nx, sea_top + 0.04 * H, nx - 70 * u, sea_top - 0.08 * H, skia.Paint(**AA, Color=self.P.col("#5B4636", 0.7), StrokeWidth=5 * u))
                c.drawLine(nx, sea_top + 0.04 * H, nx + 70 * u, sea_top - 0.08 * H, skia.Paint(**AA, Color=self.P.col("#5B4636", 0.7), StrokeWidth=5 * u))
        self.layer(0.1, far)

        def sand(c):
            self._ground(c, "#F0D9A6", "#E6C98E", 5)
            for k in range(2):                                # wooden fishing boats (vallam) on the sand
                bx = self.SX(0.1 + k * 0.5)
                bw = self.W * 0.3
                hull = skia.Path()
                hull.moveTo(bx, gy - 40 * u)
                hull.quadTo(bx + bw * 0.5, gy + 30 * u, bx + bw, gy - 50 * u)
                hull.lineTo(bx + bw * 0.92, gy - 20 * u)
                hull.quadTo(bx + bw * 0.5, gy + 10 * u, bx + bw * 0.06, gy - 14 * u)
                hull.close()
                self.P.fill(c, hull, "#3E6FB0" if k else "#B84A3A", u=u)
                c.drawLine(bx + bw * 0.08, gy - 30 * u, bx + bw * 0.93, gy - 38 * u,
                           skia.Paint(**AA, Color=self.P.col("#F4E1B5"), StrokeWidth=6 * u))
            self._kl_palms(c, 2, gy + 10 * u, 0.32 * H, 0.38 * H, random.Random(5), ("#7A5236", "#3F8F3A"))
        self.layer(0.85, sand)

        def waves(c, T, ox):
            for k in range(3):
                y = gy - 0.03 * H + k * 10 * u
                p = skia.Path()
                p.moveTo(ox, y)
                for s in range(0, int(self.LW / (40 * u)) + 2):
                    x = s * 40 * u
                    p.lineTo(x + ox, y + math.sin(x * 0.01 + T * 1.4 + k) * 7 * u)
                c.drawPath(p, skia.Paint(**AA, Color=self.P.col("#FFFFFF", 0.55 - k * 0.15), Style=skia.Paint.kStroke_Style,
                                         StrokeWidth=5 * u))
        self.live.append((0.3, waves))

    # ------------------------------------------------------------------ temple
    def _build_kl_temple(self):
        self._kl_sky("#86CFF5", "#F3F7E6")
        rng, u, gy, H, W = self.rng, self.u, self.gy, self.H, self.W

        def far(c):
            self._kl_palms(c, 6, gy - 0.14 * H, 0.2 * H, 0.28 * H, rng, ("#8C6A4A", "#6FAE68"))
            from .world import round_tree                     # banyan / peepal tree on the left
            tr, cr = round_tree(self.SX(0.12), gy - 0.05 * H, 0.42 * H, rng)
            self.P.fill(c, tr, "#6B4A2E", u=u)
            self.P.fill(c, cr, "#4E8F48", u=u)
        self.layer(0.12, far)

        def temple(c):
            # compound wall (white with red band) + gopuram gate with stacked copper roofs
            c.drawRect(skia.Rect.MakeXYWH(0, gy - 0.1 * H, self.LW, 0.1 * H), skia.Paint(**AA, Color=self.P.col("#F2EBDD")))
            c.drawRect(skia.Rect.MakeXYWH(0, gy - 0.1 * H, self.LW, 0.018 * H), skia.Paint(**AA, Color=self.P.col("#B7472F")))
            gx, gw = self.SX(0.36), W * 0.4
            c.drawRect(skia.Rect.MakeXYWH(gx, gy - 0.22 * H, gw, 0.22 * H), skia.Paint(**AA, Color=self.P.col("#EDE1C8")))
            self.P.fill(c, _rr(gx + gw * 0.35, gy - 0.15 * H, gw * 0.3, 0.15 * H, 30 * u), "#4A2C1A", u=u)
            for k in range(3):                                # tiered sloping roofs (copper-green)
                yy = gy - 0.22 * H - (k + 1) * 0.06 * H
                ww = gw * (1.15 - k * 0.22)
                self._kl_tiled_roof(c, gx + (gw - ww) / 2, yy, ww, 0.06 * H, col="#4F7F6B", line="#34594A")
            c.drawRect(skia.Rect.MakeXYWH(gx + gw / 2 - 4 * u, gy - 0.22 * H - 0.24 * H, 8 * u, 0.06 * H),
                       skia.Paint(**AA, Color=self.P.col("#D4A537")))   # golden finial
            # brass lamp tower (deepastambham)
            lx = self.SX(0.86)
            for k in range(7):
                yy = gy - k * 0.045 * H
                rw = (70 - k * 7) * u
                c.drawOval(skia.Rect.MakeXYWH(lx - rw, yy - 10 * u, rw * 2, 20 * u), skia.Paint(**AA, Color=self.P.col("#C9A13B")))
            c.drawRect(skia.Rect.MakeXYWH(lx - 8 * u, gy - 0.32 * H, 16 * u, 0.32 * H), skia.Paint(**AA, Color=self.P.col("#B08A2E")))
        self.layer(0.4, temple)

        def ground(c):
            self._ground(c, "#CDBFA6", "#BCAE94", 3)
            for k in range(int(self.LW / (120 * u)) + 1):
                c.drawLine(k * 120 * u, gy, k * 120 * u - 80 * u, self.H, skia.Paint(**AA, Color=self.P.col("#A99B82", 0.6), StrokeWidth=3 * u))
        self.layer(0.85, ground)
        lamps = [(self.SX(0.86), gy - k * 0.045 * H, (70 - k * 7) * u) for k in range(7)]

        def flames(c, T, ox):
            for lx, yy, rw in lamps:
                for sd in (-1, 1):
                    f = 0.75 + 0.25 * math.sin(T * 8 + yy * 0.05 + sd)
                    c.drawCircle(lx + ox + sd * rw * 0.85, yy - 14 * u, 7 * u * f, skia.Paint(**AA, Color=self.P.col("#FFB703", 0.9)))
        self.live.append((0.4, flames))

    # ------------------------------------------------------------------ church / mosque
    def _build_kl_church(self):
        self._kl_sky("#7FC8F2", "#E5F5FF")
        rng, u, gy, H, W = self.rng, self.u, self.gy, self.H, self.W
        self._clouds_live(3, 0.04, 0.2, depth=0.1)
        self.layer(0.12, lambda c: self._kl_palms(c, 7, gy - 0.1 * H, 0.2 * H, 0.3 * H, rng, ("#8C6A4A", "#6FAE68")))

        def church(c):
            cx, cw = self.SX(0.3), W * 0.4
            body = _poly([(cx, gy), (cx, gy - 0.25 * H), (cx + cw / 2, gy - 0.36 * H), (cx + cw, gy - 0.25 * H), (cx + cw, gy)])
            self.P.fill(c, body, "#FAF7F0", u=u)
            tw = cw * 0.22                                   # bell tower
            self.P.fill(c, _rr(cx + cw / 2 - tw / 2, gy - 0.46 * H, tw, 0.2 * H, 4 * u), "#F3EEE2", u=u)
            self.P.fill(c, _poly([(cx + cw / 2 - tw * 0.6, gy - 0.46 * H), (cx + cw / 2, gy - 0.53 * H), (cx + cw / 2 + tw * 0.6, gy - 0.46 * H)]), "#B7472F", u=u)
            c.drawRect(skia.Rect.MakeXYWH(cx + cw / 2 - 4 * u, gy - 0.6 * H, 8 * u, 0.07 * H), skia.Paint(**AA, Color=self.P.col("#6D4C41")))
            c.drawRect(skia.Rect.MakeXYWH(cx + cw / 2 - 22 * u, gy - 0.58 * H, 44 * u, 8 * u), skia.Paint(**AA, Color=self.P.col("#6D4C41")))
            self.P.fill(c, _rr(cx + cw * 0.4, gy - 0.14 * H, cw * 0.2, 0.14 * H, 40 * u), "#6D4428", u=u)
            for k in (0.15, 0.72):
                self.P.fill(c, _rr(cx + cw * k, gy - 0.2 * H, cw * 0.13, 0.08 * H, 30 * u), "#7FB3D5", u=u)
        self.layer(0.4, church)
        self.layer(0.85, lambda c: self._ground(c, "#9CCB7A", "#8BBE69", 5))

    def _build_kl_mosque(self):
        self._kl_sky("#7FC8F2", "#E5F5FF")
        rng, u, gy, H, W = self.rng, self.u, self.gy, self.H, self.W
        self.layer(0.12, lambda c: self._kl_palms(c, 6, gy - 0.1 * H, 0.2 * H, 0.3 * H, rng, ("#8C6A4A", "#6FAE68")))

        def mosque(c):
            mx, mw = self.SX(0.28), W * 0.44
            self.P.fill(c, _rr(mx, gy - 0.2 * H, mw, 0.2 * H, 4 * u), "#F7F4EC", u=u)
            dome = skia.Path()
            dome.addOval(skia.Rect.MakeXYWH(mx + mw * 0.25, gy - 0.33 * H, mw * 0.5, 0.26 * H))
            self.P.fill(c, dome, "#2E8B57", u=u)
            for k in (0.02, 0.9):
                self.P.fill(c, _rr(mx + mw * k, gy - 0.42 * H, mw * 0.08, 0.42 * H, 6 * u), "#F1ECE0", u=u)
                self.P.fill(c, _poly([(mx + mw * k - 6 * u, gy - 0.42 * H), (mx + mw * (k + 0.04), gy - 0.47 * H), (mx + mw * (k + 0.08) + 6 * u, gy - 0.42 * H)]), "#2E8B57", u=u)
            for k in range(3):
                self.P.fill(c, _rr(mx + mw * (0.22 + k * 0.22), gy - 0.13 * H, mw * 0.12, 0.13 * H, 30 * u), "#6D4428", u=u)
        self.layer(0.4, mosque)
        self.layer(0.85, lambda c: self._ground(c, "#D8C7A0", "#CBB88E", 4))

    # ------------------------------------------------------------------ paddy field
    def _build_kl_paddy(self):
        self._kl_sky("#73C6F2", "#E8F7FF")
        rng, u, gy, H = self.rng, self.u, self.gy, self.H
        self._clouds_live(4, 0.04, 0.22, depth=0.1)
        hz = gy - 0.15 * H

        def far(c):
            self._kl_far_hills(c, hz - 0.06 * H, "#8FB9C9", 70, rng)
            self._kl_palms(c, 9, hz + 6 * u, 0.12 * H, 0.18 * H, rng, ("#6E5A44", "#4F8F45"))
            c.drawRect(skia.Rect.MakeLTRB(0, hz, self.LW, self.H), skia.Paint(**AA, Color=self.P.col("#7CC24A")))
            for k in range(14):                              # paddy rows converging to the horizon
                y = hz + (k / 14) ** 1.6 * (self.H - hz)
                c.drawLine(0, y, self.LW, y, skia.Paint(**AA, Color=self.P.col("#5FA83A", 0.7), StrokeWidth=(2 + k * 0.6) * u))
        self.layer(0.1, far)

        def bund(c):                                          # varambu: the narrow mud path the people stand on
            p = skia.Path()
            p.moveTo(0, gy - 20 * u); p.lineTo(self.LW, gy - 26 * u); p.lineTo(self.LW, gy + 70 * u); p.lineTo(0, gy + 64 * u); p.close()
            self.P.fill(c, p, "#9C7A4E", u=u)
            c.drawRect(skia.Rect.MakeLTRB(0, gy + 64 * u, self.LW, self.H), skia.Paint(**AA, Color=self.P.col("#6DB33F")))
        self.layer(0.85, bund)
        stalks = [(self.X(rng.random()), gy + rng.uniform(90, 0.2 * H / u) * u, rng.uniform(0, 6.28)) for _ in range(46)]
        birds = [(rng.random(), rng.uniform(0.12, 0.3), rng.uniform(0.01, 0.025)) for _ in range(3)]

        def live(c, T, ox):
            pz = skia.Paint(**AA, Color=self.P.col("#4E9A2E"), StrokeWidth=5 * u, StrokeCap=skia.Paint.kRound_Cap)
            for x, y, ph in stalks:
                sway = math.sin(T * 1.3 + ph + x * 0.003) * 10 * u
                for d in (-12, 0, 12):
                    c.drawLine(x + ox + d * u, y, x + ox + d * u * 1.6 + sway, y - 52 * u, pz)
            pb = skia.Paint(**AA, Color=self.P.col("#FFFFFF"), Style=skia.Paint.kStroke_Style, StrokeWidth=4 * u)
            for bx, by, sp in birds:                          # egrets gliding
                x = ((bx + T * sp) % 1.2 - 0.1) * self.W
                y = by * self.H + math.sin(T * 2 + bx * 9) * 6 * u
                fl = math.sin(T * 6 + bx * 7) * 8 * u
                p = skia.Path(); p.moveTo(x - 22 * u, y - fl); p.quadTo(x - 8 * u, y - 10 * u, x, y); p.quadTo(x + 8 * u, y - 10 * u, x + 22 * u, y - fl)
                c.drawPath(p, pb)
        self.live.append((0.85, live))

    # ------------------------------------------------------------------ backwaters + houseboat / river
    def _water_scene(self, boat=True, rocks=False):
        rng, u, gy, H = self.rng, self.u, self.gy, self.H
        bank = gy - 0.16 * H

        def far(c):
            self._kl_palms(c, 10, bank, 0.14 * H, 0.24 * H, rng, ("#6E5A44", "#3F8F3A"))
            c.drawRect(skia.Rect.MakeLTRB(0, bank, self.LW, gy + 0.02 * H), skia.Paint(Shader=skia.GradientShader.MakeLinear(
                [skia.Point(0, bank), skia.Point(0, gy)], [self.P.col("#5FA7A0"), self.P.col("#3D8C8A")])))
        self.layer(0.12, far)
        if rocks:
            def rk(c):
                for k in range(5):
                    r = skia.Path(); x = self.X(rng.random())
                    r.addOval(skia.Rect.MakeXYWH(x, gy - 0.05 * H, 120 * u, 50 * u))
                    self.P.fill(c, r, "#7D8A8F", u=u)
            self.layer(0.3, rk)

        def near(c):                                          # the near bank (grass + coir rope posts) people stand on
            p = skia.Path()
            p.moveTo(0, gy - 6 * u); p.quadTo(self.LW / 2, gy - 22 * u, self.LW, gy - 4 * u); p.lineTo(self.LW, self.H); p.lineTo(0, self.H); p.close()
            self.P.fill(c, p, "#79B65A", u=u)
            c.drawRect(skia.Rect.MakeLTRB(0, gy + 40 * u, self.LW, self.H), skia.Paint(**AA, Color=self.P.col("#6AA64C")))
        self.layer(0.85, near)
        bx0 = self.SX(0.52)

        def live(c, T, ox):
            for k in range(6):
                y = bank + 30 * u + k * (gy - bank) / 7
                x = ((k * 0.17 + T * 0.01 * (1 + k % 2)) % 1.0) * self.LW + ox
                c.drawLine(x, y, x + 140 * u, y, skia.Paint(**AA, Color=self.P.col("#FFFFFF", 0.35), StrokeWidth=3 * u))
            if not boat:
                return
            x = bx0 + ox + math.sin(T * 0.15) * 30 * u
            y = gy - 0.04 * H + math.sin(T * 1.1) * 4 * u
            bw = self.W * 0.42
            hull = skia.Path()
            hull.moveTo(x - bw * 0.55, y - 46 * u); hull.quadTo(x, y + 26 * u, x + bw * 0.55, y - 50 * u)
            hull.lineTo(x + bw * 0.45, y - 10 * u); hull.quadTo(x, y + 4 * u, x - bw * 0.45, y - 8 * u); hull.close()
            self.P.fill(c, hull, "#6B3F22", u=u)
            roof = skia.Path()                                 # kettuvallam: woven bamboo / thatch canopy
            roof.moveTo(x - bw * 0.38, y - 24 * u); roof.quadTo(x - bw * 0.36, y - 120 * u, x, y - 128 * u)
            roof.quadTo(x + bw * 0.36, y - 120 * u, x + bw * 0.38, y - 24 * u); roof.close()
            self.P.fill(c, roof, "#D9B26F", u=u)
            for k in range(1, 6):
                c.drawLine(x - bw * 0.38 + k * bw * 0.127, y - 24 * u, x - bw * 0.38 + k * bw * 0.127, y - 110 * u,
                           skia.Paint(**AA, Color=self.P.col("#A57E3F", 0.6), StrokeWidth=3 * u))
        self.live.append((0.2, live))

    def _build_kl_backwaters(self):
        self._kl_sky("#78C6EE", "#E3F4FF")
        self._clouds_live(3, 0.04, 0.2, depth=0.1)
        self._water_scene(boat=True)

    def _build_kl_river(self):
        self._kl_sky("#82CCF2", "#E8F8EE")
        self._water_scene(boat=False, rocks=True)

    # ------------------------------------------------------------------ market
    def _build_kl_market(self):
        self._kl_sky("#86CFF5", "#F6EFD9")
        rng, u, gy, H, W = self.rng, self.u, self.gy, self.H, self.W

        def stalls(c):
            for k in range(4):
                sx = self.X(0.04 + k * 0.24)
                sw = self.LW * 0.21
                c.drawRect(skia.Rect.MakeXYWH(sx, gy - 0.2 * H, sw, 0.2 * H), skia.Paint(**AA, Color=self.P.col("#E8D7B5")))
                cols = [("#E63946", "#FFFFFF"), ("#2A9D8F", "#F1FAEE"), ("#F4A261", "#FFFFFF"), ("#457B9D", "#F1FAEE")][k]
                aw = _poly([(sx - 10 * u, gy - 0.2 * H), (sx + sw + 10 * u, gy - 0.2 * H), (sx + sw + 30 * u, gy - 0.15 * H), (sx - 30 * u, gy - 0.15 * H)])
                self.P.fill(c, aw, cols[0], u=u)
                c.save(); c.clipPath(aw, True)
                for j in range(12):
                    if j % 2:
                        c.drawRect(skia.Rect.MakeXYWH(sx - 30 * u + j * (sw + 60 * u) / 12, gy - 0.2 * H, (sw + 60 * u) / 12, 0.05 * H),
                                   skia.Paint(**AA, Color=self.P.col(cols[1])))
                c.restore()
                c.drawRect(skia.Rect.MakeXYWH(sx, gy - 0.07 * H, sw, 0.07 * H), skia.Paint(**AA, Color=self.P.col("#8A5A35")))
                for j in range(5):                           # produce: bananas / coconuts / vegetables
                    col = rng.choice(["#F4D35E", "#7A5236", "#E76F51", "#6A994E", "#9B2226"])
                    c.drawCircle(sx + sw * (0.12 + j * 0.19), gy - 0.075 * H, 22 * u, skia.Paint(**AA, Color=self.P.col(col)))
                if k % 2 == 0:                               # hanging banana bunch
                    for j in range(4):
                        c.drawOval(skia.Rect.MakeXYWH(sx + sw * 0.7 + j * 10 * u, gy - 0.145 * H + j * 12 * u, 22 * u, 44 * u),
                                   skia.Paint(**AA, Color=self.P.col("#E9C46A")))
        self.layer(0.35, stalls)
        self.layer(0.85, lambda c: self._ground(c, "#BFA27A", "#B09068", 3))

    # ------------------------------------------------------------------ school
    def _build_kl_school(self):
        self._kl_sky("#7FC8F2", "#E5F5FF")
        rng, u, gy, H, W = self.rng, self.u, self.gy, self.H, self.W
        self._clouds_live(3, 0.04, 0.2, depth=0.1)

        def school(c):
            x, w = self.SX(0.05), W * 0.9
            for fl in range(2):
                top = gy - (fl + 1) * 0.13 * H
                c.drawRect(skia.Rect.MakeXYWH(x, top, w, 0.13 * H), skia.Paint(**AA, Color=self.P.col("#F6E3A1" if fl == 0 else "#F2DA8C")))
                for k in range(6):
                    self.P.fill(c, _rr(x + w * (0.04 + k * 0.16), top + 0.03 * H, w * 0.1, 0.06 * H, 4 * u), "#5D7FA3", u=u)
                c.drawRect(skia.Rect.MakeXYWH(x, top + 0.12 * H, w, 0.01 * H), skia.Paint(**AA, Color=self.P.col("#B7472F")))
            self._kl_tiled_roof(c, x, gy - 0.26 * H - 0.08 * H, w, 0.08 * H)
            fx = self.SX(0.9)                                 # flag pole
            c.drawLine(fx, gy, fx, gy - 0.45 * H, skia.Paint(**AA, Color=self.P.col("#777777"), StrokeWidth=6 * u))
        self.layer(0.4, school)
        self.layer(0.85, lambda c: self._ground(c, "#D9B98A", "#C9A877", 3))

        def flag(c, T, ox):
            fx = self.SX(0.9) + ox
            top = gy - 0.45 * H
            for k, col in enumerate(("#FF9933", "#FFFFFF", "#138808")):
                p = skia.Path()
                y0 = top + k * 22 * u
                p.moveTo(fx, y0)
                for s in range(1, 9):
                    p.lineTo(fx + s * 14 * u, y0 + math.sin(T * 4 + s * 0.7) * 5 * u)
                for s in range(8, -1, -1):
                    p.lineTo(fx + s * 14 * u, y0 + 22 * u + math.sin(T * 4 + s * 0.7) * 5 * u)
                p.close()
                c.drawPath(p, skia.Paint(**AA, Color=self.P.col(col)))
            c.drawCircle(fx + 56 * u, top + 33 * u, 7 * u, skia.Paint(**AA, Color=self.P.col("#000080"), Style=skia.Paint.kStroke_Style, StrokeWidth=2 * u))
        self.live.append((0.4, flag))

    # ------------------------------------------------------------------ road + bus stop
    def _build_kl_road(self):
        self._kl_sky("#80C9F2", "#E8F6FF")
        rng, u, gy, H, W = self.rng, self.u, self.gy, self.H, self.W
        self._clouds_live(3, 0.04, 0.2, depth=0.1)
        self.layer(0.12, lambda c: self._kl_palms(c, 8, gy - 0.1 * H, 0.18 * H, 0.28 * H, rng, ("#8C6A4A", "#5FA058")))

        def road(c):
            c.drawRect(skia.Rect.MakeXYWH(0, gy - 0.09 * H, self.LW, 0.07 * H), skia.Paint(**AA, Color=self.P.col("#5A5F66")))
            for k in range(int(self.LW / (140 * u)) + 1):
                c.drawRect(skia.Rect.MakeXYWH(k * 140 * u, gy - 0.058 * H, 70 * u, 6 * u), skia.Paint(**AA, Color=self.P.col("#F2F2F2")))
            # bus (red / cream state bus) far side
            bx, bw, bh = self.SX(0.52), W * 0.42, 0.11 * H
            self.P.fill(c, _rr(bx, gy - 0.09 * H - bh, bw, bh, 18 * u), "#C1272D", u=u)
            c.drawRect(skia.Rect.MakeXYWH(bx, gy - 0.09 * H - bh * 0.42, bw, bh * 0.14), skia.Paint(**AA, Color=self.P.col("#F2C14E")))
            for k in range(5):
                self.P.fill(c, _rr(bx + bw * (0.05 + k * 0.18), gy - 0.09 * H - bh * 0.9, bw * 0.14, bh * 0.38, 6 * u), "#BFE3F2", u=u)
            for k in (0.2, 0.8):
                c.drawCircle(bx + bw * k, gy - 0.09 * H, 26 * u, skia.Paint(**AA, Color=self.P.col("#222222")))
            # bus shelter (concrete roof + sign board)
            sx, sw = self.SX(0.04), W * 0.36
            c.drawRect(skia.Rect.MakeXYWH(sx, gy - 0.25 * H, sw, 0.02 * H), skia.Paint(**AA, Color=self.P.col("#9AA3AB")))
            for k in (0.05, 0.92):
                c.drawRect(skia.Rect.MakeXYWH(sx + sw * k, gy - 0.23 * H, 12 * u, 0.23 * H), skia.Paint(**AA, Color=self.P.col("#8A939B")))
            self.P.fill(c, _rr(sx + sw * 0.2, gy - 0.07 * H, sw * 0.6, 0.025 * H, 4 * u), "#8A5A35", u=u)
            self.P.fill(c, _rr(sx + sw * 0.25, gy - 0.3 * H, sw * 0.5, 0.045 * H, 6 * u), "#1F6F4A", u=u)
            from . import gfx
            try:
                gfx.text(c, self.th, "BUS STOP", sx + sw * 0.5, gy - 0.2775 * H, self.th.font("body", 30 * u), fill="#FFFFFF")
            except Exception:
                pass
        self.layer(0.4, road)
        self.layer(0.85, lambda c: self._ground(c, "#C8B08A", "#B99F78", 3))

    # ------------------------------------------------------------------ tea hills (Munnar)
    def _build_kl_hills(self):
        self._kl_sky("#9FD5F2", "#EEF8F4")
        rng, u, gy, H = self.rng, self.u, self.gy, self.H

        def far(c):
            from .world import mountain_path
            for k in range(4):
                x = self.X(0.1 + k * 0.28)
                self.P.fill(c, mountain_path(x, gy - 0.12 * H, self.W * 0.7, 0.3 * H, rng), "#8DAFC0", edge=False, u=u)
            # mist band
            p = skia.Paint(**AA, Color=self.P.col("#FFFFFF", 0.55)); p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 30 * u))
            c.drawRect(skia.Rect.MakeLTRB(0, gy - 0.17 * H, self.LW, gy - 0.12 * H), p)
        self.layer(0.08, far)

        def tea(c):
            from .world import wave_path
            for k, (base, col) in enumerate(((gy - 0.12 * H, "#6FAF55"), (gy - 0.05 * H, "#5E9F47"))):
                hill = wave_path(0, self.LW, base, 50 * u, random.Random(k + 3), self.H)
                self.P.fill(c, hill, col, u=u)
                c.save(); c.clipPath(hill, True)
                for r in range(9):                           # rows of round tea bushes
                    y = base - 40 * u + r * 26 * u
                    for j in range(int(self.LW / (46 * u)) + 1):
                        c.drawCircle(j * 46 * u + (r % 2) * 23 * u, y, 20 * u, skia.Paint(**AA, Color=self.P.col("#4C8C3A", 0.75)))
                c.restore()
            for k in range(4):                               # silver oak shade trees
                x = self.X(rng.random())
                c.drawLine(x, gy - 0.05 * H, x, gy - 0.22 * H, skia.Paint(**AA, Color=self.P.col("#6B5B4B"), StrokeWidth=6 * u))
                for j in range(4):
                    c.drawCircle(x + rng.uniform(-14, 14) * u, gy - 0.22 * H + j * 28 * u, 22 * u, skia.Paint(**AA, Color=self.P.col("#3F7A3A")))
        self.layer(0.4, tea)
        self.layer(0.85, lambda c: self._ground(c, "#A98B63", "#9A7C55", 4))

    # ------------------------------------------------------------------ variants
    def _apply_variant(self, tod: str | None, rain: bool):
        """Time of day / weather: sky colours, sun / moon, stars and a colour wash drawn over the set."""
        self.wash = None
        indoor = self.env in KL_INDOOR or self.env in ("home", "kitchen", "classroom", "office", "lab", "hospital", "studio",
                                                       "arcade", "tech", "neutral")
        if tod in SKY_FOR and not indoor:
            self.sky = SKY_FOR[tod]
            if tod == "evening":
                self.sun = (self.W * 0.7, self.gy - 0.2 * self.H, 95 * self.u, "#FFB347", "#FFD9A0")
            elif tod == "morning":
                self.sun = (self.W * 0.2, self.H * 0.2, 80 * self.u, "#FFE08A", "#FFF1C9")
            elif tod == "night":
                self.sun = (self.W * 0.78, self.H * 0.1, 55 * self.u, "#F5F3CE", "#C9D6FF")
                self._night_stars()
        if tod in WASH_FOR:
            col, a = WASH_FOR[tod]
            self.wash = (col, a * (0.6 if indoor else 1.0))
        if rain:
            if not indoor:
                self.sky = ("#7D8B99", "#BCC6CF")
                self.sun = None if tod != "night" else self.sun
            col, a = WASH_FOR["rain"]
            self.wash = (col, max(a, self.wash[1] if self.wash else 0)) if not self.wash else self.wash
            if not indoor:
                self._rain_live()

    def _rain_live(self):
        rng = random.Random(77)
        drops = [(rng.random(), rng.random(), rng.uniform(0.6, 1.0)) for _ in range(120)]
        u, W, H = self.u, self.W, self.H

        def fn(c, T, ox):
            p = skia.Paint(**AA, Color=self.P.col("#E8F1F8", 0.55), StrokeWidth=2.4 * u, StrokeCap=skia.Paint.kRound_Cap)
            for fx, fy, s in drops:
                y = ((fy + T * 0.9 * s) % 1.0) * H
                x = (fx * W + y * 0.12) % W
                c.drawLine(x, y, x + 6 * u, y + 34 * u * s, p)
        self.live.append((0.95, fn))
