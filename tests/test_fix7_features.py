"""Fix-7 extras: trending radar, best time to post, chapters, watch-next, weekly report."""
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def test_chapters_follow_youtube_rules():
    from shortsgen.metadata import build_chapters
    scenes = [{"start": 0, "end": 20, "section": "Intro"}, {"start": 20, "end": 60, "section": "One"},
              {"start": 60, "end": 64, "section": "Tiny"},        # < 10 s -> merged into previous
              {"start": 64, "end": 120, "section": "Two"}, {"start": 120, "end": 125, "section": "Outro"}]  # last < 10 s
    ch = build_chapters(scenes)
    assert ch[0][0] == 0.0
    assert len(ch) >= 3
    ts = [t for t, _ in ch]
    assert all(b - a >= 10 for a, b in zip(ts, ts[1:]))
    assert 125 - ts[-1] >= 10


def test_chapters_need_three():
    from shortsgen.metadata import build_chapters
    assert build_chapters([{"start": 0, "end": 30, "section": "A"}, {"start": 30, "end": 60, "section": "B"}]) == []


def test_radar_buttons_fit_telegram_limit(tmp_path, monkeypatch):
    from shortsgen import radar
    data = {"date": "2026-12-05", "niche": "Interesting Facts Mix", "topics": [
        {"id": i, "topic": "A very long trending topic title about something " * 2, "why": "why", "source": "Google News"}
        for i in range(1, 7)]}
    kb = radar.telegram_buttons(data)
    for row in kb["inline_keyboard"]:
        for b in row:
            assert len(b["callback_data"].encode()) <= 64
    assert "Trending radar" in radar.telegram_text(data)


def test_radar_dedupe_and_safety():
    from shortsgen.radar import _dedupe
    items = [{"title": "New comet discovered", "snippet": ""}, {"title": "new comet discovered!", "snippet": ""},
             {"title": "Election results shock", "snippet": ""}]
    out = _dedupe(items)
    assert [o["title"] for o in out] == ["New comet discovered"]


def test_best_time_toggle_off_means_uniform(monkeypatch):
    import random
    from datetime import time
    from shortsgen import besttime, schedule
    monkeypatch.setattr(besttime, "enabled", lambda: False)
    monkeypatch.setattr(besttime, "hour_scores", lambda mode: {10: 5.0})
    t = schedule.pick_time(date(2026, 12, 7), (time(9), time(12)), "short", random.Random(1))
    assert 9 <= t.hour < 12


def test_long_time_stays_in_reachable_window(monkeypatch):
    from shortsgen import besttime
    from shortsgen.config import IST
    monkeypatch.setattr(besttime, "enabled", lambda: True)
    monkeypatch.setattr(besttime, "hour_scores", lambda mode: {8: 9.0, 19: 2.0, 20: 1.0})
    day = date(2026, 12, 6)
    lo = datetime(2026, 12, 6, 18, 30, tzinfo=IST)
    hi = datetime(2026, 12, 6, 21, 30, tzinfo=IST)
    t = besttime.long_time(day, "20:00", lo, hi)
    assert lo <= t <= hi            # the 08:00 best hour is unreachable -> never chosen


def test_watch_next_window():
    from shortsgen.watchnext import window
    assert window(300)[0] == 291.0
    assert window(20) is None


def test_weekly_report_text():
    from shortsgen.weekly import text
    rep = {"at": "2026-12-06T22:00+05:30", "videos": 3, "total_views": 1200, "week_views": 300,
           "top": {"id": "abc", "title": "Top <video>", "views": 900, "week_views": 200}, "subs_net": 5,
           "watch_minutes": 120.0, "best_topic": ("Octopus", 400.0, 1), "best_style": None, "best_hour": "19:00 IST"}
    s = text(rep)
    assert "Weekly performance" in s and "youtu.be/abc" in s and "&lt;video&gt;" in s and "+5" in s
