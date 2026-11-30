import pytest

from photo_sorter import library as lib
from photo_sorter.takeout import scan


@pytest.fixture
def conn(takeout, tmp_path):
    c = lib.connect(tmp_path / "lib.db")
    lib.upsert_items(c, scan([takeout / "takeout-1", takeout / "takeout-2"]))
    return c


def names(result):
    return [p["filename"] for p in result["photos"]]


def system(conn, kind):
    return next(p for p in lib.piles(conn) if p["kind"] == kind)


def test_queue_is_oldest_first(conn):
    q = lib.queue(conn, lib.QueueFilter())
    assert q["total"] == 8
    assert names(q)[:3] == ["IMG_0001.jpg", "IMG_0002.jpg", "IMG_0003.jpg"]


def test_filters(conn):
    assert names(lib.queue(conn, lib.QueueFilter(albums=["Beach Trip"]))) == ["IMG_0001.jpg"]
    assert "IMG_0001.jpg" not in names(lib.queue(conn, lib.QueueFilter(albums=[lib.NO_ALBUM])))
    assert set(names(lib.queue(conn, lib.QueueFilter(people=["Alice"])))) == {"IMG_0001.jpg", "IMG_0002(1).jpg"}
    both = lib.QueueFilter(people=["Alice", "Bob"], people_all=True)
    assert names(lib.queue(conn, both)) == ["IMG_0002(1).jpg"]
    assert names(lib.queue(conn, lib.QueueFilter(kind="video"))) == ["VID_0006.mp4"]
    window = lib.QueueFilter(date_from=1591000000, date_to=1592000001)
    assert names(lib.queue(conn, window)) == ["IMG_0002.jpg", "IMG_0003.jpg"]


def test_move_undo_and_passed(conn):
    first = lib.queue(conn, lib.QueueFilter())["photos"][0]["id"]
    beach = lib.create_pile(conn, "Beach")
    lib.move(conn, first, beach["id"])
    assert lib.queue(conn, lib.QueueFilter())["total"] == 7
    assert lib.undo(conn) == first
    assert lib.queue(conn, lib.QueueFilter())["total"] == 8

    later = system(conn, "later")
    lib.move(conn, first, later["id"])
    assert first not in [p["id"] for p in lib.queue(conn, lib.QueueFilter())["photos"]]
    with_passed = lib.queue(conn, lib.QueueFilter(include_later=True))["photos"]
    assert with_passed[-1]["id"] == first and with_passed[-1]["passed"]

    lib.move(conn, first, beach["id"])
    lib.undo(conn)
    assert lib.photo_summary(conn, first)["pile_kind"] == "later"


def test_hotkeys(conn):
    assert lib.create_pile(conn, "Beach")["hotkey"] == "b"
    assert lib.create_pile(conn, "Birthday")["hotkey"] == "i"
    with pytest.raises(lib.PileError):
        lib.create_pile(conn, "Bees", hotkey="b")
    with pytest.raises(lib.PileError):
        lib.create_pile(conn, "Beach")
    with pytest.raises(lib.PileError):
        lib.update_pile(conn, system(conn, "never")["id"], hotkey="n")


def test_delete_pile_returns_photos_to_queue(conn):
    pile = lib.create_pile(conn, "Temp")
    first = lib.queue(conn, lib.QueueFilter())["photos"][0]["id"]
    lib.move(conn, first, pile["id"])
    lib.delete_pile(conn, pile["id"])
    assert lib.queue(conn, lib.QueueFilter())["total"] == 8
    with pytest.raises(lib.PileError):
        lib.delete_pile(conn, system(conn, "later")["id"])


def test_reingest_keeps_placements(conn, takeout):
    pile = lib.create_pile(conn, "Keep")
    first = lib.queue(conn, lib.QueueFilter())["photos"][0]["id"]
    lib.move(conn, first, pile["id"])
    added, updated = lib.upsert_items(conn, scan([takeout / "takeout-1", takeout / "takeout-2"]))
    assert (added, updated) == (0, 8)
    assert lib.queue(conn, lib.QueueFilter())["total"] == 7
