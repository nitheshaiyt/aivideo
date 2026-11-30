"""Original, copyright-free audio: procedurally synthesised background music (per mood) and sound effects.

Everything here is generated from math at render time (sine/noise synthesis), so there is no third-party
recording and no license to track. Optional user tracks go in assets/music/ with a licenses.json manifest
(CC0 / public domain only); they are used instead of the synth when present for the mood.
"""
from __future__ import annotations

import json
import logging
import random
import wave
from pathlib import Path

import numpy as np

from .config import ASSETS_DIR

log = logging.getLogger("shortsgen.audio")
SR = 44100
NOTE = {n: i for i, n in enumerate(["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"])}

# mood -> (bpm, key root midi, scale, chord degrees, instruments)
MOODS = {
    "upbeat":     dict(bpm=112, root=60, minor=False, prog=[0, 4, 5, 3], drums=True, arp="up", pad=0.5),
    "playful":    dict(bpm=122, root=67, minor=False, prog=[0, 3, 4, 0], drums=True, arp="bounce", pad=0.35),
    "curious":    dict(bpm=96, root=57, minor=True, prog=[0, 5, 2, 6], drums=True, arp="pluck", pad=0.55),
    "mysterious": dict(bpm=84, root=50, minor=True, prog=[0, 5, 3, 4], drums=False, arp="pluck", pad=0.8),
    "epic":       dict(bpm=90, root=50, minor=True, prog=[0, 5, 2, 6], drums=True, arp="up", pad=0.9),
    "calm":       dict(bpm=78, root=65, minor=False, prog=[0, 5, 3, 4], drums=False, arp="slow", pad=0.7),
}
MAJOR = [0, 2, 4, 5, 7, 9, 11]
MINOR = [0, 2, 3, 5, 7, 8, 10]


def pick_mood(script: dict) -> str:
    m = str(script.get("mood") or "").lower()
    if m in MOODS:
        return m
    # the scenes' own moods (writer) vote first: a drama-heavy script gets dark music, not the bouncy default
    votes: dict = {}
    to_music = {"dramatic": "epic", "suspense": "mysterious", "mysterious": "mysterious", "serious": "mysterious",
                "awe": "epic", "excited": "upbeat", "playful": "playful", "calm": "calm"}
    for sc in script.get("scenes") or []:
        mm = to_music.get(str((sc or {}).get("mood") or "").lower())
        if mm:
            votes[mm] = votes.get(mm, 0) + 1
    n = len(script.get("scenes") or [])
    if votes and n:
        best = max(votes, key=votes.get)
        if votes[best] >= max(3, n * 0.3):
            return best
    t = (script.get("topic", "") + " " + str(script.get("category", ""))).lower()
    for k, words in (("mysterious", "mystery mysteries unsolved ancient deep-sea ocean dark secret ghost"),
                     ("epic", "war empire volcano asteroid black hole universe giant extinction"),
                     ("playful", "animal quiz funny weird kid food"),
                     ("calm", "nature plant tree sleep brain psychology")):
        if any(w in t for w in words.split()):
            return k
    return "curious"


def _hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def _tone(freq, dur, kind="pluck", vol=1.0):
    n = max(1, int(SR * dur))
    t = np.arange(n) / SR
    if kind == "pluck":
        w = np.sin(2 * np.pi * freq * t) + 0.35 * np.sin(4 * np.pi * freq * t) + 0.12 * np.sin(6 * np.pi * freq * t)
        env = np.exp(-t * 7) * np.minimum(1, t * 400)
    elif kind == "pad":
        w = sum(np.sin(2 * np.pi * freq * d * t + p) for d, p in ((1, 0), (1.004, 1.3), (0.996, 2.1), (2.001, 0.7)))
        w = w / 3.0
        a = min(0.4, dur / 3)
        env = np.minimum(1, t / a) * np.minimum(1, (dur - t) / a)
    elif kind == "bass":
        w = np.sin(2 * np.pi * freq * t) + 0.2 * np.sin(4 * np.pi * freq * t)
        env = np.exp(-t * 2.2) * np.minimum(1, t * 300)
    else:  # bell
        w = np.sin(2 * np.pi * freq * t) + 0.5 * np.sin(2 * np.pi * freq * 2.76 * t) * np.exp(-t * 4)
        env = np.exp(-t * 3) * np.minimum(1, t * 500)
    return (w * env * vol).astype(np.float32)


def _kick(vol=1.0):
    t = np.arange(int(SR * 0.25)) / SR
    f = 110 * np.exp(-t * 18) + 42
    return (np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 14) * vol).astype(np.float32)


def _hat(rng, vol=1.0):
    n = int(SR * 0.05)
    x = rng.standard_normal(n)
    x = np.diff(x, prepend=0)          # crude high-pass
    return (x * np.exp(-np.arange(n) / SR * 90) * vol * 0.25).astype(np.float32)


def _add(buf, sig, at):
    i = int(at * SR)
    if i >= len(buf):
        return
    j = min(len(buf), i + len(sig))
    buf[i:j] += sig[: j - i]


def synth_music(seconds: float, mood: str = "curious", seed: int = 0) -> np.ndarray:
    cfg = MOODS.get(mood, MOODS["curious"])
    rng = np.random.default_rng(seed)
    pr = random.Random(seed)
    beat = 60.0 / cfg["bpm"]
    bar = beat * 4
    scale = MINOR if cfg["minor"] else MAJOR
    total = int(SR * (seconds + 2))
    buf = np.zeros(total, np.float32)
    prog = cfg["prog"]
    nbars = int(seconds / bar) + 2
    for b in range(nbars):
        t0 = b * bar
        deg = prog[b % len(prog)]
        root = cfg["root"] + scale[deg % 7] - 12 * (deg >= 7)
        chord = [root + scale[(deg + k) % 7] - scale[deg % 7] + (12 if (deg + k) >= 7 else 0) for k in (0, 2, 4)]
        section = (b // 8) % 2                       # A / B sections for a bit of variety
        for m in chord:
            _add(buf, _tone(_hz(m), bar * 1.02, "pad", 0.05 * cfg["pad"]), t0)
        _add(buf, _tone(_hz(root - 24), beat * 1.8, "bass", 0.22), t0)
        _add(buf, _tone(_hz(root - 24 + (7 if section else 0)), beat * 1.8, "bass", 0.16), t0 + beat * 2)
        steps = {"up": [0, 1, 2, 1, 0, 1, 2, 3], "bounce": [0, 2, 1, 2, 0, 2, 1, 3], "pluck": [0, 2, 1, 3, 2, 1, 0, 2],
                 "slow": [0, 1, 2, 1]}[cfg["arp"]]
        step = bar / len(steps)
        for k, s in enumerate(steps):
            if cfg["arp"] == "pluck" and pr.random() < 0.25:
                continue
            m = chord[s % 3] + (12 if s == 3 else 0) + 12
            _add(buf, _tone(_hz(m), step * 1.6, "pluck", 0.075 + 0.02 * section), t0 + k * step)
        if cfg["drums"]:
            for k in range(4):
                if k in (0, 2) or (section and k == 3):
                    _add(buf, _kick(0.35), t0 + k * beat)
                _add(buf, _hat(rng, 0.5), t0 + k * beat + beat / 2)
        if b % 8 == 7:
            _add(buf, _tone(_hz(chord[0] + 24), bar, "bell", 0.05), t0 + bar * 0.5)
    # gentle low-pass smoothing + normalise
    k = np.ones(3, np.float32) / 3
    buf = np.convolve(buf, k, mode="same")
    buf /= (np.abs(buf).max() + 1e-9)
    buf *= 0.6
    fade = int(SR * 1.5)
    buf[:fade] *= np.linspace(0, 1, fade)
    end = int(SR * seconds)
    buf = buf[:end]
    buf[-fade:] *= np.linspace(1, 0, min(fade, len(buf)))[-len(buf[-fade:]):]
    return buf


# ------------------------------------------------------------------ SFX
def sfx(kind: str, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    if kind == "pop":
        t = np.arange(int(SR * 0.09)) / SR
        f = 900 * np.exp(-t * 30) + 300
        return (np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 45)).astype(np.float32)
    if kind in ("whoosh", "swish"):
        dur = 0.42 if kind == "whoosh" else 0.28
        n = int(SR * dur)
        noise = rng.standard_normal(n).astype(np.float32)
        t = np.linspace(0, 1, n)
        # moving one-pole low-pass via cumulative filtering in blocks (fast enough, vectorised per block)
        out = np.zeros(n, np.float32)
        y = 0.0
        blocks = 64
        for b in range(blocks):
            i0, i1 = n * b // blocks, n * (b + 1) // blocks
            a = 0.03 + 0.3 * np.sin(np.pi * (i0 / n))
            seg = noise[i0:i1]
            for i in range(len(seg)):
                y += a * (seg[i] - y)
                out[i0 + i] = y
        out *= np.sin(np.pi * t) ** 2
        return out / (np.abs(out).max() + 1e-9) * (1.0 if kind == "whoosh" else 0.6)
    if kind == "ding":
        return _tone(_hz(88), 0.9, "bell", 1.0) + _tone(_hz(95), 0.9, "bell", 0.6)
    if kind == "tick":
        t = np.arange(int(SR * 0.03)) / SR
        return (np.sin(2 * np.pi * 2200 * t) * np.exp(-t * 160)).astype(np.float32)
    if kind == "buzz":   # gentle "wrong" for myths
        t = np.arange(int(SR * 0.35)) / SR
        return (np.sign(np.sin(2 * np.pi * 140 * t)) * 0.4 * np.exp(-t * 6)).astype(np.float32)
    if kind == "sparkle":
        out = np.zeros(int(SR * 0.6), np.float32)
        for k in range(5):
            _add(out, _tone(_hz(96 + k * 3), 0.3, "bell", 0.5), k * 0.06)
        return out
    return np.zeros(1, np.float32)


SFX_GAIN = {"pop": 0.35, "whoosh": 0.3, "swish": 0.2, "ding": 0.45, "tick": 0.35, "buzz": 0.3, "sparkle": 0.3}


def build_sfx(events: list, seconds: float, volume: float = 1.0) -> np.ndarray:
    buf = np.zeros(int(SR * (seconds + 1)), np.float32)
    cache: dict = {}
    last: dict = {}
    for t, kind in sorted(events):
        if t - last.get(kind, -9) < 0.12:          # never machine-gun the same sound
            continue
        last[kind] = t
        if kind not in cache:
            cache[kind] = sfx(kind, seed=len(cache))
        lead = 0.2 if kind == "whoosh" else 0.0
        _add(buf, cache[kind] * SFX_GAIN.get(kind, 0.3) * volume, max(0.0, t - lead))
    return buf[: int(SR * seconds)]


def write_wav(path: Path, data: np.ndarray) -> Path:
    data = np.clip(np.asarray(data, np.float32), -1, 1)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes((data * 32767).astype(np.int16).tobytes())
    return Path(path)


def user_track(mood: str) -> Path | None:
    """A CC0/public-domain file from assets/music/licenses.json for this mood, if the user added one."""
    man = ASSETS_DIR / "music" / "licenses.json"
    try:
        items = json.loads(man.read_text())
    except Exception:
        return None
    ok = [i for i in items if str(i.get("license", "")).lower() in ("cc0", "public domain", "pd", "cc0-1.0")
          and mood in (i.get("moods") or [mood]) and (ASSETS_DIR / "music" / i["file"]).exists()]
    return (ASSETS_DIR / "music" / random.choice(ok)["file"]) if ok else None
