"""Topic research (free, keyless): what is this topic actually about?

Used whenever a topic is GIVEN (manual trigger, calendar, series, trending pick) so the script stays on that exact
subject instead of drifting into generic filler.
  1. Wikipedia search -> best-matching article (title must share the topic's core words) -> REST summary + the
     paragraphs that mention the asked-for season/part/year.
  2. For TV/films/books/games, people and news: Google News RSS headlines for the topic (titles + outlet + date).
  3. kind: media | person | news | general  -> drives format choice and stricter writer rules.
Returns a dict merged into the topic: {"research": {...}, "context": "...facts...", "subject_name": "..."}."""
from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import requests

from .config import wiki_headers

log = logging.getLogger("shortsgen.research")
UA = wiki_headers("research")
STOP = set("""the a an of and or in on at to for with from by about is are was were be this that these those why how what
when where who which new latest season series part episode episodes full explained facts fact story vs versus top
things you your can will would really""".split())
_MEDIA = re.compile(r"\b(television|tv|streaming|web) (series|show|programme|program|miniseries|film)|\b(film|movie|"
                    r"miniseries|sitcom|soap opera|reality (show|series|competition)|anime|animated series|video game|"
                    r"novel|book series|album|song|single|podcast|musical|play|franchise|comic)\b", re.I)
_PERSON = re.compile(r"\(born \d|\b(actor|actress|singer|rapper|politician|footballer|cricketer|player|athlete|"
                     r"businessman|businesswoman|entrepreneur|writer|author|director|producer|presenter|"
                     r"influencer|youtuber|model|comedian|musician)\b", re.I)
_NEWS = re.compile(r"\b(election|attack|earthquake|hurricane|cyclone|flood|scandal|trial|summit|protest|war|"
                   r"conflict|crash|shooting|outbreak|strike|incident|disaster|ceremony|tournament|cup \d{4})\b", re.I)
QUAL = re.compile(r"\b(season|series|part|chapter|volume|vol\.?)\s*(\d+|one|two|three|four|five)\b|\b(19|20)\d{2}\b", re.I)
_NUM = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5"}
_ORD = {"1": "first", "2": "second", "3": "third", "4": "fourth", "5": "fifth", "6": "sixth"}


def core_tokens(s: str) -> list[str]:
    s = QUAL.sub(" ", re.sub(r"\(.*?\)", " ", s or ""))
    return [w for w in re.findall(r"[a-z0-9][a-z0-9'&-]+", s.lower()) if w not in STOP and len(w) > 1]


def _stem(w: str) -> str:
    if len(w) > 4 and w.endswith(("ses", "xes", "zes", "ches", "shes")):
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        return w[:-1]
    return w


def overlap(a: str, b: str) -> float:
    """Share of a's core words that appear in b (plural-insensitive)."""
    ta = {_stem(w) for w in core_tokens(a)}
    tb = {_stem(w) for w in re.findall(r"[a-z0-9][a-z0-9'&-]+", (b or "").lower())}
    return len(ta & tb) / len(ta) if ta else 0.0


def _get(url: str, **kw):
    try:
        r = requests.get(url, headers=UA, timeout=20, **kw)
        return r if r.ok else None
    except Exception as e:
        log.warning("research request failed (%s): %s", url[:80], e)
        return None


def wiki_search(q: str, n: int = 6) -> list[str]:
    r = _get("https://en.wikipedia.org/w/api.php", params={"action": "query", "list": "search", "srsearch": q,
                                                           "srlimit": n, "format": "json", "srprop": ""})
    return [x["title"] for x in (r.json().get("query", {}).get("search", []) if r else [])]


def wiki_summary(title: str) -> dict | None:
    r = _get("https://en.wikipedia.org/api/rest_v1/page/summary/" + quote(title.replace(" ", "_")))
    if not r:
        return None
    d = r.json()
    if d.get("type") == "disambiguation" or not d.get("extract"):
        return None
    return {"title": d.get("title", title), "description": d.get("description", ""), "extract": d["extract"],
            "url": (d.get("content_urls", {}).get("desktop", {}) or {}).get("page")
            or "https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_"))}


def wiki_fulltext(title: str, chars: int = 20000) -> str:
    r = _get("https://en.wikipedia.org/w/api.php", params={"action": "query", "prop": "extracts", "explaintext": 1,
                                                           "titles": title, "format": "json", "redirects": 1})
    if not r:
        return ""
    for p in r.json().get("query", {}).get("pages", {}).values():
        return (p.get("extract") or "")[:chars]
    return ""


def news_headlines(q: str, n: int = 8) -> list[dict]:
    r = _get("https://news.google.com/rss/search", params={"q": q, "hl": "en-US", "gl": "US", "ceid": "US:en"})
    if not r:
        return []
    out = []
    try:
        root = ET.fromstring(r.content)
    except ET.ParseError:
        return []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        if not title or overlap(q, title) < 0.5:          # headline must be about the topic
            continue
        src = ""
        if " - " in title:
            title, src = title.rsplit(" - ", 1)
        try:
            date = parsedate_to_datetime(it.findtext("pubDate") or "").date().isoformat()
        except Exception:
            date = ""
        out.append({"title": title, "source": src, "date": date, "url": it.findtext("link") or ""})
        if len(out) >= n:
            break
    return out


def classify(desc: str, extract: str, topic: str) -> str:
    lead = f"{desc}. {extract[:240]}"
    if _MEDIA.search(lead) or re.search(r"\bseason \d|\bseries \d", topic, re.I):
        return "media"
    if _PERSON.search(desc or extract[:120]):
        return "person"
    if _NEWS.search(lead):
        return "news"
    return "general"


def _qualifier(topic: str) -> str | None:
    m = QUAL.search(topic or "")
    if not m:
        return None
    if m.group(1):
        return f"{m.group(1).title()} {_NUM.get(m.group(2).lower(), m.group(2))}"
    return m.group(0)


def _qual_paragraphs(text: str, qual: str | None, limit: int = 1400) -> str:
    if not qual or not text:
        return ""
    num = re.search(r"\d+", qual)
    pats = [re.escape(qual.lower())]
    if num:
        pats += [rf"\b{_ORD.get(num.group(0), '')} (season|series|part)\b", rf"\bseason {num.group(0)}\b"]
    rx = re.compile("|".join(p for p in pats if p), re.I)
    paras = [p.strip() for p in text.split("\n") if len(p.strip()) > 60 and rx.search(p)]
    return "\n".join(paras)[:limit]


def research(topic: str) -> dict:
    """Best effort; never raises. Empty facts -> the writer is told to stick to safe, well-known facts."""
    topic = (topic or "").strip()
    out = {"query": topic, "kind": "general", "name": topic, "qualifier": _qualifier(topic), "wiki": None,
           "facts": "", "headlines": [], "sources": [], "found": False}
    if not topic:
        return out
    q_core = " ".join(core_tokens(topic)) or topic
    best, best_s = None, 0.0
    for rank, t in enumerate(wiki_search(topic) + (wiki_search(q_core) if q_core != topic.lower() else [])):
        low = t.lower()
        if low.startswith("list of") or "(disambiguation)" in low:
            continue
        back = overlap(t, topic)                     # title words all inside the topic ("Moon" for a Moon question)
        s = max(overlap(topic, t), 0.55 * back if back >= 0.99 else 0) - 0.03 * rank + (0.05 if back >= 0.99 else 0)
        if s > best_s:
            best, best_s = t, s
    summ = wiki_summary(best) if best and best_s >= 0.5 else None
    if summ:
        out.update(found=True, wiki=summ["title"], kind=classify(summ["description"], summ["extract"], topic))
        out["name"] = re.sub(r"\s*\(.*?\)\s*", " ", summ["title"]).strip()
        out["description"] = summ["description"]
        out["sources"].append(summ["url"])
        facts = [f"{summ['title']} ({summ['description']}): {summ['extract']}"]
        extra = _qual_paragraphs(wiki_fulltext(summ["title"]), out["qualifier"])
        if extra:
            facts.append(f"About {out['qualifier']}:\n{extra}")
        out["facts"] = "\n".join(facts)
    if out["kind"] in ("media", "person", "news") or not summ:
        hl = news_headlines(topic)
        if hl:
            out["headlines"] = hl
            out["found"] = True
            if not summ and len(hl) >= 3 and not re.match(r"\s*(why|how|what|which|who|can|do|does|is|are)\b", topic, re.I):
                out["kind"] = "news"
            out["facts"] += ("\n" if out["facts"] else "") + "Recent headlines:\n" + "\n".join(
                f"- {h['title']} ({h['source']}, {h['date']})" for h in hl)
    # strict = the topic IS a named thing (a show, a person, an event, a place...): the title must carry its name.
    # A question topic ("Why the Moon drifts away") only borrows a related article for facts.
    out["strict"] = bool(out["kind"] in ("media", "person", "news") or (summ and overlap(topic, summ["title"]) >= 0.99))
    if out["strict"] and summ:
        out["label"] = out["name"] + (f" {out['qualifier']}" if out["qualifier"] and out["qualifier"].lower()
                                      not in out["name"].lower() else "")
    else:
        out["label"] = topic
    log.info("Research %r -> %s [%s]%s, %d headlines", topic, out["wiki"] or "no Wikipedia page", out["kind"],
             f" ({out['qualifier']})" if out["qualifier"] else "", len(out["headlines"]))
    return out


def enrich(topic: dict) -> dict:
    """Merge research into a topic dict (keeps an existing trending context and adds to it)."""
    r = research(topic.get("subject") or topic["topic"]) if not topic.get("research") else topic["research"]
    if r.get("name") and topic.get("subject") and overlap(topic["topic"], r.get("name", "")) < 0.5:
        r = research(topic["topic"])
    ctx = topic.get("context") or ""
    if r.get("facts") and r["facts"][:200] not in ctx:
        ctx = (ctx + "\n" if ctx else "") + r["facts"]
    return {**topic, "research": r, "context": ctx[:3500], "subject_name": r.get("label") or topic["topic"],
            "kind": r.get("kind", "general"), "sources": list(dict.fromkeys((topic.get("sources") or []) + r["sources"]))}


# --------------------------------------------------------------------------- fix-7: user-given topic is authoritative
_SPLIT = re.compile(r"\s*(?:,|;|\band\b|&|\bvs\.?\b|\bversus\b|\+)\s*", re.I)
_LEAD = re.compile(r"^\s*(?:the\s+)?(?:topic\s*[:\-]\s*)?(?:(?:explain|tell me about|video about|about)\s+)", re.I)


def topic_terms(topic: str) -> list[str]:
    """Key terms of a user-given topic: its parts when it lists several things ("Kerala and Madagascar" ->
    ["Kerala", "Madagascar"]), else the topic's core words."""
    t = _LEAD.sub("", (topic or "").strip())
    parts = [p.strip(" .!?\"'") for p in _SPLIT.split(t)]
    parts = [p for p in parts if len(core_tokens(p)) >= 1 and len(p) >= 3]
    if len(parts) >= 2:
        return parts[:4]
    core = core_tokens(t)
    return [" ".join(core)] if core else ([t] if t else [])


def _entity_summary(term: str) -> dict | None:
    """Wikipedia summary for one part of a topic, only if the page title really is that term."""
    for cand in [term] + wiki_search(term, 4):
        low = cand.lower()
        if low.startswith("list of") or "(disambiguation)" in low:
            continue
        if overlap(term, cand) >= 0.99 and overlap(cand, term) >= 0.5:
            s = wiki_summary(cand)
            if s:
                return s
    return None


def lock_user_topic(topic: dict) -> dict:
    """fix-7: the user typed this topic (manual run) or pinned it on the calendar. It is authoritative:
    - research is redone for the topic's OWN terms (each place/thing named), from their Wikipedia pages;
    - news headlines that merely mention the words (a red-carpet story, a shipping accident...) are dropped, so the
      script cannot drift into an unrelated news event;
    - the topic text itself is never rewritten."""
    user = (topic.get("topic") or "").strip()
    terms = topic_terms(user)
    facts, sources, found_terms = [], [], []
    for term in terms:
        s = _entity_summary(term)
        if s:
            facts.append(f"{s['title']} ({s.get('description', '')}): {s['extract']}")
            sources.append(s["url"])
            found_terms.append(term)
    old = topic.get("research") or {}
    r = {**old, "strict": True, "user_locked": True, "name": user, "label": user, "terms": terms,
         "kind": "general" if len(terms) > 1 or old.get("kind") == "news" else old.get("kind", "general"),
         "found": bool(facts) or bool(old.get("found"))}
    if facts:
        r["facts"] = "\n\n".join(facts)
        r["headlines"] = []
        if len(terms) > 1:
            r["wiki"] = None
    ctx = topic.get("context") or ""
    if facts and not topic.get("user_sources"):
        # drop a previous context that was only unrelated headlines for this topic
        if "Recent headlines:" in ctx and len(terms) > 1:
            ctx = ""
        ctx = (ctx + "\n\n" if ctx else "") + r["facts"] if r["facts"] not in ctx else ctx
    log.info("User topic locked: %r (terms=%s, researched=%s)", user, terms, found_terms)
    out = {**topic, "topic": user, "research": r, "context": ctx[:9000], "subject_name": user,
            "kind": r["kind"], "user_topic": True,
            "sources": list(dict.fromkeys((topic.get("sources") or []) + sources))}
    # the niche's rotating category (e.g. "space and astronomy facts") must not colour a user-given topic: the script
    # prompt and the visual set picker (relevance) both read "category"
    if str(topic.get("category") or "") != user:
        out["niche_category"] = topic.get("category")
        out["category"] = user
    return out
