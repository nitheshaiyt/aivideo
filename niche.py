#!/usr/bin/env python3
"""Show or change the persistent niche (config/niche.json).

  python niche.py show
  python niche.py set "Space facts" --description "Mind-blowing astronomy" --categories "black holes, planets, NASA missions"
  python niche.py set "History" --theme vintage-history --visual-mode animated
  python niche.py themes           # list animation themes
  python niche.py history          # list videos already made for the current niche
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from shortsgen.config import load_niche, save_niche  # noqa: E402
from shortsgen.history import history_path, load_history  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show")
    sub.add_parser("history")
    s = sub.add_parser("set")
    s.add_argument("niche")
    s.add_argument("--description", default="")
    s.add_argument("--categories", default="", help="comma-separated sub-topics to rotate through")
    s.add_argument("--language", default="English")
    s.add_argument("--theme", default=None, help="animation theme for this niche (themes/<name>.json); '' = settings default")
    s.add_argument("--visual-mode", default=None, choices=["animated", "images", ""], help="'' = settings default")
    sub.add_parser("themes", help="list available animation themes")
    a = ap.parse_args()
    if a.cmd == "show":
        print(json.dumps(load_niche(), indent=2))
    elif a.cmd == "themes":
        from shortsgen.anim.theme import list_themes, load_theme_data
        for t in list_themes():
            print(f"- {t}: {load_theme_data(t).get('description', '')}")
    elif a.cmd == "history":
        n = load_niche()
        h = load_history(n["niche"])
        print(f"{history_path(n['niche'])}: {len(h['videos'])} videos")
        for v in h["videos"][-30:]:
            print(f"- {v.get('date', '')[:10]} [{v.get('mode')}] {v.get('title')}")
    else:
        cats = [c for c in a.categories.split(",") if c.strip()]
        print(json.dumps(save_niche(a.niche, a.description, cats, a.language, a.theme, a.visual_mode), indent=2))


if __name__ == "__main__":
    main()
