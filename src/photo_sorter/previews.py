"""Browser-viewable JPEG previews, cached on disk (HEIC and most RAW won't render natively)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

register_heif_opener()

SIZES = {"thumb": 360, "full": 2000}


def preview(source: Path, kind: str, cache_dir: Path, photo_id: int, size: str) -> Path | None:
    """Return a cached JPEG for the photo, or None when it can't be decoded."""
    out = cache_dir / size / f"{photo_id}.jpg"
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    if kind == "video":
        return out if _video_frame(source, out, SIZES[size]) else None
    try:
        with Image.open(source) as im:
            im = ImageOps.exif_transpose(im)
            im.thumbnail((SIZES[size], SIZES[size]))
            im.convert("RGB").save(out, "JPEG", quality=85)
    except Exception:
        return None
    return out


def _video_frame(source: Path, out: Path, px: int) -> bool:
    if not shutil.which("ffmpeg"):
        return False
    cmd = [
        "ffmpeg", "-loglevel", "error", "-y", "-ss", "1", "-i", str(source), "-frames:v", "1",
        "-vf", f"scale='min({px},iw)':-2", str(out),
    ]
    try:
        subprocess.run(cmd, check=True, timeout=30, capture_output=True)
    except (subprocess.SubprocessError, OSError):
        return False
    return out.exists()
