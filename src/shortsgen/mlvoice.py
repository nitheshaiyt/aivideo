"""fix-9: more natural Malayalam narration from the free edge-tts voices (Midhun / Sobhana).

The service reads one long line in a flat, even rhythm. This module
  1. rewrites the text for the ear: digits / % / decimals -> Malayalam number words, stray English words and
     acronyms -> Malayalam script (small dictionary + phonetic rules);
  2. splits it into short phrases at natural clause boundaries (sentences, commas, connectors such as "പക്ഷേ");
  3. voices every phrase separately (parallel, small pool) and joins them with human-like pauses of varying length
     (about 150-450 ms: short at commas, longer at sentence ends and questions);
  4. polishes the join with a light FFmpeg chain (low-cut, de-ess, tiny room reverb); the final mix still gets the
     channel's EQ / compression / loudness normalisation (render.py).
Everything is optional and fail-safe: any error falls back to the plain one-shot edge-tts path.
Free open-source engines (AI4Bharat Indic Parler-TTS / IndicF5, Meta MMS) were evaluated and not adopted (gated model
downloads / non-commercial licence / CPU cost) - see README fix-9."""
from __future__ import annotations

import hashlib
import logging
import re
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

log = logging.getLogger("shortsgen.mlvoice")

CFG: dict = {"natural": True, "workers": 4, "reverb": True, "rate": "-7%", "pitch_male": "-2Hz",
             "pitch_female": "+1Hz"}


def configure(cfg: dict | None) -> None:
    CFG.update({k: v for k, v in (cfg or {}).items() if k in CFG})


def enabled() -> bool:
    import os
    return bool(CFG.get("natural", True)) and os.getenv("TTS_ML_NATURAL", "1").lower() not in ("0", "false", "no")


# ----------------------------------------------------------------------------- numbers -> Malayalam words
_U = ["പൂജ്യം", "ഒന്ന്", "രണ്ട്", "മൂന്ന്", "നാല്", "അഞ്ച്", "ആറ്", "ഏഴ്", "എട്ട്", "ഒമ്പത്", "പത്ത്", "പതിനൊന്ന്", "പന്ത്രണ്ട്",
      "പതിമൂന്ന്", "പതിനാല്", "പതിനഞ്ച്", "പതിനാറ്", "പതിനേഴ്", "പതിനെട്ട്", "പത്തൊമ്പത്"]
_TENS = {2: ("ഇരുപത്", "ഇരുപത്തി"), 3: ("മുപ്പത്", "മുപ്പത്തി"), 4: ("നാൽപത്", "നാൽപത്തി"), 5: ("അമ്പത്", "അമ്പത്തി"),
         6: ("അറുപത്", "അറുപത്തി"), 7: ("എഴുപത്", "എഴുപത്തി"), 8: ("എൺപത്", "എൺപത്തി"), 9: ("തൊണ്ണൂറ്", "തൊണ്ണൂറ്റി")}
_HUND = {1: ("നൂറ്", "നൂറ്റി"), 2: ("ഇരുനൂറ്", "ഇരുനൂറ്റി"), 3: ("മുന്നൂറ്", "മുന്നൂറ്റി"), 4: ("നാനൂറ്", "നാനൂറ്റി"),
         5: ("അഞ്ഞൂറ്", "അഞ്ഞൂറ്റി"), 6: ("അറുനൂറ്", "അറുനൂറ്റി"), 7: ("എഴുനൂറ്", "എഴുനൂറ്റി"), 8: ("എണ്ണൂറ്", "എണ്ണൂറ്റി"),
         9: ("തൊള്ളായിരം", "തൊള്ളായിരത്തി")}
_THOU = {1: ("ആയിരം", "ആയിരത്തി"), 2: ("രണ്ടായിരം", "രണ്ടായിരത്തി"), 3: ("മൂവായിരം", "മൂവായിരത്തി"), 4: ("നാലായിരം", "നാലായിരത്തി"),
         5: ("അയ്യായിരം", "അയ്യായിരത്തി"), 6: ("ആറായിരം", "ആറായിരത്തി"), 7: ("ഏഴായിരം", "ഏഴായിരത്തി"),
         8: ("എണ്ണായിരം", "എണ്ണായിരത്തി"), 9: ("ഒമ്പതിനായിരം", "ഒമ്പതിനായിരത്തി")}
_VOWEL_SIGN = {"ഒ": "യൊ", "ഏ": "യേ", "ആ": "യാ", "അ": "യ", "എ": "യെ", "ഇ": "യി", "ഉ": "യു"}


def _join_stem(stem: str, unit: str) -> str:
    """ഇരുപത്തി + ഒന്ന് -> ഇരുപത്തിയൊന്ന്; ഇരുപത്തി + രണ്ട് -> ഇരുപത്തിരണ്ട്"""
    if unit and unit[0] in _VOWEL_SIGN:
        return stem + _VOWEL_SIGN[unit[0]] + unit[1:]
    return stem + unit


def _below_100(n: int) -> str:
    if n < 20:
        return _U[n]
    t, u = divmod(n, 10)
    return _TENS[t][0] if u == 0 else _join_stem(_TENS[t][1], _U[u])


def _below_1000(n: int) -> str:
    h, r = divmod(n, 100)
    if not h:
        return _below_100(r)
    return _HUND[h][0] if r == 0 else _join_stem(_HUND[h][1], _below_100(r))


def number_words(n: int) -> str:
    """0 .. 99,99,99,999 in Malayalam words (Indian grouping: ലക്ഷം, കോടി)."""
    if n < 0:
        return "മൈനസ് " + number_words(-n)
    if n < 1000:
        return _below_1000(n)
    if n < 10000 and n % 1000 == 0 or n < 100000:
        th, r = divmod(n, 1000)
        head = _THOU.get(th)
        if th == 10:
            head = ("പതിനായിരം", "പതിനായിരത്തി")
        if head is None:                                   # 11,000 ... 99,000: "<number> ആയിരം"
            head = (_below_100(th) + " ആയിരം", _below_100(th) + " ആയിരത്തി")
        if r == 0:
            return head[0]
        return head[1] + " " + _below_1000(r)
    if n < 10_000_000:
        l, r = divmod(n, 100000)
        return ("ഒരു" if l == 1 else number_words(l)) + " ലക്ഷം" + (" " + number_words(r) if r else "")
    c, r = divmod(n, 10_000_000)
    return ("ഒരു" if c == 1 else number_words(c)) + " കോടി" + (" " + number_words(r) if r else "")


_NUM = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{2,3})+|\d+)(?:\.(\d+))?(?:\s*(%|ശതമാനം))?")


def numbers_to_words(text: str) -> str:
    def rep(m):
        whole = int(m.group(1).replace(",", ""))
        if whole > 99_99_99_999:
            return m.group(0)
        out = number_words(whole)
        if m.group(2):
            out += " ദശാംശം " + " ".join(_U[int(d)] for d in m.group(2))
        if m.group(3):
            out += " ശതമാനം"
        return out
    return _NUM.sub(rep, text or "")


# ----------------------------------------------------------------------------- English words -> Malayalam script
_LETTERS = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", ["എ", "ബി", "സി", "ഡി", "ഇ", "എഫ്", "ജി", "എച്ച്", "ഐ", "ജെ", "കെ", "എൽ", "എം", "എൻ",
                                                    "ഒ", "പി", "ക്യൂ", "ആർ", "എസ്", "ടി", "യു", "വി", "ഡബ്ല്യു", "എക്സ്", "വൈ", "സെഡ്"]))
_DICT = {"nasa": "നാസ", "isro": "ഇസ്രോ", "wifi": "വൈഫൈ", "wi-fi": "വൈഫൈ", "ai": "എഐ", "dna": "ഡിഎൻഎ", "gps": "ജിപിഎസ്",
         "usa": "യുഎസ്എ", "uk": "യുകെ", "un": "യുഎൻ", "ok": "ഓകെ", "tv": "ടിവി", "youtube": "യൂട്യൂബ്", "google": "ഗൂഗിൾ",
         "internet": "ഇന്റർനെറ്റ്", "computer": "കമ്പ്യൂട്ടർ", "mobile": "മൊബൈൽ", "phone": "ഫോൺ", "robot": "റോബോട്ട്",
         "video": "വീഡിയോ", "science": "സയൻസ്", "space": "സ്പേസ്", "earth": "ഭൂമി", "octopus": "ഒക്ടോപസ്", "dinosaur": "ദിനോസർ",
         "tetris": "ടെട്രിസ്", "ai": "എഐ", "covid": "കോവിഡ്", "bitcoin": "ബിറ്റ്കോയിൻ", "facebook": "ഫെയ്സ്ബുക്ക്",
         "instagram": "ഇൻസ്റ്റാഗ്രാം", "whatsapp": "വാട്സ്ആപ്പ്", "app": "ആപ്പ്", "online": "ഓൺലൈൻ", "data": "ഡാറ്റ",
         "mars": "ചൊവ്വ", "moon": "ചന്ദ്രൻ", "sun": "സൂര്യൻ", "km": "കിലോമീറ്റർ", "kg": "കിലോഗ്രാം", "cm": "സെന്റീമീറ്റർ",
         "mm": "മില്ലിമീറ്റർ", "m": "മീറ്റർ"}
_DIGRAPH = [("tch", "ച്ച"), ("sch", "സ്ക"), ("th", "ത"), ("sh", "ഷ"), ("ch", "ച"), ("kh", "ഖ"), ("ph", "ഫ"), ("ck", "ക്ക"),
            ("ng", "ങ്ഗ"), ("gh", "ഗ"), ("wh", "വ"), ("qu", "ക്വ")]
_VOWELS2 = ["ee", "oo", "ai", "ay", "ou", "ow", "oa", "ea"]
_CONS = {"b": "ബ", "c": "ക", "d": "ഡ", "f": "ഫ", "g": "ഗ", "h": "ഹ", "j": "ജ", "k": "ക", "l": "ല", "m": "മ", "n": "ന",
         "p": "പ", "q": "ക", "r": "ര", "s": "സ", "t": "ട", "v": "വ", "w": "വ", "x": "ക്സ", "y": "യ", "z": "സ"}
_V_IND = {"a": "അ", "e": "എ", "i": "ഇ", "o": "ഒ", "u": "ഉ", "ee": "ഈ", "oo": "ഊ", "ai": "ഐ", "ay": "ഏ", "ou": "ഔ", "ow": "ഔ",
          "oa": "ഓ", "ea": "ഈ"}
_V_SIGN = {"a": "", "e": "െ", "i": "ി", "o": "ൊ", "u": "ു", "ee": "ീ", "oo": "ൂ", "ai": "ൈ", "ay": "േ", "ou": "ൗ", "ow": "ൗ",
           "oa": "ോ", "ea": "ീ"}
_CHILLU = {"ല": "ൽ", "ര": "ർ", "ന": "ൻ", "ണ": "ൺ"}


def transliterate(word: str) -> str:
    """Rough phonetic Latin -> Malayalam (good enough for the odd English word; the dictionary covers common ones)."""
    w = word.lower()
    if w in _DICT:
        return _DICT[w]
    if word.isupper() and 2 <= len(word) <= 5:
        return "".join(_LETTERS.get(ch, ch) for ch in word)
    if len(w) > 3 and w.endswith("e") and w[-2] not in "aeiou":      # silent final e (name, make)
        w = w[:-1]
    if len(w) > 2 and w.endswith("y") and w[-2] not in "aeiou":      # battery, happy: final y = ee
        w = w[:-1] + "ee"
    toks: list[tuple[str, str]] = []                                  # ("c", base consonant) | ("v", vowel key)
    i = 0
    while i < len(w):
        v2 = next((v for v in _VOWELS2 if w.startswith(v, i)), None)
        if v2:
            toks.append(("v", v2)); i += 2; continue
        d = next(((k, m) for k, m in _DIGRAPH if w.startswith(k, i)), None)
        if d:
            toks.append(("c", d[1])); i += len(d[0]); continue
        ch = w[i]
        if ch in "aeiou":
            toks.append(("v", ch))
        elif ch == "c" and i + 1 < len(w) and w[i + 1] in "eiy":
            toks.append(("c", "സ"))
        elif ch == "y" and i + 1 < len(w) and w[i + 1] not in "aeiou" and toks and toks[-1][0] == "c":
            toks.append(("v", "i"))                                   # python: y between consonants = i
        elif ch in _CONS:
            toks.append(("c", _CONS[ch]))
        i += 1
    if w.endswith("ng") and toks and toks[-1][1] == "ങ്ഗ":
        toks[-1] = ("c", "ങ്")
    out = ""
    k = 0
    while k < len(toks):
        kind, m = toks[k]
        nxt = toks[k + 1] if k + 1 < len(toks) else None
        if kind == "v":
            out += _V_IND[m]
            k += 1
        elif nxt and nxt[0] == "v":
            out += m + _V_SIGN[nxt[1]]
            k += 2
        else:
            if m.endswith("്"):
                out += m
            elif nxt is None and m in _CHILLU:
                out += _CHILLU[m]
            else:
                out += m + "്"
            k += 1
    return out or word


_LATIN_WORD = re.compile(r"[A-Za-z][A-Za-z'\-]*")


def latin_to_malayalam(text: str) -> str:
    return _LATIN_WORD.sub(lambda m: transliterate(m.group(0).replace("'", "")), text or "")


def spoken(text: str) -> str:
    """Text as it should be SPOKEN (also what the Malayalam captions then show)."""
    t = numbers_to_words(text or "")
    t = latin_to_malayalam(t)
    return re.sub(r"[ \t]{2,}", " ", t).strip()


# ----------------------------------------------------------------------------- phrases + pauses
_CONNECT = {"എന്നാൽ", "പക്ഷേ", "പക്ഷെ", "കാരണം", "അതുകൊണ്ട്", "അങ്ങനെ", "പിന്നെ", "എന്നിട്ട്", "അപ്പോൾ", "അതിനാൽ", "കൂടാതെ",
            "എങ്കിലും", "ഇതിനിടയിൽ", "അതേസമയം"}
_SENT = re.compile(r"(?<=[.!?।…])\s+")


def _jit(seed: str, lo: float, hi: float) -> float:
    h = int(hashlib.md5(seed.encode("utf-8")).hexdigest()[:6], 16) / 0xFFFFFF
    return lo + (hi - lo) * h


def phrases(text: str, max_words: int = 9) -> list[tuple[str, float]]:
    """[(phrase, pause_after_seconds)]: pauses vary ~150-450 ms (comma / connector 150-250, sentence 300-420, ? 350-450)."""
    out: list[tuple[str, float]] = []
    sents = [s.strip() for s in _SENT.split(text.strip()) if s.strip()]
    for si, s in enumerate(sents):
        end = s[-1] if s[-1] in ".!?।…" else ""
        parts = [p.strip() for p in re.split(r"(?<=[,;:])\s+", s) if p.strip()]
        chunks: list[str] = []
        for p in parts:
            ws = p.split()
            while len(ws) > max_words:
                cut = next((i for i in range(len(ws) // 2, 3, -1) if ws[i] in _CONNECT), None) or \
                    next((i for i in range(len(ws) // 2 + 1, len(ws) - 3) if ws[i] in _CONNECT), None) or len(ws) // 2
                chunks.append(" ".join(ws[:cut]))
                ws = ws[cut:]
            chunks.append(" ".join(ws))
        for ci, ch in enumerate(chunks):
            last = ci == len(chunks) - 1
            if last:
                pause = _jit(f"{si}|{ch}", 0.35, 0.45) if end in "?" else _jit(f"{si}|{ch}", 0.30, 0.42)
            else:
                pause = _jit(f"{si}.{ci}|{ch}", 0.15, 0.25)
            out.append((ch, round(pause, 3)))
    if out:
        out[-1] = (out[-1][0], 0.0)
    return out


# ----------------------------------------------------------------------------- synthesis
POLISH = ("highpass=f=70,equalizer=f=4800:t=q:w=1.4:g=-1.5,deesser=i=0.25:m=0.5:f=0.5:s=o"
          ",aecho=0.88:0.9:45|90:0.09|0.05")


def _ffprobe(path: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, timeout=60)
    return float(r.stdout.strip() or 0)


def _trim(src: Path, dst: Path) -> float:
    """Cut the service's leading / trailing silence of one phrase (keeps ~30 ms) so the pauses are the ones WE chose.
    Returns the number of seconds removed at the start (word timings shift by that)."""
    d0 = _ffprobe(src)
    mid = dst.with_suffix(".s.wav")
    th = "silenceremove=start_periods=1:start_silence=0.03:start_threshold=-48dB:detection=peak"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-af", th, str(mid)], check=True, timeout=120)
    d1 = _ffprobe(mid)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mid), "-af", f"areverse,{th},areverse", str(dst)],
                   check=True, timeout=120)
    mid.unlink(missing_ok=True)
    return max(0.0, d0 - d1) if d1 > 0.2 else 0.0


def _concat(files: list[Path], pauses: list[float], out_mp3: Path, polish: bool) -> None:
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    labels = []
    n = 0
    for f, p in zip(files, pauses):
        cmd += ["-i", str(f)]
        labels.append(f"[{n}:a]aresample=24000,aformat=sample_fmts=fltp:channel_layouts=mono[a{n}]")
        n += 1
        if p > 0.001:
            cmd += ["-f", "lavfi", "-t", f"{p:.3f}", "-i", "anullsrc=r=24000:cl=mono"]
            labels.append(f"[{n}:a]aformat=sample_fmts=fltp:channel_layouts=mono[a{n}]")
            n += 1
    chain = "".join(f"[a{i}]" for i in range(n))
    flt = ";".join(labels) + f";{chain}concat=n={n}:v=0:a=1[j]"
    last = "[j]" + (POLISH + "," if polish else "") + "aresample=44100[o]"
    cmd += ["-filter_complex", flt + ";" + last, "-map", "[o]", "-c:a", "libmp3lame", "-q:a", "2", str(out_mp3)]
    subprocess.run(cmd, check=True, timeout=300)


def synthesize(text: str, out_mp3: Path, voice: str, rate: str, pitch: str, base_synth) -> dict | None:
    """Natural Malayalam line. `base_synth(text, path, voice, rate, pitch)` is tts.synthesize with natural=off.
    Returns the usual {"path", "duration", "words", "voice"} dict or None (caller falls back to the plain path)."""
    out_mp3 = Path(out_mp3)
    try:
        sp = spoken(text)
        ph = phrases(sp)
        if len(ph) < 2:
            return None
        tmp = Path(tempfile.mkdtemp(prefix="mlv_", dir=str(out_mp3.parent)))
        files = [tmp / f"p{i:02d}.mp3" for i in range(len(ph))]

        def one(i):
            return base_synth(ph[i][0], files[i], voice, rate, pitch)
        with ThreadPoolExecutor(max_workers=max(1, int(CFG.get("workers", 4)))) as ex:
            res = list(ex.map(one, range(len(ph))))
        pauses = [p for _, p in ph]
        trimmed = []
        words, t0 = [], 0.0
        for i, (r, p) in enumerate(zip(res, pauses)):
            tf = tmp / f"t{i:02d}.wav"
            try:
                lead = _trim(Path(r["path"]), tf)
            except Exception:
                tf, lead = Path(r["path"]), 0.0
            trimmed.append(tf)
            dur = _ffprobe(tf)
            for w in r["words"]:
                st = max(0.0, w["start"] - lead)
                words.append({**w, "start": st + t0, "end": max(st + 0.04, w["end"] - lead) + t0})
            t0 += dur + p
        _concat(trimmed, pauses, out_mp3, polish=bool(CFG.get("reverb", True)))
        for f in list(files) + list(trimmed) + [tmp]:
            try:
                f.unlink(missing_ok=True) if f.is_file() or not f.is_dir() else f.rmdir()
            except OSError:
                pass
        dur = _ffprobe(out_mp3)
        if dur < 0.5:
            return None
        return {"path": str(out_mp3), "duration": dur, "words": words, "voice": res[0].get("voice", voice)}
    except Exception as e:
        log.warning("natural Malayalam path failed (%s) - plain edge-tts instead", str(e)[:160])
        return None
