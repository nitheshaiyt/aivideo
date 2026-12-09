// node tests/js/shuffle.test.js  - fix-8 Trending Shuffle (GitHub + web mocked). Exit code 0 = pass.
const assert = require("assert");
const path = require("path");
const ghPath = require.resolve(path.join(__dirname, "../../netlify/lib/github.js"));
const files = {
  "data/trends/index.json": JSON.stringify({ days: ["2026-12-09"] }),
  "data/trends/2026-12-09.json": JSON.stringify({ date: "2026-12-09", keywords: ["space", "ocean", "animals"],
    topics: [{ id: 1, topic: "Comet Atlas" }],
    pool: [{ id: 100, topic: "Deep sea anglerfish", why: "new footage" }, { id: 101, topic: "Comet Atlas" }],
    raw: [{ topic: "Ancient Roman concrete", source: "Wikipedia most viewed" }] }),
};
const puts = [];
require.cache[ghPath] = { id: ghPath, filename: ghPath, loaded: true, exports: {
  getFile: async (p) => (files[p] ? { sha: "sha-" + p, content: files[p] } : null),
  putFile: async (p, c, m, sha) => { puts.push({ p, m, sha }); files[p] = c; return {}; },
} };
const S = require("../../netlify/lib/shuffle.js");

(async () => {
  // pure chooser: no repeats, unsafe words dropped, niche keywords rank first
  const seen = new Set([S.key("Comet Atlas")]);
  const out = S.choose({ pool: [{ topic: "Comet Atlas" }], live: [
    { topic: "Celebrity divorce shocks fans", source: "Google Trends US" },
    { topic: "Football final score", source: "Google Trends IN" },
    { topic: "Mars rover finds space rock", source: "Google News Science" },
    { topic: "Ocean animals glow", source: "Wikipedia most viewed" }], keywords: ["space", "ocean"], seen, n: 3 });
  assert.deepStrictEqual(out.map((t) => t.topic), ["Mars rover finds space rock", "Ocean animals glow"]);

  // RSS parsing strips the publisher
  const rss = "<rss><item><title><![CDATA[Whales sing in new dialect - BBC]]></title><link>https://x</link></item></rss>";
  assert.strictEqual(S.rssTitles(rss, "Google News Science")[0].topic, "Whales sing in new dialect");

  // full shuffle: pool first (minus already-listed), then live, then raw; stored; second call never repeats
  const fakeWeb = async (url) => url.includes("wikimedia") ? JSON.stringify({ items: [{ articles: [
    { article: "Main_Page", views: 9 }, { article: "Blue_whale", views: 5 }, { article: "Space_elevator", views: 4 }] }] })
    : url.includes("SCIENCE") ? "<item><title>Octopus can dream - Nature</title><link>u</link></item>" : "";
  const r1 = await S.shuffle({ n: 4, fetchText: fakeWeb });
  assert.strictEqual(r1.topics[0].topic, "Deep sea anglerfish");
  assert.ok(!r1.topics.some((t) => t.topic === "Comet Atlas" || t.topic === "Main Page"));
  assert.strictEqual(new Set(r1.topics.map((t) => t.id)).size, r1.topics.length);
  assert.ok(r1.topics.every((t) => t.id >= 200));
  const r2 = await S.shuffle({ n: 4, fetchText: fakeWeb });
  const k1 = new Set(r1.topics.map((t) => S.key(t.topic)));
  assert.ok(r2.topics.every((t) => !k1.has(S.key(t.topic))), "second shuffle repeated a topic");
  const day = JSON.parse(files["data/trends/2026-12-09.json"]);
  assert.strictEqual(day.shuffles.length, r2.topics.length ? 2 : 1);
  assert.strictEqual(S.findTopic(day, r1.topics[1].id).topic, r1.topics[1].topic);
  assert.ok(puts.filter((p) => p.p.endsWith("12-09.json")).every((p) => p.sha), "updates must pass the file sha");
  console.log("shuffle tests ok", r1.topics.map((t) => t.topic), r2.topics.map((t) => t.topic));
})().catch((e) => { console.error(e); process.exit(1); });
