// Dashboard client. No secrets here: every call relies on the HttpOnly session cookie set by /api/login.
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtN = (n) => Number(n || 0).toLocaleString("en-IN");

// fix-8 login race: the page used to (a) turn ANY 401 into "Please log in" - including the login POST's own reply -
// and (b) let the slow cold-start GET /api/login that was started on page load (before the cookie existed) arrive
// AFTER a successful login and switch back to the login page. Now every auth decision carries a sequence number,
// stale answers are ignored, and a 401 while loading panels is re-checked before the login page is shown.
let AUTH_SEQ = 0, AUTHED = false, RECHECK = null;
async function api(path, opts = {}) {
  const { auth = true, ...fopts } = opts;
  const go = () => fetch(`/api/${path}`, { credentials: "same-origin", ...fopts,
    headers: { ...(fopts.body ? { "Content-Type": "application/json" } : {}), ...(fopts.headers || {}) } });
  let res = await go();
  if (res.status === 401 && auth && AUTHED) {       // just logged in: give the new cookie / a cold function one more try
    await new Promise((r) => setTimeout(r, 600));
    res = await go();
  }
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && auth) { sessionLost(); throw new Error("Session expired - please log in again"); }
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}
const msg = (el, text, ok = true) => { el.textContent = text; el.className = "msg " + (ok ? "ok" : "err"); };

async function authState(tries = 3) {      // GET /api/login with retries: a cold start / network blip is NOT "logged out"
  for (let i = 0; i < tries; i++) {
    try {
      const r = await fetch("/api/login", { credentials: "same-origin", cache: "no-store" });
      if (r.ok) return !!(await r.json()).authed;
    } catch { /* retry */ }
    await new Promise((r) => setTimeout(r, 700 * (i + 1)));
  }
  return null;                              // unknown
}
function sessionLost() {                    // one re-check for all panels that got a 401 at the same time
  if (RECHECK) return RECHECK;
  const seq = AUTH_SEQ;
  RECHECK = authState(2).then((ok) => {
    RECHECK = null;
    if (seq !== AUTH_SEQ) return;           // a login/logout happened meanwhile
    if (ok === false) { AUTHED = false; showLogin("Your session expired - please log in again."); }
  });
  return RECHECK;
}
function showLogin(note = "") {
  $("#login").hidden = false; $("#app").hidden = true; $("#nav").hidden = true;
  const m = $("#loginMsg"); if (note) msg(m, note, false); else { m.textContent = ""; m.className = "msg"; }
}
function showApp() {
  const m = $("#loginMsg"); m.textContent = ""; m.className = "msg";
  $("#login").hidden = true; $("#app").hidden = false; $("#nav").hidden = false; loadAll();
}

$("#loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = e.target.querySelector("button"); btn.disabled = true;
  const seq = ++AUTH_SEQ;                   // any older GET /api/login answer is now stale
  msg($("#loginMsg"), "Checking…");
  try {
    await api("login", { method: "POST", body: JSON.stringify({ password: $("#password").value }), auth: false });
    if (seq !== AUTH_SEQ) return;
    $("#password").value = "";
    AUTHED = true;
    showApp();
  } catch (err) {
    if (seq === AUTH_SEQ) msg($("#loginMsg"), err.message === "Wrong password" ? "Wrong password - try again." : err.message, false);
  } finally { btn.disabled = false; }
});
$("#logout").addEventListener("click", async () => {
  ++AUTH_SEQ; AUTHED = false;
  await fetch("/api/login", { method: "DELETE", credentials: "same-origin" }).catch(() => {});
  showLogin();
});

function loadAll() { loadStats(); loadNiche(); loadGlobal(); loadApprovals(); loadControl(); loadCalendar(); loadRuns(); loadTimeline(); loadTrending(); loadBestTimeInfo(); loadAnim(); }

// ---------------- overview
async function loadStats() {
  try {
    const d = await api("stats");
    const s = d.stats || {}, t = s.totals || {};
    $("#kpis").innerHTML = [["Videos", s.count], ["Views", t.views], ["Likes", t.likes], ["Comments", t.comments]]
      .map(([k, v]) => `<div class="kpi"><b>${fmtN(v)}</b><span>${k}</span></div>`).join("") +
      `<div class="kpi"><b>${esc((s.at || "–").slice(0, 16).replace("T", " "))}</b><span>stats updated (IST)</span></div>`;
    const bn = Object.entries(s.by_niche || {}).sort((a, b) => b[1].views - a[1].views);
    $("#byNiche").innerHTML = "<tr><th>Niche</th><th>Videos</th><th>Views</th><th>Likes</th></tr>" +
      (bn.map(([n, x]) => `<tr><td>${esc(n)}</td><td>${x.videos}</td><td>${fmtN(x.views)}</td><td>${fmtN(x.likes)}</td></tr>`).join("") || "<tr><td colspan=4 class=muted>No data yet</td></tr>");
    $("#topVideos").innerHTML = "<tr><th>Video</th><th>Views</th><th>Likes</th></tr>" +
      ((s.top || []).slice(0, 10).map((v) => `<tr><td><a href="https://youtu.be/${esc(v.id)}" target="_blank" rel="noopener">${esc(v.title)}</a><br><small class="muted">${esc(v.niche)} · ${esc(v.format || v.mode)}</small></td><td>${fmtN(v.views)}</td><td>${fmtN(v.likes)}</td></tr>`).join("") || "<tr><td colspan=3 class=muted>No data yet</td></tr>");
    const h = d.health || {};
    $("#healthAt").textContent = h.at ? h.at.slice(0, 16).replace("T", " ") + " IST" : "";
    $("#health").innerHTML = (h.checks || []).map((c) => `<li>${c.ok ? "✅" : "❌"} ${esc(c.name)} <small class="muted">${esc(c.info)}</small></li>`).join("") || "<li class=muted>No health check yet</li>";
    const q = d.quota || { used: 0, limit: 10000 };
    $("#quotaBar").style.width = Math.min(100, (q.used / q.limit) * 100) + "%";
    $("#quotaTxt").textContent = `${fmtN(q.used)} / ${fmtN(q.limit)} units used on ${q.day} (uploads have their own 100/day bucket; a comment or thumbnail = 50)`;
    const bh = (d.best || {}).short || {};
    const hrs = Object.keys(bh);
    $("#bestHours").innerHTML = hrs.length ? hrs.map((k) => `<span style="opacity:${Math.min(1, 0.35 + bh[k] / 2)}">${k}:00 ×${bh[k]}</span>`).join("") : "<span class=muted>Learning… (needs ≥ 6 Shorts older than 24 h)</span>";
  } catch (e) { $("#kpis").innerHTML = `<p class="msg err">${esc(e.message)}</p>`; }
}

// ---------------- manual (+ fix-8: own script, Malayalam mode)
const curLang = () => (document.querySelector("input[name=lang]:checked") || {}).value || "en";
function langUi() {
  const ml = curLang() === "ml";
  if ($("#mlOptions")) $("#mlOptions").hidden = !ml;
  if ($("#mScript")) $("#mScript").placeholder = ml
    ? "നിങ്ങളുടെ മലയാളം സ്ക്രിപ്റ്റ് (ഓപ്ഷണൽ) - a fact script, a story, anything in Malayalam. It is narrated exactly as written. Empty = the app writes fluent Malayalam itself."
    : "Paste your own narration - a fact script, a story, anything. If given it is used exactly as written (light clean-up only): split into scenes, and the title, visuals and thumbnail are made from it. Empty = the app writes the script.";
  document.body.classList.toggle("lang-ml", ml);
}
document.querySelectorAll("input[name=lang]").forEach((r) => r.addEventListener("change", langUi));
if ($("#mScript")) $("#mScript").addEventListener("input", () => {
  const n = $("#mScript").value.trim().length;
  $("#mScriptCount").textContent = n ? `${n.toLocaleString("en-IN")} / 20,000 characters - narrated as written` : "";
});
langUi();
$("#mNicheMode").addEventListener("change", () => {
  const v = $("#mNicheMode").value;
  $("#mPresetWrap").hidden = v !== "preset";
  $("#mCustomWrap").hidden = v !== "custom";
});
$("#manualForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const post = (e.submitter && e.submitter.value) || "verify";
  const nm = $("#mNicheMode").value;
  const body = {
    format: document.querySelector("input[name=format]:checked").value,
    niche_mode: nm, niche: nm === "preset" ? $("#mPreset").value : $("#mCustom").value,
    topic: $("#mTopic").value, seconds: $("#mSeconds").value, style: $("#mStyle").value,
    video_format: $("#mVFormat").value, post, links: $("#mLinks") ? $("#mLinks").value : "",
    script: $("#mScript") ? $("#mScript").value : "", language: curLang(),
    voice: $("#mVoice") ? $("#mVoice").value : "male", captions: $("#mCaptions") ? $("#mCaptions").value : "ml",
    character_sheet: $("#mChar") ? $("#mChar").value : "", style_sheet: $("#mStylePreset") ? $("#mStylePreset").value : "",
    lipsync: $("#mLip") ? $("#mLip").value : "", scene_art: $("#mArt") && $("#mArt").checked ? true : "",   // fix-12
  };
  try {
    const r = await api("generate", { method: "POST", body: JSON.stringify(body) });
    msg($("#manualMsg"), `Started (${r.inputs.mode}${body.language === "ml" ? ", Malayalam" : ""}${body.script.trim() ? ", your script" : ""}, ${post === "direct" ? "direct post" : "verify before post"}). Watch it in Runs below.`);
    setTimeout(loadRuns, 4000);
  } catch (err) { msg($("#manualMsg"), err.message, false); }
});

// ---------------- approvals
function itemCard(x, actions) {
  const mp4 = (x.assets || []).find((a) => a.name.endsWith(".mp4"));
  const png = (x.assets || []).find((a) => a.name.endsWith(".png"));
  const when = x.publish_at ? ` · goes live ${esc(String(x.publish_at).slice(0, 16).replace("T", " "))} IST` : "";
  const thumb = x.preview ? `<img class="thumb" loading="lazy" alt="thumbnail" src="/api/preview?f=${encodeURIComponent(x.preview)}">`
    : (png && png.id ? `<img class="thumb" loading="lazy" alt="thumbnail" src="/api/preview?asset=${png.id}">` : "");
  return `<div class="item${thumb ? " withthumb" : ""}">${thumb}<b>${esc(x.title)}</b>${x.style ? ` <small class="muted">· ${esc(x.style)}</small>` : ""}<br><small class="muted">${esc(x.mode)} · ${Math.round(x.duration || 0)} s · ${esc(x.niche || "")} · ${esc((x.created || "").slice(0, 16).replace("T", " "))}${when}</small>
    <div class="row">${mp4 && mp4.id ? `<a class="btn ghost" href="/api/approvals?download=${mp4.id}">⬇ Video (${(mp4.size / 1e6).toFixed(1)} MB)</a>` : ""}
    ${x.run_url ? `<a class="btn ghost" href="${esc(x.run_url)}" target="_blank" rel="noopener">Run ↗</a>` : ""}
    ${png ? `<a class="btn ghost" href="/api/approvals?download=${png.id}">⬇ Thumbnail</a>` : ""}${actions}</div></div>`;
}
async function loadApprovals() {
  try {
    const d = await api("approvals");
    $("#approvalList").innerHTML = d.approvals.length ? d.approvals.map((x) => itemCard(x,
      `<button data-id="${esc(x.id)}" data-act="approve">✅ Approve &amp; post</button>
       <button data-id="${esc(x.id)}" data-act="reject" class="danger">Reject</button>`)).join("") : "<p class=muted>Nothing waiting.</p>";
    const hc = (d.headsups || []).concat(d.clips || []);
    $("#clipList").innerHTML = hc.length ? hc.map((x) => itemCard(x, "")).join("") : "<p class=muted>Nothing queued.</p>";
    const w = (d.diag || {}).warning;
    $("#approvalDiag").hidden = !w;
    $("#approvalDiag").textContent = w || "";
    $("#approvalsAt").textContent = "updated " + new Date().toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit" }) + " IST";
  } catch (e) { $("#approvalList").innerHTML = `<p class="msg err">${esc(e.message)}</p>`; }
}
// a manual "Verify before post" video lands minutes after you start it: keep the list fresh while the tab is open
setInterval(() => { if (!$("#app").hidden && document.visibilityState === "visible") loadApprovals(); }, 60000);
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && !$("#app").hidden) loadApprovals(); });
$("#refreshApprovals").addEventListener("click", loadApprovals);
$("#tgSetup").addEventListener("click", async () => {
  try {
    const r = await api("telegram", { method: "POST", body: JSON.stringify({ setup: 1 }) });
    msg($("#tgMsg"), r.ok ? "Telegram buttons enabled ✔" : String(r.telegram || "failed"), !!r.ok);
  } catch (err) { msg($("#tgMsg"), err.message, false); }
});
$("#approvalList").addEventListener("click", async (e) => {
  const b = e.target.closest("button[data-id]");
  if (!b) return;
  if (b.dataset.act === "reject" && !confirm("Reject and delete this video?")) return;
  b.disabled = true;
  try {
    await api("approvals", { method: "POST", body: JSON.stringify({ id: b.dataset.id, action: b.dataset.act }) });
    b.textContent = b.dataset.act === "approve" ? "Posting… (see Runs)" : "Rejected";
  } catch (err) { alert(err.message); b.disabled = false; }
});

// ---------------- niches
async function loadNiche() {
  try {
    const d = await api("niche");
    const n = d.niche || {};
    $("#nicheName").value = n.niche || "";
    $("#nicheDesc").value = n.description || "";
    $("#nicheCats").value = (n.categories || []).join("\n");
  } catch (e) { msg($("#nicheMsg"), e.message, false); }
}
$("#nicheForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api("niche", { method: "POST", body: JSON.stringify({ niche: $("#nicheName").value, description: $("#nicheDesc").value,
      categories: $("#nicheCats").value }) });
    msg($("#nicheMsg"), "Saved. Next runs use it.");
  } catch (err) { msg($("#nicheMsg"), err.message, false); }
});

let NICHES = { short: [], long: [] };
function renderGlobal() {
  for (const m of ["short", "long"]) {
    const el = $(m === "short" ? "#gShort" : "#gLong");
    el.innerHTML = NICHES[m].length ? `<table class="tbl"><tr><th>Niche</th><th>Duration</th><th>Count</th><th></th></tr>` +
      NICHES[m].map((n, i) => `<tr><td>${esc(n.niche)}<br><small class="muted">${esc((n.categories || []).join(", "))}</small></td>
        <td>${esc(n.duration || "∞")}</td><td>${n.count || "∞"}</td>
        <td><button class="ghost small" data-m="${m}" data-i="${i}" data-a="toggle">${n.enabled === false ? "Enable" : "Pause"}</button>
        <button class="danger small" data-m="${m}" data-i="${i}" data-a="del">✕</button></td></tr>`).join("") + "</table>"
      : "<p class=muted>None - only the default pool is used.</p>";
  }
  const opts = [...NICHES.short, ...NICHES.long].map((n) => n.niche);
  $("#mPreset").innerHTML = [...new Set(opts)].map((n) => `<option>${esc(n)}</option>`).join("") || "<option value=''>(add niches below)</option>";
}
async function loadGlobal() {
  try { NICHES = (await api("config?file=niches")).data; NICHES.short ||= []; NICHES.long ||= []; renderGlobal(); }
  catch (e) { msg($("#gMsg"), e.message, false); }
}
async function saveGlobal(text) {
  try { await api("config?file=niches", { method: "PUT", body: JSON.stringify({ data: NICHES }) }); msg($("#gMsg"), text); renderGlobal(); }
  catch (err) { msg($("#gMsg"), err.message, false); loadGlobal(); }
}
$("#gForm").addEventListener("submit", (e) => {
  e.preventDefault();
  const m = $("#gMode").value;
  NICHES[m] = NICHES[m].filter((n) => n.niche.toLowerCase() !== $("#gName").value.trim().toLowerCase());
  NICHES[m].push({ niche: $("#gName").value.trim(), description: "", duration: $("#gDur").value.trim(),
    count: Number($("#gCount").value || 0), categories: $("#gCats").value.split(",").map((x) => x.trim()).filter(Boolean),
    added_at: new Date(Date.now() + 5.5 * 3600e3).toISOString().slice(0, 19) + "+05:30" });
  saveGlobal("Niche added.");
  e.target.reset();
});
document.addEventListener("click", (e) => {
  const b = e.target.closest("button[data-a]");
  if (!b) return;
  const n = NICHES[b.dataset.m][Number(b.dataset.i)];
  if (b.dataset.a === "del") NICHES[b.dataset.m].splice(Number(b.dataset.i), 1);
  else n.enabled = n.enabled === false;
  saveGlobal("Saved.");
});

// ---------------- calendar
let CAL = { entries: [] };
async function loadCalendar() {
  try {
    CAL = (await api("config?file=calendar")).data; CAL.entries ||= [];
    $("#calTable").innerHTML = "<tr><th>When</th><th>Mode</th><th>Topic</th><th>Format</th><th>Series</th><th>Status</th><th></th></tr>" +
      CAL.entries.map((x, i) => `<tr><td>${esc(x.date || "next free")} ${x.slot ? "· slot " + esc(x.slot) : ""}</td><td>${esc(x.mode)}</td>
        <td>${esc(x.topic)}</td><td>${esc(x.format || "auto")}</td><td>${esc(x.series || "")}${x.part ? " #" + esc(x.part) : ""}</td>
        <td>${x.done ? "✅ " + esc((x.result || {}).title || "done") : "planned"}</td>
        <td><button class="danger small" data-cal="${i}">✕</button></td></tr>`).join("");
  } catch (e) { msg($("#calMsg"), e.message, false); }
}
$("#calForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const entry = { id: "c" + Date.now(), mode: $("#cMode").value, date: $("#cDate").value || undefined,
    slot: $("#cSlot").value || undefined, topic: $("#cTopic").value.trim(), format: $("#cFormat").value || undefined,
    series: $("#cSeries").value.trim() || undefined, part: $("#cPart").value ? Number($("#cPart").value) : undefined };
  if (!entry.date) entry.when = "next";
  CAL.entries.push(entry);
  try { await api("config?file=calendar", { method: "PUT", body: JSON.stringify({ data: CAL }) }); msg($("#calMsg"), "Planned."); e.target.reset(); loadCalendar(); }
  catch (err) { msg($("#calMsg"), err.message, false); }
});
$("#calTable").addEventListener("click", async (e) => {
  const b = e.target.closest("button[data-cal]");
  if (!b) return;
  CAL.entries.splice(Number(b.dataset.cal), 1);
  try { await api("config?file=calendar", { method: "PUT", body: JSON.stringify({ data: CAL }) }); loadCalendar(); }
  catch (err) { msg($("#calMsg"), err.message, false); }
});

// ---------------- runs
async function loadRuns() {
  try {
    const d = await api("runs");
    $("#runList").innerHTML = d.runs.map((r) => `<li>${r.conclusion === "success" ? "✅" : r.conclusion === "failure" ? "❌" : "⏳"}
      <a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.name)} #${r.run_number}</a>
      <small class="muted">${esc(r.event)} · ${esc(new Date(r.created_at).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" }))} IST</small></li>`).join("");
  } catch (e) { $("#runList").innerHTML = `<li class="msg err">${esc(e.message)}</li>`; }
}
$("#refreshRuns").addEventListener("click", loadRuns);

(async () => {                              // initial check; ignored if the user logs in/out while it is in flight
  const seq = AUTH_SEQ;
  const ok = await authState(3);
  if (seq !== AUTH_SEQ) return;
  if (ok) { AUTHED = true; showApp(); }
  else showLogin(ok === null ? "Server is waking up - if logging in fails, wait a few seconds and try again." : "");
})();

// Length limits follow the chosen format: Shorts 60-110 s, long videos 300-480 s (5-8 min)
function lengthLimits() {
  const f = document.querySelector("input[name=format]:checked");
  const long = f && f.value === "long";
  const el = $("#mSeconds");
  // fix-6: manual runs have no channel window - any length from 10 s to 60 min
  el.min = 10; el.max = 3600;
  el.placeholder = long ? "Any length, 10 s - 60 min (empty = 5-8 min auto)" : "Any length, 10 s - 60 min (empty = auto)";
}
document.querySelectorAll("input[name=format]").forEach((r) => r.addEventListener("change", lengthLimits));
lengthLimits();


// ---------------- automation switch + schedule presets + sheets (data/control/control.json)
let CTL = { control: {}, in_force: {} };
const DAYN = { 2: "Wed + Sun", 3: "Sun, Wed, Fri", 4: "Tue, Thu, Sat, Sun" };
async function ctl(body, el) {
  try {
    const r = await api("control", { method: "POST", body: JSON.stringify(body) });
    CTL = r; renderControl(); msg(el, "Saved ✔ (stored in the repo)");
    return r;
  } catch (err) { msg(el, err.message, false); return null; }
}
async function loadControl() {
  try { CTL = await api("control"); renderControl(); } catch (e) { msg($("#ctlMsg"), e.message, false); }
}
function renderControl() {
  const c = CTL.control || {}, f = CTL.in_force || {};
  const on = f.automation !== false;
  $("#autoState").textContent = on ? "ON ✅" : "OFF ⏸" + ((c.automation || {}).resume_on ? ` (resumes ${c.automation.resume_on})` : "");
  $("#autoToggle").textContent = on ? "Turn automation OFF" : "Turn automation ON";
  $("#autoToggle").className = on ? "danger" : "";
  const s = f.schedule || {};
  $("#schedNow").innerHTML = `<b>${esc(s.shorts_per_day)} Shorts a day</b> · <b>${esc(s.long_per_week)} long a week</b> (${esc(DAYN[s.long_per_week] || "")}) · ` +
    (s.source === "default" ? "default" : `preset “${esc(s.source)}” until ${esc(s.until)} (then default)`);
  renderBestTime();
  const presets = ((c.schedule || {}).presets) || [];
  const cur = $("#presetPick").value;
  $("#presetPick").innerHTML = `<option value="">— custom —</option>` + presets.map((p) =>
    `<option value="${esc(p.name)}">${esc(p.name)} (${p.shorts_per_day}/day, ${p.long_per_week} long/wk)</option>`).join("");
  if (presets.some((p) => p.name === cur)) $("#presetPick").value = cur;
  renderPresets(c, f);
}
function renderPresets(c, f) {
  const sh = c.sheets || {}, a = f.sheets;
  const act = a || {};
  const all = [].concat((sh.characters || []).map((x) => ({ ...x, type: "character" })), (sh.styles || []).map((x) => ({ ...x, type: "style" })));
  const isOn = (x) => !!a && (act.character === x.id || act.style === x.id);
  $("#presetList").innerHTML = all.map((x) => {
    const im = (x.images || [])[0];
    const thumb = im ? `<img loading="lazy" alt="" src="/api/sheet_image?p=${encodeURIComponent(im)}">` : (x.type === "style" ? "🎨" : "🧑");
    return `<div class="preset${isOn(x) ? " active" : ""}"><div class="pthumb">${thumb}</div>
      <div><h4>${esc(x.name)}</h4><span class="badge">${x.type === "style" ? "Style" : "Character"}</span>${isOn(x) ? `<span class="badge on">ACTIVE until ${esc(act.until)}</span>` : ""}
      <br><small class="muted">${esc((x.saved_at || "").slice(0, 10))} · ${(x.images || []).length} image(s)</small></div>
      <div class="pbtn"><button type="button" data-act="use" data-type="${x.type}" data-id="${esc(x.id)}">Activate…</button>
        <button type="button" class="ghost" data-act="edit" data-type="${x.type}" data-id="${esc(x.id)}">Edit</button>
        <button type="button" class="ghost danger" data-act="del" data-type="${x.type}" data-id="${esc(x.id)}">Delete</button></div></div>`;
  }).join("") || "<p class=muted>No presets yet - save one below.</p>";
  const opt = (lst) => (sh[lst] || []).map((x) => `<option value="${esc(x.id)}">${esc(x.name)}</option>`).join("");
  const keep = (id, html, first) => { const el = $(id), v = el.value; el.innerHTML = first + html; if ([...el.options].some((o) => o.value === v)) el.value = v; };
  keep("#aCh", opt("characters"), `<option value="">— automatic —</option>`);
  keep("#aSt", opt("styles"), `<option value="">— automatic —</option>`);
  if ($("#mChar")) keep("#mChar", opt("characters"), `<option value="">— default (active preset, else automatic) —</option>`);
  if ($("#mStylePreset")) keep("#mStylePreset", opt("styles"), `<option value="">— default (active preset, else automatic) —</option>`);
  const nm = (lst, id) => ((sh[lst] || []).find((x) => x.id === id) || {}).name;
  $("#sheetsNow").innerHTML = a ? `In use until <b>${esc(act.until)}</b> (exclusive) for ${esc((act.modes || []).join(" + "))}: ` +
    [act.character && `character “${esc(nm("characters", act.character))}”`, act.style && `style “${esc(nm("styles", act.style))}”`].filter(Boolean).join(", ")
    : "No preset in use - automatic characters, outfits and styles.";
  $("#sheetsClear").hidden = !a;
}
$("#autoToggle").addEventListener("click", () => {
  const on = (CTL.in_force || {}).automation !== false;
  if (!confirm(on ? "Turn video automation OFF? Scheduled Shorts / long videos stop until you turn it back on." : "Turn video automation back ON?")) return;
  ctl({ action: "automation", enabled: !on, confirm: true, resume_on: $("#autoResume").value || null }, $("#ctlMsg"));
});
$("#presetPick").addEventListener("change", () => {
  const p = (((CTL.control || {}).schedule || {}).presets || []).find((x) => x.name === $("#presetPick").value);
  if (p) { $("#pSpd").value = String(p.shorts_per_day); $("#pLpw").value = String(p.long_per_week); $("#pName").value = p.name; }
});
$("#presetForm").addEventListener("submit", (e) => {
  e.preventDefault();
  const name = $("#presetPick").value, spd = $("#pSpd").value, lpw = $("#pLpw").value, days = $("#pDays").value;
  if (!confirm(`Use ${spd} Shorts a day and ${lpw} long videos a week for ${days} days from today? It goes back to the default (4 + 3) afterwards.`)) return;
  ctl({ action: "apply_preset", name: name || null, shorts_per_day: spd, long_per_week: lpw, days }, $("#ctlMsg"));
});
$("#presetSave").addEventListener("click", () => {
  const name = $("#pName").value.trim();
  if (!name) return msg($("#ctlMsg"), "Give the preset a name", false);
  ctl({ action: "save_preset", name, shorts_per_day: $("#pSpd").value, long_per_week: $("#pLpw").value }, $("#ctlMsg"));
});
$("#presetDelete").addEventListener("click", () => {
  const name = $("#presetPick").value;
  if (!name) return msg($("#ctlMsg"), "Pick a saved preset first", false);
  if (confirm(`Delete preset “${name}”? (A period already running keeps going.)`)) ctl({ action: "delete_preset", name, confirm: true }, $("#ctlMsg"));
});
$("#schedClear").addEventListener("click", () => {
  if (confirm("Go back to the default schedule (4 Shorts a day, 3 long a week) right now?")) ctl({ action: "clear_schedule", confirm: true }, $("#ctlMsg"));
});
const toB64 = (file) => new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(String(r.result)); r.onerror = rej; r.readAsDataURL(file); });
function resetPresetForm() {
  $("#sheetForm").reset(); $("#shId").value = ""; $("#shFormTitle").textContent = "New preset";
  $("#shSave").textContent = "Save preset"; $("#shCancel").hidden = true; $("#shType").disabled = false;
}
$("#sheetForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const files = [...($("#shImgs").files || [])].slice(0, 4);
  if (files.some((f) => f.size > 1.4e6)) return msg($("#shMsg"), "Each image must be under 1.4 MB", false);
  const images = await Promise.all(files.map(async (f) => ({ name: f.name, data: await toB64(f) })));
  const r = await ctl({ action: "save_sheet", id: $("#shId").value || undefined, type: $("#shType").value, name: $("#shName").value, text: $("#shText").value, images }, $("#shMsg"));
  if (r) resetPresetForm();
});
$("#shCancel").addEventListener("click", resetPresetForm);
$("#presetList").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-act]");
  if (!b) return;
  const sh = (CTL.control || {}).sheets || {}, type = b.dataset.type, id = b.dataset.id;
  const x = (sh[type === "style" ? "styles" : "characters"] || []).find((y) => y.id === id);
  if (!x) return;
  if (b.dataset.act === "del") {
    const on = !!(CTL.in_force || {}).sheets && ((CTL.in_force.sheets.character === id) || (CTL.in_force.sheets.style === id));
    if (confirm(`Delete the preset “${x.name}” and its ${(x.images || []).length} image(s)?${on ? " It is active now - it will be turned off." : ""} This cannot be undone.`))
      ctl({ action: "delete_sheet", type, id, confirm: true }, $("#shMsg"));
  } else if (b.dataset.act === "edit") {
    $("#shId").value = id; $("#shType").value = type; $("#shType").disabled = true; $("#shName").value = x.name; $("#shText").value = x.text;
    $("#shFormTitle").textContent = `Edit preset “${x.name}” (leave images empty to keep the current ones)`;
    $("#shSave").textContent = "Save changes"; $("#shCancel").hidden = false;
    $("#sheetForm").scrollIntoView({ behavior: "smooth" });
  } else {
    $(type === "style" ? "#aSt" : "#aCh").value = id;
    $("#applySheets").scrollIntoView({ behavior: "smooth", block: "center" });
  }
});
$("#aDays").addEventListener("change", () => {
  $("#aCustomWrap").hidden = $("#aDays").value !== "custom";
  $("#aEndWrap").hidden = $("#aDays").value !== "end";
});
$("#applySheets").addEventListener("submit", (e) => {
  e.preventDefault();
  if (!$("#aCh").value && !$("#aSt").value) return msg($("#shMsg"), "Pick a character and/or a style preset", false);
  const d = $("#aDays").value;
  const body = { action: "apply_sheets", character: $("#aCh").value || null, style: $("#aSt").value || null, modes: $("#aModes").value.split(",") };
  if (d === "end") { if (!$("#aEnd").value) return msg($("#shMsg"), "Pick the last day", false); body.end_date = $("#aEnd").value; }
  else body.days = d === "custom" ? $("#aCustom").value : d;
  if (!confirm(`Use the selected preset(s) ${body.end_date ? "until " + body.end_date : "for " + body.days + " days from today"}? Afterwards videos go back to automatic.`)) return;
  ctl(body, $("#shMsg"));
});
$("#sheetsClear").addEventListener("click", () => {
  if (confirm("Turn the active preset off now? Automatic rotation resumes immediately.")) ctl({ action: "deactivate_sheets", confirm: true }, $("#shMsg"));
});


// ---------------- fix-6: style schedule + calendar timeline + recent thumbnails
if ($("#srDatePick")) $("#srDatePick").addEventListener("change", (e) => {
  const v = e.target.value; if (!v) return;
  const cur = $("#srDates").value.split(/[\s,]+/).filter(Boolean);
  if (!cur.includes(v)) cur.push(v);
  $("#srDates").value = cur.sort().join(", ");
});
if ($("#styleRuleForm")) $("#styleRuleForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const dates = $("#srDates").value.split(/[\s,]+/).filter(Boolean);
  const weekdays = [...document.querySelectorAll("#srWeekdays input:checked")].map((c) => parseInt(c.value, 10));
  try {
    await api("control", { method: "POST", body: JSON.stringify({ action: "add_style_rule", style: $("#srStyle").value,
      shorts: $("#srCount").value, days: $("#srDays").value, dates, weekdays }) });
    msg($("#styleMsg"), "Style rule saved.");
    $("#srDates").value = "";
    loadTimeline();
  } catch (err) { msg($("#styleMsg"), err.message, false); }
});
$("#styleRules") && $("#styleRules").addEventListener("click", async (e) => {
  const b = e.target.closest("button[data-rule]"); if (!b) return;
  if (!confirm("Delete this style rule?")) return;
  try {
    await api("control", { method: "POST", body: JSON.stringify({ action: "delete_style_rule", id: b.dataset.rule, confirm: true }) });
    loadTimeline();
  } catch (err) { msg($("#styleMsg"), err.message, false); }
});
const STYLE_NAMES = { stickman: "Stickman", "paper-cut": "Paper-cut", clay: "Claymation", usual: "Usual" };
async function loadTimeline() {
  if (!$("#timeline")) return;
  try {
    const d = await api("timeline?days=28");
    const rules = d.style_rules || [];
    $("#styleRules").innerHTML = rules.length ? rules.map((r) => {
      const wd = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
      const days = (r.dates || []).concat((r.weekdays || []).map((w) => "every " + wd[w]));
      return `<div class="item"><b>${esc(STYLE_NAMES[r.style] || r.style)}</b> · ${r.shorts} Short${r.shorts > 1 ? "s" : ""}/day ·
        ${days.length ? esc(days.join(", ")) : "every day"} · until ${esc(r.until || "")} ${r.live ? "" : "<small class=muted>(expired)</small>"}
        <button type="button" class="ghost danger small" data-rule="${esc(r.id)}">Delete</button></div>`;
    }).join("") : "<p class=muted>No style rules - every Short uses the usual style.</p>";
    $("#timeline").innerHTML = d.days.map((day) => `<div class="day${day.today ? " today" : ""}${day.paused ? " paused" : ""}">
      <div class="dh">${esc(day.weekday)} ${esc(day.date.slice(5))}</div>
      <small class="muted">${day.shorts} Short${day.shorts === 1 ? "" : "s"}${day.longs ? " + " + day.longs + " long" : ""}${day.headsups ? " + " + day.headsups + " heads-up" : ""}${day.preset && day.preset !== "default" ? " · " + esc(day.preset) : ""}${day.paused ? " · paused" : ""}</small>
      ${day.items.map((it) => `<span class="chip ${esc(it.kind)} st-${esc(it.style)}" title="${esc(it.topic || it.title || "")}">${
        it.kind === "short" ? "S" + it.slot : it.kind === "long" ? "Long" : "Heads-up " + (it.n || "")} · ${esc(it.label || "Usual")}</span>`).join("")}
    </div>`).join("");
    const rec = d.recent || [];
    $("#recentVideos").innerHTML = rec.length ? rec.map((v) => `<figure>${v.preview ? `<img loading="lazy" alt="" src="/api/preview?f=${encodeURIComponent(v.preview)}">` : `<div class="muted" style="aspect-ratio:9/16;background:#eee;border-radius:8px"></div>`}
      <figcaption><small>${esc((v.title || "").slice(0, 60))}<br>${esc(v.mode || "")}${v.style ? " · " + esc(v.style) : ""}${v.youtube_id ? ` · <a href="https://youtu.be/${esc(v.youtube_id)}" target="_blank" rel="noopener">YouTube</a>` : ""}${v.facebook_id ? " · FB ✓" : ""}</small></figcaption></figure>`).join("")
      : "<p class=muted>No posted videos recorded yet.</p>";
  } catch (e) { $("#timeline").innerHTML = `<p class="msg err">${esc(e.message)}</p>`; }
}
$("#refreshTimeline") && $("#refreshTimeline").addEventListener("click", loadTimeline);

// ---------------- fix-7: trending radar panel (+ fix-8 Shuffle)
const trendItem = (t) => `<div class="item trend-item">
        <b>${esc(t.topic)}</b>${t.why ? `<br><small>${esc(t.why)}</small>` : ""}
        <br><small class="muted">${esc(t.source || "")}${t.traffic ? ` · ${esc(t.traffic)}` : ""}${t.url ? ` · <a href="${esc(t.url)}" target="_blank" rel="noopener">source ↗</a>` : ""}</small>
        <div class="row"><button type="button" class="small" data-trend="${esc(t.topic)}" data-mode="short">▶ Short</button>
          <button type="button" class="small alt" data-trend="${esc(t.topic)}" data-mode="long">🎬 Long</button></div>
      </div>`;
let SHUFFLED = null;
async function loadTrending() {
  const box = $("#trendingList");
  if (!box) return;
  try {
    const d = await api("trends");
    const days = d.days || [];
    $("#trendingAt").textContent = days.length ? `(latest ${days[0].date})` : "";
    const shuf = SHUFFLED || (days[0] && (days[0].shuffles || []).slice(-1)[0]) || null;
    const top = shuf && (shuf.topics || []).length ? `<div class="trend-day shuffled"><h3>🔀 Shuffled set <small class="muted">${esc(shuf.at || "")} IST</small></h3>
      ${shuf.topics.map(trendItem).join("")}</div>` : "";
    if (!days.length && !top) { box.innerHTML = '<p class="muted">No trending list yet - the daily radar job fills this (or press Shuffle).</p>'; return; }
    box.innerHTML = top + days.map((day, di) => `<div class="trend-day${di ? " older" : ""}">
      <h3>${di ? "Earlier: " : "Today / latest: "}${esc(day.date)}</h3>
      ${(day.topics || []).map(trendItem).join("") || '<p class="muted">No safe niche-fitting trends that day.</p>'}
    </div>`).join("");
  } catch (e) { box.innerHTML = `<p class="msg err">${esc(e.message)}</p>`; }
}
if ($("#shuffleTrending")) $("#shuffleTrending").addEventListener("click", async (e) => {
  const b = e.currentTarget; b.disabled = true;
  msg($("#trendingMsg"), "Finding a fresh, different set of topics…");
  try {
    const r = await api("trends", { method: "POST", body: JSON.stringify({ action: "shuffle", n: 6 }) });
    if (!r.topics || !r.topics.length) { msg($("#trendingMsg"), r.note || "No new topics right now.", false); return; }
    SHUFFLED = { at: r.at, topics: r.topics };
    await loadTrending();
    msg($("#trendingMsg"), `${r.topics.length} new topics (never shown before). Press Shuffle again for more.`);
  } catch (err) { msg($("#trendingMsg"), err.message, false); }
  finally { b.disabled = false; }
});
document.addEventListener("click", async (e) => {
  const b = e.target.closest && e.target.closest("button[data-trend]");
  if (!b) return;
  const topic = b.dataset.trend, mode = b.dataset.mode;
  if (!confirm(`Make a ${mode === "long" ? "long video" : "Short"} about "${topic}"? It will be sent for approval before posting.`)) return;
  b.disabled = true;
  try {
    await api("generate", { method: "POST", body: JSON.stringify({ format: mode, niche_mode: "default", topic,
      seconds: $("#trSeconds").value, style: $("#trStyle").value, video_format: "", post: "verify", links: "" }) });
    msg($("#trendingMsg"), `Started a ${mode === "long" ? "long video" : "Short"} about "${topic}" (verify before post).`);
  } catch (err) { msg($("#trendingMsg"), err.message, false); }
  b.disabled = false;
});
if ($("#refreshTrending")) $("#refreshTrending").addEventListener("click", loadTrending);

// ---------------- fix-7: best time to post
const WD = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
function renderBestTime() {
  const c = (CTL && CTL.control) || {};
  const on = (c.best_time || {}).enabled !== false;
  const b = $("#bestTimeToggle");
  if (!b) return;
  b.textContent = on ? "Turn best-time shift OFF" : "Turn best-time shift ON";
  $("#bestTimeState").textContent = on ? "ON ✅" : "OFF ⏸ (default random times in each window)";
}
async function loadBestTimeInfo() {
  const box = $("#bestTimeInfo");
  if (!box) return;
  try {
    const d = await api("trends");
    const pt = d.posting_times;
    if (!pt) { box.innerHTML = "<small>No analysis yet - the weekly job fills this.</small>"; return; }
    const hs = (pt.hour_scores || {}).short || {};
    const top = Object.keys(hs).sort((a, b) => hs[b] - hs[a]).slice(0, 3).map((h) => `${String(h).padStart(2, "0")}:00`);
    const ws = pt.weekday_scores || {};
    const days = Object.keys(ws).sort((a, b) => ws[b] - ws[a]).slice(0, 2).map((k) => WD[+k]);
    box.innerHTML = `<small>Last analysis: ${esc(pt.updated || "?")} · best Shorts hours: ${top.length ? top.join(", ") + " IST" : "not enough data yet"}` +
      ` · best weekdays: ${days.length ? days.join(", ") : "n/a"}` +
      (pt.analytics_ok ? " · YouTube Analytics ✅" : ` · <span class="err">YouTube Analytics not available: ${esc(pt.analytics_note || "")}</span>`) + "</small>";
  } catch (e) { box.innerHTML = `<small>${esc(e.message)}</small>`; }
}
if ($("#bestTimeToggle")) $("#bestTimeToggle").addEventListener("click", async () => {
  const on = (((CTL && CTL.control) || {}).best_time || {}).enabled !== false;
  try {
    CTL = { ...CTL, ...(await api("control", { method: "POST", body: JSON.stringify({ action: "best_time", enabled: !on }) })) };
    renderBestTime();
  } catch (e) { msg($("#ctlMsg"), e.message, false); }
});

// ---------------------------------------------------------------- fix-10: Story video (separate from Manual trigger)
(function storyForm() {
  const f = document.getElementById("storyForm");
  if (!f) return;
  const lang = () => (f.querySelector("input[name=slang]:checked") || {}).value || "en";
  f.addEventListener("change", () => {
    const v = document.getElementById("stVoice");
    v.options[0].text = lang() === "ml" ? "Male (Midhun)" : "Male (default voice)";
    v.options[1].text = lang() === "ml" ? "Female (Sobhana)" : "Female";
  });
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const el = document.getElementById("storyMsg");
    const post = (e.submitter && e.submitter.value) || "verify";
    const body = { language: lang(), format: (f.querySelector("input[name=sformat]:checked") || {}).value || "short",
      idea: document.getElementById("stIdea").value.trim(), script: document.getElementById("stScript").value,
      voice: document.getElementById("stVoice").value, post,
      lipsync: (document.getElementById("stLip") || {}).value || "",                          // fix-12
      scene_art: (document.getElementById("stArt") || {}).checked ? true : "" };
    if (!body.idea && !body.script.trim()) { msg(el, "Type a story idea or a dialogue script first.", false); return; }
    if (post === "direct" && !confirm("Render and post this story directly (no review)?")) return;
    try {
      msg(el, "Starting…");
      const r = await api("story", { method: "POST", body: JSON.stringify(body) });
      el.innerHTML = `📖 Story started (${esc(body.language === "ml" ? "Malayalam" : "English")}). <a href="${esc(r.runs_url)}" target="_blank" rel="noopener">See the run</a>`;
      el.className = "msg ok";
    } catch (err) { msg(el, err.message, false); }
  });
})();


// ---------------- fix-12: animation quality defaults (config/animation.json)
let ANIM = null;
async function loadAnim() {
  const f = document.getElementById("animForm");
  if (!f) return;
  try {
    ANIM = (await api("config?file=animation")).data;
    for (const k of ["lipsync", "camera", "transitions", "word_captions"]) if (f.elements[k]) f.elements[k].value = ANIM[k];
    for (const k of ["blinks", "gestures", "living_world", "parallax_foreground"]) if (f.elements[k]) f.elements[k].checked = !!ANIM[k];
    f.elements.scene_art.checked = !!(ANIM.scene_art && ANIM.scene_art.enabled);
  } catch (err) { msg(document.getElementById("animMsg"), err.message, false); }
}
(function () {
  const f = document.getElementById("animForm");
  if (!f) return;
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const d = Object.assign({}, ANIM || {});
    for (const k of ["lipsync", "camera", "transitions", "word_captions"]) d[k] = f.elements[k].value;
    for (const k of ["blinks", "gestures", "living_world", "parallax_foreground"]) d[k] = f.elements[k].checked;
    d.scene_art = Object.assign({}, d.scene_art || {}, { enabled: f.elements.scene_art.checked });
    try {
      await api("config?file=animation", { method: "PUT", body: JSON.stringify({ data: d }) });
      msg(document.getElementById("animMsg"), "Saved - used from the next video.");
      loadAnim();
    } catch (err) { msg(document.getElementById("animMsg"), err.message, false); }
  });
})();
