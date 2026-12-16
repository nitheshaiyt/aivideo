// POST /api/generate -> workflow_dispatch of manual.yml
// {format: "short"|"long", niche_mode: "default"|"custom"|"preset"|"trend", niche, topic, seconds, style, video_format,
//  post: "direct"|"verify", links: "one or more URLs (one per line)",
//  fix-8: script: "optional full narration (narrated as given)", language: "en"|"ml", captions: "ml"|"en",
//  voice: "male"|"female",
//  fix-9: character_sheet / style_sheet: preset ids (ch-… / st-…) chosen for THIS video; they override an active period
//  preset of that type for this one video, empty = default behaviour}
// workflow_dispatch inputs are size-limited (and max 10 inputs), so a script is committed to data/scripts/<id>.txt
// first and only its path travels in the single JSON "options" input.
const crypto = require("crypto");
const { animOptions } = require("../lib/anim");
const { json, guard, dispatch, clean, putFile, REPO } = require("../lib/github");
const MAX_SCRIPT = 20000;

const STYLES = ["", "auto", "flat-cartoon", "neon-space", "vintage-history", "ai-cartoon", "stickman", "paper-cut", "clay"];
const VFORMATS = ["", "standard", "quiz", "myth_fact", "top_list", "what_if", "versus"];

exports.handler = async (event) => {
  const denied = guard(event);
  if (denied) return denied;
  if (event.httpMethod !== "POST") return json(405, { error: "Method not allowed" });
  try {
    const b = JSON.parse(event.body || "{}");
    const mode = b.format === "long" ? "long" : "short";
    const seconds = Math.round(Number(b.seconds || 0));
    // fix-6: manual runs have no channel window (any length from 10 s up to 60 min); scheduled runs keep 60-110 s / 5-8 min
    if (seconds && (seconds < 10 || seconds > 3600))
      return json(400, { error: "Length must be between 10 s and 3600 s (60 min)" });
    const links = String(b.links || "").match(/https?:\/\/[^\s,;<>"']+/gi) || [];
    if (links.length > 5) return json(400, { error: "Please give at most 5 links" });
    const style = STYLES.includes(String(b.style || "")) ? String(b.style || "") : "";
    const vf = VFORMATS.includes(String(b.video_format || "")) ? String(b.video_format || "") : "";
    const nicheMode = ["default", "custom", "preset", "trend"].includes(b.niche_mode) ? b.niche_mode : "default";
    const language = b.language === "ml" ? "ml" : "en";
    const options = {};
    if (language === "ml") {
      options.language = "ml";
      options.captions = b.captions === "en" ? "en" : "ml";
      options.voice = b.voice === "female" ? "female" : "male";
    }
    const anim = animOptions(b);                         // fix-12: per-run animation toggles
    if (anim) options.anim = anim;
    const PID = /^(ch|st)-[a-z0-9-]{1,60}$/;
    if (PID.test(String(b.character_sheet || "")) && b.character_sheet.startsWith("ch-")) options.character_sheet = b.character_sheet;
    if (PID.test(String(b.style_sheet || "")) && b.style_sheet.startsWith("st-")) options.style_sheet = b.style_sheet;
    const script = String(b.script || "").replace(/\r\n?/g, "\n").replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, "").trim();
    if (script) {
      if (script.length > MAX_SCRIPT) return json(400, { error: `Script is too long (${script.length} characters, max ${MAX_SCRIPT})` });
      if (script.split(/\s+/).length < 3) return json(400, { error: "Script is too short - write at least one full sentence" });
      const ist = new Date(Date.now() + 5.5 * 3600e3).toISOString().replace(/[-:]/g, "").replace("T", "-").slice(0, 15);
      const path = `data/scripts/${ist}-${crypto.randomBytes(3).toString("hex")}.txt`;
      await putFile(path, script + "\n", `Script for a manual ${mode} video`);
      options.script = path;
    }
    const inputs = {
      mode,
      niche: nicheMode === "custom" || nicheMode === "preset" ? clean(b.niche, 120) : "",
      trend: nicheMode === "trend" ? "true" : "false",
      topic: clean(b.topic, 200),
      seconds: seconds ? String(seconds) : "",
      style,
      video_format: vf,
      post: b.post === "verify" ? "verify" : "direct",
      links: links.join("\n").slice(0, 2000),
      options: Object.keys(options).length ? JSON.stringify(options) : "",
    };
    await dispatch("manual.yml", inputs);
    return json(200, { ok: true, inputs, runs_url: `https://github.com/${REPO}/actions/workflows/manual.yml` });
  } catch (e) {
    return json(502, { error: e.message });
  }
};
