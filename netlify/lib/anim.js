// fix-12: animation quality toggles. Pure helpers (unit-tested in tests/js/anim.test.js).
// Per run (dashboard form) -> options.anim ; persistent defaults -> config/animation.json (Animation quality card).
const CHOICES = {
  lipsync: ["audio", "words", "off"],
  camera: ["cinematic", "classic"],
  transitions: ["smooth", "classic"],
  word_captions: ["pop", "highlight", "off"],
};
const BOOLS = ["blinks", "gestures", "parallax_foreground", "living_world"];
const DEFAULTS = {
  lipsync: "audio", blinks: true, gestures: true, camera: "cinematic", parallax_foreground: true, living_world: true,
  transitions: "smooth", word_captions: "pop",
  scene_art: { enabled: false, max_short: 3, max_long: 6, timeout: 45, budget: 120 },
};

const truthy = (v) => v === true || v === "true" || v === "on" || v === 1 || v === "1";

// Manual / Story form body -> {scene_art?: bool, lipsync?: "audio"|"words"|"off"} or null (nothing chosen = defaults)
function animOptions(b) {
  const a = {};
  if (b && b.scene_art !== undefined && b.scene_art !== "") a.scene_art = truthy(b.scene_art);
  if (b && CHOICES.lipsync.includes(String(b.lipsync || ""))) a.lipsync = String(b.lipsync);
  return Object.keys(a).length ? a : null;
}

// Validate + normalise a config/animation.json body from the dashboard (unknown keys dropped, bad values -> default)
function cleanConfig(d) {
  const src = d && typeof d === "object" ? d : {};
  const out = {};
  for (const [k, allowed] of Object.entries(CHOICES)) out[k] = allowed.includes(String(src[k])) ? String(src[k]) : DEFAULTS[k];
  for (const k of BOOLS) out[k] = src[k] === undefined ? DEFAULTS[k] : truthy(src[k]);
  const sa = src.scene_art && typeof src.scene_art === "object" ? src.scene_art : {};
  const num = (v, lo, hi, dflt) => { const n = Math.round(Number(v)); return Number.isFinite(n) ? Math.max(lo, Math.min(hi, n)) : dflt; };
  out.scene_art = {
    enabled: sa.enabled === undefined ? DEFAULTS.scene_art.enabled : truthy(sa.enabled),
    max_short: num(sa.max_short, 0, 8, DEFAULTS.scene_art.max_short),
    max_long: num(sa.max_long, 0, 16, DEFAULTS.scene_art.max_long),
    timeout: num(sa.timeout, 5, 180, DEFAULTS.scene_art.timeout),
    budget: num(sa.budget, 10, 600, DEFAULTS.scene_art.budget),
  };
  return out;
}

module.exports = { animOptions, cleanConfig, DEFAULTS, CHOICES };
