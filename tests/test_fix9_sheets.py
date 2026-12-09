"""Fix-9: character / style sheets (colour names, free-text looks, species, voice, palette, images, portrait host),
presets (override per manual video), natural Malayalam voice helpers."""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from shortsgen import sheets as S  # noqa: E402

LUNA = {
    "name": "Luna", "role": "Main Host / ASMR Narrator", "age": "22-26",
    "appearance": {"hair": "Long dark brown hair in a messy bun", "eyes": "Warm brown",
                   "skin": "Natural warm complexion with freckles", "accessories": "Small white flower in hair"},
    "outfit": "Cream knitted off-shoulder sweater and brown plaid skirt",
    "personality": ["Warm", "Friendly", "Calm"], "voice": "Soft, gentle, soothing female voice",
    "catchphrases": ["Hey, dreamer...", "Relax and listen..."],
    "palette": ["#7a4b2a", "#f2d7a6", "#e8a7c0", "#6a8ec7", "#2b2f4a"],
    "consistency": "Keep identical facial identity in every scene."}


def sheet(d, id_="ch-x", name="X"):
    return {"id": id_, "name": name, "text": json.dumps(d) if isinstance(d, dict) else d, "images": []}


# ------------------------------------------------------------------ colours
def test_colour_names_hex_and_modifiers():
    assert S.to_hex("#7a4b2a") == "#7A4B2A"
    assert S.to_hex("#abc") == "#AABBCC"
    assert S.to_hex("cream") == S.COLORS["cream"]
    dark = S.to_hex("dark brown")
    assert S.lum(dark) < S.lum(S.COLORS["brown"]) < S.lum(S.to_hex("light brown"))
    assert S.to_hex("not a colour at all here") is None
    assert S.find_colors("a cream sweater and a brown skirt") == [S.COLORS["cream"], S.COLORS["brown"]]


# ------------------------------------------------------------------ free-text looks -> rig keys
def test_luna_json_maps_to_look():
    p = S.character_profile(sheet(LUNA))
    look = p["look"]
    assert look["hair_style"] == "bun" and S.lum(look["hair"]) < 0.25          # dark brown bun
    assert look["freckles"] is True and look["skin"] == "#E3A87F"
    assert look["flower"] == "#FFFFFF"
    assert look["shirt"] == S.COLORS["cream"] and look["offshoulder"] is True
    assert look["skirt"] == S.COLORS["brown"] and look["plaid"] == "skirt"
    assert look["pants"] == look["skin"]                                       # bare legs under the skirt
    assert look["lashes"] is True
    assert p["catchphrases"] == ["Hey, dreamer...", "Relax and listen..."] and p["personality"][0] == "Warm"


def test_owl_tweed_glasses_and_species_fallbacks():
    look = S.character_profile(sheet({"species": "owl", "outfit": "tweed jacket, round glasses"}))["look"]
    assert look["species"] == "owl" and look["glasses"] is True
    assert look["coat"] == S.COLORS["tweed"] and look["hair_style"] == "bald"
    assert S.character_profile(sheet({"species": "kitten"}))["look"]["species"] == "cat"
    assert S.character_profile(sheet({"species": "penguin"}))["look"]["species"] == "generic"
    assert "species" not in S.character_profile(sheet({"species": "human", "hair": "red"}))["look"]


def test_explicit_keys_win_and_accept_names():
    look = S.character_profile(sheet({"shirt": "navy", "outfit": "red hoodie", "hat": "straw", "beard": "full",
                                      "hair_style": "curly", "skin": "#c68642"}))["look"]
    assert look["shirt"] == S.COLORS["navy"] and look["hat"] == "straw" and look["beard"] == "full"
    assert look["hair_style"] == "curly" and look["skin"] == "#C68642"


def test_plain_text_sheet_is_read():
    look = S.character_profile(sheet("A friendly chef with a beard and round glasses, wearing a green apron and a chef hat."))["look"]
    assert look["glasses"] and look["beard"] == "full" and look["hat"] == "toque" and look["apron"] == S.COLORS["green"]


def test_empty_or_broken_sheet_is_safe():
    assert S.character_profile(None) == {}
    assert S.character_overrides(sheet("{broken json")) is None or isinstance(S.character_overrides(sheet("{broken json")), dict)
    assert S.style_profile({"text": "{nope"})["palette"] == {}


def test_image_colours_only_fill_gaps():
    ov = S.character_overrides(sheet({"hair": "black"}), {"hair": "#112233", "skin": "#AA8866", "shirt": "#445566", "junk": "#000000"})
    assert ov["hair"] == S.COLORS["black"] and ov["skin"] == "#AA8866" and ov["shirt"] == "#445566" and "junk" not in ov


# ------------------------------------------------------------------ rig draws the new features
def _render(ov, pose="idle"):
    import skia
    from shortsgen.anim.rig import Character
    from shortsgen.anim.theme import Theme
    th = Theme("flat-cartoon")
    th.d["cast"] = {"narrator": ov}
    surf = skia.Surface(240, 400)
    c = surf.getCanvas()
    c.clear(skia.ColorWHITE)
    Character(th, "narrator", pose, "happy", seed=1).draw(c, 120, 380, 340, 1.0, mouth=(0.4, 0.2))
    return surf.makeImageSnapshot().toarray()


def test_rig_renders_skirt_species_and_extras_differently():
    import numpy as np
    base = _render({})
    luna = _render(S.character_overrides(sheet(LUNA)))
    owl = _render(S.character_overrides(sheet({"species": "owl", "outfit": "tweed jacket, round glasses"})))
    rabbit = _render(S.character_overrides(sheet({"species": "rabbit"})))
    for img in (luna, owl, rabbit):
        assert img.shape == base.shape and int(np.abs(img.astype(int) - base.astype(int)).sum()) > 20000
    assert int(np.abs(owl.astype(int) - rabbit.astype(int)).sum()) > 20000


# ------------------------------------------------------------------ voice
def test_voice_words():
    v = S.voice_from_text("Soft, gentle, soothing female voice")
    assert v["voice"] == "en-US-AvaNeural" and v["rate"] == -8 and v["pitch"] < 0 and v["gender"] == "female"
    assert S.voice_from_text("deep male voice")["voice"] == "en-US-ChristopherNeural"
    assert S.voice_from_text("en-GB-RyanNeural please")["voice"] == "en-GB-RyanNeural"
    assert S.voice_from_text("energetic upbeat")["rate"] > 0
    assert S.voice_from_text("british female")["voice"] == "en-GB-SoniaNeural"
    assert S.voice_from_text("") == {}


def test_apply_voice_en_and_ml():
    settings = {"voice": "en-US-BrianMultilingualNeural", "voice_rate": "+0%", "voice_pitch": "+0Hz", "pace": "relaxed"}
    prof = S.character_profile(sheet(LUNA))
    en = S.apply_voice(settings, prof, "en")
    assert en["voice"] == "en-US-AvaNeural" and en["voice_rate"] == "-8%" and en["voice_pitch"] == "-2Hz" and en["pace"] == "normal"
    assert settings["voice"] == "en-US-BrianMultilingualNeural"                   # input not mutated
    ml_settings = {"voice": "ml-IN-MidhunNeural", "voice_rate": "-7%", "voice_pitch": "-2Hz"}
    ml = S.apply_voice(ml_settings, prof, "ml")
    assert ml["voice"] == "ml-IN-SobhanaNeural"                                   # gender word picks Sobhana
    male = S.apply_voice({"voice": "ml-IN-SobhanaNeural"}, S.character_profile(sheet({"voice": "deep male"})), "ml")
    assert male["voice"] == "ml-IN-MidhunNeural"
    assert S.apply_voice(settings, {}, "en") is settings


# ------------------------------------------------------------------ writer brief
def test_brief_catchphrases_english_only():
    en = S.brief({"character": sheet(LUNA, name="Luna"), "style": None}, "en")
    ml = S.brief({"character": sheet(LUNA, name="Luna"), "style": None}, "ml")
    assert "Hey, dreamer" in en and "at most TWO" in en and "Warm" in en and "CONSISTENCY" in en
    assert "Hey, dreamer" not in ml and "CATCH-PHRASES" not in ml and "Warm" in ml


# ------------------------------------------------------------------ style: palette
def test_five_colour_palette_roles():
    pal = S.theme_palette_from(S._palette_list(LUNA["palette"]))
    assert pal["bg_top"] == "#F2D7A6" and pal["ink"] == "#2B2F4A" and pal["text"] == "#2B2F4A"
    assert len({pal["primary"], pal["secondary"], pal["accent"]}) == 3
    assert {pal["primary"], pal["secondary"], pal["accent"]} == {"#7A4B2A", "#6A8EC7", "#E8A7C0"}


def test_style_palette_names_and_apply(tmp_path):
    from shortsgen.cast import apply_style_sheet
    from shortsgen.anim.theme import Theme
    th = Theme("flat-cartoon").d
    notes = apply_style_sheet(th, {"id": "st", "name": "s", "text": json.dumps({"palette": ["navy", "coral", "cream"],
                                                                                 "caption": {"keyword": "gold"}})})
    assert th["palette"]["primary"] == S.COLORS["navy"] and th["palette"]["secondary"] == S.COLORS["coral"]
    assert th["caption"]["keyword"] == S.COLORS["gold"] and "palette.primary" in notes
    th2 = Theme("flat-cartoon").d
    apply_style_sheet(th2, {"id": "st", "name": "s", "text": json.dumps({"palette": LUNA["palette"]})})
    assert th2["palette"]["bg_top"] == "#F2D7A6" and th2["world"]["tint"] == "#F2D7A6" and th2["world"]["amount"] > 0


# ------------------------------------------------------------------ images: palette, portrait, texture
def _collage(path):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (900, 600), (24, 26, 40))
    d = ImageDraw.Draw(im)
    d.rectangle((20, 20, 420, 380), fill=(200, 120, 90))                     # big "portrait" panel
    d.ellipse((150, 80, 300, 260), fill=(240, 190, 160))
    d.rectangle((460, 30, 560, 130), fill=(90, 150, 220))                    # small swatch panels
    d.rectangle((580, 30, 680, 130), fill=(120, 200, 140))
    d.text((470, 500), "Character sheet", fill=(255, 255, 255))
    im.save(path)
    return path


def test_portrait_autodetect_and_override(tmp_path):
    img = _collage(tmp_path / "sheet.png")
    host = S.prepare_host(sheet({"name": "Zed"}), [img], tmp_path / "host")
    assert host and Path(host["card"]).exists() and Path(host["avatar"]).exists()
    x, y, w, h = host["box"]
    assert x < 60 and y < 60 and 330 <= w <= 420 and 300 <= h <= 380             # the big panel, not the swatches
    from PIL import Image
    assert Image.open(host["avatar"]).size[0] == Image.open(host["avatar"]).size[1]
    # user marks a portrait box (fractions of the image)
    host2 = S.prepare_host(sheet({"portrait_box": [0.5, 0.05, 0.2, 0.2]}), [img], tmp_path / "host2")
    assert host2["box"] == [450, 30, 180, 120]
    # cartoon mode = no image host
    assert S.prepare_host(sheet({"host_mode": "cartoon"}), [img], tmp_path / "host3") is None
    assert S.prepare_host(sheet({}), [], tmp_path / "host4") is None


def test_palette_and_texture_from_images(tmp_path):
    img = _collage(tmp_path / "sheet.png")
    cols = S.palette_from_images([img])
    assert 2 <= len(cols) <= 5 and all(re.match(r"^#[0-9A-F]{6}$", c) for c in cols)
    assert not any(S.lum(c) < 0.06 and S.sat(c) < 0.3 for c in cols)               # the dark sheet background is skipped
    tex = S.make_texture([img], tmp_path / "tex.jpg")
    assert tex and Path(tex).exists()
    from shortsgen.cast import apply_style_sheet
    from shortsgen.anim.theme import Theme
    th = Theme("flat-cartoon").d
    notes = apply_style_sheet(th, {"id": "st", "name": "s", "text": "{}"}, images=[img], workdir=tmp_path)
    assert "palette from image" in notes and "background texture" in notes and th["texture"]["file"].endswith("style_texture.jpg")
    assert S.palette_from_images([tmp_path / "missing.png"]) == []                  # fail-safe


def test_host_overlay_draws_and_missing_files_are_safe(tmp_path):
    import skia
    from shortsgen.anim.host import HostImages, speaking_level
    from shortsgen.anim.theme import Theme
    img = _collage(tmp_path / "sheet.png")
    host = S.prepare_host(sheet({}), [img], tmp_path / "h")
    hi = HostImages(host)
    assert hi.on
    th = Theme("flat-cartoon")
    surf = skia.Surface(540, 960)
    c = surf.getCanvas()
    c.clear(skia.ColorWHITE)
    hi.draw_card(c, th, 270, 300, 260, 1.0, 0.5)
    hi.draw_avatar(c, th, 540, 960, 2.0, 1.0)
    arr = surf.makeImageSnapshot().toarray()
    assert (arr[..., :3] != 255).any()
    assert not HostImages({"card": str(tmp_path / "nope.png")}).on and not HostImages(None).on
    assert speaking_level([{"start": 1.0, "end": 1.5}], 1.2) == 1.0 and speaking_level([{"start": 1.0, "end": 1.5}], 3.0) == 0.0


# ------------------------------------------------------------------ cast consistency + presets
def test_sheet_look_is_identical_every_video():
    from shortsgen.cast import choose
    sh = sheet(LUNA, id_="ch-luna", name="Luna")
    a = choose(["narrator", "scientist"], "topic one|2026-12-09", sheet=sh, record=False)
    b = choose(["narrator"], "completely different topic|2027-01-01", sheet=sh, record=False)
    assert a["_fingerprint"] == b["_fingerprint"] == "sheet:ch-luna"
    assert a["narrator"] == b["narrator"] == a["scientist"]                       # same cast look in every video / every role


@pytest.fixture
def ctl(tmp_path, monkeypatch):
    from shortsgen import config as C
    from shortsgen import control
    monkeypatch.setattr(C, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(C, "ROOT", tmp_path)
    (tmp_path / "data" / "control" / "sheets").mkdir(parents=True)
    (tmp_path / "data" / "control" / "sheets" / "ch-luna-1.png").write_bytes(b"x")

    def write(sheets):
        (tmp_path / "data" / "control" / "control.json").write_text(json.dumps({"sheets": sheets}))
    base = {"characters": [{"id": "ch-luna", "name": "Luna", "text": "{}", "images": ["data/control/sheets/ch-luna-1.png"]},
                           {"id": "ch-owl", "name": "Professor Owl", "text": "{}", "images": []}],
            "styles": [{"id": "st-dreamy", "name": "Dreamy", "text": "{}", "images": []},
                       {"id": "st-neon", "name": "Neon", "text": "{}", "images": []}]}
    return control, write, base


def test_manual_preset_overrides_active_period_only_for_its_type(ctl):
    control, write, base = ctl
    write({**base, "active": {"character": "ch-luna", "style": "st-dreamy", "modes": ["short"], "from": "2000-01-01", "until": "2999-01-01"}})
    d = control.active_sheets("short")
    assert d["character"]["id"] == "ch-luna" and d["style"]["id"] == "st-dreamy"
    d = control.active_sheets("short", override={"character": "Professor Owl"})            # by name, case-insensitive
    assert d["character"]["id"] == "ch-owl" and d["style"]["id"] == "st-dreamy"             # style keeps the period default
    d = control.active_sheets("short", override={"style": "st-neon"})
    assert d["character"]["id"] == "ch-luna" and d["style"]["id"] == "st-neon"
    assert control.active_sheets("long")["character"] is None                               # period preset is Shorts-only ...
    assert control.active_sheets("long", override={"character": "ch-owl"})["character"]["id"] == "ch-owl"   # ... a manual pick works anyway
    assert control.active_sheets("short", override={"character": "does-not-exist"})["character"]["id"] == "ch-luna"
    assert control.active_sheets("short", override={})["style"]["id"] == "st-dreamy"


def test_no_active_period_and_expired_period(ctl):
    control, write, base = ctl
    write(base)
    assert control.active_sheets("short") == {"character": None, "style": None}
    write({**base, "active": {"character": "ch-luna", "modes": ["short", "long"], "from": "2000-01-01", "until": "2000-01-08"}})
    assert control.active_sheets("short")["character"] is None                              # expired -> back to automatic
    assert control.active_sheets("short", override={"character": "ch-luna"})["character"]["id"] == "ch-luna"
    imgs = control.sheet_images(control.find_sheet("ch-luna"))
    assert len(imgs) == 1 and imgs[0].name == "ch-luna-1.png"


def test_generate_py_maps_options_to_override():
    src = (ROOT / "generate.py").read_text()
    assert 'opts.get(o)' in src and '"character_sheet"' in src and '"style_sheet"' in src and "sheet_override=sheet_override" in src
    from shortsgen import pipeline, runner
    import inspect
    assert "sheet_override" in inspect.signature(pipeline.run).parameters
    assert "sheet_override" in inspect.signature(runner.manual).parameters


# ------------------------------------------------------------------ dashboard
def test_dashboard_has_presets_and_documented_keys():
    html = (ROOT / "web" / "index.html").read_text()
    for needle in ('id="presetList"', 'id="sheetsClear"', "Turn off now", 'id="mChar"', 'id="mStylePreset"', "Show supported keys",
                   'id="aDays"', "Custom days", "Until a date", "1 week (default)", "4 weeks"):
        assert needle in html, needle
    for group in S.SUPPORTED_KEYS.values():                 # every documented key family is shown in the help box
        for key in group:
            first = re.split(r"[ /,.]", key)[0]
            assert first in html, key
    m = re.search(r"id=\"shText\"[^>]*placeholder='([^']+)'", html)
    ph = json.loads(m.group(1))                              # the placeholder example is valid JSON and only uses supported keys
    prof = S.character_profile({"id": "x", "name": "x", "text": json.dumps(ph)})
    assert prof["look"].get("species") == "owl" and prof["look"].get("glasses") and prof["catchphrases"]
    js = (ROOT / "web" / "app.js").read_text()
    assert "character_sheet" in js and "deactivate_sheets" in js and "sheet_image" in js and "end_date" in js
    assert subprocess.run(["node", "--check", str(ROOT / "web" / "app.js")]).returncode == 0


# ------------------------------------------------------------------ natural Malayalam voice
def test_malayalam_number_words():
    from shortsgen.mlvoice import number_words, numbers_to_words, spoken
    assert number_words(0) == "പൂജ്യം" and number_words(7) == "ഏഴ്" and number_words(21) == "ഇരുപത്തിയൊന്ന്"
    assert number_words(99) == "തൊണ്ണൂറ്റിയൊമ്പത്" and number_words(101) == "നൂറ്റിയൊന്ന്" and number_words(2026) == "രണ്ടായിരത്തി ഇരുപത്തിയാറ്"
    assert number_words(100000) == "ഒരു ലക്ഷം" and number_words(10000000) == "ഒരു കോടി"
    assert numbers_to_words("50% ഉം 3.5 ഉം") == "അമ്പത് ശതമാനം ഉം മൂന്ന് ദശാംശം അഞ്ച് ഉം"
    assert not re.search(r"\d", spoken("2026 ൽ 1,200 km NASA Wi-Fi"))
    assert "നാസ" in spoken("NASA") and "വൈഫൈ" in spoken("Wi-Fi")
    assert re.fullmatch(r"[\u0D00-\u0D7F]+", spoken("computer")) and spoken("പൂച്ച") == "പൂച്ച"


def test_phrases_and_pauses_vary_naturally():
    from shortsgen.mlvoice import phrases
    text = ("ഹായ്! നിങ്ങൾക്കറിയാമോ, ഒക്ടോപസിന് മൂന്ന് ഹൃദയങ്ങളുണ്ട്. അതിൽ രണ്ടെണ്ണം ചെകിളകളിലേക്ക് രക്തം പമ്പ് ചെയ്യുന്നു, "
            "പക്ഷേ മൂന്നാമത്തേത് ശരീരത്തിന്റെ ബാക്കി ഭാഗത്തേക്ക് രക്തം എത്തിക്കുന്നു? ശരിക്കും അതിശയം തന്നെ.")
    ph = phrases(text)
    assert len(ph) >= 5 and all(len(p.split()) <= 10 for p, _ in ph)
    pauses = [p for _, p in ph[:-1]]
    assert all(0.15 <= p <= 0.45 for p in pauses) and len(set(pauses)) > 2 and ph[-1][1] == 0.0
    assert max(pauses) > min(pauses) + 0.1                       # clause pauses are shorter than sentence pauses
    assert phrases(text) == ph                                    # deterministic


def test_natural_synthesis_joins_phrases_with_timings(tmp_path):
    from shortsgen import mlvoice
    calls = []

    def fake(text, path, voice, rate, pitch):
        calls.append(text)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=220:d=0.8", "-c:a", "libmp3lame", str(path)], check=True)
        return {"path": str(path), "duration": 0.8, "voice": voice,
                "words": [{"word": w, "start": 0.1 + i * 0.2, "end": 0.28 + i * 0.2} for i, w in enumerate(text.split()[:3])]}
    out = tmp_path / "line.mp3"
    res = mlvoice.synthesize("ഹായ്! ഇത് 3 ഹൃദയങ്ങൾ ഉള്ള ഒരു ജീവിയാണ്, പക്ഷേ നമുക്കറിയില്ല. ശരിക്കും?", out, "ml-IN-MidhunNeural", "-7%", "-2Hz", fake)
    assert res and out.exists() and len(calls) >= 3
    assert not any(re.search(r"\d", c) for c in calls)                          # digits spoken as words
    starts = [w["start"] for w in res["words"]]
    assert starts == sorted(starts) and starts[-1] > 1.5
    assert res["duration"] > 0.8 * len(calls) * 0.5                              # silence-trimmed phrases + pauses were joined
    assert mlvoice.synthesize("ഒറ്റ വാക്ക്", tmp_path / "x.mp3", "v", "+0%", "+0Hz", fake) is None   # nothing to split -> plain path


def test_ml_defaults_in_settings_and_prompt():
    cfg = json.loads((ROOT / "config" / "settings.json").read_text())["malayalam"]
    assert cfg["natural"] is True and cfg["rate"].startswith("-")
    from shortsgen import language
    assert "conversational" in language.SYSTEM_ML and "Colloquial" in (ROOT / "src/shortsgen/language.py").read_text()
    from shortsgen.pipeline import _lang_settings
    s = _lang_settings({"voice": "x", "voice_rate": "+0%", "pace": "relaxed", "malayalam": cfg}, "ml", "female")
    assert s["voice"] == "ml-IN-SobhanaNeural" and s["voice_rate"] == cfg["rate"] and s["pace"] == "normal"
