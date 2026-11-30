"""Local HTTP API and static UI for sorting."""

from __future__ import annotations

import mimetypes
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import library as lib
from .previews import SIZES, preview

STATIC = Path(__file__).parent / "static"


class Move(BaseModel):
    photo_id: int
    pile_id: int | None = None


class NewPile(BaseModel):
    name: str
    hotkey: str | None = None


class PileEdit(BaseModel):
    name: str | None = None
    hotkey: str | None = None


def create_app(db_path: Path, cache_dir: Path) -> FastAPI:
    app = FastAPI(title="photo-sorter")
    conn = lib.connect(db_path)
    # One connection shared by FastAPI's worker threads; writes must not interleave.
    lock = threading.Lock()

    def state() -> dict:
        return {"piles": lib.piles(conn), "facets": lib.facets(conn)}

    def guarded(fn, *args):
        with lock:
            try:
                return fn(*args)
            except lib.PileError as e:
                raise HTTPException(400, str(e)) from e

    @app.get("/api/state")
    def get_state():
        with lock:
            return state()

    @app.get("/api/queue")
    def get_queue(
        date_from: int | None = None,
        date_to: int | None = None,
        album: list[str] = Query(default=[]),
        person: list[str] = Query(default=[]),
        people_all: bool = False,
        kind: str | None = None,
        include_later: bool = False,
        limit: int = Query(default=200, le=1000),
    ):
        f = lib.QueueFilter(date_from, date_to, album, person, people_all, kind or None, include_later)
        with lock:
            return lib.queue(conn, f, limit)

    @app.get("/api/photos/{photo_id}/preview")
    def get_preview(photo_id: int, size: str = "full"):
        if size not in SIZES:
            raise HTTPException(400, "bad size")
        with lock:
            row = lib.get_photo(conn, photo_id)
        if row is None:
            raise HTTPException(404)
        out = preview(Path(row["display_path"] or row["path"]), row["kind"], cache_dir, photo_id, size)
        if out is None:
            raise HTTPException(415, "can't render this file")
        return FileResponse(out, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})

    @app.get("/api/photos/{photo_id}/original")
    def get_original(photo_id: int, motion: bool = False):
        with lock:
            row = lib.get_photo(conn, photo_id)
        path = row and (row["motion_path"] if motion else row["display_path"] or row["path"])
        if not path or not Path(path).exists():
            raise HTTPException(404)
        return FileResponse(path, media_type=mimetypes.guess_type(path)[0])

    @app.post("/api/move")
    def post_move(m: Move):
        guarded(lib.move, conn, m.photo_id, m.pile_id)
        with lock:
            return state()

    @app.post("/api/undo")
    def post_undo():
        with lock:
            photo_id = lib.undo(conn)
            photo = lib.photo_summary(conn, photo_id) if photo_id is not None else None
            return {"photo": photo, **state()}

    @app.post("/api/piles")
    def post_pile(p: NewPile):
        pile = guarded(lib.create_pile, conn, p.name, p.hotkey)
        with lock:
            return {"pile": pile, **state()}

    @app.patch("/api/piles/{pile_id}")
    def patch_pile(pile_id: int, p: PileEdit):
        guarded(lib.update_pile, conn, pile_id, p.name, p.hotkey)
        with lock:
            return state()

    @app.delete("/api/piles/{pile_id}")
    def remove_pile(pile_id: int):
        guarded(lib.delete_pile, conn, pile_id)
        with lock:
            return state()

    @app.get("/api/piles/{pile_id}/photos")
    def get_pile_photos(pile_id: int):
        return guarded(lib.pile_photos, conn, pile_id)

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
