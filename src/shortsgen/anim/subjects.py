"""Make sure every pictured subject is depicted truthfully.

After the storyboard is planned, one LLM call reviews every emoji in it: what real subject is meant, is it a
generic symbol or a specific thing (species, landmark, person, artifact), and does the emoji truly depict it
(🐻‍❄️ is NOT a tardigrade, 🏛️ is NOT the Colosseum, 🦐 is NOT a mantis shrimp). Specific subjects whose emoji is
wrong get a real picture from assets.resolve(); if none is found the object is dropped (story shots) or shown as a
neutral sparkle badge (data shots) rather than as a misleading emoji.

Real pictures are preferred (settings.assets.prefer_real_pictures, default on): every specific subject gets a real
picture even when its emoji is acceptable (🌍 -> a NASA photo of Earth), and concrete generic things that a photo
shows well ("picturable": an ocean, a volcano, a desert, lightning) get a framed photo card. Only symbols and ideas
(sparkles, arrows, money, a light bulb as "idea") stay emojis, and an acceptable emoji stays when no picture is found.
"""
from __future__ import annotations

import logging
import re

from .. import llm
from . import assets
from .drawn import badge_for, drawn_for
from .icons import DRAW_PREFIX, IMG_PREFIX

log = logging.getLogger("shortsgen.subjects")
NEUTRAL = "\u2728"
CTX_KEYS = ("subject", "label", "headline", "text", "title", "year")


def _walk(obj, scene: int, parent_ctx: str, out: list):
    if isinstance(obj, dict):
        ctx = " / ".join(str(obj[k]) for k in CTX_KEYS if obj.get(k)) or parent_ctx
        if isinstance(obj.get("emoji"), str) and obj["emoji"] and not obj["emoji"].startswith((IMG_PREFIX, DRAW_PREFIX)):
            out.append({"ref": obj, "scene": scene, "ctx": ctx[:90]})
        for k, v in obj.items():
            if isinstance(v, (dict, list)):
                _walk(v, scene, ctx, out)
    elif isinstance(obj, list):
        for x in obj:
            _walk(x, scene, parent_ctx, out)


# never photographed, whatever the reviewer says (abstract ideas / people / creative works)
ABSTRACT = re.compile(r"\b(standard|standards|moral|morals|record|records|history|secret|secrets|power|scandal|"
                      r"wealth|idea|ideas|concept|society|culture|tradition|rumou?r|truth|lie|love|fear|danger|"
                      r"success|failure|people|person|man|woman|men|women|crowd|family|elite|celebrity|actor|"
                      r"actress|show|series|season|episode|film|movie|poster|logo|brand|book|novel|game)\b", re.I)


def review(entries: list, topic: str, narration: list[str]) -> dict:
    lines = []
    for i, e in enumerate(entries):
        hint = ""
        if "specific" in e["ref"]:
            hint = f" | planner says specific={e['ref']['specific']}"
        lines.append(f"{i}. emoji {e['ref']['emoji']} | shows: {e['ctx']} | narration: {narration[e['scene']][:110]}{hint}")
    prompt = f"""Video topic: {topic}
Below are the emoji pictures planned for an explainer video. For EACH one decide:
- "subject": the real thing the picture is meant to show, as a short common English name (singular, e.g. "tardigrade",
  "mantis shrimp", "Colosseum", "clock", "fire"). Use the video's main subject when the line is about it.
- "specific": true if it is a particular species/animal, plant, landmark, building, person, artifact, vehicle or
  machine that viewers expect to see ACCURATELY - then "subject" must be its exact proper/common name (e.g.
  "Foton-M3", "mantis shrimp"), never a vague description. Vague or generic things ("a European spacecraft",
  "a satellite", "a scientist", "a study", "space") are NOT specific. false for generic symbols/ideas (fire, clock, money, sparkles,
  thermometer, water drop, heart, rocket as a generic idea, light bulb, globe).
- "emoji_ok": true ONLY if the emoji literally depicts that exact subject (🦈 for a shark = true; 🐻‍❄️ for a
  tardigrade/"water bear" = false; 🏛️ for the Colosseum = false; 🦐 for a mantis shrimp = false; 🐙 for an octopus = true).
- "look": 4-10 words describing what the subject looks like (only when specific or picturable).
- "picturable": true if a real PHOTO would show it better than an emoji: a concrete physical thing, place, landscape,
  material or natural phenomenon (Earth, the ocean, a volcano, a desert, lightning, ice, a rainforest, a coral
  reef). false for symbols, ideas, emotions, numbers, UI marks or tiny props (sparkles, arrows, check marks, money,
  a light bulb meaning "idea", a clock meaning "time", hearts, fire as an effect).
- "concrete": true ONLY for a concrete, depictable noun: an animal, plant, place, landscape, landmark/building (without
  people), object, machine, vehicle, food, material, celestial body or natural phenomenon. false for abstract ideas
  (morals, standards, records, history, secrets, power, scandal, wealth, love, danger, time), people or groups,
  organisations, brands, logos, and creative works (TV shows, films, books, games - their posters/stills are
  copyrighted and must never be used).
- "literal": true if the narration really talks about this physical thing; false if the emoji is a metaphor/symbol for
  an idea (a piano for "harmony", a scroll for "records", a crown for "power").
- "era": "modern" if the line is about the present day (a streaming show, smartphones, today's cities), "historical"
  if about the past, else "timeless". A modern topic must get a modern-looking picture (a flat-screen TV, not a CRT).

{chr(10).join(lines)}

Return JSON: {{"items": [{{"i": 0, "subject": "...", "specific": true, "emoji_ok": false, "picturable": true, "concrete": true,
"literal": true, "era": "timeless", "look": "..."}}, ...]}}"""

    def _v(d):
        return None if isinstance(d.get("items"), list) and d["items"] else "missing 'items'"
    d = llm.complete_json(prompt, "You are a strict science-video fact checker for visuals. Reply with strict JSON only.",
                          _v, temperature=0.1, attempts=3)
    out = {}
    for it in d["items"]:
        try:
            out[int(it["i"])] = it
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _want(v: dict, prefer_real: bool) -> str | None:
    """'cutout' | 'scenic' | None for one reviewed emoji. Photos only for concrete, literally meant, depictable
    things; abstract ideas, people, brands and creative works stay emoji/icons."""
    if not v.get("subject"):
        return None
    if v.get("concrete") is False or v.get("literal") is False:
        return None
    if ABSTRACT.search(str(v.get("subject"))):
        return None
    if v.get("specific") and (prefer_real or not v.get("emoji_ok")):
        return "cutout"
    if prefer_real and v.get("picturable"):
        return "scenic"
    return None


def resolve_subjects(specs: list[dict], topic: str, narration: list[str], theme, max_subjects: int | None = None,
                     prefer_real: bool | None = None) -> dict:
    """Rewrite emoji fields in-place. Returns a report with resolved assets and credit lines."""
    import os
    from ..config import load_settings
    cfg = (load_settings().get("assets") or {})
    if prefer_real is None:
        prefer_real = os.getenv("ASSET_PREFER_REAL", str(cfg.get("prefer_real_pictures", True))).lower() not in ("0", "false", "no")
    max_subjects = max_subjects or int(cfg.get("max_subjects", 6))
    entries = []
    for i, sp in enumerate(specs):
        _walk(sp, i, "", entries)
    report = {"assets": {}, "credits": [], "replaced": 0, "dropped": 0, "kept": 0}
    if not entries:
        return report
    try:
        verdicts = review(entries, topic, narration)
    except llm.LLMError as e:
        log.warning("subject review failed (%s); keeping emojis", e)
        return report
    style = theme.d.get("assets", {}).get("style_key", "cartoon")
    hint = theme.d.get("assets", {}).get("prompt_style", "cute flat vector cartoon")
    wanted: dict[str, dict] = {}
    for i, e in enumerate(entries):
        v = verdicts.get(i) or {}
        e["v"] = v
        kind = _want(v, prefer_real)
        if kind:
            slug = assets.slugify(v["subject"])
            w = wanted.setdefault(slug, {"subject": v["subject"], "look": v.get("look", ""), "n": 0, "aliases": set(),
                                         "scenic": kind == "scenic", "must": False, "era": v.get("era") or "timeless",
                                         "line": narration[e["scene"]][:160] if e["scene"] < len(narration) else ""})
            w["n"] += 1
            w["must"] |= bool(v.get("specific") and not v.get("emoji_ok"))     # wrong emoji: needs a picture most
            if e["ref"].get("subject") and assets.slugify(e["ref"]["subject"]) != slug:
                w["aliases"].add(e["ref"]["subject"])
    used_files: set = set()        # one photo = one subject per video (never the same picture for two things)
    used_pages: set = set()
    # most used subjects first, bounded so a video never spends minutes on pictures
    for slug, w in sorted(wanted.items(), key=lambda kv: (not kv[1]["must"], kv[1]["scenic"], -kv[1]["n"]))[:max_subjects]:
        try:
            meta = assets.resolve(w["subject"], w["look"], style=style, style_hint=hint, aliases=sorted(w["aliases"]),
                                  scenic=w["scenic"], context=f"{topic} | {w['line']}", era=w["era"],
                                  exclude=used_files)
        except Exception as e:      # a picture problem must never stop the video
            log.warning("picture lookup failed for '%s': %s", w["subject"], e)
            meta = None
        if meta and (meta.get("file") in used_files or (meta.get("page") and meta.get("page") in used_pages)):
            log.info("picture for '%s' is already used for another subject in this video - keeping the emoji", w["subject"])
            meta = None
        if meta:
            used_files.add(meta.get("file"))
            if meta.get("page"):
                used_pages.add(meta["page"])
            report["assets"][slug] = {k: meta.get(k) for k in ("file", "source", "title", "license", "author", "page", "cutout", "quality")}
            cl = assets.credit_line(meta)
            if cl and cl not in report["credits"]:
                report["credits"].append(cl)
    for e in entries:
        v, ref = e["v"], e["ref"]
        a = report["assets"].get(assets.slugify(v["subject"])) if _want(v, prefer_real) else None
        if a:
            ref["emoji"] = IMG_PREFIX + a["file"]
            ref["subject"] = v["subject"]
            report["replaced"] += 1
        elif not (v.get("specific") and not v.get("emoji_ok") and v.get("subject")):
            report["kept"] += 1          # symbol, or an acceptable emoji with no picture found
        else:
            # fix-6: a named thing with no truthful emoji and no free picture: our own drawing of it (Tetris pieces,
            # a server rack ...) or a clean name badge - never a look-alike emoji (the brick shown for Tetris)
            prop = drawn_for(_ctx_text(v, ref)) or (badge_for(v["subject"]) if _is_name(v["subject"]) else None)
            if prop:
                ref["emoji"] = prop
                ref["subject"] = v["subject"]
                report["drawn"] = report.get("drawn", 0) + 1
            else:
                ref["emoji"] = NEUTRAL
                ref["_drop"] = True
                report["dropped"] += 1
    # story objects without a truthful picture are removed instead of shown as a sparkle
    for sp in specs:
        if sp.get("type") == "story":
            sp["objects"] = [o for o in sp.get("objects", []) if not o.get("_drop")]
        for o in _iter_dicts(sp):
            o.pop("_drop", None)
    log.info("subjects: %d emojis kept, %d replaced by pictures, %d dropped; assets: %s",
             report["kept"], report["replaced"], report["dropped"], list(report["assets"]))
    return report


def _ctx_text(v: dict, ref: dict) -> str:
    return " ".join(str(x) for x in (v.get("subject"), ref.get("subject"), ref.get("label")) if x)


def _is_name(subject: str) -> bool:
    """A proper name (brand, game, person, landmark) - worth a name badge; generic nouns are simply dropped."""
    words = [w for w in re.findall(r"[A-Za-z][\w'&.-]*", str(subject or ""))]
    return bool(words) and len(words) <= 3 and any(w[0].isupper() for w in words)


def _iter_dicts(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from _iter_dicts(v)
    elif isinstance(obj, list):
        for x in obj:
            yield from _iter_dicts(x)
