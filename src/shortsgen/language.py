"""Fix-8: video language support (English default, Malayalam mode).

- voices: one edge-tts voice per video (ml-IN-MidhunNeural / ml-IN-SobhanaNeural for Malayalam)
- quality checks that catch broken Malayalam (wrong script, orphan vowel signs / viramas, replacement characters,
  looping repeats, untranslated English sentences) before anything is voiced
- writing fluent Malayalam: an English script is written + fact-checked by the normal writer, then rendered into
  natural spoken Malayalam by the LLM (Gemini -> Groq -> Pollinations chain) with the checks above as a validator,
  followed by one native-speaker style polish pass
- English captions for a Malayalam narration: each scene's English line is timed across that scene's Malayalam
  word timings (so pauses line up)
"""
from __future__ import annotations

import logging
import re
import unicodedata

log = logging.getLogger("shortsgen.language")

LANGS = {"en": "English", "ml": "Malayalam"}
ML_VOICES = {"male": "ml-IN-MidhunNeural", "female": "ml-IN-SobhanaNeural"}
ML_FONT = "Noto Sans Malayalam"           # assets/fonts/NotoSansMalayalam-*.ttf (OFL) - libass + HarfBuzz shape it
ML_RANGE = "\u0D00-\u0D7F"
_ML = re.compile(f"[{ML_RANGE}]")
_LATIN = re.compile(r"[A-Za-z]")
# dependent vowel signs, virama, au length mark, vocalic vowel signs: may never start a word
_DEPENDENT = re.compile(r"(^|[\s\"'(\[\u2018\u201c])[\u0D3E-\u0D4D\u0D57\u0D62\u0D63]")
_DOUBLE_SIGN = re.compile(r"[\u0D4D]{2,}|[\u0D3E-\u0D4C]{2,}")


def norm_lang(lang: str | None) -> str:
    l = str(lang or "en").strip().lower()
    return "ml" if l in ("ml", "malayalam", "mal", "ml-in") else "en"


def is_ml(lang: str | None) -> bool:
    return norm_lang(lang) == "ml"


def ml_voice(choice: str | None = None) -> str:
    c = str(choice or "").strip()
    if c in ML_VOICES.values():
        return c
    return ML_VOICES["female"] if c.lower() in ("female", "sobhana", "f") else ML_VOICES["male"]


def nfc(text: str) -> str:
    """Unicode NFC + Malayalam chillu normalisation (old ZWJ chillu sequences -> atomic chillu letters)."""
    t = unicodedata.normalize("NFC", str(text or ""))
    for old, new in (("\u0D23\u0D4D\u200D", "\u0D7A"), ("\u0D28\u0D4D\u200D", "\u0D7B"), ("\u0D30\u0D4D\u200D", "\u0D7C"),
                     ("\u0D32\u0D4D\u200D", "\u0D7D"), ("\u0D33\u0D4D\u200D", "\u0D7E"), ("\u0D15\u0D4D\u200D", "\u0D7F")):
        t = t.replace(old, new)
    return t.replace("\uFEFF", "")


def ml_ratio(text: str) -> float:
    ml, lat = len(_ML.findall(text or "")), len(_LATIN.findall(text or ""))
    return ml / max(1, ml + lat)


def ml_quality_error(text: str, min_ratio: float = 0.8) -> str | None:
    """None when the text looks like well-formed Malayalam; otherwise a short reason (fed back to the LLM)."""
    t = nfc(text)
    if not t.strip():
        return "empty line"
    if "\uFFFD" in t or "?" * 3 in t:
        return "contains broken characters (\uFFFD / ???)"
    if not _ML.search(t):
        return "not written in Malayalam script"
    r = ml_ratio(t)
    if r < min_ratio:
        return f"too much English/Latin text ({int((1 - r) * 100)}%) - write it in Malayalam script"
    if _DEPENDENT.search(t):
        return "a word starts with a vowel sign or virama (broken Malayalam spelling)"
    if _DOUBLE_SIGN.search(t):
        return "doubled vowel signs / viramas (broken Malayalam spelling)"
    if re.search(r"[\u0900-\u097F\u0B80-\u0BFF\u0C00-\u0C7F]", t):
        return "contains Hindi/Tamil/Telugu letters mixed into Malayalam"
    toks = t.split()
    for n in (3, 4):
        grams = [" ".join(toks[i:i + n]) for i in range(max(0, len(toks) - n + 1))]
        if grams and max(grams.count(g) for g in set(grams)) >= 3:
            return "the same phrase repeats again and again"
    return None


def script_quality_error(lines: list[str], min_ratio: float = 0.8) -> str | None:
    bad = []
    for i, ln in enumerate(lines):
        e = ml_quality_error(ln, min_ratio)
        if e:
            bad.append(f"line {i + 1}: {e}")
    return "; ".join(bad[:6]) if bad else None


def words(text: str) -> int:
    return len(re.findall(rf"[A-Za-z0-9']+|[{ML_RANGE}\u200C\u200D]+", text or ""))


# ------------------------------------------------------------------ LLM: translate / polish
SYSTEM_ML = ("You are a native Malayalam scriptwriter and voice-over editor from Kerala. You write fluent, natural, "
             "SPOKEN, conversational Malayalam (the way a friendly Malayali explains things to a friend, like a popular "
             "Malayalam YouTube explainer - never stiff, bookish written Malayalam), in correct Malayalam Unicode script, "
             "never transliterated, never word-by-word translation. Reply with strict JSON only.")


def to_malayalam(script: dict, mode: str = "short") -> dict:
    """English script (already fact-checked) -> fluent spoken Malayalam, scene by scene (same count and order).
    Keeps the English line in scene['text_en'] (English captions / planner). Title/hook/description in Malayalam."""
    from . import llm
    scenes = script["scenes"]
    listing = "\n".join(f"{i + 1}. {sc['text']}" for i, sc in enumerate(scenes))
    prompt = f"""Rewrite this YouTube {'Short' if mode == 'short' else 'video'} narration in fluent, natural spoken Malayalam.
Title: {script.get('title')}
Narration ({len(scenes)} lines):
{listing}

Rules:
- Exactly {len(scenes)} lines, same order and meaning; each line natural Malayalam a Malayali would say aloud.
- Malayalam Unicode script only. Keep numbers as digits. Well-known names may stay as they are commonly written in
  Malayalam (transliterate them into Malayalam script, e.g. "നാസ"); no English sentences.
- Short, clear sentences that sound good when read by a text-to-speech voice. No literal word-by-word translation.
- Colloquial spoken style (സംസാരഭാഷ): everyday words and verb forms people actually say aloud, not formal / Sanskritised written
  Malayalam; at most about 12 words per sentence; use commas where a speaker would pause; an occasional natural
  conversational touch ("അറിയാമോ?", "ശരിക്കും", "നോക്കാം") but never forced.
- Write numbers and English words so they are easy to say: digits are fine (they are spoken as Malayalam number words);
  any English term is written in Malayalam script.
- The last line keeps the question to the viewer as a plain question. Do NOT add "subscribe", "follow" or "comment" asks (the channel adds its own Malayalam closing line after it).
Return JSON: {{"title_ml": "catchy Malayalam title (max 70 characters)", "hook_ml": "2-5 word Malayalam on-screen hook",
"description_ml": "2-3 Malayalam sentences", "lines": ["...", "..."]}}"""

    def _v(d):
        ls = d.get("lines")
        if not isinstance(ls, list) or len(ls) != len(scenes):
            return f"need exactly {len(scenes)} lines, got {len(ls) if isinstance(ls, list) else 0}"
        err = script_quality_error([str(x) for x in ls])
        if err:
            return "Malayalam quality problems: " + err
        if ml_quality_error(str(d.get("title_ml") or ""), 0.6):
            return "title_ml must be Malayalam"
        return None
    d = llm.complete_json(prompt, SYSTEM_ML, _v, temperature=0.5, attempts=4, rotate_after=2)
    lines = polish([nfc(x) for x in d["lines"]])
    out = dict(script)
    out["scenes"] = []
    for sc, ml in zip(scenes, lines):
        out["scenes"].append({**sc, "text_en": sc["text"], "text": ml,
                              "keywords": [k for k in (sc.get("keywords") or []) if k and k in ml]})
    out["title_en"], out["hook_text_en"] = script.get("title"), script.get("hook_text")
    out["description_en"] = script.get("description", "")
    out["title"] = nfc(d.get("title_ml") or script["title"])[:95]
    out["hook_text_ml"] = nfc(d.get("hook_ml") or "")
    out["description"] = nfc(d.get("description_ml") or "")
    out["language"] = "ml"
    out["word_count"] = sum(words(s["text"]) for s in out["scenes"])
    return out


def polish(lines: list[str]) -> list[str]:
    """One native-speaker polish pass (fluency/grammar only). Falls back to the input on any failure."""
    from . import llm
    listing = "\n".join(f"{i + 1}. {x}" for i, x in enumerate(lines))
    prompt = f"""You are proof-reading a Malayalam voice-over before recording. Fix grammar, unnatural word order,
wrong sandhi/spelling and anything that sounds translated; keep the meaning, numbers and line count ({len(lines)}).
Do not add new facts. Return JSON: {{"lines": ["..."]}}
{listing}"""

    def _v(d):
        ls = d.get("lines")
        if not isinstance(ls, list) or len(ls) != len(lines):
            return f"need exactly {len(lines)} lines"
        return script_quality_error([str(x) for x in ls])
    try:
        d = llm.complete_json(prompt, SYSTEM_ML, _v, temperature=0.2, attempts=2)
        return [nfc(x) for x in d["lines"]]
    except Exception as e:
        log.warning("Malayalam polish pass skipped: %s", str(e)[:160])
        return lines


def translate_lines(lines: list[str], target: str = "en") -> list[str]:
    """Malayalam -> English (captions / visuals / SEO). One line per input line."""
    from . import llm
    listing = "\n".join(f"{i + 1}. {x}" for i, x in enumerate(lines))
    prompt = f"""Translate each Malayalam line into natural, concise English subtitles (same count: {len(lines)}).
Return JSON: {{"lines": ["..."]}}
{listing}"""

    def _v(d):
        ls = d.get("lines")
        if not isinstance(ls, list) or len(ls) != len(lines):
            return f"need exactly {len(lines)} lines"
        if any(_ML.search(str(x)) for x in ls):
            return "the translation must be in English only"
        return None
    d = llm.complete_json(prompt, "You are a professional Malayalam-English subtitle translator. Strict JSON only.",
                          _v, temperature=0.2, attempts=3)
    return [re.sub(r"\s+", " ", str(x)).strip() for x in d["lines"]]


# ------------------------------------------------------------------ English captions timed to Malayalam speech
def timed_translation(scene: dict) -> list[dict]:
    """Spread the scene's English line (scene['caption_text']) over its Malayalam word timings: English token k is
    placed at the same relative position of the spoken timeline (pauses between Malayalam words are respected)."""
    en = str(scene.get("caption_text") or "").split()
    ws = scene.get("words") or []
    if not en or not ws:
        return []
    # cumulative "speech position" -> time map from the Malayalam words (characters as weight)
    marks, total = [], 0.0
    for w in ws:
        n = max(1, len(w.get("word") or ""))
        marks.append((total, total + n, float(w["start"]), float(w["end"])))
        total += n
    def at(pos: float) -> float:
        for a, b, t0, t1 in marks:
            if pos <= b:
                return t0 + (t1 - t0) * max(0.0, min(1.0, (pos - a) / max(1e-6, b - a)))
        return marks[-1][3]
    weights = [max(1, len(t)) + 1 for t in en]
    tot_en = float(sum(weights))
    out, acc = [], 0.0
    for tok, wt in zip(en, weights):
        p0, p1 = acc / tot_en * total, (acc + wt) / tot_en * total
        out.append({"word": tok, "display": tok, "start": at(p0), "end": at(p1)})
        acc += wt
    return out


# ------------------------------------------------------------------ fix-8 (t183u): Malayalam CTA, watermark, on-screen text
ML_CTA = "ഇതുപോലുള്ള കൂടുതൽ വീഡിയോകൾക്കായി ഫോളോ ചെയ്യൂ, നിങ്ങളുടെ അഭിപ്രായങ്ങൾ കമന്റിൽ അറിയിക്കൂ."
ML_CTA_LINES = ("ഇതുപോലുള്ള കൂടുതൽ വീഡിയോകൾക്കായി ഫോളോ ചെയ്യൂ", "നിങ്ങളുടെ അഭിപ്രായങ്ങൾ കമന്റിൽ അറിയിക്കൂ")
ML_WATERMARK = "NidhiVerse Simplified Malayalam"
ML_FOOTER = [ML_CTA, "YouTube: https://www.youtube.com/@NidhiVerseSimplified",
             "Facebook: https://www.facebook.com/NidhiVerseSimplified/"]
ML_BADGES = {"QUIZ": "ക്വിസ്", "MYTH OR FACT?": "മിഥ്യയോ സത്യമോ?", "TOP 5": "ടോപ് 5"}
# English platform calls to action that must never appear in a Malayalam video (narration or text)
_EN_PLATFORM_CTA = re.compile(r"\b(subscribe|follow (us|me)?\s*on (youtube|facebook)|hit the bell|like and share)\b", re.I)
_ML_PLATFORM_CTA = re.compile("(സബ്സ്ക്രൈബ്|സബ്‌സ്‌ക്രൈബ്|ബെൽ ഐക്കൺ|യൂട്യൂബിൽ ഫോളോ|ഫേസ്ബുക്കിൽ ഫോളോ)")


def ml_badge(b: str | None) -> str | None:
    if not b:
        return b
    m = re.match(r"PART (\d+)", b)
    return f"ഭാഗം {m.group(1)}" if m else ML_BADGES.get(b, b)


def ensure_ml_cta(scenes: list[dict]) -> list[dict]:
    """Malayalam videos end with ONE Malayalam call to action (narrated + shown); platform 'subscribe/follow on
    YouTube/Facebook' lines are dropped from the narration (or the sentence is cut out of a scene)."""
    out = []
    for sc in scenes:
        txt = sc.get("text", "")
        if _EN_PLATFORM_CTA.search(txt) or _ML_PLATFORM_CTA.search(txt):
            kept = [x for x in re.split(r"(?<=[.!?।])\s+", txt) if not (_EN_PLATFORM_CTA.search(x) or _ML_PLATFORM_CTA.search(x))]
            if not kept:
                continue
            sc = {**sc, "text": " ".join(kept)}
        out.append(sc)
    last = out[-1]["text"] if out else ""
    if "ഫോളോ ചെയ്യൂ" not in last:
        base = {k: v for k, v in (out[-1] if out else {}).items() if k in ("section",)}
        out.append({**base, "text": ML_CTA, "text_en": "Follow for more videos like this, and share your thoughts in the comments.",
                    "keywords": [], "image_prompt": "a friendly wave goodbye, warm light", "mood": "calm", "ml_cta": True})
    else:
        out[-1]["ml_cta"] = True
    return out


_SPEC_TEXT_KEYS = {"label", "text", "subtitle", "title", "caption", "headline", "question", "answer", "statement",
                   "claim", "note", "name", "left", "right", "unit", "desc", "description", "event", "fact", "verdict_text",
                   "options", "items", "events", "labels", "choices", "bubble", "say", "line", "body", "explain", "steps",
                   "tag", "places", "suffix", "ratio_text", "truth"}


def _walk_strings(obj, path=(), out=None):
    out = [] if out is None else out
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, str):
                if k in _SPEC_TEXT_KEYS and re.search(r"[A-Za-z]{2,}", v) and not v.startswith(("img:", "draw:")):
                    out.append((obj, k))
            elif isinstance(v, (dict, list)):
                _walk_strings(v, path + (k,), out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            if isinstance(v, str) and path and path[-1] in _SPEC_TEXT_KEYS and re.search(r"[A-Za-z]{2,}", v):
                out.append((obj, i))
            elif isinstance(v, (dict, list)):
                _walk_strings(v, path, out)
    return out


def localize_specs(specs: list[dict], scenes: list[dict] | None = None) -> int:
    """Every on-screen word of a Malayalam video in Malayalam: storyboard labels/cards/titles (+ long-video section
    headings) are translated in ONE LLM call and checked; anything that cannot be translated is blanked rather than
    shown in English. Returns the number of strings translated."""
    from . import llm
    refs = _walk_strings(specs)
    secs = sorted({sc["section"] for sc in (scenes or []) if sc.get("section") and re.search(r"[A-Za-z]{2,}", sc["section"])})
    uniq = list(dict.fromkeys([str(o[k]) for o, k in refs] + secs))
    if not uniq:
        return 0
    listing = "\n".join(f"{i + 1}. {s}" for i, s in enumerate(uniq))
    prompt = f"""Translate these short on-screen video labels into natural, short Malayalam (Malayalam script; keep
numbers and units as digits; names transliterated into Malayalam). Same count ({len(uniq)}), same order, each as short
as the original. Return JSON: {{"lines": ["..."]}}
{listing}"""

    def _v(d):
        ls = d.get("lines")
        if not isinstance(ls, list) or len(ls) != len(uniq):
            return f"need exactly {len(uniq)} lines"
        bad = [i + 1 for i, x in enumerate(ls) if re.search(r"[A-Za-z]{3,}", str(x)) and not _ML.search(str(x))]
        return f"lines {bad[:8]} are not Malayalam" if bad else None
    try:
        d = llm.complete_json(prompt, SYSTEM_ML, _v, temperature=0.2, attempts=3)
        tr = {a: nfc(str(b)).strip() for a, b in zip(uniq, d["lines"])}
    except Exception as e:
        log.warning("on-screen Malayalam labels failed (%s) - English labels are hidden", str(e)[:160])
        tr = {a: "" for a in uniq}
    for o, k in refs:
        o[k] = tr.get(str(o[k]), "")
    for sc in scenes or []:
        if sc.get("section") in tr and tr[sc["section"]]:
            sc["section"] = tr[sc["section"]]
    return len(uniq)
