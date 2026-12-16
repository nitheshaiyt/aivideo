// GET /api/config?file=niches|calendar|animation  -> JSON;  PUT /api/config?file=... {data} -> commit
// fix-12: animation = config/animation.json (Animation quality toggles; cleaned by lib/anim.cleanConfig)
const { json, guard, getFile, putFile } = require("../lib/github");
const { cleanConfig, DEFAULTS: ANIM_DEFAULTS } = require("../lib/anim");

const FILES = { niches: "config/niches.json", calendar: "config/calendar.json", animation: "config/animation.json" };

function validate(kind, d) {
  if (kind === "niches") {
    for (const m of ["short", "long"]) {
      if (!Array.isArray(d[m])) return `${m} must be a list`;
      for (const n of d[m]) {
        if (!n || typeof n.niche !== "string" || !n.niche.trim()) return "every niche needs a name";
        if (n.duration && !/^\s*\d+(\.\d+)?\s*(h|hours?|d|days?|w|weeks?|m|months?)?\s*$/i.test(String(n.duration)))
          return `bad duration "${n.duration}" (use 3d, 7 days, 14w)`;
      }
    }
  }
  if (kind === "calendar" && !Array.isArray(d.entries)) return "entries must be a list";
  return null;
}

exports.handler = async (event) => {
  const denied = guard(event);
  if (denied) return denied;
  const kind = (event.queryStringParameters || {}).file;
  const path = FILES[kind];
  if (!path) return json(400, { error: "file must be niches, calendar or animation" });
  try {
    const f = await getFile(path);
    if (event.httpMethod === "GET") {
      if (kind === "animation") return json(200, { data: cleanConfig(f ? JSON.parse(f.content) : ANIM_DEFAULTS) });
      const empty = kind === "niches" ? { short: [], long: [] } : { entries: [] };
      return json(200, { data: f ? JSON.parse(f.content) : empty });
    }
    if (event.httpMethod === "PUT") {
      const body = JSON.parse(event.body || "{}");
      const err = validate(kind, body.data || {});
      if (err) return json(400, { error: err });
      const data = kind === "animation" ? cleanConfig(body.data) : body.data;
      const text = JSON.stringify(data, null, 2);
      if (text.length > 200000) return json(400, { error: "too large" });
      await putFile(path, text + "\n", `chore(${kind}): update from dashboard [skip ci]`, f && f.sha);
      return json(200, { ok: true });
    }
    return json(405, { error: "Method not allowed" });
  } catch (e) {
    return json(502, { error: e.message });
  }
};
