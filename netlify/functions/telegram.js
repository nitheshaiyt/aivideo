// Telegram approve/reject without opening the dashboard (zero GitHub Actions minutes until you approve).
//  POST /api/telegram            <- Telegram webhook (inline buttons "Approve & post" / "Reject", or the commands
//                                   /approve <id>, /reject <id>, /pending). Only accepted when Telegram sends our
//                                   secret header AND the update comes from TELEGRAM_CHAT_ID.
//  POST /api/telegram {setup:1}  <- dashboard button (logged in): registers this URL as the bot's webhook.
// Netlify env vars: TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID (same values as the GitHub secrets).
// Optional: TELEGRAM_WEBHOOK_SECRET (else derived from SESSION_SECRET / ADMIN_PASSWORD).
const crypto = require("crypto");
const { json, guard, dispatch, getJson, putFile } = require("../lib/github");
const ST = require("../lib/story");
const { shuffle, findTopic } = require("../lib/shuffle");
const PRE = require("../lib/presets");

const BOT = process.env.TELEGRAM_BOT_TOKEN;
const CHAT = String(process.env.TELEGRAM_CHAT_ID || "");

function hookSecret() {
  return process.env.TELEGRAM_WEBHOOK_SECRET || crypto.createHash("sha256")
    .update("tg-hook|" + (process.env.SESSION_SECRET || process.env.ADMIN_PASSWORD || "")).digest("hex").slice(0, 48);
}

async function tg(method, body) {
  const r = await fetch(`https://api.telegram.org/bot${BOT}/${method}`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return r.json().catch(() => ({}));
}

const cleanId = (s) => String(s || "").trim().replace(/[^A-Za-z0-9_-]/g, "").slice(0, 80);

async function act(id, action) {
  await dispatch("approve.yml", { id, action, publish_at: "" });
  return action === "approve" ? `✅ Approved - posting ${id} now (takes a few minutes).` : `🗑 Rejecting ${id}…`;
}

exports.handler = async (event) => {
  if (event.httpMethod !== "POST") return json(405, { error: "Method not allowed" });
  let b = {};
  try { b = JSON.parse(event.body || "{}"); } catch { return json(400, { error: "bad json" }); }

  // --- dashboard: register the webhook
  if (b.setup) {
    const denied = guard(event);
    if (denied) return denied;
    if (!BOT || !CHAT) return json(500, { error: "Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in Netlify env vars" });
    const host = event.headers.host || event.headers.Host;
    const r = await tg("setWebhook", { url: `https://${host}/api/telegram`, secret_token: hookSecret(),
      allowed_updates: ["message", "callback_query"], drop_pending_updates: true });
    await tg("setMyCommands", { commands: [{ command: "pending", description: "Videos waiting for approval" },
      { command: "approve", description: "/approve <id> - post it" }, { command: "reject", description: "/reject <id> - delete it" },
      { command: "story", description: "/story <idea> - English story video" }, { command: "mlstory", description: "/mlstory <idea> - Malayalam story video" }] });
    return json(r.ok ? 200 : 502, { ok: !!r.ok, telegram: r.description || r });
  }

  // --- Telegram webhook
  const sent = event.headers["x-telegram-bot-api-secret-token"] || event.headers["X-Telegram-Bot-Api-Secret-Token"] || "";
  const want = hookSecret();
  if (!BOT || !CHAT || sent.length !== want.length || !crypto.timingSafeEqual(Buffer.from(sent), Buffer.from(want))) {
    return json(403, { error: "forbidden" });
  }
  try {
    const cq = b.callback_query;
    if (cq) {
      const chat = String(cq.message && cq.message.chat && cq.message.chat.id);
      if (chat !== CHAT) { await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "Not allowed here" }); return json(200, {}); }
      const [op, ...rest] = String(cq.data || "").split(":");
      const id = cleanId(rest.join(":"));
      const mid = { chat_id: cq.message.chat.id, message_id: cq.message.message_id };
      if (op === "rj") {           // two-step reject: a stray tap can't delete a video
        await tg("editMessageReplyMarkup", { ...mid, reply_markup: { inline_keyboard: [[
          { text: "Yes, delete it", callback_data: `rjy:${id}`.slice(0, 64) }, { text: "Cancel", callback_data: `cx:${id}`.slice(0, 64) }]] } });
        await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "Tap again to confirm" });
      } else if (op === "cx") {
        await tg("editMessageReplyMarkup", { ...mid, reply_markup: { inline_keyboard: [[
          { text: "✅ Approve & post", callback_data: `ap:${id}`.slice(0, 64) }, { text: "🗑 Reject", callback_data: `rj:${id}`.slice(0, 64) }]] } });
        await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "Cancelled" });
      } else if (op === "ap" || op === "rjy") {
        const text = await act(id, op === "ap" ? "approve" : "reject");
        await tg("editMessageReplyMarkup", { ...mid, reply_markup: { inline_keyboard: [[
          { text: op === "ap" ? "✅ Approved - posting…" : "🗑 Rejected", callback_data: "noop" }]] } });
        await tg("answerCallbackQuery", { callback_query_id: cq.id, text: text.slice(0, 190) });
      } else if (op === "tst") {               // fix-10: 📖 Story button on a topic -> a story video from that idea
        const day = String(rest[0] || "").replace(/\D/g, "").slice(0, 8);
        const iso = day.length === 8 ? `${day.slice(0, 4)}-${day.slice(4, 6)}-${day.slice(6, 8)}` : "";
        const data = iso ? await getJson(`data/trends/${iso}.json`, null) : null;
        const t = data && findTopic(data, parseInt(rest[1], 10));
        if (!t || !t.topic) { await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "This topic list has expired" }); return json(200, {}); }
        const r = ST.storyOptions({ idea: `A short family story about: ${t.topic}`, language: rest[2] === "ml" ? "ml" : "en" });
        await dispatch("manual.yml", { mode: "short", niche: "", trend: "false", topic: "", seconds: "", style: "flat-cartoon",
          video_format: "", post: "verify", links: "", options: JSON.stringify(r.options) });
        await tg("answerCallbackQuery", { callback_query_id: cq.id, text: `Started a story: ${t.topic}`.slice(0, 190) });
      } else if (op === "ts" || op === "tl" || op === "tsm") {   // fix-7 radar: Make Short / Long (fix-8: tsm = Malayalam Short)
        const day = String(rest[0] || "").replace(/\D/g, "").slice(0, 8);
        const n = parseInt(rest[1], 10);
        const iso = day.length === 8 ? `${day.slice(0, 4)}-${day.slice(4, 6)}-${day.slice(6, 8)}` : "";
        const data = iso ? await getJson(`data/trends/${iso}.json`, null) : null;
        const t = data && findTopic(data, n);      // fix-8: also pool / shuffled topics
        if (!t || !t.topic) {
          await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "This topic list has expired" });
          return json(200, {});
        }
        const mode = op === "tl" ? "long" : "short";
        const ml = op === "tsm";
        const what = ml ? "Malayalam Short" : (mode === "short" ? "Short" : "long video");
        await dispatch("manual.yml", { mode, niche: "", trend: "false", topic: String(t.topic).slice(0, 200), seconds: "",
          style: "", video_format: "", post: "verify", links: "",
          ...(ml ? { options: JSON.stringify({ language: "ml", captions: "ml", voice: "male" }) } : {}) });
        await tg("answerCallbackQuery", { callback_query_id: cq.id, text: `Started a ${what}: ${t.topic}`.slice(0, 190) });
        await tg("sendMessage", { chat_id: cq.message.chat.id,
          text: `\u{1F3AC} Started a ${what} about "${t.topic}" (topic locked). ` +
                "It will arrive here for approval (verify before post)." });
      } else if (op === "tm") {                 // fix-8 "More topics": a fresh, different set (no Actions minutes)
        await tg("answerCallbackQuery", { callback_query_id: cq.id, text: "Finding fresh topics…" });
        const r = await shuffle({ n: 6 });
        const day = String(r.date).replace(/-/g, "");
        const esc = (s) => String(s || "").replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
        if (!r.topics.length) {
          await tg("sendMessage", { chat_id: cq.message.chat.id, text: "No new safe topics right now - try again later." });
        } else {
          const rows = r.topics.flatMap((t) => [[
            { text: `▶ Short: ${t.topic.slice(0, 22)}`, callback_data: `ts:${day}:${t.id}` },
            { text: `🎬 Long: ${t.topic.slice(0, 22)}`, callback_data: `tl:${day}:${t.id}` }],
            [{ text: `🌴 മലയാളം Short: ${t.topic.slice(0, 18)}`, callback_data: `tsm:${day}:${t.id}` },
             { text: "📖 Story", callback_data: `tst:${day}:${t.id}` }]]);
          rows.push([{ text: "🔀 More topics", callback_data: "tm" }]);
          await tg("sendMessage", { chat_id: cq.message.chat.id, parse_mode: "HTML", disable_web_page_preview: true,
            text: ["🔀 <b>More trending topics</b>", ...r.topics.map((t, i) => `${i + 1}. <b>${esc(t.topic)}</b> - ${esc(t.why)} <i>[${esc(t.source)}]</i>`)]
              .join("\n").slice(0, 4000), reply_markup: { inline_keyboard: rows } });
        }
      } else {
        await tg("answerCallbackQuery", { callback_query_id: cq.id });
      }
      return json(200, {});
    }
    const m = b.message || b.channel_post;
    if (m && m.text && String(m.chat && m.chat.id) === CHAT) {
      const [cmd, arg] = m.text.trim().split(/\s+/, 2);
      const c = cmd.split("@")[0].toLowerCase();
      let reply = null;
      const sc = ST.parseStoryCommand(m.text);
      if (sc) {                                   // fix-10: "/story <idea>" | "/mlstory <idea>" (or a script on new lines)
        if (!sc.idea && !sc.script) {
          reply = "\u{1F4D6} Story video: /story <idea> (English) or /mlstory <idea> (Malayalam). Or send a script after the command on new lines:\nName: line\nOther name: line";
        } else {
          const r = ST.storyOptions(sc);
          if (r.error) reply = r.error;
          else {
            if (r.script) {
              const path = `data/scripts/${Date.now()}-story.txt`;
              await putFile(path, r.script + "\n", "Story script from Telegram");
              r.options.script = path;
            }
            await dispatch("manual.yml", { mode: sc.mode, niche: "", trend: "false", topic: "", seconds: "", style: "flat-cartoon",
              video_format: "", post: "verify", links: "", options: JSON.stringify(r.options) });
            reply = `\u{1F4D6} Started a ${sc.language === "ml" ? "Malayalam " : ""}story ${sc.mode === "long" ? "video" : "Short"}${sc.idea ? ` about "${sc.idea}"` : " from your script"}. It will arrive here for approval.`;
          }
        }
      } else if (c === "/ml" || c === "/malayalam") {     // fix-8: "/ml <topic>" = a Malayalam Short (verify before post)
        const topic = m.text.trim().split(/\s+/).slice(1).join(" ").slice(0, 200);
        await dispatch("manual.yml", { mode: "short", niche: "", trend: "false", topic, seconds: "", style: "",
          video_format: "", post: "verify", links: "", options: JSON.stringify({ language: "ml", captions: "ml", voice: "male" }) });
        reply = `\u{1F334} Started a Malayalam Short${topic ? ` about "${topic}"` : ""}. It will arrive here for approval.`;
      } else if (c === "/presets") {              // fix-9: list the saved character / style presets
        const ctl = await getJson("data/control/control.json", {});
        const all = PRE.listPresets(ctl);
        reply = all.length ? "Presets:\n" + all.map((p) => `${p.type === "style" ? "\u{1F3A8}" : "\u{1F9D1}"} ${p.name}`).join("\n") +
          "\n\nUse one: /preset <name> [ml] [long] | <topic>" : "No presets yet - save one in the dashboard (Presets).";
      } else if (c === "/preset") {               // fix-9: "/preset Luna ml | octopus hearts" = one video with that preset
        const cmd2 = PRE.parsePresetCommand(m.text);
        const ctl = await getJson("data/control/control.json", {});
        const pr = PRE.findPreset(ctl, cmd2.query);
        if (!pr) reply = cmd2.query ? `No single preset matches \u201C${cmd2.query}\u201D - see /presets` : "Usage: /preset <name> [ml] [long] | <topic>";
        else {
          await dispatch("manual.yml", { mode: cmd2.mode, niche: "", trend: "false", topic: cmd2.topic, seconds: "", style: "",
            video_format: "", post: "verify", links: "", options: JSON.stringify(PRE.optionsFor(pr, cmd2.ml)) });
          reply = `\u{1F3AC} Started a ${cmd2.ml ? "Malayalam " : ""}${cmd2.mode} with the preset \u201C${pr.name}\u201D${cmd2.topic ? ` about "${cmd2.topic}"` : ""}. It will arrive here for approval.`;
        }
      } else if (c === "/approve" || c === "/reject") {
        const id = cleanId(arg);
        reply = id ? await act(id, c === "/approve" ? "approve" : "reject") : `Usage: ${c} <id> (see /pending)`;
      } else if (c === "/pending") {
        const idx = await getJson("data/store/index.json", { items: [] });
        const items = ((idx && idx.items) || []).filter((x) => x.kind === "approval");
        reply = items.length ? "Waiting for approval:\n" + items.map((x) => `• ${x.title} (${x.mode || "video"}) - /approve ${x.id}`).join("\n")
          : "Nothing waiting for approval.";
      }
      if (reply) await tg("sendMessage", { chat_id: m.chat.id, text: reply.slice(0, 4000) });
    }
    return json(200, {});
  } catch (e) {
    return json(200, { error: e.message });   // 200 so Telegram doesn't retry forever
  }
};
