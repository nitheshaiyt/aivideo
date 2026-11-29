# 🎬 AI Shorts Generator (NidhiVerse Simplified) — 100% free, fully automated

Give it a **niche** once. Every day it picks a **fresh, never-repeated topic**, writes the script, records an AI
voiceover, **animates the whole video as motion graphics in a theme you choose** (or uses AI images), burns in viral-style captions, renders the video and uploads it to
**YouTube** (+ optional **Facebook Page Reels** and **Instagram Reels**) — with zero manual work.

| | Shorts | Long-form |
|---|---|---|
| Format | 1080×1920 vertical, 60–110 s (YouTube allows up to 3 min) | 1920×1080, 5–8 min, chapters |
| Schedule | 4/day, random time in 9–12, 12–15, 15–18, 18–21 IST | Sun / Wed / Fri 8 PM IST |
| Workflow | `.github/workflows/shorts.yml` | `.github/workflows/longform.yml` |
| Extras | myth-vs-fact / Top N / what-if / versus formats (quiz: manual only) | auto-thumbnail, 2–3 Shorts clips per video |

**Everything is free:** GitHub Actions (runner), Google Gemini + Groq free tiers (script LLM), Pollinations.ai (anonymous LLM fallback), Microsoft Edge neural
TTS (`edge-tts`, no key), skia-python (animation renderer), Twemoji icons (CC-BY 4.0), FFmpeg + libass (render/captions), faster-whisper (fallback timings), YouTube Data API,
Meta Graph API, Telegram Bot API (alerts), Wikipedia (fact-check), Netlify free tier (control panel). Optional free keys: Google Gemini, Groq, Pexels.

---

## How it works

```
config/niche.json ──► pick unique topic (LLM) ──► check vs data/history/<niche>.json (fuzzy + keyword overlap)
        │                                                         │ (rejects repeats, asks for more)
        ▼                                                         ▼
 script JSON (hook ≤3 s, facts, "Tell me in the comments!") ─► scenes + image prompts
        ▼
 Edge TTS per scene (word timestamps)
        ▼
 visual_mode = "animated" (default)                  │ visual_mode = "images"
  LLM storyboards each scene from a scene library ─► │  Pollinations image per scene (retries → Pexels → re-crop)
  skia vector renderer draws every frame in the      │  FFmpeg Ken Burns zoom/pan, cuts every ~3–6 s
  theme (themes/<name>.json), synced to the words    │
        ▼
 ASS captions (Anton, white + thick black outline,
 key words yellow, upper-middle, big hook title first 3 s) ─► MP4
        ▼
 title / description / hashtags (#Shorts) / chapters ─► YouTube ─► Facebook Reel ─► Instagram Reel
        ▼
 topic recorded in history ─► committed back to the repo by the workflow
```

### Repo layout
```
generate.py               # main CLI (one video per run; --scheduled / --manual / --mock)
ops.py                    # health, stats, maintenance, approvals, quota, niches, calendar
rerender.py               # re-render a run (or an excerpt) from its timeline, no LLM/TTS calls
tests/                    # offline tests (python -m pytest -q tests)
scripts/commit_data.py    # conflict-safe commit/push of bot data
scripts/dashboard_preview.py  # dashboard with sample data, no secrets
config/niches.json        # global Shorts / Long niche providers (duration + count)
config/calendar.json      # content calendar
data/quota, data/schedule, data/analytics  # quota ledger, slot state, stats/best times/health/A-B
niche.py                  # show / set the niche locally, list history
get_youtube_token.py      # ONE-TIME: get your YouTube refresh token (run on your PC)
config/niche.json         # current niche (changed by the web panel or niche.py)
config/settings.json      # voice, durations, caption style, privacy, similarity thresholds...
data/history/<slug>.json  # every topic made per niche (keeps videos unique)
src/shortsgen/            # llm, writer (topics+scripts), history, tts, visuals, captions, render, metadata, uploaders, pipeline
src/shortsgen/anim/       # animated mode: theme loader, scene library, planner, icons, globe, frame renderer
themes/*.json             # animation "style sheets": flat-cartoon, neon-space, vintage-history (+ your own)
preview_theme.py          # contact sheet of every scene type in a theme (design tool)
retheme.py                # re-render an existing animated run in another theme (no LLM/TTS calls)
assets/fonts/             # Anton, Archivo Black, Lilita One, Poppins, Russo One, Chakra Petch, Abril Fatface,
                          # Courier Prime (all SIL Open Font License, OFL files included)
assets/geo/               # Natural Earth 110m land polygons (public domain) for the globe/map scene
.github/workflows/        # shorts, longform, manual, approve, maintenance (hourly), health (daily)
web/ + netlify/functions/ # Netlify control panel (set niche, generate now, see runs)
```

---

## 🚀 Full automation (NidhiVerse Simplified)

Everything below is free. Each feature lists where it lives and what it can or can't do.

### Posting schedule (IST)
| What | When | How it is posted |
|---|---|---|
| 4 Shorts/day | one random minute inside **09–12, 12–15, 15–18, 18–21** | rendered ~2 h early by cron (07:00/10:00/13:00/16:00 IST), uploaded **private + `status.publishAt`** so YouTube publishes it on time |
| 3 long videos/week | **Sun, Wed, Fri 20:00** | rendered from 17:00 IST, uploaded with `publishAt` 20:00 |
| Long-to-Shorts clips | 2–3 clips cut from every long video, with a link to the long video | stored in the private store; **1 clip per day** at 08:00 or 21:30 IST when quota allows (see quota) |
| Facebook | same time | Reels are uploaded with `video_state=SCHEDULED` + `scheduled_publish_time` (10 min–30 days ahead); otherwise the hourly maintenance job posts it at the right time |
| Instagram | same time | the Graph API has no scheduling, so the hourly maintenance job publishes it from the Facebook copy |

- **Best posting times are learned**: `ops.py stats` (daily) measures views per hour since publishing, by IST hour,
  and writes `data/analytics/best_times.json`. The random minute inside each window is then weighted toward the
  hours that worked best (every hour keeps at least half weight, so it keeps exploring).
- **Content calendar** (`config/calendar.json`, editable in the dashboard): pin a topic/format/series to a date and
  slot, or "next free". Scheduled runs use pinned entries first.
- **Series**: give a calendar entry or a manual run `series` + `part`. Titles get "(Part N)", descriptions link
  earlier parts, and the maintenance job edits older parts to link the new one (`videos.update`, 50 units).

### Formats (auto-rotated, never the same twice in a row)
`quiz` is **off in the automatic rotation** (`settings.formats.short.quiz = 0`); pick it in a manual trigger or set a
weight > 0 to bring it back. `standard`, `quiz` (question card, 3 options, 3-2-1 countdown ring with ticks, reveal with confetti),
`myth_fact` (claim card + MYTH/FACT stamp synced to the spoken word, buzz/ding), `top_list` (Top 5/10 with "#N"
slams), `what_if`, `versus`. Weights: `settings.formats`. Long videos use `standard`, `myth_fact`, `top_list`,
`what_if`.

### Every video gets
- **Thumbnail-style first frame** on Shorts (a 0.55 s poster: world, character, subject, big title), so the
  Shorts feed frame looks like a thumbnail. Long videos get an **auto-thumbnail PNG** (1280×720) uploaded with
  `thumbnails.set`.
- **A/B titles**: the LLM writes an alternative title. After 6 h the maintenance job swaps it in, and after another
  6 h it keeps whichever title earned more views per hour (YouTube's API doesn't expose impression CTR, so
  view velocity is used).
- **Smart hashtags/SEO**: hashtags and tags from the subject, niche, format and trend terms, deduplicated and ordered by
  specificity (YouTube shows the first 3 hashtags above the title), chapters
  on long videos, sources, image credits and the footer lines from `settings.description_footer` (YouTube +
  Facebook links) just before the hashtags. The old Twemoji/music credit line and the "Made with AI assistance"
  line are off (`settings.credit_line` / `settings.ai_disclosure` = false); the API flag `containsSyntheticMedia`
  is still sent.
- **First comment** with a question. YouTube refuses comments on private/scheduled videos (403), so the text is
  queued in `data/schedule/comments/<video id>.json` and the hourly maintenance job posts it as soon as the video is
  public. ⚠️ The API **cannot pin** comments, so pin it in YouTube Studio if you want it pinned.
- **Animated "Subscribe on YouTube + Follow on Facebook" card**: pops in with a bounce, ringing bell, shining
  buttons, a hand taps SUBSCRIBE (→ SUBSCRIBED ✓) then FOLLOW (→ FOLLOWING ✓), confetti and pop/ding sounds. The
  icons are original vector drawings in the platforms' colours, not logo files. 9:16 = centred card with stacked
  buttons and the @handle; 16:9 = compact top banner. **Once per Short (end), twice per long video (mid-video +
  end).** Configure it under `settings.cta`: `seconds`, `short_positions`, `long_positions` (`"end"`, `"mid"`, a
  0–1 fraction or seconds), `headline`, `youtube`, `facebook`, `youtube_done`, `facebook_done`, `handle`.
- **Free music + SFX**: original procedural music (mood picked from the script) **ducked under the narration**
  (sidechain compression), plus pops/whooshes/ticks/dings/buzzes synced to the animation. No copyrighted audio.
- **Character voices**: each character role gets its own Edge-TTS voice (`settings.character_voices`).
- **Fact-check**: a second AI (a different provider/model) checks each claim against Wikipedia extracts, fixes what
  it can, and rewrites the script once if major claims are unsupported. Otherwise the run fails safely and alerts
  you. Sources go in the description.
- **Watermark** "NidhiVerse Simplified" at low opacity, **0.2 s video and audio fade-in/out**.
- **Upload settings**: title, description, tags, category, thumbnail, `containsSyntheticMedia: true`,
  `selfDeclaredMadeForKids: false`. After the publish time, `verify_public` checks the video really is **public**,
  fixes it, and alerts you on Telegram if it couldn't.
- **Unique**: every topic is checked against a channel-wide index (Shorts, long videos and clips together) and the
  niche history.

### AI cartoon subjects (Pollinations) — manual only
Pollinations drawings are used **only** when you pick the style **"AI cartoon subjects"** in a manual trigger.
Every other run (manual with another style or blank, and all scheduled runs) auto-picks the best animation theme
(space → neon-space, history → vintage-history, otherwise flat-cartoon), and subject pictures come from emojis or
openly licensed Commons/Openverse images. AI drawings saved in the library are ignored outside AI-cartoon runs.

### Niches
- **Default pool** (`config/niche.json`): always in the rotation.
- **Global Shorts provider** and **global Long provider** (`config/niches.json`, dashboard → Niches): add as many
  niches as you like, each with a **duration** (`3d`, `7 days`, `2 weeks`, `14w`) and a **count** (max videos, 0 =
  unlimited).
  - **With a count**, the count is spread randomly over the window's slots. Example: 7 days = 28 Short slots and
    count 10 → 10 random Shorts use the global niche, 18 use the default pool. Count 28 → all 28. The count is
    always met (the chance rises as the window runs out).
  - **Without a count**, each slot picks randomly between the default pool and the unlimited global niches.
  - Several global niches can be active at once. Catchy-topic scoring, the 8-week subject cooldown, category
    rotation, trend rules (max 2 of the 4 daily Shorts) and the uniqueness check apply to every niche.

### Manual trigger (dashboard)
Short or Long → niche (default pool, preset, type any niche, or **viral news / trending**) → optional topic →
optional length → optional style (blank = auto-picked) → optional format → **Direct post** or **Verify before post**.
- *Verify before post*: the video is rendered, sent to your **Telegram** (bots can send files up to 50 MB; bigger
  files get a link), and stored privately on GitHub as a **draft release** (draft releases are visible only to
  people with push access, even in a public repo). Open the dashboard → **Waiting for approval** → download it →
  **Approve & post** (or Reject, which frees the topic).

### Alerts, health and the dashboard
- **Telegram** (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`): every upload, every error (with the run link), daily
  stats, health problems, and token expiry warnings.
- **Health job** (daily 06:00 IST): refreshes the YouTube token (keeps it in use), checks the Facebook Page token with
  `debug_token` (warns 7 days before expiry), Pollinations, Wikipedia, Commons, Trends, Edge TTS and quota.
- **Stats job** (daily 22:00 IST): views/likes/comments per video, per niche, per format, top videos → dashboard +
  Telegram summary.
- **Auto-retry**: every step (LLM, TTS, upload, Graph calls) retries with backoff, and the whole scheduled run
  retries once with a new topic.
- **Dashboard** (Netlify): Overview (KPIs, by niche, top videos, health, quota bar, best hours), Manual trigger,
  Approvals + clip backlog, Niches, Calendar, Runs. Password check happens **server-side** in a Netlify Function and
  sets an **HMAC-signed HttpOnly, Secure, SameSite=Strict cookie** (12 h). No secret ever reaches the browser.
  Screenshot: `docs/dashboard.png` (local preview with sample data: `python scripts/dashboard_preview.py`).

  ![Dashboard](docs/dashboard.png)

### 📊 YouTube quota budgeter (10,000 units/day)
Costs: upload `videos.insert` 1,600 · `thumbnails.set` 50 · `commentThreads.insert` 50 · `videos.update` 50 ·
`videos.list`/`channels.list` 1. The day resets at **midnight Pacific** (13:30 IST in winter, 12:30 IST in
summer). Each run writes its spend to `data/quota/<pacific-day>/<run>.json` (no git conflicts) and checks the total
before every call.

| Day | Plan | Units |
|---|---|---|
| Sun/Wed/Fri | 4 Shorts (4×1,700 with thumbnail + comment) + 1 long (1,700) + upkeep (A/B, verify, stats ≈400) | ≈8,900 |
| Mon/Tue/Thu/Sat | 4 Shorts + upkeep + **1 clip** (1,650) from the backlog when there is one | ≈8,850 |

`python ops.py plan-week` simulates the week: each long adds 3 clips (9/week), and up to ~11 clips/week can be
posted, so the backlog stays small.

Priority when quota is tight: scheduled Shorts > long > manual > clips > A/B swaps/comments/cross-links.
If the clip backlog grows beyond 3, the 09–12 slot posts a clip instead of a fresh Short (max once a day).
`python ops.py quota` shows today's usage and `python ops.py plan-week` shows the weekly plan.
**To post more**, request a quota increase (free): Google Cloud console → *IAM & Admin → Quotas* (YouTube Data API
v3, "Queries per day") → or the [YouTube API Services audit & quota extension form](https://support.google.com/youtube/contact/yt_api_form).
Describe it as an uploader for your own channel and list the daily calls above. The same form also completes the
**audit that lifts the private-only lock** on new API projects.

### API limitations (honest list)
- **Pinning comments**: not possible via the YouTube API; the bot only posts the first comment.
- **Shorts thumbnails**: `thumbnails.set` works for Shorts (needs a phone-verified channel), but the Shorts *feed*
  shows a video frame, which is why Shorts open with the thumbnail-style poster frame. Thumbnails must be ≤2 MB
  (auto-converted to JPEG).
- **Unaudited API projects** (created after July 2020) can only upload **private** videos until the audit passes.
  `verify_public` will alert you if this happens.
- **Refresh token**: it never expires only when the OAuth app is **In production** and the token is used regularly
  (the daily health job uses it). In Testing mode it expires after 7 days. It is revoked if you change your Google
  password with Gmail scopes (not used here) or remove access.
- **Facebook Page token**: a Page token made from a long-lived user token shows "Expires: Never", but it is
  invalidated if you change your password or remove the app. The health job checks it daily.
- **Instagram**: no scheduled publishing through the API, so it is posted at publish time by the maintenance job.
- **Impression CTR** isn't available from the API, so A/B testing uses views per hour.
- GitHub cron can start 5–30 min late, so Shorts are rendered ~2 h early and scheduled with `publishAt`.
- Scheduled workflows are disabled after 60 days without repo activity; the bot's data commits keep it active.

### 💳 Netlify settings that save credits (no AI credits wasted)
Netlify's credit plans charge **15 credits per production deploy** (Free plan: 300 credits/month, hard limit,
never billed), plus small amounts for function compute, web requests and bandwidth. **AI features** (AI Gateway,
Agent Runners, "Why did it fail?") are **on by default** and also draw credits. This repo is set up so the dashboard
uses only a few credits a month:
- **In this repo (already done):** no build command; `netlify.toml` cancels every build that doesn't change `web/`,
  `netlify/` or `netlify.toml`; all bot and dashboard data commits carry `[skip netlify]`; deploy previews and
  branch deploys are skipped; video downloads redirect to GitHub (no Netlify bandwidth); stats responses are cached
  in the browser for 2 min; the functions call no AI model, so AI Gateway is never used.
- **In the Netlify UI (do once):**
  1. *Team settings → AI enablement → Configure →* **turn AI features off**. This disables AI Gateway, Agent
     Runners and AI deploy diagnosis, so nothing can spend AI credits.
  2. *Project configuration → Build & deploy → Branches and deploy contexts →* Branch deploys **None**, Deploy
     previews **None**.
  3. *Project configuration → Build & deploy → Continuous deployment →* keep **Auto publishing** on, but don't
     click "Clear cache and deploy" unless needed (each one is a production deploy).
  4. Don't add Netlify Forms, Edge Functions, Image CDN or the Netlify Database (not used).
  5. Free plan: auto recharge doesn't exist, so you can never be charged. Watch *Usage & billing* the first month.

---

## ✅ Go-live checklist
1. **Repo**: push this folder to GitHub (public recommended for unlimited Actions minutes). Settings → Actions →
   General → **Read and write permissions**.
2. **YouTube**: Google Cloud project → enable **YouTube Data API v3** → OAuth consent
   screen → **Publish app (In production)** → Desktop client → run `python get_youtube_token.py` (asks for upload,
   force-ssl and analytics read scopes) → secrets `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`,
   `YOUTUBE_REFRESH_TOKEN`. Verify the channel by phone (custom thumbnails). Submit the **API audit form** so
   uploads can be public.
3. **Facebook/Instagram**: secrets `FB_PAGE_ID`, `FB_PAGE_TOKEN` (never-expiring Page token), optional `FB_APP_ID`,
   `FB_APP_SECRET` (used for the daily `debug_token` check), optional `IG_USER_ID`.
4. **Telegram**: talk to @BotFather → `/newbot` → token = `TELEGRAM_BOT_TOKEN`. Send your bot a message, open
   `https://api.telegram.org/bot<TOKEN>/getUpdates` → `chat.id` = `TELEGRAM_CHAT_ID`.
5. **AI keys** (optional, free): `GEMINI_API_KEY`, `GROQ_API_KEY` (used as the second, fact-checking AI),
   `POLLINATIONS_TOKEN` (needed only for the "AI cartoon subjects" manual style), `PEXELS_API_KEY`.
6. **Variables**: `DASHBOARD_URL` (your Netlify URL, used in Telegram links), optional `YOUTUBE_PRIVACY`,
   `LLM_PROVIDER`, `THEME`.
7. **Netlify**: import the repo → env vars `ADMIN_PASSWORD` (strong), `SESSION_SECRET` (random 32+ chars:
   `python -c "import secrets;print(secrets.token_hex(32))"`), `GITHUB_REPO` = `owner/ai-shorts-generator`,
   `GITHUB_TOKEN` (fine-grained PAT: this repo only, **Contents: Read and write**, **Actions: Read and write**),
   optional `GITHUB_BRANCH` → redeploy. Then apply the credit-saving settings above (turn AI features off).
8. **Test**: Actions → *Manual video* → post `verify` → check Telegram + dashboard approval → *Approve & post*.
   Then Actions → *Health check* → all green on Telegram.
9. Leave it: Shorts (4/day), long videos (Sun/Wed/Fri), maintenance (hourly), health + stats (daily) run by
   themselves.

---

## 🎨 Animated mode & themes

By default every video is a **fully animated 2D cartoon explainer**, with no stock photos or AI images. For each
narration scene the LLM acts as a storyboard artist: it picks a shot from the **scene library** and composes it from
characters, a world (background), effects and objects. Labels, numbers and objects pop in **exactly when the
narrator says them**, and the characters lip-sync to the Edge-TTS word timings.

**Story shots (`story`, the default, at least half of every video)**
- **Rigged vector characters**: head, body, two-bone-IK arms, legs, hands, hair, outfit and hat; blinking, eye
  gaze that follows objects or the other character, and mouth shapes from the spoken vowels.
  - Roles: `narrator`, `scientist`, `explorer`, `kid`, `astronaut`, `diver`, `pharaoh`, `knight`, `king`, `viking`,
    `pirate`, `caveman`, `roman`, `doctor`, `engineer` (fuzzy names such as "marine biologist" are mapped to the
    nearest role). A role keeps the same look for the whole video.
  - Poses: `idle`, `point`, `present`, `wave`, `walk`, `shrug`, `gasp`, `think`, `cheer`, `hold`.
  - Expressions: `happy`, `surprised`, `worried`, `thinking` (with synonyms such as "shocked" mapped to these).
  - Props come with the outfit: flask, magnifier, clipboard, telescope, scepter, crook, scroll, sword, club, axe, wrench.
- **Illustrated parallax worlds**: `city`, `ocean` (underwater), `space` (moon surface), `forest`, `jungle`, `desert`,
  `mountains`, `ruins`, `lab`, `sky`, `prehistoric`. They are built from 3–5 layers that move at different depths,
  plus live details such as twinkling stars, drifting clouds, swaying kelp and light rays.
- **Topic effects** (24): `rain`, `snow`, `bubbles`, `sparkles`, `embers`, `leaves`, `dust`, `wind`, `waves`,
  `fire`, `explosion`, `plant` (grows), `orbit` (planets), `lightning`, `volcano`, `tornado`, `smoke`, `gears`, `dna`,
  `atom`, `fish`, `birds`, `meteor`, `dino`. Explosions, volcanoes and lightning shake the camera.
- **Objects** (any emoji) interact with the scene: `hold` (in the character's hand), `show`, `pop`, `orbit` (around
  the character), `fall` (bounces and squashes), `grow`, `fly`, `swim`.
- **Motion polish**:
  - Characters drop in with anticipation, stretch and squash; poses blend in with overshoot.
  - Secondary motion on hair, coat and hat.
  - Camera: `zoom_in`, `zoom_out`, `pan`, `shake`, `still`, plus a punch-in when the key object appears.
  - **Match cuts**: two shots in the same world keep the background moving while the characters slide over.
  - Other cuts use the theme's transition set: circle wipe, whip pan with speed lines, zoom, glitch, iris, slide.

**Data shots** are accents for numbers, places and dates. Each one is drawn over the world, dimmed:

| Scene | Used for |
|---|---|
| `title` | hook title with emoji badge and sunburst |
| `counter` | big number counting up (`>400 million years`) |
| `bars` | animated bar chart comparing 2–4 things |
| `globe` | spinning 3D Earth (Natural Earth data) with pins and a flight path between places |
| `timeline` | dates drawn along a line |
| `process` | step-by-step diagram with arrows |
| `scale` | size comparison (small vs big, ×N) |
| `fact_card` / `quote` | headline card |
| `versus` | A vs B split panels |

Older `icon` and `character` specs are converted to story shots automatically. The planner limits data types,
never uses the same data type 3 times in a row, always starts with the title, and ends with a story shot of the
narrator waving with a "COMMENT BELOW!" bubble.

Storyboard schema (one spec per scene; `n` is the scene number, used to keep the visuals in sync even when the LLM
skips one):
```json
{"world": "space", "scenes": [
  {"n": 2, "type": "story", "bg": "space", "camera": "zoom_in", "label": "Open space",
   "characters": [{"role": "astronaut", "pose": "gasp", "expression": "worried", "say": "Open space!"}],
   "effects": ["orbit", "sparkles"],
   "objects": [{"emoji": "☀️", "action": "show", "label": "UV radiation"}]},
  {"n": 3, "type": "counter", "bg": "space", "value": 2007, "label": "FOTON-M3", "emoji": "🚀"}]}
```

**Engine: Python + [skia-python](https://github.com/kyamagu/skia-python)**, the 2D graphics library behind
Chrome and Android. It installs as a single pip wheel and draws anti-aliased vectors, SVG icons and text quickly
on a plain CPU. Frames go straight into FFmpeg, and several processes render frame ranges in parallel. Why not
the alternatives:
- **Remotion** needs Node plus headless Chromium, renders slowly on 2–4 vCPU, and its license is not free for
  companies.
- **Manim** needs LaTeX and Cairo, and renders far too slowly for 4 videos a day.
- **Blender** is a huge install and takes minutes per second of video on a CPU.

### Choosing a theme
Highest priority first:
1. CLI `--theme`
2. Workflow input or `THEME` repo variable
3. `"theme"` in `config/niche.json` (set it from the web panel or `niche.py set ... --theme neon-space`)
4. `"theme"` in `config/settings.json`

`visual_mode` (`animated` / `images`) follows the same order (`--visual-mode`, `VISUAL_MODE`).

| Theme | Look |
|---|---|
| `flat-cartoon` (default) | bright Kurzgesagt-style flat cartoon, bouncy pops, circle-wipe transitions |
| `neon-space` | dark synthwave space, glowing neon strokes, starfield and grid, glitch transitions, scanlines |
| `vintage-history` | aged paper, sepia stamps, serif and typewriter fonts, iris transitions, film grain and flicker |

```bash
python niche.py themes                               # list themes
python generate.py --mode short --theme neon-space --dry-run
python preview_theme.py --theme vintage-history      # contact sheet -> output/theme-previews/
python retheme.py output/runs/<run> --theme neon-space --seconds 20   # same video, other theme
```

### Make your own theme (no code)
1. Copy `themes/flat-cartoon.json` to `themes/my-theme.json`. Any key you leave out falls back to flat-cartoon.
2. Edit the keys:
   - `palette`: hex colours for the background gradient, primary/secondary/accent, text, cards, chart series,
     land/ocean
   - `background.style`: `blobs` | `stars` | `paper`
   - `fonts`: any `.ttf` in `assets/fonts`
   - `stroke`: line width, outline colour, corner radius, glow, drop shadow
   - `icons.style`: `sticker` (white outline) | `glow` (neon) | `stamp` (sepia, tinted)
   - `character`: mascot colours
   - `motion`: `entrance` = `pop` | `slide_up` | `flicker_zoom` | `fade_zoom`; `idle` = `float` | `hover` | `sway`;
     `camera` = `drift` | `push` | `pan`; plus easing and stagger
   - `transition.style`: `circle` | `glitch` | `iris` | `slide` | `whip` | `zoom`; `transition.styles`: the list the
     cuts cycle through (cuts within the same world are always match cuts)
   - `world`: how the illustrated backgrounds are styled: `tint` + `amount` (colour grade), `night` (stars),
     `outline` + `outline_width`, `glow`, `saturation`, `dim_data` (how much the world is dimmed behind data shots)
   - `rig`: how the characters are styled: `outline`, `outline_scale`, `glow`, `tint` + `amount`, `blush`
   - `caption`: font, sizes, colours, keyword colour, outline, position
   - `overlay`: `grain`, `vignette`, `scanlines`, `sepia`, `flicker`
3. Check it with `python preview_theme.py --theme my-theme`. Add `--landscape` for long-form, `--only story` for the
   cartoon shots, `--only data` for the data shots.
4. Commit the file. The theme then appears in the Netlify panel's theme dropdown automatically.

### Render time vs free Actions minutes
Measured with the rich 2D cartoon mode (`RENDER_WORKERS=4`): a 72 s Short (2,147 frames, 1080×1920) renders its
animation in ~28 s (~75–80 fps). The full render with captions and audio takes ~44 s, and the whole pipeline (LLM,
TTS, render) ~1.7 min. In CPU terms that is ~55–80 ms per frame (worlds ~15–30 ms, ~4 ms per character, plus
effects). The neon theme's glow costs ~30 % more. A 94 s landscape test in vintage-history took 2.4 min, because its
grain and flicker overlays are heavier; a 6 min long video takes ~10–12 min locally. Expected on GitHub runners:

| | Public repo (4 vCPU) | Private repo (2 vCPU) |
|---|---|---|
| Short, animated | ~4–6 min per job including setup | ~6–8 min |
| Long (5–8 min), animated | ~15–25 min | ~25–40 min |
| Short, images mode | ~8–12 min (waits on the image API) | same |

Monthly totals:
- 4 Shorts/day plus 3 long/week ≈ **1,200–1,500 min/month** on a private repo, which fits the free 2,000 minutes
  but leaves little room for manual runs.
- On a public repo, minutes are unlimited.
- Set the `RENDER_WORKERS` variable to change parallelism (default: number of CPUs).

Icons are [Twemoji](https://github.com/jdecked/twemoji) SVGs (graphics CC-BY 4.0). They are downloaded from the
jsDelivr CDN the first time and cached in `data/icon-cache` (the workflow caches that folder). The required
credit line in descriptions is now **off** (`settings.credit_line: false`, at your request). CC-BY 4.0 asks for
attribution, so add one line such as "Emoji graphics: Twemoji (CC-BY 4.0)" to the channel's About section, or set
`credit_line` back to `true`.

### Truthful subject pictures (asset resolver)
**Default (keyless): real pictures first.** With `settings.assets.prefer_real_pictures: true` (env
`ASSET_PREFER_REAL`), up to `assets.max_subjects` (6) subjects per video are swapped from emoji to a real
Wikimedia Commons / Wikipedia picture: specific subjects (the Moon, a tardigrade, the Colosseum) as a cut-out,
or as a rounded **photo card** when no clean cut-out exists (`ASSET_CARD_FALLBACK=1`). "Picturable" generic
subjects (ocean, volcano, forest) become photo cards. Round subjects such as planets are allowed to be discs. An
emoji stays only where no suitable openly licensed picture exists. Requests use a descriptive Wikimedia
User-Agent; set the `WIKI_CONTACT` variable to your email/URL to follow Wikimedia's policy fully.

Emojis are fine for generic ideas (🔥 fire, ⏰ clock), but there is no emoji for a tardigrade, a mantis shrimp or
the Colosseum. Showing 🐻‍❄️ for a "water bear" looks wrong, so every storyboard goes through a picture check:
1. The planner tags each object with a `subject` and `specific: true|false`. After planning, one LLM review checks
   **every** emoji in the video and decides three things: what real subject it is meant to show, whether that
   subject is generic or specific, and whether the emoji truly depicts it.
2. A specific subject whose emoji is wrong gets a real picture (`src/shortsgen/anim/assets.py`), in this order:
   - **a. AI cutout (Pollinations).** The prompt is styled to the theme (`assets.prompt_style` in the theme JSON)
     and asks for a plain background, which is then keyed out. This runs **only in a manual run with the
     "AI cartoon subjects" style** and a free `POLLINATIONS_TOKEN` secret (sign up at enter.pollinations.ai). The anonymous endpoint now serves a low-quality model with a
     watermark that rarely draws niche subjects correctly (tested: it drew a bear instead of a tardigrade). Set
     `ASSET_AI_ANON=1` to try it anyway.
   - **b. Openly licensed image** from **Wikimedia Commons** or **Openverse**. Only CC0, public domain, CC BY and
     CC BY-SA are accepted. The LLM picks the most suitable files from their titles and descriptions. The
     background is removed with the free **u2netp** model (4.6 MB ONNX on onnxruntime, cached by the workflows) or
     by keying a solid background. Small detached bits (figure letters, labels) are dropped. Author, license and
     link go into the video description under "Image credits".
   - **c.** If nothing passes, a story object is **dropped**, and a data badge shows a neutral ✨. An emoji is never
     used to fake a specific subject.
3. **Quality gate.** Each cutout needs one main blob and sensible coverage. It must not be a disc (such as a
   microscope's field of view) or a rectangular chunk of background, and must not be cut off at the edges. When a
   free vision model is configured (`GEMINI_API_KEY` or `POLLINATIONS_TOKEN`), it is also asked "does this picture
   show a <subject>?". Without a key there is no vision check, only these heuristics.
4. **Library.** Accepted pictures are saved as `assets/library/<slug>.<style>.webp` (≤150 KB) plus a `.json` with
   source, license, author, link, aliases and quality. The workflows commit the library back, so a recurring
   subject looks the same in every video and isn't downloaded again.
5. **Styling.** Cutouts animate like any object: hold, pop, orbit, swim, fly, fall, labels, and also in counters,
   timelines and versus panels. They get the theme's sticker outline, an ink line and a soft shadow so they blend
   with the cartoon (sepia in vintage, glow in neon).

Settings (`config/settings.json`): `"assets": {"enabled": true, "max_subjects": 4}`. The variable
`ASSET_SOURCES=ai,commons,openverse` sets the order of sources.

## 🧲 Catchy, non-repetitive topics
Every run picks its topic in a small contest instead of taking the first idea:
1. **Category rotation.** Categories are ordered by how rarely they were used in the last 10 videos
   (`topics.category_window`). The category of the previous video is never used again back-to-back.
2. **Candidates.** The LLM brainstorms 12 specific, true, visual ideas (`topics.candidates`) spread over those
   categories. Each idea has an angle, a category and a core `subject`. Trend candidates join the same pool (see
   below).
3. **Rejection.** A candidate is dropped when any of these hold:
   - the fuzzy + keyword check finds a similar past topic or title;
   - the same core subject was covered within 8 weeks (`topics.history_weeks_same_subject`), so there are no two
     tardigrade videos a week apart;
   - it is in the same category as the last video.
4. **Scoring.** An LLM rubric rates each candidate 0–10 on curiosity gap, surprise/wow, hook strength, broad
   appeal and visual potential. Bonuses are added for trends (+1.5, `trends.timeliness_bonus`) and for the
   least-used category (+0.4). The top scorer wins.
5. **History.** Topic, title, hook, subject, category, score and trend info are saved to the history (and
   `topic.json` in the run folder).
6. **Titles and hooks.** The prompts ask for curiosity-gap titles: numbers, contradictions, "Why/How", "You won't
   believe…" only when it is true. They must deliver what they promise: no fake urgency, no bait, no all-caps
   titles.

## 📈 Trending topics (safe, grounded)
`src/shortsgen/trends.py` uses only free sources that need no key:
- **Google Trends** daily trending RSS for several geos (`trends.geos`: US, IN, GB).
- **Wikipedia** most-viewed articles (Wikimedia Pageviews API).
- **Reddit** top of the day for r/worldnews, r/science, r/space and r/todayilearned. Reddit often blocks cloud IPs;
  that is ignored.
- **Google News** RSS (Science + top stories).

Each run works through these steps:
1. **Safety pre-filter.** Fetched items pass a keyword filter that removes victims, disasters, violence, crime,
   politics and elections, health or medical claims, minors, celebrity private life, conspiracy, gambling and
   finance.
2. **LLM policy filter.** The LLM keeps at most 4 that fit the niche, follow YouTube/Facebook guidelines and can be
   told as an evergreen fact angle ("5 facts about the comet everyone is talking about").
3. **Grounding.** Each kept trend must have a Wikipedia article. Its summary and the news headline are passed into
   the script prompt as **SOURCE FACTS**: every specific claim must come from them, with neutral wording. The
   Wikipedia and news links are listed under "Sources:" in the description.
4. **Scoring.** Trend candidates compete in the scorer with the timeliness bonus.
5. **Quota.** At most `trends.max_per_day_short` (default 2 of the 4 daily Shorts) and `trends.max_per_week_long`
   (default 1) are trend-based.
6. **Fallback.** If no safe trend qualifies, the run uses evergreen topics.

Disable trends with `"trends": {"enabled": false}`.

**Disclosure and credits.** Every description ends with:
- sources (for trend videos);
- image credits (Commons/Openverse);
- the Twemoji credit;
- an AI-assistance line (AI-written script, AI voice, plus AI images when used).

YouTube's "altered or synthetic content" flag (`containsSyntheticMedia`) is controlled by
`youtube.contains_synthetic_media`. The default `"auto"` turns it on whenever AI-generated imagery is used (images
mode or AI cutouts); set it to `true` to always disclose. The tool never uses copyrighted footage or music: visuals
are procedural, Twemoji or openly licensed, and music is your own file or none.

---

## Step-by-step setup (≈45 min, one time)

### 0. Prerequisites on your Windows PC
- [Python 3.11+](https://www.python.org/downloads/) (tick "Add to PATH"), [Git](https://git-scm.com/download/win)
- FFmpeg (only for local tests): `winget install Gyan.FFmpeg`

### 1. Create the GitHub repo and push
1. On GitHub (NitheshT) → **New repository** → name `ai-shorts-generator`.
   - **Public** = unlimited free Actions minutes (recommended; secrets stay secret, only code/history is public).
   - **Private** = 2,000 free minutes/month (see limits below — 4 Shorts/day + 3 long/week is close to that).
   - Don't add a README/license (this repo already has them).
2. In PowerShell, inside the unzipped folder:
   ```powershell
   git init -b main        # skip if the folder already has .git
   git add .
   git commit -m "Initial commit"
   git remote add origin https://github.com/NitheshT/ai-shorts-generator.git
   git push -u origin main
   ```
3. Repo → **Settings → Actions → General → Workflow permissions** → choose **Read and write permissions** → Save
   (lets the workflow commit `data/history`).

### 2. (Optional but recommended) free AI keys
Script LLM order: **Gemini → Groq → Pollinations (anonymous)**. Each provider tries a chain of current models and
moves on if one is retired, busy (429/503) or unauthorised:
Gemini `gemini-3.5-flash`, `gemini-3.5-flash-lite`, `gemini-3.8-flash`, `gemini-flash-latest` (the 2.5 models are
closed to new users) · Groq `openai/gpt-oss-120b`, `qwen/qwen3.8-27b`, `openai/gpt-oss-20b` (Llama 3.3 70B was
retired) · Pollinations `openai`, `openai-fast` with **no token** (dropped automatically if it starts asking for one).
Pin your own with the variables `GEMINI_MODEL` / `GROQ_MODEL` (comma lists), reorder with `LLM_PROVIDER`.
- **Gemini**: https://aistudio.google.com/apikey → *Create API key* → secret `GEMINI_API_KEY`
- **Groq**: https://console.groq.com/keys → secret `GROQ_API_KEY`
- **Pollinations token** (`sk_…`, from https://enter.pollinations.ai): used **only** by the manual "AI cartoon
  subjects" style (images on gen.pollinations.ai), never by normal runs or text calls. It needs pollen balance:
  a "Quest balance only" key answers 402. Secret `POLLINATIONS_TOKEN`.
- **Pexels** (stock-photo fallback): https://www.pexels.com/api/ → secret `PEXELS_API_KEY`

To make Gemini the *first* choice, add a repo **variable** (not secret) `LLM_PROVIDER=gemini`.

### 3. YouTube upload access (Google Cloud, free)
1. Go to https://console.cloud.google.com → project picker → **New project** → `samsonflix-shorts` → Create.
2. **APIs & Services → Library** → search **YouTube Data API v3** → **Enable**.
3. **Google Auth Platform** (APIs & Services → OAuth consent screen) → **Get started**:
   App name `SamsonFlix Uploader`, your email as support email → Audience **External** → contact email → Create.
4. **Audience** → add your Google account under **Test users**, then click **Publish app** → *In production*.
   (In "Testing" mode refresh tokens expire after 7 days. You don't need Google verification for your own use —
   you'll just see an "unverified app" warning once: click *Advanced → Go to SamsonFlix Uploader*.)
5. **Clients → Create client** → Application type **Desktop app** → Create → **Download JSON**.
   Save it next to `get_youtube_token.py` as `client_secret.json` (git-ignored — never commit it).
6. On your PC:
   ```powershell
   py -m pip install google-auth-oauthlib
   py get_youtube_token.py
   ```
   The browser opens → pick the account and the **SamsonFlix** channel → Allow. It prints three values.
7. Add them as GitHub secrets (step 5): `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN`.

> ⚠️ **Important YouTube API rule:** videos uploaded through an **unaudited** API project created after
> July 2020 are **locked to Private**. To publish publicly via the API, submit the free
> [YouTube API Services audit form](https://support.google.com/youtube/contact/yt_api_form) (describe it as a
> personal tool that uploads your own channel's videos). Until it's approved, set repo variable
> `YOUTUBE_PRIVACY=private` and make videos public manually in YouTube Studio if needed.

### 4. Facebook Page Reels (+ optional Instagram)
You need a **Facebook Page** (not a personal profile) that you admin.
1. https://developers.facebook.com → **My Apps → Create app** → use case **"Manage everything on your Page"**
   (or *Other → Business*) → create.
2. In the app, add permissions: `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `publish_video`
   (+ for Instagram: `instagram_basic`, `instagram_content_publish`, `business_management`).
3. **App settings → Basic**: add a Privacy Policy URL (any page on your site is fine) and category, then switch
   **App Mode → Live** (in Development mode, posts are only visible to you).
4. Open **Tools → Graph API Explorer** → choose your app → *User Token* → tick the permissions above →
   **Generate Access Token** → log in and select your Page (and Instagram account).
5. Make it long-lived (paste in a browser, replace the CAPS):
   `https://graph.facebook.com/v23.0/oauth/access_token?grant_type=fb_exchange_token&client_id=APP_ID&client_secret=APP_SECRET&fb_exchange_token=SHORT_TOKEN`
6. Get the **Page token**: `https://graph.facebook.com/v23.0/me/accounts?access_token=LONG_USER_TOKEN`
   → copy your Page's `id` → secret `FB_PAGE_ID`, and its `access_token` → secret `FB_PAGE_TOKEN`.
   Check it in the [Access Token Debugger](https://developers.facebook.com/tools/debug/accesstoken/): Expires = **Never**.
7. **Instagram (optional)**: your IG must be a Business/Creator account linked to the Page. Get its id:
   `https://graph.facebook.com/v23.0/FB_PAGE_ID?fields=instagram_business_account&access_token=FB_PAGE_TOKEN`
   → secret `IG_USER_ID`. Instagram's API needs a **public video URL**: the app reuses the Facebook-hosted copy
   automatically (so Facebook must be set up), or set `PUBLIC_VIDEO_BASE_URL` to your own public host.

Notes: Facebook Reels via API must be ≤ 90 s — longer Shorts are posted as normal Page videos automatically.
Long-form videos go to Facebook only if you set repo variable `FB_POST_LONGFORM=true`.

### 5. Add GitHub secrets & variables
Repo → **Settings → Secrets and variables → Actions**:

| Secrets (only add what you use) | Variables (optional) |
|---|---|
| `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN` | `YOUTUBE_PRIVACY` = `public` / `unlisted` / `private` |
| `FB_PAGE_ID`, `FB_PAGE_TOKEN` | `TTS_VOICE` (default `en-US-AndrewNeural`) |
| `IG_USER_ID`, `PUBLIC_VIDEO_BASE_URL` | `LLM_PROVIDER` = `gemini` / `groq` / `pollinations` (first choice) |
| `GEMINI_API_KEY`, `GROQ_API_KEY`, `POLLINATIONS_TOKEN`, `PEXELS_API_KEY` | `FB_POST_LONGFORM` = `true` |
| `FB_APP_ID`, `FB_APP_SECRET` (token health check) | `DASHBOARD_URL` (links in Telegram) |
| | `GEMINI_MODEL`, `GROQ_MODEL` (optional model pins), `WIKI_CONTACT` (email/URL in the Wikimedia User-Agent) |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | |
| | `THEME` (e.g. `neon-space`), `VISUAL_MODE` = `animated` / `images`, `RENDER_WORKERS` |

Any uploader whose secrets are missing is simply skipped.

### 6. Test it
1. Repo → **Actions** → enable workflows if asked → **Daily Shorts** → **Run workflow** → untick *Upload* →
   Run. Optionally pick a **theme** and **visual_mode** in the form. After ~5–10 min, open the run → **Artifacts** → download the MP4 and watch it.
2. Run again with *Upload* ticked → check YouTube Studio / your Page.
3. Try **Long-form videos** the same way (20–40 min).
From now on the cron schedule runs by itself.

### 7. NS Control Panel on Netlify (set niche / generate now)
1. GitHub → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**:
   Repository access **Only select repositories → ai-shorts-generator**; Permissions: **Contents: Read and write**,
   **Actions: Read and write**. Copy the token.
2. https://app.netlify.com → **Add new site → Import an existing project → GitHub** → pick the repo.
   Build settings come from `netlify.toml` (publish `web`, functions `netlify/functions`) → **Deploy**.
3. **Site configuration → Environment variables** → add:
   - `GITHUB_REPO` = `NitheshT/ai-shorts-generator`
   - `GITHUB_TOKEN` = the fine-grained token (if Netlify rejects the name, use `GH_PAT` instead)
   - `ADMIN_PASSWORD` = a strong password for the panel
   - `SESSION_SECRET` = 64 random hex chars (signs the login cookie)
   - `GITHUB_BRANCH` = `main` (optional)
4. **Deploys → Trigger deploy → Deploy site** (env vars apply on the next deploy).
5. Open the site → enter the password → you can now see the current niche, pick a preset or type a new niche,
   choose the niche's **animation theme** and **visual style**, and press **Generate Short / Generate long video**.
   You can also pick a one-off theme for that run. You can also put it on a subdomain of nitheshtharian.com
   (Domain management → Add a domain).

Changing the niche commits `config/niche.json`; **every future run uses it until you change it again**.
Each niche keeps its own history file, so switching back later still avoids repeats.

---

## Local use (PC)
```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python generate.py --mode short --dry-run          # render only: no upload, no history
python generate.py --mode long --max-sections 2 --dry-run   # quick long-form test
python generate.py --mode short --topic "Why Venus spins backwards" --no-upload
python niche.py show
python niche.py set "Space Facts" --categories "black holes, planets, NASA missions"
python niche.py history
python generate.py --mode short --theme vintage-history --dry-run   # animated, another theme
python generate.py --mode short --visual-mode images --dry-run      # AI-image mode
python generate.py --mode short --format quiz --mock --post direct   # full flow with mocked uploads
python generate.py --mode short --manual --post verify --mock       # verify-before-post flow (local store)
python ops.py --mock approvals ; python ops.py --mock approve <id>
python ops.py --mock maintain ; python ops.py health ; python ops.py quota ; python ops.py plan-week
python rerender.py output/runs/<run> --start 30 --end 110 --out excerpt.mp4 --thumbnail
```
Flags: `--visual-mode animated|images`, `--theme NAME|path.json`, `--niche` (one-off), `--topic`, `--no-upload`, `--no-history`, `--dry-run`, `--sfx`, `--music FILE`,
`--out PATH`, `--clean`. Output goes to `output/runs/<timestamp>-.../` (video, script.json, metadata.json, captions.ass).

### Customising
`config/settings.json`: `visual_mode`, `theme`, `voice` (list voices: `python -m edge_tts --list-voices`; good male picks:
`en-US-AndrewNeural`, `en-US-ChristopherNeural`, `en-US-GuyNeural`, `en-GB-RyanNeural`), `voice_rate`,
`image_style`, caption font size/position, `max_shot_seconds` (cut frequency), `music`/`sfx`, duration window,
`similarity` thresholds, YouTube category/privacy, `contains_synthetic_media` (AI disclosure flag).

---

## Free-tier limits (know these)
- **YouTube Data API**: 10,000 quota units/day; one upload ≈ 1,600 units → **~6 uploads/day**. See the quota budgeter above.
  Quota resets at midnight Pacific time (~1:30 PM IST).
- **GitHub Actions**: public repo = **unlimited** minutes. Private = **2,000 min/month**.
  - Animated mode (default): a Short costs ≈ 4–8 min and a long video ≈ 15–40 min, so the schedule fits in a
    private repo (see the table above).
  - Images mode: a Short costs ≈ 8–12 min (waiting on image API rate limits) and a long video ≈ 25–40 min. That is
    1,400–2,000 min/month, so use a public repo there.
- GitHub cron can start 5–30 min late at busy times. Scheduled workflows on public repos are disabled after
  60 days without commits — the history commits normally keep it active; if GitHub disables it, re-enable in Actions.
- **Pollinations** anonymous tier: ~1 request at a time, images ~576×1024 (upscaled to 1080×1920) with a small
  corner logo that the app crops off. Occasional 402/503 "busy" replies are retried automatically.
- **Netlify** free: 125k function calls + 100 GB bandwidth/month — the panel uses a tiny fraction. Bot history
  commits don't trigger Netlify deploys (`ignore` rule in `netlify.toml`).
- **Edge TTS** is a free, unofficial endpoint of Microsoft Edge's Read Aloud; if it ever breaks, update with
  `pip install -U edge-tts`.

## ⚠️ YouTube policy: repetitive / mass-produced content
YouTube's monetization rules (*inauthentic content*, formerly "repetitious content") demonetize channels that
upload mass-produced, template-like, low-effort videos. AI is allowed, but to stay safe:
- keep topics genuinely varied (this app's history check helps) and check facts in the first weeks;
- consider uploading as `private`/`unlisted` first and reviewing; mix in your own edits/commentary sometimes;
- tick YouTube's **altered or synthetic content** disclosure when visuals look realistic
  (`"contains_synthetic_media": true` in settings);
- don't over-post: 3–4 Shorts/day is already a lot — quality beats quantity.
Same applies on Meta (unoriginal content rules).

## Known limitations (animated mode)
- Subject pictures without any key come from Commons/Openverse. They are real photos or old engravings, not
  cartoons, and are styled with an outline and shadow so they fit in. Their identity is checked by the LLM from
  file titles plus shape heuristics, not by actually looking at the picture. Add a free `GEMINI_API_KEY` or
  `POLLINATIONS_TOKEN` for a real vision check (theme-styled AI cutouts need the token and the manual "AI cartoon subjects" style).
- Characters are front-view vector puppets driven by code (poses, IK, lip-sync), not hand-animated, so there are
  no side or back views and no complex acting.
- How good the storyboard is depends on the free LLM. It sometimes picks a loose emoji (for example 🐻‍❄️ for a
  "water bear") or keeps every shot in one world.
- Objects are Twemoji emojis. They need the jsDelivr CDN on the first run, and are cached after that.
- The neon theme's glow costs ~30 % more CPU.

## Troubleshooting
- **`All LLM providers failed`** — the message lists each provider/model error. 404 = model retired (set
  `GEMINI_MODEL`/`GROQ_MODEL`), 401/403 = wrong key, 429/503 = busy. Check `python ops.py health`.
- **Thumbnail 403 "doesn't have permissions"** — the channel isn't phone-verified: open https://www.youtube.com/verify
  once. Telegram tells you this one time only (state in `data/analytics/alerts_sent.json`).
- **First comment 403 on a public video** — the refresh token lacks the `youtube.force-ssl` scope: rerun
  `python get_youtube_token.py` and update `YOUTUBE_REFRESH_TOKEN`.
- **edge-tts "No audio was received"** (common on GitHub runners) — the video no longer fails on TTS. Order:
  edge-tts (kept ≥ 7.2.3) with exponential backoff + jitter and a rate/pitch reset → 2 similar Edge voices
  (`TTS_FALLBACK_VOICES`) → **Piper** offline neural voice (`en_US-ryan-medium` / `en_US-amy-medium`, ~63 MB, downloaded
  once and cached by the workflow; `PIPER_VOICE_MALE` / `PIPER_VOICE_FEMALE` to change) → **espeak-ng** (robotic, last
  resort). If Edge dies part-way, the whole video is re-voiced offline so the voice stays consistent. Word timings for
  offline voices come from faster-whisper. `TTS_OFFLINE_FALLBACK=0` turns the offline fallback off.
- **LLM keys** — every run logs `LLM keys in this job: GEMINI_API_KEY=set|MISSING ...`, and the health check fails if a
  key is missing. (Before fix-1, Gemini/Groq *were* tried, but their old default models — `gemini-2.5-flash`,
  `llama-3.3-70b-versatile` — now return 404, and the error text started with the Pollinations entry.)
- **YouTube `invalid_grant`** — refresh token expired/revoked (app left in Testing mode?) → publish the app, rerun `get_youtube_token.py`.
- **YouTube `quotaExceeded`** — more than ~6 uploads that day; check `python ops.py quota`. The budgeter normally prevents this.
- **Uploaded but Private** — API project not audited yet (see step 3).
- **Facebook `(#200)` permission errors** — token missing a permission or app not Live; regenerate the Page token.
- **Animated: `libGL.so.1` / `libEGL` not found** (Linux): `sudo apt install libgl1 libegl1`. The workflows
  already do this.
- **Animated: emojis missing** means the jsDelivr CDN was unreachable on the first run. Rerun; icons are then
  cached in `data/icon-cache`.
- **History commit failed** — enable *Read and write* workflow permissions (step 1.3).

## Licenses
Code: MIT.
Fonts: Anton, Archivo Black, Lilita One, Poppins, Russo One, Chakra Petch, Abril Fatface and Courier Prime, all
under the SIL Open Font License 1.1 (`assets/fonts/OFL-*.txt`).
Emoji graphics: Twemoji by Twitter/X and contributors (jdecked fork), CC-BY 4.0. They are credited in every video
description.
Map data: Natural Earth (public domain).
AI images from Pollinations and voices from Edge TTS: check their current terms for commercial use.
