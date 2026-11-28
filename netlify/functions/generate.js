// POST /api/generate -> workflow_dispatch of manual.yml
// {format: "short"|"long", niche_mode: "default"|"custom"|"preset"|"trend", niche, topic, seconds, style, video_format,
//  post: "direct"|"verify"}
const { json, guard, dispatch, clean, REPO } = require("../lib/github");

const STYLES = ["", "auto", "flat-cartoon", "neon-space", "vintage-history", "ai-cartoon"];
const VFORMATS = ["", "standard", "quiz", "myth_fact", "top_list", "what_if", "versus"];

exports.handler = async (event) => {
  const denied = guard(event);
  if (denied) return denied;
  if (event.httpMethod !== "POST") return json(405, { error: "Method not allowed" });
  try {
    const b = JSON.parse(event.body || "{}");
    const mode = b.format === "long" ? "long" : "short";
    const seconds = Math.round(Number(b.seconds || 0));
    if (seconds && (mode === "short" ? seconds < 15 || seconds > 180 : seconds < 120 || seconds > 1800))
      return json(400, { error: mode === "short" ? "Short length must be 15-180 s" : "Long length must be 2-30 min" });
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
    };
    await dispatch("manual.yml", inputs);
    return json(200, { ok: true, inputs, runs_url: `https://github.com/${REPO}/actions/workflows/manual.yml` });
  } catch (e) {
    return json(502, { error: e.message });
  }
};
