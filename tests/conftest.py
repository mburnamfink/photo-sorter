import json
from pathlib import Path

import pytest
from PIL import Image

TS = {"IMG_0001.jpg": 1590000000, "IMG_0002.jpg": 1591000000, "IMG_0003.jpg": 1592000000}


def _jpeg(path: Path, color: tuple[int, int, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 48), color).save(path, "JPEG")


def _sidecar(path: Path, title: str, ts: int, people: list[str] = ()) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "title": title,
        "creationTime": {"timestamp": str(ts + 999)},
        "photoTakenTime": {"timestamp": str(ts)},
        "people": [{"name": p} for p in people],
    }
    path.write_text(json.dumps(data))


@pytest.fixture
def takeout(tmp_path: Path) -> Path:
    """Two extracted zips with the quirks real exports have."""
    one = tmp_path / "takeout-1" / "Takeout" / "Google Photos"
    two = tmp_path / "takeout-2" / "Takeout" / "Google Photos"
    year = one / "Photos from 2020"

    # Same photo in its year folder and an album folder.
    _jpeg(year / "IMG_0001.jpg", (200, 0, 0))
    _sidecar(year / "IMG_0001.jpg.supplemental-metadata.json", "IMG_0001.jpg", TS["IMG_0001.jpg"], ["Alice"])
    beach = one / "Beach Trip 2020"
    (beach).mkdir(parents=True)
    (beach / "metadata.json").write_text(json.dumps({"title": "Beach Trip", "description": ""}))
    _jpeg(beach / "IMG_0001.jpg", (200, 0, 0))
    _sidecar(beach / "IMG_0001.jpg.json", "IMG_0001.jpg", TS["IMG_0001.jpg"], ["Alice"])

    # Two different photos that shared a filename; sidecar for the duplicate is in the other zip.
    _jpeg(year / "IMG_0002.jpg", (0, 200, 0))
    _sidecar(year / "IMG_0002.jpg.json", "IMG_0002.jpg", TS["IMG_0002.jpg"], ["Bob"])
    _jpeg(year / "IMG_0002(1).jpg", (0, 0, 200))
    _sidecar(two / "Photos from 2020" / "IMG_0002.jpg(1).json", "IMG_0002.jpg", 1595000000, ["Alice", "Bob"])

    # Live Photo: still plus motion clip with no sidecar of its own.
    _jpeg(year / "IMG_0003.jpg", (100, 100, 0))
    _sidecar(year / "IMG_0003.jpg.json", "IMG_0003.jpg", TS["IMG_0003.jpg"])
    (year / "IMG_0003.MP4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0" * 100)

    # Edited copy alongside the original.
    _jpeg(year / "IMG_0004.jpg", (0, 100, 100))
    _jpeg(year / "IMG_0004-edited.jpg", (0, 120, 120))
    _sidecar(year / "IMG_0004.jpg.json", "IMG_0004.jpg", 1593000000)

    # Long title that Takeout truncated in the media filename.
    long_title = "a_really_long_original_filename_from_some_camera_app_0005.jpg"
    _jpeg(year / "a_really_long_original_filename_from_some_c.jpg", (50, 50, 50))
    _sidecar(year / "a_really_long_original_filename_from_some_.json", long_title, 1594000000)

    # Standalone video with its own sidecar.
    (year / "VID_0006.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"1" * 100)
    _sidecar(year / "VID_0006.mp4.json", "VID_0006.mp4", 1596000000)

    # A file with no sidecar at all.
    _jpeg(year / "scan_0007.png", (10, 10, 10))
    return tmp_path
