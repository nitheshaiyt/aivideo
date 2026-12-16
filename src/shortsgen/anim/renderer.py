"""Frame renderer for animated mode: skia draws RGBA frames -> piped into FFmpeg (libx264).
The timeline is split into contiguous frame ranges rendered in parallel processes, then concatenated."""
from __future__ import annotations

import bisect
import logging
import math
import multiprocessing as mp
import os
import random
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import skia

from . import gfx
from .easing import clamp, ease
from .icons import IconBank
from .scenes import Ctx, make_scene
from .theme import Theme
from .world import get_world

log = logging.getLogger("shortsgen.anim")
AA = dict(AntiAlias=True)


FG_DEPTH = 0.85   # foreground (characters, charts) moves with the nearest ground layer


class FrameDrawer:
    def __init__(self, job: dict):
        self.W, self.H, self.fps = job["W"], job["H"], job["fps"]
        self.th = Theme(data=job["theme"])
        self.icons = IconBank(self.th)
        specs = [s["spec"] for s in job["scenes"]]
        self.world_on = self.th.d.get("world", {}).get("enabled", True)
        self.ctx = Ctx(self.W, self.H, self.th, self.icons, self.fps, specs=specs,
                       world=job.get("world") or "sky", seed=job.get("seed", 7))
        from .host import HostImages
        self.host = HostImages(self.th.d.get("host"))        # fix-9: sheet portrait (intro card + corner avatar)
        self.ctx.host = self.host
        self.texture = None
        tcfg = self.th.d.get("texture") or {}
        if tcfg.get("file"):
            try:
                self.texture = skia.Image.open(str(tcfg["file"]))
                self.tex_alpha = float(tcfg.get("alpha", 0.2))
            except Exception:
                self.texture = None
        self.bg = gfx.Background(self.th, self.W, self.H, seed=job.get("seed", 7))
        self.ov = gfx.Overlay(self.th, self.W, self.H)
        self.scenes = [make_scene(s["spec"], self.ctx, s["end"] - s["start"], s["words"], s["text"], i)
                       for i, s in enumerate(job["scenes"])]
        self.starts = [s["start"] for s in job["scenes"]]
        from .quality import of as _quality
        self.q = _quality(self.th.d)                     # fix-12: animation quality switches
        for sc, s_ in zip(self.scenes, job["scenes"]):
            sc.env = s_.get("env") or None               # fix-12: voice loudness envelope -> lip-sync / gestures
            sc.t0 = s_["start"]
        self.ambient = [a for a in job.get("ambient", []) if isinstance(a, str)][:3]
        rng = random.Random(5)
        self.amb = [dict(e=self.ambient[k % len(self.ambient)], x=rng.random(), y=rng.random(), s=rng.uniform(0.12, 0.2),
                         sp=rng.uniform(0.02, 0.05), ph=rng.uniform(0, 6.28)) for k in range(6)] if self.ambient else []
        tr = self.th.d.get("transition", {})
        self.tdur, self.tcol = max(0.5, float(tr.get("duration", 0.4))), tr.get("color", "accent")
        self.trans = transition_plan(self.scenes, tr.get("styles") or [tr.get("style", "circle")], self.world_on,
                                     smooth=self.q.get("transitions") == "smooth")
        self.dim_paint = skia.Paint(Shader=skia.GradientShader.MakeLinear(
            [skia.Point(0, 0), skia.Point(self.W * 0.3, self.H)], [self.th.color("bg_top"), self.th.color("bg_bottom")]))
        self.u = min(self.W, self.H) / 1080
        self.wseed = job.get("seed", 7)
        self._init_motes(job)
        # animated Subscribe/Follow call-to-action windows [(start, dur)], and an optional thumbnail-style poster
        self.cta = [tuple(x) for x in job.get("cta", [])]
        self.cta_cfg = job.get("cta_cfg") or {}
        self.watch_next = job.get("watch_next")          # fix-7: long videos - "Watch next" end card
        from .styles import StyleFX
        self.fx = StyleFX(self.th, self.W, self.H)
        self.style = self.fx.style
        self.poster, self.poster_hold = None, float(job.get("poster_hold", 0.55))
        if job.get("poster") and job.get("f0", 0) < int((self.poster_hold + 0.3) * self.fps):
            from .thumbnail import poster_image
            self.poster = poster_image(self.th, self.icons, self.W, self.H, **job["poster"])

    # ------------------------------------------------------------------ fix-8: light particles
    def _init_motes(self, job):
        """Soft floating light motes (bokeh dust) in 3 depth layers: they drift slowly, twinkle and move with the camera
        at different speeds (parallax). ~20 sprite blits per frame (< 1 ms)."""
        acfg = self.th.d.get("particles", {})
        self.motes = []
        if not acfg.get("enabled", job.get("particles", True)) or self.th.name in ("stickman",):
            return
        col = self.th.rgba(acfg.get("color", "#FFF6D8" if self.th.name != "neon-space" else "#7FF6FF"))
        px = 96
        surf = skia.Surface(px, px)
        cc = surf.getCanvas()
        cc.clear(skia.ColorTRANSPARENT)
        cc.drawCircle(px / 2, px / 2, px / 2, skia.Paint(AntiAlias=True, Shader=skia.GradientShader.MakeRadial(
            skia.Point(px / 2, px / 2), px / 2, [skia.Color(*col[:3], 255), skia.Color(*col[:3], 90), skia.Color(*col[:3], 0)],
            [0.0, 0.25, 1.0])))
        self.mote_img = surf.makeImageSnapshot()
        rng = random.Random(job.get("seed", 7) * 31 + 3)
        n = int(acfg.get("count", 16 if self.H > self.W else 22))
        for k in range(n):
            depth = (0.35, 0.6, 0.9)[k % 3]
            self.motes.append(dict(x=rng.random(), y=rng.random(), r=rng.uniform(5, 15) * depth, d=depth,
                                   vx=rng.uniform(-0.006, 0.006), vy=-rng.uniform(0.004, 0.012) * depth,
                                   ph=rng.uniform(0, 6.28), a=rng.uniform(0.18, 0.42) * float(acfg.get("alpha", 1.0))))

    def draw_motes(self, c, T, cam):
        if not self.motes:
            return
        W, H, u = self.W, self.H, self.u
        samp = skia.SamplingOptions(skia.FilterMode.kLinear)
        p = skia.Paint(AntiAlias=True, BlendMode=skia.BlendMode.kPlus if self.th.name == "neon-space" else skia.BlendMode.kSrcOver)
        camx = (cam or {}).get("x", 0.0)
        for m in self.motes:
            x = ((m["x"] + m["vx"] * T) % 1.0) * W - camx * m["d"] * 0.6 + math.sin(T * 0.4 + m["ph"]) * 18 * u * m["d"]
            y = ((m["y"] + m["vy"] * T) % 1.0) * H
            tw = 0.65 + 0.35 * math.sin(T * 1.3 + m["ph"] * 2)
            r = m["r"] * u * 2.2
            p.setAlphaf(clamp(m["a"] * tw))
            c.drawImageRect(self.mote_img, skia.Rect.MakeXYWH(x - r, y - r, r * 2, r * 2), samp, p)

    # ------------------------------------------------------------------ pieces
    def world(self, c, sc, T, cam):
        if getattr(self, "style", "default") == "stickman":
            from .styles import draw_stickman_backdrop
            from .world import ground_y
            draw_stickman_backdrop(c, self.W, self.H, ground_y(self.W, self.H), getattr(sc, "bg", ""))
            return
        if not self.world_on:
            self.bg.draw(c, T)
            for a in self.amb:
                x = ((a["x"] + T * a["sp"]) % 1.2 - 0.1) * self.W
                y = (a["y"] + 0.03 * math.sin(T * 0.5 + a["ph"])) * self.H
                self.icons.draw(c, a["e"], x, y, min(self.W, self.H) * a["s"], rot=T * 12 + a["ph"] * 30, alpha=0.16)
            self.draw_motes(c, T, cam)
            return
        art = sc.s.get("art") if isinstance(getattr(sc, "s", None), dict) else None
        if art:                                         # fix-12: AI scene art with Ken Burns + parallax
            from . import sceneart
            img = sceneart.image(art)
            if img is not None:
                from .world import ground_y
                sceneart.draw(c, img, self.W, self.H, T - getattr(sc, "t0", 0.0), sc.dur, cam, sc.i,
                              ground_y(self.W, self.H))
                if sc.dim > 0:
                    self.dim_paint.setAlphaf(sc.dim)
                    c.drawRect(skia.Rect.MakeWH(self.W, self.H), self.dim_paint)
                self.draw_motes(c, T, cam)
                return
        get_world(sc.bg, self.th, self.W, self.H, self.wseed).draw(c, T, cam)
        self.draw_texture(c, T)
        if sc.dim > 0:
            self.dim_paint.setAlphaf(sc.dim)
            c.drawRect(skia.Rect.MakeWH(self.W, self.H), self.dim_paint)
        self.draw_motes(c, T, cam)

    def draw_texture(self, c, T):
        """fix-9: blurred reference-image texture over the background (style sheet), drifting very slowly."""
        if self.texture is None:
            return
        iw, ih = self.texture.width(), self.texture.height()
        z = 1.12 + 0.03 * math.sin(T * 0.12)
        sw, sh = iw / z, ih / z
        sx, sy = (iw - sw) / 2 + math.sin(T * 0.07) * (iw - sw) / 2, (ih - sh) / 2 + math.cos(T * 0.05) * (ih - sh) / 2
        p = skia.Paint(AntiAlias=True)
        p.setAlphaf(self.tex_alpha)
        c.drawImageRect(self.texture, skia.Rect.MakeXYWH(sx, sy, sw, sh), skia.Rect.MakeWH(self.W, self.H),
                        skia.SamplingOptions(skia.FilterMode.kLinear), p)

    def fg(self, c, sc, t, cam, dx=0.0, alpha=1.0):
        c.save()
        z = 1 + (cam["zoom"] - 1) * (FG_DEPTH if self.world_on else 1.0)
        c.translate(cam["fx"] - cam["x"] * FG_DEPTH + dx, cam["fy"] - cam.get("y", 0) * FG_DEPTH)
        if cam.get("rot"):
            c.rotate(cam["rot"])
        c.scale(z, z)
        c.translate(-cam["fx"], -cam["fy"])
        if alpha < 0.995:
            c.saveLayerAlpha(None, int(255 * clamp(alpha)))
        # (paper-cut / clay depth comes from baked shadows on the static world layers - see world.World._baked_shadow;
        #  a per-frame drop-shadow layer around the foreground cost ~140 ms per frame)
        sc.draw(c, t)
        if alpha < 0.995:
            c.restore()
        c.restore()

    def scene(self, c, sc, t, T):
        cam = sc.camera(t)
        c.save()
        c.translate(cam.get("sx", 0), cam.get("sy", 0))
        self.world(c, sc, T, cam)
        self.fg(c, sc, t, cam)
        self.front(c, sc, T, cam)
        c.restore()

    def front(self, c, sc, T, cam):
        """fix-12: blurred foreground layer in front of the characters (moves faster -> depth / parallax)."""
        if not self.world_on or getattr(self, "style", "default") == "stickman" or sc.kind == "data":
            return
        if not self.q.get("parallax_foreground", True):
            return
        from .living import draw_front
        draw_front(get_world(sc.bg, self.th, self.W, self.H, self.wseed), c, T, cam)

    # ------------------------------------------------------------------ frame
    def draw(self, c, fi):
        T = fi / self.fps
        idx = max(0, bisect.bisect_right(self.starts, T) - 1)
        sc = self.scenes[idx]
        t = T - self.starts[idx]
        c.clear(skia.ColorBLACK)
        style = getattr(self, "style", "default")
        if style in ("paper", "clay"):
            # stop-motion timing: hold each drawing for 2 (paper: 15/s) or ~2.5 (clay: 12/s) output frames + tiny jitter
            from .styles import jitter, stepped_time
            Ts = stepped_time(T, style)
            t = max(0.0, t - (T - Ts))
            T = Ts
            dx, dy, rot = jitter(T, style, self.u)
            # translate only (no rotation / scale): a rotated or scaled canvas makes every background blit resample,
            # which cost ~90 ms/frame. The jitter is a whole number of pixels so blits stay pixel-aligned (cheap).
            c.save()
            c.translate(float(round(dx)), float(round(dy)))
        self.ov.begin(c)
        st = self.trans[idx] if idx < len(self.trans) else "cut"
        td = TDUR.get(st, self.tdur)
        if idx > 0 and t < td:
            prev = self.scenes[idx - 1]
            self.transition(c, prev, prev.dur + t, sc, t, T, t / td, fi, st)
        else:
            self.scene(c, sc, t, T)
        self.ov.end(c, T, fi)
        if self.host.on:                                     # fix-9: portrait avatar while narrating
            title_card = idx == 0 and sc.kind == "title" and self.host.card is not None
            if not title_card or t > sc.dur - 0.01:
                from .host import speaking_level
                appear = 1.0 if idx > 0 else clamp(t / 0.4)
                lvl = sc.voice_at(t) if sc.env else speaking_level(sc.words, t)     # fix-12: pulses with the voice
                self.host.draw_avatar(c, self.th, self.W, self.H, T, lvl, appear)
        if self.cta:
            from .thumbnail import draw_cta
            for (t0, d) in self.cta:
                if t0 <= T <= t0 + d:
                    draw_cta(c, self.th, self.W, self.H, T - t0, d, cfg=self.cta_cfg)
        if self.watch_next:
            wn = self.watch_next
            if wn["t0"] <= T <= wn["t0"] + wn["dur"]:
                from ..watchnext import draw as draw_watch_next
                draw_watch_next(c, self.th, self.W, self.H, T - wn["t0"], wn["dur"], wn)
        if self.poster is not None and T < self.poster_hold + 0.3:
            # thumbnail-style first frame, then a quick zoom-out + white flash into the video
            q = clamp((T - self.poster_hold) / 0.14)
            p = skia.Paint(AntiAlias=True)
            p.setAlphaf(clamp(1 - q))
            c.save()
            s = 1 + 0.08 * q
            c.translate(self.W / 2, self.H / 2)
            c.scale(s, s)
            c.translate(-self.W / 2, -self.H / 2)
            c.drawImage(self.poster, 0, 0, skia.SamplingOptions(), p)
            c.restore()
            if T >= self.poster_hold:          # a soft light bloom instead of a hard white flash
                fl = clamp(1 - (T - self.poster_hold) / 0.3)
                c.drawRect(skia.Rect.MakeWH(self.W, self.H), skia.Paint(Color=skia.Color(255, 255, 255, int(90 * fl))))
        if style in ("paper", "clay"):
            c.restore()                          # end of the stop-motion jitter transform
        if getattr(self, "fx", None) is not None and self.fx.on:
            self.fx.finish(c)

    def sfx_events(self) -> list[tuple[float, str]]:
        """Global-time sound cues: per-scene cues, transitions (whoosh / swish on match cuts), CTA taps."""
        ev = []
        for i, sc in enumerate(self.scenes):
            t0 = self.starts[i]
            if i > 0:
                ev.append((max(0.0, t0 - 0.12), "whoosh" if self.trans[i] == "whip" else "swish"))
            for (t, k) in getattr(sc, "sfx_events", lambda: [])() or []:
                if 0 <= t < sc.dur:
                    ev.append((t0 + t, k))
            if sc.kind == "story":
                for o in getattr(sc, "objs", []) or []:
                    if o.get("st") is not None and o["st"] < sc.dur:
                        ev.append((t0 + o["st"], "pop"))
        for (t0, d) in self.cta:
            ev += [(t0 + 0.1, "pop"), (t0 + 1.25, "ding"), (t0 + 2.35, "pop")]
        if self.poster is not None:
            ev.append((self.poster_hold, "whoosh"))
        return sorted(ev)

    def transition(self, c, prev, tp, cur, tc, T, p, fi, st):
        W, H, u = self.W, self.H, self.u
        if st == "match":
            e = ease("easeInOutCubic", p)
            cam = dict(cur.camera(tc))
            cam["x"] = cam["x"] - (1 - e) * W * 0.55          # world keeps panning across the shared set
            self.world(c, cur, T, cam)
            pc = dict(prev.camera(tp))
            self.fg(c, prev, tp, pc, dx=-e * W * FG_DEPTH * 0.55, alpha=1 - e)
            self.fg(c, cur, tc, cur.camera(tc), dx=(1 - e) * W * FG_DEPTH * 0.55, alpha=e)
            self.front(c, cur, T, cam)
        elif st == "whip":                         # gentle whip pan with a light horizontal motion blur
            e = ease("easeInOutSine", p)
            speed = math.sin(p * math.pi)               # 0 -> 1 -> 0
            c.saveLayer(None, skia.Paint(ImageFilter=skia.ImageFilters.Blur(max(0.01, 26 * u * speed), 0.01)) if speed > 0.08 else None)
            c.save(); c.translate(-e * W * 0.6, 0); self.scene(c, prev, tp, T); c.restore()
            c.saveLayerAlpha(None, int(255 * clamp(e * 1.6 - 0.3)))
            c.translate((1 - e) * W * 0.6, 0); self.scene(c, cur, tc, T)
            c.restore()
            c.restore()
        elif st == "push":                         # fix-12: camera push - both shots glide together (eased, no gap)
            e = ease("easeInOutCubic", p)
            d = 1 if cur.i % 2 else -1
            s = 1 - 0.035 * math.sin(math.pi * p)        # a slight pull-back mid-move, like a real camera
            fx, fy = W / 2, H * 0.45
            for scn, tt, off in ((prev, tp, -e * W * d), (cur, tc, (1 - e) * W * d)):
                c.save()
                c.translate(fx, fy); c.scale(s, s); c.translate(-fx, -fy)
                c.translate(off, 0)
                self.scene(c, scn, tt, T)
                c.restore()
        elif st == "zoom":                         # smooth zoom-through: push into the old shot, the new one settles
            e = ease("easeInOutCubic", p)
            fx, fy = W / 2, H * 0.42
            c.save(); c.translate(fx, fy); c.scale(1 + 0.22 * e, 1 + 0.22 * e); c.translate(-fx, -fy)
            self.scene(c, prev, tp, T); c.restore()
            c.saveLayerAlpha(None, int(255 * ease("easeInOutSine", clamp((p - 0.15) / 0.7))))
            s0 = 0.9 + 0.1 * e
            c.translate(fx, fy); c.scale(s0, s0); c.translate(-fx, -fy)
            self.scene(c, cur, tc, T)
            c.restore()
        elif st == "wipe":                         # soft-edged diagonal wipe (feathered, no hard line)
            self.scene(c, prev, tp, T)
            e = ease("easeInOutCubic", p)
            feather = W * 0.35
            x0 = -feather + e * (W + feather * 2)
            c.saveLayer(None, None)
            self.scene(c, cur, tc, T)
            mask = skia.Paint(BlendMode=skia.BlendMode.kDstIn, Shader=skia.GradientShader.MakeLinear(
                [skia.Point(x0 - feather, H * 0.15), skia.Point(x0, -H * 0.05)], [skia.ColorWHITE, skia.ColorTRANSPARENT]))
            c.drawRect(skia.Rect.MakeWH(W, H), mask)
            c.restore()
        elif st == "circle":                       # soft circle reveal from the focus, thin calm ring
            self.scene(c, prev, tp, T)
            r = math.hypot(W, H) * 0.62 * ease("easeInOutCubic", p)
            cx, cy = W / 2, H * 0.4
            c.save()
            c.clipPath(skia.Path.Circle(cx, cy, max(1, r)), skia.ClipOp.kIntersect, True)
            self.scene(c, cur, tc, T)
            c.restore()
            c.drawCircle(cx, cy, r, gfx.stroke_paint(self.th, self.th.color("card", 0.55 * (1 - p)), 6, u))
        else:                                      # dissolve: cross-fade with a slow drift of scale
            e = ease("easeInOutSine", p)
            fx, fy = W / 2, H * 0.42
            c.save(); c.translate(fx, fy); c.scale(1 + 0.04 * e, 1 + 0.04 * e); c.translate(-fx, -fy)
            self.scene(c, prev, tp, T); c.restore()
            c.saveLayerAlpha(None, int(255 * e))
            s0 = 1.04 - 0.04 * e
            c.translate(fx, fy); c.scale(s0, s0); c.translate(-fx, -fy)
            self.scene(c, cur, tc, T)
            c.restore()


# fix-6: calm, varied transitions. Theme styles are mapped onto the calm set (glitch / hard iris -> dissolve / circle),
# and two neighbouring scene changes never use the same transition.
CALM = {"push": "push", "whip": "whip", "slide": "whip", "zoom": "zoom", "glitch": "dissolve", "iris": "circle", "circle": "circle",
        "wipe": "wipe", "dissolve": "dissolve", "fade": "dissolve"}
# fix-8: a touch longer = calmer, smoother scene changes (all eased in-out)
TDUR = {"match": 0.7, "dissolve": 0.65, "zoom": 0.7, "wipe": 0.7, "whip": 0.55, "circle": 0.65, "push": 0.6, "cut": 0.0}


def transition_plan(scenes, styles, world_on: bool = True, smooth: bool = False) -> list[str]:
    """smooth (fix-12): adds the eased camera "push", and data scenes on the same set glide on with a match cut."""
    pool = []
    base = ["dissolve", "wipe", "zoom", "push"] if smooth else ["dissolve", "wipe", "zoom", "whip"]
    for st in list(styles or []) + base:
        m = CALM.get(str(st).lower())
        if smooth and m == "whip":                 # smooth: the eased camera push replaces the blurred whip pan
            m = "push"
        if m and m not in pool:
            pool.append(m)
    step = 3 if len(pool) % 3 else (5 if len(pool) % 5 else 1)     # visit every transition in the pool
    out = ["cut"]
    prev = None
    for i in range(1, len(scenes)):
        a, b = scenes[i - 1], scenes[i]
        if a.kind == "dialogue" and b.kind == "dialogue":   # fix-10: same place = seamless cut, new place = blend
            st = "cut" if a.bg == b.bg else "dissolve"
            out.append(st)
            prev = st
            continue
        same_set = a.bg == b.bg and prev != "match" and not (a.s.get("art") or b.s.get("art"))
        if world_on and same_set and (a.kind == "story" and b.kind == "story" or smooth and a.kind == b.kind == "data"):
            st = "match"                          # same set: the camera glides on to the next shot
        else:
            k = (i * step) % len(pool)
            st = pool[k]
            if st == prev:
                st = pool[(k + 1) % len(pool)]
        out.append(st)
        prev = st
    return out


def _render_range(job: dict) -> str:
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    d = FrameDrawer(job)
    W, H, fps = job["W"], job["H"], job["fps"]
    arr = np.zeros((H, W, 4), np.uint8)
    surf = skia.Surface(arr)
    c = surf.getCanvas()
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}", "-r", str(fps),
           "-i", "-", "-c:v", "libx264", "-preset", job.get("preset", "veryfast"), "-crf", str(job.get("crf", 18)),
           "-pix_fmt", "yuv420p", "-threads", str(job.get("ff_threads", 2)), job["out"]]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for fi in range(job["f0"], job["f1"]):
            d.draw(c, fi)
            surf.flushAndSubmit()
            proc.stdin.write(arr.data)
    finally:
        proc.stdin.close()
        rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"ffmpeg segment encode failed ({rc})")
    return job["out"]


def collect_sfx(timeline: list[dict], theme: Theme, W: int, H: int, fps: int, world: str | None = None,
                cta: list | None = None, poster: dict | None = None) -> list[tuple[float, str]]:
    scenes = [{"spec": s["spec"], "start": s["start"], "end": s["end"], "words": s["words"], "text": s["text"]} for s in timeline]
    d = FrameDrawer({"W": W, "H": H, "fps": fps, "theme": theme.d, "scenes": scenes, "world": world, "cta": cta or [],
                     "poster": None})
    ev = d.sfx_events()
    if poster:
        ev.append((0.55, "whoosh"))
    return sorted(ev)


def render_animation(timeline: list[dict], theme: Theme, W: int, H: int, fps: int, workdir: Path,
                     ambient: list[str] | None = None, workers: int | None = None, world: str | None = None,
                     cta: list | None = None, poster: dict | None = None, watch_next: dict | None = None,
                     cta_extra: dict | None = None) -> Path:
    """timeline: [{spec, start, end, frames, words (scene-local), text}] -> workdir/video_raw.mp4"""
    workdir = Path(workdir)
    segdir = workdir / "segments"
    segdir.mkdir(parents=True, exist_ok=True)
    total = sum(s["frames"] for s in timeline)
    workers = workers or int(os.getenv("RENDER_WORKERS") or 0) or max(1, min(8, (os.cpu_count() or 2)))
    nseg = max(1, workers * 2)
    bounds = [round(total * k / nseg) for k in range(nseg + 1)]
    scenes = [{"spec": s["spec"], "start": s["start"], "end": s["end"], "words": s["words"], "text": s["text"],
               "env": s.get("env")} for s in timeline]
    try:
        from ..config import load_settings
        cta_cfg = {k: v for k, v in (load_settings().get("cta") or {}).items() if isinstance(v, str)}
    except Exception:
        cta_cfg = {}
    cta_cfg.update(cta_extra or {})          # fix-8: {"lang": "ml", "ml_lines": [...]} -> the Malayalam CTA card
    jobs = []
    for k in range(nseg):
        if bounds[k + 1] <= bounds[k]:
            continue
        jobs.append({"W": W, "H": H, "fps": fps, "theme": theme.d, "scenes": scenes, "ambient": ambient or [], "world": world,
                     "cta": cta or [], "cta_cfg": cta_cfg, "poster": poster, "watch_next": watch_next,
                     "f0": bounds[k], "f1": bounds[k + 1], "out": str(segdir / f"seg_{k:03d}.mp4"),
                     "ff_threads": 1 if workers > 1 else 4})
    t0 = time.time()
    log.info("Animating %d frames (%dx%d) in %d segments with %d workers", total, W, H, len(jobs), workers)
    if workers == 1:
        outs = [_render_range(j) for j in jobs]
    else:
        ctx = mp.get_context("spawn")
        try:
            with ProcessPoolExecutor(max_workers=workers, mp_context=ctx) as ex:
                outs = list(ex.map(_render_range, jobs))
        except Exception as e:                    # a worker died (OOM, killed): finish in-process instead of failing
            log.warning("parallel render failed (%s: %s); rendering serially", type(e).__name__, e)
            for j in jobs:
                j["ff_threads"] = 2
            outs = [_render_range(j) for j in jobs]
    (workdir / "segments.txt").write_text("".join(f"file 'segments/{Path(o).name}'\n" for o in outs))
    raw = workdir / "video_raw.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", "segments.txt",
                    "-c", "copy", raw.name], cwd=workdir, check=True)
    log.info("Animation rendered in %.1fs (%.1f fps)", time.time() - t0, total / max(0.1, time.time() - t0))
    return raw
