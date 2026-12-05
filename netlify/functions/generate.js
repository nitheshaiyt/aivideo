// POST /api/generate -> workflow_dispatch of manual.yml
// {format: "short"|"long", niche_mode: "default"|"custom"|"preset"|"trend", niche, topic, seconds, style, video_format,
//  post: "direct"|"verify", links: "one or more URLs (one per line)"}
const { json, guard, dispatch, clean, REPO } = require("../lib/github");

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
    };
    await dispatch("manual.yml", inputs);
    return json(200, { ok: true, inputs, runs_url: `https://github.com/${REPO}/actions/workflows/manual.yml` });
  } catch (e) {
    return json(502, { error: e.message });
  }
};
