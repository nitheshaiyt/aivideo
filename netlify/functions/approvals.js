// GET  /api/approvals                    -> videos waiting for "Approve & post" (private draft releases)
// GET  /api/approvals?download=<asset>   -> 302 to a short-lived signed download URL
// POST /api/approvals {id, action: "approve"|"reject", publish_at?} -> dispatches approve.yml
const { REPO, json, guard, gh, dispatch, clean } = require("../lib/github");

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
      const rels = await gh(`/repos/${REPO}/releases?per_page=100`);
      const items = (rels || []).filter((r) => r.draft && String(r.name || "").startsWith("store:")).map((r) => {
        let meta = {};
        try { meta = JSON.parse(r.body || "{}"); } catch { /* empty */ }
        const [, kind, id] = r.name.split(":");
        return { id, kind, title: meta.title, mode: meta.mode, duration: meta.duration, niche: meta.niche,
          created: meta.created, publish_at: meta.publish_at, description: meta.meta && meta.meta.description,
          assets: (r.assets || []).map((a) => ({ id: a.id, name: a.name, size: a.size })) };
      });
      return json(200, { approvals: items.filter((x) => x.kind === "approval"), clips: items.filter((x) => x.kind === "clip"),
        followups: items.filter((x) => x.kind === "followup") });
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
