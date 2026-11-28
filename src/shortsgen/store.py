"""Private media store = GitHub DRAFT releases of this repo (free, files up to 2 GB, drafts are visible only to
people with push access - even in a public repo). Used for:
  - "verify before post" manual videos (waiting for Approve & post on the dashboard)
  - Long-to-Shorts clips waiting for quota (the backlog)
  - Facebook / Instagram follow-up posts when scheduling is not possible
Each item = one draft release named "store:<kind>:<id>" whose body is the item's JSON (metadata, publish plan) and
whose assets are the MP4 (+ thumbnail). Deleted after posting.

Needs GITHUB_TOKEN (Actions provides it; workflows grant contents: write) + GITHUB_REPOSITORY.
STORE_LOCAL=1 (or no token) uses output/store/ instead - for local tests."""
from __future__ import annotations

import json
import logging
import os
import shutil
from pathlib import Path

import requests

from .config import OUTPUT_DIR

log = logging.getLogger("shortsgen.store")
API = "https://api.github.com"
LOCAL = OUTPUT_DIR / "store"


def _local() -> bool:
    return os.getenv("STORE_LOCAL", "").lower() in ("1", "true", "yes") or not (os.getenv("GITHUB_TOKEN") and os.getenv("GITHUB_REPOSITORY"))


def _h(extra=None):
    return {"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", **(extra or {})}


def _repo():
    return os.environ["GITHUB_REPOSITORY"]


def put(kind: str, item_id: str, meta: dict, files: list[Path]) -> dict:
    name = f"store:{kind}:{item_id}"
    if _local():
        d = LOCAL / kind / item_id
        d.mkdir(parents=True, exist_ok=True)
        assets = []
        for f in files:
            if f and Path(f).exists():
                shutil.copy(f, d / Path(f).name)
                assets.append({"name": Path(f).name, "url": str(d / Path(f).name), "size": Path(f).stat().st_size})
        (d / "item.json").write_text(json.dumps({**meta, "assets": assets}, indent=2, default=str))
        return {"id": item_id, "kind": kind, "release": str(d), "assets": assets}
    r = requests.post(f"{API}/repos/{_repo()}/releases", headers=_h(), timeout=60, json={
        "tag_name": f"store-{kind}-{item_id}", "name": name, "draft": True, "prerelease": True,
        "body": json.dumps(meta, default=str)[:120000]})
    r.raise_for_status()
    rel = r.json()
    assets = []
    for f in files:
        if not f or not Path(f).exists():
            continue
        f = Path(f)
        ctype = "video/mp4" if f.suffix == ".mp4" else ("image/png" if f.suffix == ".png" else "application/octet-stream")
        with open(f, "rb") as fh:
            u = requests.post(f"https://uploads.github.com/repos/{_repo()}/releases/{rel['id']}/assets",
                              params={"name": f.name}, headers=_h({"Content-Type": ctype}), data=fh, timeout=1800)
        u.raise_for_status()
        a = u.json()
        assets.append({"name": a["name"], "asset_id": a["id"], "size": a["size"]})
    log.info("Stored %s (%d files) in draft release %s", name, len(assets), rel["id"])
    return {"id": item_id, "kind": kind, "release_id": rel["id"], "assets": assets, "html_url": rel.get("html_url")}


def list_items(kind: str) -> list[dict]:
    out = []
    if _local():
        for d in sorted((LOCAL / kind).glob("*")) if (LOCAL / kind).exists() else []:
            try:
                out.append({"id": d.name, "kind": kind, "release": str(d), **json.loads((d / "item.json").read_text())})
            except Exception:
                pass
        return out
    page = 1
    while True:
        r = requests.get(f"{API}/repos/{_repo()}/releases", headers=_h(), params={"per_page": 100, "page": page}, timeout=60)
        r.raise_for_status()
        rels = r.json()
        for rel in rels:
            if rel.get("draft") and str(rel.get("name", "")).startswith(f"store:{kind}:"):
                try:
                    meta = json.loads(rel.get("body") or "{}")
                except json.JSONDecodeError:
                    meta = {}
                out.append({**meta, "id": rel["name"].split(":", 2)[2], "kind": kind, "release_id": rel["id"],
                            "assets": [{"name": a["name"], "asset_id": a["id"], "size": a["size"]} for a in rel.get("assets", [])]})
        if len(rels) < 100:
            break
        page += 1
    return out


def get(kind: str, item_id: str) -> dict | None:
    return next((x for x in list_items(kind) if x["id"] == item_id), None)


def download(item: dict, dest: Path) -> list[Path]:
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    out = []
    for a in item.get("assets", []):
        p = dest / a["name"]
        if _local():
            shutil.copy(a["url"], p)
        else:
            with requests.get(f"{API}/repos/{_repo()}/releases/assets/{a['asset_id']}", stream=True, timeout=1800,
                              headers=_h({"Accept": "application/octet-stream"})) as r:
                r.raise_for_status()
                with open(p, "wb") as fh:
                    for chunk in r.iter_content(1 << 20):
                        fh.write(chunk)
        out.append(p)
    return out


def update(item: dict, meta: dict) -> None:
    if _local():
        d = Path(item["release"])
        cur = json.loads((d / "item.json").read_text())
        cur.update(meta)
        (d / "item.json").write_text(json.dumps(cur, indent=2, default=str))
        return
    body = {k: v for k, v in item.items() if k not in ("assets", "release_id", "kind", "id")}
    body.update(meta)
    requests.patch(f"{API}/repos/{_repo()}/releases/{item['release_id']}", headers=_h(), timeout=60,
                   json={"body": json.dumps(body, default=str)[:120000]}).raise_for_status()


def delete(item: dict) -> None:
    if _local():
        shutil.rmtree(item["release"], ignore_errors=True)
        return
    requests.delete(f"{API}/repos/{_repo()}/releases/{item['release_id']}", headers=_h(), timeout=60).raise_for_status()
