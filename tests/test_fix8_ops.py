"""Fix-8: long-video catch-up, missed-long health check, Facebook chunked upload (mocked)."""
import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from shortsgen.config import IST  # noqa: E402


# ------------------------------------------------------------------ item 3: long videos on schedule
@pytest.fixture
def no_slots(monkeypatch):
    from shortsgen import schedule
    done = {}
    monkeypatch.setattr(schedule, "slot_done", lambda s: done.get((s["date"], s["slot"])))
    return done


def _settings():
    from shortsgen.config import load_settings
    s = load_settings()
    s.setdefault("schedule", {})
    return s


def test_long_slot_on_time(no_slots):
    from shortsgen import schedule
    now = datetime(2026, 12, 9, 17, 3, tzinfo=IST)            # Wednesday 17:03 IST (normal cron)
    s = schedule.next_slot("long", _settings(), now)
    assert s and s["slot"] == "long" and s["publish_at"].startswith("2026-12-09T20:00") and not s.get("late")


def test_long_slot_late_cron_catches_up(no_slots):
    from shortsgen import schedule
    now = datetime(2026, 12, 9, 20, 40, tzinfo=IST)           # GitHub ran the cron 3.5 h late
    s = schedule.next_slot("long", _settings(), now)
    assert s and s["late"] and s["date"] == "2026-12-09"
    assert datetime.fromisoformat(s["publish_at"]) > now      # publishes right after upload


def test_long_slot_not_twice_and_not_on_off_days(no_slots):
    from shortsgen import schedule
    no_slots[("2026-12-09", "long")] = {"done": True}
    assert schedule.next_slot("long", _settings(), datetime(2026, 12, 9, 19, 20, tzinfo=IST)) is None
    assert schedule.next_slot("long", _settings(), datetime(2026, 12, 10, 19, 20, tzinfo=IST)) is None   # Thursday
    assert schedule.next_slot("long", _settings(), datetime(2026, 12, 9, 23, 30, tzinfo=IST)) is None    # after deadline


def test_backup_cron_and_queueing():
    import yaml
    wf = yaml.safe_load((ROOT / ".github/workflows/longform.yml").read_text())
    crons = [c["cron"] for c in wf[True]["schedule"]]
    assert "30 11 * * *" in crons and "50 13 * * *" in crons
    assert "run_id" not in str(wf["concurrency"]["group"])


def test_health_reports_missed_long(no_slots, monkeypatch):
    from shortsgen import ops
    monkeypatch.setattr("shortsgen.control.automation_enabled", lambda *a, **k: True, raising=False)
    now = datetime(2026, 12, 9, 6, 0, tzinfo=IST)             # Wed; previous long days: Sun 6, Fri 4, Wed 2
    no_slots[("2026-12-06", "long")] = {"done": True}
    no_slots[("2026-12-02", "long")] = {"done": True}
    r = ops.long_schedule_check(now)
    assert not r["ok"] and r["missed"] == ["Fri 04 Dec"]


def test_health_single_daily_run():
    import yaml
    wf = yaml.safe_load((ROOT / ".github/workflows/health.yml").read_text())
    assert [c["cron"] for c in wf[True]["schedule"]] == ["30 0 * * *"]


# ------------------------------------------------------------------ item 4: Facebook chunked upload
class Resp:
    def __init__(self, code, body):
        self.status_code, self._b, self.ok = code, body, 200 <= code < 300
        self.text = "" if body is None else str(body)

    def json(self):
        if self._b is None:
            raise ValueError("no json")
        return self._b


@pytest.fixture
def fb(monkeypatch, tmp_path):
    from shortsgen import uploaders as U
    monkeypatch.setenv("FB_PAGE_ID", "PAGE")
    monkeypatch.setenv("FB_PAGE_TOKEN", "TOKEN")
    monkeypatch.delenv("FB_APP_ID", raising=False)
    monkeypatch.setattr(U, "mock", lambda: False)
    monkeypatch.setattr(U, "_probe_video", lambda v: {"duration": 400.0, "width": 1920, "height": 1080})
    monkeypatch.setattr(U.time, "sleep", lambda s: None)
    v = tmp_path / "v.mp4"
    v.write_bytes(bytes(range(256)) * 400)                    # 102400 bytes
    calls = []
    return U, v, calls


def test_fb_page_video_chunked_start_transfer_finish(fb, monkeypatch):
    U, v, calls = fb
    size = v.stat().st_size

    def post(url, data=None, files=None, **kw):
        calls.append((url, dict(data or {}), files))
        ph = (data or {}).get("upload_phase")
        assert "graph-video" not in url and url.endswith("/PAGE/videos")
        if ph == "start":
            assert data["file_size"] == str(size)
            return Resp(200, {"upload_session_id": "S1", "video_id": "V1", "start_offset": "0", "end_offset": "40000"})
        if ph == "transfer":
            st = int(data["start_offset"])
            chunk = files["video_file_chunk"][1]
            assert chunk == v.read_bytes()[st:st + len(chunk)]
            nxt = st + len(chunk)
            return Resp(200, {"start_offset": str(nxt), "end_offset": str(min(size, nxt + 40000))})
        if ph == "finish":
            assert data["upload_session_id"] == "S1" and data["title"] == "t"
            return Resp(200, {"success": True})
        raise AssertionError(data)
    monkeypatch.setattr(U.requests, "post", post)
    r = U.upload_facebook(v, {"social_caption": "c", "plain_title": "t"}, 400, "long")
    phases = [c[1].get("upload_phase") for c in calls]
    assert phases == ["start", "transfer", "transfer", "transfer", "finish"]
    assert r["id"] == "V1" and r["upload"] == "chunked" and r["chunks"] == 3


def test_fb_chunk_retry_on_5xx(fb, monkeypatch):
    U, v, calls = fb
    size = v.stat().st_size
    fails = {"n": 1}

    def post(url, data=None, files=None, **kw):
        ph = data.get("upload_phase")
        calls.append(ph)
        if ph == "start":
            return Resp(200, {"upload_session_id": "S", "video_id": "V", "start_offset": "0", "end_offset": str(size)})
        if ph == "transfer":
            if fails["n"]:
                fails["n"] -= 1
                return Resp(503, None)
            return Resp(200, {"start_offset": str(size), "end_offset": str(size)})
        return Resp(200, {"success": True})
    monkeypatch.setattr(U.requests, "post", post)
    r = U.upload_facebook(v, {"social_caption": "c", "plain_title": "t"}, 400, "long")
    assert calls == ["start", "transfer", "transfer", "finish"] and r["id"] == "V"


def test_fb_413_error_text_and_fallbacks(fb, monkeypatch):
    U, v, calls = fb
    monkeypatch.setattr(U, "FB_SIMPLE_MAX_BYTES", 10)        # file too big for the one-shot fallback

    def post(url, data=None, files=None, **kw):
        calls.append(data.get("upload_phase"))
        return Resp(413, None)
    monkeypatch.setattr(U.requests, "post", post)
    with pytest.raises(RuntimeError) as e:
        U.upload_facebook(v, {"social_caption": "c", "plain_title": "t"}, 400, "long")
    msg = str(e.value)
    assert "chunked: 413" in msg and "payload too large" in msg and "one-shot upload skipped" in msg


def test_fb_small_file_one_shot_fallback(fb, monkeypatch):
    U, v, calls = fb

    def post(url, data=None, files=None, **kw):
        if data.get("upload_phase"):
            return Resp(500, {"error": {"message": "chunking broken", "code": 1}})
        assert "source" in files
        return Resp(200, {"id": "ONE"})
    monkeypatch.setattr(U.requests, "post", post)
    r = U.upload_facebook(v, {"social_caption": "c", "plain_title": "t"}, 400, "long")
    assert r["id"] == "ONE" and r["upload"] == "simple" and "chunked: 500" in r["fallback_errors"][0]


def test_fb_resumable_route_with_app_id(fb, monkeypatch):
    U, v, calls = fb
    monkeypatch.setenv("FB_APP_ID", "APP")

    def post(url, data=None, files=None, params=None, headers=None, **kw):
        calls.append(url)
        if url.endswith("/PAGE/videos") and (data or {}).get("upload_phase"):
            return Resp(400, {"error": {"message": "Unsupported", "code": 100}})
        if url.endswith("/APP/uploads"):
            return Resp(200, {"id": "upload:XYZ"})
        if url.endswith("/upload:XYZ"):
            assert headers["file_offset"] == "0"
            return Resp(200, {"h": "2:handle"})
        assert data["fbuploader_video_file_chunk"] == "2:handle"
        return Resp(200, {"id": "RES"})
    monkeypatch.setattr(U.requests, "post", post)
    r = U.upload_facebook(v, {"social_caption": "c", "plain_title": "t"}, 400, "long")
    assert r["id"] == "RES" and r["upload"] == "resumable"


def test_fb_size_check(fb, monkeypatch):
    U, v, calls = fb
    monkeypatch.setattr(U, "FB_VIDEO_MAX_BYTES", 1000)
    monkeypatch.setattr(U.requests, "post", lambda *a, **k: pytest.fail("must not upload"))
    with pytest.raises(RuntimeError) as e:
        U.upload_facebook(v, {"social_caption": "c", "plain_title": "t"}, 400, "long")
    assert "Facebook's limit" in str(e.value)


def test_fb_reel_resumes_after_broken_transfer(fb, monkeypatch):
    U, v, calls = fb
    monkeypatch.setattr(U, "_probe_video", lambda p: {"duration": 40.0, "width": 1080, "height": 1920})
    size = v.stat().st_size
    seen = []

    def post(url, data=None, headers=None, **kw):
        if url.endswith("/video_reels"):
            if data["upload_phase"] == "start":
                return Resp(200, {"video_id": "R1", "upload_url": "https://rupload.facebook.com/video-upload/R1"})
            return Resp(200, {"success": True})
        body = data.read()
        seen.append((headers["offset"], len(body)))
        if len(seen) == 1:
            return Resp(502, None)
        assert int(headers["offset"]) + len(body) == size
        return Resp(200, {"success": True})
    monkeypatch.setattr(U.requests, "post", post)
    monkeypatch.setattr(U.requests, "get", lambda *a, **k: Resp(200, {"status": {"uploading_phase": {"bytes_transferred": 5000}}}))
    r = U.upload_facebook(v, {"social_caption": "c", "plain_title": "t"}, 40, "short")
    assert r["type"] == "reel" and seen == [("0", size), ("5000", size - 5000)]


# ------------------------------------------------------------------ item 7 / item 5: JS checks (node)
def _node(*args):
    import shutil
    import subprocess
    if not shutil.which("node"):
        pytest.skip("node not installed")
    return subprocess.run(["node", *args], cwd=ROOT, capture_output=True, text=True, timeout=60)


def test_trending_shuffle_js():
    r = _node("tests/js/shuffle.test.js")
    assert r.returncode == 0, r.stderr + r.stdout


def test_netlify_and_web_js_syntax():
    for f in ["web/app.js", "netlify/lib/shuffle.js", "netlify/functions/trends.js", "netlify/functions/telegram.js",
              "netlify/functions/login.js", "netlify/functions/generate.js"]:
        r = _node("--check", f)
        assert r.returncode == 0, f + r.stderr


def test_radar_buttons_have_more_topics():
    from shortsgen import radar
    kb = radar.telegram_buttons({"date": "2026-12-09", "topics": [{"id": 1, "topic": "Comet"}]})
    assert kb["inline_keyboard"][-1][0]["callback_data"] == "tm"
