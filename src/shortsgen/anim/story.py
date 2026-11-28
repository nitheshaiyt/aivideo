"""Story scene: a directed cartoon shot built from a world, characters, effects and interacting objects.

spec = {"type": "story", "bg": "ocean", "characters": [{"role": "diver", "pose": "point", "expression": "surprised",
        "say": "LOOK!"}], "effects": ["fish", "bubbles"], "objects": [{"emoji": "🐙", "action": "show", "label": "3 hearts"}],
        "camera": "zoom_in", "label": "optional pill"}"""
from __future__ import annotations

import math

import skia

from . import gfx
from .easing import clamp, ease, easeOutBack, easeOutElastic, lerp, prog
from .fx import ANCHORED, FRONT, FxCtx, _star4, draw_fx
from .rig import Character, viseme
from .scenes import Scene
from .world import Painter, ground_y

AA = dict(AntiAlias=True)
OBJ_ACTIONS = ["hold", "show", "orbit", "fall", "grow", "fly", "swim", "pop"]
GROUND_FX = {"fire", "plant", "volcano", "tornado", "smoke"}


def speech_bubble(canvas, th, text, x, y, t, start, u, tail_x, tail_y, max_w):
    if not text:
        return
    be = gfx.entrance(th, t, start, "pop")
    if be["alpha"] <= 0:
        return
    f = th.font("title", 78 * u)
    lines = gfx.wrap(f, text, max_w * 0.82, 3)
    while any(f.measureText(ln) > max_w * 0.82 for ln in lines) and f.getSize() > 36 * u:
        f = th.font("title", f.getSize() * 0.9)
        lines = gfx.wrap(f, text, max_w * 0.82, 3)
    bw = min(max_w, max(f.measureText(ln) for ln in lines) + 90 * u)
    bh = len(lines) * f.getSize() * 1.12 + 60 * u
    wob = math.sin(t * 2.4) * 6 * u
    with gfx.xform(canvas, x, y + wob, be["scale"], math.sin(t * 1.7) * 2, be["alpha"]):
        tx, ty = tail_x - x, tail_y - (y + wob)
        tail = skia.Path()
        tail.moveTo(-bw * 0.12, bh / 2 - 6 * u)
        tail.lineTo(tx * 0.55, max(bh / 2 + 30 * u, ty * 0.6))
        tail.lineTo(bw * 0.1, bh / 2 - 6 * u)
        tail.close()
        canvas.drawPath(tail, skia.Paint(**AA, Color=th.color("card")))
        canvas.drawPath(tail, gfx.stroke_paint(th, None, None, u))
        gfx.card(canvas, th, skia.Rect.MakeXYWH(-bw / 2, -bh / 2, bw, bh), fill="card", radius=46, u=u)
        canvas.drawRect(skia.Rect.MakeLTRB(-bw * 0.12 + 5 * u, bh / 2 - 16 * u, bw * 0.1 - 5 * u, bh / 2 + 4 * u),
                        skia.Paint(**AA, Color=th.color("card")))
        fill = "accent" if th.name == "neon-space" else "primary"
        for k, ln in enumerate(lines):
            gfx.text(canvas, th, ln, 0, (k - (len(lines) - 1) / 2) * f.getSize() * 1.12, f, fill=fill)


class StoryScene(Scene):
    kind = "story"

    def __init__(self, spec, ctx, dur, words, text, index):
        super().__init__(spec, ctx, dur, words, text, index)
        W, H, u = ctx.W, ctx.H, self.u
        self.W, self.H = W, H
        port = ctx.portrait
        self.gy = ground_y(W, H) + (0.055 * H if self.bg == "ocean" and port else 0.04 * H if self.bg == "ocean" else 0)
        chars = [c for c in (spec.get("characters") or []) if isinstance(c, dict)][:2] or [{"role": "narrator"}]
        objs = [o for o in (spec.get("objects") or []) if isinstance(o, dict) and o.get("emoji")][:2]
        fx = [f for f in (spec.get("effects") or []) if isinstance(f, str)][:2]
        self.fx = fx
        anchored = [f for f in fx if f in ANCHORED]
        need_side = bool(objs and any(o.get("action", "show") not in ("hold", "orbit") for o in objs)) or bool(anchored)
        n = len(chars)
        if n == 1:
            xs = [0.30 if need_side else 0.5]
        else:
            xs = [0.24, 0.76] if not anchored else [0.2, 0.8]
        Hc = H * ((0.42 if n == 1 else 0.36) if port else (0.62 if n == 1 else 0.56))
        prev = ctx.specs[index - 1] if 0 < index <= len(ctx.specs) else None
        prev_roles = [c.get("role") for c in (prev or {}).get("characters", [])] if prev and prev.get("type") == "story" else []
        same_bg = prev is not None and (prev.get("bg") or ctx.world) == self.bg
        self.chars = []
        for k, cs in enumerate(chars):
            facing = 1 if (n == 2 and k == 0) or (n == 1 and need_side) else (-1 if n == 2 else 1)
            ch = Character(self.th, cs.get("role"), cs.get("pose"), cs.get("expression"), seed=ctx.cast_seed(cs.get("role")),
                           facing=facing)
            cont = same_bg and ch.role in prev_roles   # continuity: same character already on screen -> no re-entrance
            self.chars.append(dict(ch=ch, x=W * xs[k], H=Hc, say=str(cs.get("say") or "").upper()[:40],
                                   enter=0.0 if cont else 0.08 + k * 0.18, cont=cont))
        # the character with a line narrates (lip-syncs to the voiceover); default: the first one
        sp_role = spec.get("speaker")
        self.speaker = next((k for k, c in enumerate(self.chars) if sp_role and c["ch"].role == sp_role), None)
        if self.speaker is None:
            self.speaker = next((k for k, c in enumerate(self.chars) if c["say"]), 0)
        side_x = W * (0.70 if n == 1 else 0.5)
        self.anchor = (side_x, H * (0.36 if port else 0.42))
        self.ground_anchor = (side_x if n == 1 else W * 0.5, self.gy + 6 * u)
        self.objs = []
        for k, o in enumerate(objs):
            act = str(o.get("action") or "show").lower()
            act = act if act in OBJ_ACTIONS else "show"
            st = self.sync(k, max(1, len(objs)), o.get("label"), lo=0.12, hi=0.45)
            self.objs.append(dict(e=o["emoji"], act=act, label=str(o.get("label") or "")[:28], st=st, k=k))
        side = [o for o in self.objs if o["act"] in ("show", "pop", "grow", "fall")]
        if len(side) > 1:                         # several side objects -> stacked pops, labels never collide
            for o in side:
                o["act"] = "pop" if o["act"] in ("grow", "fall") else o["act"]
        # a held object only makes sense with a holding/presenting pose; otherwise show it beside the character
        if self.chars[0]["ch"].pose not in ("hold", "present", "point", "idle", "walk"):
            for o in self.objs:
                if o["act"] == "hold":
                    o["act"] = "show"
        # an object being held/shown changes the pose
        main = self.chars[0]["ch"]
        if objs and main.pose == "idle":
            a0 = self.objs[0]["act"]
            main.pose = "hold" if a0 == "hold" else ("point" if a0 in ("show", "grow", "pop", "fall") else main.pose)
        self.cam_kind = str(spec.get("camera") or ("shake" if any(f in ("explosion", "volcano") for f in fx) else
                                                      ["zoom_in", "pan", "zoom_out", "zoom_in"][index % 4])).lower()
        self.fxctx = FxCtx(W, H, u, self.gy, Painter(self.th), self.th, seed=index + 1)
        self.fx_t0 = self.sync(0, 1, (fx and fx[0]) or None, lo=0.25) if fx else 0.3
        self._shake = 0.0

    # ------------------------------------------------------------------ camera
    def camera(self, t):
        W = self.W
        k = self.cam_kind
        p = ease("easeInOutSine", prog(t, 0, self.dur))
        zoom, x, y = 1.0, 0.0, 0.0
        if k == "zoom_in":
            zoom = 1.0 + 0.13 * p
        elif k == "zoom_out":
            zoom = 1.16 - 0.14 * ease("easeOutCubic", prog(t, 0, self.dur * 0.8))
        elif k == "pan":
            x = lerp(-0.07, 0.07, p) * W * (1 if self.i % 2 else -1)
            zoom = 1.04
        else:
            zoom = 1.02 + 0.015 * math.sin(t * 0.7)
        if any(c["ch"].pose == "walk" for c in self.chars):
            x += lerp(-0.06, 0.06, p) * W
        # punch-in when the first object appears (anticipation dip, overshoot)
        if self.objs:
            q = t - self.objs[0]["st"]
            if 0 <= q < 0.7:
                zoom += 0.05 * math.sin(q / 0.7 * math.pi) * (1 - q / 0.7) * 1.6 - (0.012 if q < 0.08 else 0)
        sh = self._shake + (0.18 if k == "shake" else 0.0)
        sx = sy = rot = 0.0
        if sh > 0:
            sx = (math.sin(t * 61) + math.sin(t * 37)) * 9 * self.u * sh
            sy = (math.sin(t * 53) + math.cos(t * 29)) * 9 * self.u * sh
            rot = math.sin(t * 47) * 0.6 * sh
        focus = (self.chars[0]["x"], self.gy - self.chars[0]["H"] * 0.6)
        return dict(zoom=zoom, x=x, y=y, sx=sx, sy=sy, rot=rot, fx=focus[0], fy=focus[1])

    # ------------------------------------------------------------------ draw
    def draw(self, canvas, t):
        th, u, W, H = self.th, self.u, self.W, self.H
        E = self.fxctx
        shake = 0.0
        ax, ay = self.anchor
        gx, gy_ = self.ground_anchor
        # back effects
        for f in self.fx:
            if f in FRONT:
                continue
            if f in GROUND_FX:
                shake = max(shake, draw_fx(canvas, E, f, t, gx, gy_, self.fx_t0))
            elif f in ANCHORED:
                shake = max(shake, draw_fx(canvas, E, f, t, ax, ay, self.fx_t0))
            else:
                draw_fx(canvas, E, f, t, ax, ay, self.fx_t0)
        # objects behind characters (orbit back half)
        positions = {}
        for o in self.objs:
            if o["act"] != "hold":
                positions[o["k"]] = self._obj_pos(o, t)
        for o in self.objs:
            if o["act"] == "orbit" and positions.get(o["k"]) and positions[o["k"]][4] < 0:
                self._draw_obj(canvas, o, positions[o["k"]], t)
        # characters
        for k, cd in enumerate(self.chars):
            ch = cd["ch"]
            x, extra_y, sq, alpha = self._char_motion(cd, t)
            mouth = viseme(self.words, t) if k == self.speaker else (0.0, 0.0)
            gaze = self._gaze(k, cd, t, positions)
            # ground shadow
            sw = cd["H"] * 0.24 * (1 - clamp(-extra_y / (cd["H"] * 0.6)) * 0.5)
            canvas.drawOval(skia.Rect.MakeLTRB(x - sw, self.gy - sw * 0.16, x + sw, self.gy + sw * 0.16),
                            skia.Paint(**AA, Color=skia.Color(0, 0, 0, int(55 * alpha))))
            ch.draw(canvas, x, self.gy, cd["H"], t, enter=cd["enter"] + (0.0 if cd["cont"] else 0.35), mouth=mouth,
                    gaze=gaze, alpha=alpha, extra_y=extra_y, squash=sq)
            cd["head"] = ch.head_top
        # held / front objects (held ones follow the freshly solved hand)
        for o in self.objs:
            if o["act"] == "hold":
                positions[o["k"]] = self._obj_pos(o, t)
            pos = positions[o["k"]]
            if pos and not (o["act"] == "orbit" and pos[4] < 0):
                self._draw_obj(canvas, o, pos, t)
        # front effects
        for f in self.fx:
            if f in FRONT:
                draw_fx(canvas, E, f, t, ax, ay, self.fx_t0)
        self._shake = shake
        # speech bubble
        cd = self.chars[self.speaker]
        if cd["say"]:
            hx, hy = cd.get("head", (cd["x"], self.gy - cd["H"]))
            port = self.c.portrait
            side = 1 if cd["x"] < W * 0.5 else -1
            if len(self.chars) == 1 and cd["x"] >= W * 0.45:
                side = 1
            if len(self.chars) == 2:
                side = 1 if self.speaker == 0 else -1
            bx = clamp(hx + side * W * (0.2 if port else 0.12), W * 0.26, W * 0.74)
            by = max(H * 0.17, hy - H * (0.09 if port else 0.12))
            if self.objs and any(o["act"] in ("show", "grow", "pop", "fly") for o in self.objs) and len(self.chars) == 1:
                by = max(H * 0.12, hy - H * 0.13)
                bx = clamp(hx, W * 0.28, W * 0.72)
            speech_bubble(canvas, th, cd["say"], bx, by, t, cd["enter"] + 0.45, u, hx, hy, W * (0.56 if port else 0.32))
        if self.s.get("label"):
            self.pill(canvas, self.s["label"], W / 2, H * (0.075 if self.c.portrait else 0.09), t, 0.25, size=52)

    # ------------------------------------------------------------------ helpers
    def _char_motion(self, cd, t):
        """Entrance: drop in from above with stretch, land with squash + elastic settle. Walkers stroll across."""
        ch = cd["ch"]
        x = cd["x"]
        extra_y, sq, alpha = 0.0, None, 1.0
        if ch.pose == "walk":
            x += lerp(-0.12, 0.12, prog(t, 0, self.dur)) * self.W * ch.facing
        if cd["cont"]:
            return x, extra_y, sq, alpha
        q = t - cd["enter"]
        if q < 0:
            return x, -self.H, sq, 0.0
        fall = 0.32
        if q < fall:
            f = q / fall
            extra_y = -(1 - f * f) * self.H * 0.55
            sq = (0.9, 1.14)
        elif q < fall + 0.45:
            f = (q - fall) / 0.45
            s = (1 - easeOutElastic(f)) * 0.22
            sq = (1 + s * 0.8, 1 - s)
        return x, extra_y, sq, alpha

    def _gaze(self, k, cd, t, positions):
        tgt = None
        for o in self.objs:
            p = positions.get(o["k"])
            if p and t >= o["st"]:
                tgt = (p[0], p[1])
                break
        if tgt is None and len(self.chars) == 2:
            other = self.chars[1 - k]
            tgt = (other["x"], self.gy - other["H"] * 0.8)
        if tgt is None:
            g = math.sin(t * 0.7 + k) * 0.25
            return (g, 0.05)
        hx, hy = cd["x"], self.gy - cd["H"] * 0.82
        dx, dy = tgt[0] - hx, tgt[1] - hy
        d = math.hypot(dx, dy) or 1
        return (clamp(dx / d) * cd["ch"].facing, clamp(dy / d))

    def _obj_pos(self, o, t):
        """(x, y, size, rot, z) or None before it appears."""
        W, H, u = self.W, self.H, self.u
        q = t - o["st"]
        if q < 0:
            return None
        size = H * (0.15 if self.c.portrait else 0.2)
        ax, ay = self.anchor
        act = o["act"]
        side = [x for x in self.objs if x["act"] in ("show", "pop", "grow", "fall")]
        if len(side) > 1 and o in side:          # two side objects: stack them so neither covers the other
            j = side.index(o)
            size *= 0.82
            if act in ("show", "pop"):
                ay += (-1 if j == 0 else 1) * H * (0.1 if self.c.portrait else 0.14)
                ax += (W * 0.035 * (1 if j else -1)) if self.c.portrait else 0

        main = self.chars[0]
        e = easeOutBack(clamp(q / 0.45), 2.2)
        bob = math.sin(t * 2.2 + o["k"]) * 10 * u
        if act == "hold":
            hx, hy = main["ch"].hand_R
            return (hx + main["ch"].facing * size * 0.15, hy - size * 0.35, size * 0.75 * e, math.sin(t * 2) * 6, 1)
        if act == "orbit":
            a = t * 1.6 + o["k"] * math.pi
            hx = main["x"]
            hy = self.gy - main["H"] * 0.8
            return (hx + math.cos(a) * main["H"] * 0.36, hy + math.sin(a) * main["H"] * 0.1, size * 0.6 * e, t * 40, math.sin(a))
        if act == "fall":
            gy = self.gy - size * 0.45
            fall = 0.55
            if q < fall:
                f = q / fall
                return (ax, lerp(-size, gy, f * f), size, q * 200, 1)
            b = q - fall
            h = abs(math.sin(b * 6)) * math.exp(-b * 3) * H * 0.08
            return (ax, gy - h, size, 0, 1)
        if act == "grow":
            g = easeOutBack(clamp(q / 1.4), 1.8) * (1 + 0.03 * math.sin(t * 3))
            return (ax, self.gy - size * 0.55 * g, size * 1.15 * g, 0, 1)
        if act == "fly":
            f = (q * 0.22) % 1.3 - 0.15
            return (lerp(-0.1, 1.1, f) * W, H * 0.22 + math.sin(f * math.pi * 2) * H * 0.05, size * 0.9, math.cos(f * 6.28) * 12, 1)
        if act == "swim":
            f = (q * 0.15) % 1.3 - 0.15
            return (lerp(1.1, -0.1, f) * W, ay + math.sin(t * 2.5) * 30 * u, size * 0.9, math.sin(t * 5) * 6, 1)
        # show / pop
        return (ax, ay + bob, size * e, math.sin(t * 1.8) * 5 + (1 - e) * -20, 1)

    def _draw_obj(self, canvas, o, pos, t):
        th, u = self.th, self.u
        x, y, size, rot, _z = pos
        q = t - o["st"]
        if o["act"] in ("show", "pop", "grow") and size > 4:
            canvas.drawCircle(x, y, size * 0.62, skia.Paint(**AA, Color=th.color("card", 0.45)))
            canvas.drawCircle(x, y, size * 0.62, gfx.stroke_paint(th, "accent", 7, u))
        if o["act"] == "pop" or (o["act"] == "show" and q < 0.6):
            k = clamp(q / 0.6)
            for j in range(8):
                a = j * math.tau / 8
                r = size * (0.5 + 0.6 * k)
                _star4(canvas, x + math.cos(a) * r, y + math.sin(a) * r, 22 * u * (1 - k), skia.Paint(**AA, Color=th.color("accent", 1 - k)))
        flip = o["act"] == "swim"
        sq = (1.0, 1.0)
        if o["act"] == "fall" and q > 0.55:
            b = q - 0.55
            s = math.exp(-b * 4) * 0.25 * abs(math.cos(b * 6))
            sq = (1 + s, 1 - s)
        self.ic.draw(canvas, o["e"], x, y, size, rot=rot, flip=flip, sx=sq[0], sy=sq[1])
        if o["label"] and o["act"] not in ("orbit", "hold", "fly", "swim"):
            ly = y + size * 0.72
            if ly > self.H * 0.66 or o["act"] in ("grow", "fall"):   # keep clear of the captions: label above
                ly = y - size * 0.72
            f = self.th.font("body", 44 * self.u)
            half = min(self.W * 0.21, f.measureText(o["label"].upper()) / 2 + 35 * self.u) * 1.3   # + camera zoom
            lx = clamp(x, half + 60 * self.u, self.W - half - 60 * self.u)   # keep the pill inside the frame
            self.pill(canvas, o["label"], lx, ly, t, o["st"] + 0.25, max_w=self.W * 0.42, size=44)
