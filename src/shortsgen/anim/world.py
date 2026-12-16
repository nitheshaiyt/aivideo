"""Illustrated, procedurally drawn multi-layer worlds with parallax depth.

Each environment is built once (per scene seed) into a few pre-rendered layer images that are wider than the
frame, so the camera can pan/zoom with per-layer parallax at almost no per-frame cost. Small animated details
(clouds, seaweed, twinkling stars, bubbling flasks, volcano smoke...) are drawn live on top of their layer.
Colours are tinted by the theme's "world" block so all themes (flat / neon night / vintage) stay consistent."""
from __future__ import annotations

import math
import random
import re

import numpy as np
import skia

from .easing import clamp, lerp
from .sets import Sets

AA = dict(AntiAlias=True)
ENVS = ["city", "ocean", "space", "forest", "jungle", "desert", "mountains", "ruins", "lab", "sky", "prehistoric",
        # fix-6: everyday / modern sets so a topic never lands in an unrelated place (Tetris was shown in a lab)
        "arcade", "home", "stadium", "kitchen", "street", "office", "classroom", "hospital", "farm", "beach", "studio",
        "tech", "neutral"]
from .kerala import KL_ENVS, KeralaSets, split_env  # noqa: E402  fix-10: Kerala story sets + time/weather variants
ENVS += KL_ENVS
INDOOR = {"lab", "arcade", "home", "kitchen", "office", "classroom", "hospital", "studio", "tech", "neutral"}
DEFAULT_ENV = "neutral"           # unknown / unmatched set -> calm neutral backdrop (was: sky, and often lab)
ENV_ALIASES = {"underwater": "ocean", "sea": "ocean", "deep_sea": "ocean", "reef": "ocean", "beach": "beach",
               "seaside": "beach", "coast": "beach", "island": "beach", "woods": "forest", "rainforest": "jungle",
               "cave": "ruins", "ancient": "ruins", "temple": "ruins", "egypt": "desert", "laboratory": "lab",
               "science_lab": "lab", "school": "classroom", "class": "classroom", "university": "classroom",
               "library": "classroom", "clouds": "sky", "weather": "sky", "dinosaurs": "prehistoric", "volcano": "prehistoric",
               "arctic": "mountains", "snow": "mountains", "town": "street", "street": "street", "village": "street",
               "neighborhood": "street", "neighbourhood": "street", "shop": "street", "market": "street", "cosmos": "space",
               "planet": "space", "farm": "farm", "field": "farm", "countryside": "farm", "body": "hospital",
               "hospital": "hospital", "clinic": "hospital", "medical": "hospital", "gaming": "arcade", "game": "arcade",
               "games": "arcade", "video_game": "arcade", "gaming_room": "arcade", "arcade_room": "arcade",
               "living_room": "home", "house": "home", "bedroom": "home", "room": "home", "stadium": "stadium",
               "sports": "stadium", "sport": "stadium", "arena": "stadium", "gym": "stadium", "field_sports": "stadium",
               "restaurant": "kitchen", "food": "kitchen", "cafe": "kitchen", "workplace": "office", "business": "office",
               "bank": "office", "stage": "studio", "theater": "studio", "theatre": "studio", "concert": "studio",
               "cinema": "studio", "tv_studio": "studio", "music": "studio", "server_room": "tech", "data_center": "tech",
               "datacenter": "tech", "computer": "tech", "internet": "tech", "plain": "neutral", "studio_backdrop": "neutral",
               "abstract": "neutral", "default": "neutral"}

# topic words -> set (first match in this order wins; checked on the topic, then on each scene's narration)
ENV_KEYWORDS = [
    ("arcade", r"video ?games?|gaming|gamer|tetris|minecraft|fortnite|mario|nintendo|playstation|xbox|arcade|esports?|"
               r"pac-?man|game ?boy|console|roblox|pok[eé]mon|zelda|joystick|speedrun"),
    ("stadium", r"football|soccer|cricket|olympic|basketball|tennis|baseball|athlet|stadium|world cup|marathon|"
                r"sprint|boxing|wrestl|rugby|hockey|\bf1\b|formula (?:1|one)|sports?\b|ipl\b|fifa|goalkeeper|referee"),
    ("kitchen", r"\bfood|cook|recipe|kitchen|chef|bak(?:e|ing)|bread|pizza|chocolate|coffee|\btea\b|spice|curry|"
                r"cheese|sugar|restaurant|\bmeal|\bdiet|fruit|vegetable|honey|noodle|rice\b|burger|ice cream|salt\b"),
    ("tech", r"\binternet|computer|\bcloud (?:comput|infra|archit|stor|server)|server|data ?cent|software|"
             r"\bcoding|programm|algorithm|\bai\b|artificial intelligence|machine learning|chatgpt|robot|cyber|hack|"
             r"semiconductor|microchip|processor|\bcpu|\bgpu|wi-?fi|bitcoin|crypto|blockchain|smartphone|\bapps?\b|devops"),
    ("hospital", r"hospital|doctor|surgeon|surgery|medicine|medical|vaccine|virus|disease|patient|nurse|heart attack|"
                 r"cancer|\bblood|immune|antibiotic|pandemic|brain surgery"),
    ("classroom", r"school|classroom|teacher|student|exam|homework|university|college|learn(?:ing)? |"
                  r"alphabet|grammar|language|library|\bmath|education"),
    ("office", r"\boffice|business|company|startup|\bceo\b|economy|stock market|money|salary|\bjob\b|career|"
               r"meeting|brand|marketing|bank|finance|\btax|corporate|billionaire|invest"),
    ("studio", r"\bmusic|\bsong|singer|concert|band\b|movie|film|cinema|hollywood|bollywood|actor|actress|\btv\b|"
               r"television|\bshow\b|series|season \d|netflix|celebrit|theat(?:er|re)|stage|oscar|album|guitar|piano"),
    ("farm", r"\bfarm|agricultur|crop|harvest|cow\b|cattle|chicken|wheat|tractor|village life|milk"),
    ("beach", r"\bbeach|seaside|coast|surf|\bwaves?\b|island|sand\b|lighthouse|tide"),
    ("home", r"\bhome\b|house|living room|bedroom|family|sleep|habit|daily life|everyday|household|pets?\b|\bcat\b|"
             r"\bdog\b|furniture|clean(?:ing)?|morning routine"),
    ("street", r"\btown|street|village|neighbou?rhood|traffic|\bshop|market|\bcar\b|bicycle|\bbus\b|road"),
    ("space", r"\bspace\b|planet|\bstar\b|stars\b|galax|black hole|nasa|\bmoon|mars\b|astronaut|universe|comet|"
              r"asteroid|rocket|satellite|orbit|\bsun\b|solar"),
    ("ocean", r"\bocean|deep sea|underwater|shark|whale|octopus|coral|jellyfish|fish\b|squid|submarine|titanic"),
    ("prehistoric", r"dinosaur|t-?rex|jurassic|prehistoric|fossil|volcano|lava|mammoth|ice age|caveman"),
    ("desert", r"desert|sahara|egypt|pharaoh|pyramid|camel|cactus|mummy"),
    ("ruins", r"ancient|ruins|roman|rome\b|greek|greece|temple|maya|aztec|archaeolog|empire|medieval|castle|knight|viking"),
    ("jungle", r"jungle|rainforest|amazon|monkey|tiger|parrot|snake|frog"),
    ("forest", r"forest|tree|woods|deer|bear\b|owl|mushroom|fungi|insect|\bant\b|bee\b|butterfl"),
    ("mountains", r"mountain|everest|himalaya|arctic|antarctic|glacier|snow|\bice\b|polar|penguin"),
    ("lab", r"\blab\b|laborator|experiment|scientist|chemi|atom|molecule|physics|\bdna\b|gene|quantum|cell\b|"
            r"bacteria|microscope|element|radiation|nuclear"),
    ("sky", r"weather|cloud\b|clouds\b|rain\b|storm|lightning|tornado|hurricane|rainbow|\bbirds?\b|flight|airplane|wind\b"),
    ("city", r"\bcity|cities|skyscraper|metropolis|new york|tokyo|london|dubai|mumbai|urban"),
]
_ENV_RE = [(e, re.compile(p, re.I)) for e, p in ENV_KEYWORDS]


def env_for_text(text: str) -> str | None:
    """Best-fitting set for a piece of text (topic / title / narration), or None when nothing matches."""
    t = str(text or "")
    if not t.strip():
        return None
    best, score = None, 0
    for k, (env, rx) in enumerate(_ENV_RE):
        n = len(rx.findall(t))
        if n and (n > score):
            best, score = env, n
    return best


def env_matches(env: str, text: str) -> bool:
    """True when the narration / topic text gives a reason to be on this set."""
    rx = dict(_ENV_RE).get(env)
    return bool(rx and rx.search(str(text or "")))


def norm_env(name, default=DEFAULT_ENV) -> str:
    n = str(name or "").lower().strip().replace(" ", "_").replace("-", "_")
    if "@" in n or "+" in n:                          # fix-10: "kl_beach@evening+rain" keeps its time/weather variant
        from .kerala import variant_suffix
        base, tod, rain = split_env(n)
        return norm_env(base, default) + variant_suffix(tod, rain)
    if n == "kl_forest":
        return "jungle"
    if n in ENVS:
        return n
    if n in ENV_ALIASES:
        return ENV_ALIASES[n]
    for part in n.split("_"):                         # "gaming_den", "sports_arena" ...
        if part in ENVS:
            return part
        if part in ENV_ALIASES:
            return ENV_ALIASES[part]
    return default if default in ENVS else DEFAULT_ENV


# ----------------------------------------------------------------------------- colour helpers
def _hex(h: str):
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def mixc(a, b, t):
    a, b = (_hex(a) if isinstance(a, str) else a), (_hex(b) if isinstance(b, str) else b)
    return tuple(int(lerp(a[i], b[i], t)) for i in range(3))


def ground_y(W, H) -> float:
    return H * (0.705 if H > W else 0.80)


class Painter:
    """Theme-aware colour/outline factory for world drawing."""

    def __init__(self, theme):
        self.th = theme
        cfg = theme.d.get("world", {})
        self.tint = cfg.get("tint")
        self.amount = float(cfg.get("amount", 0.0)) if self.tint else 0.0
        self.night = bool(cfg.get("night", False))
        oc = cfg.get("outline")
        self.outline = theme.color(oc) if oc else None
        self.ow = float(cfg.get("outline_width", 0))
        self.glow = float(cfg.get("glow", 0))
        self.sat = float(cfg.get("saturation", 1.0))

    def rgb(self, hexc, extra=0.0):
        c = _hex(hexc) if isinstance(hexc, str) else hexc
        if self.sat != 1.0:
            g = sum(c) / 3
            c = tuple(int(g + (v - g) * self.sat) for v in c)
        a = clamp(self.amount + extra)
        if a > 0:
            c = mixc(c, self.tint, a)
        return c

    def col(self, hexc, alpha=1.0, extra=0.0) -> int:
        r, g, b = self.rgb(hexc, extra)
        return skia.Color(r, g, b, int(255 * clamp(alpha)))

    def fill(self, c, path, hexc, alpha=1.0, edge=True, u=1.0, extra=0.0):
        c.drawPath(path, skia.Paint(**AA, Color=self.col(hexc, alpha, extra)))
        if edge and self.outline is not None and self.ow > 0:
            p = skia.Paint(**AA, Color=self.outline, Style=skia.Paint.kStroke_Style, StrokeWidth=self.ow * u,
                           StrokeJoin=skia.Paint.kRound_Join)
            if self.glow:
                g = skia.Paint(p)
                g.setStrokeWidth(self.ow * u * 2.5)
                g.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, self.glow * u))
                c.drawPath(path, g)
            c.drawPath(path, p)


# ----------------------------------------------------------------------------- shape helpers
def wave_path(x0, x1, base, amp, rng, bottom, n=3, step=12.0, sharp=False):
    """Closed hill/dune silhouette along [x0, x1] at height `base` (screen y), filled down to `bottom`."""
    comps = [(rng.uniform(0.6, 2.2) / (x1 - x0) * math.tau * (k + 1), rng.uniform(0, 6.28), amp / (k + 1.2)) for k in range(n)]
    path = skia.Path()
    path.moveTo(x0, bottom)
    x = x0
    while x <= x1 + step:
        y = base
        for f, ph, a in comps:
            s = math.sin(x * f + ph)
            y -= a * (abs(s) * 2 - 1 if sharp else s)
        path.lineTo(x, y)
        x += step
    path.lineTo(x1, bottom)
    path.close()
    return path


def mountain_path(cx, base, w, h, rng):
    path = skia.Path()
    path.moveTo(cx - w / 2, base)
    path.lineTo(cx - w * 0.18, base - h * 0.62 - rng.uniform(0, h * 0.05))
    path.lineTo(cx - w * 0.08, base - h * 0.78)
    path.lineTo(cx, base - h)
    path.lineTo(cx + w * 0.1, base - h * 0.82)
    path.lineTo(cx + w * 0.22, base - h * 0.6)
    path.lineTo(cx + w / 2, base)
    path.close()
    return path


def snowcap_path(cx, base, w, h):
    path = skia.Path()
    path.moveTo(cx - w * 0.135, base - h * 0.7)
    path.lineTo(cx - w * 0.08, base - h * 0.78)
    path.lineTo(cx, base - h)
    path.lineTo(cx + w * 0.1, base - h * 0.82)
    path.lineTo(cx + w * 0.16, base - h * 0.7)
    path.lineTo(cx + w * 0.07, base - h * 0.74)
    path.lineTo(cx + w * 0.02, base - h * 0.68)
    path.lineTo(cx - w * 0.05, base - h * 0.74)
    path.close()
    return path


def cloud_path(x, y, s):
    p = skia.Path()
    for dx, dy, r in ((-0.55, 0.1, 0.32), (-0.2, -0.12, 0.42), (0.22, -0.05, 0.36), (0.55, 0.12, 0.28), (0, 0.15, 0.35)):
        p.addCircle(x + dx * s, y + dy * s, r * s)
    p.addRect(skia.Rect.MakeLTRB(x - 0.55 * s, y + 0.05 * s, x + 0.55 * s, y + 0.42 * s))
    return _simplify(p)


def _simplify(p):
    try:
        out = skia.Simplify(p)
        return out if out is not None else p
    except Exception:
        return p


def round_tree(x, base, h, rng):
    trunk = skia.Path()
    trunk.addRoundRect(skia.Rect.MakeLTRB(x - h * 0.05, base - h * 0.45, x + h * 0.05, base + 4), h * 0.02, h * 0.02)
    crown = skia.Path()
    r = h * 0.3
    for dx, dy, k in ((0, -0.62, 1.0), (-0.22, -0.5, 0.75), (0.22, -0.5, 0.75), (0, -0.82, 0.7)):
        crown.addCircle(x + dx * h, base + dy * h, r * k * rng.uniform(0.9, 1.1))
    return trunk, _simplify(crown)


def pine_tree(x, base, h):
    trunk = skia.Path()
    trunk.addRect(skia.Rect.MakeLTRB(x - h * 0.04, base - h * 0.2, x + h * 0.04, base + 4))
    crown = skia.Path()
    for k in range(3):
        top = base - h * (0.45 + k * 0.22) - h * 0.2
        w = h * (0.36 - k * 0.08)
        yb = base - h * (0.15 + k * 0.22)
        crown.moveTo(x - w, yb)
        crown.lineTo(x, top)
        crown.lineTo(x + w, yb)
        crown.close()
    return trunk, _simplify(crown)


def palm_tree(x, base, h, lean, rng):
    trunk = skia.Path()
    tx, ty = x + lean * h * 0.25, base - h * 0.85
    trunk.moveTo(x - h * 0.035, base + 4)
    trunk.quadTo(x + lean * h * 0.1, base - h * 0.45, tx - h * 0.02, ty)
    trunk.lineTo(tx + h * 0.02, ty)
    trunk.quadTo(x + lean * h * 0.1 + h * 0.06, base - h * 0.45, x + h * 0.035, base + 4)
    trunk.close()
    leaves = skia.Path()
    for k in range(6):
        a = math.radians(-180 + k * 36 + rng.uniform(-8, 8))
        L = h * rng.uniform(0.38, 0.48)
        ex, ey = tx + math.cos(a) * L, ty + math.sin(a) * L * 0.55 + L * 0.25
        mx, my = tx + math.cos(a) * L * 0.5, ty + math.sin(a) * L * 0.5 - h * 0.08
        nx, ny = -math.sin(a) * h * 0.06, math.cos(a) * h * 0.06
        leaves.moveTo(tx, ty)
        leaves.quadTo(mx + nx, my + ny, ex, ey)
        leaves.quadTo(mx - nx, my - ny, tx, ty)
        leaves.close()
    return trunk, _simplify(leaves)


def fern(x, base, h, rng):
    p = skia.Path()
    for k in range(5):
        a = math.radians(-160 + k * 35)
        L = h * rng.uniform(0.7, 1.0)
        ex, ey = x + math.cos(a) * L, base + math.sin(a) * L
        nx, ny = -math.sin(a) * h * 0.12, math.cos(a) * h * 0.12
        p.moveTo(x, base)
        p.quadTo((x + ex) / 2 + nx, (base + ey) / 2 + ny, ex, ey)
        p.quadTo((x + ex) / 2 - nx, (base + ey) / 2 - ny, x, base)
        p.close()
    return _simplify(p)


def column(x, base, w, h, broken=False, rng=None):
    p = skia.Path()
    p.addRect(skia.Rect.MakeLTRB(x - w * 0.65, base - w * 0.25, x + w * 0.65, base + 4))
    top = base - h
    if broken:
        p.moveTo(x - w / 2, base - w * 0.25)
        p.lineTo(x - w / 2, top + h * 0.12)
        p.lineTo(x - w * 0.1, top)
        p.lineTo(x + w * 0.15, top + h * 0.08)
        p.lineTo(x + w / 2, top + h * 0.03)
        p.lineTo(x + w / 2, base - w * 0.25)
        p.close()
    else:
        p.addRect(skia.Rect.MakeLTRB(x - w / 2, top, x + w / 2, base - w * 0.25))
        p.addRect(skia.Rect.MakeLTRB(x - w * 0.7, top - w * 0.3, x + w * 0.7, top))
    return _simplify(p)


def pyramid(x, base, w, h):
    p = skia.Path()
    p.moveTo(x - w / 2, base)
    p.lineTo(x, base - h)
    p.lineTo(x + w / 2, base)
    p.close()
    shade = skia.Path()
    shade.moveTo(x, base - h)
    shade.lineTo(x + w / 2, base)
    shade.lineTo(x + w * 0.08, base)
    shade.close()
    return p, shade


# ----------------------------------------------------------------------------- the world
class World(Sets, KeralaSets):
    def __init__(self, env: str, theme, W: int, H: int, seed: int = 1):
        base, tod, rain = split_env(norm_env(env))       # fix-10: optional time-of-day / weather variant
        self.env, self.th, self.W, self.H = base, theme, W, H
        self.tod, self.rain, self.front = tod, rain, None
        from .quality import of as _quality
        self.q = _quality(theme.d)                       # fix-12: living world / foreground parallax switches
        self.wash = None
        self.u = min(W, H) / 1080
        self.P = Painter(theme)
        self.margin = 0.36
        self.LW = int(W * (1 + self.margin))
        self.gy = ground_y(W, H)
        self.layers: list[tuple[skia.Image, float]] = []
        self.live: list[tuple[float, object]] = []   # (depth, fn(canvas, T, ox))
        self.rng = random.Random(seed * 101 + hash(self.env) % 997)
        self.sky = ("#7FD3FF", "#D7F3FF")
        self.sun = None
        getattr(self, "_build_" + self.env)()
        if tod or rain:
            self._apply_variant(tod, rain)
        top, bot = self.sky
        if self.P.night:  # neon: dark sky from the theme with a horizon glow
            top, bot = theme.pal.get("bg_top", "#0B0221"), theme.pal.get("bg_bottom", "#1A0B3D")
            self.sky_paint = skia.Paint(Shader=skia.GradientShader.MakeLinear(
                [skia.Point(0, 0), skia.Point(0, self.gy)], [theme.color(top), theme.color(bot), theme.color("secondary", 0.55)],
                [0.0, 0.75, 1.0]))
        else:
            self.sky_paint = skia.Paint(Shader=skia.GradientShader.MakeLinear(
                [skia.Point(0, 0), skia.Point(0, self.gy)], [self.P.col(top), self.P.col(bot)]))
        if self.P.night and self.env not in INDOOR | {"space", "ocean"}:
            self._night_stars()
        # sky + sun baked into one opaque backdrop (blitted with kSrc: ~memcpy)
        bs = skia.Surface(self.W, self.H)
        bc = bs.getCanvas()
        bc.drawRect(skia.Rect.MakeWH(self.W, self.H), self.sky_paint)
        if self.sun:
            x, y, r, col, glow = self.sun
            bc.drawCircle(x, y, r * 1.9, skia.Paint(**AA, Color=self.P.col(glow, 0.35)))
            bc.drawCircle(x, y, r * 1.35, skia.Paint(**AA, Color=self.P.col(glow, 0.35)))
            bc.drawCircle(x, y, r, skia.Paint(**AA, Color=self.P.col(col)))
        self.backdrop = bs.makeImageSnapshot()
        try:                                             # fix-12: living backgrounds + foreground parallax layer
            from .living import enhance
            enhance(self, self.q)
        except Exception as e:                           # noqa: BLE001 - never lose the set over a decoration
            import logging
            logging.getLogger("shortsgen.anim").warning("living world skipped (%s): %s", self.env, e)
        self.items = sorted([(d, "img", im) for im, d in self.layers] + [(d, "live", fn) for d, fn in self.live],
                            key=lambda x: x[0])

    # -- layer helpers
    def layer(self, depth: float, fn):
        self._cur_depth = depth                          # fix-12: palms drawn in this layer sway at its depth
        arr = np.zeros((self.H, self.LW, 4), np.uint8)
        surf = skia.Surface(arr, colorType=skia.ColorType.kRGBA_8888_ColorType, alphaType=skia.AlphaType.kPremul_AlphaType)
        c = surf.getCanvas()
        fn(c)
        surf.flushAndSubmit()
        rows = np.nonzero(arr[:, :, 3].max(axis=1))[0]
        if not len(rows):
            return
        y0, y1 = int(rows[0]), int(rows[-1]) + 1   # crop transparent rows: blending them is the main cost
        img = skia.Image.fromarray(np.ascontiguousarray(arr[y0:y1]), colorType=skia.ColorType.kRGBA_8888_ColorType,
                                   alphaType=skia.AlphaType.kPremul_AlphaType)
        self.layers.append(((img, y0), depth))

    def _baked_shadow(self, img, style):
        """(shadow image with `pad` transparent border, pad) for a static layer - computed once per layer image."""
        cache = self.__dict__.setdefault("_shadow_cache", {})
        key = (id(img), style)
        if key in cache:
            return cache[key]
        u = self.u
        if style == "paper":
            dx, dy, sg, col = 10 * u, 13 * u, 2.0 * u, skia.Color(45, 32, 22, 115)
        else:
            dx, dy, sg, col = 5 * u, 9 * u, 12.0 * u, skia.Color(40, 28, 22, 90)
        pad = int(max(abs(dx), abs(dy)) + 3 * sg + 4)
        surf = skia.Surface(img.width() + 2 * pad, img.height() + 2 * pad)
        c = surf.getCanvas()
        c.drawImage(img, pad, pad, skia.SamplingOptions(),
                    skia.Paint(ImageFilter=skia.ImageFilters.DropShadowOnly(dx, dy, sg, sg, col)))
        cache[key] = (surf.makeImageSnapshot(), pad)
        return cache[key]

    def X(self, f):  # layer-space x for a 0..1 fraction of the layer width
        return f * self.LW

    def SX(self, f):  # layer-space x for a 0..1 fraction of the visible frame (centred camera)
        return (self.LW - self.W) / 2 + f * self.W

    def _ground(self, c, col, top_col=None, wavy=6.0):
        p = wave_path(0, self.LW, self.gy, wavy * self.u, self.rng, self.H, n=2)
        self.P.fill(c, p, col, u=self.u)
        if top_col:
            band = wave_path(0, self.LW, self.gy, wavy * self.u, random.Random(3), self.gy + 26 * self.u, n=2)
            c.drawPath(band, skia.Paint(**AA, Color=self.P.col(top_col)))

    def _sun(self, x, y, r, col="#FFE27A", glow="#FFF4C2"):
        self.sun = (x, y, r, col, glow)

    def _clouds_live(self, n=4, y0=0.06, y1=0.3, col="#FFFFFF", alpha=0.9, depth=0.15):
        self._has_clouds = True
        rng = random.Random(self.rng.random())
        items = [(rng.random(), rng.uniform(y0, y1), rng.uniform(0.09, 0.16), rng.uniform(0.006, 0.016)) for _ in range(n)]
        W, H, LW = self.W, self.H, self.LW
        paint = skia.Paint(**AA, Color=self.P.col(col, alpha))

        def fn(c, T, ox):
            for fx, fy, s, sp in items:
                x = ((fx + T * sp) % 1.3 - 0.15) * LW + ox
                c.drawPath(cloud_path(x, fy * H, s * W * (0.9 if H > W else 0.5)), paint)
        self.live.append((depth, fn))

    def _night_stars(self):
        rng = random.Random(9)
        st = [(rng.random() * self.LW, rng.random() * self.gy * 0.7, rng.uniform(1, 3.2), rng.uniform(0, 6.28)) for _ in range(90)]
        col = self.th.color("text")

        def fn(c, T, ox):
            p = skia.Paint(**AA, Color=col)
            for x, y, r, ph in st:
                p.setAlphaf(0.35 + 0.35 * math.sin(T * 2 + ph))
                c.drawCircle(x + ox, y, r * self.u, p)
        self.live.insert(0, (0.03, fn))

    # ----------------------------------------------------------------- environments
    def _build_sky(self):
        self.sky = ("#5BC0FF", "#CDEFFF")
        self._sun(self.W * 0.78, self.H * 0.12, 90 * self.u)
        rng, u, gy = self.rng, self.u, self.gy

        def far(c):
            for k in range(5):
                c.drawPath(cloud_path(self.X(rng.random()), rng.uniform(0.25, 0.5) * self.H, rng.uniform(0.15, 0.25) * self.W),
                           skia.Paint(**AA, Color=self.P.col("#FFFFFF", 0.55)))
            self.P.fill(c, wave_path(0, self.LW, gy - 70 * u, 30 * u, rng, self.H), "#9FD6A8", edge=False, u=u)
        self.layer(0.15, far)

        def near(c):
            self.P.fill(c, wave_path(0, self.LW, gy - 10 * u, 22 * u, rng, self.H), "#6CC46F", u=u)
            for k in range(7):
                x = self.X(rng.random())
                c.drawCircle(x, gy + rng.uniform(20, 120) * u, rng.uniform(5, 9) * u, skia.Paint(**AA, Color=self.P.col(rng.choice(["#FFFFFF", "#FFE066", "#FF8FAB"]))))
        self.layer(0.85, near)
        self._clouds_live(5, 0.05, 0.4, depth=0.25)

    def _build_city(self):
        self.sky = ("#7CC8FF", "#FFE0B8")
        self._sun(self.W * 0.25, self.H * 0.16, 80 * self.u, "#FFD36E")
        rng, u, gy = self.rng, self.u, self.gy
        self._clouds_live(3, 0.05, 0.22, depth=0.12)

        def far(c):
            x = 0
            while x < self.LW:
                w = rng.uniform(70, 150) * u
                h = rng.uniform(0.18, 0.4) * self.H
                c.drawRect(skia.Rect.MakeLTRB(x, gy - h - 40 * u, x + w, gy), skia.Paint(**AA, Color=self.P.col("#A9C6E8")))
                x += w + rng.uniform(0, 12) * u
        self.layer(0.2, far)
        wins = []

        def mid(c):
            x = -20 * u
            cols = ["#5C6BC0", "#7E57C2", "#26A69A", "#EF6C57", "#42A5F5", "#8D6E63"]
            while x < self.LW:
                w = rng.uniform(110, 200) * u
                h = rng.uniform(0.15, 0.32) * self.H
                r = skia.Rect.MakeLTRB(x, gy - h, x + w, gy + 5)
                path = skia.Path()
                path.addRect(r)
                if rng.random() < 0.3:  # pointy roof / antenna
                    path.moveTo(x + w * 0.45, gy - h)
                    path.lineTo(x + w * 0.5, gy - h - 60 * u)
                    path.lineTo(x + w * 0.55, gy - h)
                self.P.fill(c, _simplify(path), rng.choice(cols), u=u)
                for wy in range(int((h - 30 * u) // (46 * u))):
                    for wx in range(int((w - 20 * u) // (40 * u))):
                        rx, ry = x + 18 * u + wx * 40 * u, gy - h + 22 * u + wy * 46 * u
                        on = rng.random() < 0.35
                        c.drawRoundRect(skia.Rect.MakeXYWH(rx, ry, 22 * u, 28 * u), 4 * u, 4 * u,
                                        skia.Paint(**AA, Color=self.P.col("#FFF3B0" if on else "#DDEBFF", 0.95)))
                        if rng.random() < 0.05:
                            wins.append((rx, ry))
                x += w + rng.uniform(8, 30) * u
        self.layer(0.45, mid)

        def near(c):
            self._ground(c, "#7A8899", "#5E6B7A", 2)
            c.drawRect(skia.Rect.MakeLTRB(0, gy + 40 * u, self.LW, gy + 52 * u), skia.Paint(**AA, Color=self.P.col("#FFFFFF", 0.6)))
            for k in range(int(self.LW / (260 * u)) + 1):
                x = k * 260 * u + 60 * u
                t, cr = round_tree(x, gy + 8 * u, 160 * u, rng)
                self.P.fill(c, t, "#8D5A3B", u=u)
                self.P.fill(c, cr, "#5DBB63", u=u)
        self.layer(0.85, near)

        def blink(c, T, ox):
            for k, (x, y) in enumerate(wins):
                if math.sin(T * 1.7 + k * 2.3) > 0.4:
                    c.drawRoundRect(skia.Rect.MakeXYWH(x + ox, y, 22 * u, 28 * u), 4 * u, 4 * u, skia.Paint(**AA, Color=self.P.col("#FFD54F")))
        self.live.append((0.45, blink))

    def _build_ocean(self):
        self.sky = ("#1FA2D6", "#0A3D7A")
        rng, u, gy, H = self.rng, self.u, self.gy, self.H
        self.gy = gy = H * (0.76 if H > self.W else 0.84)

        def far(c):
            for k in range(6):
                x = self.X(rng.random())
                h = rng.uniform(0.12, 0.3) * H
                p = wave_path(x - 220 * u, x + 220 * u, gy - h, 40 * u, rng, H, sharp=True)
                self.P.fill(c, p, "#145E8C", edge=False, u=u)
            self.P.fill(c, wave_path(0, self.LW, gy - 40 * u, 25 * u, rng, H), "#1C6E96", edge=False, u=u)
        self.layer(0.2, far)

        def near(c):
            self._ground(c, "#F2D59B", "#E5C27C", 8)
            for k in range(9):
                x = self.X(rng.random())
                kind = rng.random()
                if kind < 0.4:  # coral fan
                    p = skia.Path()
                    for j in range(6):
                        a = math.radians(-150 + j * 24)
                        p.moveTo(x, gy + 10 * u)
                        p.quadTo(x + math.cos(a) * 50 * u, gy + math.sin(a) * 80 * u, x + math.cos(a) * 95 * u, gy + math.sin(a) * 140 * u)
                    pp = skia.Paint(**AA, Color=self.P.col(rng.choice(["#FF6F91", "#FF9671", "#FFC75F", "#C34A9B"])),
                                    Style=skia.Paint.kStroke_Style, StrokeWidth=16 * u, StrokeCap=skia.Paint.kRound_Cap)
                    c.drawPath(p, pp)
                elif kind < 0.7:  # rock
                    r = skia.Path()
                    r.addOval(skia.Rect.MakeXYWH(x - 70 * u, gy - 40 * u, 140 * u, 80 * u))
                    self.P.fill(c, r, "#6D7B8D", u=u)
                else:  # shell / starfish dot
                    c.drawCircle(x, gy + rng.uniform(30, 120) * u, 12 * u, skia.Paint(**AA, Color=self.P.col("#FF8A65")))
        self.layer(0.85, near)
        weeds = [(self.X(rng.random()), rng.uniform(140, 300) * u, rng.uniform(0, 6.28), rng.choice(["#2E9E5B", "#3FBF6F", "#1F7A4A"])) for _ in range(9)]

        def live(c, T, ox):
            # light rays
            for k in range(5):
                x = (k * 0.22 + 0.05) * self.W + math.sin(T * 0.3 + k) * 40 * u
                p = skia.Path()
                p.moveTo(x - 30 * u, 0); p.lineTo(x + 30 * u, 0); p.lineTo(x + 180 * u, gy); p.lineTo(x + 40 * u, gy); p.close()
                c.drawPath(p, skia.Paint(**AA, Color=self.P.col("#FFFFFF", 0.06 + 0.03 * math.sin(T + k))))
            for x, h, ph, col in weeds:
                p = skia.Path()
                p.moveTo(x + ox, gy + 20 * u)
                for s in range(1, 7):
                    f = s / 6
                    p.lineTo(x + ox + math.sin(T * 1.6 + ph + f * 3) * 30 * u * f, gy + 20 * u - h * f)
                c.drawPath(p, skia.Paint(**AA, Color=self.P.col(col), Style=skia.Paint.kStroke_Style, StrokeWidth=18 * u,
                                         StrokeCap=skia.Paint.kRound_Cap, StrokeJoin=skia.Paint.kRound_Join))
        self.live.append((0.6, live))

    def _build_space(self):
        self.sky = ("#0B1033", "#2A1B5C")
        rng, u, H = self.rng, self.u, self.H
        stars = [(rng.random() * self.LW, rng.random() * H, rng.uniform(1, 3.5), rng.uniform(0, 6.28)) for _ in range(160)]

        def neb(c):
            for k in range(5):
                c.drawCircle(self.X(rng.random()), rng.random() * H, rng.uniform(0.15, 0.35) * self.W,
                             skia.Paint(**AA, Color=self.P.col(rng.choice(["#7B2FF7", "#FF2BD6", "#00B4D8"]), 0.22),
                                        MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 80 * u)))
            for x, y, r, ph in stars:
                c.drawCircle(x, y, r * u * 0.7, skia.Paint(**AA, Color=self.P.col("#FFFFFF", 0.6)))
        self.layer(0.05, neb)

        def planets(c):
            x, y, r = self.SX(0.78), H * 0.16, 0.17 * self.W
            ring = skia.Path(); ring.addOval(skia.Rect.MakeLTRB(x - r * 1.8, y - r * 0.35, x + r * 1.8, y + r * 0.35))
            c.drawPath(ring, skia.Paint(**AA, Color=self.P.col("#FFD08A"), Style=skia.Paint.kStroke_Style, StrokeWidth=14 * u))
            pl = skia.Path(); pl.addCircle(x, y, r)
            self.P.fill(c, pl, "#FF9F68", u=u)
            for k in range(3):
                c.save(); c.clipPath(pl, True)
                c.drawRect(skia.Rect.MakeLTRB(x - r, y - r * 0.5 + k * r * 0.45, x + r, y - r * 0.32 + k * r * 0.45), skia.Paint(**AA, Color=self.P.col("#E57A4E")))
                c.restore()
            front = skia.Path(); front.addArc(skia.Rect.MakeLTRB(x - r * 1.8, y - r * 0.35, x + r * 1.8, y + r * 0.35), 10, 160)
            c.drawPath(front, skia.Paint(**AA, Color=self.P.col("#FFD08A"), Style=skia.Paint.kStroke_Style, StrokeWidth=14 * u))
            m = skia.Path(); m.addCircle(self.SX(0.15), H * 0.42, 0.06 * self.W)
            self.P.fill(c, m, "#B8C4D6", u=u)
            for k in range(4):
                c.drawCircle(self.SX(0.15) + rng.uniform(-0.04, 0.04) * self.W, H * 0.42 + rng.uniform(-0.03, 0.03) * self.W, 8 * u, skia.Paint(**AA, Color=self.P.col("#8E9BB0")))
        self.layer(0.2, planets)

        def live(c, T, ox):
            p = skia.Paint(**AA, Color=self.P.col("#FFFFFF"))
            for x, y, r, ph in stars[::3]:
                p.setAlphaf(clamp(0.4 + 0.6 * math.sin(T * 2.5 + ph)))
                c.drawCircle(x + ox, y, r * u, p)
            ph = (T % 6) / 1.2
            if ph < 1:  # shooting star
                sx, sy = self.W * (0.1 + ph * 0.6), H * (0.05 + ph * 0.18)
                c.drawLine(sx, sy, sx - 120 * u, sy - 36 * u, skia.Paint(**AA, Color=self.P.col("#FFFFFF", 1 - ph), StrokeWidth=4 * u, StrokeCap=skia.Paint.kRound_Cap))
        self.live.append((0.05, live))

        gy = self.gy = ground_y(self.W, H)       # a little moon to stand on

        def moon(c):
            R = self.LW * 1.6
            cx = self.LW / 2
            body = skia.Path(); body.addCircle(cx, gy - 40 * u + R, R)
            self.P.fill(c, body, "#B9B4D6", u=u)
            sh = skia.Path(); sh.addCircle(cx, gy + 70 * u + R, R)
            c.save(); c.clipPath(body, True)
            c.drawPath(sh, skia.Paint(**AA, Color=self.P.col("#9C96C4")))
            for k in range(16):
                x = rng.random() * self.LW
                y = gy + rng.uniform(-0.01, 0.2) * H
                r = rng.uniform(18, 70) * u
                c.drawOval(skia.Rect.MakeLTRB(x - r, y - r * 0.34, x + r, y + r * 0.34), skia.Paint(**AA, Color=self.P.col("#7F78AD")))
                c.drawOval(skia.Rect.MakeLTRB(x - r * 0.8, y - r * 0.2, x + r * 0.8, y + r * 0.3), skia.Paint(**AA, Color=self.P.col("#8F89BB")))
            c.restore()
        self.layer(0.85, moon)

    def _trees(self, kind, depth_layers):
        rng, u, gy = self.rng, self.u, self.gy
        for depth, n, hsc, cols, yoff in depth_layers:
            def draw(c, n=n, hsc=hsc, cols=cols, yoff=yoff):
                if yoff > 0:
                    self.P.fill(c, wave_path(0, self.LW, gy - yoff * u, 30 * u, rng, self.H), cols[1], edge=False, u=u)
                for k in range(n):
                    x = (k + rng.uniform(0.1, 0.9)) / n * self.LW
                    h = hsc * self.H * rng.uniform(0.75, 1.15)
                    base = gy - yoff * u + rng.uniform(0, 20) * u
                    if kind == "pine":
                        t, cr = pine_tree(x, base, h)
                    elif kind == "palm":
                        t, cr = palm_tree(x, base, h, rng.uniform(-1, 1), rng)
                    else:
                        t, cr = round_tree(x, base, h, rng)
                    self.P.fill(c, t, cols[2], edge=depth > 0.5, u=u)
                    self.P.fill(c, cr, cols[0], edge=depth > 0.5, u=u)
            self.layer(depth, draw)

    def _build_forest(self):
        self.sky = ("#8ED8FF", "#E6F8E0")
        self._sun(self.W * 0.75, self.H * 0.1, 70 * self.u)
        self._clouds_live(3, 0.05, 0.2, depth=0.1)
        self._trees("round", [(0.15, 9, 0.22, ("#9CCB9A", "#B5DDB0", "#9CCB9A"), 90), (0.4, 7, 0.3, ("#5FAE5F", "#7BC27A", "#7A5236"), 40)])

        def near(c):
            self._ground(c, "#62B85A", "#4FA348", 8)
            for k in range(14):
                x = self.X(self.rng.random())
                c.drawPath(fern(x, self.gy + self.rng.uniform(10, 60) * self.u, 60 * self.u, self.rng), skia.Paint(**AA, Color=self.P.col("#3E9440")))
            for k in range(10):
                c.drawCircle(self.X(self.rng.random()), self.gy + self.rng.uniform(40, 200) * self.u, 8 * self.u,
                             skia.Paint(**AA, Color=self.P.col(self.rng.choice(["#FFFFFF", "#FFD54F", "#FF7AA2"]))))
        self.layer(0.85, near)

    def _build_jungle(self):
        self.sky = ("#6FD3B5", "#D9F7C8")
        rng, u = self.rng, self.u
        self._trees("palm", [(0.15, 7, 0.32, ("#4E9C6E", "#6DB58A", "#4E9C6E"), 80)])
        self._trees("round", [(0.4, 6, 0.36, ("#2F8F4E", "#3FA35E", "#5B3A22"), 30)])

        def near(c):
            self._ground(c, "#3E8E3A", "#2F7A2C", 10)
            for k in range(12):
                c.drawPath(fern(self.X(rng.random()), self.gy + rng.uniform(0, 70) * u, rng.uniform(70, 120) * u, rng), skia.Paint(**AA, Color=self.P.col(rng.choice(["#2E7D32", "#43A047", "#1B5E20"]))))
        self.layer(0.85, near)
        vines = [(self.X(rng.random()), rng.uniform(0.15, 0.35) * self.H, rng.uniform(0, 6.28)) for _ in range(7)]

        def live(c, T, ox):
            for x, L, ph in vines:
                p = skia.Path()
                p.moveTo(x + ox, -10)
                sw = math.sin(T * 1.2 + ph) * 25 * u
                p.quadTo(x + ox + sw, L * 0.5, x + ox + sw * 1.6, L)
                c.drawPath(p, skia.Paint(**AA, Color=self.P.col("#2E7D32"), Style=skia.Paint.kStroke_Style, StrokeWidth=9 * u, StrokeCap=skia.Paint.kRound_Cap))
                for j in range(4):
                    f = (j + 1) / 5
                    lx, ly = x + ox + sw * 1.6 * f * f, L * f
                    c.drawOval(skia.Rect.MakeXYWH(lx - 4 * u, ly - 12 * u, 26 * u, 16 * u), skia.Paint(**AA, Color=self.P.col("#43A047")))
        self.live.append((0.5, live))

    def _build_desert(self):
        self.sky = ("#FFB86B", "#FFE8B0")
        self._sun(self.W * 0.7, self.H * 0.14, 120 * self.u, "#FFF1A8")
        rng, u, gy = self.rng, self.u, self.gy

        def far(c):
            self.P.fill(c, wave_path(0, self.LW, gy - 140 * u, 50 * u, rng, self.H), "#F2B880", edge=False, u=u)
            for k in range(2):
                p, s = pyramid(self.SX(0.2 + k * 0.6), gy - 100 * u, 360 * u, 230 * u)
                self.P.fill(c, p, "#E7A96B", edge=False, u=u)
                c.drawPath(s, skia.Paint(**AA, Color=self.P.col("#C98A52")))
        self.layer(0.15, far)

        def mid(c):
            self.P.fill(c, wave_path(0, self.LW, gy - 50 * u, 40 * u, rng, self.H), "#F5C27D", edge=False, u=u)
        self.layer(0.4, mid)

        def near(c):
            self._ground(c, "#F9D38F", "#EFC27A", 14)
            for k in range(4):
                x, h = self.X(rng.random()), rng.uniform(120, 200) * u
                p = skia.Path()
                p.addRoundRect(skia.Rect.MakeLTRB(x - 18 * u, gy - h, x + 18 * u, gy + 10 * u), 18 * u, 18 * u)
                p.addRoundRect(skia.Rect.MakeLTRB(x - 60 * u, gy - h * 0.6, x - 40 * u, gy - h * 0.3), 10 * u, 10 * u)
                p.addRect(skia.Rect.MakeLTRB(x - 60 * u, gy - h * 0.38, x - 10 * u, gy - h * 0.3))
                p.addRoundRect(skia.Rect.MakeLTRB(x + 40 * u, gy - h * 0.8, x + 60 * u, gy - h * 0.45), 10 * u, 10 * u)
                p.addRect(skia.Rect.MakeLTRB(x + 10 * u, gy - h * 0.53, x + 60 * u, gy - h * 0.45))
                self.P.fill(c, _simplify(p), "#4CAF50", u=u)
        self.layer(0.85, near)

        def heat(c, T, ox):
            for k in range(4):
                y = gy - 30 * u - k * 40 * u
                x = ((T * 0.05 + k * 0.3) % 1.2 - 0.1) * self.W
                c.drawLine(x, y, x + 140 * u, y, skia.Paint(**AA, Color=self.P.col("#FFFFFF", 0.25), StrokeWidth=4 * u, StrokeCap=skia.Paint.kRound_Cap))
        self.live.append((0.5, heat))

    def _build_mountains(self):
        self.sky = ("#7EC8F5", "#E9F6FF")
        rng, u, gy = self.rng, self.u, self.gy
        self._clouds_live(4, 0.05, 0.3, depth=0.12)

        def far(c):
            for k in range(5):
                x = self.X(k / 4)
                w, h = rng.uniform(0.6, 0.9) * self.W, rng.uniform(0.25, 0.38) * self.H
                self.P.fill(c, mountain_path(x, gy - 60 * u, w, h, rng), "#8FA9CC", edge=False, u=u)
                c.drawPath(snowcap_path(x, gy - 60 * u, w, h), skia.Paint(**AA, Color=self.P.col("#FFFFFF")))
        self.layer(0.12, far)

        def mid(c):
            for k in range(6):
                x = self.X((k + 0.5) / 6)
                w, h = rng.uniform(0.45, 0.6) * self.W, rng.uniform(0.14, 0.22) * self.H
                self.P.fill(c, mountain_path(x, gy - 10 * u, w, h, rng), "#6D8EB3", edge=False, u=u)
        self.layer(0.3, mid)
        self._trees("pine", [(0.55, 10, 0.12, ("#2F7D5B", "#3F8F68", "#5B3A22"), 10)])

        def near(c):
            self._ground(c, "#78C27A", "#62AE64", 8)
        self.layer(0.85, near)

    def _build_ruins(self):
        self.sky = ("#FF9A8B", "#FFE0A3")
        self._sun(self.W * 0.3, self.H * 0.2, 110 * self.u, "#FFF0B3")
        rng, u, gy = self.rng, self.u, self.gy

        def far(c):
            self.P.fill(c, wave_path(0, self.LW, gy - 120 * u, 40 * u, rng, self.H), "#D99A7A", edge=False, u=u)
            p, s = pyramid(self.SX(0.78), gy - 90 * u, 420 * u, 280 * u)
            self.P.fill(c, p, "#C98B6B", edge=False, u=u)
            c.drawPath(s, skia.Paint(**AA, Color=self.P.col("#B0745A")))
        self.layer(0.15, far)

        def mid(c):
            x0 = self.SX(0.02)
            base = gy - 10 * u
            # temple: steps + columns + broken pediment
            c.drawRect(skia.Rect.MakeLTRB(x0 - 40 * u, base - 30 * u, x0 + 620 * u, base + 10 * u), skia.Paint(**AA, Color=self.P.col("#E8D5B0")))
            for k in range(6):
                self.P.fill(c, column(x0 + k * 115 * u, base - 30 * u, 54 * u, rng.uniform(260, 330) * u, broken=k in (2, 5)), "#F1E3C6", u=u)
            arch = skia.Path()
            ax = self.SX(0.88)
            arch.addRect(skia.Rect.MakeLTRB(ax - 120 * u, base - 260 * u, ax + 120 * u, base))
            hole = skia.Path(); hole.addRoundRect(skia.Rect.MakeLTRB(ax - 70 * u, base - 190 * u, ax + 70 * u, base + 5), 70 * u, 70 * u)
            arch = skia.Op(arch, hole, skia.PathOp.kDifference_PathOp) or arch
            self.P.fill(c, arch, "#E0C9A0", u=u)
        self.layer(0.45, mid)

        def near(c):
            self._ground(c, "#D9B98C", "#C9A877", 6)
            for k in range(8):
                r = skia.Path()
                x = self.X(rng.random())
                r.addRoundRect(skia.Rect.MakeXYWH(x, gy + rng.uniform(10, 120) * u, rng.uniform(50, 110) * u, 40 * u), 10 * u, 10 * u)
                self.P.fill(c, r, "#BFA27A", u=u)
        self.layer(0.85, near)
        self._clouds_live(2, 0.05, 0.2, "#FFF5E6", depth=0.1)

    def _build_lab(self):
        self.sky = ("#DDE8F0", "#C7D6E2")
        rng, u, gy, H = self.rng, self.u, self.gy, self.H
        flasks = []

        def wall(c):
            for k in range(int(self.LW / (90 * u)) + 1):  # wall panels
                c.drawRect(skia.Rect.MakeXYWH(k * 90 * u, 0, 4 * u, gy), skia.Paint(**AA, Color=self.P.col("#B9CAD8", 0.6)))
            # window + chalkboard
            win = skia.Path(); win.addRoundRect(skia.Rect.MakeXYWH(self.SX(0.04), H * 0.12, 260 * u, 300 * u), 16 * u, 16 * u)
            self.P.fill(c, win, "#9ED8FF", u=u)
            c.drawLine(self.SX(0.04) + 130 * u, H * 0.12, self.SX(0.04) + 130 * u, H * 0.12 + 300 * u, skia.Paint(**AA, Color=self.P.col("#FFFFFF"), StrokeWidth=10 * u))
            bx = self.SX(0.5) - 60 * u
            board = skia.Path(); board.addRoundRect(skia.Rect.MakeXYWH(bx, H * 0.1, 460 * u, 280 * u), 12 * u, 12 * u)
            self.P.fill(c, board, "#2F5D50", u=u)
            chalk = skia.Paint(**AA, Color=self.P.col("#FFFFFF", 0.8), Style=skia.Paint.kStroke_Style, StrokeWidth=5 * u, StrokeCap=skia.Paint.kRound_Cap)
            for k in range(4):
                y = H * 0.1 + 60 * u + k * 55 * u
                path = skia.Path(); path.moveTo(bx + 40 * u, y)
                for j in range(1, 12):
                    path.lineTo(bx + 40 * u + j * 30 * u, y + math.sin(j * 1.3 + k) * 10 * u)
                c.drawPath(path, chalk)
            c.drawCircle(bx + 380 * u, H * 0.1 + 140 * u, 50 * u, chalk)
            # shelves with flasks
            for s in range(2):
                sy = H * (0.36 + s * 0.12) if H > self.W else H * (0.5 + s * 0.12)
                sx0 = self.SX(0.02 + s * 0.5) if H > self.W else self.SX(0.05 + s * 0.6)
                c.drawRect(skia.Rect.MakeXYWH(sx0, sy, 420 * u, 14 * u), skia.Paint(**AA, Color=self.P.col("#8D6E63")))
                for k in range(5):
                    fx = sx0 + 40 * u + k * 80 * u
                    col = rng.choice(["#4DD0E1", "#FF7043", "#AED581", "#BA68C8", "#FFD54F"])
                    fl = skia.Path()
                    fl.moveTo(fx - 12 * u, sy - 80 * u); fl.lineTo(fx + 12 * u, sy - 80 * u); fl.lineTo(fx + 12 * u, sy - 50 * u)
                    fl.lineTo(fx + 32 * u, sy); fl.lineTo(fx - 32 * u, sy); fl.lineTo(fx - 12 * u, sy - 50 * u); fl.close()
                    self.P.fill(c, fl, "#EAF6FF", u=u)
                    liq = skia.Path(); liq.moveTo(fx - 22 * u, sy - 22 * u); liq.lineTo(fx + 22 * u, sy - 22 * u); liq.lineTo(fx + 30 * u, sy - 3 * u); liq.lineTo(fx - 30 * u, sy - 3 * u); liq.close()
                    c.drawPath(liq, skia.Paint(**AA, Color=self.P.col(col)))
                    flasks.append((fx, sy - 80 * u, col))
        self.layer(0.25, wall)

        def floor(c):
            c.drawRect(skia.Rect.MakeLTRB(0, gy, self.LW, H), skia.Paint(**AA, Color=self.P.col("#9FB3C4")))
            for k in range(int(self.LW / (120 * u)) + 2):
                c.drawLine(k * 120 * u, gy, k * 120 * u - 200 * u, H, skia.Paint(**AA, Color=self.P.col("#8AA0B3"), StrokeWidth=4 * u))
            c.drawRect(skia.Rect.MakeLTRB(0, gy - 8 * u, self.LW, gy + 6 * u), skia.Paint(**AA, Color=self.P.col("#7D93A6")))
        self.layer(0.85, floor)

        def bubbles(c, T, ox):
            for k, (x, y, col) in enumerate(flasks):
                for j in range(3):
                    ph = (T * 0.8 + j / 3 + k * 0.37) % 1
                    c.drawCircle(x + ox + math.sin(ph * 9 + k) * 6 * u, y - ph * 90 * u, (6 - ph * 4) * u, skia.Paint(**AA, Color=self.P.col(col, 1 - ph)))
        self.live.append((0.25, bubbles))

    def _build_prehistoric(self):
        self.sky = ("#FF9E5E", "#FFE2A8")
        rng, u, gy = self.rng, self.u, self.gy
        vx, vtop = self.SX(0.68), gy - 0.3 * self.H

        def far(c):
            v = skia.Path()
            v.moveTo(vx - 380 * u, gy - 40 * u); v.lineTo(vx - 70 * u, vtop); v.lineTo(vx + 70 * u, vtop); v.lineTo(vx + 380 * u, gy - 40 * u); v.close()
            self.P.fill(c, v, "#8A5A44", edge=False, u=u)
            lava = skia.Path(); lava.moveTo(vx - 70 * u, vtop); lava.lineTo(vx + 70 * u, vtop); lava.lineTo(vx + 40 * u, vtop + 50 * u)
            lava.lineTo(vx + 10 * u, vtop + 140 * u); lava.lineTo(vx - 20 * u, vtop + 60 * u); lava.lineTo(vx - 50 * u, vtop + 40 * u); lava.close()
            c.drawPath(lava, skia.Paint(**AA, Color=self.P.col("#FF5722")))
            self.P.fill(c, wave_path(0, self.LW, gy - 60 * u, 30 * u, rng, self.H), "#B98B5E", edge=False, u=u)
        self.layer(0.12, far)
        self._trees("palm", [(0.4, 6, 0.3, ("#5E8C3A", "#7FA650", "#6B4A2E"), 20)])

        def near(c):
            self._ground(c, "#A3B85A", "#8DA348", 10)
            for k in range(10):
                c.drawPath(fern(self.X(rng.random()), gy + rng.uniform(0, 60) * u, rng.uniform(70, 130) * u, rng), skia.Paint(**AA, Color=self.P.col("#4E7D2A")))
        self.layer(0.85, near)

        def smoke(c, T, ox):
            for k in range(6):
                ph = (T * 0.25 + k / 6) % 1
                x = vx + ox + math.sin(ph * 4 + k) * 40 * u + ph * 80 * u
                c.drawCircle(x, vtop - ph * 0.25 * self.H, (40 + ph * 110) * u, skia.Paint(**AA, Color=self.P.col("#6D6D6D", 0.45 * (1 - ph))))
        self.live.append((0.12, smoke))

    # ----------------------------------------------------------------- draw
    def draw(self, canvas, T, cam: dict | None = None):
        cam = cam or {}
        zoom, px, py = cam.get("zoom", 1.0), cam.get("x", 0.0), cam.get("y", 0.0)
        W, H = self.W, self.H
        canvas.drawImage(self.backdrop, 0, 0, skia.SamplingOptions(), skia.Paint(BlendMode=skia.BlendMode.kSrc))
        base_ox = -(self.LW - W) / 2
        fx, fy = cam.get("fx", W / 2), cam.get("fy", H * 0.45)
        lin = skia.SamplingOptions(skia.FilterMode.kLinear)
        style = str(self.th.d.get("render_style") or "default").lower()
        shadow = None
        if style in ("paper", "clay"):           # fix-6 paper-cut / clay: each layer is a stacked cut-out with a shadow
            u = self.u
            shadow = (skia.ImageFilters.DropShadow(10 * u, 13 * u, 2.0 * u, 2.0 * u, skia.Color(45, 32, 22, 115))
                      if style == "paper" else
                      skia.ImageFilters.DropShadow(5 * u, 9 * u, 12.0 * u, 12.0 * u, skia.Color(40, 28, 22, 90)))
        for depth, kind, obj in self.items:
            ox = base_ox - px * depth
            s = 1 + (zoom - 1) * depth if depth >= 0.4 else 1.0   # far layers only pan (cheap blits)
            scaled = abs(s - 1) > 1e-3
            baked = None
            if shadow is not None and kind == "img":
                baked = self._baked_shadow(obj[0], style)      # static layer: shadow rendered once, then just blitted
            # live (animated) layers get no shadow: a per-frame drop-shadow layer costs ~140 ms
            if scaled:
                canvas.save()
                canvas.translate(fx, fy - py * depth)
                canvas.scale(s, s)
                canvas.translate(-fx, -fy)
            elif py:
                canvas.save()
                canvas.translate(0, -py * depth)
            if kind == "img":
                img, y0 = obj
                if baked is not None:
                    sh_img, pad = baked
                    canvas.drawImage(sh_img, ox - pad, y0 - pad, lin)
                if scaled:
                    canvas.drawImage(img, ox, y0, lin)
                else:
                    canvas.drawImage(img, round(ox), y0)
            else:
                obj(canvas, T, ox)  # live fns get the layer->screen offset (incl. parallax)
            if scaled or py:
                canvas.restore()
        if self.wash:                             # fix-10: evening / night / rain colour wash over the whole set
            col, a = self.wash
            canvas.drawRect(skia.Rect.MakeWH(W, H), skia.Paint(Color=self.P.col(col, a)))


_CACHE: dict = {}


def get_world(env, theme, W, H, seed=1) -> World:
    key = (norm_env(env), theme.name, W, H, seed)
    w = _CACHE.get(key)
    if w is None:
        if len(_CACHE) >= 6:
            _CACHE.pop(next(iter(_CACHE)))
        w = _CACHE[key] = World(env, theme, W, H, seed)
    return w
