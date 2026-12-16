"""fix-10: dialogue scene for Story videos - up to 3 persistent characters (same look + same screen slot for the whole
video), the speaking one lip-syncs with a speech bubble, everyone wears a name tag, listeners look at the speaker.

spec = {"type": "dialogue", "bg": "kl_beach@evening", "cast": ["Ammumma", "Unni"], "speaker": "Unni", "say": "...",
        "expr": "happy", "scene_start": true, "place": "beach, evening", "t_off": 3.2}
Looks come from theme.d["story_cast"][name] (story.look_for)."""
from __future__ import annotations

import math

import skia

from . import gfx
from .easing import clamp, ease, lerp, prog
from .rig import Character, outfit_for, viseme
from .scenes import Scene
from .story import speech_bubble
from .world import ground_y

AA = dict(AntiAlias=True)
SLOTS = {1: [0.5], 2: [0.3, 0.7], 3: [0.19, 0.5, 0.81]}


class DialogueScene(Scene):
    kind = "dialogue"

    def __init__(self, spec, ctx, dur, words, text, index):
        super().__init__(spec, ctx, dur, words, text, index)
        W, H, u = ctx.W, ctx.H, self.u
        self.W, self.H = W, H
        port = ctx.portrait
        self.gy = ground_y(W, H) + 0.01 * H
        looks = self.th.d.get("story_cast") or {}
        names = [n for n in (spec.get("cast") or []) if isinstance(n, str)][:3] or list(looks)[:1]
        self.names = names
        n = max(1, len(names))
        xs = SLOTS[n]
        Hc = H * ((0.40 if n == 1 else 0.36 if n == 2 else 0.32) if port else (0.60 if n < 3 else 0.52))
        prev = ctx.specs[index - 1] if 0 < index <= len(ctx.specs) else None
        same = bool(prev and prev.get("type") == "dialogue" and prev.get("bg") == spec.get("bg"))
        prev_cast = (prev or {}).get("cast") or [] if same else []
        sp = spec.get("speaker")
        self.chars = []
        for k, name in enumerate(names):
            lk = dict(looks.get(name) or {})
            lk = {kk: v for kk, v in lk.items() if not kk.startswith("_")}
            base = outfit_for("narrator", __import__("random").Random(sum(map(ord, name))), self.th.pal)
            base.update(collar=None)
            base.update(lk)
            if k < n / 2 - 0.01:
                facing = 1
            elif k > (n - 1) / 2 + 0.01:
                facing = -1
            else:
                facing = 1 if (sp and sp in names and names.index(sp) > k) else -1 if sp in names else 1
            expr = spec.get("expr") if name == sp and spec.get("expr") else "happy"
            pose = "wave" if spec.get("wave") else ("present" if name == sp else "idle")
            ch = Character(self.th, "narrator", pose, expr, seed=sum(map(ord, name)), facing=facing, outfit=base)
            cont = name in prev_cast
            self.chars.append(dict(ch=ch, name=name, x=W * xs[k], H=Hc, cont=cont,
                                   enter=0.0 if cont else 0.05 + k * 0.15, expr0=ch.expr))
        self.speaker = next((k for k, c in enumerate(self.chars) if c["name"] == sp), None)
        if self.speaker is not None:
            self.chars[self.speaker]["ch"].talking_hand = True
        self.say = str(spec.get("say") or "")
        self.t_off = float(spec.get("t_off") or 0.0)

    def camera(self, t):
        T = t + self.t_off                    # continuous camera across the lines of one story scene
        zoom = 1.03 + 0.02 * math.sin(T * 0.21)
        x = math.sin(T * 0.13) * 0.025 * self.W
        if self.speaker is not None:          # lean very gently toward whoever is talking
            x += (self.chars[self.speaker]["x"] - self.W / 2) * 0.05
        return dict(zoom=zoom, x=x, y=math.sin(T * 0.4) * 5 * self.u, sx=0.0, sy=0.0, rot=0.0,
                    fx=self.W / 2, fy=self.gy - self.H * 0.2)

    def _motion(self, cd, t):
        if cd["cont"]:
            return cd["x"], 1.0
        q = t - cd["enter"]
        if q < 0:
            return cd["x"], 0.0
        e = ease("easeOutCubic", clamp(q / 0.6))
        side = -1 if cd["x"] < self.W * 0.5 else 1
        return cd["x"] + side * (1 - e) * self.W * 0.06, clamp(q / 0.45)

    def draw(self, canvas, t):
        th, u, W, H = self.th, self.u, self.W, self.H
        sp = self.speaker
        for k, cd in enumerate(self.chars):
            x, alpha = self._motion(cd, t)
            ch = cd["ch"]
            mouth = self.mouth_at(t) if k == sp else (0.0, 0.0)     # fix-12: audio-driven, only the speaker
            ch.voice = self.voice_at(t) if k == sp else 0.0
            if sp is not None and k != sp:
                gx = clamp((self.chars[sp]["x"] - x) / (W * 0.3)) * ch.facing
                gaze = (gx, 0.05)
            else:
                gaze = (math.sin(t * 0.6 + k) * 0.2, 0.05)
            sw = cd["H"] * 0.2
            canvas.drawOval(skia.Rect.MakeLTRB(x - sw, self.gy - sw * 0.15, x + sw, self.gy + sw * 0.15),
                            skia.Paint(**AA, Color=skia.Color(0, 0, 0, int(55 * alpha))))
            ch.draw(canvas, x, self.gy, cd["H"], t, enter=cd["enter"] + (0.0 if cd["cont"] else 0.35), mouth=mouth,
                    gaze=gaze, alpha=alpha)
            cd["head"] = ch.head_top
            self._tag(canvas, cd["name"], x, self.gy + 34 * u, k == sp, alpha)
        if sp is not None and self.say:
            cd = self.chars[sp]
            hx, hy = cd.get("head", (cd["x"], self.gy - cd["H"]))
            port = self.c.portrait
            bx = clamp(hx, W * 0.3, W * 0.7)
            by = max(H * 0.15, hy - H * (0.11 if port else 0.14))
            speech_bubble(canvas, th, self.say, bx, by, t, 0.12 if cd["cont"] else cd["enter"] + 0.35, u, hx, hy,
                          W * (0.8 if port else 0.5), frame_w=W)
        if self.s.get("place") and self.s.get("scene_start"):
            a = clamp(t / 0.4) * clamp((2.6 - t) / 0.5)
            if a > 0:
                self._pill(canvas, self.s["place"], W / 2, H * 0.07, a)

    def _tag(self, c, name, x, y, on, alpha):
        u = self.u
        f = self.th.font("body", 46 * u)
        w = gfx.measure(f, name) + 44 * u
        r = skia.Rect.MakeXYWH(x - w / 2, y - 30 * u, w, 60 * u)
        p = skia.Paint(**AA, Color=self.th.color("accent" if on else "card", 0.95 * alpha))
        c.drawRRect(skia.RRect.MakeRectXY(r, 30 * u, 30 * u), p)
        c.drawRRect(skia.RRect.MakeRectXY(r, 30 * u, 30 * u), gfx.stroke_paint(self.th, None, 3, u))
        c.saveLayerAlpha(None, int(255 * clamp(alpha)))
        gfx.text(c, self.th, name, x, gfx.baseline_for_center(f, y), f, fill="ink")
        c.restore()

    def _pill(self, c, text, x, y, a):
        u = self.u
        f = self.th.font("body", 50 * u)
        w = gfx.measure(f, text) + 60 * u
        r = skia.Rect.MakeXYWH(x - w / 2, y - 30 * u, w, 60 * u)
        c.saveLayerAlpha(None, int(255 * clamp(a)))
        c.drawRRect(skia.RRect.MakeRectXY(r, 30 * u, 30 * u), skia.Paint(**AA, Color=self.th.color("card", 0.9)))
        gfx.text(c, self.th, "\U0001F4CD " + text if False else text, x, gfx.baseline_for_center(f, y), f, fill="ink")
        c.restore()
