# photo-sorter

Sort a Google Photos library into piles, one keypress per photo, like dealing prints onto a table.
Works on a **Google Takeout snapshot**, not the live library. See
`docs/adr/0001-takeout-snapshot.md` for why. Vocabulary is in `CONTEXT.md`.

## Setup

Uses the `~/work` venv:

```sh
uv pip install --python ~/work/bin/python -e '.[test]'
```

## Workflow

1. **Export.** At takeout.google.com, select only Google Photos and export as .zip (or .tgz).
   Large libraries arrive as several archives. Extract them all, each into its own folder.
2. **Ingest** every extracted folder in one command. A photo's JSON sidecar can be in a different
   archive than the photo:
   ```sh
   photo-sorter ingest ~/Downloads/takeout-1 ~/Downloads/takeout-2 ...
   ```
   Re-running (for example after a newer export) adds new photos and keeps all sorting.
3. **Sort:**
   ```sh
   photo-sorter serve          # http://127.0.0.1:8765/
   ```
4. **Export piles** to folders (hardlinks, so no extra disk space; `--copy` across drives):
   ```sh
   photo-sorter export ~/Pictures/sorted
   ```

The catalog lives in `data/library.db` and previews are cached in `data/previews/`. Pass `--db`
and `--cache` to change either location. To try it without a real export:

```sh
~/work/bin/python scripts/make_demo_takeout.py data/demo-takeout
photo-sorter ingest data/demo-takeout --db data/demo.db
photo-sorter serve --db data/demo.db --cache data/demo-previews
```

## Keys

| Key | Action |
|---|---|
| `a`–`z`, `0`–`9` | Throw the photo on the pile with that key |
| `Space` | Pass for now (hidden until you filter with "include photos I passed on") |
| `Backspace` | Never show again |
| `+` | New pile, putting the current photo on it |
| `Ctrl+Z` | Undo (repeatable) |
| `/` | Filter: date range, people, existing albums, photos/videos |

Click a pile to throw the photo on it. Click its label to look through the pile, rename it, change
its key, delete it, or take photos back off it.

## Tests

```sh
~/work/bin/python -m pytest
```

`tests/conftest.py` builds a synthetic export with the Takeout quirks the reader handles.

## Not built yet

- Uploading piles to Google Photos as new albums. This is possible with the `photoslibrary.appendonly`
  scope, but it uploads copies (see the ADR).
- Putting one photo on several piles. Right now a photo sits on one pile at a time.
