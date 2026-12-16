"""Story scene: a directed cartoon shot built from a world, characters, effects and interacting objects.

spec = {"type": "story", "bg": "ocean", "characters": [{"role": "diver", "pose": "point", "expression": "surprised",
        "say": "LOOK!"}], "effects": ["fish", "bubbles"], "objects": [{"emoji": "🐙", "action": "show", "label": "3 hearts"}],
        "camera": "zoom_in", "label": "optional pill"}"""
from __future__ import annotations

import math
import re

import skia

from . import gfx
from .easing import clamp, ease, easeOutBack, lerp, prog
from .fx import ANCHORED, FRONT, FxCtx, _star4, draw_fx
from .icons import IMG_PREFIX
from .rig import Character, viseme
from .scenes import Scene
from .world import Painter, ground_y

AA = dict(AntiAlias=True)
OBJ_ACTIONS = ["hold", "show", "orbit", "fall", "grow", "fly", "swim", "pop"]
GROUND_FX = {"fire", "plant", "volcano", "tornado", "smoke"}


def speech_bubble(canvas, th, text, x, y, t, start, u, tail_x, tail_y, max_w, frame_w=None):
    if not text:
        return
    be = gfx.entrance(th, t, start, "pop")
    if be["alpha"] <= 0:
        return
    f, lines, _ = gfx.fit_lines(lambda z: th.font("title", z), text, max_w * 0.82, 3, 78 * u, 36 * u)
    bw = min(max_w, max(gfx.measure(f, ln) for ln in lines) + 90 * u)
    bh = len(lines) * f.getSize() * 1.12 + 60 * u
    if frame_w:            # keep the whole bubble on screen (+ ~7% margin for the camera's slow zoom)
        m = 0.07 * frame_w + 16 * u
        x = clamp(x, bw / 2 + m, frame_w - bw / 2 - m) if bw + 2 * m < frame_w else frame_w / 2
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
        # a photo board is never held up or orbited (it covered the character's face): it stands on its easel
        objs = [{**o, "action": "show"} if self.is_card(o.get("emoji")) and str(o.get("action") or "").lower()
                in ("hold", "orbit", "fly", "swim") else o for o in objs]
        if port and len(chars) == 2 and any(self.is_card(o.get("emoji")) and str(o.get("action") or "show") in
                                            ("show", "pop", "grow", "fall") for o in objs):
            # 9:16 has no room for two characters AND a photo board without overlaps: keep the speaking one
            sp = spec.get("speaker")
            chars = [next((c for c in chars if sp and c.get("role") == sp), chars[0])]
        if port and len(objs) == 2 and any(self.is_card(o.get("emoji")) for o in objs):
            objs = [o for o in objs if self.is_card(o.get("emoji"))][:1]     # one photo board, no clutter beside it
        fx = [f for f in (spec.get("effects") or []) if isinstance(f, str)][:2]
        self.fx = fx
        anchored = [f for f in fx if f in ANCHORED]
        need_side = bool(objs and any(o.get("action", "show") not in ("hold", "orbit") for o in objs)) or bool(anchored)
        n = len(chars)
        has_card = any(self.is_card(o.get("emoji")) for o in objs)
        if n == 1:
            xs = [(0.29 if (port and has_card) else 0.30) if need_side else 0.5]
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
        self.cam_kind = str(spec.get("camera") or ["zoom_in", "pan", "zoom_out", "drift"][index % 4]).lower()
        if self.cam_kind == "shake":            # fix-6: no harsh shake - a slow push-in carries the drama instead
            self.cam_kind = "zoom_in"
        # natural life: the narrating character nods / gestures on stressed words, and reacts once to a reveal
        for k, cd in enumerate(self.chars):
            cd["expr0"] = cd["ch"].expr
            if k == self.speaker:
                cd["ch"].beats = self._beats()
                cd["ch"].talking_hand = True
        self.fxctx = FxCtx(W, H, u, self.gy, Painter(self.th), self.th, seed=index + 1)
        self.fx_t0 = self.sync(0, 1, (fx and fx[0]) or None, lo=0.25) if fx else 0.3
        self._shake = 0.0
        self.layout_fixes = self._fix_layout()

    def _beats(self) -> list[float]:
        """Stressed words (long words, numbers, words in the on-screen label) at least 0.9 s apart."""
        label = " ".join(str(self.s.get(k) or "") for k in ("label",)).lower()
        out, last = [], -9.0
        for w in self.words or []:
            word = re.sub(r"[^\w]", "", str(w.get("word", "")))
            if not word:
                continue
            stressed = len(word) >= 7 or word[:1].isdigit() or (len(word) >= 4 and word.lower() in label)
            if stressed and w["start"] - last >= 0.9:
                out.append(float(w["start"]) + 0.05)
                last = w["start"]
        return out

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
        else:                                     # drift: slow lateral glide with a gentle breath of zoom
            zoom = 1.03 + 0.012 * math.sin(t * 0.5)
            x = lerp(0.03, -0.03, p) * W * (1 if self.i % 2 else -1)
        y = math.sin(t * 0.45 + self.i) * 6 * self.u          # the camera "breathes" - never perfectly static
        if any(c["ch"].pose == "walk" for c in self.chars):
            x += lerp(-0.06, 0.06, p) * W
        # soft push toward a reveal (when the first object appears): eased, no dip, no overshoot
        if self.objs:
            q = t - self.objs[0]["st"]
            if 0 <= q < 1.2:
                zoom += 0.022 * math.sin(math.pi * clamp(q / 1.2))
        sh = self._shake * 0.25                   # big effects: a barely-there rumble instead of a hard shake
        sx = sy = rot = 0.0
        if sh > 0.01:
            sx = math.sin(t * 13) * 4 * self.u * sh
            sy = math.cos(t * 11) * 4 * self.u * sh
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
            mouth = self.mouth_at(t) if k == self.speaker else (0.0, 0.0)     # fix-12: audio-driven, only the speaker
            ch.voice = self.voice_at(t) if k == self.speaker else 0.0
            ch.expr = cd["expr0"]
            if self.objs and k == self.speaker and cd["expr0"] in ("happy", "thinking"):
                q = t - self.objs[0]["st"]
                if self.objs[0]["st"] > 0.3 and 0 <= q < 0.9:   # a little "oh!" when the reveal appears
                    ch.expr = "surprised"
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
            speech_bubble(canvas, th, cd["say"], bx, by, t, cd["enter"] + 0.45, u, hx, hy, W * (0.56 if port else 0.32),
                          frame_w=W)
        if self.s.get("label"):
            self.pill(canvas, self.s["label"], W / 2, H * (0.075 if self.c.portrait else 0.09), t, 0.25, size=52)

    # ------------------------------------------------------------------ helpers
    def _char_motion(self, cd, t):
        """Entrance (fix-6): a calm fade-in while sliding a few steps into place - it used to drop in from the sky
        with a squash landing in EVERY shot, which read as constant jumping. Walkers stroll across slowly."""
        ch = cd["ch"]
        x = cd["x"]
        extra_y, sq, alpha = 0.0, None, 1.0
        if ch.pose == "walk":
            x += lerp(-0.1, 0.1, ease("easeInOutSine", prog(t, 0, self.dur))) * self.W * ch.facing
        if cd["cont"]:
            return x, extra_y, sq, alpha
        q = t - cd["enter"]
        if q < 0:
            return x, 0.0, sq, 0.0
        dur = 0.55
        if q < dur:
            e = ease("easeOutCubic", q / dur)
            alpha = clamp(q / (dur * 0.7))
            side = -1 if cd["x"] < self.W * 0.5 else 1
            x += side * (1 - e) * self.W * 0.06
            extra_y = (1 - e) * cd["H"] * 0.025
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

    # ------------------------------------------------------------------ layout (bbox overlap check)
    @staticmethod
    def is_card(e) -> bool:
        return isinstance(e, str) and e.startswith(IMG_PREFIX) and ".card." in e

    def _card_dims(self, size):
        w = size * 1.55
        return w, w * 0.75

    def _obj_box(self, o, pos):
        x, y, size, _r, _z = pos
        if self.is_card(o["e"]) and o["act"] in ("show", "pop", "grow", "fall"):
            w, h = self._card_dims(size)
            return (x - w / 2 - 12 * self.u, y - h / 2 - 12 * self.u, x + w / 2 + 12 * self.u, self.gy)   # frame + easel
        r = size * 0.62
        return (x - r, y - r, x + r, y + r)

    def _char_box(self, cd):
        return (cd["x"] - cd["H"] * 0.3, self.gy - cd["H"] * 1.02, cd["x"] + cd["H"] * 0.3, self.gy)

    @staticmethod
    def _overlap(a, b) -> float:
        w = min(a[2], b[2]) - max(a[0], b[0])
        h = min(a[3], b[3]) - max(a[1], b[1])
        return max(0.0, w) * max(0.0, h)

    def _fix_layout(self) -> int:
        """Objects (and photo cards on their easels) must not cover characters or each other: measure every pair's
        bounding boxes at the settled pose and slide/shrink objects until overlaps are under 6% of the object."""
        fixes = 0
        movable = [o for o in self.objs if o["act"] in ("show", "pop", "grow", "fall")]
        for o in movable:
            o["dx"], o["scale"] = 0.0, 1.0
        for _ in range(24):
            moved = False
            for o in movable:
                pos = self._obj_pos(o, o["st"] + 2.0)
                if not pos:
                    continue
                ob = self._obj_box(o, pos)
                area = max(1.0, (ob[2] - ob[0]) * (ob[3] - ob[1]))
                others = [self._char_box(cd) for cd in self.chars] + [
                    self._obj_box(p, self._obj_pos(p, p["st"] + 2.0)) for p in movable if p is not o and self._obj_pos(p, p["st"] + 2.0)]
                worst = max(others, key=lambda b: self._overlap(ob, b), default=None)
                if worst is None or self._overlap(ob, worst) <= 0.06 * area:
                    continue
                cx, wx = (ob[0] + ob[2]) / 2, (worst[0] + worst[2]) / 2
                step = (worst[2] - ob[0] + 8 * self.u) if cx >= wx else -(ob[2] - worst[0] + 8 * self.u)
                half = (ob[2] - ob[0]) / 2
                target = clamp(cx + step, half + 20 * self.u, self.W - half - 20 * self.u)
                if abs(target - cx) < 2:                # no room to slide: shrink instead
                    o["scale"] *= 0.85
                else:
                    o["dx"] += target - cx
                fixes += 1
                moved = True
            if not moved:
                break
        return fixes

    def _obj_pos(self, o, t):
        """(x, y, size, rot, z) or None before it appears (layout offsets from _fix_layout applied)."""
        p = self._obj_pos_raw(o, t)
        if p is None or not (o.get("dx") or o.get("scale", 1.0) != 1.0):
            return p
        x, y, size, rot, z = p
        return (x + o.get("dx", 0.0), y, size * o.get("scale", 1.0), rot, z)

    def _obj_pos_raw(self, o, t):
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
        e = easeOutBack(clamp(q / 0.55), 1.3)
        bob = math.sin(t * 1.6 + o["k"]) * 8 * u
        if self.is_card(o["e"]) and act in ("show", "pop", "grow", "fall"):
            size = H * (0.17 if self.c.portrait else 0.24)       # a photo board standing on the ground (never floating)
            if len(side) > 1 and o in side:
                size *= 0.8
                ax = ax + (side.index(o) - 0.5) * size * 1.7
            w, h = self._card_dims(size)
            stand = H * (0.07 if self.c.portrait else 0.09)
            return (ax, self.gy - stand - h / 2, size * e, 0.0, 1)
        if act == "hold":
            hx, hy = main["ch"].hand_R
            return (hx + main["ch"].facing * size * 0.15, hy - size * 0.35, size * 0.75 * e, math.sin(t * 2) * 6, 1)
        if act == "orbit":
            a = t * 1.0 + o["k"] * math.pi
            hx = main["x"]
            hy = self.gy - main["H"] * 0.8
            return (hx + math.cos(a) * main["H"] * 0.36, hy + math.sin(a) * main["H"] * 0.1, size * 0.6 * e,
                    math.sin(t * 1.2) * 8, math.sin(a))
        if act == "fall":
            gy = self.gy - size * 0.45
            fall = 0.55
            if q < fall:
                f = q / fall
                return (ax, lerp(-size, gy, f * f), size, q * 60, 1)
            b = q - fall
            h = abs(math.sin(b * 6)) * math.exp(-b * 4.5) * H * 0.04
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

    def _draw_card(self, canvas, o, pos, t):
        th, u = self.th, self.u
        x, y, size, _rot, _z = pos
        if size < 4:
            return
        w, h = self._card_dims(size)
        img = self.ic._cutout(o["e"])
        wood = skia.Color(120, 84, 52)
        legp = skia.Paint(**AA, Color=wood, StrokeWidth=10 * u, StrokeCap=skia.Paint.kRound_Cap)
        canvas.drawOval(skia.Rect.MakeLTRB(x - w * 0.42, self.gy - 9 * u, x + w * 0.42, self.gy + 9 * u),
                        skia.Paint(**AA, Color=skia.Color(0, 0, 0, 45)))
        for dx in (-0.3, 0.3):                           # easel legs reach the ground: the card is anchored
            canvas.drawLine(x + dx * w * 0.6, y + h * 0.4, x + dx * w, self.gy, legp)
        canvas.drawLine(x, y, x, self.gy - 4 * u, legp)
        fr = skia.Rect.MakeXYWH(x - w / 2 - 12 * u, y - h / 2 - 12 * u, w + 24 * u, h + 24 * u)
        canvas.drawRRect(skia.RRect.MakeRectXY(fr.makeOffset(0, 8 * u), 14 * u, 14 * u), skia.Paint(**AA, Color=skia.Color(0, 0, 0, 60)))
        canvas.drawRRect(skia.RRect.MakeRectXY(fr, 14 * u, 14 * u), skia.Paint(**AA, Color=skia.ColorWHITE))
        canvas.drawRRect(skia.RRect.MakeRectXY(fr, 14 * u, 14 * u), gfx.stroke_paint(th, "accent", 6, u))
        if img is not None:
            dst = skia.Rect.MakeXYWH(x - w / 2, y - h / 2, w, h)
            iw, ih = img.width(), img.height()
            sc = max(w / iw, h / ih)
            sw, sh = w / sc, h / sc
            src = skia.Rect.MakeXYWH((iw - sw) / 2, (ih - sh) / 2, sw, sh)
            canvas.save()
            canvas.clipRRect(skia.RRect.MakeRectXY(dst, 8 * u, 8 * u), True)
            z = 1.0 + 0.04 * clamp((t - o["st"]) / 6.0)       # slow Ken Burns push-in on the photo
            canvas.translate(x, y)
            canvas.scale(z, z)
            canvas.translate(-x, -y)
            canvas.drawImageRect(img, src, dst, skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear))
            canvas.restore()
        if o["label"]:
            f = self.th.font("body", 44 * u)
            half = min(self.W * 0.21, gfx.measure(f, o["label"].upper()) / 2 + 35 * u) * 1.3
            lx = clamp(x, half + 60 * u, self.W - half - 60 * u)
            self.pill(canvas, o["label"], lx, y - h / 2 - 50 * u, t, o["st"] + 0.25, max_w=self.W * 0.42, size=44)

    def _draw_obj(self, canvas, o, pos, t):
        th, u = self.th, self.u
        x, y, size, rot, _z = pos
        q = t - o["st"]
        if self.is_card(o["e"]) and o["act"] in ("show", "pop", "grow", "fall"):
            return self._draw_card(canvas, o, pos, t)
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
            half = min(self.W * 0.21, gfx.measure(f, o["label"].upper()) / 2 + 35 * self.u) * 1.3   # + camera zoom
            lx = clamp(x, half + 60 * self.u, self.W - half - 60 * self.u)   # keep the pill inside the frame
            self.pill(canvas, o["label"], lx, ly, t, o["st"] + 0.25, max_w=self.W * 0.42, size=44)
