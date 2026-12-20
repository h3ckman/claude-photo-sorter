# Spec: sort a Photos library into albums

## Goal

Sort a macOS Photos library without exporting it, so iCloud Photos picks the result up. Photos are added to albums inside one "Photo Sorter" folder in Photos. The tool never changes, moves, downloads or deletes a photo.

## Interface

| Step | Command | Touches Photos? |
|---|---|---|
| Report | `scripts/photos_report.py [--library PATH] [--json]` | Reads only |
| Scan | `scripts/scan_photos.py [--library PATH] [--limit N]` | Reads only |
| Label | `scripts/label_claude.py` (as before; Photos' own analysis decides first) | No |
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

## Album names (`scripts/album_names.py`)

Photos gives an album only a name: its scripting has no date field. So dated albums carry the date at the start of the name, and sorting by name puts them in date order. Names stay under 32 characters; the subject gets shortened, never the date.

```
Photo Sorter/
  Selfies, Food & drinks, ...      categories: not dated
  People/   2023 Katie, 2024 Katie, 2024 Katie & Suzy     a year per album, to watch kids grow up
  Trips/    2024-07 Italy                                 the month the trip started
  Holidays/ 2025 Christmas
  Events/   2024-05 Birthday                              a month, since events repeat in a year
  Seasons/  2024 Summer, 2024-25 Winter                   winter spans New Year
```

Dates come from when the photo was taken, in its local time. For groups of 2 or 3 people the name uses their first names joined by "&"; for more, "Katie, Suzy +3". The subfolders are planned, not built yet: the gateway still writes one level, and nested folders will use the same find-or-create-only rule.

## Non-goals

- Removing items from albums, or deleting albums, folders or photos. Undo means deleting the "Photo Sorter" folder in Photos by hand.
- Keywords and other metadata, acting on duplicates, downloading originals from iCloud, shared albums, Windows and Linux.
