// Shared helpers for the Netlify Functions: signed-session auth + GitHub REST calls.
// Nothing secret ever reaches the browser: the password is checked here, the browser only gets an HttpOnly,
// Secure, SameSite=Strict cookie holding "<expiry>.<nonce>.<HMAC-SHA256>" signed with SESSION_SECRET.
const crypto = require("crypto");

const REPO = process.env.GITHUB_REPO; // e.g. "NitheshT/ai-shorts-generator"
const BRANCH = process.env.GITHUB_BRANCH || "main";
const TOKEN = process.env.GITHUB_TOKEN || process.env.GH_PAT;
const COOKIE = "nv_session";
const SESSION_HOURS = Number(process.env.SESSION_HOURS || 12);

function json(statusCode, body, headers = {}) {
  return {
    statusCode,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store", ...headers },
    body: JSON.stringify(body),
  };
}

function sha(s) {
  return crypto.createHash("sha256").update(String(s || "")).digest();
}

function secret() {
  // SESSION_SECRET recommended; fallback derives a server-only key (rotating ADMIN_PASSWORD logs everyone out)
  return process.env.SESSION_SECRET || crypto.createHash("sha256")
    .update("nv-session|" + (process.env.ADMIN_PASSWORD || "") + "|" + (TOKEN || "")).digest("hex");
}

function sign(payload) {
  return crypto.createHmac("sha256", secret()).update(payload).digest("base64url");
}

function makeSession() {
  const exp = Date.now() + SESSION_HOURS * 3600 * 1000;
  const nonce = crypto.randomBytes(12).toString("base64url");
  const payload = `${exp}.${nonce}`;
  return { value: `${payload}.${sign(payload)}`, maxAge: SESSION_HOURS * 3600 };
}

function cookieHeader(value, maxAge) {
  return `${COOKIE}=${value}; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=${maxAge}`;
}

function readCookie(event) {
  const raw = (event.headers && (event.headers.cookie || event.headers.Cookie)) || "";
  const m = raw.split(/;\s*/).find((c) => c.startsWith(COOKIE + "="));
  return m ? m.slice(COOKIE.length + 1) : "";
}

function validSession(event) {
  const v = readCookie(event);
  const parts = v.split(".");
  if (parts.length !== 3) return false;
  const [exp, nonce, mac] = parts;
  const want = sign(`${exp}.${nonce}`);
  const a = Buffer.from(mac), b = Buffer.from(want);
  if (a.length !== b.length || !crypto.timingSafeEqual(a, b)) return false;
  return Number(exp) > Date.now();
}

function checkPassword(pw) {
  const expected = process.env.ADMIN_PASSWORD;
  if (!expected) return false;
  return crypto.timingSafeEqual(sha(pw), sha(expected));
}

function sameOrigin(event) {
  // CSRF defence in depth (cookie is SameSite=Strict already): state-changing calls must come from our origin
  if (event.httpMethod === "GET") return true;
  const origin = event.headers.origin || event.headers.Origin;
  const host = event.headers.host || event.headers.Host;
  if (!origin) return true;
  try { return new URL(origin).host === host; } catch { return false; }
}

function guard(event) {
  if (!REPO || !TOKEN) return json(500, { error: "Server not configured: set GITHUB_REPO and GITHUB_TOKEN in Netlify env vars" });
  if (!process.env.ADMIN_PASSWORD) return json(500, { error: "Set ADMIN_PASSWORD in Netlify env vars" });
  if (!validSession(event)) return json(401, { error: "Not logged in" });
  if (!sameOrigin(event)) return json(403, { error: "Bad origin" });
  return null;
}

async function gh(path, opts = {}) {
  const res = await fetch(path.startsWith("http") ? path : `https://api.github.com${path}`, {
    redirect: opts.redirect || "follow",
    ...opts,
    headers: {
      Authorization: `Bearer ${TOKEN}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "ai-shorts-generator-netlify",
      ...(opts.body ? { "Content-Type": "application/json" } : {}),
      ...(opts.headers || {}),
    },
  });
  if (opts.raw) return res;
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = { raw: text }; }
  if (!res.ok) {
    const err = new Error(`GitHub ${res.status}: ${(data && data.message) || text}`);
    err.status = res.status;
    throw err;
  }
  return data;
}

async function getFile(path) {
  try {
    const d = await gh(`/repos/${REPO}/contents/${path}?ref=${encodeURIComponent(BRANCH)}`);
    return { sha: d.sha, content: Buffer.from(d.content, "base64").toString("utf8") };
  } catch (e) {
    if (e.status === 404) return null;
    throw e;
  }
}

async function getJson(path, fallback = null) {
  const f = await getFile(path);
  if (!f) return fallback;
  try { return JSON.parse(f.content); } catch { return fallback; }
}

// Data/config commits never need a site rebuild: "[skip netlify]" stops the build before it starts
// (a production deploy costs 15 Netlify credits; the Free plan has 300/month).
const SKIP = " [skip netlify]";

async function putFile(path, content, message, sha) {
  if (!/\[skip netlify\]/.test(message)) message += SKIP;
  return gh(`/repos/${REPO}/contents/${path}`, {
    method: "PUT",
    body: JSON.stringify({ message, content: Buffer.from(content, "utf8").toString("base64"), branch: BRANCH, ...(sha ? { sha } : {}) }),
  });
}

// fix-9: delete a file (sheet images when a preset is deleted); a missing file is fine
async function delFile(path, message) {
  const old = await gh(`/repos/${REPO}/contents/${path}?ref=${encodeURIComponent(BRANCH)}`).catch((e) => { if (e.status === 404) return null; throw e; });
  if (!old || !old.sha) return false;
  if (!/\[skip netlify\]/.test(message)) message += SKIP;
  await gh(`/repos/${REPO}/contents/${path}`, { method: "DELETE", body: JSON.stringify({ message, sha: old.sha, branch: BRANCH }) });
  return true;
}

async function dispatch(workflow, inputs) {
  return gh(`/repos/${REPO}/actions/workflows/${workflow}/dispatches`, {
    method: "POST", body: JSON.stringify({ ref: BRANCH, inputs }),
  });
}

// Must match shortsgen.config.slugify in Python
function slugify(text, maxLen = 60) {
  let s = String(text).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  s = s.slice(0, maxLen).replace(/-+$/g, "");
  return s || "default";
}

const clean = (v, n = 200) => String(v == null ? "" : v).replace(/[\u0000-\u001f]/g, " ").trim().slice(0, n);

module.exports = { REPO, BRANCH, json, guard, gh, getFile, getJson, putFile, delFile, dispatch, slugify, clean,
  makeSession, cookieHeader, checkPassword, validSession, sameOrigin };
