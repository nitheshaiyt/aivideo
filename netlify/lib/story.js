// fix-10: Story videos - a separate feature from the manual explainer. Pure helpers (unit-tested).
const MAX_STORY = 20000;

// "Name: line" dialogue lines (at least 2) = a script; otherwise the text is an idea the story is written from.
function isScript(text) {
  const n = String(text || "").split("\n").filter((l) => /^\s*[^:：\n]{1,28}?\s*(\([^)]{1,40}\))?\s*[:：]\s*\S/.test(l)
    && l.split(":")[0].trim().split(/\s+/).length <= 3).length;
  return n >= 2;
}

// Dashboard body / Telegram command -> {options (workflow JSON), script (text to commit or ""), error}
function storyOptions(b) {
  const language = b.language === "ml" ? "ml" : "en";
  const text = String(b.script || b.text || "").replace(/\r\n?/g, "\n").replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, "").trim();
  const idea = String(b.idea || "").replace(/\s+/g, " ").trim().slice(0, 300);
  if (text.length > MAX_STORY) return { error: `Story is too long (${text.length} characters, max ${MAX_STORY})` };
  const script = text && isScript(text) ? text : "";
  const options = { story: true, language };
  const id = idea || (!script ? text.replace(/\s+/g, " ").slice(0, 300) : "");
  if (!script && !id) return { error: "Give a story idea or a dialogue script (Name: line)" };
  if (id) options.idea = id;
  if (language === "ml") { options.voice = b.voice === "female" ? "female" : "male"; options.captions = "ml"; }
  else if (b.voice === "female" || b.voice === "male") options.voice = b.voice;
  return { options, script };
}

// "/story a fox who learns to swim" | "/mlstory ..." | "/story long ..." (a script may follow on the next lines)
function parseStoryCommand(text) {
  const t = String(text || "").trim();
  const m = t.match(/^\/(ml)?story(?:@\w+)?\b/i);
  if (!m) return null;
  let rest = t.slice(m[0].length);
  let mode = "short";
  const lm = rest.match(/^\s+long\b/i);
  if (lm) { mode = "long"; rest = rest.slice(lm[0].length); }
  rest = rest.trim();
  const language = m[1] ? "ml" : "en";
  const multi = rest.includes("\n");
  return { language, mode, ...(multi && isScript(rest) ? { script: rest } : { idea: rest.replace(/\s+/g, " ").slice(0, 300) }) };
}

module.exports = { isScript, storyOptions, parseStoryCommand, MAX_STORY };
