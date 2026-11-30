# 1. Sort a Takeout snapshot, not the live Google Photos library

Date: 2026-11-30. Status: accepted.

## Context

Since 2025-03-31 the Google Photos Library API can only read and manage media and albums
**created by the calling app**. The scopes for reading a whole library were removed.

- Existing photos can be reached only through the Picker API, where the user picks photos in
  Google's own picker screen, one session at a time.
- An app can add only its own uploads to only its own albums. Existing albums can't be changed.
- Face groups were never exposed by the API. Date and album search over the library went away
  with the read scopes.

Sources: https://developers.google.com/photos/support/updates,
https://developers.google.com/photos/library/guides/list

## Decision

Work from a Google Takeout export. It includes every original, the album folder structure, and a
per-photo JSON sidecar with the taken time and named People. Sorting happens locally in SQLite.
The output is folders, one per Pile.

## Consequences

- Filtering by date, Album and Person works fully offline and fast.
- The live library isn't changed. Photos taken after the export need a new Takeout export and
  re-ingest (Placements survive, keyed by content).
- Getting piles back into Google Photos as albums would need a separate upload step, using the
  `photoslibrary.appendonly` scope to create app-owned albums from re-uploaded copies. Those
  copies count against storage.
- Alternatives rejected: driving the Picker API (no filtering by us, only copies can become
  albums); automating photos.google.com in a browser (breaks easily, likely against Google's
  terms); moving the library to self-hosted Immich (a fuller API, but means leaving Google Photos).
