"""Fix-8: user script (authoritative), Malayalam mode, designed thumbnails, photo scenes, vector icons."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

ML = "കേരളം ഇന്ത്യയുടെ തെക്കുപടിഞ്ഞാറൻ തീരത്തുള്ള മനോഹരമായ സംസ്ഥാനമാണ്. ഇവിടെ പശ്ചിമഘട്ടം ഉണ്ട്. നിങ്ങൾ കേരളം കണ്ടിട്ടുണ്ടോ? കമന്റിൽ പറയൂ!"
EN = """# The Lighthouse Keeper
**Narrator:** Every night for forty years, Arun climbed one hundred and twelve steps. [music] He lit the lamp.

Ships he never met trusted his light. One stormy night, the power failed!

Would you have climbed those stairs? Tell me in the comments!"""


def _down(monkeypatch):
    from shortsgen import llm
    monkeypatch.setattr(llm, "complete_json", lambda *a, **k: (_ for _ in ()).throw(llm.LLMError("down")))


# ------------------------------------------------------------------ item 1: script is authoritative
def test_clean_keeps_words_removes_stage_directions():
    from shortsgen.userscript import clean
    narration, paras = clean(EN)
    assert "[music]" not in narration and "Narrator" not in narration and "**" not in narration
    assert "Every night for forty years, Arun climbed one hundred and twelve steps." in narration
    assert paras[0][0] == "The Lighthouse Keeper"


def test_build_never_changes_narration(monkeypatch):
    from shortsgen import llm, userscript

    def fake(prompt, system, validator, **kw):
        n = len(userscript.split_scenes(userscript.clean(EN)[1], "short"))
        d = {"topic": "lighthouse keeper", "title": "He Climbed 112 Steps Every Night", "title_en": "x",
             "hook_text": "112 STEPS EVERY NIGHT", "description": "d", "hashtags": ["#Shorts"], "tags": ["lighthouse"],
             "scenes": [{"image_prompt": "a lighthouse at night", "keywords": ["forty", "NOT-IN-TEXT"], "mood": "calm",
                         "text": "REWRITTEN BY LLM"} for _ in range(n)]}
        return d
    monkeypatch.setattr(llm, "complete_json", fake)
    s = userscript.build(EN, "short", "en")
    joined = " ".join(sc["text"] for sc in s["scenes"])
    assert "REWRITTEN" not in joined
    assert joined.startswith("The Lighthouse Keeper") or "Every night for forty years" in joined
    assert all("NOT-IN-TEXT" not in (sc.get("keywords") or []) for sc in s["scenes"])


def test_build_survives_llm_outage(monkeypatch):
    from shortsgen import userscript
    _down(monkeypatch)
    s = userscript.build("A short story about a brave cat. The cat saved a bird. The end.", "short", "en")
    assert s["scenes"] and s["title"]


def test_script_file_prune(tmp_path, monkeypatch):
    from shortsgen import config, userscript
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    d = tmp_path / "scripts"
    d.mkdir()
    (d / "20200101-000000-aaaa.txt").write_text("old")
    (d / "29990101-000000-bbbb.txt").write_text("new")
    userscript.prune(30)
    assert (d / "29990101-000000-bbbb.txt").exists() and not (d / "20200101-000000-aaaa.txt").exists()


def test_manual_workflow_inputs_within_limit():
    import yaml
    wf = yaml.safe_load((ROOT / ".github/workflows/manual.yml").read_text())
    inputs = wf[True]["workflow_dispatch"]["inputs"]
    assert len(inputs) <= 10


# ------------------------------------------------------------------ item 10: Malayalam
def test_malayalam_quality_checks():
    from shortsgen.language import ml_quality_error
    assert ml_quality_error(ML) is None
    assert ml_quality_error("Kerala is green")
    assert ml_quality_error("കേരളം \ufffd ഇന്ത്യ")


def test_malayalam_voices_and_chain():
    from shortsgen import language, tts
    assert language.ml_voice("female") == "ml-IN-SobhanaNeural" and language.ml_voice(None) == "ml-IN-MidhunNeural"
    assert tts.voice_chain("ml-IN-MidhunNeural")[:2] == ["ml-IN-MidhunNeural", "ml-IN-SobhanaNeural"]


def test_youtube_language_marked():
    from shortsgen.uploaders import youtube_body
    b = youtube_body({"title": "t", "description": "d", "tags": [], "language": "ml"}, {"youtube": {}}, None)
    assert b["snippet"]["defaultLanguage"] == "ml" and b["snippet"]["defaultAudioLanguage"] == "ml"
    b = youtube_body({"title": "t", "description": "d", "tags": []}, {"youtube": {}}, None)
    assert b["snippet"]["defaultAudioLanguage"] == "en"


def test_writer_words_counts_malayalam():
    from shortsgen.writer import words
    assert words("കേരളം ഇന്ത്യയുടെ 3 states") == 4


def test_ass_uses_malayalam_font_and_exact_words(tmp_path):
    from shortsgen.captions import build_ass
    words = [{"word": "കേരളം", "start": 0.1, "end": 0.5}, {"word": "ഇന്ത്യയുടെ", "start": 0.55, "end": 1.0}]
    sc = {"text": "കേരളം ഇന്ത്യയുടെ", "words": words, "start": 0, "end": 1.2, "keywords": []}
    p = build_ass([sc], tmp_path / "c.ass", 1080, 1920, "short", {"captions": {}},
                  style={"font": "Noto Sans Malayalam", "uppercase": False, "size": 77})
    txt = p.read_text(encoding="utf-8")
    assert "Noto Sans Malayalam" in txt and "കേരളം" in txt and "ഇന്ത്യയുടെ" in txt


def test_malayalam_shaped_text_measures():
    from shortsgen.anim import gfx
    assert gfx.needs_shaping("കേരളം") and not gfx.needs_shaping("Kerala")
    assert gfx.shaped_width("ക്ഷേത്രം", 60) > 50


# ------------------------------------------------------------------ t183u: Malayalam CTA / watermark / on-screen text
def test_ml_cta_appended_once_and_platform_ctas_removed():
    from shortsgen.language import ML_CTA, ensure_ml_cta
    out = ensure_ml_cta([{"text": "കേരളം മനോഹരമാണ്. Subscribe to my channel!"}, {"text": "Follow us on Facebook."},
                         {"text": "നിങ്ങൾ കേരളം കണ്ടിട്ടുണ്ടോ?"}])
    joined = " ".join(s["text"] for s in out)
    assert "Subscribe" not in joined and "Facebook" not in joined
    assert out[-1]["text"] == ML_CTA and out[-1]["ml_cta"] and joined.count(ML_CTA) == 1
    assert len(ensure_ml_cta(out)) == len(out)          # idempotent


def test_ml_settings_watermark_footer_no_watch_next():
    from shortsgen.config import load_settings
    from shortsgen.language import ML_CTA
    from shortsgen.pipeline import _lang_settings
    base = load_settings()
    s = _lang_settings(base, "ml")
    assert s["watermark"]["text"] == "NidhiVerse Simplified Malayalam"
    assert base["watermark"]["text"] != "NidhiVerse Simplified Malayalam"       # English videos unchanged
    assert s["cta"]["short_positions"] == ["end"] and s["cta"]["long_positions"] == ["end"]
    assert s["watch_next"]["enabled"] is False
    assert ML_CTA in s["description_footer"]
    assert not any("Subscribe" in x or "Follow us" in x for x in s["description_footer"])


def test_ml_description_and_first_comment_use_malayalam_cta():
    from shortsgen.config import load_settings
    from shortsgen.language import ML_CTA
    from shortsgen.metadata import build_metadata, first_comment
    from shortsgen.pipeline import _lang_settings
    sc = [{"text": "കേരളം മനോഹരമാണ്. നിങ്ങൾ കേരളം കണ്ടിട്ടുണ്ടോ?", "start": 0, "end": 3}, {"text": ML_CTA, "start": 3, "end": 8}]
    s = {"title": "കേരളം", "description": "കേരളം.", "language": "ml", "topic": "Kerala", "tags": [], "scenes": sc}
    m = build_metadata(s, sc, "short", settings=_lang_settings(load_settings(), "ml"))
    assert m["description"].count(ML_CTA) == 1 and "Subscribe" not in m["description"]
    assert "Follow us on Facebook" not in m["description"]
    fc = first_comment(s, "short")
    assert ML_CTA in fc and "Subscribe" not in fc and "കണ്ടിട്ടുണ്ടോ?" in fc


def test_ml_cta_card_draws_malayalam_only(monkeypatch):
    import skia
    from shortsgen.anim import gfx, thumbnail
    from shortsgen.anim.theme import Theme
    drawn = []
    real = gfx.text
    monkeypatch.setattr(gfx, "text", lambda c, th, s, *a, **k: (drawn.append(s), real(c, th, s, *a, **k)))
    surf = skia.Surface(1080, 1920)
    thumbnail.draw_cta(surf.getCanvas(), Theme("flat-cartoon"), 1080, 1920, 2.0, 6.0, cfg={"lang": "ml"})
    assert drawn and all(gfx.needs_shaping(s) for s in drawn)
    assert not any("SUBSCRIBE" in s.upper() or "FACEBOOK" in s.upper() for s in drawn)


def test_localize_specs_translates_or_hides(monkeypatch):
    from shortsgen import language, llm
    specs = [{"type": "title", "text": "Kerala is old"}, {"type": "icon", "label": "Western Ghats", "emoji": "img:x"},
             {"type": "list", "items": ["Old hills", "12"]}]
    scenes = [{"section": "The hills"}, {}, {}]

    def fake(prompt, system, validator, **kw):
        n = prompt.count("\n") - prompt[:prompt.index("1. ")].count("\n")
        d = {"lines": ["മലയാളം"] * (n + 1)}
        assert validator(d) is None and validator({"lines": ["English"] * (n + 1)})
        return d
    monkeypatch.setattr(llm, "complete_json", fake)
    assert language.localize_specs(specs, scenes) == 4
    assert specs[0]["text"] == "മലയാളം" and specs[1]["label"] == "മലയാളം" and specs[2]["items"][0] == "മലയാളം"
    assert specs[2]["items"][1] == "12" and specs[1]["emoji"] == "img:x" and scenes[0]["section"] == "മലയാളം"
    specs2 = [{"type": "icon", "label": "Western Ghats"}]
    _down(monkeypatch)
    language.localize_specs(specs2)
    assert specs2[0]["label"] == ""                    # never English on screen


# ------------------------------------------------------------------ item 2 / 6: thumbnails, photo scenes, icons
def test_thumbnail_words():
    from shortsgen.anim.thumbdesign import pick_words
    w, k = pick_words("He Climbed 112 Steps Every Night")
    assert 2 <= len(w) <= 4 and "112" in w


def test_designed_thumbnail_offline(tmp_path, monkeypatch):
    from PIL import Image
    from shortsgen.anim import thumbdesign
    from shortsgen.anim.theme import Theme
    photo = tmp_path / "p.jpg"
    Image.new("RGB", (900, 600), (30, 120, 200)).save(photo)
    monkeypatch.setattr(thumbdesign, "pollinations", lambda *a, **k: None, raising=False)
    thumbdesign.design(tmp_path / "t.png", 1280, 720, "Octopus Has 3 Hearts", "Octopus", Theme("flat-cartoon"),
                       photo=str(photo))
    assert Image.open(tmp_path / "t.png").size == (1280, 720)
    thumbdesign.design(tmp_path / "s.png", 1080, 1920, "നീരാളിക്ക് 3 ഹൃദയങ്ങൾ", "Octopus", Theme("flat-cartoon"),
                       photo=str(photo), lang="ml", badge="ഭാഗം 2")
    assert Image.open(tmp_path / "s.png").size == (1080, 1920)


def test_photo_credit_rules():
    from shortsgen.anim.photos import credit_line
    assert credit_line({"license": "CC0", "title": "t"}) is None
    assert "CC BY-SA" in credit_line({"license": "CC BY-SA 4.0", "title": "t", "author": "a", "source": "wikimedia-commons"})


def test_raw_emoji_drawn_as_vector_pictogram():
    from shortsgen.anim.icons import IconBank
    from shortsgen.anim.theme import Theme
    img = IconBank(Theme("flat-cartoon")).get("🚀", 192)
    assert img is not None and img.width() >= 192   # plate + margin


def test_malayalam_ass_has_zero_letter_spacing_and_fits(tmp_path):
    """libass shapes Malayalam conjuncts only with Spacing 0 (Spacing 1 = dotted-circle vowel signs)."""
    from shortsgen.captions import _vlen, build_ass
    words = [{"word": w, "start": i * 0.4, "end": i * 0.4 + 0.35} for i, w in enumerate("പശ്ചിമഘട്ടം ലോകത്തിലെ ഏറ്റവും പഴക്കമുള്ള".split())]
    sc = {"text": " ".join(x["word"] for x in words), "words": words, "start": 0, "end": 2, "keywords": []}
    txt = build_ass([sc], tmp_path / "c.ass", 1080, 1920, "short", {"captions": {}},
                    style={"font": "Noto Sans Malayalam", "uppercase": False, "size": 77}).read_text(encoding="utf-8")
    caption = next(ln for ln in txt.splitlines() if ln.startswith("Style: Caption"))
    assert caption.split(",")[13] == "0"
    assert _vlen("കേരളത്തിലെ") > len("KERALA") and _vlen("KERALA") == 6


# ------------------------------------------------------------------ fix-8b: mixed-script fallback + watermark vs photo cards
def _render_arr(fn):
    import numpy as np
    import skia
    surf = skia.Surface(900, 200)
    c = surf.getCanvas()
    c.clear(skia.ColorBLACK)
    fn(c)
    img = surf.makeImageSnapshot()
    return np.frombuffer(bytes(img.tobytes()), dtype=np.uint8).reshape(200, 900, 4)[..., :3].copy()


def test_shaped_text_falls_back_to_latin_font_for_mixed_script():
    import numpy as np
    import skia
    from shortsgen.anim import gfx
    from shortsgen.anim.theme import Theme
    th = Theme("flat-cartoon")
    mixed = "ചിത്രം: grungepunk2010 / CC BY-SA 2.0"
    got = _render_arr(lambda c: gfx.text(c, th, mixed, 20, 100, th.font("body", 40), fill="#FFFFFF", align="left"))
    latin_only = _render_arr(lambda c: gfx.paragraph("grungepunk2010 / CC BY-SA 2.0", 40 * 0.82, skia.Paint(Color=skia.ColorWHITE),
                                                     "Poppins").paint(c, 20 + gfx.shaped_width("ചിത്രം: ", 40 * 0.82), 60))
    # the Latin part must contain real glyphs (not empty .notdef boxes only): plenty of ink, and Poppins-like width
    assert (got > 60).sum() > 1500
    w_latin = gfx.paragraph("grungepunk2010 / CC BY-SA 2.0", 40 * 0.82, skia.Paint(), "Poppins").LongestLine
    w_mixed = gfx.shaped_width(mixed, 40 * 0.82) - gfx.shaped_width("ചിത്രം: ", 40 * 0.82)
    assert abs(w_mixed - w_latin) < w_latin * 0.08          # Latin run is laid out with the Latin font
    assert latin_only.any()


def test_watermark_moves_below_photo_cards_in_portrait():
    from shortsgen.render import _windows
    scenes = [{"frames": 90, "anim": {"type": "title"}}, {"frames": 60, "anim": {"type": "photo"}},
              {"frames": 30, "anim": {"type": "photo"}}, {"frames": 120, "anim": {"type": "story"}}]
    w = _windows(scenes, 30, lambda sc: (sc.get("anim") or {}).get("type") == "photo")
    assert w == [(3.0, 6.0)]
