// Dashboard client. No secrets here: every call relies on the HttpOnly session cookie set by /api/login.
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtN = (n) => Number(n || 0).toLocaleString("en-IN");

async function api(path, opts = {}) {
  const res = await fetch(`/api/${path}`, { credentials: "same-origin", ...opts,
    headers: { ...(opts.body ? { "Content-Type": "application/json" } : {}), ...(opts.headers || {}) } });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401) { showLogin(); throw new Error("Please log in"); }
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}
const msg = (el, text, ok = true) => { el.textContent = text; el.className = "msg " + (ok ? "ok" : "err"); };

function showLogin() { $("#login").hidden = false; $("#app").hidden = true; $("#nav").hidden = true; }
function showApp() { $("#login").hidden = true; $("#app").hidden = false; $("#nav").hidden = false; loadAll(); }

$("#loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api("login", { method: "POST", body: JSON.stringify({ password: $("#password").value }) });
    $("#password").value = "";
    showApp();
  } catch (err) { msg($("#loginMsg"), err.message, false); }
});
$("#logout").addEventListener("click", async () => { await fetch("/api/login", { method: "DELETE" }); showLogin(); });

function loadAll() { loadStats(); loadNiche(); loadGlobal(); loadApprovals(); loadCalendar(); loadRuns(); }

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
    $("#quotaTxt").textContent = `${fmtN(q.used)} / ${fmtN(q.limit)} units used on ${q.day} (an upload ≈ 1,600)`;
    const bh = (d.best || {}).short || {};
    const hrs = Object.keys(bh);
    $("#bestHours").innerHTML = hrs.length ? hrs.map((k) => `<span style="opacity:${Math.min(1, 0.35 + bh[k] / 2)}">${k}:00 ×${bh[k]}</span>`).join("") : "<span class=muted>Learning… (needs ≥ 6 Shorts older than 24 h)</span>";
  } catch (e) { $("#kpis").innerHTML = `<p class="msg err">${esc(e.message)}</p>`; }
}

// ---------------- manual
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
    video_format: $("#mVFormat").value, post,
  };
  try {
    const r = await api("generate", { method: "POST", body: JSON.stringify(body) });
    msg($("#manualMsg"), `Started (${r.inputs.mode}, ${post === "direct" ? "direct post" : "verify before post"}). Watch it in Runs below.`);
    setTimeout(loadRuns, 4000);
  } catch (err) { msg($("#manualMsg"), err.message, false); }
});

// ---------------- approvals
function itemCard(x, actions) {
  const mp4 = (x.assets || []).find((a) => a.name.endsWith(".mp4"));
  const png = (x.assets || []).find((a) => a.name.endsWith(".png"));
  return `<div class="item"><b>${esc(x.title)}</b><br><small class="muted">${esc(x.mode)} · ${Math.round(x.duration || 0)} s · ${esc(x.niche || "")} · ${esc((x.created || "").slice(0, 16).replace("T", " "))}</small>
    <div class="row">${mp4 ? `<a class="btn ghost" href="/api/approvals?download=${mp4.id}">⬇ Video (${(mp4.size / 1e6).toFixed(1)} MB)</a>` : ""}
    ${png ? `<a class="btn ghost" href="/api/approvals?download=${png.id}">⬇ Thumbnail</a>` : ""}${actions}</div></div>`;
}
async function loadApprovals() {
  try {
    const d = await api("approvals");
    $("#approvalList").innerHTML = d.approvals.length ? d.approvals.map((x) => itemCard(x,
      `<button data-id="${esc(x.id)}" data-act="approve">✅ Approve &amp; post</button>
       <button data-id="${esc(x.id)}" data-act="reject" class="danger">Reject</button>`)).join("") : "<p class=muted>Nothing waiting.</p>";
    $("#clipList").innerHTML = d.clips.length ? d.clips.map((x) => itemCard(x, "")).join("") : "<p class=muted>Backlog empty.</p>";
  } catch (e) { $("#approvalList").innerHTML = `<p class="msg err">${esc(e.message)}</p>`; }
}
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

fetch("/api/login").then((r) => r.json()).then((d) => (d.authed ? showApp() : showLogin())).catch(showLogin);

// Length limits follow the chosen format: Shorts 60-110 s, long videos 300-480 s (5-8 min)
function lengthLimits() {
  const f = document.querySelector("input[name=format]:checked");
  const long = f && f.value === "long";
  const el = $("#mSeconds");
  el.min = long ? 300 : 60; el.max = long ? 480 : 110;
  el.placeholder = long ? "300-480 s (empty = 5-8 min auto)" : "60-110 s (empty = auto)";
}
document.querySelectorAll("input[name=format]").forEach((r) => r.addEventListener("change", lengthLimits));
lengthLimits();
