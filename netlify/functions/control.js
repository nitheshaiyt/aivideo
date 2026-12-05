// GET  /api/control  -> data/control/control.json + what is in force today (IST)
// POST /api/control {action, ...}
//   automation      {enabled: bool, confirm: true}
//   save_preset     {name, shorts_per_day: 3|4|5, long_per_week: 2|3|4}
//   delete_preset   {name, confirm: true}
//   apply_preset    {name? | shorts_per_day+long_per_week, days: 7|14|30|...}  -> reverts to default afterwards
//   clear_schedule  {confirm: true}                                            -> back to default now
//   save_sheet      {type: "character"|"style", name, text, images?: [{name, data(base64)}]}
//   delete_sheet    {type, id, confirm: true}
//   apply_sheets    {character?, style?, modes: ["short","long"], days}
//   clear_sheets    {confirm: true}
// Stored in the repo (survives redeploys; "[skip netlify]" commits, no build). Workflows only read it.
const { REPO, BRANCH, json, guard, gh, getFile, putFile, clean } = require("../lib/github");

const PATH = "data/control/control.json";
const SPD = [3, 4, 5], LPW = [2, 3, 4];
const DEFAULT = { shorts_per_day: 4, long_per_week: 3 };

function istToday(offsetDays = 0) {
  const d = new Date(Date.now() + 5.5 * 3600e3 + offsetDays * 86400e3);
  return d.toISOString().slice(0, 10);
}
const live = (b) => !!b && (!b.from || istToday() >= b.from) && (!b.until || istToday() < b.until);

function inForce(c) {
  const a = (c.schedule || {}).active;
  const sched = live(a) ? { ...a, source: a.name || "custom" } : { ...DEFAULT, source: "default" };
  const s = (c.sheets || {}).active;
  return { schedule: sched, sheets: live(s) ? s : null, automation: (c.automation || {}).enabled !== false };
}

async function load() {
  const f = await getFile(PATH);
  let c = {};
  if (f) { try { c = JSON.parse(f.content); } catch { throw new Error("control.json is not valid JSON - fix it in the repo first (nothing was changed)"); } }
  return { c, sha: f && f.sha };
}

async function save(c, sha, message) {
  c.updated_at = new Date().toISOString();
  return putFile(PATH, JSON.stringify(c, null, 2) + "\n", message, sha);
}

const STYLE_ALIASES = { stick: "stickman", "stick-man": "stickman", papercut: "paper-cut", paper: "paper-cut", claymation: "clay" };
const RENDER_STYLES = ["stickman", "paper-cut", "clay"];
function normStyle(s) {
  const n = String(s || "").trim().toLowerCase().replace(/[_ ]/g, "-");
  const m = STYLE_ALIASES[n] || n;
  return RENDER_STYLES.includes(m) ? m : null;
}

const slug = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 40) || "sheet";
const days = (n) => Math.max(1, Math.min(120, parseInt(n, 10) || 7));

async function mutate(b) {
  const { c, sha } = await load();
  c.schedule = c.schedule || { presets: [] };
  c.schedule.presets = c.schedule.presets || [];
  c.sheets = c.sheets || { characters: [], styles: [] };
  c.sheets.characters = c.sheets.characters || [];
  c.sheets.styles = c.sheets.styles || [];
  const need = (x) => { if (!b.confirm) throw new Error(`Please confirm: ${x}`); };
  let msg = "dashboard: control";
  switch (b.action) {
    case "automation": {
      need("turn video automation " + (b.enabled ? "ON" : "OFF"));
      c.automation = { enabled: !!b.enabled, changed_at: new Date().toISOString(),
        resume_on: b.enabled ? null : (b.resume_on && /^\d{4}-\d{2}-\d{2}$/.test(b.resume_on) ? b.resume_on : null) };
      msg = `dashboard: automation ${b.enabled ? "ON" : "OFF"}`;
      break;
    }
    case "save_preset": {
      const name = clean(b.name, 40);
      const spd = parseInt(b.shorts_per_day, 10), lpw = parseInt(b.long_per_week, 10);
      if (!name || !SPD.includes(spd) || !LPW.includes(lpw)) throw new Error("Preset needs a name, 3/4/5 Shorts a day and 2/3/4 long a week");
      c.schedule.presets = c.schedule.presets.filter((p) => p.name !== name).concat([{ name, shorts_per_day: spd, long_per_week: lpw }]);
      msg = `dashboard: save preset ${name}`;
      break;
    }
    case "delete_preset": {
      need("delete preset " + b.name);
      c.schedule.presets = c.schedule.presets.filter((p) => p.name !== b.name);
      break;
    }
    case "apply_preset": {
      let p = b.name ? c.schedule.presets.find((x) => x.name === b.name) : null;
      if (!p) {
        const spd = parseInt(b.shorts_per_day, 10), lpw = parseInt(b.long_per_week, 10);
        if (!SPD.includes(spd) || !LPW.includes(lpw)) throw new Error("Unknown preset");
        p = { name: "custom", shorts_per_day: spd, long_per_week: lpw };
      }
      const n = days(b.days);
      c.schedule.active = { ...p, from: istToday(), until: istToday(n), days: n, applied_at: new Date().toISOString() };
      msg = `dashboard: schedule ${p.shorts_per_day}/day + ${p.long_per_week} long/week for ${n} days`;
      break;
    }
    case "clear_schedule": { need("go back to the default schedule now"); c.schedule.active = null; break; }
    case "save_sheet": {
      const type = b.type === "style" ? "styles" : "characters";
      const name = clean(b.name, 60);
      const text = String(b.text || "").slice(0, 20000);
      if (!name || !text.trim()) throw new Error("A sheet needs a name and its text/JSON");
      if (/^\s*[{[]/.test(text)) { try { JSON.parse(text); } catch (e) { throw new Error("Sheet looks like JSON but does not parse: " + e.message); } }
      const id = `${type === "styles" ? "st" : "ch"}-${slug(name)}`;
      const imgs = [];
      for (const [i, im] of (b.images || []).slice(0, 4).entries()) {
        const ext = (String(im.name || "").match(/\.(png|jpe?g|webp)$/i) || [])[1];
        const data = String(im.data || "").replace(/^data:[^,]+,/, "");
        if (!ext || !data) continue;
        if (data.length > 2.0e6) throw new Error(`${im.name} is too big (max ~1.4 MB per image)`);
        const path = `data/control/sheets/${id}-${i + 1}.${ext.toLowerCase().replace("jpeg", "jpg")}`;
        const old = await getFile(path).catch(() => null);
        await gh(`/repos/${REPO}/contents/${path}`, { method: "PUT", body: JSON.stringify({
          message: `dashboard: sheet image ${path} [skip netlify]`, content: data, branch: BRANCH, ...(old ? { sha: old.sha } : {}) }) });
        imgs.push(path);
      }
      const prev = c.sheets[type].find((x) => x.id === id);
      const rec = { id, name, text, images: imgs.length ? imgs : (prev && prev.images) || [], saved_at: new Date().toISOString() };
      c.sheets[type] = c.sheets[type].filter((x) => x.id !== id).concat([rec]);
      msg = `dashboard: save ${type} sheet ${name}`;
      break;
    }
    case "delete_sheet": {
      need("delete this sheet");
      const type = b.type === "style" ? "styles" : "characters";
      c.sheets[type] = c.sheets[type].filter((x) => x.id !== b.id);
      const a = c.sheets.active;
      if (a && (a.character === b.id || a.style === b.id)) c.sheets.active = null;
      break;
    }
    case "apply_sheets": {
      const ch = b.character && c.sheets.characters.find((x) => x.id === b.character);
      const st = b.style && c.sheets.styles.find((x) => x.id === b.style);
      if (!ch && !st) throw new Error("Pick a character sheet and/or a style sheet");
      const modes = (b.modes || ["short", "long"]).filter((m) => ["short", "long"].includes(m));
      const n = days(b.days);
      c.sheets.active = { character: ch ? ch.id : null, style: st ? st.id : null, modes: modes.length ? modes : ["short", "long"],
        from: istToday(), until: istToday(n), days: n };
      msg = `dashboard: sheets for ${n} days`;
      break;
    }
    case "clear_sheets": { need("stop using the sheets now"); c.sheets.active = null; break; }
    case "add_style_rule": {
      // fix-6: style schedule - e.g. {style: "stickman", dates: ["2026-12-06"], weekdays: [], shorts: 1, days: 14}
      const style = normStyle(b.style);
      if (!style) throw new Error("Pick a style: Stickman, Paper-cut or Claymation");
      const dates = (Array.isArray(b.dates) ? b.dates : String(b.dates || "").split(/[\s,]+/)).map((d) => String(d).trim())
        .filter((d) => /^\d{4}-\d{2}-\d{2}$/.test(d));
      const weekdays = (Array.isArray(b.weekdays) ? b.weekdays : []).map((w) => parseInt(w, 10)).filter((w) => w >= 0 && w <= 6);
      const shorts = Math.max(1, Math.min(5, parseInt(b.shorts, 10) || 1));
      const n = days(b.days);
      c.style_schedule = c.style_schedule || { rules: [] };
      c.style_schedule.rules = c.style_schedule.rules || [];
      const rule = { id: "sr" + Date.now().toString(36), style, dates: [...new Set(dates)].sort(), weekdays: [...new Set(weekdays)].sort(),
        shorts, from: istToday(), until: istToday(n), days: n, created_at: new Date().toISOString() };
      c.style_schedule.rules.push(rule);
      msg = `dashboard: style schedule ${style} x${shorts}/day for ${n} days`;
      break;
    }
    case "delete_style_rule": {
      need("delete this style rule");
      c.style_schedule = c.style_schedule || { rules: [] };
      c.style_schedule.rules = (c.style_schedule.rules || []).filter((r) => r.id !== b.id);
      break;
    }
    case "best_time": {            // fix-7: toggle "shift scheduled upload times toward when viewers are online"
      c.best_time = { enabled: !!b.enabled, changed_at: new Date().toISOString() };
      msg = `dashboard: best time to post ${b.enabled ? "ON" : "OFF"}`;
      break;
    }
    default: throw new Error("Unknown action");
  }
  await save(c, sha, msg);
  return c;
}

exports.handler = async (event) => {
  const denied = guard(event);
  if (denied) return denied;
  try {
    if (event.httpMethod === "GET") {
      const { c } = await load();
      return json(200, { control: c, in_force: inForce(c), today: istToday() });
    }
    if (event.httpMethod === "POST") {
      const b = JSON.parse(event.body || "{}");
      let c, last;
      for (let i = 0; i < 3; i++) {       // someone else saved in between (409/422 sha mismatch) -> reload + retry
        try { c = await mutate(b); last = null; break; } catch (e) { last = e; if (![409, 422].includes(e.status)) break; }
      }
      if (last) throw last;
      return json(200, { ok: true, control: c, in_force: inForce(c) });
    }
    return json(405, { error: "Method not allowed" });
  } catch (e) {
    return json(!e.status || e.status < 500 ? 400 : 502, { error: e.message });
  }
};
