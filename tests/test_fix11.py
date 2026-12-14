"""Fix-11: long videos crashed in build_ass (width overwritten by the watch-next window tuple), Shorts runs went red
when only a retry-queued Facebook upload failed, the health check's TTS test had no output/ dir, and the artifact
storage quota was full."""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

SC = [{"text": "hello there friend how are you today", "keywords": [], "start": 0, "end": 6,
       "words": [{"word": w, "start": i * 0.8, "end": i * 0.8 + 0.5}
                 for i, w in enumerate("hello there friend how are you today".split())]}]


def test_pipeline_run_never_reassigns_frame_size():
    """`w, h, fps = cfg[...]` must not be shadowed later in run() (the fix-7 watch-next block did `w = window()`)."""
    tree = ast.parse((ROOT / "src/shortsgen/pipeline.py").read_text())
    run = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run")
    stores = []
    for n in ast.walk(run):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n.id in ("w", "h"):
            stores.append(n.lineno)
    assert len(stores) == 2, f"w/h assigned more than once in pipeline.run at lines {stores}"


def test_watchnext_window_is_a_tuple_for_long_videos():
    from shortsgen import watchnext
    win = watchnext.window(600)
    assert isinstance(win, tuple) and len(win) == 2       # this tuple used to land in `w`


def test_build_ass_survives_bad_width(tmp_path):
    from shortsgen.captions import build_ass, _frame_size
    assert _frame_size(1920, 1080, "long") == (1920, 1080)
    assert _frame_size((580.0, 20), 1080, "long") == (1920, 1080)
    assert _frame_size(None, None, "short") == (1080, 1920)
    assert _frame_size("1920", "1080", "long") == (1920, 1080)
    p = build_ass(SC, tmp_path / "c.ass", (580.0, 20), 1080, "long", {"captions": {}})
    txt = p.read_text()
    assert "PlayResX: 1920" in txt and "Dialogue" in txt
    good = build_ass(SC, tmp_path / "d.ass", 1920, 1080, "long", {"captions": {}}).read_text()
    assert good == txt


def test_generate_exit_ignores_retry_queued_uploads():
    from generate import fatal_upload_errors
    ups = {"youtube": {"id": "Wgiz13u6qK0"}, "facebook_error": "reel: 400 ProcessingFailedError",
           "facebook_pending": True, "instagram_pending": True}
    assert fatal_upload_errors(ups) == []
    assert fatal_upload_errors({"youtube_error": "quota", "facebook": {"id": 1}}) == ["youtube_error"]
    assert fatal_upload_errors({"facebook_error": "x"}) == ["facebook_error"]
    assert fatal_upload_errors({}) == [] and fatal_upload_errors(None) == []


def test_tts_creates_missing_output_dir(tmp_path, monkeypatch):
    from shortsgen import tts
    out = tmp_path / "output" / "health_tts.mp3"
    monkeypatch.setattr(tts, "_LOCK", {"voice": None, "offline": False}, raising=False)
    calls = {}

    def fake_offline(text, out_mp3, voice, rate="+0%"):
        calls["dir"] = Path(out_mp3).parent.is_dir()
        return {"path": out_mp3, "duration": 1.0, "words": [], "voice": voice}
    monkeypatch.setattr(tts, "offline_synthesize", fake_offline)
    monkeypatch.setenv("TTS_ENGINE", "offline")
    tts.synthesize("hello", out, "en-US-AriaNeural", natural=False)
    assert calls["dir"] is True


def test_health_tts_and_pollinations_permission_source():
    src = (ROOT / "src/shortsgen/ops.py").read_text()
    assert "OUTPUT_DIR.mkdir(parents=True, exist_ok=True)" in src
    assert "account:usage" in src and "info only" in src


def test_workflows_artifacts_small_and_pruned():
    wf = ROOT / ".github/workflows"
    for name in ("shorts.yml", "longform.yml", "manual.yml"):
        s = (wf / name).read_text()
        assert "upload-artifact" in s and "*.mp4" not in s and "retention-days: 1" in s
        blk = s[s.index("upload-artifact") - 300: s.index("upload-artifact")]
        assert "continue-on-error: true" in blk or "continue-on-error: true" in s[s.index("upload-artifact"):][:400]
    h = (wf / "health.yml").read_text()
    assert "actions: write" in h and "prune_artifacts.py" in h


def test_prune_artifacts_without_token_is_a_noop(monkeypatch, capsys):
    import prune_artifacts
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    assert prune_artifacts.main() == 0
    assert "skipped" in capsys.readouterr().out


def test_prune_artifacts_deletes_old_only(monkeypatch):
    import prune_artifacts
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    iso = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")
    arts = [{"id": 1, "name": "old", "created_at": iso(now - timedelta(days=3)), "size_in_bytes": 5_000_000},
            {"id": 2, "name": "new", "created_at": iso(now - timedelta(hours=2)), "size_in_bytes": 1},
            {"id": 3, "name": "exp", "created_at": iso(now - timedelta(hours=1)), "expired": True}]
    deleted = []

    def fake_api(url, method="GET"):
        if method == "DELETE":
            deleted.append(int(url.rsplit("/", 1)[1]))
            return {}
        return {"artifacts": arts}
    monkeypatch.setattr(prune_artifacts, "api", fake_api)
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    assert prune_artifacts.main() == 0
    assert sorted(deleted) == [1, 3]
