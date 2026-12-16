"""fix-12: living backgrounds + a foreground parallax layer for world.World.

 - swaying coconut palms (crowns drawn live, rotating gently around the top of the static trunk)
 - drifting clouds on every outdoor Kerala set
 - water shimmer (twinkling sun glints) on the sea / backwaters / river
 - soft light rays from the sun (two baked beam sets cross-fading -> a slow, shimmering god-ray look)
 - a blurred foreground layer (grass / leaf clumps in the bottom corners, a hanging frond on Kerala sets) that moves
   faster than the characters: background (0.1-0.45) -> characters (0.85) -> foreground (1.35) parallax
Everything is precomputed once per world (cached per render worker); per frame it is a few path fills and blits."""
from __future__ import annotations

import math
import random

import skia

from .easing import clamp

AA = dict(AntiAlias=True)
FRONT_DEPTH = 1.35
NATURE_FRONT = {"forest", "jungle", "sky", "farm", "beach", "mountains", "prehistoric", "desert", "ruins"}
WATER_BANDS = {"kl_beach": (-0.13, -0.025), "kl_backwaters": (-0.16, -0.01), "kl_river": (-0.16, -0.01)}


def palm_crown(world, tx, ty, leaves, col, edge=True):
    """Register a palm crown (layer-space) to sway live instead of being baked into the static layer."""
    world.__dict__.setdefault("_sway", []).append((getattr(world, "_cur_depth", 0.5), tx, ty, leaves, col, edge))


def _outdoor(world) -> bool:
    from .kerala import KL_INDOOR
    from .world import INDOOR
    return world.env not in INDOOR and world.env not in KL_INDOOR and world.env not in ("space", "ocean")


def enhance(world, q: dict) -> None:
    """Called at the end of World.__init__ (before the layers are sorted)."""
    tod, rain = getattr(world, "tod", None), getattr(world, "rain", False)
    night = tod == "night" or world.P.night
    if world.__dict__.get("_sway"):
        _sway_live(world)
    if q.get("living_world", True) and _outdoor(world):
        if world.env.startswith("kl_") and not world.__dict__.get("_has_clouds") and not rain:
            world._clouds_live(3, 0.04, 0.2, depth=0.1)
        if world.env in WATER_BANDS:
            a, b = WATER_BANDS[world.env]
            _shimmer_live(world, world.gy + a * world.H, world.gy + b * world.H, night)
        if not night and not rain:
            if world.env.startswith("kl_") or world.env in ("forest", "jungle", "sky", "farm", "mountains"):
                _rays_live(world, warm=tod in ("evening", "morning"))
    world.front = None
    if q.get("parallax_foreground", True) and _outdoor(world) and (world.env.startswith("kl_") or world.env in NATURE_FRONT):
        world.front = _build_front(world, night)


# ----------------------------------------------------------------------------- palms
def _sway_live(world):
    groups: dict[float, list] = {}
    for item in world._sway:
        groups.setdefault(item[0], []).append(item[1:])
    for depth, items in groups.items():
        amp = 1.2 + 2.2 * clamp(depth)              # near palms sway a bit more than far ones
        rng = random.Random(int(depth * 1000) + 7)
        phases = [rng.uniform(0, 6.28) for _ in items]

        def fn(c, T, ox, items=items, amp=amp, phases=phases):
            gust = 0.6 + 0.4 * math.sin(T * 0.23)    # the breeze comes and goes
            for (tx, ty, leaves, col, edge), ph in zip(items, phases):
                a = (math.sin(T * 0.85 + ph) * 0.75 + math.sin(T * 1.9 + ph * 1.7) * 0.25) * amp * gust
                c.save()
                c.translate(tx + ox, ty)
                c.rotate(a)
                c.scale(1.0, 1.0 + 0.025 * math.sin(T * 1.3 + ph))
                c.translate(-tx, -ty)
                world.P.fill(c, leaves, col, edge=edge, u=world.u)
                c.restore()
        world.live.append((depth, fn))


# ----------------------------------------------------------------------------- water
def _shimmer_live(world, y0, y1, night):
    rng = random.Random(41)
    u, LW = world.u, world.LW
    glints = [(rng.random(), rng.random(), rng.uniform(10, 26), rng.uniform(0, 6.28), rng.uniform(1.6, 3.2)) for _ in range(46)]
    col = world.P.col("#FFFFFF" if not night else "#C9D6FF")

    def fn(c, T, ox):
        p = skia.Paint(**AA, Color=col)
        for fx, fy, w, ph, sp in glints:
            k = math.sin(T * sp + ph)
            if k <= 0.25:
                continue
            a = ((k - 0.25) / 0.75) ** 2 * (0.75 if not night else 0.45)
            y = y0 + (y1 - y0) * (fy ** 0.7)              # more glints near the horizon (perspective)
            x = ((fx + T * 0.004) % 1.0) * LW + ox
            ww = w * u * (0.5 + 0.5 * (y - y0) / max(1, y1 - y0))
            p.setAlphaf(a)
            c.drawOval(skia.Rect.MakeLTRB(x - ww, y - 1.6 * u, x + ww, y + 1.6 * u), p)
    world.live.append((0.13, fn))


# ----------------------------------------------------------------------------- light rays
def _rays_live(world, warm=False):
    """Two baked beam sets (full resolution, cropped to their bounding box, plain alpha blend -> a cheap 1:1 blit)
    that cross-fade slowly. (A first version upscaled half-res frames with a screen blend: ~150 ms/frame.)"""
    import numpy as np
    W, H = world.W, world.H
    sx, sy = (world.sun[0], world.sun[1]) if world.sun else (W * 0.85, -H * 0.05)
    col = (255, 236, 190) if warm else (255, 250, 228)
    sprites = []
    for set_k in range(2):
        arr = np.zeros((H, W, 4), np.uint8)
        surf = skia.Surface(arr)
        c = surf.getCanvas()
        rng = random.Random(11 + set_k)
        for k in range(3):
            ang = math.radians(rng.uniform(100, 160) if sx > W / 2 else rng.uniform(20, 80))
            spread = math.radians(rng.uniform(3.5, 7.0))
            L = math.hypot(W, H) * 0.9
            p = skia.Path()
            p.moveTo(sx, sy)
            p.lineTo(sx + math.cos(ang - spread) * L, sy + math.sin(ang - spread) * L)
            p.lineTo(sx + math.cos(ang + spread) * L, sy + math.sin(ang + spread) * L)
            p.close()
            sh = skia.GradientShader.MakeRadial(skia.Point(sx, sy), L * 0.65,
                                                [skia.Color(*col, 60), skia.Color(*col, 22), skia.Color(*col, 0)], [0.0, 0.4, 1.0])
            blur = skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 14 * world.u)     # soft, feathered beam edges
            c.drawPath(p, skia.Paint(**AA, Shader=sh, MaskFilter=blur))
        surf.flushAndSubmit()
        a = arr[:, :, 3]
        rows, cols = np.nonzero(a.max(axis=1))[0], np.nonzero(a.max(axis=0))[0]
        if not len(rows):
            continue
        y0, y1, x0, x1 = int(rows[0]), int(rows[-1]) + 1, int(cols[0]), int(cols[-1]) + 1
        img = skia.Image.fromarray(np.ascontiguousarray(arr[y0:y1, x0:x1]), colorType=skia.ColorType.kRGBA_8888_ColorType,
                                   alphaType=skia.AlphaType.kPremul_AlphaType)
        sprites.append((img, x0, y0))
    paint = skia.Paint()

    def fn(c, T, ox):
        for k, (im, x0, y0) in enumerate(sprites):
            paint.setAlphaf(clamp(0.5 + 0.5 * math.sin(T * (0.31 + 0.13 * k) + k * 2.1)))
            c.drawImage(im, x0, y0, skia.SamplingOptions(), paint)
    world.live.append((0.08, fn))                   # behind the sets: rays only show in the sky


# ----------------------------------------------------------------------------- foreground
def _build_front(world, night):
    """A blurred strip of grass / leaf clumps (corners) + a hanging frond (Kerala) -> (image, height)."""
    W, H, u = world.W, world.H, world.u
    LW = int(W * 1.7)
    fh = int(H * (0.24 if H > W else 0.3))
    surf = skia.Surface(LW, fh)
    c = surf.getCanvas()
    c.clear(skia.ColorTRANSPARENT)
    rng = random.Random(hash(world.env) % 1000 + 3)
    dark = "#1F4A2A" if not night else "#0E1E22"
    mid = "#2E6B38" if not night else "#16302F"
    if world.env == "desert":
        dark, mid = "#8A6A3E", "#A9834F"
    p_dark, p_mid = world.P.col(dark, 0.92), world.P.col(mid, 0.9)
    # grass clumps, dense at both sides, thin in the middle (characters stand in the middle)
    for k in range(70):
        f = rng.random()
        side = abs(f - 0.5) * 2                      # 0 centre .. 1 edges
        if side < 0.45 and rng.random() < 0.8:
            continue
        x = f * LW
        h = (0.25 + 0.75 * side) * fh * rng.uniform(0.35, 0.95)
        w = rng.uniform(10, 24) * u
        lean = rng.uniform(-0.4, 0.4) * h
        bl = skia.Path()
        bl.moveTo(x - w, fh)
        bl.quadTo(x + lean * 0.3, fh - h * 0.6, x + lean, fh - h)
        bl.quadTo(x + lean * 0.4 + w * 0.3, fh - h * 0.5, x + w, fh)
        bl.close()
        c.drawPath(bl, skia.Paint(**AA, Color=p_dark if k % 3 else p_mid))
    if world.env.startswith("kl_") or world.env in ("jungle", "beach"):
        # big leaf clumps in the two bottom corners (banana / fern leaves)
        for cx_ in (LW * 0.17, LW * 0.83):
            for k in range(5):
                a = math.radians(-90 + (k - 2) * 24 + rng.uniform(-6, 6))
                L = fh * rng.uniform(0.7, 1.0)
                lf = skia.Path()
                ex, ey = cx_ + math.cos(a) * L * 0.6, fh + math.sin(a) * L
                nx, ny = -math.sin(a) * L * 0.16, math.cos(a) * L * 0.16
                lf.moveTo(cx_, fh)
                lf.quadTo((cx_ + ex) / 2 + nx, (fh + ey) / 2 + ny, ex, ey)
                lf.quadTo((cx_ + ex) / 2 - nx, (fh + ey) / 2 - ny, cx_, fh)
                c.drawPath(lf, skia.Paint(**AA, Color=p_mid if k % 2 else p_dark))
    img = surf.makeImageSnapshot()
    import numpy as np
    arr = np.zeros((fh, LW, 4), np.uint8)
    blur = skia.Surface(arr)
    bc = blur.getCanvas()
    bc.drawImage(img, 0, 0, skia.SamplingOptions(), skia.Paint(ImageFilter=skia.ImageFilters.Blur(5 * u, 5 * u)))
    blur.flushAndSubmit()
    # cut into vertical strips cropped to their content: the empty middle (where people stand) costs nothing
    strips, n = [], 12
    for k in range(n):
        x0, x1 = k * LW // n, (k + 1) * LW // n
        a = arr[:, x0:x1, 3]
        rows = np.nonzero(a.max(axis=1) > 3)[0]
        if not len(rows):
            continue
        y0 = int(rows[0])
        im = skia.Image.fromarray(np.ascontiguousarray(arr[y0:, x0:x1]), colorType=skia.ColorType.kRGBA_8888_ColorType,
                                  alphaType=skia.AlphaType.kPremul_AlphaType)
        strips.append((im, x0, y0))
    return strips, fh, LW


def draw_front(world, c, T, cam) -> None:
    """Foreground layer in front of the characters (called by the renderer after the foreground)."""
    fr = getattr(world, "front", None)
    if not fr:
        return
    strips, fh, LW = fr
    cam = cam or {}
    W, H = world.W, world.H
    zoom, px, py = cam.get("zoom", 1.0), cam.get("x", 0.0), cam.get("y", 0.0)
    ox = -(LW - W) / 2 - px * FRONT_DEPTH + math.sin(T * 0.7) * 3 * world.u
    s = 1 + (zoom - 1) * FRONT_DEPTH
    fx, fy = cam.get("fx", W / 2), cam.get("fy", H * 0.45)
    top = H - fh + 6 * world.u
    c.save()
    if abs(s - 1) > 0.004 or py:
        c.translate(fx, fy - py * FRONT_DEPTH)
        c.scale(s, s)
        c.translate(-fx, -fy)
        samp = skia.SamplingOptions(skia.FilterMode.kLinear)
    else:
        ox, samp = round(ox), skia.SamplingOptions()
    for im, x0, y0 in strips:
        x = ox + x0
        if x > W or x + im.width() < 0:
            continue
        c.drawImage(im, x, top + y0, samp)
    c.restore()
