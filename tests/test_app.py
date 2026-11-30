import os

from fastapi.testclient import TestClient

from photo_sorter import library as lib
from photo_sorter.export import export_piles
from photo_sorter.server import create_app
from photo_sorter.takeout import scan


def test_sort_through_api_then_export(takeout, tmp_path):
    db = tmp_path / "lib.db"
    lib.upsert_items(lib.connect(db), scan([takeout / "takeout-1", takeout / "takeout-2"]))
    client = TestClient(create_app(db, tmp_path / "cache"))

    assert client.get("/").status_code == 200
    queue = client.get("/api/queue").json()
    first, second = queue["photos"][0], queue["photos"][1]

    preview = client.get(f"/api/photos/{first['id']}/preview?size=thumb")
    assert preview.status_code == 200 and preview.headers["content-type"] == "image/jpeg"

    pile = client.post("/api/piles", json={"name": "Summer"}).json()["pile"]
    assert client.post("/api/piles", json={"name": "Summer"}).status_code == 400
    state = client.post("/api/move", json={"photo_id": first["id"], "pile_id": pile["id"]}).json()
    summer = next(p for p in state["piles"] if p["id"] == pile["id"])
    assert summer["count"] == 1 and summer["top"] == [first["id"]]

    client.post("/api/move", json={"photo_id": second["id"], "pile_id": pile["id"]})
    undone = client.post("/api/undo").json()
    assert undone["photo"]["id"] == second["id"] and undone["photo"]["pile_kind"] is None

    params = {"person": "Alice"}
    assert [p["filename"] for p in client.get("/api/queue", params=params).json()["photos"]] == ["IMG_0002(1).jpg"]

    out = tmp_path / "out"
    counts = export_piles(lib.connect(db), out)
    assert counts == {"Summer": 1}
    exported = out / "Summer" / "IMG_0001.jpg"
    assert exported.exists() and os.stat(exported).st_nlink >= 2
    assert export_piles(lib.connect(db), out) == {"Summer": 1}
    assert len(list((out / "Summer").iterdir())) == 1
