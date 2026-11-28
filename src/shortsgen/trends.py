"""Trending-topic sourcing from free, no-key sources, with a policy/safety filter and fact grounding.

Sources (each optional, failures are ignored):
- Google Trends daily trending searches RSS (several geos, e.g. US / IN / GB)
- Wikipedia most-viewed articles yesterday (Wikimedia Pageviews API)
- Reddit top-of-day JSON for a few subreddits (falls back to RSS; Reddit often blocks cloud IPs, that's fine)
- Google News RSS (Science + top stories)

An LLM then keeps only trends that fit the channel niche, can be told as an evergreen fact angle ("5 facts about the
comet everyone is talking about") and pass the safety rules below. The chosen trend's Wikipedia summary + news
snippet become the "context" the script must stay grounded in, and its URLs are cited in the description.
"""
from __future__ import annotations

import datetime as dt
import html
import logging
import re
import xml.etree.ElementTree as ET
from urllib.parse import quote

import requests

from . import llm

log = logging.getLogger("shortsgen.trends")
UA = {"User-Agent": "SamsonFlixShortsGenerator/1.0 (open-source educational video tool; github.com)"}

# Hard pre-filter before the LLM ever sees a trend (YouTube / Facebook advertiser + community guidelines).
UNSAFE = re.compile(
    r"\b(kill(ed|ing|s)?|dead|death|dies|died|murder|shoot(ing|er)?|gun|stab|massacre|terror|bomb(ing)?|war|"
    r"attack|hostage|crash(es|ed)?|victims?|injur|abuse|assault|rape|suicide|overdose|earthquake|flood|wildfire|"
    r"hurricane|tornado warning|disaster|tragedy|funeral|obituary|arrest(ed)?|trial|lawsuit|sued|court|charged|"
    r"election|vote|voting|ballot|president|senat|congress|parliament|minister|trump|biden|harris|modi|putin|"
    r"democrat|republican|bjp|politic|protest|riot|israel|gaza|ukraine|russia|iran|vaccine|covid|cancer|cure|"
    r"diet pill|weight loss|drug|cannabis|porn|nude|onlyfans|sex|dating|divorce|pregnan|affair|leak(ed)?|"
    r"scandal|rumou?r|conspiracy|hoax|flat earth|lottery|powerball|casino|betting|odds|nfl|nba|ipl|score|vs\.?|"
    r"stock|crypto|bitcoin|child|kid|teen|minor|school shooting)\b", re.I)

POLICY = """Safety and policy rules (YouTube + Facebook community and advertiser-friendly guidelines). REJECT a trend if
it involves ANY of: tragedies, disasters or accidents with victims; violence, crime, war, terrorism; graphic or
shocking content; elections, politicians, political parties, protests or geopolitics; medical/health claims, drugs,
diets, cures; minors; celebrities' private lives, relationships, deaths or scandals; rumours, conspiracy theories
or unverified claims; gambling, betting, sports scores; finance/crypto tips; anything that needs copyrighted
footage or music to explain. ACCEPT only trends that can be explained as neutral, verifiable, evergreen science /
nature / space / history / technology facts (e.g. a comet, an eclipse, a newly described species, a record-breaking
building, a historical anniversary, a space mission)."""


def _get(url: str, **kw) -> requests.Response | None:
    try:
        r = requests.get(url, headers=UA, timeout=20, **kw)
        if r.status_code == 200:
            return r
        log.debug("trend source %s -> HTTP %s", url, r.status_code)
    except Exception as e:
        log.debug("trend source %s failed: %s", url, e)
    return None


def _strip(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def google_trends(geo: str) -> list[dict]:
    r = _get(f"https://trends.google.com/trending/rss?geo={geo}")
    if not r:
        return []
    ns = {"ht": "https://trends.google.com/trending/rss"}
    out = []
    try:
        for it in ET.fromstring(r.content).iter("item"):
            news = it.find("ht:news_item", ns)
            out.append(dict(title=it.findtext("title", ""), source=f"Google Trends {geo}",
                            traffic=it.findtext("ht:approx_traffic", "", ns),
                            snippet=_strip(news.findtext("ht:news_item_title", "", ns)) if news is not None else "",
                            url=news.findtext("ht:news_item_url", "", ns) if news is not None else ""))
    except ET.ParseError:
        pass
    return out


SKIP_WIKI = re.compile(r"^(Main_Page|Special:|Wikipedia:|Portal:|File:|Help:|Talk:|Template:|Category:|XXX|Cleopatra_\(|"
                       r"Deaths_in|List_of|\d{4}_in_)", re.I)


def wikipedia_top(n: int = 40) -> list[dict]:
    day = dt.datetime.utcnow().date() - dt.timedelta(days=1)
    r = _get(f"https://wikimedia.org/api/rest_v1/metrics/pageviews/top/en.wikipedia/all-access/{day:%Y/%m/%d}")
    if not r:
        return []
    arts = r.json().get("items", [{}])[0].get("articles", [])
    out = []
    for a in arts:
        t = a.get("article", "")
        if SKIP_WIKI.match(t):
            continue
        out.append(dict(title=t.replace("_", " "), source="Wikipedia most viewed", traffic=str(a.get("views")),
                        url=f"https://en.wikipedia.org/wiki/{quote(t)}", snippet="", wiki=t))
        if len(out) >= n:
            break
    return out


def reddit_top(sub: str, n: int = 10) -> list[dict]:
    r = _get(f"https://www.reddit.com/r/{sub}/top.json", params={"t": "day", "limit": n})
    out = []
    if r:
        try:
            for c in r.json()["data"]["children"]:
                d = c["data"]
                if d.get("over_18"):
                    continue
                out.append(dict(title=d.get("title", ""), source=f"r/{sub}", traffic=str(d.get("score")),
                                url=d.get("url_overridden_by_dest") or f"https://www.reddit.com{d.get('permalink', '')}", snippet=""))
            return out
        except Exception:
            pass
    r = _get(f"https://www.reddit.com/r/{sub}/top/.rss", params={"t": "day"})
    if r:
        try:
            for e in ET.fromstring(r.content).iter("{http://www.w3.org/2005/Atom}entry"):
                ln = e.find("{http://www.w3.org/2005/Atom}link")
                out.append(dict(title=e.findtext("{http://www.w3.org/2005/Atom}title", ""), source=f"r/{sub}", traffic="",
                                url=ln.get("href") if ln is not None else "", snippet=""))
        except ET.ParseError:
            pass
    return out[:n]


def google_news(section: str | None = "SCIENCE", n: int = 15) -> list[dict]:
    url = (f"https://news.google.com/rss/headlines/section/topic/{section}?hl=en-US&gl=US&ceid=US:en" if section
           else "https://news.google.com/rss?hl=en-US&gl=US&ceid=US:en")
    r = _get(url, allow_redirects=True)
    if not r:
        return []
    out = []
    try:
        for it in list(ET.fromstring(r.content).iter("item"))[:n]:
            out.append(dict(title=_strip(it.findtext("title", "")), source=f"Google News {section or 'Top'}",
                            url=it.findtext("link", ""), traffic="", snippet=_strip(it.findtext("description", ""))[:200]))
    except ET.ParseError:
        pass
    return out


def fetch_trends(cfg: dict) -> list[dict]:
    srcs = cfg.get("sources", ["google_trends", "wikipedia", "reddit", "google_news"])
    items: list[dict] = []
    if "google_trends" in srcs:
        for g in cfg.get("geos", ["US", "IN", "GB"]):
            items += google_trends(g)[:20]
    if "wikipedia" in srcs:
        items += wikipedia_top()
    if "reddit" in srcs:
        for s in cfg.get("subreddits", ["worldnews", "science", "space", "todayilearned"]):
            items += reddit_top(s)
    if "google_news" in srcs:
        items += google_news("SCIENCE") + google_news(None, 10)
    seen, out = set(), []
    for it in items:
        k = re.sub(r"\W+", " ", it["title"].lower()).strip()
        if not k or k in seen:
            continue
        seen.add(k)
        if UNSAFE.search(it["title"] + " " + it.get("snippet", "")):
            continue
        out.append(it)
    log.info("trends: %d raw, %d after de-dup + safety pre-filter", len(items), len(out))
    return out


def wiki_summary(title: str) -> dict | None:
    r = _get("https://en.wikipedia.org/api/rest_v1/page/summary/" + quote(title.replace(" ", "_")))
    if not r:
        return None
    d = r.json()
    if d.get("type") == "disambiguation" or not d.get("extract"):
        return None
    return {"title": d.get("title"), "extract": d["extract"][:1500],
            "url": (d.get("content_urls") or {}).get("desktop", {}).get("page", "")}


def trend_candidates(niche: dict, cfg: dict, categories: list[str], max_out: int = 4) -> list[dict]:
    """Safe, niche-fitting trend candidates with an evergreen fact angle and grounding context."""
    items = fetch_trends(cfg)
    if not items:
        return []
    listing = "\n".join(f"{i}. {it['title'][:110]} [{it['source']}]" + (f" - {it['snippet'][:110]}" if it.get("snippet") else "")
                        for i, it in enumerate(items[:90]))
    prompt = f"""Channel niche: {niche['niche']} - {niche.get('description') or ''}
Categories: {', '.join(categories) or niche['niche']}

Today's trending items:
{listing}

{POLICY}

Pick at most {max_out} items that (1) pass ALL safety rules, (2) genuinely fit this niche, and (3) can be told as an
evergreen-ish fact video riding the trend, e.g. "5 mind-blowing facts about the comet everyone is talking about".
For each give a catchy but truthful topic, the angle, the best-fitting category from the list, the exact English
Wikipedia article title that holds the core facts, and the core subject in 1-3 words.
If nothing qualifies, return an empty list - that is fine.

Return JSON: {{"picks": [{{"i": 0, "topic": "...", "angle": "...", "category": "...", "wikipedia": "Article title", "subject": "..."}}]}}"""
    try:
        d = llm.complete_json(prompt, "You are a careful, policy-aware YouTube editor. Reply with strict JSON only.",
                              lambda d: None if isinstance(d.get("picks"), list) else "missing 'picks'", temperature=0.3, attempts=2)
    except llm.LLMError as e:
        log.warning("trend filter failed: %s", e)
        return []
    out = []
    for p in d["picks"][:max_out]:
        try:
            it = items[int(p["i"])]
        except (KeyError, ValueError, IndexError, TypeError):
            continue
        topic = str(p.get("topic") or "").strip()
        if not topic or UNSAFE.search(topic):
            continue
        ws = wiki_summary(p.get("wikipedia") or it.get("wiki") or p.get("subject") or "")
        if not ws:                                 # no verifiable source -> not grounded -> skip
            log.info("trend '%s' skipped: no Wikipedia source", topic)
            continue
        ctx = f"Wikipedia - {ws['title']}: {ws['extract']}"
        if it.get("snippet"):
            ctx += f"\nNews headline ({it['source']}): {it['snippet']}"
        sources = [ws["url"]] + ([it["url"]] if it.get("url") and "google.com/rss" not in it["url"] else [])
        out.append({"topic": topic, "angle": p.get("angle", ""), "category": p.get("category"), "subject": p.get("subject"),
                    "context": ctx, "sources": [s for s in sources if s],
                    "trend": {"title": it["title"], "source": it["source"], "traffic": it.get("traffic"), "url": it.get("url")}})
    log.info("trends: %d safe niche-fitting candidates: %s", len(out), [c["topic"] for c in out])
    return out
