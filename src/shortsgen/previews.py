"""Fix-6: small JPEG previews of each video's thumbnail for the dashboard (approvals list + recent videos).

Stored in the repo under data/previews/<item_id>.jpg (~400 px, ~15-30 KB) and committed by the workflows together
with the other bot data, so the dashboard can show them through /api/preview (the repo may be private). Old previews
are pruned so the repo stays light."""
from __future__ import annotations

import logging
from pathlib import Path

from .config import DATA_DIR

log = logging.getLogger("shortsgen.previews")
PREVIEW_DIR = DATA_DIR / "previews"
KEEP = 80


def make_preview(thumb: Path | None, item_id: str, width: int = 400) -> str | None:
    """-> repo-relative path 'data/previews/<id>.jpg' or None."""
    if not thumb or not Path(thumb).exists():
        return None
    try:
        from PIL import Image
        im = Image.open(thumb).convert("RGB")
        w, h = im.size
        if w > width:
            im = im.resize((width, max(1, round(h * width / w))), Image.LANCZOS)
        PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in str(item_id))[:80]
        out = PREVIEW_DIR / f"{safe}.jpg"
        im.save(out, "JPEG", quality=78, optimize=True, progressive=True)
        prune()
        return f"data/previews/{out.name}"
    except Exception as e:
        log.warning("preview thumbnail failed: %s", e)
        return None


def prune(keep: int = KEEP) -> None:
    try:
        files = sorted(PREVIEW_DIR.glob("*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)
        for p in files[keep:]:
            p.unlink(missing_ok=True)
    except Exception:
        pass
