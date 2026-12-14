import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from shortsgen import story  # noqa: E402

ML = """Title: അമ്മൂമ്മയുടെ വിളക്ക്
Characters:
അമ്മൂമ്മ - grandmother, kasavu saree
ഉണ്ണി - 8 year old boy
അച്ഛൻ - father, mundu
[Scene: വീട്, രാവിലെ]
Narrator: ഓണത്തിന് ഉണ്ണി എത്തി.
ഉണ്ണി: അമ്മൂമ്മേ, ഇന്ന് എന്താ പരിപാടി?
അമ്മൂമ്മ (ചിരിച്ചുകൊണ്ട്): പാടത്ത് പോകാം.
രംഗം: പാടം
അച്ഛൻ: നോക്ക്, എന്ത് പച്ചപ്പ്!
# അമ്പലം, വൈകുന്നേരം
ഉണ്ണി: എത്ര വിളക്കുകളാ!
[Scene: കടപ്പുറം]
അമ്മൂമ്മ: സൂര്യൻ മുങ്ങുന്നു."""


def test_parse_dialogue_and_scenes():
    p = story.parse(ML, "ml")
    assert p["title"] == "അമ്മൂമ്മയുടെ വിളക്ക്"
    assert list(p["characters"]) == ["അമ്മൂമ്മ", "ഉണ്ണി", "അച്ഛൻ"]
    assert len(p["scenes"]) == 4
    first = p["scenes"][0]["lines"]
    assert first[0]["speaker"] is None and first[1]["speaker"] == "ഉണ്ണി"
    assert first[2]["expr"] == "happy" and "ചിരിച്ചു" not in first[2]["text"]


def test_places_time_continuity():
    pl = story.plan(story.parse(ML, "ml"), "ml")
    bgs = [ln["spec"]["bg"] for ln in pl["lines"]]
    assert bgs[0] == "kl_house@morning"
    assert "kl_paddy@morning" in bgs                   # time carries over to the next place
    assert "kl_temple@evening" in bgs
    assert bgs[-1] == "kl_beach@evening"               # evening continues on the beach


def test_kinds_and_distinct_ml_voices():
    pl = story.plan(story.parse(ML, "ml"), "ml")
    c = pl["cast"]
    assert c["അമ്മൂമ്മ"]["kind"] == "grandmother" and c["ഉണ്ണി"]["kind"] == "boy" and c["അച്ഛൻ"]["kind"] == "father"
    assert c["അമ്മൂമ്മ"]["voice"] == "ml-IN-SobhanaNeural" and c["അച്ഛൻ"]["voice"] == "ml-IN-MidhunNeural"
    voices = [(x["voice"], x["rate"], x["pitch"]) for x in list(c.values()) + [pl["narrator"]]]
    assert len(set(voices)) == len(voices)
    same = [v for v in voices if v[0] == "ml-IN-SobhanaNeural"]
    assert abs(int(same[0][2][:-2]) - int(same[1][2][:-2])) >= 12
    assert c["അമ്മൂമ്മ"]["look"]["skirt_long"] and c["അമ്മൂമ്മ"]["look"]["hair"] == "#D7D7D7"
    assert c["ഉണ്ണി"]["look"]["scale"] < 0.8


def test_english_voices_and_generic_sets():
    txt = "[Scene: city, night]\nMaya (9 year old girl): Look!\nTom: Wow, the city lights!\nMaya: Let's go home."
    pl = story.plan(story.parse(txt, "en"), "en")
    vs = {n: c["voice"] for n, c in pl["cast"].items()}
    assert len(set(vs.values())) == 2
    assert pl["lines"][0]["spec"]["bg"] == "city@night"


def test_looks_are_deterministic():
    a = story.look_for("Ammu", "girl", "", True)
    b = story.look_for("Ammu", "girl", "", True)
    assert a == b and a["head"] > 1.1


def test_is_story_script():
    assert story.is_story_script("A: hi\nB: hello")
    assert not story.is_story_script("Octopuses have three hearts. They are smart.")


def test_build_without_llm(monkeypatch):
    s = story.build(ML, lang="ml")
    assert s["story_video"] and s["language"] == "ml"
    assert s["scenes"][-1].get("ml_cta")                 # Malayalam CTA narrated at the end
    assert all(sc["anim"]["type"] == "dialogue" for sc in s["scenes"])
    assert any(sc["no_captions"] for sc in s["scenes"]) and not s["scenes"][0]["no_captions"]
    assert set(s["story_cast"]) == {"അമ്മൂമ്മ", "ഉണ്ണി", "അച്ഛൻ"}


def test_dialogue_scene_draws():
    import skia
    from shortsgen.anim.renderer import FrameDrawer
    from shortsgen.anim.theme import Theme
    s = story.build(ML, lang="ml")
    th = Theme("flat-cartoon")
    th.d["story_cast"] = s["story_cast"]
    scenes = [{"spec": sc["anim"], "start": i * 2.0, "end": i * 2.0 + 2, "words": [], "text": sc["text"]}
              for i, sc in enumerate(s["scenes"][:4])]
    d = FrameDrawer({"W": 270, "H": 480, "fps": 10, "theme": th.d, "scenes": scenes, "world": "kl_house"})
    assert d.trans[1] == "cut" and d.trans[3] == "dissolve"    # same place = cut, new place = blend
    surf = skia.Surface(270, 480)
    d.draw(surf.getCanvas(), 15)
