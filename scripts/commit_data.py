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


def existing(paths):
    """Only pathspecs git can match: paths that exist now or are tracked (a deleted tracked file must still be
    staged). A missing pathspec makes `git add` exit 128 and would fail the job after a successful upload."""
    keep = []
    for p in paths:
        if Path(p).exists() or sh("git", "ls-files", "--", p, check=False).stdout.strip():
            keep.append(p)
        else:
            print("skip (not present):", p)
    return keep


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
    if len([a for a in sys.argv[1:] if a != "--strict"]) < 1:
        print("usage: commit_data.py message path [path ...]", file=sys.stderr)
        return 0
    argv = [a for a in sys.argv[1:] if a != "--strict"]
    msg, paths = argv[0], existing(argv[1:])
    if not paths:
        print("nothing to commit (no data paths present)")
        return 0
    allc = changed(paths)
    files = [f for f in allc if Path(f).exists()]
    deleted = [f for f in allc if not Path(f).exists()]     # e.g. a posted pending comment: keep it deleted
    if not files and not deleted:
        print("nothing to commit")
        return 0
    for attempt in range(5):
        r = sh("git", "add", "-A", "--", *existing(paths), check=False)
        if r.returncode != 0:
            print("git add failed:", r.stderr.strip()[:300])
            for p in existing(paths):                   # stage what we can, one path at a time
                sh("git", "add", "-A", "--", p, check=False)
        if sh("git", "diff", "--cached", "--quiet", check=False).returncode == 0:
            print("nothing to commit")
            return 0
        # bot data never changes the dashboard: skip the Netlify build (each production deploy costs credits)
        c = sh("git", "commit", "-m", msg if "[skip netlify]" in msg else msg + " [skip netlify]", check=False)
        if c.returncode != 0:
            print("commit failed:", (c.stderr or c.stdout).strip()[:300])
            return 0
        if sh("git", "push", check=False).returncode == 0:
            print(f"pushed ({len(files)} files)")
            return 0
        print(f"push rejected (attempt {attempt + 1}) - merging with remote")
        tmp = Path(tempfile.mkdtemp())
        for f in files:
            (tmp / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(f, tmp / f)
        branch = sh("git", "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        if sh("git", "fetch", "origin", branch, check=False).returncode != 0:
            continue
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
        for f in deleted:
            Path(f).unlink(missing_ok=True)
        time.sleep(2 + attempt * 3)
    print("could not push after 5 attempts", file=sys.stderr)
    return 1


if __name__ == "__main__":
    try:
        rc = main()
    except subprocess.CalledProcessError as e:      # never turn a successful upload into a red job
        print("data commit error:", e, (e.stderr or "")[:300], file=sys.stderr)
        rc = 1
    # exit 0 unless asked to be strict: the video is already published; the next run re-commits the data
    sys.exit(rc if "--strict" in sys.argv else 0)
