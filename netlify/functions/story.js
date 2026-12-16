// fix-10: POST /api/story -> manual.yml with options {story: true, language, idea | script, voice}
// {language: "en"|"ml", idea: "...", script: "Title: ...\nCharacters: ...\n[Scene: house, evening]\nName: line",
//  format: "short"|"long", voice: "male"|"female" (narrator), post: "verify"|"direct"}
const crypto = require("crypto");
const { json, guard, dispatch, putFile, REPO } = require("../lib/github");
const { storyOptions } = require("../lib/story");
const { animOptions } = require("../lib/anim");

exports.handler = async (event) => {
  const denied = guard(event);
  if (denied) return denied;
  if (event.httpMethod !== "POST") return json(405, { error: "Method not allowed" });
  try {
    const b = JSON.parse(event.body || "{}");
    const mode = b.format === "long" ? "long" : "short";
    const r = storyOptions(b);
    if (r.error) return json(400, { error: r.error });
    const anim = animOptions(b);                         // fix-12: per-run animation toggles
    if (anim) r.options.anim = anim;
    if (r.script) {
      const ist = new Date(Date.now() + 5.5 * 3600e3).toISOString().replace(/[-:]/g, "").replace("T", "-").slice(0, 15);
      const path = `data/scripts/${ist}-story-${crypto.randomBytes(3).toString("hex")}.txt`;
      await putFile(path, r.script + "\n", `Story script for a ${mode} video`);
      r.options.script = path;
    }
    const inputs = { mode, niche: "", trend: "false", topic: "", seconds: "", style: "flat-cartoon", video_format: "",
      post: b.post === "direct" ? "direct" : "verify", links: "", options: JSON.stringify(r.options) };
    await dispatch("manual.yml", inputs);
    return json(200, { ok: true, inputs, runs_url: `https://github.com/${REPO}/actions/workflows/manual.yml` });
  } catch (e) {
    return json(502, { error: e.message });
  }
};
