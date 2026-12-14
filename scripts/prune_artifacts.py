#!/usr/bin/env python3
"""fix-11: free GitHub Actions artifact storage (stdlib only, ~2 s, never fails the job).

"Artifact storage quota has been hit" made every upload-artifact step fail. The rendered MP4s are no longer uploaded
as artifacts (videos live on YouTube + the bot's own store), and this deletes artifacts older than KEEP_HOURS
(default 24) using the job's GITHUB_TOKEN (the workflow needs `permissions: actions: write`).
Note: GitHub recalculates the storage usage every 6-12 hours, so the quota frees up with a delay."""
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone


def api(url, method="GET"):
    req = urllib.request.Request(url, method=method, headers={
        "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "aivideo-prune"})
    with urllib.request.urlopen(req, timeout=30) as r:
        body = r.read()
        return json.loads(body) if body else {}


def main() -> int:
    repo, token = os.getenv("GITHUB_REPOSITORY"), os.getenv("GITHUB_TOKEN")
    if not repo or not token:
        print("prune_artifacts: GITHUB_REPOSITORY / GITHUB_TOKEN not set - skipped")
        return 0
    keep = float(os.getenv("KEEP_HOURS", "24"))
    cut = datetime.now(timezone.utc) - timedelta(hours=keep)
    deleted = freed = 0
    try:
        for page in range(1, 11):
            data = api(f"https://api.github.com/repos/{repo}/actions/artifacts?per_page=100&page={page}")
            arts = data.get("artifacts") or []
            for a in arts:
                made = datetime.fromisoformat(str(a.get("created_at", "")).replace("Z", "+00:00"))
                if a.get("expired") or made < cut:
                    try:
                        api(f"https://api.github.com/repos/{repo}/actions/artifacts/{a['id']}", method="DELETE")
                        deleted += 1
                        freed += int(a.get("size_in_bytes") or 0)
                    except Exception as e:                       # noqa: BLE001
                        print(f"could not delete artifact {a.get('name')}: {e}")
            if len(arts) < 100:
                break
    except Exception as e:                                       # noqa: BLE001
        print(f"prune_artifacts: skipped ({e})")
        return 0
    print(f"prune_artifacts: deleted {deleted} artifacts older than {keep:g} h, freed {freed / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
