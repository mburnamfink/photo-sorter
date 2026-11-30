"""Write each album Pile to its own folder of the original files."""

from __future__ import annotations

import filecmp
import os
import re
import shutil
import sqlite3
from pathlib import Path

UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def export_piles(conn: sqlite3.Connection, out_dir: Path, copy: bool = False) -> dict[str, int]:
    """Hardlinks by default so export costs no disk space; falls back to copying across filesystems.
    Exports the edited version when Takeout has one, since that's what Google Photos shows."""
    counts: dict[str, int] = {}
    for pile in conn.execute("SELECT id, name FROM piles WHERE kind = 'album' ORDER BY name"):
        target = out_dir / (UNSAFE.sub("_", pile["name"]).strip(". ") or f"pile-{pile['id']}")
        target.mkdir(parents=True, exist_ok=True)
        n = 0
        for row in conn.execute(
            "SELECT p.id, p.path, p.display_path, p.motion_path FROM placements pl"
            " JOIN photos p ON p.id = pl.photo_id WHERE pl.pile_id = ?",
            (pile["id"],),
        ):
            for src in filter(None, [row["display_path"] or row["path"], row["motion_path"]]):
                _place(Path(src), target, row["id"], copy)
            n += 1
        counts[pile["name"]] = n
    return counts


def _place(src: Path, target: Path, photo_id: int, copy: bool) -> None:
    dest = target / src.name
    if dest.exists():
        if _same(src, dest):
            return
        dest = target / f"{src.stem}_{photo_id}{src.suffix}"
        if dest.exists():
            return
    if not copy:
        try:
            os.link(src, dest)
            return
        except OSError:
            pass
    shutil.copy2(src, dest)


def _same(a: Path, b: Path) -> bool:
    return os.path.samefile(a, b) or filecmp.cmp(a, b, shallow=False)
