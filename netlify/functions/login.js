// POST /api/login {password} -> sets the signed HttpOnly session cookie. DELETE /api/login -> logout. GET -> {authed}
const { json, makeSession, cookieHeader, checkPassword, validSession, sameOrigin } = require("../lib/github");

exports.handler = async (event) => {
  if (event.httpMethod === "GET") return json(200, { authed: validSession(event) });
  if (event.httpMethod === "DELETE") return json(200, { ok: true }, { "Set-Cookie": cookieHeader("", 0) });
  if (event.httpMethod !== "POST") return json(405, { error: "Method not allowed" });
  if (!sameOrigin(event)) return json(403, { error: "Bad origin" });
  if (!process.env.ADMIN_PASSWORD) return json(500, { error: "Set ADMIN_PASSWORD in Netlify env vars" });
  let pw = "";
  try {   // fix-8: Netlify may hand the body over base64-encoded
    const raw = event.isBase64Encoded ? Buffer.from(event.body || "", "base64").toString("utf8") : (event.body || "{}");
    pw = String(JSON.parse(raw || "{}").password || "");
  } catch { /* empty */ }
  if (!checkPassword(pw)) {
    await new Promise((r) => setTimeout(r, 800)); // slow down guessing
    return json(401, { error: "Wrong password" });
  }
  const s = makeSession();
  return json(200, { ok: true }, { "Set-Cookie": cookieHeader(s.value, s.maxAge) });
};
