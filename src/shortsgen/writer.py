"""Topic selection and script writing (short + long-form) via free LLMs."""
from __future__ import annotations

import datetime as dt
import os
import logging
import random
import re

from . import formats as F
from . import llm
from .config import now_ist
from .history import find_duplicate, keywords

log = logging.getLogger("shortsgen.writer")

SYSTEM = ("You are an expert scriptwriter for 'NidhiVerse Simplified', a faceless English YouTube channel of "
          "mind-blowing facts. You write accurate, surprising, punchy, conversational narration that "
          "keeps viewers watching to the end. You always reply with strict, valid JSON only.")


def words(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9']+|[\u0D00-\u0D7F\u200C\u200D]+", text or ""))   # fix-8: Malayalam words count


# --------------------------------------------------------------------------- topics
RUBRIC = ("curiosity", "wow", "hook", "visual", "educational", "story", "originality", "relevance")
# item 16 weights (sum = 1.0) -> final topic score out of 10
WEIGHTS = {"curiosity": 0.20, "wow": 0.15, "hook": 0.20, "visual": 0.15, "educational": 0.10, "story": 0.10,
           "originality": 0.05, "relevance": 0.05}
MOODS = ("calm", "curious", "excited", "dramatic", "mysterious", "serious", "playful", "suspense", "awe")


def next_category(niche: dict, history: dict) -> str | None:
    cats = niche.get("categories") or []
    if not cats:
        return None
    if niche.get("category_mode") == "random":
        return random.choice(cats)
    idx = int(history.get("category_index", 0)) % len(cats)
    return cats[idx]


def category_plan(niche: dict, history: dict, window: int = 10) -> tuple[list[str], str | None, dict]:
    """Categories ordered by how rarely they were used in the last `window` videos; never the last one again."""
    cats = niche.get("categories") or []
    vids = history.get("videos", [])
    last = vids[-1].get("category") if vids else None
    used: dict = {c: 0 for c in cats}
    for v in vids[-window:]:
        if v.get("category") in used:
            used[v["category"]] += 1
    order = sorted(cats, key=lambda c: (used[c], random.random()))
    allowed = [c for c in order if c != last] or order
    return allowed, last, used


def _parse_date(s):
    try:
        return dt.datetime.fromisoformat(str(s))
    except (TypeError, ValueError):
        return None


def subject_cooldown(subject: str, topic: str, history: dict, weeks: int) -> str | None:
    """Same core subject (e.g. 'tardigrade') covered within `weeks`? Returns the past title if so."""
    keys = keywords(subject or "") or set()
    if not keys:
        return None
    cutoff = now_ist() - dt.timedelta(weeks=weeks)
    for v in reversed(history.get("videos", [])):
        d = _parse_date(v.get("date"))
        if d is not None and d.tzinfo is None:
            d = d.replace(tzinfo=cutoff.tzinfo)
        if d is not None and d < cutoff:
            continue
        past = keywords(" ".join(str(v.get(k) or "") for k in ("subject", "topic", "title")))
        if keys <= past or (len(keys) == 1 and keys & past):
            return v.get("title") or v.get("topic")
    return None


def trend_quota_left(history: dict, settings: dict, mode: str) -> int:
    cfg = settings.get("trends", {})
    if not cfg.get("enabled", True):
        return 0
    now = now_ist()
    n = 0
    for v in history.get("videos", []):
        d = _parse_date(v.get("date"))
        if not v.get("trend") or d is None or v.get("mode", "short") != mode:
            continue
        if (mode == "short" and d.date() == now.date()) or (mode != "short" and (now.date() - d.date()).days < 7):
            n += 1
    cap = cfg.get("max_per_day_short", 2) if mode == "short" else cfg.get("max_per_week_long", 1)
    return max(0, cap - n)


def _generate(niche, allowed, avoid, n, length_hint, recent_stories: list[str] | None = None) -> list[dict]:
    """Item 16: n genuinely different topics across several eligible sub-categories and storytelling angles."""
    avoid_txt = "\n".join(f"- {t}" for t in avoid[-120:]) or "- (none yet)"
    cats = ", ".join(allowed) if allowed else niche["niche"]
    stories = "\n".join(f"  {k}: {v[0]}" for k, v in F.STORY_FORMATS.items())
    recent_s = ", ".join((recent_stories or [])[-6:]) or "none"
    prompt = f"""Channel niche (GLOBAL_NICHE): {niche['niche']}
Niche description: {niche.get('description') or 'n/a'}
Language: {niche.get('language', 'English')}
Channel categories (favour the first ones): {cats}
Extra discovery categories - use ONLY those that genuinely fit the niche: {", ".join(F.DISCOVERY_CATEGORIES)}

Brainstorm {n} fresh, SPECIFIC, scroll-stopping topics for {length_hint}.
Diversity rules:
- {n} genuinely different subjects across at least 5 different sub-categories; never several ideas about one subject.
- Vary the sentence shape: at most 2 ideas may start with "Why", at most 2 with "How", at most 1 with "What if".
- Do not re-word a covered topic. Unusual but factually supportable subjects are welcome.
- Prefer strong visual storytelling (things that can be SHOWN) and a clear, satisfying payoff (a reveal/answer at the end).
- Assign each idea the storytelling angle that suits it best (use many different ones; avoid the recently used: {recent_s}):
{stories}
Good: "The animal that survived space without a suit", "Why octopuses have three hearts and blue blood".
Bad (vague): "Animal facts". Everything must be TRUE or clearly framed as a scientifically grounded what-if.
Already covered (avoid these and close variants):
{avoid_txt}

Return JSON: {{"topics": [{{"topic": "...", "angle": "the surprising angle in one sentence", "payoff": "the satisfying
  answer/reveal at the end in one sentence", "category": "one category", "story": "one storytelling angle key",
  "subject": "core subject in 1-3 words (e.g. 'tardigrade')"}}]}}"""

    def _v(d):
        t = d.get("topics") or d.get("items")
        return None if isinstance(t, list) and len(t) >= min(6, n) else f"need a 'topics' list with at least {min(6, n)} items"
    data = llm.complete_json(prompt, SYSTEM, _v, temperature=1.0)
    out, openers, subjects = [], {}, set()
    for t in data.get("topics") or data.get("items"):
        if isinstance(t, str):
            t = {"topic": t}
        if not (isinstance(t, dict) and str(t.get("topic") or "").strip()):
            continue
        t["topic"] = str(t["topic"]).strip()
        op = " ".join(re.findall(r"[a-z']+", t["topic"].lower())[:2])
        subj = str(t.get("subject") or "").strip().lower()
        if openers.get(op, 0) >= 2 or (subj and subj in subjects):     # repetitive structure / same subject twice
            log.info("Dropped repetitive idea %r", t["topic"])
            continue
        openers[op] = openers.get(op, 0) + 1
        if subj:
            subjects.add(subj)
        if t.get("story") not in F.STORY_FORMATS:
            t["story"] = None
        out.append(t)
    return out


def score_candidates(cands: list[dict], niche: dict) -> None:
    """Item 16 rubric (0-10 each) -> weighted final score out of 10."""
    listing = "\n".join(f"{i}. {c['topic']} - {c.get('angle', '')} | payoff: {c.get('payoff', '?')}" for i, c in enumerate(cands))
    prompt = f"""Rate each video topic for a YouTube Shorts / Facebook Reels channel ({niche['niche']}).
Score 0-10 (be harsh: 9-10 is rare) on:
- curiosity: curiosity gap - do I NEED to know?
- wow: surprise factor
- hook: can the first 3 seconds stop the scroll? Is the premise immediately understandable?
- visual: can it produce visually rich and varied scenes?
- educational: will viewers learn something meaningful and reliable (accurate, verifiable facts)?
- story: does it support a compelling narrative with a clear, satisfying payoff?
- originality: is the angle fresh?
- relevance: does it fit the niche and a broad global audience?

{listing}

Return JSON: {{"scores": [{{"i": 0, "curiosity": 0, "wow": 0, "hook": 0, "visual": 0, "educational": 0, "story": 0,
"originality": 0, "relevance": 0}}]}}"""
    try:
        d = llm.complete_json(prompt, "You are a ruthless viral-content strategist who values accuracy. Reply with strict JSON only.",
                              lambda d: None if isinstance(d.get("scores"), list) else "missing 'scores'", temperature=0.2)
        for sc in d["scores"]:
            try:
                c = cands[int(sc["i"])]
            except (KeyError, ValueError, IndexError, TypeError):
                continue
            parts = {k: max(0.0, min(10.0, float(sc.get(k, 0) or 0))) for k in RUBRIC}
            c["rubric"] = parts
            c["score"] = round(sum(parts[k] * WEIGHTS[k] for k in RUBRIC), 2)
    except (llm.LLMError, ValueError) as e:
        log.warning("topic scoring failed (%s); using neutral scores", e)
    for c in cands:
        c.setdefault("score", 5.0)


FORMAT_TOPIC_HINT = {
    "quiz": "a QUIZ (3 guessable questions with surprising answers about one subject)",
    "myth_fact": "a MYTH VS FACT video (a subject with several popular misconceptions)",
    "top_list": "a TOP-N COUNTDOWN (a ranked list, e.g. '5 Strangest ...', '7 Biggest ...')",
    "what_if": "a WHAT IF scenario answered with real science",
    "versus": "a VERSUS head-to-head comparison of two things with real numbers",
}


def pick_topic(niche: dict, history: dict, settings: dict, mode: str = "short",
               forced_topic: str | None = None, fmt: str = "standard") -> dict:
    tcfg = settings.get("topics", {})
    allowed, last_cat, used = category_plan(niche, history, tcfg.get("category_window", 10))
    category = allowed[0] if allowed else next_category(niche, history)
    if forced_topic:
        dup = find_duplicate(forced_topic, history, settings)
        if dup:
            log.warning("Forced topic looks similar to a past video (%s) - using it anyway", dup)
        from .research import enrich
        t = enrich({"topic": forced_topic, "angle": "", "category": category or niche["niche"], "subject": None})
        return t

    weeks = tcfg.get("history_weeks_same_subject", 8)
    recent = [v.get("topic", "") for v in history.get("videos", [])][-settings.get("similarity", {}).get("avoid_recent", 80):]
    length_hint = ("a 60-90 second YouTube Short" if mode == "short"
                   else "a 5-8 minute YouTube video with 5-7 sections (needs enough depth)")
    if fmt in FORMAT_TOPIC_HINT:
        length_hint += f", written as {FORMAT_TOPIC_HINT[fmt]} - topics must suit that format"
    pool: list[dict] = []
    force_trend = os.getenv("TREND_FORCE") == "1"        # dashboard "viral news topic"
    if force_trend or trend_quota_left(history, settings, mode) > 0:
        from .trends import trend_candidates
        try:
            pool += trend_candidates(niche, settings.get("trends", {}), allowed)
        except Exception as e:                       # trends are a bonus, never a failure
            log.warning("trend sourcing failed: %s", e)
    from .history import load_index
    everything = {"videos": history.get("videos", []) + load_index()}   # cooldown across all niches + modes
    rejected: list[str] = []
    for round_ in range(3):
        if round_ or len(pool) < tcfg.get("candidates", 12):
            try:
                pool += _generate(niche, allowed, recent + rejected, tcfg.get("candidates", 12), length_hint,
                                  [v.get("story") for v in history.get("videos", []) if v.get("story")])
            except llm.LLMError as e:
                if not pool:
                    raise
                log.warning("topic brainstorm failed: %s", e)
        fresh = []
        seen_texts: list[str] = []
        for c in pool:
            if c.get("_checked"):
                if not c.get("_bad"):
                    fresh.append(c)
                continue
            c["_checked"] = True
            why = None
            dup = find_duplicate(c["topic"], history, settings, extra_texts=rejected + seen_texts)
            if dup:
                why = f"similar to {dup['match']!r}"
            elif subject_cooldown(c.get("subject") or "", c["topic"], everything, weeks):
                why = f"same subject '{c.get('subject')}' within {weeks} weeks"
            elif allowed and c.get("category") not in allowed:
                if c.get("category") == last_cat and len(allowed) > 0:
                    why = f"same category as last video ({last_cat})"
                else:
                    c["category"] = category
            if why:
                c["_bad"] = True
                rejected.append(c["topic"])
                log.info("Rejected topic %r: %s", c["topic"], why)
                continue
            seen_texts.append(c["topic"])
            fresh.append(c)
        if fresh:
            break
    if not fresh:
        raise llm.LLMError("Could not find a unique topic after several rounds")
    score_candidates(fresh, niche)
    bonus = settings.get("trends", {}).get("timeliness_bonus", 1.5) + (5.0 if force_trend else 0.0)
    rarest = min(used.values()) if used else 0
    past_stories = [v.get("story") for v in history.get("videos", []) if v.get("story")]
    for c in fresh:
        story_bonus = 0.0 if not c.get("story") else (-0.8 if past_stories[-1:] == [c["story"]] else
                                                      0.3 if c["story"] not in past_stories[-6:] else 0.0)
        c["final"] = (c["score"] + (bonus if c.get("trend") else 0) + story_bonus +
                      (0.4 if used.get(c.get("category"), 0) == rarest else 0))
    fresh.sort(key=lambda c: c["final"], reverse=True)
    for c in fresh[:6]:
        log.info("  candidate %.2f%s [%s] %s", c["final"], " (trend)" if c.get("trend") else "", c.get("category"), c["topic"])
    best = fresh[0]
    log.info("Picked topic (score %.2f, category %s): %s", best["score"], best.get("category"), best["topic"])
    if best.get("trend") or settings.get("research", {}).get("auto_topics", True):
        try:                                     # ground the picked topic in real facts (free Wikipedia/News)
            from .research import enrich
            best = enrich(best)
            if best.get("research") and best["kind"] not in F.NAMED_KINDS:
                best["research"] = {**best["research"], "strict": False}     # auto idea: grounding, not a name lock
        except Exception as e:
            log.warning("research failed: %s", e)
    return {k: best.get(k) for k in ("topic", "angle", "payoff", "category", "subject", "score", "rubric", "trend",
                                     "context", "sources", "story", "research", "subject_name", "kind")} | \
        {"category": best.get("category") or category or niche["niche"]}


def advance_category(history: dict, niche: dict) -> None:
    if niche.get("categories"):
        history["category_index"] = (int(history.get("category_index", 0)) + 1) % len(niche["categories"])


# --------------------------------------------------------------------------- scene validation
HOOK_RULES = """Title & hook craft (punchy but NEVER a lie - everything promised must be delivered in the video):
- Title: max 70 characters, curiosity gap + concrete detail. Proven patterns: a number ("3 Hearts, Blue Blood:
  Meet the Octopus"), a contradiction ("This Animal Survived Space Without a Suit"), a challenge ("You Won't Believe
  What Lives in Your Eyelashes" - only if it truly is surprising and true), "Why ..."/"How ..." questions. No ALL
  CAPS titles, no fake urgency, no "gone wrong"/"shocking" bait, no claims the video doesn't prove.
- hook_text: 3-6 words on screen, a bold claim or question that is literally true ("IT SURVIVED OPEN SPACE").
- Scene 1 (spoken hook) must create the curiosity gap within 3 seconds; answer it by the end."""


def _sheet_rules(topic: dict) -> str:
    n = topic.get("sheet_notes")
    if not n:
        return ""
    return ("CREATIVE BRIEF from the channel owner (follow it for characters, tone and look; facts still come first):\n"
            + str(n)[:3000])


def _grounding(topic: dict) -> str:
    parts = []
    if topic.get("context"):
        parts.append("\nSOURCE FACTS (base every specific claim - names, numbers, dates - ONLY on these sources or on "
                     "well-established knowledge; keep wording neutral, say 'reportedly' / 'according to' for news details, "
                     "never speculate about real people):\n" + topic["context"][:14000 if topic.get("user_sources") else 3000] + "\n")
    if topic.get("user_sources"):
        parts.append("USER-PROVIDED LINKS: the viewer asked for a video about what these links report. Stay faithful to them: "
                     "keep names, numbers, dates and quotes exactly as the sources give them, attribute claims to the "
                     "source naturally in speech only when it helps ('according to the report'), and never invent facts "
                     "the sources do not contain. Do not read out URLs.")
    r = topic.get("research") or {}
    name = topic.get("subject_name") or topic.get("topic")
    if topic.get("user_topic"):
        terms = r.get("terms") or [topic.get("topic")]
        multi = ""
        if len(terms) > 1:
            multi = (f"- The topic names {len(terms)} things: {' / '.join(terms)}. The video must cover ALL of them and the "
                     "connection / comparison between them (what each is, what makes each special, how they relate or "
                     "differ). Do not drop one of them.\n")
        parts.append(f"""USER TOPIC LOCK (the channel owner typed this topic - it is authoritative):
- This video is ONLY about "{topic.get('topic')}". Explain it and make it interesting, staying exactly on it.
- The title MUST contain: {', '.join(chr(34) + x + chr(34) for x in terms)}.
{multi}- Never swap it for a 'more viral', trending or news angle that merely mentions these words (e.g. a celebrity
  event, an accident, a market report). Do not drift into unrelated history or side stories.
- Use the SOURCE FACTS about the topic itself.
- Every list item / section must be about the topic itself (what it is, its features, its history, how the named
  things relate). Do not pad the list with a loosely related angle from another field (space, politics, markets...).""")
    if r.get("strict"):
        parts.append(f"""SUBJECT LOCK: this video is ONLY about "{name}"{f" ({r['description']})" if r.get('description') else ""}.
- The title MUST contain "{r.get('name') or name}".
- EVERY scene must be about {name} itself: what it is, who is involved, what happens/happened, why people care, key
  facts from the sources. No generic filler, no unrelated history, no conspiracy/secret-society tangents.
- Never invent plot points, cast, dates, numbers or quotes. For a show/film/book: describe the premise and what the
  sources say; avoid spoilers beyond them. For a person: facts only, no gossip or speculation.""")
    elif r:
        parts.append(f'STAY ON TOPIC: every scene must serve the topic "{topic["topic"]}" and lead to its payoff; no tangents.')
    if r and not r.get("found"):
        parts.append("NO SOURCES FOUND for this topic: use only widely known, safe facts. If unsure about a detail, leave "
                     "it out rather than invent it.")
    return "\n".join(parts)


def subject_core(topic: dict) -> str:
    r = topic.get("research") or {}
    return (r.get("name") if r.get("strict") else None) or topic.get("topic") or ""


def on_topic_error(data: dict, topic: dict) -> str | None:
    """Cheap heuristic: the title names the subject and enough scenes are about it."""
    from .research import core_tokens, overlap
    r = topic.get("research") or {}
    if not r:
        return None
    core = subject_core(topic)
    title = str(data.get("title") or "")
    scenes = [str((s or {}).get("text", "") if isinstance(s, dict) else s) for s in (data.get("scenes") or [])]
    if r.get("strict"):
        if overlap(core, title) < 0.99:
            return f'the title must contain the subject\'s name "{core}"'
        anchors = set(core_tokens(core))
        for w in re.findall(r"\b[A-Z][a-z]{3,}(?:\s[A-Z][a-z]+)?", r.get("facts", "")[:1500]):
            if w.lower() not in ("this", "that", "netflix", "american", "season", "series", "recent") and len(w) > 3:
                anchors.add(w.lower())
        hits = sum(1 for t in scenes if any(a in t.lower() for a in anchors))
        need = max(3, round(len(scenes) * 0.35))
        if scenes and hits < need:
            return (f"only {hits} of {len(scenes)} scenes mention {core} or its people/places; at least {need} must - "
                    "remove generic filler and stay on the subject")
    else:
        if core_tokens(topic.get("topic", "")) and overlap(topic["topic"], title + " " + " ".join(scenes[:3])) < 0.34:
            return "the title and opening must clearly be about the requested topic"
    return None


def _term_in(term: str, text: str) -> bool:
    from .research import core_tokens, _stem
    words = {_stem(w) for w in re.findall(r"[a-z0-9][a-z0-9'&-]+", (text or "").lower())}
    core = [_stem(w) for w in core_tokens(term)]
    return bool(core) and all(w in words for w in core)


def _script_lines(data: dict) -> list[str]:
    lines = data.get("scenes")
    if not lines:
        lines = []
        for key in ("intro", "outro"):
            for x in data.get(key) or []:
                lines.append(x)
        for sec in data.get("sections") or []:
            lines.append({"text": f"{sec.get('heading', '')}: {sec.get('points', '')}"})
    return [str((x or {}).get("text", "") if isinstance(x, dict) else x) for x in lines]


NEWS_DIVERSION = re.compile(r"\b(red carpet|met gala|capsiz\w*|shipwreck|vessel|supply shock|market outlook|"
                            r"ministerial|summit|election|arrest\w*|lawsuit|scandal|viral post|trending on)\b", re.I)


DOMAIN_DRIFT = re.compile(r"\b(outer space|cosmic|satellites?|orbit\w*|astronauts?|nasa|galaxy|galaxies|"
                          r"elections?|parliament|ministers?|stock market|cryptocurrenc\w*|celebrities|celebrity)\b", re.I)


def user_topic_error(data: dict, topic: dict) -> str | None:
    """fix-7 validation for a user-given topic: every key term of the topic is in the title, each term is mentioned in
    the script (for multi-part topics, in a fair share of the lines), and the script does not pivot to an unrelated
    news event."""
    if not topic.get("user_topic"):
        return None
    r = topic.get("research") or {}
    terms = r.get("terms") or [topic.get("topic", "")]
    title = str(data.get("title") or "")
    lines = _script_lines(data)
    body = " ".join(lines)
    problems = []
    missing_title = [x for x in terms if not _term_in(x, title)]
    if missing_title:
        problems.append(f"the title must contain {', '.join(repr(x) for x in missing_title)}")
    missing_body = [x for x in terms if not _term_in(x, body)]
    if missing_body:
        problems.append(f"the script never mentions {', '.join(repr(x) for x in missing_body)}")
    if len(terms) > 1 and lines:
        for x in terms:
            hits = sum(1 for ln in lines if _term_in(x, ln))
            if hits < 2:
                problems.append(f"only {hits} line(s) mention {x!r}; give every part of the topic real coverage")
    if not NEWS_DIVERSION.search(topic.get("topic", "")):
        div = [ln for ln in lines if NEWS_DIVERSION.search(ln)]
        if len(div) >= 2:
            problems.append("the script drifts into an unrelated news event (" +
                            ", ".join(sorted({m.group(0).lower() for ln in div for m in [NEWS_DIVERSION.search(ln)] if m})) + ")")
    # a whole list item / section that talks about another field (space, politics...) and never names the topic
    off = [ln for ln in lines if DOMAIN_DRIFT.search(ln) and not any(_term_in(x, ln) for x in terms)
           and not DOMAIN_DRIFT.search(topic.get("topic", ""))]
    if off:
        problems.append(f"{len(off)} line(s) are about another field instead of the topic, e.g. {off[0][:80]!r}")
    if not problems:
        return None
    return (f'USER TOPIC "{topic.get("topic")}" was not followed: ' + "; ".join(problems) +
            ". Rewrite the title and script so they are about exactly this topic.")


def llm_topic_check(data: dict, topic: dict) -> str | None:
    """Second opinion (reviewer model): is the script about the requested subject? Returns feedback or None."""
    r = topic.get("research") or {}
    if not r:
        return None
    name = topic.get("subject_name") or topic["topic"]
    lines = data.get("scenes") or [{"text": f"{x.get('heading')}: {x.get('points')}"} for x in data.get("sections") or []]
    listing = "\n".join(f"{i + 1}. {(x.get('text') if isinstance(x, dict) else x)}" for i, x in enumerate(lines))
    prompt = f"""Requested subject: "{name}" ({r.get('kind')}). Facts: {r.get('facts', '')[:1200]}
Video title: {data.get('title')}
Script lines:
{listing[:5000]}

Is this script genuinely about the requested subject (not a bait-and-switch, not generic filler)? Score 0-10.
List line numbers that are off-subject or contradict the facts. Return JSON: {{"score": 0, "off_topic": [1], "reason": "..."}}"""
    try:
        d = llm.complete_json(prompt, "You are a strict editor checking topic fidelity. Reply with JSON only.",
                              lambda d: None if "score" in d else "missing score", temperature=0.1, attempts=2, reviewer=True)
        sc = float(d.get("score", 10))
    except (llm.LLMError, ValueError, TypeError) as e:
        log.warning("topic check unavailable (%s)", e)
        return None
    log.info("Topic check for %r: %.0f/10 %s", name, sc, d.get("reason", "")[:160])
    if sc >= 7:
        return None
    return (f'The script drifted away from "{name}" (score {sc:.0f}/10: {d.get("reason", "")}). Off-subject lines: '
            f'{d.get("off_topic")}. Rewrite so every line is about {name}, using the SOURCE FACTS.')


def _clean_scene(s) -> dict | None:
    if isinstance(s, str):
        s = {"text": s}
    if not isinstance(s, dict):
        return None
    text = (s.get("text") or s.get("narration") or "").strip()
    if not text:
        return None
    kws = s.get("keywords") or []
    if isinstance(kws, str):
        kws = [k.strip() for k in kws.split(",")]
    out = {
        "text": re.sub(r"\s+", " ", text),
        "image_prompt": (s.get("image_prompt") or s.get("visual") or text).strip(),
        "keywords": [str(k).strip() for k in kws if str(k).strip()][:4],
    }
    for k in F.BEAT_KEYS:                     # format beats (quiz/myth/rank) + character speaker survive cleaning
        if s.get(k) not in (None, "", []):
            out[k] = s[k]
    if out.get("speaker"):
        sp = str(out["speaker"]).lower().strip()
        out["speaker"] = sp if sp in F.ROLES_SPEAKING else "narrator"
    return out


def _validate_scenes(scenes, lo_scenes, hi_scenes, lo_words, hi_words):
    if not isinstance(scenes, list) or not scenes:
        return "missing 'scenes' list"
    cleaned = [c for c in (_clean_scene(s) for s in scenes) if c]
    if not (lo_scenes <= len(cleaned) <= hi_scenes):
        return f"need {lo_scenes}-{hi_scenes} scenes, got {len(cleaned)}"
    total = sum(words(c["text"]) for c in cleaned)
    if total < lo_words:
        return f"total narration is only {total} words; it MUST be {lo_words}-{hi_words} words. Add more facts and detail."
    if total > hi_words:
        return f"total narration is {total} words; it MUST be {lo_words}-{hi_words} words. Shorten it."
    return None


# --------------------------------------------------------------------------- length safety net


def scene_words(scenes) -> int:
    return sum(words(c["text"]) for c in (_clean_scene(x) for x in (scenes or [])) if c)


def scene_plan(total_words: int, lo_scenes: int, hi_scenes: int, per_scene: int = 20) -> tuple[int, int]:
    """(scene count, words per scene) for an explicit brief: models hit '9 scenes x 18 words' far more reliably
    than '150-175 words in total'."""
    n = max(lo_scenes, min(hi_scenes, round(total_words / per_scene)))
    return n, max(8, round(total_words / max(1, n)))


def length_salvage(lo_s: int, hi_s: int, target: int, extra=None):
    """salvage() for llm.complete_json: a structurally fine script that only misses the word count scores by how
    close it is to the target; anything malformed (or failing `extra`) is unusable (None)."""
    def score(d):
        sc = d.get("scenes") if isinstance(d, dict) else None
        if _validate_scenes(sc, lo_s, hi_s, 0, 10 ** 6):
            return None
        if extra and extra(d):
            return None
        w = scene_words(sc)
        if w < 0.3 * target:                     # too little to build on (expand + pace + pauses fill the rest)
            return None
        return -abs(w - target) / max(1, target) * 10
    return score


def expand_scenes(scenes: list, target: int, context: str, lo_s: int, hi_s: int) -> list:
    """ONE targeted follow-up when narration came in short: 'make these lines longer', keeping every scene and its
    format fields. Never raises; returns the longer version only if it really is longer and still well-formed."""
    try:
        clean = [c for c in (_clean_scene(x) for x in scenes) if c]
        have = scene_words(clean)
        if not clean or have >= target:
            return scenes
        n = len(clean)
        per = max(10, round(target / n))
        listing = "\n".join(f"{k + 1}. ({words(c['text'])} words) {c['text']}" for k, c in enumerate(clean))
        prompt = (f"These {n} narration lines total {have} words but must total about {target} words "
                  f"(about {per} words per line).\n{context}\n\n{listing}\n\n"
                  f"Rewrite them so EACH line is {per - 3}-{per + 4} words: add a concrete detail, number, example, "
                  "comparison or why-it-matters to the shorter lines. Keep the same order, meaning and facts; never "
                  "invent statistics; the first line stays a hook and the last keeps its question/call to action. "
                  f'Return JSON: {{"lines": ["line 1", "... exactly {n} lines"]}}')

        def _v(d):
            ls = d.get("lines")
            if not isinstance(ls, list) or len(ls) != n or not all(isinstance(x, str) and x.strip() for x in ls):
                return f"return exactly {n} non-empty lines"
            return None if sum(words(x) for x in ls) >= target * 0.9 else "still too short: make every line longer"

        def _sv(d):
            ls = d.get("lines")
            if not isinstance(ls, list) or len(ls) != n or not all(isinstance(x, str) and x.strip() for x in ls):
                return None
            return float(sum(words(x) for x in ls))

        d = llm.complete_json(prompt, SYSTEM, _v, temperature=0.6, attempts=2, salvage=_sv, rotate_after=1)
        new = [{**c, "text": re.sub(r"\s+", " ", str(t)).strip()} for c, t in zip(clean, d["lines"])]
        for c, old in zip(new, clean):                 # keep highlight words that still occur
            c["keywords"] = [k for k in old.get("keywords", []) if k.lower() in c["text"].lower()] or old.get("keywords", [])[:1]
        if scene_words(new) > have and not _validate_scenes(new, lo_s, hi_s, 0, 10 ** 6):
            log.info("Expanded narration %d -> %d words (target %d)", have, scene_words(new), target)
            return new
    except Exception as e:                            # fail-safe: keep what we have
        log.warning("narration expand skipped: %s", str(e)[:200])
    return scenes


# --------------------------------------------------------------------------- short script
SPEAKER_RULE = (f"- Optional \"speaker\" per scene: who says the line, one of {F.ROLES_SPEAKING[1:]} (default narrator). Use a "
                "character voice for at most 1 in 4 scenes, only where a character naturally speaks (the scientist explains, the "
                "pirate exclaims); the narrator keeps the rest.")


def length_words(seconds: float) -> tuple[int, int]:
    """Words for a target narration length (Brian Multilingual at the 'relaxed' pace + mood pauses ~2.4 words/s)."""
    w = int(seconds * 2.4)
    return max(14, int(w * 0.9)), max(20, int(w * 1.08))


_STRUCT_KEYS = ("beat", "question", "options", "answer", "explain", "claim", "truth", "rank", "of", "title")
_SPLIT = re.compile(r"(?<=[.!?;])\s+|(?<=,)\s+(?=(?:and|but|so|which|while|because|then)\b)")


def _rescene(scenes: list, lo: int, hi: int) -> list:
    """The LLM often gets the words right but the scene COUNT wrong (e.g. 'five things' -> 7 scenes). Re-cut at
    sentence boundaries instead of failing the run: split the longest middle scene until >= lo, merge the two
    shortest neighbours until <= hi. Hook (first) and call to action (last) are never touched."""
    if not isinstance(scenes, list) or len(scenes) < 3:
        return scenes
    out = [dict(x) if isinstance(x, dict) else {"text": str(x)} for x in scenes]
    fixed = lambda sc: any(sc.get(k) not in (None, "", []) for k in _STRUCT_KEYS)   # quiz/rank/myth beats stay whole
    guard = 0
    while len(out) < lo and guard < 40:
        guard += 1
        mids = sorted((i for i in range(1, len(out) - 1) if not fixed(out[i])),
                      key=lambda i: -len(str(out[i].get("text", "")).split()))
        done = False
        for i in mids:
            txt = str(out[i].get("text", "")).strip()
            parts = [p for p in _SPLIT.split(txt) if p.strip()]
            if len(parts) < 2:
                continue
            words = len(txt.split())
            acc, cut = 0, 1
            for k, p in enumerate(parts[:-1], 1):       # cut nearest the middle
                acc += len(p.split())
                if acc >= words / 2:
                    cut = k
                    break
            a, b = " ".join(parts[:cut]).strip(), " ".join(parts[cut:]).strip()
            if len(a.split()) < 5 or len(b.split()) < 5:
                continue
            kw = [k for k in (out[i].get("keywords") or []) if isinstance(k, str)]
            first = {**out[i], "text": a, "keywords": [k for k in kw if k.lower() in a.lower()] or kw[:1]}
            second = {"text": b, "image_prompt": out[i].get("image_prompt", ""), "mood": out[i].get("mood"),
                      "keywords": [k for k in kw if k.lower() in b.lower()][:3], "speaker": out[i].get("speaker")}
            out[i:i + 1] = [first, {k: v for k, v in second.items() if v is not None}]
            done = True
            break
        if not done:
            break
    while len(out) > hi and len(out) > 3:
        pairs = [i for i in range(1, len(out) - 2) if not fixed(out[i]) and not fixed(out[i + 1])]
        if not pairs:
            break
        j = min(pairs, key=lambda i: len(str(out[i].get("text", "")).split())
                + len(str(out[i + 1].get("text", "")).split()))
        a, b = out[j], out[j + 1]
        out[j:j + 2] = [{**a, "text": f"{a.get('text', '').strip()} {b.get('text', '').strip()}".strip(),
                         "keywords": list(dict.fromkeys((a.get("keywords") or []) + (b.get("keywords") or [])))[:3]}]
    return out


def write_short(topic: dict, niche: dict, settings: dict, fmt: str = "standard", seconds: float | None = None) -> dict:
    cfg = settings["short"]
    lo_s, hi_s = cfg.get("scenes", [12, 18])
    lo_w, hi_w = cfg.get("min_words", 150), cfg.get("max_words", 245)     # ~62-102 s of narration (60-110 s Short)
    if seconds:                                   # manual trigger "length"
        lo_w, hi_w = length_words(seconds)
        lo_s, hi_s = max(3, min(45, int(seconds / 6.5))), max(5, min(70, int(seconds / 3.6)))
    if fmt == "quiz":
        hi_s += 4
    target = f"{lo_w + (lo_w // 12)}-{hi_w - (hi_w // 14)}"
    _mid_w = (lo_w + hi_w) // 2
    _n_s, _per_s = scene_plan(_mid_w, lo_s + 1, max(lo_s + 1, hi_s - 1), 15)
    secs_txt = f"about {int(seconds)} seconds" if seconds else "about 65-100 seconds"
    prompt = f"""Write a YouTube Short script.
Topic: {topic['topic']}
Angle: {topic.get('angle') or 'the most surprising angle'}
Category: {topic['category']}   Niche: {niche['niche']}   Language: {niche.get('language', 'English')}
{_grounding(topic)}
{F.story_rules(topic.get("story"))}
{_sheet_rules(topic)}
{HOOK_RULES}

Rules:
- Total spoken narration: {target} words ({secs_txt}). This length is mandatory.
- Each scene has "mood": one of {", ".join(MOODS)} (drives the voice: dramatic/mysterious/suspense = slower and lower,
  excited/playful = a little faster). Vary it with the story; build to the payoff.
- {lo_s + 1}-{hi_s - 1} scenes (a list item / "thing" spans 2-3 scenes); aim for {_n_s} scenes of about {_per_s} words
  each (one or two short sentences over one image). Count the words: a script under {lo_w} words is rejected.
- Scene 1 is the HOOK, max 14 words, spoken in the first 3 seconds; shocking or curiosity-driven (e.g. "Your body glows in the dark, and you can't see it.").
- Middle scenes: specific, accurate facts with real numbers, names and places; build curiosity; short punchy sentences; no filler like "in this video".
- The LAST scene is the call to action: ask the viewer a question about the topic and end with "Tell me in the comments!".
- For uncertain claims say "scientists think" etc. Never invent fake statistics.
- image_prompt: a vivid, concrete visual description for an AI image generator (subject, setting, camera angle, lighting). One clear subject. No text, letters or logos in the image. Keep a consistent cinematic style.
- keywords: 1-3 exact words from that scene's text to highlight in yellow (numbers, names, the most surprising word).
{SPEAKER_RULE}
{F.rules(fmt, "short")}
Return JSON exactly in this shape (scenes may carry the extra format fields described above):
{{
  "title": "punchy curiosity-gap title following the craft rules, max 70 characters, no hashtags",
  "alt_title": "a DIFFERENT title for an A/B test (another proven pattern, same honesty rules, max 70 chars)",
  "hook_text": "3-6 word on-screen hook title that creates instant curiosity, e.g. 'OCTOPUSES HAVE 3 HEARTS' or 'THIS SPOON WEIGHS A MOUNTAIN'",
  "scenes": [{{"text": "...", "image_prompt": "...", "keywords": ["..."], "mood": "curious"}}],
  "description": "2-3 sentence YouTube description summarising the facts",
  "hashtags": ["#Shorts", "#facts", "..."],
  "tags": ["8-15 search keywords"]
}}"""

    def _v(d):
        if isinstance(d.get("scenes"), list):          # every format; scenes with format beats are never re-cut
            try:
                d["scenes"] = _rescene(d["scenes"], lo_s, hi_s)
            except Exception as e:                    # fail-safe: validation reports the original problem
                log.warning("scene re-cut skipped: %s", e)
        err = _validate_scenes(d.get("scenes"), lo_s, hi_s, int(lo_w * 0.9), hi_w) or F.validate_short(fmt, d.get("scenes") or [])
        if err:
            return err
        last = _clean_scene(d["scenes"][-1])["text"].lower()
        if "comment" not in last:
            return "the last scene must ask a question and end with 'Tell me in the comments!'"
        if not d.get("title"):
            return "missing title"
        return on_topic_error(d, topic)

    def _shape_err(d):                             # everything except the word count must be right to salvage
        if F.validate_short(fmt, d.get("scenes") or []):
            return True
        if not d.get("title"):
            return True
        return bool(on_topic_error(d, topic))

    _salv = length_salvage(lo_s, hi_s, _mid_w, _shape_err)
    data = llm.complete_json(prompt, SYSTEM, _v, temperature=0.85, attempts=4, salvage=_salv, rotate_after=2)
    fb = user_topic_error(data, topic) or llm_topic_check(data, topic)
    if fb:                                         # one rewrite with the editor's feedback
        log.warning("Script off-topic - rewriting: %s", fb[:200])
        try:
            data = llm.complete_json(prompt + "\n\nREVISION REQUIRED: " + fb, SYSTEM, _v, temperature=0.7, attempts=3,
                                     salvage=_salv, rotate_after=1)
        except llm.LLMError as e:
            log.warning("rewrite failed (%s); keeping the first script", e)
    data["scenes"] = _ensure_cta(data.get("scenes") or [])
    if scene_words(data["scenes"]) < lo_w:          # near-miss kept: one targeted 'make these lines longer' call
        data["scenes"] = expand_scenes(data["scenes"], _mid_w, f"Topic: {topic['topic']} (YouTube Short)", lo_s, hi_s)
    return _finalize(data, topic, "short", fmt)


def _ensure_cta(scenes: list) -> list:
    """The last scene must ask for comments (a salvaged script may lack it)."""
    clean = [c for c in (_clean_scene(x) for x in scenes) if c]
    if clean and "comment" not in clean[-1]["text"].lower():
        scenes = list(scenes) + [{"text": "What do you think? Tell me in the comments!", "keywords": ["comments"],
                                  "image_prompt": "a glowing question mark", "mood": "curious"}]
    return scenes


# --------------------------------------------------------------------------- long-form script
def write_long(topic: dict, niche: dict, settings: dict, max_sections: int | None = None, fmt: str = "standard",
               seconds: float | None = None) -> dict:
    cfg = settings["long"]
    lo_sec, hi_sec = cfg.get("sections", [5, 6])
    lo_w, hi_w = cfg.get("words_per_section", [150, 175])
    if seconds and not max_sections:              # manual trigger "length": ~1 section per 68 s, any length
        body = max(25.0, float(seconds) - 45)     # intro + outro take ~45 s
        n = max(1, min(40, round(body / 68)))
        lo_sec = hi_sec = n
        per = body * 2.4 / n                      # words per section at the relaxed pace
        lo_w, hi_w = max(40, int(per * 0.92)), max(55, int(per * 1.08))
    if max_sections:
        lo_sec = hi_sec = max_sections
    _len_txt = ("short test" if max_sections else f"{max(1, round(seconds / 60))}-minute" if seconds else "5-8 minute")
    outline_prompt = f"""Plan a {_len_txt} faceless YouTube video (16:9).
Topic: {topic['topic']}
Angle: {topic.get('angle') or 'the most surprising angle'}
Niche: {niche['niche']}   Language: {niche.get('language', 'English')}
{_grounding(topic)}
{F.story_rules(topic.get("story"))}
{_sheet_rules(topic)}
{HOOK_RULES}
{F.rules(fmt, "long")}
Return JSON:
{{
  "title": "punchy curiosity-gap title following the craft rules, max 70 chars",
  "alt_title": "a DIFFERENT title for an A/B test (another pattern, same honesty rules, max 70 chars)",
  "hook_text": "2-5 word on-screen hook title",
  "intro": [{{"text": "...", "image_prompt": "...", "keywords": ["..."]}}],
  "sections": [{{"heading": "short chapter title (2-5 words)", "points": ["key fact to cover", "..."]}}],
  "outro": [{{"text": "...", "image_prompt": "...", "keywords": ["..."]}}],
  "description": "3-4 sentence YouTube description",
  "hashtags": ["#facts", "..."],
  "tags": ["10-15 search keywords"]
}}
Rules: intro = 3-5 scenes, 45-80 words total, starting with a shocking hook line. Exactly {lo_sec}{'' if lo_sec == hi_sec else f'-{hi_sec}'} sections, each with 3-5 concrete points (real facts, numbers, names).
outro = 2-3 scenes that recap and end with a question plus "Tell me in the comments!".
image_prompt: vivid concrete visual for an AI image generator, wide cinematic 16:9 shot, no text in image."""

    def _v_outline(d):
        secs = d.get("sections")
        if not isinstance(secs, list) or not (lo_sec <= len(secs) <= hi_sec):
            return f"need {lo_sec}-{hi_sec} sections"
        if not d.get("intro") or not d.get("outro"):
            return "intro and outro scene lists are required"
        return on_topic_error({"title": d.get("title"), "scenes": []}, topic)

    def _salv_outline(d):                         # a usable outline with a different section count beats no video
        secs = d.get("sections")
        if not isinstance(secs, list) or len(secs) < 2 or not d.get("intro") or not d.get("outro"):
            return None
        if on_topic_error({"title": d.get("title"), "scenes": []}, topic):
            return None
        d["sections"] = secs[:max(hi_sec, 2)]
        return -abs(len(d["sections"]) - lo_sec)

    outline = llm.complete_json(outline_prompt, SYSTEM, _v_outline, temperature=0.85, salvage=_salv_outline,
                                rotate_after=2)
    fb = user_topic_error(outline, topic) or llm_topic_check(outline, topic)
    if fb:
        log.warning("Outline off-topic - rewriting: %s", fb[:200])
        try:
            outline = llm.complete_json(outline_prompt + "\n\nREVISION REQUIRED: " + fb, SYSTEM, _v_outline, temperature=0.7,
                                        attempts=3, salvage=_salv_outline, rotate_after=1)
        except llm.LLMError as e:
            log.warning("outline rewrite failed (%s)", e)
    sections = []
    base_target = (lo_w + hi_w) // 2
    deficit = 0                                   # words a short section left behind: later sections carry them
    for i, sec in enumerate(outline["sections"]):
        sec_target = int(min(hi_w * 1.3, base_target + deficit))
        n_sc, per_sc = scene_plan(sec_target, 6, 12, 18)
        heading = (sec.get("heading") or f"Part {i + 1}").strip()
        points = sec.get("points") or []
        beat_rule = ""
        if fmt == "top_list":
            beat_rule = (f'\nThe FIRST scene must have "beat": "rank", "rank": {len(outline["sections"]) - i}, "of": {len(outline["sections"])}, '
                         f'"title": "<= 5 word item name", narration starting "Number {len(outline["sections"]) - i}: ...".')
        elif fmt == "myth_fact":
            beat_rule = ('\nThe FIRST scene must have "beat": "myth" or "fact", "claim": "<= 10 words", "truth": "<= 8 words"; '
                         'its narration asks "Myth or fact: <claim>?" and then says the verdict word alone ("Myth!" / "Fact!").')
        sp = f"""Write narration for section {i + 1} of a YouTube video titled "{outline.get('title')}".
Section heading: {heading}
Cover these points: {points}{beat_rule}
{SPEAKER_RULE}
{_grounding(topic) if (topic.get("research", {}).get("strict") or topic.get("user_sources")) else ""}
LENGTH (mandatory): exactly {n_sc} scenes, each scene {per_sc - 3}-{per_sc + 4} words (one or two sentences), so the
section totals about {sec_target} words. Count them. If the source facts are thin, add context, a comparison, an
example or why it matters - never invent facts or numbers. Conversational, accurate, specific.
Each scene has "mood": one of {", ".join(MOODS)}.
Do NOT greet or say "welcome back". Flow naturally from the previous section.
image_prompt: vivid concrete visual for an AI image generator, wide cinematic 16:9 shot, no text.
keywords: 1-3 exact words from each scene to highlight.
Return JSON: {{"scenes": [{{"text": "...", "image_prompt": "...", "keywords": ["..."], "mood": "curious"}}]}}"""
        def _v_sec(d, _t=sec_target):
            if isinstance(d.get("scenes"), list):
                d["scenes"] = _rescene(d["scenes"], 4, 14)
            return _validate_scenes(d.get("scenes"), 4, 14, int(_t * 0.78), int(max(_t, hi_w) * 1.3))
        try:
            sec_data = llm.complete_json(sp, SYSTEM, _v_sec, temperature=0.8, attempts=2,   # 2nd try: other provider
                                         salvage=length_salvage(4, 14, sec_target), rotate_after=1)
            sc_list = [c for c in (_clean_scene(s) for s in sec_data["scenes"]) if c]
        except llm.LLMError as e:
            if not sections or "All LLM providers failed" not in str(e):
                raise
            log.warning("section %d could not be written (%s) - the video ends after %d sections", i + 1, str(e)[:120],
                        len(sections))
            break
        if scene_words(sc_list) < sec_target * 0.9:        # one targeted follow-up instead of re-asking everything
            sc_list = expand_scenes(sc_list, sec_target, f"Video: {outline.get('title')} - section: {heading}", 4, 14)
        got = scene_words(sc_list)
        deficit = max(0, sec_target - got)          # sec_target already includes the earlier shortfall
        sections.append({"heading": heading, "scenes": sc_list})

    data = {
        "title": outline.get("title"),
        "alt_title": outline.get("alt_title"),
        "hook_text": outline.get("hook_text"),
        "intro": [c for c in (_clean_scene(s) for s in outline.get("intro", [])) if c],
        "sections": sections,
        "outro": [c for c in (_clean_scene(s) for s in outline.get("outro", [])) if c],
        "description": outline.get("description", ""),
        "hashtags": outline.get("hashtags", []),
        "tags": outline.get("tags", []),
    }
    if not any("comment" in s["text"].lower() for s in data["outro"]):
        data["outro"].append({"text": "Which fact surprised you the most? Tell me in the comments!",
                              "image_prompt": "cinematic wide shot of a glowing question mark in a vast starry sky",
                              "keywords": ["comments"]})
    # flatten to scenes with section markers
    scenes = []
    for s in data["intro"]:
        scenes.append({**s, "section": "Intro"})
    for sec in sections:
        for j, s in enumerate(sec["scenes"]):
            scenes.append({**s, "section": sec["heading"], "section_start": j == 0})
    for s in data["outro"]:
        scenes.append({**s, "section": "Outro"})
    data["scenes"] = scenes
    return _finalize(data, topic, "long", fmt)


def _finalize(data: dict, topic: dict, mode: str, fmt: str = "standard") -> dict:
    scenes = data.get("scenes")
    if mode == "short":
        scenes = [c for c in (_clean_scene(s) for s in scenes) if c]
    title = re.sub(r"\s+", " ", str(data.get("title") or topic["topic"])).strip().strip('"')
    hook = re.sub(r"\s+", " ", str(data.get("hook_text") or title)).strip().strip('"')
    if words(hook) > 6:
        hook = " ".join(hook.split()[:6])
    tags = data.get("hashtags") or []
    if isinstance(tags, str):
        tags = tags.split()
    hashtags = []
    for h in tags:
        h = "#" + re.sub(r"[^A-Za-z0-9\u0D00-\u0D7F]", "", str(h))
        if len(h) > 1 and h.lower() not in [x.lower() for x in hashtags]:
            hashtags.append(h)
    if mode == "short" and "#shorts" not in [h.lower() for h in hashtags]:
        hashtags.insert(0, "#Shorts")
    kw = data.get("tags") or []
    if isinstance(kw, str):
        kw = [k.strip() for k in kw.split(",")]
    return {
        "mode": mode,
        "format": fmt,
        "topic": topic["topic"],
        "category": topic.get("category"),
        "subject": topic.get("subject"),
        "score": topic.get("score"),
        "trend": topic.get("trend"),
        "sources": topic.get("sources") or [],
        "story": topic.get("story"),
        "kind": topic.get("kind"),
        "subject_name": topic.get("subject_name"),
        "research": {k: (topic.get("research") or {}).get(k) for k in ("wiki", "kind", "name", "label", "strict", "found")}
        if topic.get("research") else None,
        "title": title[:95],
        "alt_titles": [re.sub(r"\s+", " ", str(data["alt_title"])).strip().strip('"')[:95]]
        if data.get("alt_title") and str(data["alt_title"]).strip().lower() != title.lower() else [],
        "hook_text": hook,
        "scenes": scenes,
        "sections": data.get("sections"),
        "description": str(data.get("description") or ""),
        "hashtags": hashtags[:10],
        "tags": [str(k) for k in kw][:20],
        "word_count": sum(words(s["text"]) for s in scenes),
    }
