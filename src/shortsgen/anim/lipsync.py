"""fix-12: audio-driven lip-sync.

The mouth used to open only from word timings + an English vowel guess (Malayalam words had no Latin vowels, so
every Malayalam word got the same "a" shape). Now each scene's TTS clip (edge-tts MP3) is decoded once into a
loudness envelope (50 values per second, attack/release smoothed) and the mouth opens with the real voice:
syllables, pauses and stresses line up for any language. Word timings still pick the mouth SHAPE (round o/u vs wide
a/e), including Malayalam vowel signs. Stateless lookups -> safe for the parallel render segments."""
from __future__ import annotations

import logging
import math
import re
import subprocess

import numpy as np

log = logging.getLogger("shortsgen.anim")
RATE = 50                       # envelope samples per second
_SR = 8000                      # decode rate (speech loudness only needs a few kHz)

# Malayalam: rounded vowels (o / oo / u / uu / au) as letters and as vowel signs
_ML_ROUND = set("\u0D09\u0D0A\u0D12\u0D13\u0D14\u0D41\u0D42\u0D4A\u0D4B\u0D4C")
_ML_OPEN = set("\u0D05\u0D06\u0D3E\u0D0E\u0D0F\u0D10\u0D46\u0D47\u0D48")
_ML = re.compile("[\u0D00-\u0D7F]")


def envelope_from_samples(x: np.ndarray, sr: int = _SR, rate: int = RATE) -> list[float]:
    """Mono float samples -> 0..1 loudness at `rate` Hz (RMS, gated, normalised to the clip's loud speech,
    fast attack / slower release so the jaw does not chatter)."""
    x = np.asarray(x, np.float32).ravel()
    hop = max(1, sr // rate)
    n = len(x) // hop
    if n <= 0:
        return []
    fr = x[: n * hop].reshape(n, hop)
    rms = np.sqrt(np.mean(fr * fr, axis=1) + 1e-12)
    ref = float(np.percentile(rms, 92)) if n > 4 else float(rms.max())
    if ref <= 1e-5:
        return [0.0] * n
    floor = ref * 0.12
    lvl = np.clip((rms - floor) / max(1e-6, ref - floor), 0.0, 1.0) ** 0.75
    out, v = [], 0.0
    for a in lvl:
        v = v + (a - v) * (0.75 if a > v else 0.35)     # attack / release
        out.append(round(float(v), 3))
    return out


def envelope(path, rate: int = RATE) -> list[float]:
    """Decode any audio file (MP3/WAV) with ffmpeg -> envelope; [] when it cannot be read (the mouth then falls back
    to word timings)."""
    try:
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(_SR), "-f", "s16le", "-"],
                             capture_output=True, check=True, timeout=60).stdout
        x = np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0
        return envelope_from_samples(x, _SR, rate)
    except Exception as e:                                  # noqa: BLE001
        log.warning("lip-sync envelope skipped for %s: %s", path, e)
        return []


def level(env: list[float] | None, t: float, rate: int = RATE) -> float:
    """Envelope value at scene-local time t (linear interpolation; 0 outside the clip)."""
    if not env or t < 0:
        return 0.0
    f = t * rate
    i = int(f)
    if i >= len(env) - 1:
        return float(env[-1]) if i == len(env) - 1 else 0.0
    k = f - i
    return float(env[i]) * (1 - k) + float(env[i + 1]) * k


def roundness(words: list[dict] | None, t: float) -> float:
    """0..1: how rounded the mouth should be for the vowel being spoken now (English or Malayalam)."""
    for w in words or []:
        s, e = w.get("start", 0.0), w.get("end", 0.0)
        if s - 0.02 <= t <= e + 0.02:
            word = str(w.get("word", ""))
            if _ML.search(word):
                vow = [ch for ch in word if ch in _ML_ROUND or ch in _ML_OPEN]
                if not vow:
                    return 0.0
                p = min(len(vow) - 1, int(max(0.0, (t - s) / max(0.06, e - s)) * len(vow)))
                return 1.0 if vow[p] in _ML_ROUND else 0.0
            groups = re.findall(r"[aeiouy]+", re.sub(r"[^a-z]", "", word.lower())) or ["a"]
            p = min(len(groups) - 1, int(max(0.0, (t - s) / max(0.06, e - s)) * len(groups)))
            return 1.0 if groups[p][0] in "ouw" else 0.0
    return 0.0


def mouth(env: list[float] | None, words: list[dict] | None, t: float, mode: str = "audio") -> tuple[float, float]:
    """(openness, roundness) like rig.viseme(). mode: audio | words | off."""
    from .rig import viseme
    if mode == "off":
        return 0.0, 0.0
    if mode != "audio" or not env:
        return viseme(words or [], t)
    a = level(env, t)
    if a < 0.04:
        return 0.0, 0.0
    # tiny syllable flutter on long vowels so a held sound still looks alive
    a = min(1.0, a * (0.92 + 0.08 * math.sin(t * 31.0)))
    return a, roundness(words, t)
