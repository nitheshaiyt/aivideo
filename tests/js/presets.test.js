// node tests/js/presets.test.js  - fix-9 presets (GitHub mocked). Exit code 0 = pass.
const assert = require("assert");
const path = require("path");
const ghPath = require.resolve(path.join(__dirname, "../../netlify/lib/github.js"));
const files = {};
const puts = [], dels = [], dispatched = [];
const json = (statusCode, body) => ({ statusCode, body: JSON.stringify(body) });
require.cache[ghPath] = { id: ghPath, filename: ghPath, loaded: true, exports: {
  REPO: "o/r", BRANCH: "main", json, guard: () => null, clean: (v, n = 200) => String(v == null ? "" : v).trim().slice(0, n),
  getFile: async (p) => (files[p] ? { sha: "sha-" + p, content: files[p] } : null),
  putFile: async (p, c, m) => { puts.push({ p, m }); files[p] = c; return {}; },
  delFile: async (p) => { dels.push(p); return true; },
  gh: async (p, o) => { if (o && o.method === "PUT") { const m = /contents\/(.+)$/.exec(p); files[m[1]] = "IMG"; } return {}; },
  getJson: async (p, f) => (files[p] ? JSON.parse(files[p]) : f),
  dispatch: async (wf, inputs) => { dispatched.push({ wf, inputs }); },
  putFileRaw: async () => ({}),
} };
const PRE = require("../../netlify/lib/presets.js");
const control = require("../../netlify/functions/control.js");
const generate = require("../../netlify/functions/generate.js");

const post = (b) => control.handler({ httpMethod: "POST", body: JSON.stringify(b), headers: {} });
const state = () => JSON.parse(files["data/control/control.json"]);
const PNG = "data:image/png;base64,iVBORw0KGgo=";

(async () => {
  // ---- pure helpers
  const c0 = { sheets: { characters: [{ id: "ch-luna", name: "Luna" }, { id: "ch-owl", name: "Professor Owl" }], styles: [{ id: "st-dreamy", name: "Dreamy mood" }] } };
  assert.strictEqual(PRE.listPresets(c0).length, 3);
  assert.strictEqual(PRE.findPreset(c0, "luna").id, "ch-luna");
  assert.strictEqual(PRE.findPreset(c0, "prof").id, "ch-owl");
  assert.strictEqual(PRE.findPreset(c0, "dream").type, "style");
  assert.strictEqual(PRE.findPreset(c0, "zzz"), null);
  assert.deepStrictEqual(PRE.parsePresetCommand("/preset Luna ml | octopus hearts"), { query: "Luna", mode: "short", ml: true, topic: "octopus hearts" });
  assert.deepStrictEqual(PRE.parsePresetCommand("/preset Professor Owl long"), { query: "Professor Owl", mode: "long", ml: false, topic: "" });
  assert.deepStrictEqual(PRE.optionsFor({ type: "style", id: "st-x" }, true), { language: "ml", captions: "ml", voice: "male", style_sheet: "st-x" });

  // ---- save (with images) -> list entry with images
  let r = await post({ action: "save_sheet", type: "character", name: "Luna", text: '{"name":"Luna"}', images: [{ name: "a.png", data: PNG }, { name: "b.jpg", data: PNG }] });
  assert.strictEqual(r.statusCode, 200);
  let s = state();
  assert.strictEqual(s.sheets.characters[0].id, "ch-luna");
  assert.deepStrictEqual(s.sheets.characters[0].images, ["data/control/sheets/ch-luna-1.png", "data/control/sheets/ch-luna-2.jpg"]);
  r = await post({ action: "save_sheet", type: "style", name: "Dreamy", text: "pastel dreamy" });
  assert.strictEqual(state().sheets.styles[0].id, "st-dreamy");
  // bad JSON refused
  r = await post({ action: "save_sheet", type: "character", name: "Bad", text: "{oops" });
  assert.strictEqual(r.statusCode, 400);

  // ---- edit / rename keeps id + images (no new upload), clear_images removes
  r = await post({ action: "save_sheet", id: "ch-luna", type: "character", name: "Luna Dreamer", text: '{"name":"Luna 2"}' });
  s = state();
  assert.strictEqual(s.sheets.characters.length, 1);
  assert.strictEqual(s.sheets.characters[0].name, "Luna Dreamer");
  assert.strictEqual(s.sheets.characters[0].images.length, 2);

  // ---- activate: days default, custom end date, modes
  r = await post({ action: "apply_sheets", character: "ch-luna", style: "st-dreamy", modes: ["short"], days: 7 });
  s = state();
  assert.deepStrictEqual(s.sheets.active.modes, ["short"]);
  assert.strictEqual(s.sheets.active.days, 7);
  const today = new Date(Date.now() + 5.5 * 3600e3).toISOString().slice(0, 10);
  const end = new Date(Date.now() + 5.5 * 3600e3 + 9 * 86400e3).toISOString().slice(0, 10);
  r = await post({ action: "apply_sheets", character: "ch-luna", end_date: end });
  s = state();
  assert.strictEqual(s.sheets.active.days, 10);                 // today .. end inclusive
  assert.strictEqual(new Date(s.sheets.active.until) - new Date(end), 86400e3);   // until is exclusive (end + 1)
  assert.strictEqual(s.sheets.active.from, today);
  r = await post({ action: "apply_sheets", character: "ch-luna", end_date: "2020-01-01" });
  assert.strictEqual(r.statusCode, 400);
  r = await post({ action: "apply_sheets" });
  assert.strictEqual(r.statusCode, 400);

  // ---- turn off now (needs confirm) -> active null, history kept
  r = await post({ action: "deactivate_sheets" });
  assert.strictEqual(r.statusCode, 400);
  r = await post({ action: "deactivate_sheets", confirm: true });
  s = state();
  assert.strictEqual(s.sheets.active, null);
  assert.ok(s.sheets.last_ended && s.sheets.last_ended.ended_at);

  // ---- delete: confirm needed, images removed, active deactivated (other half kept)
  await post({ action: "apply_sheets", character: "ch-luna", style: "st-dreamy", days: 7 });
  r = await post({ action: "delete_sheet", type: "character", id: "ch-luna" });
  assert.strictEqual(r.statusCode, 400);
  r = await post({ action: "delete_sheet", type: "character", id: "ch-luna", confirm: true });
  s = state();
  assert.strictEqual(s.sheets.characters.length, 0);
  assert.deepStrictEqual(dels.sort(), ["data/control/sheets/ch-luna-1.png", "data/control/sheets/ch-luna-2.jpg"]);
  assert.strictEqual(s.sheets.active.character, null);
  assert.strictEqual(s.sheets.active.style, "st-dreamy");
  await post({ action: "delete_sheet", type: "style", id: "st-dreamy", confirm: true });
  assert.strictEqual(state().sheets.active, null);

  // ---- manual video: preset ids travel in `options`; garbage ids are dropped; works with Malayalam
  let g = await generate.handler({ httpMethod: "POST", headers: {}, body: JSON.stringify({ format: "short", character_sheet: "ch-luna", style_sheet: "st-dreamy" }) });
  assert.strictEqual(g.statusCode, 200);
  assert.deepStrictEqual(JSON.parse(dispatched.pop().inputs.options), { character_sheet: "ch-luna", style_sheet: "st-dreamy" });
  g = await generate.handler({ httpMethod: "POST", headers: {}, body: JSON.stringify({ format: "short", language: "ml", character_sheet: "ch-luna", style_sheet: "../etc" }) });
  assert.deepStrictEqual(JSON.parse(dispatched.pop().inputs.options), { language: "ml", captions: "ml", voice: "male", character_sheet: "ch-luna" });
  g = await generate.handler({ httpMethod: "POST", headers: {}, body: JSON.stringify({ format: "short", character_sheet: "st-luna" }) });
  assert.strictEqual(dispatched.pop().inputs.options, "");
  console.log("presets.test.js ok");
})().catch((e) => { console.error(e); process.exit(1); });
