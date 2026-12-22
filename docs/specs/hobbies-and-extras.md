# Spec: hobby albums, extra albums and one level of subfolders

Builds on `photos-albums.md`. Status: built 2026-12-22; subfolders confirmed on the test library (`tests/manual/probe_album_folders.py`, steps L and M).

## Goal

1. Best of gets a subfolder per year: `Best of › 2024 › 2024 Best of`. You add your own albums next to it (for example favorites per person, made from your own smart albums).
2. A **Hobbies** folder, with **Video games** inside it holding one album per game.
3. An item may be in more than one album: its one **main** album (as today) plus any number of **extra** albums (hobbies, games, a few Sports albums).
4. Find the extras without re-sorting the library: every item keeps the main album it already has.

## Layout

```
Best of/            2024/  2024 Best of            (one subfolder per year)
Hobbies/            3D printing & design, Models & miniatures, Cosplay, Building & making,
                    Retro consoles & mods, Software & tech, PC builds & home network,
                    Collectibles, Pokémon cards, Lightsabers & Star Wars props,
                    Board games & tabletop, Knives & EDC, Cycling, Longboarding, Skiing
Hobbies/Video games/  one album per game (for example "Pokémon GO"), plus "Other games"
Sports/             (existing) + Shooting sports, Fantasy football
```

Every new album is an **extra**. Skiing is in Hobbies and also stays in Sports › Winter sports (that one is a main album). Where hobby and home work meet: house and yard work stays Home › Projects & repairs (main); making a thing for its own sake is Hobbies › Building & making (extra). A photo can be in both, and in several hobby albums at once: printing armor parts is 3D printing, painting them is Building & making, wearing them is Cosplay.

The list came from three discovery passes (`scripts/discover.py hobbies`, 7,000 items, $1.83); `discover-topics.json` holds it.

## Categories file, version 3

`categories-photos.json` becomes version 3 (`schemas/categories-photos.v3.schema.json`). Versions 1 and 2 stay readable. Changes:

- A new `extras` list, next to `categories`. Keeping extras in their own list means main labelling, catch-alls and folding never see them. Each extra has `key`, `label`, `emoji`, `rule` and `folder`, and for video games also:
  - `by: "title"`, `min`, `other_label`: one album per title Claude reads; titles with fewer than `min` items (10) go to `other_label` ("Other games").
- An extra's `folder` may be `Top/Sub`, one level down at most (`Hobbies/Video games`).
- `best_of.year_folders: true`: each `YYYY Best of` album goes in a `Best of/YYYY` subfolder.

## Finding the extras: `scripts/label_extras.py`

- Leaves `work/labels/` alone: main albums don't change, so no item lands in two main albums.
- Looks at every scanned item, screenshots included (a game screenshot goes to its game album; it isn't rebuilding Photos' Screenshots view, which stays as it is).
- Asks Claude only: which extra albums fit this item (often none), and for a game, its title.
- Writes `work/extras/answers/call_NNNN.json`: `{id: {"extras": [key, ...], "game": "Title" or null}}` (`schemas/extras.v1.schema.json`). Resumes where it stopped, like `label_claude.py`.
- **Cheap by design:** small tiles, several sheets per call, and Claude lists only the tiles that fit an extra. `--calibrate` runs the same 300 items at three settings (64 tiles x 5 sheets a call, 49 x 4, 30 x 3), and prints tokens, cost, the whole-library estimate and how often each agrees with the largest tiles. You pick the setting before the full run (`--size`, `--sheets`); a run resumes where it stopped, and refuses to mix settings unless you pass `--restart`. Discovery cost about $0.00026 per item; the main labelling pass cost $0.0018.
- **Second look at game titles.** Calibration on 300 items (2026-12-22) showed small tiles find hobbies about as well as large ones (97% agreement) but misread or miss about a third of game titles. So after the extras pass, every item marked as a game gets a title-only look with large tiles (30 a sheet, 3 sheets a call): `work/extras/titles/call_NNNN.json`, `{id: title or null}`, which wins over the first guess. `--no-titles` skips it.
- Game titles go through `work/game-titles.json` (`{"aliases": {"Zelda TOTK": "The Legend of Zelda: Tears of the Kingdom"}}`), which you can edit to merge spellings before the plan. Album names are cut to 31 characters at a word.

## Plan and apply

- Plan version 3 (`schemas/album-plan.v3.schema.json`): an album's `folder` may be `Top/Sub`; extra albums carry `extra: true`; a `retire` list names albums the tool made earlier that the layout no longer uses (the 20 old `Best of/YYYY Best of` albums). The tool never deletes: `--apply` ends by listing those still in Photos, and you delete them by hand. An older plan is refused: make it again.
- Main albums work as today. Extra albums add every item that has that extra, whatever its main album.
- An item in one of your own albums still gets its extras.
- Journal stays version 2: `folder` values may now hold `Top/Sub` (an additive change).
- A new scan that numbers items differently clears the extras too, like the main labels.

## Gateway and safety

- New in `photos_gateway.py`: find or create a folder **inside a top-level folder** (one level down only), and make albums inside it. Both go through plain AppleScript handlers like `MAKE_ALBUM_IN_FOLDER`, because photoscript misplaces things made in a folder created moments before. A test probe on the test library confirms where subfolders and their albums land before any real run.
- After each folder or album is made, the tool checks it sits where it was asked for and stops otherwise (as today).
- The safety tests allow the new handler and check that its script can only make a folder.
- CLAUDE.md rule 5 changes from "create top-level folders and albums" to "create top-level folders, folders one level inside them, and albums".

## Examples

```
$ python scripts/label_extras.py --calibrate
  64 tiles x 4 sheets:  300 items, 41,200 tokens, $0.07   (agrees with the largest setting on 96%)
  30 tiles x 3 sheets:  300 items, 118,000 tokens, $0.19
$ python scripts/apply_albums.py
  Best of/2024/2024 Best of                 100  new
  Hobbies/3D printing & design              412  new extra
  Hobbies/Video games/Pokémon GO           1650  new extra
  Hobbies/Video games/Other games            85  new extra
Made by an earlier run and no longer in the layout (made by an earlier run, no longer in the layout): Best of/2024 Best of, ...
```

## Order of work

1. Test probe: subfolders and albums in them, on the test library.
2. Gateway, safety tests, CLAUDE.md rule.
3. Categories v3, schemas and examples, `album_layout`/`apply_albums` for subfolders, extras, titles and the retire list.
4. `label_extras.py` with `--calibrate`; tests with a fake Claude.
5. Test library run end to end, then calibration on your library (your yes; cents), then the full extras pass (your yes, with the measured cost), then the plan and apply (your yes).

## Non-goals

- Smart albums, favorites per person (you make those).
- Re-sorting main albums, or removing items from albums the tool already filled.
- Moving or deleting the old Best of albums (you do that by hand from the retire list).
- Folders more than one level deep.
