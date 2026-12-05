// GET  /api/approvals                    -> videos waiting for "Approve & post" (private draft releases)
// GET  /api/approvals?download=<asset>   -> 302 to a short-lived signed download URL
// POST /api/approvals {id, action: "approve"|"reject", publish_at?} -> dispatches approve.yml
const { REPO, json, guard, gh, getJson, dispatch, clean } = require("../lib/github");

exports.handler = async (event) => {
  const denied = guard(event);
  if (denied) return denied;
  try {
    if (event.httpMethod === "GET") {
      const q = event.queryStringParameters || {};
      if (q.download) {
        const id = String(q.download).replace(/\D/g, "");
        const res = await gh(`/repos/${REPO}/releases/assets/${id}`, {
          raw: true, redirect: "manual", headers: { Accept: "application/octet-stream" } });
        const loc = res.headers.get("location");
        if (!loc) return json(502, { error: `GitHub ${res.status}: no download URL` });
        return { statusCode: 302, headers: { Location: loc, "Cache-Control": "no-store" }, body: "" };
      }
      // Source 1: draft releases (need a token with push access = Contents: Read and write; drafts are invisible
      // otherwise and GitHub returns an empty list instead of an error - the old root cause of "Nothing waiting").
      // Source 2: data/store/index.json, committed by every run that parks a video (works with Contents: Read).
      const diag = { drafts_visible: null, token_push: null, source: [] };
      let rels = [];
      try {
        for (let page = 1; page <= 3; page++) {
          const batch = await gh(`/repos/${REPO}/releases?per_page=100&page=${page}`);
          rels = rels.concat(batch || []);
          if (!batch || batch.length < 100) break;
        }
        diag.source.push("releases");
      } catch (e) { diag.releases_error = e.message; }
      try {
        const repo = await gh(`/repos/${REPO}`);
        diag.token_push = !!(repo.permissions && (repo.permissions.push || repo.permissions.admin));
      } catch (e) { /* fine-grained tokens may not expose permissions */ }
      const byKey = new Map();
      for (const r of rels.filter((r) => r.draft && String(r.name || "").startsWith("store:"))) {
        let meta = {};
        try { meta = JSON.parse(r.body || "{}"); } catch { /* body unreadable: still list it */ }
        const parts = String(r.name).split(":");
        const kind = parts[1], id = parts.slice(2).join(":");
        byKey.set(`${kind}:${id}`, { id, kind, title: meta.title || (meta.meta && meta.meta.plain_title) || id, mode: meta.mode,
          duration: meta.duration, niche: meta.niche, created: meta.created || r.created_at, publish_at: meta.publish_at,
          description: meta.meta && meta.meta.description, run_url: meta.run_url, release_id: r.id,
          preview: meta.preview, style: meta.style,
          assets: (r.assets || []).map((a) => ({ id: a.id, name: a.name, size: a.size })) });
      }
      diag.drafts_visible = byKey.size;
      try {
        const idx = await getJson("data/store/index.json", { items: [] });
        for (const x of (idx && idx.items) || []) {
          const k = `${x.kind}:${x.id}`;
          // a token that CAN see drafts and does not find it -> already posted/rejected (stale index line)
          const stale = diag.token_push === true && diag.source.includes("releases");
          if (byKey.has(k)) {                        // release body unreadable -> fill the gaps from the index
            const cur = byKey.get(k);
            for (const f of ["title", "mode", "duration", "niche", "created", "publish_at", "description", "run_url", "preview", "style"]) {
              if ((cur[f] == null || cur[f] === cur.id) && x[f] != null) cur[f] = x[f];
            }
          } else if (!stale) byKey.set(k, { ...x, from_index: true });
        }
        diag.source.push("index");
      } catch (e) { diag.index_error = e.message; }
      if (diag.token_push === false) {
        diag.warning = "The Netlify GITHUB_TOKEN has no write access, so GitHub hides draft releases from it: set the " +
          "fine-grained token's permission Contents: Read and write (Actions: Read and write too). Downloads need it.";
      }
      const items = [...byKey.values()].sort((a, b) => String(b.created || "").localeCompare(String(a.created || "")));
      return json(200, { approvals: items.filter((x) => x.kind === "approval"), clips: items.filter((x) => x.kind === "clip"),
        headsups: items.filter((x) => x.kind === "headsup"), followups: items.filter((x) => x.kind === "followup"), diag });
    }
    if (event.httpMethod === "POST") {
      const b = JSON.parse(event.body || "{}");
      const id = clean(b.id, 80).replace(/[^A-Za-z0-9_-]/g, "");
      if (!id) return json(400, { error: "id required" });
      const action = b.action === "reject" ? "reject" : "approve";
      const at = clean(b.publish_at, 40);
      if (at && isNaN(Date.parse(at))) return json(400, { error: "publish_at must be an ISO date" });
      await dispatch("approve.yml", { id, action, publish_at: at });
      return json(200, { ok: true, id, action });
    }
    return json(405, { error: "Method not allowed" });
  } catch (e) {
    return json(502, { error: e.message });
  }
};
