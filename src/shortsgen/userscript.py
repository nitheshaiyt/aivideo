"""Fix-8: a script typed into the dashboard is AUTHORITATIVE.

The narration is exactly the user's words (light cleanup only: whitespace, markdown, stage directions such as
"[music]" or "Scene 3:" / "Narrator:" labels). It is split into scenes at sentence boundaries; the title, hook, visuals
(image prompts + highlight words), description and tags are derived from it by the LLM - which is never allowed to
change the narration. Without any LLM the video is still made (simple derived title/visuals).
Works for English and Malayalam (or any text: a story is fine)."""
from __future__ import annotations

import logging
import re

from . import language as L

log = logging.getLogger("shortsgen.userscript")
MAX_CHARS = 20000

_STAGE = re.compile(r"^\s*(\[[^\]]{0,60}\]|\([^)]{0,60}\)|(scene|shot|part|narrator|voice ?over|vo|speaker)\s*\d*\s*[:\-–]\s*)",
                    re.I)
_HEADING = re.compile(r"^\s*(#{1,6}\s+.+|.{2,70}:\s*)$")


def clean(text: str) -> tuple[str, list[tuple[str | None, str]]]:
    """-> (clean narration, [(section heading or None, paragraph text)]). Markdown and stage directions removed."""
    t = L.nfc(str(text or ""))[:MAX_CHARS].replace("\r\n", "\n").replace("\r", "\n")
    t = re.sub(r"[*_`~]{1,3}", "", t)
    paras: list[tuple[str | None, str]] = []
    heading, buf = None, []
    for raw in t.split("\n"):
        ln = raw.strip()
        if not ln:
            if buf:
                paras.append((heading, " ".join(buf)))
                buf, heading = [], None
            continue
        if _HEADING.match(ln) and not re.search(r"[.!?।]\s*$", ln) and len(ln.split()) <= 9:
            if buf:
                paras.append((heading, " ".join(buf)))
                buf = []
            heading = re.sub(r"^#+\s*|:\s*$", "", ln).strip() or None
            continue
        while _STAGE.match(ln):
            ln = _STAGE.sub("", ln, count=1).strip()
        ln = re.sub(r"\[[^\]]{0,60}\]", "", ln).strip()          # inline [pause] etc.
        if ln:
            buf.append(ln)
    if buf:
        paras.append((heading, " ".join(buf)))
    paras = [(h, re.sub(r"\s+", " ", p).strip()) for h, p in paras if p.strip()]
    return " ".join(p for _, p in paras), paras


_SENT = re.compile(r"(?<=[.!?।])[\"'\u201d\u2019)]*\s+")


def sentences(text: str) -> list[str]:
    out = []
    for s in _SENT.split(text):
        s = s.strip()
        if s:
            out.append(s)
    return out


def split_scenes(paras: list[tuple[str | None, str]], mode: str = "short", lang: str = "en") -> list[dict]:
    """Group sentences into scenes of about one image each (Shorts ~8-22 words, long ~14-34). Very long sentences are
    cut at commas. Paragraph headings become long-video sections (chapters)."""
    lo, hi = (8, 22) if mode == "short" else (14, 34)
    if L.is_ml(lang):                                  # Malayalam words are long (agglutinative): fewer per scene
        lo, hi = (5, 12) if mode == "short" else (8, 20)
    scenes: list[dict] = []
    for pi, (heading, para) in enumerate(paras):
        parts: list[str] = []
        for s in sentences(para):
            if L.words(s) > hi * 1.4:                      # cut a run-on sentence at commas / semicolons
                chunk = ""
                for piece in re.split(r"(?<=[,;:])\s+", s):
                    if chunk and L.words(chunk + " " + piece) > hi:
                        parts.append(chunk)
                        chunk = piece
                    else:
                        chunk = f"{chunk} {piece}".strip()
                if chunk:
                    parts.append(chunk)
            else:
                parts.append(s)
        cur = ""
        first = True
        for s in parts:
            if cur and (L.words(cur) >= lo or L.words(cur + " " + s) > hi):
                scenes.append({"text": cur, "section": heading, "section_start": first})
                first, cur = False, s
            else:
                cur = f"{cur} {s}".strip()
        if cur:
            if scenes and L.words(cur) < 4 and not first:
                scenes[-1]["text"] += " " + cur            # a dangling 1-3 word bit joins the previous scene
            else:
                scenes.append({"text": cur, "section": heading, "section_start": first})
    return scenes


def _fallback_title(text: str, lang: str) -> str:
    first = sentences(text)[0] if text else "My story"
    words = first.split()
    return " ".join(words[:9]).rstrip(",;:") if len(words) > 9 else first


def build(user_text: str, mode: str = "short", lang: str = "en", captions: str | None = None,
          topic_hint: str | None = None) -> dict:
    """User script -> pipeline script dict (same shape as writer._finalize)."""
    from . import llm
    from .writer import _finalize
    lang = L.norm_lang(lang)
    narration, paras = clean(user_text)
    if L.words(narration) < 3:
        raise ValueError("The script is too short - write at least one full sentence.")
    if lang == "ml" and not L._ML.search(narration):
        log.warning("Malayalam mode, but the script has no Malayalam letters - it is narrated as given")
    if lang == "en" and L.ml_ratio(narration) > 0.5:
        log.info("Script is in Malayalam - switching the video language to Malayalam")
        lang = "ml"
    scenes = split_scenes(paras, mode, lang)
    topic_hint = topic_hint or next((h for h, _ in paras if h), None)
    if mode == "long" and not any(s.get("section") for s in scenes):
        # no headings: ~6 even chapters (so YouTube chapters + section cards still work)
        n = max(1, round(len(scenes) / max(1, min(6, len(scenes) // 4 or 1))))
        for i, s in enumerate(scenes):
            s["section"], s["section_start"] = f"Part {i // n + 1}", i % n == 0
    for s in scenes:
        s["section"] = s.get("section") or None
    listing = "\n".join(f"{i + 1}. {s['text']}" for i, s in enumerate(scenes))
    want_en = lang == "ml"
    prompt = f"""A creator wrote this narration for a YouTube {'Short' if mode == 'short' else 'video'}. It is FINAL - you must
not rewrite, shorten or translate the narration itself. Derive the packaging and visuals from it.
{f'Topic hint: {topic_hint}' if topic_hint else ''}
Language of the narration: {L.LANGS[lang]}
Narration ({len(scenes)} scenes):
{listing}

Return JSON:
{{"topic": "the subject in 2-6 English words",
  "title": "{'Malayalam title (max 70 chars), may add a short English part after |' if lang == 'ml' else 'curiosity title, max 70 chars, honest to the script'}",
  "title_en": "English title, max 70 chars",
  "hook_text": "{'2-5 word Malayalam on-screen hook' if lang == 'ml' else '3-6 word on-screen hook'}",
  "hook_en": "3-6 word English hook (thumbnail)",
  "description": "{'2-3 Malayalam sentences, then one English sentence' if lang == 'ml' else '2-3 sentence description'}",
  "hashtags": ["#Shorts", "#facts", "... English hashtags only"],
  "tags": ["8-15 English search keywords"],
  "scenes": [{{"image_prompt": "concrete English visual for that scene (one clear subject, no text)",
              "keywords": ["1-3 words copied EXACTLY from that scene's narration"], "mood": "curious"{', "en": "English subtitle translation of that scene"' if want_en else ''}}}]}}
The scenes list must have exactly {len(scenes)} items, in order."""

    def _v(d):
        sc = d.get("scenes")
        if not isinstance(sc, list) or len(sc) != len(scenes):
            return f"'scenes' must have exactly {len(scenes)} items"
        if not d.get("title"):
            return "missing title"
        if want_en and any(not str((x or {}).get("en") or "").strip() for x in sc):
            return "every scene needs its English translation in 'en'"
        return None
    try:
        d = llm.complete_json(prompt, "You are a YouTube producer. Strict JSON only.", _v, temperature=0.4, attempts=3,
                              rotate_after=1)
    except Exception as e:                    # never lose a user's script to an LLM outage
        log.warning("script packaging by LLM failed (%s) - using simple derived title/visuals", str(e)[:160])
        d = {"title": _fallback_title(narration, lang), "scenes": [{} for _ in scenes]}
        if want_en:
            try:
                ens = L.translate_lines([s["text"] for s in scenes])
                d["scenes"] = [{"en": e} for e in ens]
            except Exception:
                pass
    out_scenes = []
    for s, x in zip(scenes, d["scenes"]):
        x = x or {}
        kws = [str(k) for k in (x.get("keywords") or []) if str(k) and str(k) in s["text"]][:3]
        sc = {"text": s["text"], "image_prompt": str(x.get("image_prompt") or x.get("en") or s["text"])[:300],
              "keywords": kws, "mood": x.get("mood") or "curious", "user_script": True}
        if s.get("section"):
            sc["section"], sc["section_start"] = s["section"], bool(s.get("section_start"))
        if x.get("en"):
            sc["text_en"] = re.sub(r"\s+", " ", str(x["en"])).strip()
        out_scenes.append(sc)
    topic = str(d.get("topic") or topic_hint or d.get("title_en") or d["title"])[:100]
    data = {"title": d.get("title"), "hook_text": d.get("hook_text"), "description": d.get("description") or "",
            "hashtags": d.get("hashtags") or [], "tags": d.get("tags") or [], "scenes": out_scenes}
    t = {"topic": topic, "category": "user script", "user_topic": True, "kind": "general", "story": "user_script"}
    script = _finalize(data, t, mode, "standard")
    if mode == "long":                         # _finalize keeps long scenes as-is: make sure they are clean dicts
        script["scenes"] = out_scenes
    script.update(user_script=True, language=lang, title_en=str(d.get("title_en") or "")[:95] or None,
                  hook_text_en=str(d.get("hook_en") or "")[:60] or None,
                  word_count=sum(L.words(s["text"]) for s in script["scenes"]))
    if captions:
        script["captions"] = captions
    log.info("User script: %d scenes, %d words, language %s, title %r", len(script["scenes"]), script["word_count"],
             lang, script["title"])
    return script


def load(ref: str | None) -> str | None:
    """--script-file / options.script: a repo path under data/scripts/ (written by the dashboard) or any file."""
    from pathlib import Path
    from .config import ROOT
    if not ref:
        return None
    p = Path(ref)
    if not p.is_absolute():
        p = ROOT / ref
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as e:
        raise FileNotFoundError(f"script file not found: {ref}") from e
    prune()
    return text


def prune(days: int = 30) -> int:
    """Dashboard scripts (data/scripts/YYYYMMDD-HHMMSS-xxxx.txt) older than `days` are removed (git checkouts reset
    mtimes, so the date comes from the file name). The video keeps its own script.json."""
    from datetime import datetime, timedelta
    from .config import DATA_DIR
    d = DATA_DIR / "scripts"
    n = 0
    cutoff = datetime.now() - timedelta(days=days)
    for f in (d.glob("*.txt") if d.exists() else []):
        m = re.match(r"(\d{8})-", f.name)
        if m and datetime.strptime(m.group(1), "%Y%m%d") < cutoff:
            f.unlink(missing_ok=True)
            n += 1
    return n
