"""Fix-3 regressions: a model that keeps writing short narration, or a 429/503 storm, must never end a run."""
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from shortsgen import config, llm, writer  # noqa: E402


def _line(n, k=0):
    base = ("volcanic ash particles collide high in the plume and build an enormous electric charge that finally "
            "snaps into a lightning bolt across the dark sky above the crater rim").split()
    return " ".join((base * 3)[k:k + n]).capitalize() + "."


@pytest.fixture
def fake_llm(monkeypatch):
    """A writer model that always comes in ~45% short; the 'expand' follow-up works (unless told otherwise)."""
    calls = {"outline": 0, "section": 0, "expand": 0, "short": 0, "other": 0}
    state = {"expand_ok": True}

    def complete(prompt, system="", temperature=0.9, want_json=False, retries_per_provider=2, reviewer=False, rotate=0):
        if "narration lines total" in prompt:
            calls["expand"] += 1
            if not state["expand_ok"]:
                return "not json at all"
            n = int(re.search(r"These (\d+) narration lines", prompt).group(1))
            per = int(re.search(r"about (\d+) words per line", prompt).group(1))
            lines = [_line(per, k) for k in range(n)]
            lines[-1] = lines[-1][:-1] + "? Tell me in the comments!"
            return json.dumps({"lines": lines})
        if prompt.startswith("Plan a"):
            calls["outline"] += 1
            n = int(re.search(r"Exactly (\d+)", prompt).group(1))
            return json.dumps({"title": "Why Volcanoes Make Lightning", "hook_text": "VOLCANO LIGHTNING",
                               "intro": [{"text": _line(14)}, {"text": _line(14, 3)}, {"text": _line(14, 5)}],
                               "sections": [{"heading": f"Part {i + 1}", "points": ["a", "b"]} for i in range(n)],
                               "outro": [{"text": _line(12)}, {"text": "Which part surprised you? Tell me in the comments!"}],
                               "description": "d", "hashtags": ["#facts"], "tags": ["volcano"]})
        if prompt.startswith("Write narration for section"):
            calls["section"] += 1
            return json.dumps({"scenes": [{"text": _line(9, k), "mood": "curious"} for k in range(8)]})  # 72 words
        if prompt.startswith("Write a YouTube Short script"):
            calls["short"] += 1
            sc = [{"text": _line(8, k), "mood": "curious"} for k in range(12)]                          # ~96 words
            sc[-1] = {"text": "Would you watch this? Tell me in the comments!"}
            return json.dumps({"title": "Volcanoes Make Lightning", "hook_text": "VOLCANO LIGHTNING", "scenes": sc,
                               "description": "d", "hashtags": ["#Shorts"], "tags": ["volcano"]})
        calls["other"] += 1
        return "{}"

    monkeypatch.setattr(llm, "complete", complete)
    monkeypatch.setattr(writer, "llm_topic_check", lambda *a, **k: None)
    monkeypatch.setattr(writer, "on_topic_error", lambda *a, **k: None)
    return calls, state


TOPIC = {"topic": "Why do volcanoes make lightning?", "category": "Mind-Blowing Facts", "kind": "general"}
NICHE = {"niche": "Interesting Facts Mix"}


def test_long_short_sections_still_give_a_full_script(fake_llm):
    calls, _ = fake_llm
    s = writer.write_long(dict(TOPIC), NICHE, config.load_settings(), None, "standard", 300)
    secs = s["sections"]
    assert len(secs) == 4                                   # 300 s -> 4 sections, none dropped
    assert all(writer.scene_words(x["scenes"]) >= 130 for x in secs)      # expanded towards ~162 words
    assert s["word_count"] / 2.4 >= 270                     # ~5 min of narration before pace/pauses
    # quota: <= 3 tries per section + 1 expand each (+2 for its retry), never the old 4 x 4 + full re-run
    assert calls["section"] <= 8 and calls["expand"] <= 8 and calls["outline"] <= 4


def test_long_survives_when_expand_fails_too(fake_llm):
    calls, state = fake_llm
    state["expand_ok"] = False
    s = writer.write_long(dict(TOPIC), NICHE, config.load_settings(), None, "standard", 300)
    assert len(s["sections"]) == 4 and s["word_count"] > 250     # short but usable: the pipeline paces/pads it


def test_short_near_miss_is_kept_and_expanded(fake_llm):
    calls, _ = fake_llm
    s = writer.write_short(dict(TOPIC), NICHE, config.load_settings(), "standard")
    assert s["word_count"] >= 150 and "comment" in s["scenes"][-1]["text"].lower()
    assert calls["short"] <= 4


def test_complete_json_returns_best_attempt_instead_of_raising(monkeypatch):
    replies = iter([json.dumps({"scenes": [{"text": "a b c"}] * 5}), json.dumps({"scenes": [{"text": "a b c d e"}] * 5})])
    monkeypatch.setattr(llm, "complete", lambda *a, **k: next(replies))
    d = llm.complete_json("p", "s", lambda d: "too short", attempts=2,
                          salvage=lambda d: float(sum(len(x["text"].split()) for x in d["scenes"])))
    assert d["scenes"][0]["text"] == "a b c d e"
    with pytest.raises(llm.LLMError):                       # no salvage -> old behaviour
        monkeypatch.setattr(llm, "complete", lambda *a, **k: "{}")
        llm.complete_json("p", "s", lambda d: "bad", attempts=2)


class _Resp:
    def __init__(self, code, body, headers=None):
        self.status_code, self._b, self.headers = code, body, headers or {}
        self.ok = code < 300
        self.text = json.dumps(body)

    def json(self):
        return self._b


def test_503_429_storm_falls_back_to_groq_and_cools_down(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setenv("GROQ_API_KEY", "y")
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    llm._BUSY.clear(), llm._BAD_MODELS.clear(), llm._DISABLED.clear()
    hits = {"gemini": 0, "groq": 0}

    def post(url, **kw):
        if "generativelanguage" in url:
            hits["gemini"] += 1
            return _Resp(503 if hits["gemini"] % 2 else 429, {"error": {"message": "high demand"}})
        hits["groq"] += 1
        return _Resp(200, {"choices": [{"message": {"content": '{"ok": true}'}}]})

    monkeypatch.setattr(llm.requests, "post", post)
    for _ in range(3):
        assert llm.complete_json("p", "s", lambda d: None) == {"ok": True}
    # first call tries each Gemini model once (x2 provider retries); afterwards they are cooling down: 1 probe max
    assert hits["groq"] == 3
    assert hits["gemini"] <= len(llm.GEMINI_MODELS) * 2 + 4
    llm._BUSY.clear()


def test_pad_pauses_makes_up_duration():
    from shortsgen.pipeline import pad_pauses
    sc = [{"gap": 0.12, "mood": "dramatic" if i % 3 == 0 else "curious", "section_start": i % 8 == 0} for i in range(45)]
    total = pad_pauses(sc, 285.0, 301.0)
    assert 300.5 <= total <= 301.5 and max(s["gap"] for s in sc) <= 0.12 + 0.7 and sc[-1]["gap"] == 0.12
