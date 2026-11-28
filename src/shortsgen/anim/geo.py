"""Orthographic globe with Natural Earth land polygons (public domain, assets/geo/ne_110m_land.geojson)."""
from __future__ import annotations

import json
import math
from functools import lru_cache

import numpy as np
import skia

from ..config import ASSETS_DIR

AA = dict(AntiAlias=True)


@lru_cache(maxsize=1)
def land_polygons() -> list[np.ndarray]:
    data = json.loads((ASSETS_DIR / "geo" / "ne_110m_land.geojson").read_text())
    polys = []
    for f in data["features"]:
        g = f["geometry"]
        rings = [g["coordinates"][0]] if g["type"] == "Polygon" else [p[0] for p in g["coordinates"]]
        for r in rings:
            a = np.radians(np.array(r, dtype=np.float64))
            if len(a) >= 4:
                polys.append(a)
    return polys


def project(lon, lat, lon0, lat0):
    dl = lon - lon0
    cl = np.cos(lat)
    x = cl * np.sin(dl)
    y = math.cos(lat0) * np.sin(lat) - math.sin(lat0) * cl * np.cos(dl)
    vis = math.sin(lat0) * np.sin(lat) + math.cos(lat0) * cl * np.cos(dl)
    return x, y, vis


def slerp_path(lon1, lat1, lon2, lat2, n=48):
    p1 = np.array([math.cos(lat1) * math.cos(lon1), math.cos(lat1) * math.sin(lon1), math.sin(lat1)])
    p2 = np.array([math.cos(lat2) * math.cos(lon2), math.cos(lat2) * math.sin(lon2), math.sin(lat2)])
    om = math.acos(max(-1.0, min(1.0, float(p1 @ p2))))
    out = []
    for i in range(n + 1):
        f = i / n
        if om < 1e-6:
            v = p1
        else:
            v = (math.sin((1 - f) * om) * p1 + math.sin(f * om) * p2) / math.sin(om)
        out.append((math.atan2(v[1], v[0]), math.asin(max(-1, min(1, v[2])))))
    return out


def draw_globe(canvas, theme, cx, cy, R, lon0, lat0, u=1.0):
    ink = theme.color(theme.stroke.get("color", "ink"))
    glow = theme.stroke.get("glow", 0)
    # atmosphere
    atm = skia.Paint(**AA, Shader=skia.GradientShader.MakeRadial(
        skia.Point(cx, cy), R * 1.18, [theme.color("primary", 0.0), theme.color("primary", 0.0), theme.color("primary", 0.35), theme.color("primary", 0.0)],
        [0.0, 0.82, 0.86, 1.0]))
    canvas.drawCircle(cx, cy, R * 1.18, atm)
    canvas.drawCircle(cx, cy, R, skia.Paint(**AA, Color=theme.color("ocean")))
    # graticule
    gp = skia.Paint(**AA, Color=theme.color("ink", 0.12), Style=skia.Paint.kStroke_Style, StrokeWidth=1.5 * u)
    for lon in range(-180, 180, 30):
        lat = np.radians(np.linspace(-90, 90, 37))
        x, y, v = project(np.full_like(lat, math.radians(lon)), lat, lon0, lat0)
        _poly(canvas, cx + R * x, cy - R * y, v, gp, closed=False)
    for latd in range(-60, 90, 30):
        lon = np.radians(np.linspace(-180, 180, 73))
        x, y, v = project(lon, np.full_like(lon, math.radians(latd)), lon0, lat0)
        _poly(canvas, cx + R * x, cy - R * y, v, gp, closed=False)
    # land
    lp = skia.Paint(**AA, Color=theme.color("land"))
    sp = skia.Paint(**AA, Color=ink, Style=skia.Paint.kStroke_Style, StrokeWidth=max(1.5, 2.2 * u), StrokeJoin=skia.Paint.kRound_Join)
    land = skia.Path()
    for poly in land_polygons():
        x, y, v = project(poly[:, 0], poly[:, 1], lon0, lat0)
        if not (v > 0).any():
            continue
        hid = v <= 0
        if hid.any():
            n = np.sqrt(x * x + y * y) + 1e-9
            x = np.where(hid, x / n, x)
            y = np.where(hid, y / n, y)
        pts = [skia.Point(a, b) for a, b in zip(cx + R * x, cy - R * y)]
        land.addPoly(pts, True)
    canvas.save()
    canvas.clipPath(skia.Path.Circle(cx, cy, R), doAntiAlias=True)
    canvas.drawPath(land, lp)
    canvas.drawPath(land, sp)
    # shading
    canvas.drawCircle(cx, cy, R, skia.Paint(**AA, Shader=skia.GradientShader.MakeRadial(
        skia.Point(cx - R * 0.35, cy - R * 0.35), R * 1.6, [skia.Color(255, 255, 255, 40), skia.Color(0, 0, 0, 0), skia.Color(0, 0, 0, 90)],
        [0.0, 0.5, 1.0])))
    canvas.restore()
    rim = skia.Paint(**AA, Color=ink, Style=skia.Paint.kStroke_Style, StrokeWidth=theme.stroke.get("width", 6) * u)
    if glow:
        g = skia.Paint(rim)
        g.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, glow * u))
        canvas.drawCircle(cx, cy, R, g)
    canvas.drawCircle(cx, cy, R, rim)


def _poly(canvas, X, Y, V, paint, closed=False):
    path = skia.Path()
    pen = False
    for x, y, v in zip(X, Y, V):
        if v > 0:
            if pen:
                path.lineTo(x, y)
            else:
                path.moveTo(x, y)
                pen = True
        else:
            pen = False
    canvas.drawPath(path, paint)


def screen_point(lon, lat, lon0, lat0, cx, cy, R, alt=0.0):
    x, y, v = project(np.array([lon]), np.array([lat]), lon0, lat0)
    k = R * (1 + alt)
    return cx + k * float(x[0]), cy - k * float(y[0]), float(v[0])
