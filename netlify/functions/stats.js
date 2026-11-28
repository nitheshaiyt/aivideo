// GET /api/stats -> views/likes/top topics per niche, health, quota ledger, learned posting hours, maintenance log
const { REPO, BRANCH, json, guard, gh, getJson } = require("../lib/github");

async function quotaUsed(day) {
  // one ledger file per workflow run: data/quota/<pacific-day>/<run>.json
  let files = [];
  try { files = await gh(`/repos/${REPO}/contents/data/quota/${day}?ref=${encodeURIComponent(BRANCH)}`); } catch { return 0; }
  const ls = await Promise.all((files || []).filter((f) => f.name.endsWith(".json")).slice(0, 60)
    .map((f) => getJson(`data/quota/${day}/${f.name}`, { used: 0 })));
  return ls.reduce((a, l) => a + Number(l.used || 0), 0);
}

function pacificDay() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/Los_Angeles" }).format(new Date());
}

exports.handler = async (event) => {
  const denied = guard(event);
  if (denied) return denied;
  try {
    const [stats, health, best, maint, quota] = await Promise.all([
      getJson("data/analytics/stats.json", {}), getJson("data/analytics/health.json", {}),
      getJson("data/analytics/best_times.json", {}), getJson("data/analytics/maintenance.json", {}),
      quotaUsed(pacificDay()),
    ]);
    return json(200, { stats, health, best, maintenance: maint, quota: { day: pacificDay(), used: quota, limit: 10000 } },
      { "Cache-Control": "private, max-age=120" });   // browser reuses it for 2 min: fewer function calls
  } catch (e) {
    return json(502, { error: e.message });
  }
};
