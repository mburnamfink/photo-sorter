"""Generate a small fake Takeout export for trying the app: photo-sorter ingest data/demo-takeout"""

import json
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw

SCENES = [("beach", (70, 150, 200)), ("birthday", (220, 120, 140)), ("hike", (90, 140, 80)),
          ("snow", (220, 225, 235)), ("dinner", (170, 110, 60)), ("receipt", (240, 240, 230))]
PEOPLE = ["Alice", "Bob", "Grandma"]


def main(out: Path, n: int = 60) -> None:
    rng = random.Random(7)
    root = out / "Takeout" / "Google Photos"
    album = root / "Summer 2021"
    album.mkdir(parents=True, exist_ok=True)
    (album / "metadata.json").write_text(json.dumps({"title": "Summer 2021"}))
    for i in range(n):
        scene, color = rng.choice(SCENES)
        ts = 1609459200 + rng.randrange(3 * 365 * 86400)
        year = root / f"Photos from {2021 + (ts - 1609459200) // (365 * 86400)}"
        year.mkdir(parents=True, exist_ok=True)
        w, h = rng.choice([(1600, 1200), (1200, 1600), (1600, 900)])
        im = Image.new("RGB", (w, h), color)
        d = ImageDraw.Draw(im)
        for _ in range(12):
            x, y, r = rng.randrange(w), rng.randrange(h), rng.randrange(40, 260)
            shade = tuple(max(0, min(255, c + rng.randrange(-60, 60))) for c in color)
            d.ellipse((x - r, y - r, x + r, y + r), fill=shade)
        d.text((40, 40), f"{scene} #{i}", fill=(20, 20, 20), font_size=96)
        name = f"IMG_{1000 + i}.jpg"
        im.save(year / name, quality=80)
        sidecar = {
            "title": name,
            "photoTakenTime": {"timestamp": str(ts)},
            "creationTime": {"timestamp": str(ts + 60)},
            "people": [{"name": p} for p in rng.sample(PEOPLE, rng.randrange(0, 3))],
        }
        (year / f"{name}.supplemental-metadata.json").write_text(json.dumps(sidecar))
        if scene == "beach":
            (album / name).write_bytes((year / name).read_bytes())
            (album / f"{name}.json").write_text(json.dumps(sidecar))
    print(f"wrote {n} photos under {root}")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "data/demo-takeout"))
