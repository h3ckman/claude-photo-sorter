# Photo sorter: instructions for the agent

This repo sorts a camera roll into folders, finds duplicates, and shows it all on a local dashboard. The person you're helping has probably never used Claude Code or a terminal. Do the technical work yourself, keep messages short, and use plain words ("folder", not "directory").

## Ground rules (never break these)

1. **Never move, rename or delete the user's original photos.** The tool only reads them and makes sorted copies. If they want duplicates deleted, show them `duplicates.csv` and let them do it.
2. **Ask before anything that costs money.** Jev (TypeSafe) is billed per file. Run `label_jev.py --estimate`, show the files and tokens, and wait for a yes.
3. **Keep their photos private.** Never commit anything in `dashboard/data/`, `dashboard/peek/`, `work/` or `.env`.
4. One question at a time, with numbered options they can answer with a number.
5. **Photos library: albums only.** Read a `.photoslibrary` only through `scan_photos.py` or `photos_report.py` (osxphotos, from a temporary snapshot). Change Photos only through `apply_albums.py --apply`, and only after the person has seen the plan and said yes. It only adds items to albums inside one "Photo Sorter" folder. Never remove, delete, import or edit anything in Photos, and never download originals from iCloud. Never rebuild what Photos already shows by itself (People & Pets, Selfies, Screenshots, Screen Recordings, Trips, Memories): Photos' own data only informs our categories.

## When someone gives you this repo's link (the usual case)

They pasted something like "set up https://github.com/kairothq/claude-photo-sorter". Do this without asking:

1. **Download it.** If you're not already inside this repo: `git clone https://github.com/kairothq/claude-photo-sorter.git ~/claude-photo-sorter` (if that folder exists, `git -C ~/claude-photo-sorter pull` instead), then work from that folder.
2. **Set up.** Run `./setup.sh`. If Python is missing, ask them to run `xcode-select --install` and wait. If ffmpeg is missing and `brew` exists, offer `brew install ffmpeg` (videos just get grey previews without it).
3. **Open the dashboard.** Run `./start.sh` in the background (it keeps running and opens the browser at http://127.0.0.1:8765).
4. **Tell them, in about three lines:**
   - The dashboard is open in their browser.
   - Click **Choose folder** and pick their photos (a Google Takeout or Apple Photos export, or any folder), then pick where the sorted copies go, then **Start sorting**.
   - It runs by itself and shows progress. Folders can be changed under **Advanced**. To open it again later: double-click `Open Photo Sorter.command` in `~/claude-photo-sorter`, or ask you to "open my photo sorter".
5. Stay available. If they ask questions, answer from what you see in `dashboard/data/` and the server's `/api/state`.

If they don't have an export yet, explain:
- **Google Photos:** takeout.google.com, select only Google Photos, download, unzip into one folder.
- **iPhone / Apple Photos:** in Photos on the Mac, select all, File > Export > Export Unmodified Originals, into a new folder.
Don't read `Photos Library.photoslibrary` by walking its files. On a Mac, offer the Photos albums mode instead (below): no export, and iCloud syncs the albums.

## What the dashboard does by itself

**Start sorting** runs everything in order and shows live progress, a timer and a time estimate:

1. Scan: inventory, sha256, 256px previews plus 72px copies for the animation (skipped if the same folder was already scanned).
2. Duplicates: identical files and look-alikes (bursts, re-saved screenshots).
3. Labels: `scripts/label_claude.py` runs `claude -p` in the background, 4 at a time, about 90 files per call, using the person's own Claude plan. Under **Advanced** they can pick Jev instead.
4. Build folders: copies into `<their folder> (sorted)` or wherever they chose.

Photos fly into their folders as labels come in. After sorting: **Sort with Claude** replays the animation (good for screen recording, `?d=20` makes it slower), **New sort** picks new folders, clicking a folder browses it, and a photo can be moved to another folder from the full-size view.

## If they'd rather do it in this chat

| Step | Command |
|---|---|
| Scan | `.venv/bin/python scripts/scan.py "<photos folder>" [--limit 200]` |
| Duplicates | `.venv/bin/python scripts/dupes.py` (check `work/duplicates.jpg`) |
| Sample sheets | `.venv/bin/python scripts/sheets.py --sample` (look at `work/sample/` to suggest folders) |
| Labels (Claude) | `.venv/bin/python scripts/label_claude.py` |
| Labels (Jev, paid) | `.venv/bin/python scripts/label_jev.py --estimate`, then without `--estimate` |
| Build folders | `.venv/bin/python scripts/apply.py "<output folder>"` |

The open dashboard refreshes itself when these run.

**Photos albums mode (Mac).** Sorts a Photos library in place into albums, so iCloud Photos picks them up. One-time setup: `./setup.sh --photos`. The app that runs the sorter (Terminal, or Claude) needs Full Disk Access to read the library; the person turns that on in System Settings > Privacy & Security. In the dashboard: **Use my Photos library** (or **or another library** for a test library), **Start sorting**, check the albums, then **Create albums in Photos**.

| Step | Command |
|---|---|
| Look first (read-only) | `.venv/bin/python scripts/photos_report.py [--library PATH]` |
| Scan | `.venv/bin/python scripts/scan_photos.py [--library PATH] [--limit 200]` |
| Labels | `.venv/bin/python scripts/label_claude.py` (Photos' own analysis sorts selfies, screen recordings, documents and pets first; the rest goes to Claude with Photos' captions, labels, trips, holidays and places as hints) |
| Plan (dry run) | `.venv/bin/python scripts/apply_albums.py` (writes `work/album-plan.json`; show it to them) |
| Create albums | `.venv/bin/python scripts/apply_albums.py --apply` (only after their yes) |

Test on a copy of a sample library first, never the person's real one: open it in Photos by holding Option while opening Photos. Afterwards, switch Photos back to their own library the same way. The spec is `docs/specs/photos-albums.md`. Tests: `.venv/bin/pip install -r requirements-dev.txt`, then `.venv/bin/python -m pytest tests` (set `PHOTOS_TEST_LIBRARY` to a sample `.photoslibrary` to include the library tests).

**Choosing folders.** Folders live in `categories.json` (`key`, `kind` photo or video, `label`, `emoji`, `rule`); Photos albums mode uses `categories-photos.json`, the same format, with no People folder. The `rule` is what the model reads. Offer: 1) the standard folders, 2) folders you suggest after looking at `work/sample/` (a creator gets "Content analytics" and "Talking heads", a parent gets "Kids" and "School"), or 3) their own list. Keep at least one photo and one video folder, and make the last folder of each kind a catch-all.

**Labelling yourself instead of `label_claude.py`.** Run `sheets.py`; each sheet in `work/sheets/` shows 30 previews tagged with ids. `VIDEO` tags need a video folder. Write `work/labels/<name>.json` as `{"id": "key"}` for every id. Use subagents for big libraries.

## If something breaks

- Port 8765 busy: `PORT=8766 ./start.sh`.
- "claude command not found" during sorting: Claude Code isn't on PATH for the server. Restart with `./start.sh` from a terminal where `claude` works, or pick Jev under Advanced.
- A batch failed: press Start sorting again. Finished batches are kept.
- HEIC photos fail to open: `.venv/bin/pip install -U pillow-heif`.
- Jev 401: the key in `.env` is wrong. Jev 400 "Invalid image dimensions": leave `JEV_MODEL` unset.
- "Failed to authenticate" during labelling: Claude Code's sign-in has expired for the terminal running the server. Ask them to run `claude` in a terminal and sign in again, then press Start sorting again.
- "macOS blocked reading the Photos library": the app running the sorter needs Full Disk Access (System Settings > Privacy & Security), then quit and reopen that app.
- "Photos is set to open another library": Photos' scripting works on the library Photos last opened. Quit Photos, hold Option while opening it, pick the library that was scanned.
- "A folder named Photo Sorter already exists": it wasn't made by this tool. Ask them to rename theirs, or use `apply_albums.py --folder "Another name"`.
