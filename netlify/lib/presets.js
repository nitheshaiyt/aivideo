// fix-9: sheet presets helpers (pure functions, unit-tested in tests/js/presets.test.js)
const norm = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();

// every saved sheet is a preset: [{type: "character"|"style", id, name, images}]
function listPresets(c) {
  const sh = (c && c.sheets) || {};
  return [].concat((sh.characters || []).map((x) => ({ type: "character", id: x.id, name: x.name, images: x.images || [] })),
                   (sh.styles || []).map((x) => ({ type: "style", id: x.id, name: x.name, images: x.images || [] })));
}

// best match by exact name, then prefix, then substring (case-insensitive); null when ambiguous / unknown
function findPreset(c, query) {
  const q = norm(query);
  if (!q) return null;
  const all = listPresets(c);
  for (const test of [(p) => norm(p.name) === q || p.id === query, (p) => norm(p.name).startsWith(q), (p) => norm(p.name).includes(q)]) {
    const hits = all.filter(test);
    if (hits.length === 1) return hits[0];
    if (hits.length > 1) return null;
  }
  return null;
}

// "/preset Luna ml | octopus hearts" -> {query: "Luna", mode: "short", ml: true, topic: "octopus hearts"}
function parsePresetCommand(text) {
  const rest = String(text || "").trim().split(/\s+/).slice(1).join(" ");
  const [left, ...tp] = rest.split("|");
  const words = left.trim().split(/\s+/).filter(Boolean);
  let ml = false, mode = "short";
  while (words.length > 1 && /^(ml|malayalam|long|short)$/i.test(words[words.length - 1])) {
    const w = words.pop().toLowerCase();
    if (w === "long") mode = "long"; else if (w === "short") mode = "short"; else ml = true;
  }
  return { query: words.join(" "), mode, ml, topic: tp.join("|").trim().slice(0, 200) };
}

// the manual.yml `options` JSON for a chosen preset (+ Malayalam flags)
function optionsFor(preset, ml) {
  const o = ml ? { language: "ml", captions: "ml", voice: "male" } : {};
  o[preset.type === "style" ? "style_sheet" : "character_sheet"] = preset.id;
  return o;
}

module.exports = { listPresets, findPreset, parsePresetCommand, optionsFor };
