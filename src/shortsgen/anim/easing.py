"""Easing curves + small math helpers."""
import math


def clamp(x, a=0.0, b=1.0):
    return a if x < a else b if x > b else x


def lerp(a, b, t):
    return a + (b - a) * t


def prog(t, start, dur):
    return clamp((t - start) / dur) if dur > 0 else (1.0 if t >= start else 0.0)


def linear(p): return p
def easeInCubic(p): return p ** 3
def easeOutCubic(p): return 1 - (1 - p) ** 3
def easeInOutCubic(p): return 4 * p ** 3 if p < 0.5 else 1 - (-2 * p + 2) ** 3 / 2
def easeOutExpo(p): return 1.0 if p >= 1 else 1 - 2 ** (-10 * p)
def easeInOutSine(p): return -(math.cos(math.pi * p) - 1) / 2


def easeOutBack(p, s=1.70158):
    p -= 1
    return 1 + (s + 1) * p ** 3 + s * p ** 2


def easeOutElastic(p):
    if p in (0, 1):
        return p
    return 2 ** (-10 * p) * math.sin((p * 10 - 0.75) * (2 * math.pi) / 3) + 1


EASINGS = {k: v for k, v in globals().items() if k.startswith("ease") or k == "linear"}


def ease(name: str, p: float) -> float:
    return EASINGS.get(name, easeOutCubic)(clamp(p))
