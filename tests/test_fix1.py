"""Fix-1 regressions: description footer, CTA windows, duration window/trim, quiz off, LLM order, commit paths."""
import importlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def settings():
    return json.loads((ROOT / "config/settings.json").read_text())


def test_footer_and_removed_lines():
    from shortsgen import metadata
    s = settings()
    script = {"title": "Why the Moon drifts away", "description": "The Moon moves 3.8 cm a year.", "hashtags": ["#moon"],
              "tags": ["moon"], "topic": "Moon", "category": "space"}
    scenes = [{"text": "The Moon drifts away."}, {"text": "Would you visit? Tell me in the comments!"}]
    m = metadata.build_metadata(script, scenes, "short", extra=["Sources: x"], settings=s)
    d = m["description"]
    assert "Subscribe us on Youtube :- https://www.youtube.com/@NidhiVerseSimplified" in d
    assert "Follow us on Facebook :- https://www.facebook.com/NidhiVerseSimplified/" in d
    assert d.index("Follow us on Facebook") < d.index("#moon")
    assert "Twemoji" not in d and "Made with AI assistance" not in d


def test_cta_windows():
    from shortsgen.anim.thumbnail import cta_windows
    s = settings()
    assert len(cta_windows(s, "short", 95, 88)) == 1
    w = cta_windows(s, "long", 420, 410)
    assert len(w) == 2 and 150 < w[0][0] < 270 and w[1][0] + w[1][1] <= 420


def test_duration_window_and_trim():
    from shortsgen import pipeline as P
    s = settings()
    lo, hi = P.duration_window("short", s)
    assert lo == 60 and hi <= 110
    assert P.duration_window("long", s) == (300, 480)
    # fix-6: a manual length is honoured as asked (no 60-110 s / 5-8 min channel window), only a 10 s technical floor
    assert P.clamp_seconds(200, "short", s) == 200 and P.clamp_seconds(30, "long", s) == 30
    assert P.clamp_seconds(5, "short", s) == P.MIN_MANUAL_SECONDS
    assert P.duration_window("short", s, 30) == (30 * 0.92, 30 * 1.08)
    scenes = [{"text": f"s{i}", "audio_duration": 10.0} for i in range(14)]
    scenes[5]["beat"] = "fact"
    total = P.trim_scenes(scenes, 14 * 10.12, 110)
    assert total <= 110 and scenes[0]["text"] == "s0" and scenes[-1]["text"] == "s13"
    assert any(sc.get("beat") for sc in scenes)


def test_quiz_not_in_auto_rotation():
    from shortsgen import formats as F
    s = settings()
    picks = {F.pick_format(s, {"videos": []}, "short", seed=i) for i in range(200)}
    assert "quiz" not in picks
    assert F.pick_format(s, {"videos": []}, "short", forced="quiz") == "quiz"     # still available manually


def test_llm_default_order(monkeypatch):
    for k in ("LLM_PROVIDER", "LLM_DISABLE"):
        monkeypatch.delenv(k, raising=False)
    from shortsgen import llm
    importlib.reload(llm)
    assert llm.provider_order()[:3] == ["gemini", "groq", "pollinations"]


def test_commit_data_skips_missing_paths(tmp_path):
    remote = tmp_path / "r.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    w = tmp_path / "w"
    subprocess.run(["git", "clone", "-q", str(remote), str(w)], check=True, capture_output=True)
    g = lambda *a: subprocess.run(["git", *a], cwd=w, check=True, capture_output=True)
    g("config", "user.email", "t@t"); g("config", "user.name", "t")
    (w / "data/history").mkdir(parents=True)
    (w / "data/history/a.json").write_text("{}")
    g("add", "-A"); g("commit", "-qm", "init"); g("push", "-q", "origin", "HEAD")
    (w / "data/history/a.json").write_text('{"x": 1}')
    r = subprocess.run([sys.executable, str(ROOT / "scripts/commit_data.py"), "data", "data/history", "data/missing",
                        "config/nope.json"], cwd=w, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "pushed" in r.stdout


def test_tts_falls_back_offline(monkeypatch, tmp_path):
    import shortsgen.tts as T
    importlib.reload(T)

    async def boom(*a, **k):
        raise Exception("No audio was received")
    calls = []
    monkeypatch.setattr(T, "_synth", boom)
    monkeypatch.setattr(T.time, "sleep", lambda s: None)
    monkeypatch.setattr(T, "offline_synthesize",
                        lambda text, out, voice, rate="+0%": calls.append(voice) or
                        {"path": str(out), "duration": 1.0, "words": [], "voice": "piper:en_US-ryan-medium"})
    r = T.synthesize("hello there", tmp_path / "a.mp3", "en-US-AndrewNeural", retries=2)
    assert r["voice"].startswith("piper") and T._EDGE_DOWN["flag"]
    r2 = T.synthesize("second line", tmp_path / "b.mp3", "en-US-AndrewNeural")     # straight offline now
    assert r2["voice"].startswith("piper") and len(calls) == 2


def test_llm_missing_key_reported(monkeypatch):
    from shortsgen import llm
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GROQ_API_KEY", "x")
    assert llm.missing_keys() == ["gemini"]
    assert "gemini" not in llm.provider_order()
