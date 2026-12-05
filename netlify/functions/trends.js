// GET /api/trends -> the trending-topic radar lists of the last days (data/trends/index.json + data/trends/DATE.json)
// Creating a video from a topic uses POST /api/generate (the manual flow) with that topic.
const { json, guard, getJson } = require("../lib/github");

exports.handler = async (event) => {
  const denied = guard(event);
  if (denied) return denied;
  if (event.httpMethod !== "GET") return json(405, { error: "Method not allowed" });
  const idx = await getJson("data/trends/index.json", { days: [] });
  const days = (idx.days || []).slice(0, 7);
  const out = [];
  for (const d of days) {
    const j = await getJson(`data/trends/${d}.json`, null);
    if (j) out.push({ date: j.date || d, at: j.at, niche: j.niche, topics: j.topics || [] });
  }
  const best = await getJson("data/analytics/posting_times.json", null);
  return json(200, { days: out, updated: idx.updated || null, posting_times: best });
};
