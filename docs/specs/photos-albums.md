# Spec: sort a Photos library into albums

## Goal

Sort a macOS Photos library without exporting it, so iCloud Photos picks the result up. Photos are added to albums and folders at the top level of Photos, in a fixed layout (below). Your own albums can be adopted into that layout by renaming them, after you approve each rename. The tool never changes, moves, downloads or deletes a photo, and never removes anything from an album.

## Interface

| Step | Command | Touches Photos? |
|---|---|---|
| Report | `scripts/photos_report.py [--library PATH] [--json]` | Reads only |
| Scan | `scripts/scan_photos.py [--library PATH] [--limit N]` | Reads only |
| Label | `scripts/label_claude.py` (Photos' own analysis decides first, and its data goes to Claude as hints) | No |
| Your albums | `scripts/propose_albums.py` (one Claude call: which of your albums fit the layout, and their new names) | No |
| Plan | `scripts/apply_albums.py` (a dry run: writes `work/album-plan.json`) | No |
| Apply | `scripts/apply_albums.py --apply` | Creates folders and albums, adds items, renames the albums you approved |
| Undo renames | `scripts/apply_albums.py --undo-renames` | Renames adopted albums back, from the journal |
| Look | `scripts/photos_tree.py [--albums]` (asks the Photos app: folders, subfolders, album counts) | Reads only |

With no `--library`, the scan uses the library in `~/Pictures`. When there are several, it asks which (numbered, the System Photo Library first, anything named "backup" last and marked); with nobody at the keyboard (the dashboard), it uses the System Photo Library, the only one that syncs with iCloud. Steps that talk to Photos (`--apply`, `--undo-renames`) first make sure Photos is open on the planned library: they open it, or quit Photos and reopen it on that library, and wait until it answers (`scripts/photos_app.py`).

In the dashboard: **Use my Photos library**, then **Start sorting** (scan, label, your albums, plan), then review the albums, renames and the drag checklist, then **Create albums in Photos**.

## The layout

The folder list is `categories-photos.json` (version 2, `schemas/categories-photos.v2.schema.json`). Each entry is one album, or one family of dated albums:

| Field | Meaning |
|---|---|
| `key`, `label`, `emoji`, `rule` | As in folder mode. `rule` is what Claude reads. |
| `kind` | `photo`, `video` or `any`. Photos mode uses `any` almost everywhere: videos go in the same albums as photos. |
| `folder` | The top-level Photos folder the album goes in. No `folder`: the album sits at the top level. |
| `dated` | `trip`: one album per trip, named `YYYY-MM Place`. `year`: one album per year, named `YYYY Label`. No `dated`: one album for all years. |
| `view` | Photos already shows these items in a view of its own (Selfies, Screenshots, Documents, ...), so they get no album. |
| `from_photos` | Decided from Photos' data only (trips); Claude never picks it. |
| `other` | The folder's fallback: small albums in the same folder fold into it. |
| `best_of` | `false`: never picked for a Best of album (documents, screenshots, memes). |

The list is in priority order. Each item gets one album (Best of aside): its label, except that an item on a Photos trip goes to that trip's album when its label comes after `trips` in the list. So a birthday at the beach stays in Birthdays, and a beach day on a trip goes to the trip.

Folders: Trips, Everyday (one album per year, the catch-all), Celebrations, Life events, Kids & school, Sports, Outings, Home, Family, Best of. Two albums sit at the top level: Funny & memes, Ideas & wish lists.

### Naming

- Dated albums start with the date, so sorting by name sorts by date: `2024-10 Disney World`, `2024 Everyday`, `2024 Best of`.
- Names never change from year to year, stay under 32 characters, and have no emoji.
- Two trips to the same place in the same month: the second gets ` 2`.

### Trips

Photos marks items that are part of a trip but doesn't say which trip. The scan groups trip items by time: a gap of more than 2 days starts a new trip. A trip is named after its most common Photos place title (the moment title), and dated by its first item. Trips with fewer than 10 scanned items go to that year's Everyday album. Trips are worked out from the whole library, even when only a sample is scanned.

### Small albums

On a full scan, an album with fewer than 25 items folds into its folder's `other` album (for example Winter sports into Other sports). Folders without an `other` keep their small albums. A sample scan (`--limit`) never folds, so the trial shows every album.

### Best of

One `YYYY Best of` album per year in the Best of folder, an addition to the item's own album:

1. Every favorite (heart) from that year, best Photos quality score first, up to 100.
2. If that's under 60, the highest-scored other photos fill it up to 60, at most 3 from any one day.

Items whose category has `best_of: false` are never picked.

### Your existing albums

The scan lists your albums with osxphotos (`work/existing-albums.json`): name, folder, item count, dates and members. Shared albums and smart albums aren't listed. `propose_albums.py` asks Claude, in one call, for each album:

- `adopt`: it fits a layout album. It's renamed to the layout name (for example `Disney 2019` to `2019-10 Disney World`), the plan adds new items to it instead of making a twin, and it's listed in the drag checklist with its target folder.
- `keep`: it's left exactly as it is.

The proposals are saved in `work/album-renames.json` (`schemas/album-renames.v1.schema.json`). Edit that file to change one. Items already in an adopted album get no second album.

**Photos can't move an album into a folder through its scripting** (photoscript's move deletes and recreates the album), so the tool never moves albums. The plan lists each adopted album with its target folder, and you drag it there in the Photos sidebar.

## Data

- `dashboard/data/inventory.json`: the same records as folder mode. `path` is the largest local preview, and there are these optional fields:
  - `uuid`: Photos' ID for the item
  - `origin: "photos"`
  - `photos`: facts from Photos (`selfie`, `screenshot`, `screen_recording`, `pets`, `document_types`, `id_document_types`, `labels`, `caption`, `persons`, `holidays`, `events`, `activities`, `favorite`, `score`)
  - `trip`: the trip ID from `photos-source.json`, when the item is on a trip
  - `hints`: one line of those facts, for Claude

  Readers treat a record without `origin` as folder mode.
- `dashboard/data/photos-source.json`: the library path, the skipped counts and the trips (`id`, `start`, `end`, `place`, `count`).
- `work/labels/photos_rules.json`: `{id: key}` for the items Photos' analysis decided. It's written at label time, so it always follows the current folders.
- `work/existing-albums.json`, `work/album-renames.json`: your albums and Claude's proposals for them.
- `work/album-plan.json`: see `schemas/album-plan.v2.schema.json`.
- `work/album-journal.jsonl`: one line per event. See `schemas/album-journal.v2.schema.json`. It is append-only and never cleared by the tool.

Every file has a `"version"`. Changes are additive. A breaking change gets a new version, and readers keep accepting the older one:

- `categories-photos.json` version 1 was a plain list.
- Plan and journal version 1 had one `folder` for everything.

## Safety rules (each one is tested)

1. **Reads** go through `scripts/photos_library.py` only, which uses osxphotos `PhotosDB` on a temporary snapshot of the library's databases.
2. **Writes to Photos** go through `scripts/photos_gateway.py` only. It allows five things:
   - find or create a top-level folder, or a folder one level inside one
   - find or create an album at the top level or in such a folder
   - list an album's items
   - add items to an album
   - rename an album, only when its current name is the expected one

   It has no remove, delete, move, import, metadata edit or download.
3. **File writes** go through `common.save` and `common.append_line`, plus the copy in `apply.py`. All of them refuse any path inside a `.photoslibrary`.
4. **Before any change,** the tool checks all of these, and aborts with nothing written if one fails:
   - Photos has the planned library open.
   - 20 sampled planned items exist in it.
   - Every folder and album the plan calls *new* either doesn't exist yet or was created by this tool, according to the journal.
   - Every album the plan calls *existing* still exists.

   If one of these checks fails, Photos changed since the plan was made, and the fix is to make the plan again.
5. **Existing albums** get items added only when the plan lists them, after you reviewed it. A rename happens only for an album in the plan's `renames`, and only if its name is still the old one. Each rename is journaled with both names, so `--undo-renames` can put them back.
6. **After a run** (finished or stopped), `--apply` prints the folder tree Photos shows and names every folder that was there when the run started but is gone now, so a change made in Photos during the run is caught at once.
7. **Adds** go 10 items per call. The tool reads each album's current members first and adds only what's missing, logs every batch, and stops at the first error.
8. **Skipped:** hidden items, shared-album or unsaved shared items, and items without a local preview. Each skip is counted and shown.
9. **Undo** is a list instead of one folder:
   - The journal records every folder and album the tool created and every rename.
   - `--undo-renames` reverses the renames.
   - Folders and albums the tool created are deleted by hand in Photos, from the list the dashboard shows. That removes albums only, never photos.

## Examples

```
$ python scripts/apply_albums.py
Plan for /Users/me/Pictures/Photos Library.photoslibrary (dry run, nothing changed)
  Trips/2024-10 Disney World               312  new
  Celebrations/Birthdays                   424  new
  Everyday/2024 Everyday                  1980  new
  Best of/2024 Best of                      60  new
Rename 1 of your albums:
  "Disney 2019" -> "2019-10 Disney World", then drag it into Trips
Run again with --apply to make these changes in Photos.
```

## What becomes an album

Photos already has views that fill themselves: People & Pets, Selfies, Screenshots, Screen Recordings, Trips, Memories, Places, Documents, Receipts, Handwriting, Illustrations, QR codes and more. The sorter doesn't rebuild them as albums. Photos' own data (people, pets, trips, holidays, events, activities, moments, captions, labels, favorites, quality scores) is input only: it sorts the obvious items for free and gives Claude hints for the rest.

Dated trip albums are the one deliberate overlap. They're made from Photos' trip data, but they're lasting albums with the date in the name, which Photos' Trips view doesn't give you.

## Non-goals

- Removing items from albums, deleting albums, folders or photos, moving albums between folders.
- Keywords and other metadata, acting on duplicates, downloading originals from iCloud, shared albums, Windows and Linux.
