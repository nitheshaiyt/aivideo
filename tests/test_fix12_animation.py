"""Fix-12: animation quality upgrades - audio lip-sync, blinks/gestures, cinematic camera + foreground parallax,
smooth transitions, living Kerala backgrounds, word-pop captions (Malayalam too), AI scene art with fallbacks."""
import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))


# ----------------------------------------------------------------------------- toggles
def test_quality_defaults_and_cleaning():
    from shortsgen.anim.quality import DEFAULTS, clean
    q = clean({})
    assert q["lipsync"] == "audio" and q["camera"] == "cinematic" and q["transitions"] == "smooth"
    assert q["word_captions"] == "pop" and q["living_world"] and q["parallax_foreground"]
    assert q["scene_art"]["enabled"] is False                  # heavier feature: off by default
    bad = clean({"lipsync": "loud", "camera": None, "living_world": "false", "scene_art": {"max_short": 99, "timeout": "x"}})
    assert bad["lipsync"] == DEFAULTS["lipsync"] and bad["camera"] == "classic" and bad["living_world"] is False
    assert bad["scene_art"]["max_short"] == 8 and bad["scene_art"]["timeout"] == 45
    assert clean({"scene_art": True})["scene_art"]["enabled"] is True


def test_quality_resolve_layers(tmp_path, monkeypatch):
    import shortsgen.config as C
    from shortsgen.anim.quality import resolve
    (tmp_path / "animation.json").write_text(json.dumps({"lipsync": "words", "_comment": "x"}))
    monkeypatch.setattr(C, "CONFIG_DIR", tmp_path)
    monkeypatch.delenv("ANIM_OPTIONS", raising=False)
    assert resolve({"animation": {"camera": "classic"}})["lipsync"] == "words"
    assert resolve({"animation": {"camera": "classic"}})["camera"] == "classic"
    monkeypatch.setenv("ANIM_OPTIONS", json.dumps({"scene_art": True, "lipsync": "off"}))
    q = resolve({})
    assert q["lipsync"] == "off" and q["scene_art"]["enabled"] is True
    monkeypatch.setenv("ANIM_OPTIONS", "{not json")
    assert resolve({})["lipsync"] == "words"


def test_generate_passes_dashboard_anim_options():
    src = (ROOT / "generate.py").read_text()
    assert 'os.environ["ANIM_OPTIONS"]' in src and 'opts.get("anim")' in src
    cfg = json.loads((ROOT / "config/animation.json").read_text())
    assert cfg["scene_art"]["enabled"] is False and cfg["lipsync"] == "audio"


# ----------------------------------------------------------------------------- lip-sync
def test_envelope_follows_speech_bursts():
    from shortsgen.anim.lipsync import RATE, envelope_from_samples, level
    sr = 8000
    t = np.arange(int(sr * 1.2)) / sr
    x = np.where((t > 0.2) & (t < 0.5) | (t > 0.8) & (t < 1.0), 0.4 * np.sin(2 * np.pi * 220 * t), 0.0)
    env = envelope_from_samples(x, sr)
    assert abs(len(env) - 1.2 * RATE) <= 1
    assert level(env, 0.35) > 0.7 and level(env, 0.1) < 0.05 and level(env, 0.68) < 0.15 and level(env, 0.9) > 0.6
    assert level(env, 5.0) == 0.0 and level([], 0.3) == 0.0
    assert envelope_from_samples(np.zeros(4000)) == [0.0] * 25        # 0.5 s of silence


def test_envelope_from_audio_file(tmp_path):
    from shortsgen.audio import write_wav
    from shortsgen.anim.lipsync import envelope
    sr = 44100
    t = np.arange(sr) / sr
    write_wav(tmp_path / "v.wav", (0.3 * np.sin(2 * np.pi * 180 * t) * (t > 0.5)).astype(np.float32))
    env = envelope(tmp_path / "v.wav")
    assert env and max(env[:20]) < 0.05 and min(env[30:48]) > 0.5
    assert envelope(tmp_path / "missing.mp3") == []            # unreadable -> words fallback, never a crash


def test_mouth_modes_and_malayalam_shapes():
    from shortsgen.anim.lipsync import mouth, roundness
    env = [0.0] * 10 + [0.9] * 20 + [0.0] * 10
    words = [{"word": "hello", "start": 0.2, "end": 0.6}]
    assert mouth(env, words, 0.1)[0] == 0.0 and mouth(env, words, 0.4)[0] > 0.6
    assert mouth(env, words, 0.4, "off") == (0.0, 0.0)
    assert mouth(None, words, 0.4)[0] > 0                         # no envelope -> word-timing visemes
    assert roundness([{"word": "പോ", "start": 0, "end": 0.4}], 0.2) == 1.0      # o-sign -> round lips
    assert roundness([{"word": "പാ", "start": 0, "end": 0.4}], 0.2) == 0.0
    # Malayalam speech with an envelope opens the mouth (the old English-only vowel guess gave every word one shape)
    assert mouth(env, [{"word": "അമ്മൂമ്മ", "start": 0.2, "end": 0.6}], 0.4)[0] > 0.6


def _drawer(scenes_n=3, q=None, W=270, H=480, env=None):
    from shortsgen import story
    from shortsgen.anim.quality import clean
    from shortsgen.anim.renderer import FrameDrawer
    from shortsgen.anim.theme import Theme
    import shortsgen.anim.world as WM
    from test_fix10_story import ML
    WM._CACHE.clear()
    s = story.build(ML, lang="ml")
    th = Theme("flat-cartoon")
    th.d["story_cast"] = s["story_cast"]
    th.d["quality"] = clean(q or {})
    scenes = [{"spec": sc["anim"], "start": i * 2.0, "end": i * 2.0 + 2, "words": [], "text": sc["text"], "env": env}
              for i, sc in enumerate(s["scenes"][:scenes_n])]
    return FrameDrawer({"W": W, "H": H, "fps": 10, "theme": th.d, "scenes": scenes, "world": "kl_house"})


def test_only_the_speaker_moves_its_mouth(monkeypatch):
    import skia
    from shortsgen.anim import rig
    env = [0.8] * 100
    d = _drawer(env=env)
    sc = next(x for x in d.scenes if x.kind == "dialogue" and x.speaker is not None and len(x.chars) > 1)
    calls = []
    orig = rig.Character.draw

    def spy(self, canvas, x, y, H, t, **kw):
        calls.append((self is sc.chars[sc.speaker]["ch"], kw.get("mouth"), self.voice))
        return orig(self, canvas, x, y, H, t, **kw)
    monkeypatch.setattr(rig.Character, "draw", spy)
    surf = skia.Surface(270, 480)
    sc.draw(surf.getCanvas(), 0.7)
    spk = [m for is_sp, m, v in calls if is_sp]
    others = [(m, v) for is_sp, m, v in calls if not is_sp]
    assert spk and spk[0][0] > 0.5
    assert others and all(m == (0.0, 0.0) and v == 0.0 for m, v in others)


def test_blinks_are_irregular_and_deterministic():
    from shortsgen.anim.quality import clean
    from shortsgen.anim.rig import Character
    from shortsgen.anim.theme import Theme
    th = Theme("flat-cartoon")
    th.d["quality"] = clean({})
    a, b = Character(th, seed=3), Character(th, seed=3)
    assert a._blinks == b._blinks and len(a._blinks) > 100
    gaps = {round(y - x, 2) for x, y in zip(a._blinks, a._blinks[1:])}
    assert len(gaps) > 20                                      # not a fixed period any more
    t = a._blinks[5]
    assert a.blink_amount(t + 0.08) < 0.1 and a.blink_amount(t + 0.5) == 1.0
    th.d["quality"] = clean({"blinks": False})
    assert Character(th, seed=3)._blinks == []                 # off -> the old periodic blink


def test_voice_drives_gestures():
    from shortsgen.anim.quality import clean
    from shortsgen.anim.rig import Character
    from shortsgen.anim.theme import Theme
    th = Theme("flat-cartoon")
    th.d["quality"] = clean({})
    ch = Character(th, pose="idle", seed=1)
    ch.talking_hand = True
    quiet = ch.solve(1.3)
    ch.voice = 1.0
    loud = ch.solve(1.3)
    assert loud["L"][1] < quiet["L"][1]                        # free hand lifts while speaking
    assert loud.get("head_nod", 0) > quiet.get("head_nod", 0)


# ----------------------------------------------------------------------------- camera / transitions
def test_cinematic_camera_is_eased_push():
    import skia  # noqa: F401
    from shortsgen.anim.quality import clean
    from shortsgen.anim.scenes import Ctx, make_scene
    from shortsgen.anim.icons import IconBank
    from shortsgen.anim.theme import Theme
    th = Theme("flat-cartoon")
    th.d["quality"] = clean({})
    ctx = Ctx(270, 480, th, IconBank(th), 30, specs=[{"type": "icon"}])
    sc = make_scene({"type": "icon", "emoji": "\u2728"}, ctx, 4.0, [], "x", 0)
    z = [sc.camera(t)["zoom"] for t in (0.0, 0.2, 2.0, 3.8, 4.0)]
    assert z[0] < z[2] < z[4] and (z[1] - z[0]) < (z[2] - z[1]) / 3     # starts slowly (ease-in), pushes in
    cine = sc.camera(1.0)
    th.d["quality"] = clean({"camera": "classic"})
    assert sc.camera(1.0) != cine                               # classic = the theme preset (pre-fix-12)


def test_smooth_transitions_plan_and_push_draws():
    import skia
    from shortsgen.anim.renderer import TDUR, transition_plan
    d = _drawer(scenes_n=6)
    assert "push" in TDUR

    class S:
        def __init__(self, kind, bg, art=None):
            self.kind, self.bg, self.s = kind, bg, {"art": art} if art else {}
    data = [S("data", f"b{i}") for i in range(8)]
    smooth = transition_plan(data, ["circle"], True, smooth=True)
    classic = transition_plan(data, ["circle"], True, smooth=False)
    assert "push" in smooth and "push" not in classic
    assert all(a != b for a, b in zip(smooth[1:], smooth[2:]))  # never the same transition twice in a row
    same = transition_plan([S("data", "x"), S("data", "x")], ["circle"], True, smooth=True)
    assert same[1] == "match"                                   # same set -> the camera glides on
    surf = skia.Surface(270, 480)
    d.transition(surf.getCanvas(), d.scenes[0], 1.9, d.scenes[1], 0.2, 2.2, 0.4, 22, "push")


# ----------------------------------------------------------------------------- living world
def test_living_kerala_sets():
    import skia
    from shortsgen.anim.living import draw_front
    from shortsgen.anim.quality import clean
    from shortsgen.anim.theme import Theme
    from shortsgen.anim.world import World
    th = Theme("flat-cartoon")
    th.d["quality"] = clean({})
    w = World("kl_backwaters", th, 270, 480)
    assert len(w._sway) >= 5 and w.front and w.__dict__.get("_has_clouds")
    assert len(w.live) >= 5                                    # palms + shimmer + rays + clouds + boat
    surf = skia.Surface(270, 480)
    c = surf.getCanvas()
    w.draw(c, 1.0, {"zoom": 1.04, "x": 6})
    draw_front(w, c, 1.0, {"zoom": 1.04, "x": 6})
    night = World("kl_beach@night", th, 270, 480)
    assert night.front and not any(getattr(f, "__qualname__", "").startswith("_rays_live") for _, f in night.live)
    th.d["quality"] = clean({"living_world": False, "parallax_foreground": False})
    off = World("kl_backwaters", th, 270, 480)
    assert not off.__dict__.get("_sway") and off.front is None
    indoor = World("kl_kitchen", Theme("flat-cartoon"), 270, 480)
    assert indoor.front is None


def test_full_frame_with_all_upgrades():
    import skia
    d = _drawer(scenes_n=4, env=[0.5] * 200)
    surf = skia.Surface(270, 480)
    for fi in (0, 15, 21, 35):
        d.draw(surf.getCanvas(), fi)


# ----------------------------------------------------------------------------- captions
def test_word_pop_tags():
    from shortsgen.captions import word_tag
    pop = word_tag("HELLO", False, 120, "pop")
    assert "\\t(120,200,\\fscx114\\fscy114" in pop and pop.endswith("HELLO{\\r}")
    assert word_tag("KEY", True, 0, "pop").startswith("{\\c&H0000E5FF")
    assert "\\fscx" not in word_tag("x", False, 5, "highlight") and "\\t(" in word_tag("x", False, 5, "highlight")
    assert word_tag("x", False, 5, "off") == "x"


def _scene(text, words):
    return [{"text": text, "keywords": [], "start": 0.0, "end": 3.0,
             "words": [{"word": w, "start": i * 0.5, "end": i * 0.5 + 0.4} for i, w in enumerate(words)]}]


@pytest.mark.parametrize("mode", ["short", "long"])
def test_build_ass_pops_each_word_malayalam_too(tmp_path, mode):
    from shortsgen.captions import build_ass
    ml = "ഓണത്തിന് ഉണ്ണി തറവാട്ടിൽ എത്തി"
    txt = build_ass(_scene(ml, ml.split()), tmp_path / "c.ass", 1080 if mode == "short" else 1920,
                    1920 if mode == "short" else 1080, mode, {"captions": {}}).read_text()
    lines = [ln for ln in txt.splitlines() if ln.startswith("Dialogue: 1")]
    assert lines and "\\fscx114" in lines[0]
    assert all(w in txt for w in ml.split())                   # Malayalam words intact (one tag run per word)
    assert ",0,0,1,," in txt.split("Style: Caption,")[1].split("\n")[0].replace(" ", "") or "Spacing" in txt
    off = build_ass(_scene(ml, ml.split()), tmp_path / "d.ass", 1080, 1920, "short", {"captions": {}},
                    style={"word_anim": "off"}).read_text()
    assert "\\fscx114" not in off and "\\t(" not in off


# ----------------------------------------------------------------------------- scene art
def test_scene_art_pick_and_prompts():
    from shortsgen.anim.sceneart import pick, prompt_for
    specs = [{"type": "counter"}, {"type": "title"}, {"type": "story", "bg": "kl_beach"}, {"type": "story"},
             {"type": "photo", "photo": "x.jpg"}, {"type": "story"}]
    assert pick(specs, 2) == [1, 2]
    dia = [{"type": "dialogue", "bg": "kl_house@morning"}] * 3 + [{"type": "dialogue", "bg": "kl_paddy"}]
    assert pick(dia, 1) == [0, 1, 2]                           # one image per place, shared by its lines
    p = prompt_for({"type": "dialogue", "bg": "kl_beach@evening"}, {}, "t")
    assert "Kerala beach" in p and "evening" in p and "no text" in p and "no people" in p


def test_scene_art_prepare_success_and_fallback(tmp_path):
    from shortsgen.anim.quality import clean
    from shortsgen.anim.sceneart import prepare
    from PIL import Image
    q = clean({"scene_art": {"enabled": True, "max_short": 2}})
    calls = []

    def ok(prompt, path, W, H, seed, timeout):
        calls.append(prompt)
        Image.new("RGB", (W, H), (90, 140, 200)).save(path)
        return True
    specs = [{"type": "title"}, {"type": "story"}, {"type": "story"}]
    rep = prepare(specs, [{"image_prompt": f"a lighthouse {k}"} for k in range(3)], "lighthouses", "short", 108, 192, tmp_path, q, fetch=ok)
    assert rep["images"] == 2 and specs[0].get("art") and specs[1].get("art") and not specs[2].get("art")

    def boom(*a, **k):
        raise RuntimeError("HTTP 502")
    specs2 = [{"type": "title"}, {"type": "story"}, {"type": "story"}]
    rep2 = prepare(specs2, [{"image_prompt": f"p{k}"} for k in range(3)], "x", "short", 108, 192, tmp_path, clean({"scene_art": {"enabled": True, "max_short": 3}}),
                   fetch=boom)
    assert rep2["images"] == 0 and rep2["failed"] == 2 and not any(s.get("art") for s in specs2)   # stops early
    specs3 = [{"type": "title"}]
    assert prepare(specs3, [{}], "x", "short", 108, 192, tmp_path, clean({}), fetch=ok)["images"] == 0   # off by default
    assert "art" not in specs3[0]


def test_scene_art_drawn_with_motion(tmp_path):
    import skia
    from PIL import Image
    Image.new("RGB", (270, 480), (200, 120, 60)).save(tmp_path / "a.jpg")
    d = _drawer(scenes_n=2)
    d.scenes[0].s["art"] = str(tmp_path / "a.jpg")
    arr = np.zeros((480, 270, 4), np.uint8)
    surf = skia.Surface(arr)
    d.draw(surf.getCanvas(), 5)
    px = arr[100, 135, :3]
    assert abs(int(px[0]) - 200) < 40 and abs(int(px[2]) - 60) < 40   # the art is the backdrop


def test_scene_art_never_uses_paid_token_or_ai_cartoon():
    src = (ROOT / "src/shortsgen/anim/sceneart.py").read_text()
    assert "POLLINATIONS_TOKEN" not in src and "ai-cartoon" not in src.replace("never the ai-cartoon", "")
    assert "_pollinations" in src                              # the free, anonymous endpoint


def test_pipeline_wires_envelopes_and_art():
    src = (ROOT / "src/shortsgen/pipeline.py").read_text()
    assert 'anim_theme.d["quality"] = quality' in src and 'item["env"] = envelope(' in src
    assert "prepare_art(" in src
