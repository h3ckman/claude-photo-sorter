# Spec: sort a Photos library into albums

## Goal

Sort a macOS Photos library without exporting it, so iCloud Photos picks the result up. Photos are added to albums inside one "Photo Sorter" folder in Photos. The tool never changes, moves, downloads or deletes a photo.

## Interface

| Step | Command | Touches Photos? |
|---|---|---|
| Report | `scripts/photos_report.py [--library PATH] [--json]` | Reads only |
| Scan | `scripts/scan_photos.py [--library PATH] [--limit N]` | Reads only |
| Label | `scripts/label_claude.py` (as before; Photos' own analysis decides first, and its data goes to Claude as hints) | No |
| Plan | `scripts/apply_albums.py` (a dry run: writes `work/album-plan.json`) | No |
| Apply | `scripts/apply_albums.py --apply` | Adds to albums in the "Photo Sorter" folder |

With no `--library`, the System Photo Library is used. It's the only library that syncs with iCloud.

In the dashboard: **Use my Photos library**, then **Start sorting** (scan, label, plan), then review the albums, then **Create albums in Photos**.

## Data

- `dashboard/data/inventory.json`: the same records as folder mode. `path` is the largest local preview, and there are these optional fields:
  - `uuid`: Photos' ID for the item
  - `origin: "photos"`
  - `photos`: facts from Photos (`selfie`, `screenshot`, `screen_recording`, `pets`, `document_types`, `id_document_types`, `labels`, `caption`, `persons`)
  - `hints`: one line of those facts, for Claude

  Readers treat a record without `origin` as folder mode.
- `dashboard/data/photos-source.json`: the library path, the folder name and the skipped counts.
- `work/labels/photos_rules.json`: `{id: key}` for the items Photos' analysis decided. It's written at label time, so it always follows the current folders.
- `work/album-plan.json`: see `schemas/album-plan.v1.schema.json`.
- `work/album-journal.jsonl`: one line per event. See `schemas/album-journal.v1.schema.json`. It is append-only and never cleared by the tool.

Every file has `"version": 1`. Changes are additive. A breaking change gets version 2, and readers keep accepting version 1.

## Safety rules (each one is tested)

1. **Reads** go through `scripts/photos_library.py` only, which uses osxphotos `PhotosDB` (read-only SQLite, or a temporary copy).
2. **Writes to Photos** go through `scripts/photos_gateway.py` only. It allows three things: find or create the folder, find or create an album in that folder, and add items. It has no remove, delete, import, metadata edit or download.
3. **File writes** go through `common.save` and `common.append_line`, plus the copy in `apply.py`. All of them refuse any path inside a `.photoslibrary`.
4. **Before any add,** the tool checks all of these, and aborts with nothing written if one fails:
   - the library Photos last opened is the planned library
   - 20 sampled planned items exist in it
   - the folder either doesn't exist yet or was created by this tool, according to the journal
5. **Adds** go 10 items per call. The tool reads each album's current members first and adds only what's missing, logs every batch, and stops at the first error.
6. **Skipped:** hidden items, shared-album or unsaved shared items, and items without a local preview. Each skip is counted and shown.

## Examples

```
$ python scripts/apply_albums.py
Plan for /Users/me/Pictures/Photos Library.photoslibrary -> folder "Photo Sorter" (dry run, nothing changed)
  Selfies                 412
  Food & drinks           230
  ...
Run again with --apply to add them to albums in Photos.
```

## What becomes an album

Photos already has views that fill themselves: People & Pets, Selfies, Screenshots, Screen Recordings, Trips, Memories, Places and more. The sorter never rebuilds them as albums. Photos' own data (people, pets, trips, holidays, events, activities, moments, captions, labels) is input only: it sorts the obvious items for free and gives Claude hints for the rest.

- Photos mode has its own folder list, `categories-photos.json` (folder mode keeps `categories.json`). It has no People & family folder: who is in a photo is Photos' People view, so Claude files photos of people by what's happening. Instead it adds Celebrations & holidays and Sports & games, which Photos has no lasting album for. Its last photo folder, Home & everyday, is the catch-all, so an item Claude couldn't label still lands in an album.
- Albums are made only for our categories that Photos has no view for: Celebrations & holidays, Sports & games, Food & drinks, Travel & nature, City & nights out, Documents & receipts, Memes & saved posts, Home & everyday, and the video categories except Screen recordings. Any category you add is always an album.
- Items whose category matches a Photos view (`photos_rules.PHOTOS_VIEWS`: Selfies, Pets & animals, Other screenshots, Screen recordings, and People & family if you add it back) get no album. The plan counts them in `left_to_photos`.
- Photos gives an album only a name (its scripting has no date field). None of these albums is tied to a time, so none is dated. If a time-bound album is ever added, its name starts with the date (`2024-07 …`), so sorting by name sorts by date.

## Non-goals

- Removing items from albums, or deleting albums, folders or photos. Undo means deleting the "Photo Sorter" folder in Photos by hand.
- Keywords and other metadata, acting on duplicates, downloading originals from iCloud, shared albums, Windows and Linux.
