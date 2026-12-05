"""Fix-7: a user-given manual/calendar topic is authoritative."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def test_topic_terms():
    from shortsgen.research import topic_terms
    assert topic_terms("Kerala and Madagascar") == ["Kerala", "Madagascar"]
    assert topic_terms("cats vs dogs") == ["cats", "dogs"]
    assert topic_terms("Tetris") == ["tetris"]


def _topic():
    return {"topic": "Kerala and Madagascar", "user_topic": True,
            "research": {"strict": True, "terms": ["Kerala", "Madagascar"], "kind": "general"}}


def test_user_topic_validation_catches_drift():
    from shortsgen import writer
    diverted = {"title": "Kerala and Madagascar Shared a Red Carpet Secret", "scenes": [
        {"text": "The Met Gala red carpet was crafted in Kerala."},
        {"text": "The raw material came from Madagascar for the red carpet."},
        {"text": "Celebrities loved it. Tell me in the comments!"}]}
    err = writer.user_topic_error(diverted, _topic())
    assert err and "news event" in err
    good = {"title": "Kerala and Madagascar: Two Worlds Across the Indian Ocean", "scenes": [
        {"text": "Kerala is a tropical state on India's south-west coast."},
        {"text": "Madagascar is the world's fourth-largest island."},
        {"text": "Kerala and Madagascar were once joined in one supercontinent."},
        {"text": "Madagascar has lemurs, Kerala has the Western Ghats. Tell me in the comments!"}]}
    assert writer.user_topic_error(good, _topic()) is None


def test_user_topic_validation_requires_both_terms_in_title():
    from shortsgen import writer
    d = {"title": "Kerala: God's Own Country", "scenes": [{"text": "Kerala is green."}, {"text": "Madagascar is an island."},
                                                         {"text": "Kerala again."}, {"text": "Madagascar again."}]}
    err = writer.user_topic_error(d, _topic())
    assert err and "Madagascar" in err


def test_validation_ignores_automatic_topics():
    from shortsgen import writer
    assert writer.user_topic_error({"title": "x", "scenes": []}, {"topic": "Kerala and Madagascar"}) is None


def test_retry_keeps_manual_topic(monkeypatch):
    from shortsgen import runner
    calls = []

    def fake_run(**kw):
        calls.append(kw.get("topic"))
        if len(calls) == 1:
            raise RuntimeError("boom")
        return {"ok": True}
    monkeypatch.setattr(runner.pipeline, "run", fake_run)
    monkeypatch.setattr(runner.notify, "send", lambda *a, **k: None)
    monkeypatch.setattr(runner.time, "sleep", lambda s: None)
    runner._retrying({"manual": True, "topic": "Kerala and Madagascar"}, 2)
    assert calls == ["Kerala and Madagascar", "Kerala and Madagascar"]
    calls.clear()
    runner._retrying({"topic": "auto topic"}, 2)
    assert calls == ["auto topic", None]          # scheduled automatic topic: fresh topic on retry (unchanged)


def test_user_topic_validation_catches_other_field_list_item():
    from shortsgen import writer
    d = {"title": "Kerala and Madagascar Were Once Connected!", "scenes": [
        {"text": "Kerala is on India's south-west coast."},
        {"text": "Madagascar is an island off Africa."},
        {"text": "Kerala and Madagascar were once joined in Gondwana."},
        {"text": "Madagascar has lemurs and Kerala has backwaters."},
        {"text": "Number 1: Cosmic Space Connection! Satellites track how the crust moves."}]}
    err = writer.user_topic_error(d, _topic())
    assert err and "another field" in err


def test_lock_replaces_rotating_niche_category(monkeypatch):
    from shortsgen import research
    monkeypatch.setattr(research, "_entity_summary", lambda term: None)
    t = research.lock_user_topic({"topic": "Kerala and Madagascar", "category": "space and astronomy facts"})
    assert t["category"] == "Kerala and Madagascar"
    assert t["niche_category"] == "space and astronomy facts"
    assert t["user_topic"] is True
