#!/usr/bin/env python3
"""Commit the bot's data files and push, safely alongside other workflows doing the same.

On a rejected push: fetch, reset to the remote, and re-apply OUR changes file by file -
  * history files + data/history/_index.json : union of videos (key = date+title+mode), field-merged
  * config/calendar.json                    : union of entries by id, 'done' wins
  * everything else (per-run quota ledgers, per-slot files, stats, assets) : ours
then retry (5 attempts). Usage: python scripts/commit_data.py "message" path [path ...]"""
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def sh(*a, check=True):
    return subprocess.run(a, check=check, capture_output=True, text=True)


def changed(paths):
    out = sh("git", "status", "--porcelain", "--", *paths).stdout.splitlines()
    files = []
    for ln in out:
        p = ln[3:].strip().strip('"')
        if " -> " in p:
            p = p.split(" -> ")[1]
        pp = Path(p)
        if pp.is_dir():
            files += [str(x) for x in pp.rglob("*") if x.is_file()]
        else:
            files.append(p)
    return files


def _key(v):
    return (v.get("date"), v.get("title"), v.get("mode"))


def merge_videos(theirs: dict, ours: dict) -> dict:
    out = dict(theirs)
    by = {_key(v): dict(v) for v in theirs.get("videos", [])}
    order = [_key(v) for v in theirs.get("videos", [])]
    for v in ours.get("videos", []):
        k = _key(v)
        if k in by:
            by[k] = {**by[k], **v}
        else:
            by[k] = v
            order.append(k)
    out["videos"] = sorted((by[k] for k in order), key=lambda v: str(v.get("date", "")))
    for k, v in ours.items():
        if k != "videos":
            out[k] = v
    return out


def merge_calendar(theirs: dict, ours: dict) -> dict:
    by = {e.get("id"): e for e in theirs.get("entries", [])}
    for e in ours.get("entries", []):
        cur = by.get(e.get("id"))
        by[e.get("id")] = {**(cur or {}), **e, "done": bool((cur or {}).get("done") or e.get("done"))}
    return {**theirs, "entries": list(by.values())}


def main():
    msg, paths = sys.argv[1], sys.argv[2:]
    files = [f for f in changed(paths) if Path(f).exists()]
    if not files:
        print("nothing to commit")
        return 0
    for attempt in range(5):
        sh("git", "add", "-A", "--", *paths)
        if sh("git", "diff", "--cached", "--quiet", check=False).returncode == 0:
            print("nothing to commit")
            return 0
        # bot data never changes the dashboard: skip the Netlify build (each production deploy costs credits)
        sh("git", "commit", "-m", msg if "[skip netlify]" in msg else msg + " [skip netlify]")
        if sh("git", "push", check=False).returncode == 0:
            print(f"pushed ({len(files)} files)")
            return 0
        print(f"push rejected (attempt {attempt + 1}) - merging with remote")
        tmp = Path(tempfile.mkdtemp())
        for f in files:
            (tmp / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(f, tmp / f)
        sh("git", "fetch", "origin")
        branch = sh("git", "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        sh("git", "reset", "--hard", f"origin/{branch}")
        for f in files:
            ours_p, dst = tmp / f, Path(f)
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists() and f.endswith(".json") and (f.startswith("data/history/") or f == "config/calendar.json"):
                try:
                    th, ou = json.loads(dst.read_text()), json.loads(ours_p.read_text())
                    merged = merge_calendar(th, ou) if f == "config/calendar.json" else merge_videos(th, ou)
                    dst.write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n")
                    continue
                except Exception as e:     # noqa: BLE001
                    print("merge failed, keeping ours:", f, e)
            shutil.copy(ours_p, dst)
        time.sleep(2 + attempt * 3)
    print("could not push after 5 attempts", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
