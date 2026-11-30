"""SQLite catalog of Items, Piles, and the Placement of each Item in at most one Pile."""

from __future__ import annotations

import sqlite3
import string
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from .takeout import Item

SCHEMA = """
CREATE TABLE IF NOT EXISTS photos (
    id INTEGER PRIMARY KEY,
    content_key TEXT NOT NULL UNIQUE,
    path TEXT NOT NULL,
    display_path TEXT,
    motion_path TEXT,
    filename TEXT NOT NULL,
    kind TEXT NOT NULL,
    taken_at INTEGER NOT NULL,
    has_sidecar INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS photos_taken ON photos(taken_at, id);
CREATE TABLE IF NOT EXISTS photo_albums (
    photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
    album TEXT NOT NULL,
    PRIMARY KEY (photo_id, album)
);
CREATE INDEX IF NOT EXISTS photo_albums_album ON photo_albums(album);
CREATE TABLE IF NOT EXISTS photo_people (
    photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
    person TEXT NOT NULL,
    PRIMARY KEY (photo_id, person)
);
CREATE INDEX IF NOT EXISTS photo_people_person ON photo_people(person);
CREATE TABLE IF NOT EXISTS piles (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('album', 'later', 'never')),
    hotkey TEXT UNIQUE,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS placements (
    photo_id INTEGER PRIMARY KEY REFERENCES photos(id) ON DELETE CASCADE,
    pile_id INTEGER NOT NULL REFERENCES piles(id) ON DELETE CASCADE,
    placed_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS placements_pile ON placements(pile_id, placed_at);
-- Undo log: each row moved photo_id from from_pile to to_pile (NULL = the queue).
CREATE TABLE IF NOT EXISTS moves (
    id INTEGER PRIMARY KEY,
    photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
    from_pile INTEGER REFERENCES piles(id) ON DELETE SET NULL,
    to_pile INTEGER REFERENCES piles(id) ON DELETE SET NULL,
    at INTEGER NOT NULL
);
"""

# Hotkeys are KeyboardEvent.key values.
SYSTEM_PILES = [("Pass for now", "later", " "), ("Never show again", "never", "Backspace")]
HOTKEY_ALPHABET = string.ascii_lowercase + string.digits
NO_ALBUM = ""


class PileError(ValueError):
    pass


@dataclass
class QueueFilter:
    date_from: int | None = None
    date_to: int | None = None
    albums: list[str] = field(default_factory=list)  # NO_ALBUM selects photos in no album
    people: list[str] = field(default_factory=list)
    people_all: bool = False
    kind: str | None = None
    include_later: bool = False


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    now = int(time.time())
    for name, kind, key in SYSTEM_PILES:
        if not conn.execute("SELECT 1 FROM piles WHERE kind = ?", (kind,)).fetchone():
            conn.execute(
                "INSERT INTO piles (name, kind, hotkey, created_at) VALUES (?, ?, ?, ?)",
                (name, kind, key, now),
            )
    conn.commit()
    return conn


def upsert_items(conn: sqlite3.Connection, items: Iterable[Item]) -> tuple[int, int]:
    """Re-ingesting refreshes paths and metadata but never touches Placements."""
    added = updated = 0
    with conn:
        for it in items:
            row = conn.execute("SELECT id FROM photos WHERE content_key = ?", (it.content_key,)).fetchone()
            values = (
                str(it.path), str(it.display_path) if it.display_path else None,
                str(it.motion_path) if it.motion_path else None,
                it.filename, it.kind, it.taken_at or 0, int(it.has_sidecar),
            )
            if row:
                photo_id = row["id"]
                conn.execute(
                    "UPDATE photos SET path=?, display_path=?, motion_path=?, filename=?, kind=?,"
                    " taken_at=?, has_sidecar=? WHERE id=?",
                    (*values, photo_id),
                )
                updated += 1
            else:
                photo_id = conn.execute(
                    "INSERT INTO photos (content_key, path, display_path, motion_path, filename, kind,"
                    " taken_at, has_sidecar) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (it.content_key, *values),
                ).lastrowid
                added += 1
            conn.executemany(
                "INSERT OR IGNORE INTO photo_albums VALUES (?, ?)", [(photo_id, a) for a in it.albums]
            )
            conn.executemany(
                "INSERT OR IGNORE INTO photo_people VALUES (?, ?)", [(photo_id, p) for p in it.people]
            )
    return added, updated


def facets(conn: sqlite3.Connection) -> dict:
    span = conn.execute("SELECT MIN(taken_at) lo, MAX(taken_at) hi, COUNT(*) n FROM photos").fetchone()
    no_album = conn.execute(
        "SELECT COUNT(*) FROM photos p WHERE NOT EXISTS"
        " (SELECT 1 FROM photo_albums a WHERE a.photo_id = p.id)"
    ).fetchone()[0]
    return {
        "date_min": span["lo"],
        "date_max": span["hi"],
        "total": span["n"],
        "unsorted": conn.execute(
            "SELECT COUNT(*) FROM photos p LEFT JOIN placements pl ON pl.photo_id = p.id"
            " WHERE pl.photo_id IS NULL"
        ).fetchone()[0],
        "albums": [{"name": NO_ALBUM, "count": no_album}] + [
            dict(r) for r in conn.execute(
                "SELECT album name, COUNT(*) count FROM photo_albums GROUP BY album ORDER BY album COLLATE NOCASE"
            )
        ],
        "people": [
            dict(r) for r in conn.execute(
                "SELECT person name, COUNT(*) count FROM photo_people GROUP BY person ORDER BY count DESC, person"
            )
        ],
    }


def queue(conn: sqlite3.Connection, f: QueueFilter, limit: int = 200) -> dict:
    """Photos still to sort, oldest first; passed photos (if included) come after the rest."""
    where = ["(pl.photo_id IS NULL" + (" OR pi.kind = 'later')" if f.include_later else ")")]
    params: list = []
    if f.date_from is not None:
        where.append("p.taken_at >= ?")
        params.append(f.date_from)
    if f.date_to is not None:
        where.append("p.taken_at < ?")
        params.append(f.date_to)
    if f.kind:
        where.append("p.kind = ?")
        params.append(f.kind)
    if f.albums:
        named = [a for a in f.albums if a != NO_ALBUM]
        clauses = []
        if named:
            clauses.append(
                "EXISTS (SELECT 1 FROM photo_albums a WHERE a.photo_id = p.id AND a.album IN (%s))"
                % ",".join("?" * len(named))
            )
            params.extend(named)
        if NO_ALBUM in f.albums:
            clauses.append("NOT EXISTS (SELECT 1 FROM photo_albums a WHERE a.photo_id = p.id)")
        where.append("(" + " OR ".join(clauses) + ")")
    if f.people:
        if f.people_all:
            where.append(
                "(SELECT COUNT(*) FROM photo_people pp WHERE pp.photo_id = p.id AND pp.person IN (%s)) = ?"
                % ",".join("?" * len(f.people))
            )
            params.extend([*f.people, len(set(f.people))])
        else:
            where.append(
                "EXISTS (SELECT 1 FROM photo_people pp WHERE pp.photo_id = p.id AND pp.person IN (%s))"
                % ",".join("?" * len(f.people))
            )
            params.extend(f.people)

    base = (
        "FROM photos p LEFT JOIN placements pl ON pl.photo_id = p.id"
        " LEFT JOIN piles pi ON pi.id = pl.pile_id WHERE " + " AND ".join(where)
    )
    total = conn.execute("SELECT COUNT(*) " + base, params).fetchone()[0]
    rows = conn.execute(
        "SELECT p.id, p.filename, p.kind, p.taken_at, pl.photo_id IS NOT NULL AS passed " + base
        + " ORDER BY passed, pl.placed_at, p.taken_at, p.id LIMIT ?",
        [*params, limit],
    ).fetchall()
    return {"total": total, "photos": _with_tags(conn, rows)}


def get_photo(conn: sqlite3.Connection, photo_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()


def photo_summary(conn: sqlite3.Connection, photo_id: int) -> dict | None:
    """The photo as the queue shows it, plus pile_kind: where it sits now (None = the queue)."""
    row = conn.execute(
        "SELECT p.id, p.filename, p.kind, p.taken_at, pi.kind = 'later' AS passed, pi.kind AS pile_kind"
        " FROM photos p LEFT JOIN placements pl ON pl.photo_id = p.id LEFT JOIN piles pi ON pi.id = pl.pile_id"
        " WHERE p.id = ?",
        (photo_id,),
    ).fetchone()
    return _with_tags(conn, [row])[0] if row else None


def _with_tags(conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> list[dict]:
    photos = [dict(r) for r in rows]
    if not photos:
        return photos
    ids = [p["id"] for p in photos]
    marks = ",".join("?" * len(ids))
    albums: dict[int, list[str]] = {}
    people: dict[int, list[str]] = {}
    for r in conn.execute(f"SELECT photo_id, album FROM photo_albums WHERE photo_id IN ({marks}) ORDER BY album", ids):
        albums.setdefault(r[0], []).append(r[1])
    for r in conn.execute(f"SELECT photo_id, person FROM photo_people WHERE photo_id IN ({marks}) ORDER BY person", ids):
        people.setdefault(r[0], []).append(r[1])
    for p in photos:
        p["albums"] = albums.get(p["id"], [])
        p["people"] = people.get(p["id"], [])
        p["passed"] = bool(p.get("passed"))
    return photos


def piles(conn: sqlite3.Connection) -> list[dict]:
    """Album piles in creation order, then the two system piles; each with its top 3 photo ids."""
    out = []
    for r in conn.execute(
        "SELECT pi.*, (SELECT COUNT(*) FROM placements pl WHERE pl.pile_id = pi.id) count FROM piles pi"
        " ORDER BY kind != 'album', kind = 'never', created_at, id"
    ):
        pile = dict(r)
        pile["top"] = [
            t[0] for t in conn.execute(
                "SELECT pl.photo_id FROM placements pl WHERE pl.pile_id = ?"
                " ORDER BY pl.placed_at DESC, pl.rowid DESC LIMIT 3",
                (r["id"],),
            )
        ]
        out.append(pile)
    return out


def _free_hotkey(conn: sqlite3.Connection, name: str) -> str | None:
    taken = {r[0] for r in conn.execute("SELECT hotkey FROM piles WHERE hotkey IS NOT NULL")}
    for ch in [c for c in name.lower() if c in HOTKEY_ALPHABET] + list(HOTKEY_ALPHABET):
        if ch not in taken:
            return ch
    return None


def _check_hotkey(conn: sqlite3.Connection, hotkey: str, pile_id: int | None = None) -> str:
    key = hotkey.lower()
    if len(key) != 1 or key not in HOTKEY_ALPHABET:
        raise PileError("hotkey must be a single letter or digit")
    owner = conn.execute("SELECT id, name FROM piles WHERE hotkey = ?", (key,)).fetchone()
    if owner and owner["id"] != pile_id:
        raise PileError(f"'{key}' is already used by {owner['name']}")
    return key


def create_pile(conn: sqlite3.Connection, name: str, hotkey: str | None = None) -> dict:
    name = name.strip()
    if not name:
        raise PileError("pile needs a name")
    if conn.execute("SELECT 1 FROM piles WHERE name = ?", (name,)).fetchone():
        raise PileError(f"a pile named {name!r} already exists")
    key = _check_hotkey(conn, hotkey) if hotkey else _free_hotkey(conn, name)
    with conn:
        pile_id = conn.execute(
            "INSERT INTO piles (name, kind, hotkey, created_at) VALUES (?, 'album', ?, ?)",
            (name, key, int(time.time())),
        ).lastrowid
    return dict(conn.execute("SELECT * FROM piles WHERE id = ?", (pile_id,)).fetchone())


def update_pile(conn: sqlite3.Connection, pile_id: int, name: str | None = None, hotkey: str | None = None) -> None:
    pile = _pile(conn, pile_id)
    if pile["kind"] != "album" and hotkey is not None:
        raise PileError("system pile hotkeys are fixed")
    with conn:
        if name is not None:
            name = name.strip()
            if not name:
                raise PileError("pile needs a name")
            clash = conn.execute("SELECT 1 FROM piles WHERE name = ? AND id != ?", (name, pile_id)).fetchone()
            if clash:
                raise PileError(f"a pile named {name!r} already exists")
            conn.execute("UPDATE piles SET name = ? WHERE id = ?", (name, pile_id))
        if hotkey is not None:
            conn.execute("UPDATE piles SET hotkey = ? WHERE id = ?", (_check_hotkey(conn, hotkey, pile_id), pile_id))


def delete_pile(conn: sqlite3.Connection, pile_id: int) -> None:
    """Its photos go back to the queue."""
    if _pile(conn, pile_id)["kind"] != "album":
        raise PileError("system piles can't be deleted")
    with conn:
        conn.execute("DELETE FROM piles WHERE id = ?", (pile_id,))


def _pile(conn: sqlite3.Connection, pile_id: int) -> sqlite3.Row:
    pile = conn.execute("SELECT * FROM piles WHERE id = ?", (pile_id,)).fetchone()
    if pile is None:
        raise PileError("no such pile")
    return pile


def move(conn: sqlite3.Connection, photo_id: int, pile_id: int | None) -> None:
    """Put a photo on a pile, or back in the queue when pile_id is None."""
    if get_photo(conn, photo_id) is None:
        raise PileError("no such photo")
    if pile_id is not None:
        _pile(conn, pile_id)
    current = conn.execute("SELECT pile_id FROM placements WHERE photo_id = ?", (photo_id,)).fetchone()
    from_pile = current["pile_id"] if current else None
    if from_pile == pile_id:
        return
    now = time.time_ns() // 1_000_000
    with conn:
        if pile_id is None:
            conn.execute("DELETE FROM placements WHERE photo_id = ?", (photo_id,))
        else:
            conn.execute(
                "INSERT INTO placements (photo_id, pile_id, placed_at) VALUES (?, ?, ?)"
                " ON CONFLICT(photo_id) DO UPDATE SET pile_id = excluded.pile_id, placed_at = excluded.placed_at",
                (photo_id, pile_id, now),
            )
        conn.execute(
            "INSERT INTO moves (photo_id, from_pile, to_pile, at) VALUES (?, ?, ?, ?)",
            (photo_id, from_pile, pile_id, now),
        )


def undo(conn: sqlite3.Connection) -> int | None:
    """Reverse the most recent move; returns the photo id it affected."""
    last = conn.execute("SELECT * FROM moves ORDER BY id DESC LIMIT 1").fetchone()
    if last is None:
        return None
    with conn:
        if last["from_pile"] is None:
            conn.execute("DELETE FROM placements WHERE photo_id = ?", (last["photo_id"],))
        else:
            conn.execute(
                "INSERT INTO placements (photo_id, pile_id, placed_at) VALUES (?, ?, ?)"
                " ON CONFLICT(photo_id) DO UPDATE SET pile_id = excluded.pile_id",
                (last["photo_id"], last["from_pile"], last["at"]),
            )
        conn.execute("DELETE FROM moves WHERE id = ?", (last["id"],))
    return last["photo_id"]


def pile_photos(conn: sqlite3.Connection, pile_id: int) -> list[dict]:
    _pile(conn, pile_id)
    rows = conn.execute(
        "SELECT p.id, p.filename, p.kind, p.taken_at FROM placements pl JOIN photos p ON p.id = pl.photo_id"
        " WHERE pl.pile_id = ? ORDER BY pl.placed_at DESC",
        (pile_id,),
    ).fetchall()
    return _with_tags(conn, rows)
