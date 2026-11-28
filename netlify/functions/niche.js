// GET  /api/niche  -> current niche + recent videos for it
// POST /api/niche  {niche, description, categories[], theme?, visual_mode?} -> commits config/niche.json
const { REPO, BRANCH, json, guard, gh, getFile, putFile, slugify } = require("../lib/github");

const IST_OFFSET_MS = 5.5 * 3600 * 1000;
function nowIst() {
  return new Date(Date.now() + IST_OFFSET_MS).toISOString().replace(/\.\d+Z$/, "+05:30");
}

exports.handler = async (event) => {
  const denied = guard(event);
  if (denied) return denied;
  try {
    if (event.httpMethod === "GET") {
      const file = await getFile("config/niche.json");
      const niche = file ? JSON.parse(file.content) : null;
      let history = { count: 0, recent: [] };
      if (niche && niche.niche) {
        const h = await getFile(`data/history/${slugify(niche.niche)}.json`);
        if (h) {
          const data = JSON.parse(h.content);
          const vids = data.videos || [];
          history = { count: vids.length, recent: vids.slice(-15).reverse() };
        }
      }
      let themes = [];
      try {
        const list = await gh(`/repos/${REPO}/contents/themes?ref=${encodeURIComponent(BRANCH)}`);
        themes = (Array.isArray(list) ? list : []).filter((f) => f.name.endsWith(".json")).map((f) => f.name.replace(/\.json$/, ""));
      } catch (e) { themes = ["flat-cartoon", "neon-space", "vintage-history"]; }
      return json(200, { repo: REPO, niche, history, themes });
    }
    if (event.httpMethod === "POST") {
      const body = JSON.parse(event.body || "{}");
      const name = String(body.niche || "").trim();
      if (!name || name.length > 120) return json(400, { error: "Niche is required (max 120 chars)" });
      let categories = body.categories || [];
      if (typeof categories === "string") categories = categories.split(/[,\n]/);
      categories = categories.map((c) => String(c).trim()).filter(Boolean).slice(0, 30);
      const data = {
        niche: name,
        description: String(body.description || "").trim().slice(0, 600),
        categories,
        category_mode: "rotate",
        language: String(body.language || "English"),
        updated_at: nowIst(),
      };
      const existing = await getFile("config/niche.json");
      const prev = existing ? JSON.parse(existing.content) : {};
      const theme = body.theme === undefined ? prev.theme : String(body.theme || "").replace(/[^a-z0-9_-]/gi, "").slice(0, 60);
      const mode = body.visual_mode === undefined ? prev.visual_mode : String(body.visual_mode || "");
      if (theme) data.theme = theme;
      if (mode === "animated" || mode === "images") data.visual_mode = mode;
      await putFile("config/niche.json", JSON.stringify(data, null, 2) + "\n",
        `chore(niche): set niche to "${name}" [skip ci]`, existing && existing.sha);
      return json(200, { ok: true, niche: data });
    }
    return json(405, { error: "Method not allowed" });
  } catch (e) {
    return json(e.status && e.status < 500 ? 502 : 500, { error: e.message });
  }
};
