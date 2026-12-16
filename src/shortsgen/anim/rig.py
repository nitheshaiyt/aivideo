"""Rigged 2D vector cartoon characters.

Front-facing puppet with head, torso, two-bone IK arms and legs, hands and shoes. Faces have blinking eyes that
look at things, expressive brows, and a mouth that lip-syncs to Edge-TTS word timings (vowel-aware visemes).
Poses: idle, point, wave, walk, shrug, gasp, think, cheer, present, hold. They blend in with overshoot.
Motion: anticipation, squash-and-stretch landings, breathing, secondary motion (hair, coat tails, hat wobble).
Roles are outfits plus props on one rig: narrator, scientist, explorer, kid, astronaut, diver, doctor, engineer,
king, pharaoh, roman, knight, pirate, caveman, viking. All colours and outlines follow the theme's "rig" block."""
from __future__ import annotations

import math
import random
import re

import skia

from .easing import clamp, easeOutBack, easeOutElastic, lerp

AA = dict(AntiAlias=True)
POSES = ["idle", "point", "wave", "walk", "shrug", "gasp", "think", "cheer", "present", "hold"]
EXPRESSIONS = ["happy", "surprised", "worried", "thinking"]
ROLES = ["narrator", "scientist", "explorer", "kid", "astronaut", "diver", "doctor", "engineer",
         "king", "pharaoh", "roman", "knight", "pirate", "caveman", "viking",
         # fix-6: modern / everyday roles so the outfit fits the topic (no lab coat in a video about Tetris)
         "gamer", "chef", "athlete", "businessperson", "teacher", "farmer"]
ENERGETIC = {"cheer", "gasp"}
ROLE_ALIASES = {"host": "narrator", "presenter": "narrator", "person": "narrator", "professor_teacher": "teacher",
                "tutor": "teacher", "lecturer": "teacher", "librarian": "teacher", "player": "gamer", "streamer": "gamer",
                "programmer": "gamer", "coder": "gamer", "developer": "gamer", "hacker": "gamer", "youtuber": "gamer",
                "cook": "chef", "baker": "chef", "waiter": "chef", "sportsman": "athlete", "sportsperson": "athlete",
                "footballer": "athlete", "runner": "athlete", "cricketer": "athlete", "coach": "athlete",
                "businessman": "businessperson", "businesswoman": "businessperson", "ceo": "businessperson",
                "manager": "businessperson", "entrepreneur": "businessperson", "banker": "businessperson",
                "investor": "businessperson", "office_worker": "businessperson", "lawyer": "businessperson",
                "farmhand": "farmer", "villager": "farmer",
                "researcher": "scientist", "professor": "scientist", "chemist": "scientist", "biologist": "scientist",
                "archaeologist": "explorer", "adventurer": "explorer", "traveler": "explorer", "child": "kid",
                "student": "kid", "girl": "kid", "boy": "kid", "cosmonaut": "astronaut", "nurse": "doctor",
                "surgeon": "doctor", "builder": "engineer", "worker": "engineer", "inventor": "engineer",
                "emperor": "king", "queen": "king", "monarch": "king", "egyptian": "pharaoh", "cleopatra": "pharaoh",
                "greek": "roman", "philosopher": "roman", "caesar": "roman", "soldier": "knight", "medieval": "knight",
                "sailor": "pirate", "captain": "pirate", "caveperson": "caveman", "prehistoric": "caveman",
                "norse": "viking", "historical": "roman", "historical_figure": "roman"}
EXPR_ALIASES = {"excited": "happy", "smile": "happy", "joy": "happy", "shocked": "surprised", "amazed": "surprised",
                "scared": "worried", "sad": "worried", "nervous": "worried", "curious": "thinking", "confused": "thinking"}
POSE_ALIASES = {"talk": "idle", "stand": "idle", "explain": "present", "show": "present", "jump": "cheer",
                "celebrate": "cheer", "run": "walk", "wonder": "think", "hmm": "think", "shock": "gasp"}

SKINS = ["#F6C9A7", "#E3A87F", "#C68A62", "#8D5A3B", "#FFDCC2", "#B57850"]
HAIRS = ["#3B2A20", "#1E1B1A", "#7A4A24", "#D9A441", "#A23E2B", "#4A3B33"]


def norm(v, allowed, aliases, default):
    v = str(v or "").lower().strip().replace(" ", "_")
    if v in allowed:
        return v
    if v in aliases:
        return aliases[v]
    vv = v.replace("_", "")
    for k in sorted(list(allowed) + list(aliases), key=len, reverse=True):   # "cave person" -> caveman
        kk = k.replace("_", "")
        if len(kk) >= 4 and (kk in vv or vv in kk and len(vv) >= 4):
            return aliases.get(k, k)
    for k in allowed:
        if len(v) >= 4 and v[:4] == k[:4]:
            return k
    return default


# ----------------------------------------------------------------------------- lip-sync
_VOWELS = re.compile(r"[aeiouy]+")


def viseme(words: list[dict], t: float) -> tuple[float, float]:
    """(openness 0..1, roundness 0..1) of the mouth at scene-local time t."""
    for w in words:
        s, e = w["start"], w["end"]
        if s - 0.02 <= t <= e + 0.02:
            word = re.sub(r"[^a-z]", "", str(w["word"]).lower()) or "a"
            groups = _VOWELS.findall(word) or ["a"]
            k = len(groups)
            ph = clamp((t - s) / max(0.06, e - s)) * k
            i = min(k - 1, int(ph))
            frac = ph - int(ph) if ph < k else 1.0
            v = groups[i]
            opn = math.sin(math.pi * clamp(frac)) ** 0.6
            rnd = 1.0 if v[0] in "ouw" else 0.0
            amp = 1.0 if v[0] in "ao" else (0.75 if v[0] in "u" else 0.6)
            return opn * amp, rnd
    return 0.0, 0.0


# ----------------------------------------------------------------------------- IK
def _polyline(pts):
    p = skia.Path()
    p.moveTo(*pts[0])
    for q in pts[1:]:
        p.lineTo(*q)
    return p


def ik2(sx, sy, tx, ty, l1, l2, bend):
    """Two-bone IK. Returns elbow (ex, ey) and the clamped end point. bend=+1/-1 picks the elbow side."""
    dx, dy = tx - sx, ty - sy
    d = math.hypot(dx, dy)
    d2 = clamp(d, abs(l1 - l2) + 1e-4, l1 + l2 - 1e-4)
    if d > 1e-6:
        tx, ty = sx + dx / d * d2, sy + dy / d * d2
    base = math.atan2(ty - sy, tx - sx)
    cosA = clamp((l1 * l1 + d2 * d2 - l2 * l2) / (2 * l1 * d2), -1, 1)
    a = base + bend * math.acos(cosA)
    return (sx + l1 * math.cos(a), sy + l1 * math.sin(a)), (tx, ty)


# ----------------------------------------------------------------------------- outfits
def outfit_for(role: str, rng: random.Random, pal: dict) -> dict:
    skin = rng.choice(SKINS)
    hair = rng.choice(HAIRS)
    o = dict(skin=skin, hair=hair, hair_style=rng.choice(["short", "spiky", "bob", "curly", "bun"]),
             shirt=pal.get("primary", "#3D5AFE"), pants="#2E3A59", shoes="#2B2B2B", hat=None, coat=None,
             beard=None, prop=None, head=1.0, scale=1.0, goggles=False, helmet=False, mask=False,
             collar=None, sash=None, cape=None, backpack=None, stripes=None, belt=None, eyepatch=False,
             tie=None, apron=None, headband=None, glasses=False, headphones=None,
             skirt=None, plaid=None, offshoulder=False, freckles=False, flower=None, species=None, lashes=False,
             skirt_long=False, skirt_border=None)
    if role == "narrator":
        o.update(shirt=pal.get("primary", "#3D5AFE"), pants="#283149", hair_style=rng.choice(["short", "spiky", "bob"]),
                 collar="#FFFFFF")
    elif role == "scientist":
        o.update(coat="#FFFFFF", shirt=pal.get("secondary", "#FF3D7F"), pants="#37474F", goggles=True,
                 hair_style=rng.choice(["bald", "bob", "curly"]), hair=rng.choice(["#BDBDBD", "#3B2A20", "#7A4A24"]), prop="flask")
    elif role == "explorer":
        o.update(shirt="#C8A165", pants="#7B5E3B", shoes="#5D4037", hat="safari", backpack="#8D6E63",
                 beard=rng.choice([None, "mustache"]), prop="magnifier", belt="#5D4037")
    elif role == "kid":
        o.update(shirt=pal.get("accent", "#FFD600"), pants="#1E88E5", head=1.18, scale=0.78, hat=rng.choice(["cap", None]),
                 hair_style=rng.choice(["spiky", "bob", "bun", "curly"]), shoes="#E53935")
    elif role == "astronaut":
        o.update(shirt="#F5F5F5", pants="#E0E0E0", shoes="#9E9E9E", helmet=True, backpack="#CFD8DC",
                 collar=pal.get("secondary", "#FF3D7F"), hair_style="short")
    elif role == "diver":
        o.update(shirt="#00897B", pants="#00695C", shoes="#FFB300", mask=True, hair_style="short", backpack="#FFB300")
    elif role == "doctor":
        o.update(shirt="#4DB6AC", pants="#4DB6AC", coat="#FFFFFF", prop="clipboard", collar="#26A69A")
    elif role == "engineer":
        o.update(shirt="#FF9800", pants="#455A64", hat="hardhat", prop="wrench", stripes="#FFF59D", shoes="#5D4037")
    elif role == "king":
        o.update(shirt="#C62828", pants="#4A148C", hat="crown", cape="#B71C1C", beard="full", collar="#FFFFFF",
                 hair=rng.choice(["#7A4A24", "#BDBDBD", "#3B2A20"]), prop="scepter", belt="#FFC107")
    elif role == "pharaoh":
        o.update(shirt="#FFF8E1", pants="#FFF8E1", hat="nemes", collar="#FFC107", shoes="#C49A3A", prop="crook",
                 skin=rng.choice(["#C68A62", "#B57850", "#8D5A3B"]), belt="#1E88E5")
    elif role == "roman":
        o.update(shirt="#FAFAFA", pants="#FAFAFA", hat="laurel", sash="#C62828", shoes="#8D6E63", prop="scroll",
                 hair_style="curly")
    elif role == "knight":
        o.update(shirt="#B0BEC5", pants="#90A4AE", shoes="#78909C", hat="knight", prop="sword",
                 collar=pal.get("primary", "#3D5AFE"), belt="#6D4C41")
    elif role == "pirate":
        o.update(shirt="#FFFFFF", stripes="#D32F2F", pants="#3E2723", hat="tricorn", beard="full", eyepatch=True,
                 prop="telescope", belt="#5D4037", hair="#1E1B1A")
    elif role == "caveman":
        o.update(shirt="#A1764B", pants="#A1764B", shoes=None, hair_style="curly", beard="full", prop="club",
                 stripes="#7A5230", hair="#4A3B33")
    elif role == "gamer":
        o.update(shirt=rng.choice(["#5E35B1", "#263238", "#00897B", "#C2185B"]), pants="#37474F", shoes="#ECEFF1",
                 headphones=rng.choice(["#212121", "#E53935", "#29B6F6"]), glasses=rng.random() < 0.4,
                 hair_style=rng.choice(["short", "spiky", "curly", "bob"]))
    elif role == "chef":
        o.update(shirt="#FAFAFA", pants="#424242", shoes="#2B2B2B", hat="toque", apron="#FFFFFF", collar="#E53935",
                 prop="spoon")
    elif role == "athlete":
        o.update(shirt=rng.choice(["#E53935", "#1E88E5", "#43A047", "#FB8C00"]), pants="#263238", shoes="#FFFFFF",
                 headband="#FFFFFF", stripes=None, hair_style=rng.choice(["short", "spiky", "bun"]), prop="ball")
    elif role == "businessperson":
        o.update(shirt="#FFFFFF", coat=rng.choice(["#263238", "#37474F", "#283593"]), pants="#263238", shoes="#3E2723",
                 tie=rng.choice(["#C62828", "#1565C0", "#6A1B9A"]), hair_style=rng.choice(["short", "bob", "bun"]),
                 prop="briefcase")
    elif role == "teacher":
        o.update(shirt=pal.get("primary", "#3D5AFE"), coat=rng.choice(["#8D6E63", "#5D4037", "#607D8B"]), pants="#37474F",
                 glasses=True, hair_style=rng.choice(["bun", "short", "bob", "curly"]), prop="book")
    elif role == "farmer":
        o.update(shirt="#D84315", stripes="#FFAB91", pants="#1565C0", shoes="#5D4037", hat="straw", belt="#5D4037")
    elif role == "viking":
        o.update(shirt="#6D4C41", pants="#4E342E", hat="viking", beard="full", hair=rng.choice(["#D9A441", "#A23E2B"]),
                 belt="#3E2723", prop="axe", collar="#9E9E9E")
    return o


# ----------------------------------------------------------------------------- character
class Character:
    def __init__(self, theme, role="narrator", pose="idle", expression="happy", seed=0, facing=1, outfit=None):
        self.th = theme
        self.role = norm(role, ROLES, ROLE_ALIASES, "narrator")
        self.pose = norm(pose, POSES, POSE_ALIASES, "idle")
        self.expr = norm(expression, EXPRESSIONS, EXPR_ALIASES, "happy")
        self.facing = 1 if facing >= 0 else -1
        rng = random.Random(seed * 31 + ROLES.index(self.role) * 7 + 3)
        self.o = outfit or outfit_for(self.role, rng, theme.pal)
        ov = (theme.d.get("cast") or {}).get(self.role)       # per-video look (cast.py), never repeated
        if outfit is None and isinstance(ov, dict):
            self.o = {**self.o, **ov}
        cfg = theme.d.get("rig", {})
        self.ink = theme.color(cfg.get("outline", theme.d.get("character", {}).get("outline", "ink")))
        self.ow = 0.011 * float(cfg.get("outline_scale", 1.0))
        self.glow = float(cfg.get("glow", 0))
        self.tint = cfg.get("tint")
        self.tamt = float(cfg.get("amount", 0)) if self.tint else 0.0
        self.blush = cfg.get("blush", True)
        self.blink_ph = rng.uniform(0, 3)
        self.blink_per = rng.uniform(2.6, 4.2)
        from .quality import of as _quality
        q = _quality(theme.d)
        self.gestures = bool(q.get("gestures", True))
        self.voice = 0.0                      # fix-12: current loudness of this character's voice (0 = silent)
        # fix-12: natural blinks - irregular gaps (2-6 s) and an occasional double blink, precomputed per character
        # (stateless lookups -> identical in every parallel render segment)
        self._blinks: list[float] = []
        if q.get("blinks", True):
            br = random.Random(seed * 131 + 17)
            bt = br.uniform(0.4, 2.5)
            while bt < 900:
                self._blinks.append(bt)
                if br.random() < 0.16:
                    self._blinks.append(bt + 0.24)
                bt += br.uniform(2.0, 6.0)
        self.hand_R = (0.0, 0.0)
        self.hand_L = (0.0, 0.0)
        self.head_top = (0.0, -1.0)
        self.beats: list[float] = []          # scene-local times of stressed words (nods / beat gestures)
        self.talking_hand = False
        self.style = str(theme.d.get("render_style") or "default").lower()   # fix-6: stickman | paper | clay | default

    # -- colour
    def C(self, hexc, a=1.0) -> int:
        h = hexc.lstrip("#")
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        if self.tamt:
            t = self.tint.lstrip("#")
            tr, tg, tb = int(t[0:2], 16), int(t[2:4], 16), int(t[4:6], 16)
            r, g, b = int(lerp(r, tr, self.tamt)), int(lerp(g, tg, self.tamt)), int(lerp(b, tb, self.tamt))
        return skia.Color(r, g, b, int(255 * a))

    def shade(self, hexc, k=0.82):
        h = hexc.lstrip("#")
        r, g, b = (int(int(h[i:i + 2], 16) * k) for i in (0, 2, 4))
        return f"#{r:02X}{g:02X}{b:02X}"

    # -- primitives (unit space: 1.0 = character height)
    def fillp(self, c, path, col, outline=True, a=1.0):
        if self.style == "paper" and a >= 0.99:
            self._paper_under(c, path, closed=True)
        clay = self.style == "clay" and a >= 0.99 and isinstance(col, str)
        if clay:
            c.save()
            c.translate(self.ow * 0.7, self.ow * 1.6)
            c.drawPath(path, skia.Paint(AntiAlias=True, Color=skia.Color(45, 32, 25, 60)))
            c.restore()
            c.drawPath(path, skia.Paint(AntiAlias=True, Color=self.C(self.shade(col, 0.74))))   # darker plasticine rim
        c.drawPath(path, skia.Paint(**AA, Color=self.C(col, a) if isinstance(col, str) else col))
        if clay:
            c.save()
            c.clipPath(path, skia.ClipOp.kIntersect, True)
            c.translate(self.ow * 0.9, self.ow * 1.0)          # lit from top-left: body shifted down-right leaves a rim
            c.drawPath(path, skia.Paint(**AA, Color=self.C(col)))
            c.translate(-self.ow * 2.6, -self.ow * 3.0)
            hp = skia.Paint(AntiAlias=True, Color=skia.Color(255, 255, 255, 80), Style=skia.Paint.kStroke_Style,
                            StrokeWidth=self.ow * 1.6, StrokeCap=skia.Paint.kRound_Cap)
            c.drawPath(path, hp)
            c.restore()
        if outline:
            self.outline(c, path)

    # -- fix-7: style-specific material treatment of the character parts
    def _paper_under_limb(self, c, path, width, base):
        c.save()
        c.translate(self.ow * 1.1, self.ow * 1.6)
        c.drawPath(path, skia.Paint(**AA, **base, Color=skia.Color(70, 52, 36, 70), StrokeWidth=width + self.ow * 3.2))
        c.restore()
        c.drawPath(path, skia.Paint(**AA, **base, Color=skia.Color(250, 244, 228), StrokeWidth=width + self.ow * 3.2,
                                    PathEffect=skia.DiscretePathEffect.Make(self.ow * 2.2, self.ow * 0.45, 7)))

    def _clay_limb(self, c, path, width, col, base):
        """Plasticine limb: chunkier, soft contact shadow, darker rim on the shaded side, specular streak."""
        w = width * 1.8
        c.save()
        c.translate(self.ow * 0.8, self.ow * 1.8)
        c.drawPath(path, skia.Paint(**AA, **base, Color=skia.Color(40, 30, 25, 55), StrokeWidth=w + self.ow * 1.2))
        c.restore()
        c.drawPath(path, skia.Paint(**AA, **base, Color=self.C(self.shade(col, 0.72)) if isinstance(col, str) else col, StrokeWidth=w))
        c.save()
        c.translate(-self.ow * 0.35, -self.ow * 0.45)
        c.drawPath(path, skia.Paint(**AA, **base, Color=self.C(col), StrokeWidth=w * 0.86))
        c.restore()
        c.save()
        c.translate(-w * 0.18, -w * 0.2)
        c.drawPath(path, skia.Paint(**AA, **base, Color=skia.Color(255, 255, 255, 120), StrokeWidth=w * 0.22))
        c.restore()

    def _paper_under(self, c, path, closed=True):
        """Cut-paper: a slightly offset drop shadow of this layer plus a cream cut-paper
        border (torn edge) under the fill, so each part reads as a separate paper cut-out."""
        shadow = getattr(self, "_pshadow", None)
        if shadow is None:
            shadow = self._pshadow = skia.Paint(AntiAlias=True, Color=skia.Color(70, 52, 36, 70))
            edge = skia.Paint(AntiAlias=True, Color=skia.Color(250, 244, 228), Style=skia.Paint.kStroke_Style,
                              StrokeWidth=self.ow * 3.2, StrokeJoin=skia.Paint.kRound_Join,
                              PathEffect=skia.DiscretePathEffect.Make(self.ow * 2.2, self.ow * 0.45, 7))
            self._pedge = edge
        if not closed:
            shadow = skia.Paint(shadow)
            shadow.setStyle(skia.Paint.kStroke_Style)
        c.save()
        c.translate(self.ow * 1.1, self.ow * 1.6)
        c.drawPath(path, shadow)
        c.restore()
        c.drawPath(path, self._pedge)

    def outline(self, c, path, w=None):
        if self.style == "paper":   # no thin cartoon ink line: the cut-paper border drawn by fillp is the edge
            return
        if self.style == "clay":    # plasticine: no hard ink line, the shaded rim gives the volume
            return
        p = skia.Paint(**AA, Color=self.ink, Style=skia.Paint.kStroke_Style, StrokeWidth=w or self.ow,
                       StrokeJoin=skia.Paint.kRound_Join, StrokeCap=skia.Paint.kRound_Cap)
        if self.glow:
            g = skia.Paint(p)
            g.setStrokeWidth((w or self.ow) * 2.2)
            g.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, self.glow * 0.0012))
            c.drawPath(path, g)
        c.drawPath(path, p)

    def limb(self, c, pts, width, col):
        path = skia.Path()
        path.moveTo(*pts[0])
        for p in pts[1:]:
            path.lineTo(*p)
        base = dict(Style=skia.Paint.kStroke_Style, StrokeCap=skia.Paint.kRound_Cap, StrokeJoin=skia.Paint.kRound_Join)
        if self.style == "paper":
            self._paper_under_limb(c, path, width, base)
        elif self.style == "clay":
            self._clay_limb(c, path, width, col, base)
            return
        if self.glow:
            c.drawPath(path, skia.Paint(**AA, **base, Color=self.ink, StrokeWidth=width + self.ow * 4,
                                        MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, self.glow * 0.0012)))
        c.drawPath(path, skia.Paint(**AA, **base, Color=self.ink, StrokeWidth=width + self.ow * 2))
        c.drawPath(path, skia.Paint(**AA, **base, Color=self.C(col), StrokeWidth=width))

    def circle(self, c, x, y, r, col, outline=True):
        p = skia.Path()
        p.addCircle(x, y, r)
        self.fillp(c, p, col, outline)

    # -- pose solver ---------------------------------------------------------
    def blink_amount(self, t: float) -> float:
        """1 = eyes open, 0 = closed. fix-12: irregular blink times; the old fixed period is the fallback."""
        if self._blinks:
            import bisect
            i = bisect.bisect_right(self._blinks, t) - 1
            if i >= 0:
                d = t - self._blinks[i]
                if d < 0.16:
                    return 1.0 - math.sin(clamp(d / 0.16) * math.pi)
            return 1.0
        bt = (t + self.blink_ph) % self.blink_per
        return 1.0 - (math.sin(clamp(bt / 0.16) * math.pi) if bt < 0.16 else 0.0)

    def solve(self, t: float, enter: float = 0.0) -> dict:
        """Joint targets (unit space, facing right) for time t (scene-local); `enter` = when the pose starts."""
        pose = self.pose
        sway = math.sin(t * 1.6 + self.blink_ph) * 0.006
        breath = math.sin(t * 2.2) * 0.006
        J = dict(hip_y=-0.34 * self._leg_k(), lean=sway * 60, crouch=0.0, jump=0.0, sx=1.0, sy=1.0 + breath,
                 head_tilt=math.sin(t * 1.3 + 1) * 2.5, shoulder=0.0,
                 R=(0.165, -0.325), L=(-0.165, -0.325), FR=(0.075, 0.0), FL=(-0.075, 0.0), gaze=(0.0, 0.0),
                 hand_R="mitt", hand_L="mitt", walk=False)
        p = t - enter
        k = easeOutBack(clamp(p / 0.45), 2.0) if p > 0 else 0.0     # overshoot blend into the pose
        R, L = J["R"], J["L"]
        if pose == "point":
            R = (0.42, -0.80 + math.sin(t * 2) * 0.01)
            J["hand_R"] = "point"
            J["gaze"] = (0.8, -0.5)
            J["lean"] += 3
        elif pose == "wave":
            # three friendly waves, then the hand comes down to a relaxed open gesture
            wv = clamp(1 - (p - 2.1) / 0.6) if p > 2.1 else 1.0
            sw = math.sin(t * 6.5) * 0.05 * wv
            R = (lerp(0.36, 0.30 + sw, wv), lerp(-0.52, -0.93, wv))
            J["hand_R"] = "open"
            J["head_tilt"] += 4 * wv
        elif pose == "shrug":
            cyc = math.sin(math.pi * clamp(p / 1.3)) if p > 0 else 0.0     # one shrug, then rest
            cyc = max(cyc, 0.25 if p > 1.3 else 0.0)
            R, L = (0.30, -0.52 - cyc * 0.04), (-0.30, -0.52 - cyc * 0.04)
            J["hand_R"] = J["hand_L"] = "open"
            J["shoulder"] = -0.025 * cyc
            J["head_tilt"] += 9 * cyc
        elif pose == "gasp":
            # hands to the cheeks for a beat, then down to the chest (one reaction, no hopping)
            hk_ = clamp(1 - (p - 1.3) / 0.6) if p > 1.3 else 1.0
            R, L = (lerp(0.15, 0.11, hk_), lerp(-0.6, -0.74, hk_)), (lerp(-0.15, -0.11, hk_), lerp(-0.6, -0.74, hk_))
            J["lean"] -= 6 * hk_
            J["gaze"] = (0.0, -0.2 * hk_)
        elif pose == "think":
            R, L = (0.035, -0.675), (0.10, -0.50)
            J["head_tilt"] += 7
            J["gaze"] = (0.6, -0.9)
        elif pose == "cheer":
            # arms up once, then they come down to a happy open stance
            up = clamp(1 - (p - 1.4) / 0.7) if p > 1.4 else 1.0
            R, L = (lerp(0.36, 0.33, up), lerp(-0.52, -0.96, up)), (lerp(-0.3, -0.33, up), lerp(-0.5, -0.96, up))
            J["hand_R"] = J["hand_L"] = "open"
        elif pose == "present":
            R = (0.38, -0.52 + math.sin(t * 2.2) * 0.01)
            J["hand_R"] = "open"
            J["gaze"] = (0.7, 0.0)
        elif pose == "hold":
            R = (0.24, -0.50)
            J["gaze"] = (0.5, 0.1)
        elif pose == "walk":
            J["walk"] = True
        # blend from idle with overshoot
        J["R"] = (lerp(J["R"][0], R[0], k), lerp(J["R"][1], R[1], k))
        J["L"] = (lerp(J["L"][0], L[0], k), lerp(J["L"][1], L[1], k))
        if k < 0.5 and pose in ("point", "present", "hold"):
            J["hand_R"] = "mitt"
        # walking cycle (front view): alternating foot lifts, counter arm swing, body bob
        if J["walk"]:
            ph = t * 5.2
            J["FR"] = (0.075, -max(0.0, math.sin(ph)) * 0.07)
            J["FL"] = (-0.075, -max(0.0, -math.sin(ph)) * 0.07)
            J["jump"] += abs(math.sin(ph)) * 0.018
            J["R"] = (0.165, -0.33 - math.sin(ph) * 0.05)
            J["L"] = (-0.165, -0.33 + math.sin(ph) * 0.05)
            J["lean"] += math.sin(ph) * 2.5
        # cheer: ONE small hop at the start, then it settles (it used to hop every 0.75 s for the whole shot)
        if pose == "cheer" and 0 < p < 1.0:
            J.update(self._jump(p, 0.1, 0.38, 0.035))
        self._life(J, t, p)
        return J

    def _life(self, J, t, p):
        """Natural idle life on top of any pose: nods on stressed words, a slow look-around, a free-hand beat
        gesture while talking. All eased and small, so characters never freeze and never fidget."""
        beats = self.beats
        if beats:
            # nod: a soft dip of the head ~0.1 s after a stressed word starts, fading over 0.45 s
            k = 0.0
            for b in beats:
                d = t - b
                if 0 <= d < 0.45:
                    k = max(k, math.sin(math.pi * d / 0.45))
                elif d < 0:
                    break
            J["head_tilt"] += 3.2 * k
            J["head_nod"] = 0.012 * k
            if self.pose in ("idle", "present", "point", "hold", "think") and self.talking_hand:
                # the free (left) hand lifts a touch on the beat, like a speaker emphasising a word
                lx, ly = J["L"]
                J["L"] = (lx - 0.03 * k, ly - 0.07 * k)
                if k > 0.25:
                    J["hand_L"] = "open"
        v = self.voice if self.gestures else 0.0
        if v > 0.05:
            # fix-12: the voice drives small head bobs and a soft free-hand beat (louder = a touch more), always eased
            J["head_tilt"] += 1.6 * v * math.sin(t * 4.3 + self.blink_ph)
            J["head_nod"] = J.get("head_nod", 0.0) + 0.006 * v * (0.5 + 0.5 * math.sin(t * 6.1))
            if self.talking_hand and self.pose in ("idle", "present", "hold", "think"):
                lx, ly = J["L"]
                J["L"] = (lx - 0.02 * v, ly - 0.05 * v * (0.6 + 0.4 * math.sin(t * 3.7)))
                if v > 0.45:
                    J["hand_L"] = "open"
        elif self.gestures and not self.talking_hand:
            # listeners: an occasional slow nod while someone else talks
            J["head_tilt"] += 1.2 * max(0.0, math.sin(t * 0.9 + self.blink_ph * 3)) ** 8
        # slow look-around every few seconds (eyes lead, head follows a little)
        look = math.sin(t * 0.55 + self.blink_ph * 2)
        if abs(look) > 0.85 and J["gaze"] == (0.0, 0.0):
            J["gaze"] = (0.35 * math.copysign(1, look), -0.05)
        J["head_tilt"] += J["gaze"][0] * 2.5

    def _leg_k(self):
        return 1.0

    @staticmethod
    def _jump(p, ant, air, h):
        """Anticipation (squash down), airborne (stretch), landing squash with elastic settle."""
        if p < ant:
            q = p / ant
            return dict(crouch=0.03 * q, sy=1 - 0.12 * q, sx=1 + 0.08 * q, jump=0.0)
        if p < ant + air:
            q = (p - ant) / air
            return dict(crouch=0.0, jump=h * 4 * q * (1 - q), sy=1.1 - 0.1 * q, sx=0.93 + 0.07 * q)
        q = clamp((p - ant - air) / 0.35)
        sq = (1 - easeOutElastic(q)) * 0.16
        return dict(crouch=0.0, jump=0.0, sy=1 - sq, sx=1 + sq * 0.7)

    # -- draw ----------------------------------------------------------------
    def draw(self, canvas, x, y, H, t, enter=0.0, mouth=(0.0, 0.0), gaze=None, alpha=1.0, extra_y=0.0,
             squash=None):
        """Draw with feet at (x, y) and height H px. mouth=(open, round) from viseme(); gaze=(-1..1, -1..1)."""
        o = self.o
        H = H * o["scale"]
        J = self.solve(t, enter)
        if squash:
            J["sx"] *= squash[0]
            J["sy"] *= squash[1]
        if gaze is not None:
            J["gaze"] = gaze
        c = canvas
        c.save()
        c.translate(x, y + extra_y - J["jump"] * H)
        c.rotate(J["lean"] * 0.25 * self.facing)
        c.scale(H * J["sx"] * self.facing, H * J["sy"])
        if alpha < 0.995:
            c.saveLayerAlpha(None, int(255 * clamp(alpha)))
        if self.style == "clay":
            # slight plasticine squash-and-stretch: slow, smooth breathing of the volume (kept subtle so motion stays soothing)
            k = math.sin(t * 2.2 + self.blink_ph) * 0.018
            c.save()
            c.scale(1 + k, 1 - k)
        if self.style == "stickman":
            self._stickman(c, J, t, mouth)
        else:
            self._body(c, J, t, mouth)
        if alpha < 0.995:
            c.restore()
        if self.style == "clay":
            c.restore()
        c.restore()
        # world-space hand positions (for held / pointed-at objects)
        f = self.facing
        cosl, sinl = math.cos(math.radians(J["lean"] * 0.25 * f)), math.sin(math.radians(J["lean"] * 0.25 * f))

        def W(px, py):
            px, py = px * H * J["sx"] * f, py * H * J["sy"]
            return (x + px * cosl - py * sinl, y + extra_y - J["jump"] * H + px * sinl + py * cosl)
        self.hand_R = W(*self._hand_R)
        self.hand_L = W(*self._hand_L)
        self.head_top = W(0, -1.0)
        self.mouth_pt = W(0, -0.71)
        return J

    def _body(self, c, J, t, mouth):
        o = self.o
        hk = o["head"]
        crouch = J["crouch"]
        hip_y = -0.34 + crouch
        sh_y = -0.60 + crouch + J["shoulder"]
        # secondary motion: lagging bob for hair/coat/hat
        lag = math.sin((t - 0.12) * 2.2) * 0.006 + (J["jump"] * 0.4)
        # ---- back layers
        if o["cape"]:
            cape = skia.Path()
            flap = math.sin(t * 2.4) * 0.02 + lag
            cape.moveTo(-0.13, sh_y)
            cape.cubicTo(-0.2, -0.3, -0.24 - flap, -0.1, -0.2 - flap, 0.0)
            cape.lineTo(0.2 + flap, 0.0)
            cape.cubicTo(0.24 + flap, -0.1, 0.2, -0.3, 0.13, sh_y)
            cape.close()
            self.fillp(c, cape, o["cape"])
        if o["backpack"]:
            bp = skia.Path()
            bp.addRoundRect(skia.Rect.MakeLTRB(-0.16, sh_y + 0.02, 0.16, hip_y - 0.02), 0.05, 0.05)
            self.fillp(c, bp, o["backpack"])
        # ---- legs (IK, knees bend outward)
        for side, F in ((1, J["FR"]), (-1, J["FL"])):
            hx = side * 0.055
            fx, fy = F[0], F[1] - 0.035
            d = math.hypot(fx - hx, fy - hip_y)
            slack = max(0.0, 0.305 - d)          # front view: a lifted foot foreshortens; knee only nudges out
            kx = (hx + fx) / 2 + side * slack * 0.45
            ky = (hip_y + fy) / 2
            col = o["pants"]
            if self.role == "caveman":
                col = o["skin"]
            self.limb(c, [(hx, hip_y), (kx, ky), (fx, fy)], 0.07, col)
            if o["shoes"]:
                sh = skia.Path()
                sh.addRoundRect(skia.Rect.MakeLTRB(fx - 0.045 + side * 0.012, fy - 0.01, fx + 0.045 + side * 0.012, fy + 0.04), 0.025, 0.025)
                self.fillp(c, sh, o["shoes"])
            else:
                self.circle(c, fx + side * 0.01, fy + 0.015, 0.035, o["skin"])
        # ---- torso
        torso = skia.Path()
        torso.moveTo(-0.13, sh_y + 0.02)
        torso.quadTo(-0.14, sh_y - 0.03, -0.09, sh_y - 0.035)
        torso.lineTo(0.09, sh_y - 0.035)
        torso.quadTo(0.14, sh_y - 0.03, 0.13, sh_y + 0.02)
        torso.lineTo(0.12, hip_y + 0.03)
        torso.quadTo(0.0, hip_y + 0.07, -0.12, hip_y + 0.03)
        torso.close()
        self.fillp(c, torso, o["shirt"])
        c.save()
        c.clipPath(torso, True)
        if o["stripes"]:
            for k in range(6):
                yy = sh_y + 0.02 + k * 0.05
                c.drawRect(skia.Rect.MakeLTRB(-0.2, yy, 0.2, yy + 0.022), skia.Paint(**AA, Color=self.C(o["stripes"])))
        if o["sash"]:
            s = skia.Path()
            s.moveTo(-0.15, sh_y - 0.02); s.lineTo(-0.08, sh_y - 0.04); s.lineTo(0.16, hip_y + 0.02); s.lineTo(0.08, hip_y + 0.06); s.close()
            c.drawPath(s, skia.Paint(**AA, Color=self.C(o["sash"])))
        if o.get("plaid") == "shirt":
            self._plaid(c, o["shirt"], sh_y - 0.05, hip_y + 0.08, 0.14)
        if o.get("offshoulder"):                      # fix-9: bare shoulders / wide neckline in skin colour
            ns = skia.Path()
            ns.moveTo(-0.16, sh_y - 0.05); ns.lineTo(0.16, sh_y - 0.05); ns.lineTo(0.16, sh_y + 0.01)
            ns.quadTo(0.08, sh_y + 0.045, 0.0, sh_y + 0.04); ns.quadTo(-0.08, sh_y + 0.045, -0.16, sh_y + 0.01); ns.close()
            c.drawPath(ns, skia.Paint(**AA, Color=self.C(o["skin"])))
        if self.role == "caveman":
            s = skia.Path()
            s.moveTo(-0.2, sh_y + 0.05); s.lineTo(0.05, sh_y - 0.05); s.lineTo(0.2, sh_y - 0.05); s.lineTo(0.2, sh_y + 0.02); s.lineTo(-0.2, sh_y + 0.16); s.close()
            c.drawPath(s, skia.Paint(**AA, Color=self.C(o["skin"])))
        c.restore()
        if o.get("skirt"):                            # fix-9: skirt over the legs, hem sways with the idle motion
            sw = lag * 0.8
            sk = skia.Path()
            sk.moveTo(-0.125, hip_y - 0.03); sk.lineTo(0.125, hip_y - 0.03)
            if o.get("skirt_long"):                   # fix-10: ankle-length mundu / saree / long skirt
                hem = -0.035
                sk.lineTo(0.16 + sw, hem); sk.quadTo(0.0, hem + 0.02, -0.16 + sw, hem); sk.close()
            else:
                sk.lineTo(0.205 + sw, hip_y + 0.19); sk.quadTo(0.0, hip_y + 0.23, -0.205 + sw, hip_y + 0.19); sk.close()
            self.fillp(c, sk, o["skirt"])
            if o.get("skirt_border"):                 # kasavu (gold) border line near the hem
                c.save(); c.clipPath(sk, True)
                yb = -0.075 if o.get("skirt_long") else hip_y + 0.16
                c.drawRect(skia.Rect.MakeLTRB(-0.3, yb, 0.3, yb + 0.022), skia.Paint(**AA, Color=self.C(o["skirt_border"])))
                c.restore()
            if o.get("plaid") == "skirt":
                c.save(); c.clipPath(sk, True)
                self._plaid(c, o["skirt"], hip_y - 0.04, hip_y + 0.24, 0.23)
                c.restore()
            c.drawRect(skia.Rect.MakeLTRB(-0.127, hip_y - 0.035, 0.127, hip_y - 0.012),
                       skia.Paint(**AA, Color=self.C(self.shade(o["skirt"], 0.72))))
        if o["coat"]:
            for side in (-1, 1):
                cp = skia.Path()
                tail = lag * side * 0.5
                cp.moveTo(side * 0.03, sh_y - 0.03)
                cp.lineTo(side * 0.1, sh_y - 0.035)
                cp.quadTo(side * 0.145, sh_y - 0.02, side * 0.14, sh_y + 0.03)
                cp.lineTo(side * (0.16 + tail), hip_y + 0.13)
                cp.lineTo(side * 0.035, hip_y + 0.13)
                cp.close()
                self.fillp(c, cp, o["coat"])
            if self.role == "doctor":
                st = skia.Path()
                st.moveTo(-0.05, sh_y - 0.02); st.quadTo(-0.06, sh_y + 0.12, 0.0, sh_y + 0.14); st.quadTo(0.06, sh_y + 0.12, 0.05, sh_y - 0.02)
                c.drawPath(st, skia.Paint(**AA, Color=self.C("#455A64"), Style=skia.Paint.kStroke_Style, StrokeWidth=0.01))
                c.drawCircle(0.0, sh_y + 0.145, 0.016, skia.Paint(**AA, Color=self.C("#90A4AE")))
        if o["belt"]:
            c.drawRect(skia.Rect.MakeLTRB(-0.125, hip_y - 0.005, 0.125, hip_y + 0.025), skia.Paint(**AA, Color=self.C(o["belt"])))
        if o["collar"]:
            col = skia.Path()
            col.moveTo(-0.07, sh_y - 0.035); col.quadTo(0, sh_y + 0.04, 0.07, sh_y - 0.035); col.close()
            self.fillp(c, col, o["collar"])
        if o.get("tie"):
            tie = skia.Path()
            tie.moveTo(-0.018, sh_y - 0.02); tie.lineTo(0.018, sh_y - 0.02); tie.lineTo(0.03, sh_y + 0.13)
            tie.lineTo(0.0, sh_y + 0.17); tie.lineTo(-0.03, sh_y + 0.13); tie.close()
            self.fillp(c, tie, o["tie"])
        if o.get("apron"):
            ap = skia.Path()
            ap.addRoundRect(skia.Rect.MakeLTRB(-0.095, sh_y + 0.06, 0.095, hip_y + 0.1), 0.03, 0.03)
            self.fillp(c, ap, o["apron"])
            c.drawLine(-0.06, sh_y + 0.06, -0.04, sh_y - 0.03, skia.Paint(**AA, Color=self.C(o["apron"]), StrokeWidth=0.014))
            c.drawLine(0.06, sh_y + 0.06, 0.04, sh_y - 0.03, skia.Paint(**AA, Color=self.C(o["apron"]), StrokeWidth=0.014))
        if o["backpack"] and self.role in ("explorer",):
            for side in (-1, 1):
                c.drawLine(side * 0.08, sh_y - 0.03, side * 0.07, hip_y, skia.Paint(**AA, Color=self.C(self.shade(o["backpack"], 0.7)), StrokeWidth=0.022))
        # ---- head (with secondary lag) - drawn before arms so hands can touch the face
        hx, hy = 0.0, -0.80 + crouch + J["shoulder"] * 0.5 - lag * 0.4 + J.get("head_nod", 0.0)
        c.save()
        c.translate(hx, hy + 0.13 * hk)
        c.rotate(J["head_tilt"])
        c.translate(0, -0.13 * hk)
        c.scale(hk, hk)
        self._neck(c)
        self._head(c, J, t, mouth, lag)
        c.restore()
        # ---- arms (IK, elbows bend outward)
        for side, key in ((1, "R"), (-1, "L")):
            sx_ = side * 0.115
            T = J[key]
            (ex, ey), (wx, wy) = ik2(sx_, sh_y, T[0], T[1], 0.15, 0.145, side if T[1] < sh_y + 0.1 else -side)
            sleeve = o["coat"] or o["shirt"]
            if self.role in ("caveman", "pharaoh", "roman"):
                sleeve = o["skin"]
            self.limb(c, [(sx_, sh_y), (ex, ey), (wx, wy)], 0.055, sleeve)
            hand_kind = J["hand_" + key]
            gl = self.role in ("astronaut", "knight")
            self._hand(c, wx, wy, math.atan2(wy - ey, wx - ex), hand_kind, "#ECEFF1" if gl else o["skin"], side)
            if key == "R":
                self._hand_R = (wx, wy)
            else:
                self._hand_L = (wx, wy)
        # ---- prop in right hand
        if o["prop"] and self.pose not in ("wave", "cheer", "gasp", "shrug", "point", "think"):
            self._prop(c, o["prop"], *self._hand_R, t)

    def _plaid(self, c, base, y0, y1, half):
        """Tartan / check stripes over the current clip (fix-9)."""
        dark = skia.Paint(**AA, Color=self.C(self.shade(base, 0.62), 0.55), StrokeWidth=0.014)
        light = skia.Paint(**AA, Color=self.C("#FFFFFF", 0.22), StrokeWidth=0.006)
        step = 0.05
        x = -half
        while x <= half:
            c.drawLine(x, y0, x, y1, dark)
            c.drawLine(x + step / 2, y0, x + step / 2, y1, light)
            x += step
        y = y0
        while y <= y1:
            c.drawLine(-half, y, half, y, dark)
            c.drawLine(-half, y + step / 2, half, y + step / 2, light)
            y += step

    def _stickman(self, c, J, t, mouth):
        """Stickman style (fix-6): a clean line figure - circle head with dot eyes and a simple mouth, single-stroke
        spine, arms and legs - driven by the same pose solver (poses, nods, lip-sync) as the rich 2D rig."""
        crouch = J["crouch"]
        hip_y = -0.34 + crouch
        sh_y = -0.60 + crouch + J["shoulder"]
        ink = skia.Paint(**AA, Color=self.ink, Style=skia.Paint.kStroke_Style, StrokeWidth=0.024,
                         StrokeCap=skia.Paint.kRound_Cap, StrokeJoin=skia.Paint.kRound_Join)
        head_c = -0.80 + crouch + J["shoulder"] * 0.5 + J.get("head_nod", 0.0)
        # legs
        for side, F in ((1, J["FR"]), (-1, J["FL"])):
            hx = side * 0.02
            fx, fy = F[0] * 0.8, F[1] - 0.01
            (kx, ky), _ = ik2(hx, hip_y, fx, fy, 0.17, 0.17, side)
            c.drawPath(_polyline([(hx, hip_y), (kx, ky), (fx, fy)]), ink)
            c.drawLine(fx - 0.015, fy + 0.005, fx + side * 0.06, fy + 0.005, ink)       # little foot
        # spine
        c.drawLine(0, hip_y, 0, sh_y, ink)
        # arms
        for side, key in ((1, "R"), (-1, "L")):
            T = J[key]
            (ex, ey), (wx, wy) = ik2(0, sh_y + 0.02, T[0], T[1], 0.15, 0.145, side if T[1] < sh_y + 0.1 else -side)
            c.drawPath(_polyline([(0, sh_y + 0.02), (ex, ey), (wx, wy)]), ink)
            if key == "R":
                self._hand_R = (wx, wy)
            else:
                self._hand_L = (wx, wy)
        # head
        c.save()
        c.translate(0, head_c + 0.02)
        c.rotate(J["head_tilt"])
        r = 0.155
        c.drawCircle(0, -0.02, r, skia.Paint(**AA, Color=skia.ColorWHITE))
        c.drawCircle(0, -0.02, r, ink)
        gx, gy = J["gaze"]
        blink = self.blink_amount(t) < 0.35
        for side in (-1, 1):
            ex, ey = side * 0.052, -0.05
            if blink:
                c.drawLine(ex - 0.018, ey, ex + 0.018, ey, ink)
            else:
                c.drawCircle(ex + gx * 0.012, ey + gy * 0.012, 0.017, skia.Paint(**AA, Color=self.ink))
        op, rd = (mouth or (0.0, 0.0))[:2]
        surprised = self.expr == "surprised" or self.pose == "gasp"
        if op > 0.25 or surprised:
            c.drawOval(skia.Rect.MakeLTRB(-0.03 - 0.015 * rd, 0.03 - 0.035 * max(op, 0.6 if surprised else 0),
                                          0.03 + 0.015 * rd, 0.03 + 0.035 * max(op, 0.6 if surprised else 0)),
                       skia.Paint(**AA, Color=self.ink))
        elif self.expr == "worried":
            m = skia.Path(); m.moveTo(-0.045, 0.055); m.quadTo(0, 0.02, 0.045, 0.055)
            c.drawPath(m, ink)
        else:
            m = skia.Path(); m.moveTo(-0.05, 0.025); m.quadTo(0, 0.075, 0.05, 0.025)
            c.drawPath(m, ink)
        c.restore()

    def _neck(self, c):
        o = self.o
        n = skia.Path()
        n.addRect(skia.Rect.MakeLTRB(-0.035, 0.08, 0.035, 0.17))
        self.fillp(c, n, self.shade(o["skin"], 0.9))

    def _hand(self, c, x, y, ang, kind, col, side):
        r = 0.034
        if kind == "point":
            fx, fy = x + math.cos(ang) * 0.055, y + math.sin(ang) * 0.055
            self.limb(c, [(x, y), (fx, fy)], 0.018, col)
        self.circle(c, x, y, r, col)
        if kind == "open":
            for k in (-1, 0, 1):
                a = ang + k * 0.45
                self.circle(c, x + math.cos(a) * r * 1.05, y + math.sin(a) * r * 1.05, r * 0.42, col)
        else:
            self.circle(c, x - side * r * 0.75, y - r * 0.35, r * 0.42, col)

    # -- head & face ----------------------------------------------------------
    def _head(self, c, J, t, mouth, lag):
        o = self.o
        skin = o["skin"]
        hs, hat = o["hair_style"], o["hat"]
        # back hair / headdress behind head
        if hat == "nemes":
            nm = skia.Path()
            nm.moveTo(-0.17, -0.06); nm.lineTo(-0.22, 0.2); nm.lineTo(-0.1, 0.2); nm.lineTo(-0.12, 0.02)
            nm.lineTo(0.12, 0.02); nm.lineTo(0.1, 0.2); nm.lineTo(0.22, 0.2); nm.lineTo(0.17, -0.06); nm.close()
            self.fillp(c, nm, "#1E88E5")
            c.save(); c.clipPath(nm, True)
            for k in range(6):
                c.drawRect(skia.Rect.MakeLTRB(-0.3, -0.04 + k * 0.045, 0.3, -0.04 + k * 0.045 + 0.02), skia.Paint(**AA, Color=self.C("#FFC107")))
            c.restore(); self.outline(c, nm)
        elif hs in ("bob", "bun") and hat is None and not o["helmet"]:
            bh = skia.Path()
            bh.addRoundRect(skia.Rect.MakeLTRB(-0.185, -0.12, 0.185, 0.1 + lag), 0.1, 0.1)
            self.fillp(c, bh, o["hair"])
        if hs == "bun" and hat is None and not o["helmet"]:
            self.circle(c, 0, -0.2 - lag * 0.5, 0.07, o["hair"])
        # ears + face
        sp = o.get("species")
        if sp:
            self._animal_ears(c, sp, skin)
        else:
            for side in (-1, 1):
                self.circle(c, side * 0.165, 0.0, 0.035, skin)
        face = skia.Path()
        face.addOval(skia.Rect.MakeLTRB(-0.17, -0.165, 0.17, 0.155))
        self.fillp(c, face, skin)
        # front hair
        if not o["helmet"] and hat not in ("nemes", "knight") and not sp:
            self._hair(c, hs, o["hair"], lag)
        if o.get("flower"):                           # fix-9: a flower tucked in the hair
            fx_, fy_ = 0.1, -0.15
            for k in range(5):
                a = k * 2 * math.pi / 5 - math.pi / 2
                self.circle(c, fx_ + math.cos(a) * 0.022, fy_ + math.sin(a) * 0.022, 0.018, o["flower"])
            self.circle(c, fx_, fy_, 0.012, "#FFD54F")
        if o["beard"] == "full" and not sp:
            bd = skia.Path()
            bd.moveTo(-0.16, 0.0); bd.quadTo(-0.15, 0.2, 0.0, 0.22); bd.quadTo(0.15, 0.2, 0.16, 0.0)
            bd.quadTo(0.1, 0.1, 0.0, 0.09); bd.quadTo(-0.1, 0.1, -0.16, 0.0); bd.close()
            self.fillp(c, bd, o["hair"])
        # eyes
        gx, gy = J["gaze"]
        surprised = self.expr == "surprised" or self.pose == "gasp"
        er = 0.04 * (1.22 if surprised else 1.0)
        blink = self.blink_amount(t)
        if sp:
            self._animal_face(c, sp, skin, face)
        for side in (-1, 1):
            ex, ey = side * 0.066, -0.02
            if o["eyepatch"] and side == 1:
                pt = skia.Path(); pt.addOval(skia.Rect.MakeLTRB(ex - 0.045, ey - 0.04, ex + 0.045, ey + 0.04))
                self.fillp(c, pt, "#1E1B1A")
                c.drawLine(-0.17, -0.08, 0.17, -0.02, skia.Paint(**AA, Color=self.C("#1E1B1A"), StrokeWidth=0.012))
                continue
            eye = skia.Path()
            eye.addOval(skia.Rect.MakeLTRB(ex - er * 0.85, ey - er * blink, ex + er * 0.85, ey + er * blink))
            if blink > 0.25:
                self.fillp(c, eye, "#FFFFFF", outline=True)
                px, py = ex + gx * er * 0.35, ey + gy * er * 0.35 * blink
                c.drawCircle(px, py, er * 0.52, skia.Paint(**AA, Color=self.C("#1B1B2A")))
                c.drawCircle(px - er * 0.18, py - er * 0.2, er * 0.17, skia.Paint(**AA, Color=skia.ColorWHITE))
                if o.get("lashes"):                  # fix-9: small lashes on the outer corner of each eye
                    lp = skia.Paint(**AA, Color=self.ink, StrokeWidth=0.01, StrokeCap=skia.Paint.kRound_Cap)
                    c.drawLine(ex + side * er * 0.8, ey - er * 0.2, ex + side * er * 1.35, ey - er * 0.75, lp)
                    c.drawLine(ex + side * er * 0.85, ey + er * 0.05, ex + side * er * 1.45, ey - er * 0.2, lp)
            else:
                c.drawLine(ex - er * 0.8, ey, ex + er * 0.8, ey, skia.Paint(**AA, Color=self.ink, StrokeWidth=0.012, StrokeCap=skia.Paint.kRound_Cap))
            # brows
            by = ey - er * (1.9 if surprised else 1.45)
            if self.expr == "worried":
                a, b = (by + 0.012, by - 0.012) if side == 1 else (by - 0.012, by + 0.012)
            elif self.expr == "thinking":
                a, b = ((by - 0.02, by - 0.025) if side == 1 else (by + 0.01, by + 0.005))
            elif surprised:
                a, b = by - 0.008, by - 0.008
            else:
                a, b = by - 0.004, by
            x0, x1 = ex - er * 0.85 * side, ex + er * 0.85 * side
            c.drawLine(x0, a if side == 1 else b, x1, b if side == 1 else a,
                       skia.Paint(**AA, Color=self.C(self.shade(o["hair"], 0.8)) if o["hair"] else self.ink, StrokeWidth=0.016, StrokeCap=skia.Paint.kRound_Cap))
        if o.get("glasses"):
            gp = skia.Paint(**AA, Color=self.ink, Style=skia.Paint.kStroke_Style, StrokeWidth=0.011)
            for side in (-1, 1):
                c.drawRoundRect(skia.Rect.MakeXYWH(side * 0.066 - 0.048, -0.058, 0.096, 0.075), 0.025, 0.025, gp)
            c.drawLine(-0.018, -0.03, 0.018, -0.03, gp)
        if o["goggles"]:
            for side in (-1, 1):
                g = skia.Path(); g.addCircle(side * 0.065, -0.115, 0.04)
                self.fillp(c, g, "#80DEEA", a=0.9)
            c.drawLine(-0.17, -0.115, 0.17, -0.115, skia.Paint(**AA, Color=self.ink, StrokeWidth=0.01))
        # nose + cheeks
        if sp:
            self._animal_nose(c, sp, skin)
        else:
            c.drawOval(skia.Rect.MakeLTRB(-0.018, 0.02, 0.018, 0.05), skia.Paint(**AA, Color=self.C(self.shade(skin, 0.86))))
        if o.get("freckles"):                         # fix-9
            fp = skia.Paint(**AA, Color=self.C(self.shade(skin, 0.68), 0.8))
            for side in (-1, 1):
                for fx2, fy2 in ((0.085, 0.032), (0.112, 0.047), (0.092, 0.062), (0.125, 0.07), (0.07, 0.05)):
                    c.drawCircle(side * fx2, fy2, 0.0058, fp)
        if self.blush:
            for side in (-1, 1):
                c.drawCircle(side * 0.11, 0.05, 0.026, skia.Paint(**AA, Color=self.C("#FF7F96", 0.35)))
        if o["beard"] == "mustache" and not sp:
            m = skia.Path()
            m.moveTo(-0.07, 0.075); m.quadTo(-0.03, 0.045, 0, 0.065); m.quadTo(0.03, 0.045, 0.07, 0.075); m.quadTo(0.0, 0.085, -0.07, 0.075)
            self.fillp(c, m, o["hair"])
        self._mouth(c, mouth, surprised)
        if o["mask"]:
            mk = skia.Path(); mk.addRoundRect(skia.Rect.MakeLTRB(-0.13, -0.08, 0.13, 0.04), 0.05, 0.05)
            self.fillp(c, mk, "#80DEEA", a=0.55)
            self.limb(c, [(0.14, 0.0), (0.18, -0.05), (0.18, -0.2)], 0.022, "#FFB300")
        if o.get("headband") and not hat:
            c.save()
            c.clipPath(face, True)
            c.drawRect(skia.Rect.MakeLTRB(-0.2, -0.135, 0.2, -0.1), skia.Paint(**AA, Color=self.C(o["headband"])))
            c.restore()
        self._hat(c, hat, lag, t)
        if o.get("headphones") and not o["helmet"]:
            hp_ = skia.Paint(**AA, Color=self.C(o["headphones"]), Style=skia.Paint.kStroke_Style, StrokeWidth=0.022,
                             StrokeCap=skia.Paint.kRound_Cap)
            c.drawArc(skia.Rect.MakeLTRB(-0.19, -0.24, 0.19, 0.12), 190, 160, False, hp_)
            for side in (-1, 1):
                cup = skia.Path(); cup.addRoundRect(skia.Rect.MakeXYWH(side * 0.178 - 0.03, -0.05, 0.06, 0.09), 0.025, 0.025)
                self.fillp(c, cup, o["headphones"])
        if o["helmet"]:
            hp = skia.Path(); hp.addCircle(0, -0.01, 0.24)
            c.drawPath(hp, skia.Paint(**AA, Color=self.C("#B3E5FC", 0.28)))
            self.outline(c, hp, self.ow * 1.4)
            c.drawArc(skia.Rect.MakeLTRB(-0.19, -0.2, 0.19, 0.18), 200, 50, False,
                      skia.Paint(**AA, Color=skia.Color(255, 255, 255, 170), Style=skia.Paint.kStroke_Style, StrokeWidth=0.02, StrokeCap=skia.Paint.kRound_Cap))

    # -- fix-9: simple animal hosts (head only; the body stays the cartoon rig)
    def _animal_ears(self, c, sp, fur):
        inner = "#F4B6C2"
        if sp in ("cat", "fox", "owl"):
            h = {"cat": 0.27, "fox": 0.31, "owl": 0.24}[sp]
            for side in (-1, 1):
                e = skia.Path()
                e.moveTo(side * 0.165, -0.04); e.lineTo(side * 0.14, -h); e.lineTo(side * 0.035, -0.14); e.close()
                self.fillp(c, e, fur)
                if sp != "owl":
                    i = skia.Path()
                    i.moveTo(side * 0.14, -0.08); i.lineTo(side * 0.128, -h + 0.045); i.lineTo(side * 0.07, -0.14); i.close()
                    c.drawPath(i, skia.Paint(**AA, Color=self.C("#F4B6C2" if sp == "cat" else "#FFF3E0")))
        elif sp == "dog":
            for side in (-1, 1):
                e = skia.Path(); e.addOval(skia.Rect.MakeLTRB(side * 0.2 - 0.05, -0.12, side * 0.2 + 0.05, 0.08))
                self.fillp(c, e, self.shade(fur, 0.72))
        elif sp == "rabbit":
            for side in (-1, 1):
                e = skia.Path(); e.addOval(skia.Rect.MakeLTRB(side * 0.075 - 0.04, -0.4, side * 0.075 + 0.04, -0.1))
                self.fillp(c, e, fur)
                i = skia.Path(); i.addOval(skia.Rect.MakeLTRB(side * 0.075 - 0.02, -0.36, side * 0.075 + 0.02, -0.14))
                c.drawPath(i, skia.Paint(**AA, Color=self.C(inner)))
        else:                                          # bear / panda / any other animal: round ears
            col = "#2B2B2B" if sp == "panda" else self.shade(fur, 0.9)
            for side in (-1, 1):
                self.circle(c, side * 0.125, -0.15, 0.052, col)

    def _animal_face(self, c, sp, fur, face):
        if sp == "owl":
            for side in (-1, 1):
                self.circle(c, side * 0.066, -0.015, 0.075, self._mixc(fur, "#FFFFFF", 0.6))
        elif sp == "panda":
            for side in (-1, 1):
                e = skia.Path(); e.addOval(skia.Rect.MakeLTRB(side * 0.066 - 0.04, -0.075, side * 0.066 + 0.04, 0.03))
                c.drawPath(e, skia.Paint(**AA, Color=self.C("#2B2B2B")))
        elif sp == "fox":
            c.save(); c.clipPath(face, True)
            w = skia.Path()
            w.moveTo(-0.18, 0.0); w.quadTo(-0.08, 0.05, 0.0, 0.0); w.quadTo(0.08, 0.05, 0.18, 0.0)
            w.lineTo(0.18, 0.2); w.lineTo(-0.18, 0.2); w.close()
            c.drawPath(w, skia.Paint(**AA, Color=self.C("#FFF3E0")))
            c.restore()

    def _mixc(self, a, b, k):
        ra = [int(a.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
        rb = [int(b.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
        return "#{:02X}{:02X}{:02X}".format(*(int(ra[i] + (rb[i] - ra[i]) * k) for i in range(3)))

    def _animal_nose(self, c, sp, fur):
        wp = skia.Paint(**AA, Color=self.ink, StrokeWidth=0.007, StrokeCap=skia.Paint.kRound_Cap)
        if sp == "owl":
            b = skia.Path(); b.moveTo(-0.03, 0.01); b.lineTo(0.03, 0.01); b.lineTo(0.0, 0.065); b.close()
            self.fillp(c, b, "#F5A623")
            return
        m = skia.Path(); m.addOval(skia.Rect.MakeLTRB(-0.055, 0.03, 0.055, 0.105))
        c.drawPath(m, skia.Paint(**AA, Color=self.C(self._mixc(fur, "#FFFFFF", 0.55))))
        nose = "#F48FB1" if sp in ("cat", "rabbit") else "#2B2B2B"
        n = skia.Path(); n.addOval(skia.Rect.MakeLTRB(-0.022, 0.028, 0.022, 0.052))
        c.drawPath(n, skia.Paint(**AA, Color=self.C(nose)))
        if sp in ("cat", "fox", "rabbit"):
            for side in (-1, 1):
                for dy in (-0.012, 0.012):
                    c.drawLine(side * 0.07, 0.06 + dy * 0.5, side * 0.17, 0.05 + dy * 2.2, wp)

    def _hair(self, c, hs, col, lag):
        p = skia.Path()
        if hs == "bald":
            for side in (-1, 1):
                p.addOval(skia.Rect.MakeLTRB(side * 0.17 - 0.04, -0.09, side * 0.17 + 0.04, 0.02))
        elif hs == "spiky":
            p.moveTo(-0.175, -0.02)
            pts = [(-0.18, -0.12), (-0.14, -0.2), (-0.09, -0.15), (-0.05, -0.24), (0.0, -0.16), (0.05, -0.25), (0.09, -0.16), (0.15, -0.21), (0.18, -0.11)]
            for k, (x, y) in enumerate(pts):
                p.lineTo(x, y - (lag if k % 2 else 0))
            p.lineTo(0.175, -0.02); p.quadTo(0.1, -0.1, 0.0, -0.09); p.quadTo(-0.1, -0.1, -0.175, -0.02); p.close()
        elif hs == "curly":
            for k in range(9):
                a = math.pi + k * math.pi / 8
                p.addCircle(math.cos(a) * 0.155, -0.04 + math.sin(a) * 0.15 - lag * 0.5, 0.05)
        else:  # short / bob / bun fringe
            p.moveTo(-0.178, 0.0)
            p.cubicTo(-0.2, -0.2, 0.2, -0.22, 0.178, 0.0)
            p.quadTo(0.12, -0.1, 0.04, -0.085)
            p.quadTo(-0.06, -0.12, -0.12, -0.06)
            p.quadTo(-0.15, -0.04, -0.178, 0.0)
            p.close()
        try:
            p = skia.Simplify(p) or p
        except Exception:
            pass
        self.fillp(c, p, col)

    def _mouth(self, c, mouth, surprised):
        opn, rnd = mouth
        my = 0.085
        dark = self.C("#5B1F2A")
        if opn > 0.04:
            w = 0.075 * (1 - 0.45 * rnd)
            h = 0.012 + 0.07 * opn
            m = skia.Path(); m.addOval(skia.Rect.MakeLTRB(-w / 2, my - h * 0.35, w / 2, my + h * 0.65))
            c.drawPath(m, skia.Paint(**AA, Color=dark))
            c.save(); c.clipPath(m, True)
            c.drawOval(skia.Rect.MakeLTRB(-w * 0.35, my + h * 0.2, w * 0.35, my + h * 0.9), skia.Paint(**AA, Color=self.C("#E8586B")))
            if rnd < 0.5 and opn > 0.3:
                c.drawRect(skia.Rect.MakeLTRB(-w / 2, my - h * 0.35, w / 2, my - h * 0.12), skia.Paint(**AA, Color=skia.ColorWHITE))
            c.restore()
            self.outline(c, m, self.ow * 0.8)
            return
        ink = skia.Paint(**AA, Color=self.ink, Style=skia.Paint.kStroke_Style, StrokeWidth=0.013, StrokeCap=skia.Paint.kRound_Cap)
        if surprised:
            m = skia.Path(); m.addOval(skia.Rect.MakeLTRB(-0.025, my - 0.02, 0.025, my + 0.035))
            c.drawPath(m, skia.Paint(**AA, Color=dark)); self.outline(c, m, self.ow * 0.8)
        elif self.expr == "happy":
            m = skia.Path(); m.moveTo(-0.05, my - 0.005); m.quadTo(0, my + 0.05, 0.05, my - 0.005); m.close()
            c.drawPath(m, skia.Paint(**AA, Color=dark)); self.outline(c, m, self.ow * 0.8)
        elif self.expr == "worried":
            m = skia.Path(); m.moveTo(-0.04, my + 0.012); m.quadTo(-0.02, my - 0.005, 0, my + 0.008); m.quadTo(0.02, my + 0.02, 0.04, my + 0.005)
            c.drawPath(m, ink)
        else:
            m = skia.Path(); m.moveTo(-0.02, my + 0.005); m.lineTo(0.045, my - 0.004)
            c.drawPath(m, ink)

    def _hat(self, c, hat, lag, t):
        if not hat:
            return
        wob = math.sin(t * 2.0) * 1.5 + lag * 80
        c.save()
        c.translate(0, -0.14)
        c.rotate(wob)
        if hat == "safari":
            b = skia.Path(); b.addOval(skia.Rect.MakeLTRB(-0.25, -0.03, 0.25, 0.04))
            self.fillp(c, b, "#D7B377")
            d = skia.Path(); d.addArc(skia.Rect.MakeLTRB(-0.16, -0.16, 0.16, 0.14), 180, 180); d.close()
            self.fillp(c, d, "#E3C48C")
            c.drawRect(skia.Rect.MakeLTRB(-0.16, -0.025, 0.16, 0.0), skia.Paint(**AA, Color=self.C("#8D6E63")))
        elif hat == "cap":
            d = skia.Path(); d.addArc(skia.Rect.MakeLTRB(-0.18, -0.14, 0.18, 0.12), 180, 180); d.close()
            self.fillp(c, d, self.th.pal.get("secondary", "#FF3D7F") if self.th.pal.get("secondary", "#").startswith("#") else "#FF3D7F")
            v = skia.Path(); v.addRoundRect(skia.Rect.MakeLTRB(-0.02, -0.02, 0.26, 0.02), 0.02, 0.02)
            self.fillp(c, v, self.th.pal.get("secondary", "#FF3D7F"))
        elif hat == "hardhat":
            d = skia.Path(); d.addArc(skia.Rect.MakeLTRB(-0.18, -0.17, 0.18, 0.13), 180, 180); d.close()
            self.fillp(c, d, "#FFD600")
            b = skia.Path(); b.addRoundRect(skia.Rect.MakeLTRB(-0.22, -0.025, 0.22, 0.015), 0.02, 0.02)
            self.fillp(c, b, "#FFC400")
        elif hat == "crown":
            cr = skia.Path()
            cr.moveTo(-0.13, 0.0); cr.lineTo(-0.15, -0.16); cr.lineTo(-0.075, -0.08); cr.lineTo(0, -0.19)
            cr.lineTo(0.075, -0.08); cr.lineTo(0.15, -0.16); cr.lineTo(0.13, 0.0); cr.close()
            self.fillp(c, cr, "#FFC107")
            for x in (-0.07, 0.0, 0.07):
                c.drawCircle(x, -0.035, 0.018, skia.Paint(**AA, Color=self.C("#E53935")))
        elif hat == "laurel":
            for side in (-1, 1):
                for k in range(5):
                    a = math.radians(200 + k * 22) if side < 0 else math.radians(-20 - k * 22)
                    x, y = math.cos(a) * 0.17, 0.06 + math.sin(a) * 0.15
                    lf = skia.Path(); lf.addOval(skia.Rect.MakeXYWH(x - 0.028, y - 0.014, 0.056, 0.028))
                    self.fillp(c, lf, "#7CB342", outline=False)
        elif hat == "knight":
            hm = skia.Path()
            hm.addRoundRect(skia.Rect.MakeLTRB(-0.19, -0.1, 0.19, 0.26), 0.17, 0.17)
            face = skia.Path(); face.addRoundRect(skia.Rect.MakeLTRB(-0.12, 0.06, 0.12, 0.3), 0.06, 0.06)
            hm = skia.Op(hm, face, skia.PathOp.kDifference_PathOp) or hm
            self.fillp(c, hm, "#B0BEC5")
            plume = skia.Path(); plume.moveTo(0, -0.1); plume.cubicTo(0.05, -0.25, 0.18 + lag, -0.22, 0.22 + lag * 2, -0.1); plume.quadTo(0.1, -0.15, 0, -0.1)
            self.fillp(c, plume, self.th.pal.get("secondary", "#FF3D7F"))
        elif hat == "tricorn":
            tc = skia.Path(); tc.moveTo(-0.26, 0.02); tc.quadTo(-0.15, -0.2, 0, -0.14); tc.quadTo(0.15, -0.2, 0.26, 0.02); tc.quadTo(0, -0.04, -0.26, 0.02)
            self.fillp(c, tc, "#212121")
            c.drawCircle(0, -0.07, 0.03, skia.Paint(**AA, Color=skia.ColorWHITE))
        elif hat == "toque":
            b = skia.Path(); b.addRoundRect(skia.Rect.MakeLTRB(-0.15, -0.06, 0.15, 0.02), 0.02, 0.02)
            top = skia.Path()
            for dx, dy, r in ((-0.09, -0.12, 0.08), (0.0, -0.16, 0.095), (0.09, -0.12, 0.08)):
                top.addCircle(dx, dy, r)
            top.addRect(skia.Rect.MakeLTRB(-0.14, -0.13, 0.14, -0.04))
            self.fillp(c, skia.Simplify(top) or top, "#FFFFFF")
            self.fillp(c, b, "#F5F5F5")
        elif hat == "straw":
            b = skia.Path(); b.addOval(skia.Rect.MakeLTRB(-0.27, -0.035, 0.27, 0.04))
            self.fillp(c, b, "#E6C46A")
            d = skia.Path(); d.addArc(skia.Rect.MakeLTRB(-0.15, -0.15, 0.15, 0.12), 180, 180); d.close()
            self.fillp(c, d, "#F0D27D")
            c.drawRect(skia.Rect.MakeLTRB(-0.15, -0.03, 0.15, -0.005), skia.Paint(**AA, Color=self.C("#C62828")))
        elif hat == "viking":
            d = skia.Path(); d.addArc(skia.Rect.MakeLTRB(-0.18, -0.17, 0.18, 0.13), 180, 180); d.close()
            for side in (-1, 1):
                hn = skia.Path(); hn.moveTo(side * 0.15, -0.04); hn.quadTo(side * 0.3, -0.06, side * 0.27, -0.24); hn.quadTo(side * 0.22, -0.1, side * 0.12, -0.1); hn.close()
                self.fillp(c, hn, "#FFF8E1")
            self.fillp(c, d, "#9E9E9E")
        c.restore()

    # -- props ------------------------------------------------------------------
    def _prop(self, c, prop, x, y, t):
        c.save()
        c.translate(x, y)
        if prop == "flask":
            f = skia.Path()
            f.moveTo(-0.018, -0.13); f.lineTo(0.018, -0.13); f.lineTo(0.018, -0.08); f.lineTo(0.055, 0.0); f.lineTo(-0.055, 0.0); f.lineTo(-0.018, -0.08); f.close()
            c.translate(0, 0.02)
            self.fillp(c, f, "#E3F2FD")
            lq = skia.Path(); lq.moveTo(-0.04, -0.03); lq.lineTo(0.04, -0.03); lq.lineTo(0.052, -0.004); lq.lineTo(-0.052, -0.004); lq.close()
            c.drawPath(lq, skia.Paint(**AA, Color=self.C("#69F0AE")))
            for k in range(3):
                ph = (t * 0.9 + k / 3) % 1
                c.drawCircle(math.sin(ph * 8 + k) * 0.01, -0.13 - ph * 0.12, 0.012 * (1 - ph) + 0.004, skia.Paint(**AA, Color=self.C("#69F0AE", 1 - ph)))
        elif prop == "magnifier":
            self.limb(c, [(0, 0.02), (0.06, -0.06)], 0.022, "#6D4C41")
            g = skia.Path(); g.addCircle(0.09, -0.1, 0.055)
            self.fillp(c, g, "#B3E5FC", a=0.7)
            self.outline(c, g, self.ow * 2)
        elif prop == "clipboard":
            b = skia.Path(); b.addRoundRect(skia.Rect.MakeLTRB(-0.01, -0.13, 0.11, 0.02), 0.01, 0.01)
            self.fillp(c, b, "#A1887F")
            pg = skia.Path(); pg.addRect(skia.Rect.MakeLTRB(0.005, -0.11, 0.095, 0.005))
            self.fillp(c, pg, "#FFFFFF", outline=False)
            for k in range(4):
                c.drawLine(0.02, -0.09 + k * 0.025, 0.08, -0.09 + k * 0.025, skia.Paint(**AA, Color=self.C("#90A4AE"), StrokeWidth=0.006))
        elif prop in ("scepter", "crook"):
            self.limb(c, [(0, 0.14), (0, -0.2)], 0.018, "#FFC107" if prop == "scepter" else "#1E88E5")
            if prop == "scepter":
                self.circle(c, 0, -0.22, 0.035, "#E53935")
            else:
                hk = skia.Path(); hk.moveTo(0, -0.2); hk.cubicTo(0, -0.27, 0.07, -0.27, 0.07, -0.21)
                c.drawPath(hk, skia.Paint(**AA, Color=self.C("#FFC107"), Style=skia.Paint.kStroke_Style, StrokeWidth=0.02, StrokeCap=skia.Paint.kRound_Cap))
        elif prop == "scroll":
            s = skia.Path(); s.addRoundRect(skia.Rect.MakeLTRB(-0.02, -0.07, 0.12, 0.02), 0.01, 0.01)
            self.fillp(c, s, "#FFF3D6")
            for xx in (-0.02, 0.12):
                self.circle(c, xx, -0.025, 0.022, "#C8A165")
        elif prop == "sword":
            self.limb(c, [(0, 0.0), (0, -0.28)], 0.022, "#ECEFF1")
            self.limb(c, [(-0.05, 0.0), (0.05, 0.0)], 0.02, "#FFC107")
        elif prop == "telescope":
            c.rotate(-30)
            tb = skia.Path(); tb.addRoundRect(skia.Rect.MakeLTRB(-0.02, -0.03, 0.2, 0.02), 0.01, 0.01)
            self.fillp(c, tb, "#8D6E63")
            c.drawRect(skia.Rect.MakeLTRB(0.15, -0.035, 0.17, 0.025), skia.Paint(**AA, Color=self.C("#FFC107")))
        elif prop == "club":
            cl = skia.Path(); cl.moveTo(-0.012, 0.03); cl.lineTo(0.012, 0.03); cl.lineTo(0.04, -0.2); cl.quadTo(0.0, -0.26, -0.04, -0.2); cl.close()
            self.fillp(c, cl, "#8D6E63")
        elif prop == "axe":
            self.limb(c, [(0, 0.05), (0, -0.22)], 0.018, "#8D6E63")
            ax = skia.Path(); ax.moveTo(0, -0.2); ax.quadTo(0.1, -0.24, 0.11, -0.14); ax.quadTo(0.06, -0.15, 0, -0.14); ax.close()
            self.fillp(c, ax, "#CFD8DC")
        elif prop == "spoon":
            self.limb(c, [(0, 0.03), (0, -0.14)], 0.016, "#8D6E63")
            sp_ = skia.Path(); sp_.addOval(skia.Rect.MakeLTRB(-0.03, -0.2, 0.03, -0.13))
            self.fillp(c, sp_, "#A1887F")
        elif prop == "ball":
            self.circle(c, 0.02, -0.04, 0.055, "#FFFFFF")
            c.drawArc(skia.Rect.MakeLTRB(-0.035, -0.095, 0.075, 0.015), 200, 140, False,
                      skia.Paint(**AA, Color=self.C("#E53935"), Style=skia.Paint.kStroke_Style, StrokeWidth=0.01))
        elif prop == "briefcase":
            bc = skia.Path(); bc.addRoundRect(skia.Rect.MakeLTRB(-0.07, 0.02, 0.07, 0.12), 0.015, 0.015)
            self.fillp(c, bc, "#6D4C41")
            c.drawRect(skia.Rect.MakeLTRB(-0.07, 0.06, 0.07, 0.07), skia.Paint(**AA, Color=self.C("#4E342E")))
        elif prop == "book":
            bk = skia.Path(); bk.addRoundRect(skia.Rect.MakeLTRB(-0.06, -0.09, 0.05, 0.02), 0.01, 0.01)
            self.fillp(c, bk, "#C62828")
            c.drawRect(skia.Rect.MakeLTRB(-0.05, -0.08, 0.04, -0.065), skia.Paint(**AA, Color=self.C("#FFF8E1")))
        elif prop == "wrench":
            c.rotate(-20)
            self.limb(c, [(0, 0.04), (0, -0.14)], 0.022, "#90A4AE")
            w = skia.Path(); w.addCircle(0, -0.16, 0.035)
            gap = skia.Path(); gap.addRect(skia.Rect.MakeLTRB(-0.012, -0.21, 0.012, -0.16))
            self.fillp(c, skia.Op(w, gap, skia.PathOp.kDifference_PathOp) or w, "#90A4AE")
        c.restore()
