"""Fix-6: manual length, source links, single narrator voice, style schedule, render styles, Facebook fallback."""
import json
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def settings():
    return json.loads((ROOT / "config/settings.json").read_text())


def test_links_parsing():
    from shortsgen.sources import parse_links
    assert parse_links("https://a.com/x\nhttps://b.com/y, https://a.com/x") == ["https://a.com/x", "https://b.com/y"]
    assert parse_links("") == []
    assert len(parse_links(" ".join(f"https://s{i}.com" for i in range(9)))) == 5


def test_readable_extraction():
    from shortsgen.sources import readable
    html = """<html><head><title>T</title><meta property="og:title" content="Viral story"><meta name="description" content="Desc"></head>
    <body><nav>Home About Contact</nav><article><p>This is the first real paragraph of the article, long enough to be kept.</p>
    <script>var x = 1;</script><p>Second paragraph with more detail about the viral topic for readers.</p></article></body></html>"""
    title, desc, body = readable(html)
    assert title == "Viral story" and desc == "Desc"
    assert "first real paragraph" in body and "var x" not in body and "Home About" not in body


def test_style_schedule_rules(tmp_path, monkeypatch):
    from shortsgen import control
    ctl = {"style_schedule": {"rules": [
        {"id": "a", "style": "stickman", "dates": ["2026-12-08"], "shorts": 1, "from": "2026-12-04", "until": "2026-12-20"},
        {"id": "b", "style": "clay", "weekdays": [4], "shorts": 2, "from": "2026-12-04", "until": "2026-12-11"},
    ]}}
    p = tmp_path / "control.json"
    p.write_text(json.dumps(ctl))
    monkeypatch.setattr(control, "path", lambda: p)
    tue = date(2026, 12, 8)
    assert control.style_slots_for_day(tue, 4, datetime(2026, 12, 4, 9, 0)) == {1: "stickman"}          # 1 stickman + 3 usual
    fri = date(2026, 12, 11)                                              # clay rule expired (until exclusive)
    assert control.style_slots_for_day(fri, 4, datetime(2026, 12, 4, 9, 0)) == {}
    fri_prev = date(2026, 12, 4)
    assert control.style_slots_for_day(fri_prev, 4, datetime(2026, 12, 4, 9, 0)) == {1: "clay", 2: "clay"}
    assert control.style_for_slot({"date": "2026-12-08", "slot": 2}, "short") is None
    assert control.style_for_slot({"date": "2026-12-08", "slot": 1}, "short") == "stickman"
    assert control.style_for_slot({"date": "2026-12-08", "slot": "long"}, "long") is None


def test_render_styles_exist():
    from shortsgen.anim.theme import Theme, list_themes
    from shortsgen.anim.styles import stepped_time, style_of
    for n in ("stickman", "paper-cut", "clay"):
        assert n in list_themes()
    assert style_of(Theme("stickman")) == "stickman"
    assert style_of(Theme("paper-cut")) == "paper"
    assert style_of(Theme("clay")) == "clay"
    assert style_of(Theme("flat-cartoon")) == "default"
    assert stepped_time(1.05, "paper") == 1.0            # on twos: 15 drawings/s
    assert abs(stepped_time(1.05, "clay") - 1.0) < 1e-9
    assert stepped_time(1.05, "default") == 1.05


def test_single_narrator_voice(monkeypatch, tmp_path):
    from shortsgen import pipeline as P
    from shortsgen import tts
    calls = []

    def fake_synth(text, out, voice, rate="+0%", pitch="+0Hz", retries=4):
        calls.append((voice, tts.locked_voice()))
        Path(out).write_bytes(b"x" * 2000)
        # the locked voice fails on scene 2 -> VoiceUnavailable; fallback voice works
        if tts.locked_voice() == "en-US-BrianMultilingualNeural" and text == "two":
            raise tts.VoiceUnavailable("boom")
        return {"path": str(out), "duration": 2.0, "words": [], "voice": tts.locked_voice() or voice}
    monkeypatch.setattr(P, "synthesize", fake_synth)
    monkeypatch.setattr(tts, "lock_voice", tts.lock_voice)
    tts.lock_voice(None)
    scenes = [{"text": t, "speaker": sp} for t, sp in (("one", "narrator"), ("two", "scientist"), ("three", "kid"))]
    P.voice_scenes(scenes, tmp_path, settings(), "+0%")
    engines = {sc["tts_engine"] for sc in scenes}
    assert len(engines) == 1, engines                       # one voice for the whole video
    assert all(v == settings()["voice"] for v, _ in calls)  # character speakers never get their own voice
    tts.lock_voice(None)


def test_facebook_reel_vs_page_video(monkeypatch, tmp_path):
    from shortsgen import uploaders as U
    v = tmp_path / "v.mp4"
    v.write_bytes(b"0" * 100)
    monkeypatch.setenv("UPLOAD_MOCK", "1")
    r = U.upload_facebook(v, {"social_caption": "c", "plain_title": "t"}, 80, "short")
    assert r["type"] == "reel"
    r = U.upload_facebook(v, {"social_caption": "c", "plain_title": "t"}, 100, "short")
    assert r["type"] == "video"                              # > 90 s -> Page video endpoint
    r = U.upload_facebook(v, {"social_caption": "c", "plain_title": "t"}, 400, "long")
    assert r["type"] == "video"


def test_preview_jpeg(tmp_path, monkeypatch):
    from PIL import Image
    from shortsgen import previews
    monkeypatch.setattr(previews, "PREVIEW_DIR", tmp_path / "previews")
    src = tmp_path / "thumbnail.png"
    Image.new("RGB", (1080, 1920), (200, 100, 50)).save(src)
    rel = previews.make_preview(src, "20261204-120000-short")
    assert rel == "data/previews/20261204-120000-short.jpg"
    im = Image.open(tmp_path / "previews" / "20261204-120000-short.jpg")
    assert im.size == (400, 711)


def test_pipeline_source_links_not_shadowed():
    """The manual source-links parameter must not be overwritten by the series links inside pipeline.run."""
    import inspect
    from shortsgen import pipeline
    params = inspect.signature(pipeline.run).parameters
    assert "source_links" in params
    src = inspect.getsource(pipeline.run)
    assert "fetch_sources(links_in)" in src
    i_series = src.index("links, prev_part = series_links")
    assert "links_in = list(source_links or [])" in src[i_series:]


def test_facebook_reel_failure_falls_back_to_page_video(monkeypatch, tmp_path):
    from shortsgen import uploaders as U
    v = tmp_path / "v.mp4"
    v.write_bytes(b"0" * 100)
    monkeypatch.delenv("UPLOAD_MOCK", raising=False)
    monkeypatch.setattr(U, "mock", lambda: False)
    monkeypatch.setattr(U, "_probe_video", lambda p: {"duration": 62.0, "width": 1080, "height": 1920})

    def boom(*a, **k):
        raise RuntimeError("400: (#100) reel rejected")
    monkeypatch.setattr(U, "_fb_reel", boom)
    monkeypatch.setattr(U, "_fb_page_video", lambda *a, **k: {"id": "fb123", "type": "video", "scheduled": False})
    r = U.upload_facebook(v, {"social_caption": "c", "plain_title": "t"}, 60, "short")
    assert r["id"] == "fb123" and r["type"] == "video" and "reel" in r["reel_error"]


def test_facebook_long_horizontal_uses_page_video(monkeypatch, tmp_path):
    from shortsgen import uploaders as U
    v = tmp_path / "v.mp4"
    v.write_bytes(b"0" * 100)
    monkeypatch.setattr(U, "mock", lambda: False)
    monkeypatch.setattr(U, "_probe_video", lambda p: {"duration": 400.0, "width": 1920, "height": 1080})
    called = []
    monkeypatch.setattr(U, "_fb_reel", lambda *a, **k: called.append("reel"))
    monkeypatch.setattr(U, "_fb_page_video", lambda *a, **k: called.append("page") or {"id": "p1", "type": "video"})
    U.upload_facebook(v, {"social_caption": "c", "plain_title": "t"}, 400, "long")
    assert called == ["page"]


def test_sources_context_builds_from_links(monkeypatch):
    from shortsgen import sources
    monkeypatch.setattr(sources, "fetch_link", lambda u: {"url": u, "kind": "article", "title": "Viral thing - Wikipedia",
                                                          "text": "Fact one about the viral thing. " * 5, "ok": True})
    r = sources.fetch_sources(["https://en.wikipedia.org/wiki/Viral"])
    assert r["titles"] == ["Viral thing - Wikipedia"]
    assert "[Source 1]" in r["context"] and "Fact one" in r["context"]


def test_writer_grounding_includes_user_sources():
    from shortsgen import writer
    topic = {"title": "T", "context": "SOURCES PROVIDED BY THE USER ...\nSome source text", "user_sources": {"links": ["u"]}}
    g = writer._grounding(topic)
    assert "Some source text" in g
