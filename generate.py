#!/usr/bin/env python3
"""Generate one video and (optionally) post it.

Examples:
  python generate.py --mode short --dry-run                      # local test, no upload, no history
  python generate.py --mode short --scheduled                    # cron: next IST slot, upload private + publishAt
  python generate.py --mode long --max-sections 2 --dry-run      # quick long-form test
  python generate.py --mode short --format quiz --seconds 45 --dry-run
  python generate.py --mode short --manual --post verify --niche "Space" --theme ai-cartoon
"""
import argparse
import json
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from shortsgen import pipeline, runner  # noqa: E402
from shortsgen.formats import FORMATS  # noqa: E402


def fatal_upload_errors(ups: dict) -> list[str]:
    """fix-11: upload errors that should fail the run (no automatic retry queued for that platform)."""
    return [k for k in (ups or {}) if k.endswith("_error") and not (ups or {}).get(k[: -len("_error")] + "_pending")]


def main() -> int:
    ap = argparse.ArgumentParser(description="Free automated faceless video generator")
    ap.add_argument("--mode", choices=["short", "long"], default="short")
    ap.add_argument("--scheduled", action="store_true", help="cron run: pick the due slot, calendar, niche rotation")
    ap.add_argument("--manual", action="store_true", help="dashboard run (allows the 'ai-cartoon' style)")
    ap.add_argument("--post", choices=["direct", "verify", "none"], default="direct")
    ap.add_argument("--niche", help="one-off niche for this run (does not change config/niche.json)")
    ap.add_argument("--topic", help="force a specific topic")
    ap.add_argument("--trend", action="store_true", help="prefer a viral/trending news topic")
    ap.add_argument("--format", choices=list(FORMATS), help="video format (default: rotation from settings)")
    ap.add_argument("--seconds", type=float, help="target length in seconds")
    ap.add_argument("--publish-at", help="ISO time to publish (YouTube publishAt / Facebook scheduled)")
    ap.add_argument("--series", help="series name (auto-links parts)")
    ap.add_argument("--part", type=int, help="part number in the series")
    ap.add_argument("--no-upload", action="store_true", help="render only, do not upload")
    ap.add_argument("--no-history", action="store_true", help="do not record the topic in history")
    ap.add_argument("--dry-run", action="store_true", help="= --no-upload --no-history")
    ap.add_argument("--mock", action="store_true", help="exercise the upload code against mocks (no network posting)")
    ap.add_argument("--out", help="also copy the final MP4 to this path")
    ap.add_argument("--max-sections", type=int, help="long-form test: limit number of sections")
    ap.add_argument("--no-clips", action="store_true", help="long-form: do not cut teaser Shorts")
    ap.add_argument("--sfx", action=argparse.BooleanOptionalAction, default=None, help="sound effects (default on)")
    ap.add_argument("--music", help="path to a CC0 music file instead of the original synth")
    ap.add_argument("--clean", action="store_true", help="delete large temp files after rendering")
    ap.add_argument("--visual-mode", choices=["animated", "images"])
    ap.add_argument("--links", default="", help="manual: one or more source links (articles/posts/videos), separated by "
                                                "spaces, commas or new lines - the script is written from them")
    ap.add_argument("--theme", help="flat-cartoon | neon-space | vintage-history | auto | ai-cartoon (manual only)")
    # fix-8: own script + Malayalam mode
    ap.add_argument("--script-file", help="narrate this script as given (text file; e.g. data/scripts/<id>.txt)")
    ap.add_argument("--language", choices=["en", "ml"], help="video language (ml = Malayalam)")
    ap.add_argument("--captions", choices=["ml", "en"], help="Malayalam videos: ml = Malayalam captions, en = English")
    ap.add_argument("--voice", help="Malayalam voice: male (ml-IN-MidhunNeural) | female (ml-IN-SobhanaNeural)")
    ap.add_argument("--options", default="", help="JSON from the dashboard: {language, captions, voice, script, character_sheet, style_sheet, story, idea, anim}")
    args = ap.parse_args()
    opts = {}
    raw_opts = args.options or os.getenv("IN_OPTIONS", "")
    if raw_opts.strip():
        try:
            opts = json.loads(raw_opts)
        except ValueError:
            print(f"ignoring malformed --options: {raw_opts[:120]!r}", file=sys.stderr)
    from shortsgen.userscript import load as load_script
    user_script = load_script(args.script_file or opts.get("script") or None)
    language = args.language or opts.get("language") or None
    captions = args.captions or opts.get("captions") or None
    voice = args.voice or opts.get("voice") or None
    if isinstance(opts.get("anim"), dict):           # fix-12: per-run animation toggles from the dashboard
        os.environ["ANIM_OPTIONS"] = json.dumps(opts["anim"])[:2000]
    sheet_override = {k: str(opts[o]) for k, o in (("character", "character_sheet"), ("style", "style_sheet")) if opts.get(o)} or None

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    if args.mock:
        os.environ["UPLOAD_MOCK"] = "1"
        os.environ.setdefault("STORE_LOCAL", "1")
        os.environ.setdefault("NOTIFY_DRY_RUN", "1")
    upload = not (args.no_upload or args.dry_run)
    record = not (args.no_history or args.dry_run)
    if opts.get("story"):                             # fix-10: Story video (separate feature: story.py)
        from shortsgen import story
        summary = story.run(user_script, idea=opts.get("idea") or args.topic, language=language or "en",
                            mode=args.mode, voice=voice, post=args.post if upload else "none", upload=upload,
                            record_history=record, seconds=args.seconds)
    elif args.scheduled:
        summary = runner.scheduled(args.mode, upload=upload, dry=not record)
    elif args.manual:
        from shortsgen.sources import parse_links
        summary = runner.manual(args.mode, args.niche, args.topic, args.theme, args.format, args.seconds,
                                args.post if upload else "none", trend=args.trend,
                                links=parse_links(args.links or os.getenv("IN_LINKS", "")),
                                user_script=user_script, language=language, captions=captions, voice=voice,
                                sheet_override=sheet_override)
    else:
        summary = pipeline.run(mode=args.mode, niche_override=args.niche, topic=args.topic, upload=upload,
                               record_history=record, out=args.out, max_sections=args.max_sections, sfx=args.sfx,
                               music=args.music, keep_temp=not args.clean, visual_mode=args.visual_mode, theme=args.theme,
                               fmt=args.format, seconds=args.seconds, post=args.post if upload else "none",
                               publish_at=args.publish_at, series=args.series, part=args.part,
                               make_clips=False if args.no_clips else None, user_script=user_script,
                               language=language, captions=captions, voice=voice, sheet_override=sheet_override)
    print(json.dumps({k: v for k, v in summary.items() if k != "metadata"}, indent=2, default=str))
    ups = summary.get("uploads") or {}
    errors = [k for k in ups if k.endswith("_error")]
    # fix-11: an upload that failed but is queued for an automatic retry (e.g. Facebook "facebook_pending" after a
    # ProcessingFailedError) is not a failed run - the video is posted on YouTube and the retry happens in the
    # maintenance pass. Only errors without a pending retry fail the step (and alert).
    fatal = fatal_upload_errors(ups)
    for k in errors:
        if k not in fatal:
            print(f"note: {k} - queued for an automatic retry, not failing the run", file=sys.stderr)
    return 1 if fatal else 0


if __name__ == "__main__":
    sys.exit(main())
