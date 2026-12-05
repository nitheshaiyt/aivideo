// GET /api/timeline?days=28 -> upcoming calendar timeline (IST): for each day, the planned Shorts (slot windows,
// style from the style schedule / pinned calendar entry), long videos, and queued heads-up Shorts.
// Reads committed files only: data/control/control.json, config/settings.json, config/calendar.json, data/store/index.json.
const { json, guard, getJson } = require("../lib/github");

const SHORT_WINDOWS = {
  3: [["09:00", "13:00"], ["13:00", "17:00"], ["17:00", "21:00"]],
  4: [["09:00", "12:00"], ["12:00", "15:00"], ["15:00", "18:00"], ["18:00", "21:00"]],
  5: [["09:00", "11:30"], ["11:30", "14:00"], ["14:00", "16:30"], ["16:30", "19:00"], ["19:00", "21:30"]],
};
const LONG_DAYS = { 2: [2, 6], 3: [6, 2, 4], 4: [6, 1, 3, 5] };
const STYLE_LABEL = { stickman: "Stickman", "paper-cut": "Paper-cut", clay: "Claymation", "flat-cartoon": "Flat cartoon",
  "neon-space": "Neon space", "vintage-history": "Vintage history", "ai-cartoon": "AI cartoon" };

function istDate(offsetDays = 0) {
  return new Date(Date.now() + 5.5 * 3600e3 + offsetDays * 86400e3);
}
const iso = (d) => d.toISOString().slice(0, 10);
const liveOn = (b, day) => !!b && (!b.from || day >= String(b.from).slice(0, 10)) && (!b.until || day < String(b.until).slice(0, 10));
const pyWeekday = (d) => (d.getUTCDay() + 6) % 7;   // python weekday(): Mon=0 ... Sun=6

function countsOn(control, day) {
  const a = (control.schedule || {}).active;
  if (liveOn(a, day) && SHORT_WINDOWS[parseInt(a.shorts_per_day, 10)] && LONG_DAYS[parseInt(a.long_per_week, 10)])
    return { spd: parseInt(a.shorts_per_day, 10), lpw: parseInt(a.long_per_week, 10), preset: a.name || "custom" };
  return { spd: 4, lpw: 3, preset: "default" };
}

function styleSlots(control, day, weekday, spd) {
  const rules = ((control.style_schedule || {}).rules || []);
  const claimed = {};
  for (const r of rules) {
    if (!liveOn(r, day)) continue;
    const dates = (r.dates || []).map((x) => String(x).slice(0, 10));
    const wds = (r.weekdays || []).map((x) => parseInt(x, 10));
    if ((dates.length || wds.length) && !dates.includes(day) && !wds.includes(weekday)) continue;
    let n = Math.max(0, parseInt(r.shorts, 10) || 1);
    for (let s = 1; s <= spd && n > 0; s++) {
      if (claimed[s]) continue;
      claimed[s] = r.style;
      n--;
    }
  }
  return claimed;
}

function addDays(day, n) {
  const d = new Date(day + "T00:00:00Z");
  d.setUTCDate(d.getUTCDate() + n);
  return iso(d);
}

exports.handler = async (event) => {
  const denied = guard(event);
  if (denied) return denied;
  try {
    const nDays = Math.max(7, Math.min(42, parseInt((event.queryStringParameters || {}).days, 10) || 28));
    const control = await getJson("data/control/control.json", {});
    const settings = await getJson("config/settings.json", {});
    const calendar = await getJson("config/calendar.json", { entries: [] });
    const store = await getJson("data/store/index.json", { items: [] });
    const hcfg = settings.headsup || {};
    const pubDays = hcfg.publish_after_days || [3, 6];
    const longTime = (settings.schedule || {}).long_time || "20:00";
    const today = iso(istDate());
    // heads-up Shorts: public on Day 1 + publish_after_days (Day 1 = the long video's publish day)
    const headsups = {};
    for (const it of (store.items || [])) {
      if (it.kind !== "headsup") continue;
      const base = String(it.base_date || it.publish_at || "").slice(0, 10);
      if (!/^\d{4}-\d{2}-\d{2}$/.test(base)) continue;     // parent not posted yet: date unknown
      const n = parseInt(it.n, 10) || 1;
      const d = addDays(base, parseInt(it.publish_after_days != null ? it.publish_after_days : pubDays[Math.min(n - 1, pubDays.length - 1)], 10));
      (headsups[d] = headsups[d] || []).push({ kind: "headsup", n, title: it.title || "", style: "usual" });
    }
    const auto = (control.automation || {});
    const out = [];
    for (let i = 0; i < nDays; i++) {
      const dt = istDate(i);
      const day = iso(dt);
      const wd = pyWeekday(dt);
      const { spd, lpw, preset } = countsOn(control, day);
      const styles = styleSlots(control, day, wd, spd);
      const pinned = ((calendar && calendar.entries) || []).filter((e) => e.date === day && !e.done);
      const shorts = [];
      for (let s = 1; s <= spd; s++) {
        const pin = pinned.find((e) => e.mode !== "long" && String(e.slot || "") === String(s));
        const st = (pin && pin.style) || styles[s] || "usual";
        shorts.push({ slot: s, window: SHORT_WINDOWS[spd][s - 1], style: st, label: STYLE_LABEL[st] || "Usual",
          topic: pin ? pin.topic : undefined });
      }
      const items = shorts.map((x) => ({ kind: "short", ...x }));
      if (LONG_DAYS[lpw].includes(wd)) {
        const pin = pinned.find((e) => e.mode === "long");
        const st = (pin && pin.style) || "usual";
        items.push({ kind: "long", time: longTime, style: st, label: STYLE_LABEL[st] || "Usual", topic: pin ? pin.topic : undefined });
      }
      for (const h of headsups[day] || []) items.push({ ...h, label: "Usual" });
      const paused = auto.enabled === false && !(auto.resume_on && day >= String(auto.resume_on).slice(0, 10));
      out.push({ date: day, weekday: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][wd], today: day === today, preset,
        paused, shorts: shorts.length, longs: items.filter((x) => x.kind === "long").length,
        headsups: items.filter((x) => x.kind === "headsup").length, items });
    }
    const rules = ((control.style_schedule || {}).rules || []).map((r) => ({ ...r, live: liveOn(r, today) }));
    let recent = [];
    try {                                   // recent posted videos with their dashboard thumbnails
      const idx = await getJson("data/history/_index.json", { videos: [] });
      recent = ((idx && idx.videos) || []).filter((v) => v.youtube_id || v.facebook_id).slice(-12).reverse()
        .map((v) => ({ title: v.title, mode: v.mode, date: v.date, publish_at: v.publish_at, youtube_id: v.youtube_id,
          facebook_id: v.facebook_id, preview: v.preview, style: v.style, headsup: v.headsup }));
    } catch (e) { /* optional */ }
    return json(200, { today, days: out, style_rules: rules, recent });
  } catch (e) {
    return json(502, { error: e.message });
  }
};
