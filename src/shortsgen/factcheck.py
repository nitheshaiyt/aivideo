"""Fact-check pass before rendering: a SECOND AI (another provider/model than the writer) checks every scene of the
script against Wikipedia (free REST + search APIs) and rewrites only the sentences that are wrong or unsupported.

Output: script["factcheck"] = {"sources": [...], "checked": n, "fixed": [...], "flagged": [...], "ok": bool}.
Never blocks a run because a service is down: on errors the script goes through unchanged and the report says so.
If more than `max_unfixable` claims are judged false and cannot be fixed, the run raises FactCheckError (scheduled runs
then pick another topic)."""
from __future__ import annotations

import logging
import re
from urllib.parse import quote

import requests

from . import llm

log = logging.getLogger("shortsgen.factcheck")
from .config import wiki_headers  # noqa: E402

UA = wiki_headers("fact-check")


class FactCheckError(RuntimeError):
    pass


def wiki_search(q: str, n: int = 3) -> list[str]:
    try:
        r = requests.get("https://en.wikipedia.org/w/api.php", headers=UA, timeout=20, params={
            "action": "query", "list": "search", "srsearch": q, "srlimit": n, "format": "json", "srprop": ""})
        if not r.ok:
            log.warning("Wikipedia search HTTP %s for %r: %s", r.status_code, q, r.text[:160])
            return []
        return [x["title"] for x in r.json().get("query", {}).get("search", [])]
    except Exception as e:
        log.warning("wiki search failed: %s", e)
        return []


def wiki_extract(title: str, chars: int = 3500) -> dict | None:
    try:
        r = requests.get("https://en.wikipedia.org/w/api.php", headers=UA, timeout=20, params={
            "action": "query", "prop": "extracts", "explaintext": 1, "exchars": chars, "titles": title,
            "format": "json", "redirects": 1})
        pages = r.json().get("query", {}).get("pages", {})
        for p in pages.values():
            if p.get("extract"):
                t = p.get("title", title)
                return {"title": t, "text": re.sub(r"\n{2,}", "\n", p["extract"]),
                        "url": "https://en.wikipedia.org/wiki/" + quote(t.replace(" ", "_"))}
    except Exception as e:
        log.warning("wiki extract failed: %s", e)
    return None


FORMAT_WORDS = set("""quiz guess myth myths fact facts top countdown versus vs what if superpower superpowers secret
secrets amazing weird strange crazy insane things reasons ways part series surprising mind blowing can you these
those know believe""".split())


def _query_terms(script: dict) -> list[str]:
    from .history import STOPWORDS
    text = " ".join(s["text"] for s in script.get("scenes", []))
    src = " ".join(str(x) for x in (script.get("topic"), script.get("title")) if x).lower()
    base = {w for w in re.findall(r"[a-z][a-z'-]{3,}", src) if w not in STOPWORDS and w not in FORMAT_WORDS}
    freq = {k: len(re.findall(r"\b" + re.escape(k), text.lower())) for k in base}
    return [k for k, _ in sorted(freq.items(), key=lambda x: -x[1]) if freq[k] > 0] or sorted(base)


def relevance(page: dict, script: dict) -> float:
    """How much a page is about the video's subject: share of the subject's core words found in the page TITLE
    (full weight) or its first 300 characters (half weight)."""
    from .research import core_tokens, overlap
    r = script.get("research") or {}
    subj = ((r.get("name") if r.get("strict") else None) or script.get("subject") or r.get("name")
            or script.get("topic") or "")
    if not core_tokens(subj):
        return 1.0
    t = overlap(subj, page.get("title", ""))
    lead = overlap(subj, page.get("text", "")[:300])
    return max(t, 0.5 * lead + 0.5 * t, 0.6 * lead)


def gather(script: dict, max_pages: int = 4, min_rel: float = 0.75) -> list[dict]:
    """Wikipedia pages that are ABOUT the subject. The researched article comes first; search hits must pass the
    relevance threshold (entity match), so 'Hunting season' can never check a script about 'The Hunting Wives'."""
    pages: list[dict] = []
    wiki = (script.get("research") or {}).get("wiki")
    if wiki:
        p = wiki_extract(wiki, 6000)
        if p:
            p["relevance"] = 1.0
            pages.append(p)
    terms = _query_terms(script)
    queries = [q for q in (script.get("subject_name"), script.get("subject"), " ".join(terms[:3]),
                           terms[0] if terms else None) if q]
    titles: list[str] = []
    for q in dict.fromkeys(queries):
        for t in wiki_search(q, 4):
            low = t.lower()
            if low.startswith("list of") or "(disambiguation)" in low or "episode" in low:
                continue
            if t not in titles and all(t != p["title"] for p in pages):
                titles.append(t)
        if len(titles) >= max_pages * 2:
            break
    for t in titles:
        if len(pages) >= max_pages:
            break
        p = wiki_extract(t)
        if not p or _off_topic(p, script):
            continue
        rel = relevance(p, script)
        if rel < min_rel:
            log.info("fact-check: skip %r (relevance %.2f < %.2f)", p["title"], rel, min_rel)
            continue
        p["relevance"] = round(rel, 2)
        pages.append(p)
    return pages


# A page whose lead says it is a team / band / film / fictional character is about a namesake, not the subject
# ("San Jose Sharks", "Doctor Octopus") - unless the video itself is about that kind of thing.
_KINDS = ("team", "club", "band", "album", "film", "song", "novel", "video game", "television series", "tv series",
          "comic", "superhero", "supervillain", "fictional character", "franchise", "company", "brand")
_OFF = re.compile(r"\b(?:is|was|are|were)\s+(?:an?|the)\s+(?:[\w'-]+\s+){0,5}?(" + "|".join(_KINDS) + r")s?\b", re.I)


def _off_topic(page: dict, script: dict) -> bool:
    m = _OFF.search(page.get("text", "")[:300])
    if not m:
        return False
    own = " ".join(str(script.get(k) or "") for k in ("topic", "title", "niche")).lower()
    return m.group(1).lower() not in own


def check(script: dict, settings: dict | None = None) -> dict:
    cfg = (settings or {}).get("factcheck", {})
    rep = {"ok": True, "checked": 0, "fixed": [], "flagged": [], "sources": []}
    if cfg.get("enabled", True) is False:
        rep["skipped"] = "disabled"
        script["factcheck"] = rep
        return rep
    pages = gather(script, int(cfg.get("max_pages", 4)), float(cfg.get("min_relevance", 0.75)))
    if not pages:
        rep.update(ok=True, skipped="no Wikipedia pages found")
        script["factcheck"] = rep
        return rep
    rep["sources"] = [p["url"] for p in pages]
    src = "\n\n".join(f"[{i + 1}] {p['title']}\n{p['text'][:3200]}" for i, p in enumerate(pages))
    scenes = script["scenes"]
    listing = "\n".join(f"{i + 1}. {s['text']}" for i, s in enumerate(scenes))
    prompt = f"""You are a strict fact-checker for an educational video. Check each numbered narration line against the
WIKIPEDIA SOURCES and your own reliable knowledge.

WIKIPEDIA SOURCES:
{src[:12000]}

NARRATION:
{listing}

For every line that contains a factual error, an exaggeration presented as fact, a wrong number/name/date, or a claim
that CLEARLY contradicts the sources, return a fix. Only use a source that is about the SAME subject as the line - a
page about a different thing with a similar name is never evidence. If no source covers a line, leave it alone unless
it is certainly false. Give the number of the source you used ("source": n, or 0 for well-established knowledge). Do NOT touch lines that are correct, opinions, questions, jokes or calls to
action. A fix must keep the same meaning, tone and roughly the same length (+-20% words), stay punchy, and must keep any
quiz/myth/fact wording ("Myth or fact", "Three, two, one", "Number 3") intact.
Return JSON: {{"issues": [{{"n": <line number>, "problem": "...", "fixed": "corrected line", "source": 1, "severity": "minor|major"}}],
"verdict": "pass|fixed|fail"}}"""
    try:
        data = llm.complete_json(prompt, "You are a meticulous fact-checker. Reply with strict JSON only.",
                                 lambda d: None if isinstance(d.get("issues", []), list) else "issues must be a list",
                                 temperature=0.1, attempts=3, reviewer=True)
    except llm.LLMError as e:
        log.warning("fact-check LLM unavailable: %s (continuing unchanged)", e)
        rep["skipped"] = f"llm unavailable: {e}"[:200]
        script["factcheck"] = rep
        return rep
    rep["checked"] = len(scenes)
    unfixable = 0
    cap = int(cfg.get("max_rewrites", max(2, len(scenes) // 4)))
    issues = sorted(data.get("issues") or [], key=lambda it: 0 if str(it.get("severity", "")).lower() == "major" else 1)
    for it in issues:
        try:
            n = int(it.get("n")) - 1
        except (TypeError, ValueError):
            continue
        if not (0 <= n < len(scenes)):
            continue
        new = re.sub(r"\s+", " ", str(it.get("fixed") or "")).strip()
        old = scenes[n]["text"]
        ow, nw = len(old.split()), len(new.split())
        try:
            src_i = int(it.get("source") or 0)
        except (TypeError, ValueError):
            src_i = 0
        page = pages[src_i - 1]["title"] if 1 <= src_i <= len(pages) else None
        major = str(it.get("severity", "")).lower() == "major"
        if not page and not major:                     # minor nit without a source: never rewrite on a hunch
            rep["flagged"].append({"n": n + 1, "text": old, "problem": "unsourced minor: " + str(it.get("problem", ""))[:180]})
            continue
        if len(rep["fixed"]) >= cap:
            rep["flagged"].append({"n": n + 1, "text": old, "problem": "rewrite cap reached: " + str(it.get("problem", ""))[:180]})
            continue
        if new and new != old and 0.6 * ow <= nw <= 1.5 * ow + 3:
            log.info("fact-check line %d fixed via %s: %r -> %r", n + 1, page or "general knowledge (major)", old[:80], new[:80])
            scenes[n]["text"] = new
            scenes[n]["keywords"] = [k for k in scenes[n].get("keywords", []) if k.lower() in new.lower()]
            rep["fixed"].append({"n": n + 1, "old": old, "new": new, "problem": str(it.get("problem", ""))[:200],
                                 "source": page})
        else:
            rep["flagged"].append({"n": n + 1, "text": old, "problem": str(it.get("problem", ""))[:200]})
            if str(it.get("severity", "")).lower() == "major":
                unfixable += 1
    script["word_count"] = sum(len(re.findall(r"[A-Za-z0-9']+", s["text"])) for s in scenes)
    rep["ok"] = unfixable <= int(cfg.get("max_unfixable", 1))
    script["factcheck"] = rep
    log.info("Fact-check: %d lines checked, %d fixed, %d flagged (%s)", rep["checked"], len(rep["fixed"]),
             len(rep["flagged"]), ", ".join(f"{p['title']} ({p.get('relevance', 1)})" for p in pages))
    if not rep["ok"]:
        raise FactCheckError(f"{unfixable} major unfixable claims: {rep['flagged'][:3]}")
    return rep
