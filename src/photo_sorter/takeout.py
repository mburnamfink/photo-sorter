"""Read an extracted Google Takeout export of Google Photos into deduplicated Items.

Takeout layout quirks this module absorbs:
- A large export is split across several zips; one album folder (and a photo's JSON
  sidecar) can land in a different zip than the photo itself, so sidecars are indexed
  across all roots by (folder, title), never by physical directory.
- Every photo appears in its "Photos from YYYY" folder and again in each album folder.
- Sidecar names are unreliable (".json", ".supplemental-metadata.json", truncated
  variants, "(1)" duplicate suffixes in odd positions); the sidecar's "title" field
  holds the original filename and is what we match on.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterable, Iterator

from PIL import Image

IMAGE_EXTS = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".heif", ".tif", ".tiff", ".bmp",
    ".dng", ".cr2", ".nef", ".arw", ".raw",
}
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".3gp", ".avi", ".mkv", ".webm", ".mts", ".mpg"}

YEAR_FOLDER = re.compile(r"^Photos from \d{4}$")
# Google appends "(n)" with no space to disambiguate same-named files; "Party (2).jpg"
# is a real title, not a duplicate.
MEDIA_DUP = re.compile(r"^(?P<stem>.*\S)\((?P<n>\d+)\)$")
JSON_DUP = re.compile(r"\((\d+)\)\.json$")
EDITED_SUFFIX = "-edited"
# Takeout truncates long media filenames; below this length a prefix match is too loose.
TRUNCATION_MIN_LEN = 40
HASH_CHUNK = 64 * 1024


@dataclass
class Item:
    content_key: str
    path: Path
    filename: str
    kind: str
    taken_at: int | None
    has_sidecar: bool
    albums: set[str] = field(default_factory=set)
    people: set[str] = field(default_factory=set)
    display_path: Path | None = None
    motion_path: Path | None = None


@dataclass
class _Sidecar:
    title: str
    dup: int | None
    data: dict


def find_photo_roots(paths: Iterable[Path]) -> list[Path]:
    """Each extracted zip has its own "Takeout/Google Photos"; a path with none is used as-is."""
    roots: list[Path] = []
    for base in paths:
        found = []
        for dirpath, dirnames, _ in os.walk(base):
            if Path(dirpath).name == "Google Photos":
                found.append(Path(dirpath))
                dirnames.clear()
        roots.extend(found or [Path(base)])
    return roots


def content_key(path: Path) -> str:
    """Size plus head and tail bytes: cheap enough for 100k files, and copies of one photo
    in different folders are byte-identical."""
    size = path.stat().st_size
    h = hashlib.sha1(str(size).encode())
    with path.open("rb") as f:
        h.update(f.read(HASH_CHUNK))
        if size > 2 * HASH_CHUNK:
            f.seek(-HASH_CHUNK, os.SEEK_END)
            h.update(f.read(HASH_CHUNK))
    return h.hexdigest()


def _load_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _sidecar_dup(json_name: str, title: str) -> int | None:
    if json_name.lower().startswith(title.lower()):
        m = re.search(r"\((\d+)\)", json_name[len(title):])
    else:
        m = JSON_DUP.search(json_name)
    return int(m[1]) if m else None


def _timestamp(data: dict, key: str) -> int | None:
    try:
        ts = int(data[key]["timestamp"])
    except (KeyError, TypeError, ValueError):
        return None
    return ts or None


def _exif_taken_at(path: Path) -> int | None:
    try:
        with Image.open(path) as im:
            exif = im.getexif()
            raw = exif.get_ifd(0x8769).get(0x9003) or exif.get(0x0132)
    except Exception:
        return None
    if not raw:
        return None
    try:
        dt = datetime.strptime(str(raw).strip("\x00 "), "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None
    # EXIF times carry no zone; reading them as local time matches how the UI displays them.
    return int(dt.timestamp())


class _SidecarIndex:
    def __init__(self) -> None:
        self._exact: dict[tuple[str, str, int | None], _Sidecar] = {}
        self._by_folder: dict[str, list[_Sidecar]] = {}

    def add(self, folder: str, json_name: str, data: dict) -> None:
        title = data["title"]
        sc = _Sidecar(title=title, dup=_sidecar_dup(json_name, title), data=data)
        self._exact[(folder, title.lower(), sc.dup)] = sc
        self._by_folder.setdefault(folder, []).append(sc)

    def lookup(self, folder: str, filename: str) -> _Sidecar | None:
        stem, ext = os.path.splitext(filename)
        m = MEDIA_DUP.match(stem)
        if m:
            hit = self._exact.get((folder, (m["stem"] + ext).lower(), int(m["n"])))
            if hit:
                return hit
        hit = self._exact.get((folder, filename.lower(), None))
        if hit or len(filename) < TRUNCATION_MIN_LEN:
            return hit
        stem_l, ext_l = stem.lower(), ext.lower()
        candidates = [
            sc for sc in self._by_folder.get(folder, [])
            if os.path.splitext(sc.title)[1].lower() == ext_l
            and os.path.splitext(sc.title)[0].lower().startswith(stem_l)
        ]
        return candidates[0] if len(candidates) == 1 else None


def scan(paths: Iterable[Path], progress=None) -> list[Item]:
    """Walk every Takeout root and return one Item per distinct photo or video."""
    sidecars = _SidecarIndex()
    album_titles: dict[str, str] = {}
    media: dict[str, list[Path]] = {}

    for root in find_photo_roots(paths):
        for dirpath, _, files in os.walk(root):
            rel = Path(dirpath).relative_to(root)
            folder = rel.parts[0] if rel.parts else ""
            for name in files:
                path = Path(dirpath) / name
                ext = path.suffix.lower()
                if ext == ".json":
                    data = _load_json(path)
                    if not data or not isinstance(data.get("title"), str):
                        continue
                    if "photoTakenTime" in data or "creationTime" in data:
                        sidecars.add(folder, name, data)
                    elif name == "metadata.json":
                        album_titles[folder] = data["title"]
                elif ext in IMAGE_EXTS or ext in VIDEO_EXTS:
                    media.setdefault(folder, []).append(path)

    items: dict[str, Item] = {}
    seen = 0
    for folder, paths_in_folder in media.items():
        album = None if not folder or YEAR_FOLDER.match(folder) else album_titles.get(folder, folder)
        for occ in _classify_folder(folder, paths_in_folder, sidecars):
            key = content_key(occ.path)
            item = items.get(key)
            if item is None:
                item = items[key] = Item(
                    content_key=key, path=occ.path, filename=occ.path.name, kind=occ.kind,
                    taken_at=None, has_sidecar=False,
                )
            if occ.sidecar and not item.has_sidecar:
                item.has_sidecar = True
                item.taken_at = _timestamp(occ.sidecar.data, "photoTakenTime")
            for person in occ.sidecar.data.get("people", []) if occ.sidecar else []:
                if isinstance(person, dict) and person.get("name"):
                    item.people.add(person["name"])
            if album:
                item.albums.add(album)
            item.display_path = item.display_path or occ.edited
            item.motion_path = item.motion_path or occ.motion
            if item.taken_at is None and occ.sidecar is None:
                item.taken_at = _exif_taken_at(occ.path)
            if item.taken_at is None and occ.sidecar:
                item.taken_at = _timestamp(occ.sidecar.data, "creationTime")
            seen += 1
            if progress and seen % 500 == 0:
                progress(seen)

    for item in items.values():
        if item.taken_at is None:
            item.taken_at = int(item.path.stat().st_mtime)
    return sorted(items.values(), key=lambda i: (i.taken_at or 0, i.filename))


@dataclass
class _Occurrence:
    path: Path
    kind: str
    sidecar: _Sidecar | None
    edited: Path | None = None
    motion: Path | None = None


def _classify_folder(folder: str, paths: list[Path], sidecars: _SidecarIndex) -> Iterator[_Occurrence]:
    """Fold "-edited" copies and Live Photo motion clips into the photo they belong to."""
    by_stem: dict[str, list[Path]] = {}
    for p in paths:
        by_stem.setdefault(p.stem.lower(), []).append(p)

    def image_for(stem: str) -> Path | None:
        return next((p for p in by_stem.get(stem, []) if p.suffix.lower() in IMAGE_EXTS), None)

    edited_of: dict[Path, Path] = {}
    motion_of: dict[Path, Path] = {}
    folded: set[Path] = set()
    found: dict[Path, _Sidecar | None] = {}
    for p in paths:
        stem = p.stem.lower()
        found[p] = sidecars.lookup(folder, p.name)
        if stem.endswith(EDITED_SUFFIX):
            original = image_for(stem[: -len(EDITED_SUFFIX)])
            if original:
                edited_of[original] = p
                folded.add(p)
        elif p.suffix.lower() in VIDEO_EXTS and found[p] is None:
            still = image_for(stem)
            if still:
                motion_of[still] = p
                folded.add(p)

    for p in paths:
        if p in folded:
            continue
        kind = "video" if p.suffix.lower() in VIDEO_EXTS else "image"
        yield _Occurrence(p, kind, found[p], edited_of.get(p), motion_of.get(p))
