# Vocabulary

- **Snapshot**: the extracted Google Takeout export(s) being sorted. Read-only; never modified.
- **Item**: one distinct photo or video in the Snapshot, deduplicated by content. One Item can
  appear in several Takeout folders (its year folder plus each album). Stored in `photos`.
- **Sidecar**: the JSON file Takeout writes next to an Item. It holds the taken time, named People,
  and the original filename (`title`). Matched by `title`, never by filename alone.
- **Album**: a Google Photos album the Item already belonged to, inferred from Takeout's folder
  layout. Only used for filtering; never changed.
- **Person**: a named face group from Google Photos, read from the Sidecar's `people`. Unnamed
  face groups aren't exported by Takeout, so they can't be filtered on.
- **Edited version**: `NAME-edited.ext`, folded into its original Item. Shown and exported in
  place of the original.
- **Motion clip**: the video half of a Live Photo, matched by having the same name as a still and
  no Sidecar of its own. Folded into the still and exported with it.
- **Queue**: Items matching the current filter that aren't on any Pile, oldest first.
- **Pile**: a destination. *Album piles* are the user's own and are what `export` writes.
  There are two system piles:
  - **Pass for now** (`later`): out of the Queue until the user filters with "include passed".
    Passed Items then come after everything else in the Queue.
  - **Never show again** (`never`): permanently out of the Queue unless taken back off.
- **Placement**: an Item sitting on a Pile. Each Item has at most one.
- **Move**: one change of Placement, logged in `moves` so Undo can step back through them.
