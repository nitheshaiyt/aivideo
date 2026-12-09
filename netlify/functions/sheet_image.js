// GET /api/sheet_image?p=data/control/sheets/<id>-1.png -> the preset's reference image (thumbnails in the Presets list).
// Only files under data/control/sheets/ are served; the session cookie guards it like every other function.
const { json, guard, gh, REPO, BRANCH } = require("../lib/github");

const OK = /^data\/control\/sheets\/[a-z0-9-]+-\d\.(png|jpg|webp)$/;
const TYPES = { png: "image/png", jpg: "image/jpeg", webp: "image/webp" };

exports.handler = async (event) => {
  const denied = guard(event);
  if (denied) return denied;
  const p = String((event.queryStringParameters || {}).p || "");
  if (!OK.test(p)) return json(400, { error: "Bad image path" });
  try {
    const url = `/repos/${REPO}/contents/${p}?ref=${encodeURIComponent(BRANCH)}`;
    let b64 = "";
    try { b64 = String((await gh(url)).content || "").replace(/\n/g, ""); } catch (e) { if (e.status !== 403) throw e; }
    if (!b64) {                                    // files over 1 MB come back without content: ask for the raw bytes
      const res = await gh(url, { raw: true, headers: { Accept: "application/vnd.github.raw+json" } });
      if (!res.ok) return json(res.status === 404 ? 404 : 502, { error: `GitHub ${res.status}` });
      b64 = Buffer.from(await res.arrayBuffer()).toString("base64");
    }
    return { statusCode: 200, isBase64Encoded: true, body: b64,
      headers: { "Content-Type": TYPES[p.split(".").pop()], "Cache-Control": "private, max-age=600" } };
  } catch (e) {
    return json(e.status === 404 ? 404 : 502, { error: e.message });
  }
};
