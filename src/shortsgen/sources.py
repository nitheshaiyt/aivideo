"""Fix-6: manual runs can give one or more links (articles, posts, videos about a topic). The pages are fetched and
their readable text extracted (stdlib HTML parser, no new dependency), so the script writer can ground the script in
those sources. Best effort per link: a link that cannot be read is reported, never fatal.

  * YouTube  -> title + description (oEmbed / page), plus the caption transcript when one is publicly available
  * Reddit   -> the post JSON (title + selftext) and top comments
  * X/Twitter-> oEmbed text, else the page's Open Graph description
  * others   -> readable article text (article/main/paragraphs), title, Open Graph description
Only public pages are fetched (no login, no cookies); private or blocked pages are reported as unreadable."""
from __future__ import annotations

import html
import json
import logging
import re
from html.parser import HTMLParser
from urllib.parse import parse_qs, quote, urlparse

import requests

log = logging.getLogger("shortsgen.sources")

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0 Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9"}
MAX_LINKS = 5
PER_LINK_CHARS = 6000
TOTAL_CHARS = 14000
URL_RE = re.compile(r"https?://[^\s,;<>\"']+", re.I)


def parse_links(raw) -> list[str]:
    """Accepts a string (newlines / spaces / commas) or a list; returns unique http(s) URLs (max MAX_LINKS)."""
    if not raw:
        return []
    text = "\n".join(str(x) for x in raw) if isinstance(raw, (list, tuple)) else str(raw)
    out = []
    for u in URL_RE.findall(text):
        u = u.rstrip(").]}'\"")
        if u not in out:
            out.append(u)
    return out[:MAX_LINKS]


# ------------------------------------------------------------------ html -> readable text
_SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "aside", "form", "iframe", "button", "select"}
_BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "blockquote", "tr", "pre"}


class _Reader(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.parts: list[str] = []
        self.article: list[str] = []
        self.in_article = 0
        self.title = ""
        self.in_title = False
        self.meta: dict[str, str] = {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in _SKIP:
            self.skip += 1
        if tag in ("article", "main"):
            self.in_article += 1
        if tag == "title":
            self.in_title = True
        if tag == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key in ("og:title", "og:description", "description", "twitter:title", "twitter:description") and a.get("content"):
                self.meta.setdefault(key, a["content"].strip())
        if tag in _BLOCK:
            self.parts.append("\n")
            if self.in_article:
                self.article.append("\n")

    def handle_endtag(self, tag):
        if tag in _SKIP and self.skip:
            self.skip -= 1
        if tag in ("article", "main") and self.in_article:
            self.in_article -= 1
        if tag == "title":
            self.in_title = False
        if tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        if self.skip:
            return
        self.parts.append(data)
        if self.in_article:
            self.article.append(data)


def _clean_lines(text: str) -> str:
    lines, seen = [], set()
    for ln in text.split("\n"):
        ln = re.sub(r"\s+", " ", ln).strip()
        if len(ln) < 40 and not ln.endswith((".", "!", "?", '"')):   # menu items, buttons, bylines fragments
            continue
        if ln in seen:
            continue
        seen.add(ln)
        lines.append(ln)
    return "\n".join(lines)


def readable(html_text: str) -> tuple[str, str, str]:
    """-> (title, description, body text)"""
    r = _Reader()
    try:
        r.feed(html_text)
    except Exception:
        pass
    title = (r.meta.get("og:title") or r.meta.get("twitter:title") or r.title or "").strip()
    desc = (r.meta.get("og:description") or r.meta.get("description") or r.meta.get("twitter:description") or "").strip()
    art = _clean_lines("".join(r.article))
    body = art if len(art) > 600 else _clean_lines("".join(r.parts))
    return html.unescape(title), html.unescape(desc), html.unescape(body)


def _get(url: str, **kw):
    return requests.get(url, headers=UA, timeout=25, **kw)


# ------------------------------------------------------------------ per-site readers
def _youtube_id(url: str) -> str | None:
    u = urlparse(url)
    host = u.netloc.lower()
    if "youtu.be" in host:
        return u.path.strip("/").split("/")[0] or None
    if "youtube.com" in host:
        if u.path == "/watch":
            return (parse_qs(u.query).get("v") or [None])[0]
        m = re.match(r"/(?:shorts|embed|live)/([\w-]{6,})", u.path)
        return m.group(1) if m else None
    return None


def _youtube_transcript(video_id: str, page: str) -> str:
    """Caption track listed in the watch page (public captions only)."""
    m = re.search(r'"captionTracks":(\[.*?\])', page)
    if not m:
        return ""
    try:
        tracks = json.loads(m.group(1))
    except Exception:
        return ""
    tracks = sorted(tracks, key=lambda t: (not str(t.get("languageCode", "")).startswith("en"), t.get("kind") == "asr"))
    for t in tracks[:2]:
        base = t.get("baseUrl")
        if not base:
            continue
        try:
            r = _get(base + ("&" if "?" in base else "?") + "fmt=json3")
            data = r.json()
            words = []
            for ev in data.get("events", []):
                for seg in ev.get("segs", []) or []:
                    words.append(seg.get("utf8", ""))
            text = re.sub(r"\s+", " ", "".join(words)).strip()
            if len(text) > 80:
                return text
        except Exception:
            continue
    return ""


def _youtube(url: str) -> dict:
    vid = _youtube_id(url)
    out = {"kind": "youtube", "title": "", "text": ""}
    try:
        o = _get("https://www.youtube.com/oembed", params={"url": url, "format": "json"}).json()
        out["title"] = o.get("title", "")
        if o.get("author_name"):
            out["text"] += f"Channel: {o['author_name']}\n"
    except Exception:
        pass
    page = ""
    try:
        page = _get(f"https://www.youtube.com/watch?v={vid}" if vid else url).text
    except Exception:
        pass
    if page:
        m = re.search(r'"shortDescription":"((?:[^"\\]|\\.)*)"', page)
        if m:
            try:
                desc = json.loads(f'"{m.group(1)}"')
            except Exception:
                desc = m.group(1)
            out["text"] += "Description:\n" + desc.strip() + "\n"
        if not out["title"]:
            t, _, _ = readable(page)
            out["title"] = t
        tr = _youtube_transcript(vid, page) if vid else ""
        if tr:
            out["text"] += "Transcript:\n" + tr
    return out


def _reddit(url: str) -> dict:
    u = urlparse(url)
    path = u.path.rstrip("/")
    out = {"kind": "reddit", "title": "", "text": ""}
    try:
        data = _get(f"https://www.reddit.com{path}.json", params={"limit": 8}).json()
        post = data[0]["data"]["children"][0]["data"]
        out["title"] = post.get("title", "")
        txt = post.get("selftext", "") or ""
        if post.get("url_overridden_by_dest") and not txt:
            txt = f"(link post to {post['url_overridden_by_dest']})"
        comments = []
        for c in (data[1]["data"]["children"] if len(data) > 1 else [])[:6]:
            b = (c.get("data") or {}).get("body")
            if b and b not in ("[deleted]", "[removed]"):
                comments.append("- " + re.sub(r"\s+", " ", b)[:500])
        out["text"] = txt + ("\nTop comments:\n" + "\n".join(comments) if comments else "")
        return out
    except Exception:
        return _generic(url, kind="reddit")


def _x(url: str) -> dict:
    out = {"kind": "x", "title": "", "text": ""}
    try:
        o = _get("https://publish.twitter.com/oembed", params={"url": url, "omit_script": "1"}).json()
        txt = re.sub(r"<[^>]+>", " ", o.get("html", ""))
        txt = html.unescape(re.sub(r"\s+", " ", txt)).strip()
        out["text"] = txt
        out["title"] = f"Post by {o.get('author_name', '')}".strip()
        if txt:
            return out
    except Exception:
        pass
    return _generic(url, kind="x")


def _generic(url: str, kind: str = "article") -> dict:
    r = _get(url)
    r.raise_for_status()
    ctype = r.headers.get("content-type", "")
    if "html" not in ctype and "text" not in ctype and ctype:
        return {"kind": kind, "title": "", "text": "", "error": f"not a readable page ({ctype})"}
    title, desc, body = readable(r.text)
    text = (desc + "\n\n" if desc and desc not in body[:400] else "") + body
    return {"kind": kind, "title": title, "text": text}


def fetch_link(url: str) -> dict:
    host = urlparse(url).netloc.lower()
    try:
        if _youtube_id(url):
            d = _youtube(url)
        elif "reddit.com" in host or host == "redd.it":
            d = _reddit(url)
        elif host.endswith("x.com") or "twitter.com" in host:
            d = _x(url)
        else:
            d = _generic(url)
    except Exception as e:
        d = {"kind": "unknown", "title": "", "text": "", "error": str(e)[:200]}
    d["url"] = url
    d["text"] = (d.get("text") or "").strip()[:PER_LINK_CHARS]
    d["ok"] = len(d["text"]) >= 40 and not d.get("error")      # a bare site title is not a usable source
    return d


def fetch_sources(links: list[str]) -> dict:
    """-> {"links": [...], "items": [{url, kind, title, text, ok, error?}], "context": str, "titles": [...]}"""
    items = [fetch_link(u) for u in links[:MAX_LINKS]]
    parts, used = [], 0
    for i, it in enumerate(items, 1):
        if not it["ok"]:
            log.warning("Link %s could not be read: %s", it["url"], it.get("error") or "no text")
            continue
        block = f"[Source {i}] {it['url']}\nTitle: {it.get('title') or '-'}\n{it['text']}"
        room = TOTAL_CHARS - used
        if room < 300:
            break
        block = block[:room]
        parts.append(block)
        used += len(block)
    for it in items:
        log.info("Source %s [%s]: %s (%d chars)%s", it["url"], it.get("kind"), (it.get("title") or "")[:80],
                 len(it["text"]), "" if it["ok"] else " - UNREADABLE")
    return {"links": links, "items": items, "context": "\n\n".join(parts),
            "titles": [it["title"] for it in items if it.get("title")]}
