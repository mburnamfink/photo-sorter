from photo_sorter.takeout import scan


def by_name(items):
    return {i.filename: i for i in items}


def test_dedupes_copies_and_collects_albums_and_people(takeout):
    items = by_name(scan([takeout / "takeout-1", takeout / "takeout-2"]))
    one = items["IMG_0001.jpg"]
    assert one.albums == {"Beach Trip"}
    assert one.people == {"Alice"}
    assert one.taken_at == 1590000000
    assert len(items) == 8


def test_duplicate_filename_matches_its_own_sidecar_across_zips(takeout):
    items = by_name(scan([takeout / "takeout-1", takeout / "takeout-2"]))
    assert items["IMG_0002.jpg"].people == {"Bob"}
    dup = items["IMG_0002(1).jpg"]
    assert dup.people == {"Alice", "Bob"}
    assert dup.taken_at == 1595000000


def test_live_photo_and_edited_fold_into_original(takeout):
    items = by_name(scan([takeout / "takeout-1"]))
    assert "IMG_0003.MP4" not in items
    assert items["IMG_0003.jpg"].motion_path.name == "IMG_0003.MP4"
    assert "IMG_0004-edited.jpg" not in items
    assert items["IMG_0004.jpg"].display_path.name == "IMG_0004-edited.jpg"


def test_truncated_filename_matches_by_title_prefix(takeout):
    items = by_name(scan([takeout / "takeout-1"]))
    item = items["a_really_long_original_filename_from_some_c.jpg"]
    assert item.has_sidecar and item.taken_at == 1594000000


def test_videos_and_sidecarless_files(takeout):
    items = by_name(scan([takeout / "takeout-1"]))
    assert items["VID_0006.mp4"].kind == "video"
    loose = items["scan_0007.png"]
    assert not loose.has_sidecar and loose.taken_at > 0
