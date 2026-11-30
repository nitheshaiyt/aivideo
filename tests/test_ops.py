"""Offline tests: scheduler, quota budgeter, niches, uploader request bodies (mock), store + approval flow,
visibility verification, A/B titles, data merge. Run: python -m pytest -q tests"""
import importlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))


@pytest.fixture()
def sandbox(tmp_path, monkeypatch):
    """Point every data/config/output path at a temp dir and switch all network posting to mocks."""
    monkeypatch.setenv("UPLOAD_MOCK", "1")
    monkeypatch.setenv("STORE_LOCAL", "1")
    monkeypatch.setenv("NOTIFY_DRY_RUN", "1")
    for k in ("YOUTUBE_CLIENT_ID", "FB_PAGE_ID", "IG_USER_ID", "GITHUB_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    import shortsgen.config as C
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "settings.json").write_text((C.CONFIG_DIR / "settings.json").read_text())
    (tmp_path / "config" / "niche.json").write_text((C.CONFIG_DIR / "niche.json").read_text())
    monkeypatch.setattr(C, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(C, "SETTINGS_FILE", tmp_path / "config" / "settings.json")
    monkeypatch.setattr(C, "NICHE_FILE", tmp_path / "config" / "niche.json")
    monkeypatch.setattr(C, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(C, "HISTORY_DIR", tmp_path / "data" / "history")
    monkeypatch.setattr(C, "OUTPUT_DIR", tmp_path / "output")
    mods = {}
    for m in ("notify", "history", "quota", "schedule", "niches", "store", "uploaders", "ops"):
        mods[m] = importlib.reload(importlib.import_module(f"shortsgen.{m}"))
    mods["notify"].SENT.clear()
    mods["notify"].DRY = True
    return mods


def test_slots_ist_windows(sandbox):
    S = sandbox["schedule"]
    IST = timezone(timedelta(hours=5, minutes=30))
    s = S.next_slot("short", {}, datetime(2026, 12, 2, 7, 0, tzinfo=IST))
    assert s["slot"] == 1
    at = datetime.fromisoformat(s["publish_at"])
    assert datetime(2026, 12, 2, 9, 0, tzinfo=IST) <= at <= datetime(2026, 12, 2, 11, 50, tzinfo=IST)
    S.mark_slot(s, {"title": "x"})
    s2 = S.next_slot("short", {}, datetime(2026, 12, 2, 10, 0, tzinfo=IST))
    assert s2["slot"] == 2            # slot 1 done -> the 10:00 cron prepares slot 2
    # long only Sun/Wed/Fri at 20:00
    assert S.next_slot("long", {}, datetime(2026, 12, 2, 17, 0, tzinfo=IST))["publish_at"].startswith("2026-12-02T20:00")
    assert S.next_slot("long", {}, datetime(2026, 12, 1, 17, 0, tzinfo=IST)) is None   # Tuesday


def test_quota_ledger_and_budget(sandbox):
    Q = sandbox["quota"]
    s = {"quota": {"daily_limit": 10000, "reserve_units": 300}}
    assert Q.can(s, "videos.insert")
    for _ in range(5):                                          # uploads: own bucket (100/day), not the 10k pool
        Q.spend("videos.insert")
    assert Q.used() == 0 and Q.uploads_today() == 5
    for _ in range(160):
        Q.spend("thumbnails.set")                               # 8000 units of the shared pool
    assert Q.used() == 8000
    assert Q.can(s, "thumbnails.set", priority="critical") and Q.can(s, "videos.insert")
    assert not Q.can(s, "thumbnails.set", priority="low")       # low priority keeps a bigger reserve
    for _ in range(95):
        Q.spend("videos.insert")
    assert not Q.can(s, "videos.insert", priority="critical")   # 100 uploads a day max
    plan = Q.plan_day({"quota": {}, "schedule": {}}, 2, 5)    # Wednesday = long day
    assert plan["long"] == 1 and plan["clips"] <= 1 and plan["units_planned"] <= 10000


def test_niche_providers(sandbox):
    N = sandbox["niches"]
    N.add("short", "Dinosaurs", duration="3d", count=2)
    N.add("short", "Old expired", duration="1d", start="2020-01-01T00:00:00+05:30")
    act = [n["niche"] for n in N.active("short")]
    assert act == ["Dinosaurs"]
    assert N.parse_duration("14w") == timedelta(weeks=14) and N.parse_duration("7 days") == timedelta(days=7)
    picks = {N.choose("short", rng=__import__("random").Random(i))["niche"] for i in range(30)}
    assert picks == {"Dinosaurs", "Interesting Facts Mix"}     # unlimited global + default pool, random


@pytest.mark.parametrize("count,expect", [(10, 10), (28, 28), (0, None)])
def test_niche_count_spread(sandbox, count, expect):
    """7 days x 4 Shorts = 28 slots: count 10 -> exactly 10 global, 18 default; count 28 -> all 28."""
    import random
    N, H, S = sandbox["niches"], sandbox["history"], sandbox["schedule"]
    IST = timezone(timedelta(hours=5, minutes=30))
    start = datetime(2026, 12, 7, 0, 0, tzinfo=IST)
    N.add("short", "Volcanoes", duration="7 days", count=count, start=start.isoformat())
    rng = random.Random(count + 1)
    got = []
    for d in range(7):
        for w in S.windows({}):
            at = datetime.combine((start + timedelta(days=d)).date(), w[0], IST) - timedelta(hours=2)
            n = N.choose("short", now=at, rng=rng)["niche"]
            got.append(n)
            H.add_index({"niche": n, "mode": "short", "title": f"t{len(got)}", "date": at.isoformat()})
    assert len(got) == 28
    g = got.count("Volcanoes")
    if expect is None:
        assert 5 < g < 23                       # unlimited: random share with the default pool
    else:
        assert g == expect


def test_youtube_body_scheduled_flags(sandbox):
    U = sandbox["uploaders"]
    future = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
    b = U.youtube_body({"title": "T", "description": "D", "tags": ["a"]}, {"youtube": {}}, future)
    st = b["status"]
    assert st["privacyStatus"] == "private" and st["publishAt"].endswith("Z")
    assert st["selfDeclaredMadeForKids"] is False and st["containsSyntheticMedia"] is True
    b2 = U.youtube_body({"title": "T", "description": "D", "tags": []}, {"youtube": {}}, None)
    assert b2["status"]["privacyStatus"] == "public" and "publishAt" not in b2["status"]


def test_mock_upload_all_and_quota(sandbox, tmp_path):
    U, Q = sandbox["uploaders"], sandbox["quota"]
    v = tmp_path / "v.mp4"
    v.write_bytes(b"0" * 2000)
    th = tmp_path / "t.png"
    from PIL import Image
    Image.new("RGB", (64, 36)).save(th)
    meta = {"title": "Hello #Shorts", "plain_title": "Hello", "description": "d", "tags": [], "social_caption": "c"}
    at = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    r = U.upload_all(v, meta, 50, "short", {"youtube": {}}, publish_at=at, thumbnail=th, comment="Q?")
    assert r["youtube"]["id"].startswith("MOCK") and r["youtube"]["thumbnail"] == "set"
    assert r["youtube"]["comment_pending"] is True and "comment_id" not in r["youtube"]   # private+scheduled: wait
    assert [c["video_id"] for c in U.pending_comments()] == [r["youtube"]["id"]]
    assert r["facebook"]["scheduled"] is True
    assert Q.used() == 50 and Q.uploads_today() == 1                 # thumbnail; upload in its own bucket


def test_pending_comment_posted_when_public(sandbox, monkeypatch):
    U, O, Q = sandbox["uploaders"], sandbox["ops"], sandbox["quota"]
    U.queue_comment("VIDC", "Which fact surprised you?", None)
    state = {"p": "private"}
    monkeypatch.setattr(O, "video_status", lambda ids: {"VIDC": {"privacyStatus": state["p"]}})
    assert O.post_pending_comments({"quota": {}}) == [] and U.pending_comments()      # still private: keep waiting
    state["p"] = "public"
    out = O.post_pending_comments({"quota": {}})
    assert out[0]["comment_id"] and U.pending_comments() == [] and Q.used() == 50


def test_notify_once(sandbox):
    N = sandbox["notify"]
    assert N.once("k1", "hello") is True
    assert N.once("k1", "hello") is False
    assert len([m for m in N.SENT if m.get("text") == "hello"]) == 1


def test_verify_flow_store_approve(sandbox, tmp_path):
    St, O, H = sandbox["store"], sandbox["ops"], sandbox["history"]
    v = tmp_path / "x.mp4"
    v.write_bytes(b"0" * 3000)
    meta = {"title": "Pending #Shorts", "plain_title": "Pending", "description": "d", "tags": [], "social_caption": "c",
            "first_comment": "?"}
    St.put("approval", "id1", {"mode": "short", "meta": meta, "duration": 40, "title": "Pending", "niche": "N",
                               "history": {"topic": "pending topic"}}, [v])
    assert [x["id"] for x in O.approvals()] == ["id1"]
    res = O.approve("id1")
    assert res["result"]["youtube"]["id"].startswith("MOCK")
    assert O.approvals() == []
    assert any(x.get("youtube_id") for x in H.load_index())
    assert any("Posted approval" in m.get("text", "") for m in sandbox["notify"].SENT)


def test_verify_public_fixes_private(sandbox, monkeypatch):
    O, H = sandbox["ops"], sandbox["history"]
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    H.add_index({"youtube_id": "VID1", "title": "t", "mode": "short", "publish_at": past, "date": past})
    calls = {"n": 0}

    def fake_status(ids):
        calls["n"] += 1
        return {"VID1": {"privacyStatus": "private" if calls["n"] == 1 else "public", "uploadStatus": "processed"}}
    monkeypatch.setattr(O, "video_status", fake_status)
    out = O.verify_public({"quota": {}})
    assert out and "PUBLIC" in out[0]["result"]
    assert H.load_index()[0]["verified"] is True


def test_ab_title_cycle(sandbox, monkeypatch):
    O, H = sandbox["ops"], sandbox["history"]
    live = (datetime.now(timezone.utc) - timedelta(hours=7)).isoformat()
    H.add_index({"youtube_id": "V2", "title": "Title A", "mode": "long", "publish_at": live, "date": live,
                 "ab_titles": ["Title B"]})
    idx = H.load_index()
    idx[0]["verified"] = True
    H.save_index(idx)
    views = {"v": 600}
    monkeypatch.setattr(O, "video_status", lambda ids: {"V2": {"title": "Title A", "viewCount": views["v"]}})
    r1 = O.ab_titles({"ab_test": {"hours": 6}, "quota": {}})
    assert r1[0]["swap"] == "A->B"
    st = json.loads((O.AN / "ab.json").read_text())
    st["V2"]["swapped_at"] = (datetime.now(timezone.utc) - timedelta(hours=7)).isoformat()
    (O.AN / "ab.json").write_text(json.dumps(st))
    views["v"] = 600 + 300                      # B: 50 views/h vs A: 100 views/h -> keep A
    r2 = O.ab_titles({"ab_test": {"hours": 6}, "quota": {}})
    assert r2[0]["winner"] == "A"


def test_commit_merge_union():
    import commit_data as cd
    theirs = {"videos": [{"date": "1", "title": "a", "mode": "short", "verified": True}]}
    ours = {"videos": [{"date": "1", "title": "a", "mode": "short"}, {"date": "2", "title": "b", "mode": "long"}]}
    m = cd.merge_videos(theirs, ours)
    assert len(m["videos"]) == 2 and m["videos"][0]["verified"] is True


def test_ai_cartoon_gate(monkeypatch):
    from shortsgen.anim import assets
    monkeypatch.setenv("POLLINATIONS_TOKEN", "x")
    monkeypatch.setenv("ASSET_AI_RUN", "0")
    assert assets.ai_enabled() is False          # token alone never enables AI drawings
    monkeypatch.setenv("ASSET_AI_RUN", "1")
    assert assets.ai_enabled() is True
    from shortsgen.pipeline import _theme_choice
    assert _theme_choice("ai-cartoon", {}, {}) == (None, True)
    assert _theme_choice("", {}, {"theme": "auto"}) == (None, False)


def test_captions_delay_blackout(tmp_path):
    from shortsgen.captions import build_ass
    sc = [{"text": "hello there friend how are you today", "keywords": [], "start": 0, "end": 6,
           "words": [{"word": w, "start": i * 0.8, "end": i * 0.8 + 0.5} for i, w in enumerate("hello there friend how are you today".split())]}]
    p = build_ass(sc, tmp_path / "c.ass", 1080, 1920, "short", {}, delay=0.85, blackout=[(3.0, 6.0)])
    ev = [ln for ln in p.read_text().splitlines() if ln.startswith("Dialogue")]
    starts = [ln.split(",")[1] for ln in ev]
    assert all(s >= "0:00:00.85" for s in starts) and all(s < "0:00:03.00" for s in starts)


def test_clip_times_never_collide(sandbox):
    O = sandbox["ops"]
    s = {"schedule": {"clip_times": ["08:00", "21:30"]}}
    a = O._next_clip_time(s, set())
    b = O._next_clip_time(s, {a})
    assert a and b and a != b


def test_plan_week_bounded(sandbox):
    Q = sandbox["quota"]
    s = {"quota": {}, "schedule": {}, "clips": {"per_long": 3, "max_per_day": 1}, "youtube": {}}
    backlog = 0
    for _ in range(8):                       # 8 weeks: backlog must not grow without bound
        w = Q.plan_week(s, backlog)
        backlog = w["Sun"]["clip_backlog_after"]
        assert all(p["units_planned"] <= 10000 - 300 for p in w.values())
    assert backlog <= 8


def test_headsup_day2_day4_day3_day7(sandbox, tmp_path):
    St, O, H = sandbox["store"], sandbox["ops"], sandbox["history"]
    IST = timezone(timedelta(hours=5, minutes=30))
    vid = tmp_path / "h.mp4"
    vid.write_bytes(b"0" * 2000)
    H.add_index({"title": "Long one", "youtube_id": "LONG1", "item_id": "L1", "publish_at": "2026-12-06T20:00:00+05:30",
                 "mode": "long", "niche": "Interesting Facts Mix"})
    for n, (u, p) in enumerate(((1, 3), (2, 6)), 1):
        St.put("headsup", f"L1-h{n}", {"mode": "clip", "title": f"Teaser {n}", "n": n, "parent_item": "L1",
                                         "parent_title": "Long one", "parent_youtube_id": None, "base_date": None,
                                         "upload_after_days": u, "publish_after_days": p, "duration": 55,
                                         "niche": "Interesting Facts Mix",
                                         "meta": {"title": f"Teaser {n}", "description": "FULL VIDEO: on the channel (link added when it is live)",
                                                  "tags": [], "plain_title": f"Teaser {n}"}}, [vid])
    s = {"quota": {}, "headsup": {"publish_time": "21:30"}}
    assert O.post_headsups(s, now=datetime(2026, 12, 6, 22, 0, tzinfo=IST)) == []          # Day 1: nothing yet
    r = O.post_headsups(s, now=datetime(2026, 12, 7, 10, 0, tzinfo=IST))                   # Day 2: #1 -> Day 4
    assert len(r) == 1 and r[0]["result"]["youtube"]["publish_at"].startswith("2026-12-09T21:30")
    r = O.post_headsups(s, now=datetime(2026, 12, 8, 10, 0, tzinfo=IST))                   # Day 3: #2 -> Day 7
    assert len(r) == 1 and r[0]["result"]["youtube"]["publish_at"].startswith("2026-12-12T21:30")
    assert St.list_items("headsup") == []


def test_control_presets_expire_and_automation(sandbox, tmp_path):
    import shortsgen.config as C
    import shortsgen.control as K
    S = sandbox["schedule"]
    IST = timezone(timedelta(hours=5, minutes=30))
    (C.DATA_DIR / "control").mkdir(parents=True, exist_ok=True)
    K.path().write_text(json.dumps({"automation": {"enabled": False},
                                    "schedule": {"active": {"name": "Busy", "shorts_per_day": 5, "long_per_week": 4,
                                                            "from": "2026-12-01", "until": "2026-12-08"}}}))
    assert not K.automation_enabled()
    inside, after = datetime(2026, 12, 3, 7, 0, tzinfo=IST), datetime(2026, 12, 8, 7, 0, tzinfo=IST)
    assert K.counts(inside)["shorts_per_day"] == 5 and K.counts(after)["source"] == "default"
    assert len(S.cfg({}, inside)["short_windows"]) == 5 and S.cfg({}, inside)["long_days"] == [6, 1, 3, 5]
    assert len(S.cfg({}, after)["short_windows"]) == 4
    # 5-a-day: once slots 1-4 are done, the 17:00 IST cron finds slot 5 (19:00-21:30)
    for i in range(1, 5):
        S.mark_slot({"date": "2026-12-03", "slot": i}, {"ok": True})
    slot = S.next_slot("short", {}, datetime(2026, 12, 3, 17, 0, tzinfo=IST))
    assert slot and slot["slot"] == 5
    K.path().write_text("{broken")
    assert K.automation_enabled() and K.counts()["source"] == "default"      # broken file -> safe defaults


def test_rescene_fixes_scene_count():
    from shortsgen.writer import _rescene
    mid = ("The show is set in East Texas, where a newcomer joins a circle of wealthy wives. "
           "Their friendship hides guns, secrets and a murder that shakes the whole town.")
    sc = [{"text": "This show hides a darker secret than you think."}] + \
         [{"text": mid, "image_prompt": "p", "keywords": ["Texas"], "mood": "dramatic"} for _ in range(5)] + \
         [{"text": "Which twist got you? Tell me in the comments!"}]
    out = _rescene(sc, 12, 18)
    assert 12 <= len(out) <= 18 and out[0] == sc[0] and out[-1] == sc[-1]
    assert " ".join(x["text"] for x in out).split() == " ".join(x["text"] for x in sc).split()   # no words lost
    many = [{"text": f"Scene number {i} has a few words here."} for i in range(22)]
    assert len(_rescene(many, 12, 18)) == 18


def test_timeline_needs_real_dates():
    from shortsgen.anim import planner as P
    assert not P._is_when("Defense Test") and P._is_when("1912") and P._is_when("66 Mya") and P._is_when("Today")


def test_headsup_description_says_link_once():
    from shortsgen import pipeline, config
    m = pipeline._headsup_meta({"title": "T", "hook": "H"}, {"title": "Long", "scenes": [], "description": "D.",
                               "hashtags": [], "tags": []}, "ABC", {"niche": "x"}, config.load_settings(), 1)
    assert m["description"].startswith("\U0001F449 FULL VIDEO: https://youtu.be/ABC")
    assert m["description"].count("Check out the link in the description") == 1


def test_rescene_keeps_format_beats_whole():
    from shortsgen.writer import _rescene
    sc = ([{"text": "Hook."}] + [{"text": "Rank fact is long here. And a second sentence too.", "rank": i} for i in range(5)]
          + [{"text": "Plain scene with a sentence here. And another sentence follows here."}] * 3 + [{"text": "Comment!"}])
    out = _rescene(sc, 12, 18)
    assert len(out) == 12 and sum("rank" in s for s in out) == 5


def test_index_keeps_maintenance_flags(tmp_path, monkeypatch):
    from shortsgen import history as Hm
    monkeypatch.setattr(Hm, "INDEX", tmp_path / "index.json")
    Hm.add_index({"title": "T", "youtube_id": "X", "item_id": "i1", "log_pending": True, "playlist_pending": True,
                  "headsup": 1})
    v = Hm.load_index()[-1]
    assert v["item_id"] == "i1" and v["log_pending"] and v["playlist_pending"] and v["headsup"] == 1


def test_title_shrinks_instead_of_cutting():
    from shortsgen.anim import gfx
    from shortsgen.anim.theme import Theme
    th = Theme("flat-cartoon")
    _f, lines, size = gfx.fit_lines(lambda z: th.font("title", z), "VOLCANOES CREATE GIANT LIGHTNING STORMS", 1036, 3, 150, 56, 0.92)
    assert len(lines) <= 3 and "\u2026" not in "".join(lines) and size < 150
