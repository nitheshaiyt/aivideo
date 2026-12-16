"""Burned-in caption builder (ASS / libass).

Style (from the reference reel): heavy condensed bold font, white text with a thick black outline,
key words in yellow, short 1-2 line phrases placed upper-middle, plus a big hook title for the
first ~3 seconds."""
from __future__ import annotations

import functools
import re
from pathlib import Path

WHITE = "&H00FFFFFF"
BLACK = "&H00000000"
YELLOW = "&H0000E5FF"     # #FFE500 in ASS BGR order
SHADOW = "&H80000000"


def _ts(t: float) -> str:
    t = max(0.0, t)
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _norm(w: str) -> str:
    return re.sub(r"[^a-z0-9\u0d00-\u0d7f]", "", w.lower())      # fix-8: Malayalam letters count too


@functools.lru_cache(maxsize=4096)
def _vlen(s: str) -> int:
    """Visual length in 'Latin caption characters'. Malayalam is measured shaped (HarfBuzz via skia) - its glyphs
    are ~2x wider than the condensed Latin caption font, so the old character count let lines run off screen."""
    if not re.search("[\u0D00-\u0D7F]", s):
        return len(s)
    try:
        from .anim.gfx import shaped_width
        return max(1, round(shaped_width(s, 100) / 50))
    except Exception:
        import unicodedata
        return round(1.6 * sum(0 if unicodedata.category(ch) in ("Mn", "Cf") else 1 for ch in s))


def _esc(s: str) -> str:
    return s.replace("\\", "").replace("{", "(").replace("}", ")")


def align_display_words(scene_text: str, words: list[dict]) -> list[dict]:
    """Map TTS word boundaries back to the original tokens so punctuation is kept for phrasing."""
    tokens = scene_text.split()
    out, p = [], 0
    for w in words:
        nw = _norm(w["word"])
        disp = w["word"]
        for j in range(p, min(p + 4, len(tokens))):
            nt = _norm(tokens[j])
            if nt and (nt == nw or nt.startswith(nw) or nw.startswith(nt)):
                disp = tokens[j]
                p = j + 1
                break
        out.append({**w, "display": disp})
    return out


FUNCTION_WORDS = {"a", "an", "the", "of", "to", "and", "or", "in", "on", "at", "for", "with", "by", "from",
                  "is", "are", "was", "its", "their", "your", "our", "his", "her", "than", "that", "as", "into"}


def group_phrases(words: list[dict], max_words: int, max_chars: int) -> list[list[dict]]:
    phrases, cur = [], []
    for w in words:
        cur_len = sum(_vlen(x["display"]) + 1 for x in cur)
        dangling = bool(cur) and _norm(cur[-1]["display"]) in FUNCTION_WORDS
        limit_words = max_words + (1 if dangling else 0)
        limit_chars = max_chars + (6 if dangling else 0)
        if cur and (len(cur) >= limit_words or cur_len + _vlen(w["display"]) > limit_chars):
            phrases.append(cur)
            cur = []
        cur.append(w)
        if re.search(r"[.!?,;:\u2014-]$", w["display"]) and len(cur) >= 1:
            phrases.append(cur)
            cur = []
    if cur:
        phrases.append(cur)
    # merge dangling single short words into the previous phrase when it fits
    merged = []
    for ph in phrases:
        if merged and len(ph) == 1 and len(ph[0]["display"]) <= 4 and len(merged[-1]) < max_words + 1 \
                and not re.search(r"[.!?]$", merged[-1][-1]["display"]):
            merged[-1] = merged[-1] + ph
        else:
            merged.append(ph)
    return merged


def _wrap_two_lines(tokens: list[str], line_chars: int) -> list[list[str]]:
    total = sum(_vlen(t) for t in tokens) + len(tokens) - 1
    if total <= line_chars or len(tokens) == 1:
        return [tokens]
    best, best_diff = 1, 10**9
    for k in range(1, len(tokens)):
        a = sum(_vlen(t) for t in tokens[:k]) + k - 1
        b = sum(_vlen(t) for t in tokens[k:]) + len(tokens) - k - 1
        if abs(a - b) < best_diff:
            best, best_diff = k, abs(a - b)
    return [tokens[:best], tokens[best:]]


def _is_key(word: str, keyset: set[str]) -> bool:
    n = _norm(word)
    return bool(n) and (n in keyset or any(ch.isdigit() for ch in n))


def _wrap_title(text: str, line_chars: int) -> list[str]:
    lines, line = [], ""
    for wd in text.split():
        if line and len(line) + 1 + len(wd) > line_chars:
            lines.append(line)
            line = wd
        else:
            line = f"{line} {wd}".strip()
    if line:
        lines.append(line)
    return lines


def word_tag(t: str, key: bool, w0: int, anim: str, white: str = WHITE, yellow: str = YELLOW) -> str:
    """One caption word with its timed animation (w0 = ms after the line appears when the word is spoken).
    pop (fix-12): the word scales up 114% and glows warm white (key words stay yellow) as it is spoken, then settles.
    highlight: colour glow only (the fix-6 look). off: static colours. {\\r} stops tags leaking to later words."""
    if anim == "pop":
        hl, back = ("", "") if key else ("\\c&HB0F3FF&", f"\\c{white}")
        base = f"\\c{yellow}" if key else ""
        return (f"{{{base}\\t({w0},{w0 + 80},\\fscx114\\fscy114{hl})"
                f"\\t({w0 + 80},{w0 + 240},\\fscx100\\fscy100{back})}}{t}{{\\r}}")
    if key:
        return f"{{\\c{yellow}}}{t}{{\\r}}"
    if anim == "highlight":
        return f"{{\\t({w0},{w0 + 90},\\c&HB0F3FF&)\\t({w0 + 260},{w0 + 520},\\c{white})}}{t}{{\\r}}"
    return t


def _frame_size(width, height, mode: str) -> tuple[int, int]:
    """Frame size as ints. A wrong type (fix-11: the long-video width arrived as a (start, dur) tuple) is logged
    and replaced by the standard size for the mode instead of crashing after the whole render."""
    try:
        w, h = int(width), int(height)
        if w > 0 and h > 0:
            return w, h
    except (TypeError, ValueError):
        pass
    import logging
    w, h = (1080, 1920) if mode == "short" else (1920, 1080)
    logging.getLogger("shortsgen.captions").error("build_ass got width=%r height=%r - using %dx%d", width, height, w, h)
    return w, h


def build_ass(scenes: list[dict], out_path: Path, width: int, height: int, mode: str, settings: dict,
              hook_text: str = "", hook_seconds: float = 3.0, total_duration: float | None = None,
              style: dict | None = None, delay: float = 0.0, blackout: list | None = None,
              avoid: list | None = None) -> Path:
    """blackout: windows with no phrase captions; avoid: windows that chapter titles must not overlap (CTA)."""
    """delay: no captions before this time (poster first frame); blackout: [(t0, t1)] windows without captions
    (the animated Subscribe/Follow CTA sits where captions would be)."""
    width, height = _frame_size(width, height, mode)     # fix-11: never crash on a bad size (was a tuple)
    """scenes: [{text, keywords, start, words:[{word,start,end}] (absolute times), section, section_start}]"""
    cap = settings.get("captions", {})
    st = style or {}
    upper = st.get("uppercase", cap.get("uppercase", True))
    font = st.get("font") or cap.get("font", "Anton")
    title_font = cap.get("title_font", font)
    short = mode == "short"
    fs = st.get("size") or (cap.get("short_font_size", 104) if short else cap.get("long_font_size", 70))
    outline = st.get("outline_width") or (9 if short else 6)
    if not short and style:
        outline = max(5, int(outline * 0.7))
    WHITE_, YELLOW_, BLACK_ = st.get("primary", WHITE), st.get("keyword", YELLOW), st.get("outline", BLACK)
    hook_fs = int(fs * 1.22) if short else int(fs * 1.9)
    # fix-8: complex scripts (Malayalam) - libass only shapes conjuncts/vowel signs with letter spacing 0
    # (Spacing 1 renders every sign separately on dotted circles), and Malayalam headings need a Malayalam font.
    ml_re = re.compile("[\u0D00-\u0D7F]")
    complex_ = "malayalam" in str(font).lower() or any(ml_re.search(str(sc.get("text", "")) + str(sc.get("section") or ""))
                                                        for sc in scenes)
    sp = 0 if complex_ else 1
    if any(ml_re.search(str(sc.get("section") or "")) for sc in scenes) or ml_re.search(str(hook_text or "")):
        title_font = "Noto Sans Malayalam"

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font},{fs},{WHITE_},{YELLOW_},{BLACK_},{SHADOW},0,0,0,0,100,100,{sp},0,1,{outline},3,5,60,60,60,1
Style: Hook,{title_font},{hook_fs},{WHITE},{YELLOW},{BLACK},{SHADOW},0,0,0,0,100,100,{sp},0,1,{outline + 2},4,8,50,50,60,1
Style: Section,{title_font},{int(fs * 1.7)},{YELLOW},{WHITE},{BLACK},{SHADOW},0,0,0,0,100,100,{sp},0,1,{outline + 2},4,5,80,80,60,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    cx = width // 2
    cy = int(height * (st.get("y_ratio") or cap.get("short_y_ratio", 0.40))) if short else int(height * 0.86)
    max_words, max_chars, line_chars = (4, 24, 15) if short else (7, 42, 42)
    # fix-12: animated word-by-word captions (edge-tts word boundaries; Malayalam too): pop | highlight | off
    word_anim = st.get("word_anim")
    if word_anim is None:
        try:
            from .anim.quality import resolve
            word_anim = resolve(settings)["word_captions"]
        except Exception:                                   # noqa: BLE001
            word_anim = "pop"

    # ---- hook title (first ~3 s)
    if hook_text:
        ht = hook_text.upper() if upper else hook_text
        lines = _wrap_title(_esc(ht), 12 if short else 24)[:3]
        parts = []
        for i, ln in enumerate(lines):
            colour = YELLOW if i == len(lines) - 1 and len(lines) > 1 else WHITE
            parts.append(f"{{\\c{colour}}}{ln}")
        y = int(height * 0.11) if short else int(height * 0.30)
        anim = "{\\fad(120,200)\\fscx70\\fscy70\\t(0,180,\\fscx100\\fscy100)}"
        events.append(f"Dialogue: 2,{_ts(0)},{_ts(hook_seconds)},Hook,,0,0,0,,{{\\an8\\pos({cx},{y})}}{anim}" + "\\N".join(parts))

    # ---- section title cards (long-form)
    if not short:
        for sc in scenes:
            if sc.get("section_start") and sc.get("section"):
                t0 = sc["start"] + delay
                for b0, b1 in (blackout or []) + (avoid or []):   # don't collide with the subscribe/follow CTA (top band)
                    if b0 - 2.6 < t0 < b1:
                        t0 = b1
                txt = _esc(sc["section"].upper() if upper else sc["section"])
                # top sky band: clear of the characters' faces and of the bottom captions
                events.append(f"Dialogue: 2,{_ts(t0)},{_ts(t0 + 2.6)},Section,,0,0,0,,{{\\an8\\pos({cx},{int(height * 0.05)})\\fad(150,250)}}{txt}")

    # ---- phrase captions
    for sc in scenes:
        if sc.get("no_captions"):      # quiz / myth / rank cards already show their text on screen
            continue
        # fix-8: English captions for a Malayalam narration come pre-timed (language.timed_translation)
        words = sc.get("caption_words") or align_display_words(sc["text"], sc.get("words") or [])
        if not words:
            continue
        keyset = set()
        for k in sc.get("keywords") or []:
            keyset.update(_norm(x) for x in str(k).split())
        keyset.discard("")
        phrases = group_phrases(words, max_words, max_chars)
        scene_end = sc["end"]
        for pi, ph in enumerate(phrases):
            start = ph[0]["start"]
            if pi + 1 < len(phrases):
                end = phrases[pi + 1][0]["start"]
            else:
                end = min(scene_end, ph[-1]["end"] + 0.35)
            if end - start < 0.15:
                end = start + 0.15
            if end <= delay:
                continue
            start = max(start, delay)
            if any(b0 - 0.05 < start < b1 or b0 < end < b1 + 0.05 or (start <= b0 and end >= b1) for b0, b1 in (blackout or [])):
                cut = [(b0, b1) for b0, b1 in (blackout or []) if start < b1 and end > b0][0]
                if start < cut[0] - 0.3:
                    end = cut[0]
                else:
                    continue
            toks = []
            for w in ph:
                d = re.sub(r"[\"\u201c\u201d]", "", w["display"])
                d = re.sub(r"[.,;:\u2014]+$", "", d) or d
                d = d.upper() if upper else d
                toks.append((_esc(d), _is_key(w["display"], keyset)))
            lines = _wrap_two_lines([t for t, _ in toks], line_chars)
            idx, out_lines = 0, []
            for ln in lines:
                seg = []
                for t in ln:
                    key = toks[idx][1]
                    # fix-6: the word being spoken glows a soft warm white, then settles (gentle karaoke feel;
                    # colour only, so the line never jiggles). {\\r} stops the highlight leaking to later words.
                    w0 = int(max(0.0, ph[idx]["start"] - start) * 1000) if idx < len(ph) else 0
                    seg.append(word_tag(t, key, w0, word_anim, WHITE_, YELLOW_))
                    idx += 1
                out_lines.append(" ".join(seg))
            pop = "{\\fad(110,70)}"
            pos = f"{{\\an5\\pos({cx},{cy})}}" if short else f"{{\\an2\\pos({cx},{int(height - 70)})}}"
            events.append(f"Dialogue: 1,{_ts(start)},{_ts(end)},Caption,,0,0,0,,{pos}{pop}" + "\\N".join(out_lines))

    Path(out_path).write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return Path(out_path)
