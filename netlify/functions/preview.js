// GET /api/preview?f=data/previews/<id>.jpg -> the small dashboard thumbnail (committed by the workflows).
// Only files under data/previews/ are served; the dashboard session cookie is required (guard).
const { guard, gh, REPO, BRANCH } = require("../lib/github");

exports.handler = async (event) => {
  const denied = guard(event);
  if (denied) return denied;
  const q = event.queryStringParameters || {};
  if (q.asset) {                           // older approvals: the thumbnail.png release asset (proxied, same-origin)
    const id = String(q.asset).replace(/\D/g, "");
    try {
      const res = await gh(`/repos/${REPO}/releases/assets/${id}`, { raw: true, redirect: "manual",
        headers: { Accept: "application/octet-stream" } });
      const loc = res.headers.get("location");
      const r2 = loc ? await fetch(loc) : res;
      if (!r2.ok) return { statusCode: 404, body: "thumbnail not found" };
      const b = Buffer.from(await r2.arrayBuffer());
      return { statusCode: 200, headers: { "Content-Type": "image/png", "Cache-Control": "private, max-age=86400" },
        body: b.toString("base64"), isBase64Encoded: true };
    } catch (e) {
      return { statusCode: 502, body: e.message };
    }
  }
  const f = String(q.f || "");
  if (!/^data\/previews\/[A-Za-z0-9_-]+\.jpe?g$/.test(f)) return { statusCode: 400, body: "bad preview path" };
  try {
    const res = await gh(`/repos/${REPO}/contents/${f}?ref=${BRANCH}`, { raw: true, headers: { Accept: "application/vnd.github.raw" } });
    if (!res.ok) return { statusCode: res.status === 404 ? 404 : 502, body: "preview not found" };
    const buf = Buffer.from(await res.arrayBuffer());
    return { statusCode: 200, headers: { "Content-Type": "image/jpeg", "Cache-Control": "private, max-age=86400" },
      body: buf.toString("base64"), isBase64Encoded: true };
  } catch (e) {
    return { statusCode: 502, body: e.message };
  }
};
