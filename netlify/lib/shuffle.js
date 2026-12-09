// fix-8 Trending Shuffle: a fresh, different set of topics in ~1-3 s with ZERO GitHub Actions minutes.
// Order: 1) the LLM-curated spare pool the daily radar saved (data/trends/<day>.json "pool")
//        2) live free sources fetched right now (Wikipedia most-viewed, Google News Science, Google Trends RSS),
//           safety pre-filtered with the same word list as trends.py and ranked by the niche keywords
//        3) the radar's other safe leftovers ("raw")
// Every topic already shown (list, earlier shuffles, data/trends/shown.json - last 300) is skipped, so a shuffle never
// repeats. The set is stored in the day file under "shuffles" so the Telegram Short/Long buttons (ts/tl) find it.
const { getFile, putFile } = require("./github");

// keep in sync with src/shortsgen/trends.py UNSAFE
const UNSAFE = new RegExp("\\b(kill(ed|ing|s)?|dead|death|dies|died|murder|shoot(ing|er)?|gun|stab|massacre|terror|bomb(ing)?|war|" +
  "attack|hostage|crash(es|ed)?|victims?|injur|abuse|assault|rape|suicide|overdose|earthquake|flood|wildfire|" +
  "hurricane|tornado warning|disaster|tragedy|funeral|obituary|arrest(ed)?|trial|lawsuit|sued|court|charged|" +
  "election|vote|voting|ballot|president|senat|congress|parliament|minister|trump|biden|harris|modi|putin|" +
  "democrat|republican|bjp|politic|protest|riot|israel|gaza|ukraine|russia|iran|vaccine|covid|cancer|cure|" +
  "diet pill|weight loss|drug|cannabis|porn|nude|onlyfans|sex|dating|divorce|pregnan|affair|leak(ed)?|" +
  "scandal|rumou?r|conspiracy|hoax|flat earth|lottery|powerball|casino|betting|odds|nfl|nba|ipl|score|vs\\.?|" +
  "stock|crypto|bitcoin|child|kid|teen|minor|school shooting)\\b", "i");
const SKIP_WIKI = /^(Main_Page|Special:|Wikipedia:|Portal:|File:|Help:|Talk:|Template:|Category:|XXX|Deaths_in|List_of|\d{4}_in_)/i;
const UA = { "User-Agent": "NS-Control-Panel/1.0 (trend shuffle; https://github.com)" };
const key = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9\u0d00-\u0d7f]+/g, " ").trim();
const strip = (s) => String(s || "").replace(/<!\[CDATA\[|\]\]>/g, "").replace(/<[^>]+>/g, "").replace(/&amp;/g, "&")
  .replace(/&#39;|&apos;/g, "'").replace(/&quot;/g, '"').replace(/&lt;/g, "<").replace(/&gt;/g, ">").trim();
const todayIST = () => new Date(Date.now() + 5.5 * 3600e3).toISOString().slice(0, 10);

async function getText(url, ms = 6000) {
  const ctl = new AbortController(); const t = setTimeout(() => ctl.abort(), ms);
  try { const r = await fetch(url, { headers: UA, signal: ctl.signal }); return r.ok ? await r.text() : ""; }
  catch { return ""; } finally { clearTimeout(t); }
}
function rssTitles(xml, source, n = 25) {
  const out = [];
  for (const m of String(xml).matchAll(/<item>([\s\S]*?)<\/item>/g)) {
    let title = strip((m[1].match(/<title>([\s\S]*?)<\/title>/) || [])[1]);
    if (source.startsWith("Google News")) title = title.replace(/\s+-\s+[^-]+$/, "");  // " - Publisher"
    const url = strip((m[1].match(/<link>([\s\S]*?)<\/link>/) || [])[1]);
    if (title) out.push({ topic: title.slice(0, 120), source, url });
    if (out.length >= n) break;
  }
  return out;
}
async function liveItems(fetchText = getText) {
  const y = new Date(Date.now() - 86400e3);
  const ymd = `${y.getUTCFullYear()}/${String(y.getUTCMonth() + 1).padStart(2, "0")}/${String(y.getUTCDate()).padStart(2, "0")}`;
  const [wiki, sci, gtIN, gtUS] = await Promise.all([
    fetchText(`https://wikimedia.org/api/rest_v1/metrics/pageviews/top/en.wikipedia/all-access/${ymd}`),
    fetchText("https://news.google.com/rss/headlines/section/topic/SCIENCE?hl=en-US&gl=US&ceid=US:en"),
    fetchText("https://trends.google.com/trending/rss?geo=IN"),
    fetchText("https://trends.google.com/trending/rss?geo=US"),
  ]);
  const out = [];
  try {
    for (const a of ((JSON.parse(wiki || "{}").items || [{}])[0].articles || []).slice(0, 80)) {
      if (SKIP_WIKI.test(a.article || "")) continue;
      out.push({ topic: a.article.replace(/_/g, " "), source: "Wikipedia most viewed", traffic: String(a.views || ""),
        url: `https://en.wikipedia.org/wiki/${encodeURIComponent(a.article)}` });
    }
  } catch { /* source down */ }
  return out.concat(rssTitles(sci, "Google News Science"), rssTitles(gtIN, "Google Trends IN"), rssTitles(gtUS, "Google Trends US"));
}
function rank(items, keywords) {
  const kw = (keywords || []).map((k) => String(k).toLowerCase()).filter(Boolean);
  const score = (it) => {
    const t = key(it.topic);
    let s = kw.reduce((n, k) => n + (t.includes(k) ? 3 : 0), 0);
    if (/Science/.test(it.source)) s += 2;                 // science news fits a fact channel best
    if (/Wikipedia/.test(it.source)) s += 1;
    return s;
  };
  return items.map((it, i) => ({ it, s: score(it), i })).sort((a, b) => b.s - a.s || a.i - b.i).map((x) => x.it);
}

// pure: picks n topics not yet seen
function choose({ pool = [], live = [], raw = [], keywords = [], seen = new Set(), n = 6, nextId = 200 }) {
  const out = [];
  const take = (it, why) => {
    const k = key(it.topic);
    if (!k || k.length < 3 || seen.has(k) || UNSAFE.test(`${it.topic} ${it.why || ""}`)) return;
    seen.add(k);
    out.push({ id: nextId + out.length, topic: String(it.topic).slice(0, 120), why: it.why || why, angle: it.angle || "",
      source: it.source || "", traffic: it.traffic || "", url: it.url || "" });
  };
  for (const it of pool) { if (out.length >= n) break; take(it, "curated by today's radar"); }
  for (const it of rank(live, keywords)) { if (out.length >= n) break; take(it, `trending now on ${it.source}`); }
  for (const it of raw) { if (out.length >= n) break; take(it, `trending today on ${it.source || "the web"}`); }
  return out;
}

async function latestDay() {
  const f = await getFile("data/trends/index.json");
  const idx = f ? JSON.parse(f.content) : { days: [] };
  return (idx.days || [])[0] || null;
}

async function shuffle({ n = 6, fetchText } = {}) {
  const day = (await latestDay()) || todayIST();
  const path = `data/trends/${day}.json`;
  const f = await getFile(path);
  const data = f ? JSON.parse(f.content) : { date: day, topics: [] };
  const sf = await getFile("data/trends/shown.json");
  const shown = sf ? JSON.parse(sf.content) : { topics: [] };
  const seen = new Set((shown.topics || []).map(key));
  for (const t of data.topics || []) seen.add(key(t.topic));
  for (const s of data.shuffles || []) for (const t of s.topics || []) seen.add(key(t.topic));
  const used = new Set([...seen]);
  const poolLeft = (data.pool || []).filter((t) => !used.has(key(t.topic)));
  const live = poolLeft.length >= n ? [] : await liveItems(fetchText);
  const nextId = 200 + (data.shuffles || []).reduce((m, s) => m + (s.topics || []).length, 0);
  const topics = choose({ pool: poolLeft, live, raw: data.raw || [], keywords: data.keywords || [], seen, n, nextId });
  const at = new Date(Date.now() + 5.5 * 3600e3).toISOString().slice(0, 16);
  if (topics.length) {
    data.shuffles = [...(data.shuffles || []), { at, topics }].slice(-20);
    await putFile(path, JSON.stringify(data, null, 1), `Trending shuffle ${day} (+${topics.length} topics)`, f && f.sha);
    shown.topics = [...(shown.topics || []), ...topics.map((t) => t.topic)].slice(-300);
    shown.updated = at;
    await putFile("data/trends/shown.json", JSON.stringify(shown, null, 1), "Trending shuffle: shown topics", sf && sf.sha);
  }
  return { date: day, at, topics, from_pool: Math.min(poolLeft.length, topics.length), live_checked: live.length };
}

// find a topic by day + id in the list, the pool or any shuffle (Telegram ts/tl buttons)
function findTopic(data, id) {
  const all = [...(data.topics || []), ...(data.pool || []), ...((data.shuffles || []).flatMap((s) => s.topics || []))];
  return all.find((x) => Number(x.id) === Number(id)) || null;
}

module.exports = { shuffle, choose, rank, liveItems, rssTitles, findTopic, UNSAFE, key };
