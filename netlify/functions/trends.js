// GET  /api/trends                 -> the trending-topic radar lists of the last days (data/trends/index.json + DATE.json)
// POST /api/trends {action:"shuffle"} -> fix-8: a fresh, different set of topics (no GitHub Actions run, see lib/shuffle.js)
// Creating a video from a topic uses POST /api/generate (the manual flow) with that topic.
const { json, guard, getJson } = require("../lib/github");
const { shuffle } = require("../lib/shuffle");

exports.handler = async (event) => {
  const denied = guard(event);
  if (denied) return denied;
  if (event.httpMethod === "POST") {
    let b = {};
    try { b = JSON.parse(event.body || "{}"); } catch { return json(400, { error: "bad json" }); }
    if (b.action !== "shuffle") return json(400, { error: "unknown action" });
    try {
      const r = await shuffle({ n: Math.max(3, Math.min(10, Number(b.n) || 6)) });
      if (!r.topics.length) return json(200, { ...r, note: "No new safe topics right now - try again later." });
      return json(200, r);
    } catch (e) { return json(502, { error: `Shuffle failed: ${e.message}` }); }
  }
  if (event.httpMethod !== "GET") return json(405, { error: "Method not allowed" });
  const idx = await getJson("data/trends/index.json", { days: [] });
  const days = (idx.days || []).slice(0, 7);
  const out = [];
  for (const d of days) {
    const j = await getJson(`data/trends/${d}.json`, null);
    if (j) out.push({ date: j.date || d, at: j.at, niche: j.niche, topics: j.topics || [], shuffles: (j.shuffles || []).slice(-3) });
  }
  const best = await getJson("data/analytics/posting_times.json", null);
  return json(200, { days: out, updated: idx.updated || null, posting_times: best });
};
