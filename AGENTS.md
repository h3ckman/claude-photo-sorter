# Photo sorter: instructions for the agent

This repo sorts a camera roll into folders, finds duplicates, and shows it all on a local dashboard. The person you're helping has probably never used a coding agent or a terminal. Do the technical work yourself, keep messages short, and use plain words ("folder", not "directory").

## Ground rules (never break these)

1. **Never move, rename or delete the user's original photos.** The tool only reads them and makes sorted copies. If they want duplicates deleted, show them `duplicates.csv` and let them do it.
2. **Ask before anything that costs money.** Jev (TypeSafe) is billed per file. Run `label_jev.py --estimate`, show the files and tokens, and wait for a yes.
3. **Keep their photos private.** Never commit anything in `dashboard/data/`, `dashboard/peek/`, `work/` or `.env`.
4. One question at a time, with numbered options they can answer with a number.
5. **Photos library: albums only.**
   - **Reading:** read a `.photoslibrary` only through `scan_photos.py` or `photos_report.py` (osxphotos, from a temporary snapshot).
   - **Looking at Photos right now:** to see where folders and albums sit in the Photos app this minute (after a run, or when something looks off), use `scripts/photos_tree.py` (`--albums` lists names too) or a read-only AppleScript `get`, for example `osascript -e 'tell application "Photos" to get name of every folder'` or `osascript -e 'tell application "Photos" to get name of every folder of folder "Best of"'`. Only `get` and `count`: never `make`, `set`, `add`, `move`, `delete` or `import` this way. Run it yourself when your setup allows it (`docs/agent-permissions.md`); otherwise give the person the command to run in their terminal and read the result.
   - **Changing:** change Photos only through `apply_albums.py --apply`, and only after the person has seen the plan and said yes. It does only four things: create top-level folders, folders one level inside them, and albums; add items to albums; and rename the person's own albums that the plan lists, after checking each one still has its old name. Every change is journaled.
   - **Never:** remove, delete, move, import or edit anything in Photos, touch shared albums, or download originals from iCloud.
   - **Photos' own views:** never rebuild what Photos already shows by itself (People & Pets, Selfies, Screenshots, Screen Recordings, Documents, Memories). Photos' own data only informs our albums. Dated trip albums are the one deliberate exception, made from Photos' trip data.

## What you may run yourself

`docs/agent-permissions.md` sorts every command into groups and shows how to set your tool up for them:

- **Read-only, no cost** (`photos_tree.py`, which needs permission to control Photos; the plan dry run `apply_albums.py` with no flags): run them yourself when your tool lets them run outside its sandbox. Otherwise hand the person the exact command and read what it printed.
- **Reads the library** (`photos_report.py`, `scan_photos.py`): needs Full Disk Access. When only Terminal.app has it, the person runs these in Terminal.app (not in a coding app's terminal panel) and you read the results.
- **Changes Photos** (`apply_albums.py --apply` and `--undo-renames`): only after the person has seen the plan and said yes.
- **Costs money** (`label_claude.py`, `label_extras.py`, `discover.py`, `propose_albums.py`, `label_jev.py`): the person runs them in their own terminal, because they read the key in `.env`, which you must not read. Show the estimate and wait for a yes first.
- **`scan_photos.py`: ask first.** A rescan after new photos arrive renumbers items and clears the paid labels and extras.

Run commands from the repo folder exactly as written (no `cd ... &&` in front, no `| head` after), so your tool's approval rules match them.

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

**Photos albums mode (Mac).** Sorts a Photos library in place into albums, so iCloud Photos picks them up. One-time setup: `./setup.sh --photos`. The app that runs the sorter (Terminal, or the app your coding agent runs in) needs Full Disk Access to read the library; the person turns that on in System Settings > Privacy & Security. In the dashboard: **Use my Photos library** (or **or another library** for a test library), **Start sorting**, check the albums, then **Create albums in Photos**. Albums go at the top level of Photos in a fixed layout (Trips dated by month, Everyday and Best of by year, Celebrations, Life events, Kids & school, Sports, Outings, Home, Family). Photos can't move albums by script, so the person drags adopted albums into their folders from the plan's list.

| Step | Command |
|---|---|
| Look first (read-only) | `.venv/bin/python scripts/photos_report.py [--library PATH]` |
| Where things are in Photos now (read-only) | `.venv/bin/python scripts/photos_tree.py [--albums]` (asks the Photos app; Photos must be open) |
| Scan | `.venv/bin/python scripts/scan_photos.py [--library PATH] [--limit 200]` (ask first: a rescan after new photos clears the paid labels; with no `--library` it asks which library when there are several) |
| Labels | `.venv/bin/python scripts/label_claude.py` (Photos' own analysis sorts selfies, screen recordings, documents and pets first; the rest goes to Claude with Photos' captions, labels, trips, holidays and places as hints) |
| Extra albums (hobbies, games) | `.venv/bin/python scripts/label_extras.py --calibrate` (cents; show them the table and let them pick), then `.venv/bin/python scripts/label_extras.py --size small --sheets 5` with their pick (ask first: it costs money). Main albums don't change; an item can also go in extras. `work/game-titles.json` merges game title spellings |
| Find new kinds of albums | `.venv/bin/python scripts/discover.py hobbies` or `--ask "..."` (one cheap call on a sample; topics in `discover-topics.json`) |
| Their own albums | `.venv/bin/python scripts/propose_albums.py` (one Claude call; writes `work/album-renames.json`, which they can edit) |
| Plan (dry run) | `.venv/bin/python scripts/apply_albums.py` (writes `work/album-plan.json`; show them the albums, renames and drag list) |
| Create albums | `.venv/bin/python scripts/apply_albums.py --apply` (only after their yes). Tell them to leave the Photos sidebar alone until it says Done: moving or deleting folders mid-run breaks it. It ends by printing the folder tree and any folder that vanished during the run |
| Check the result | `.venv/bin/python scripts/photos_tree.py --albums`: compare with the plan, and before telling them it worked |
| Undo renames | `.venv/bin/python scripts/apply_albums.py --undo-renames` |

Test on a copy of a sample library first, never the person's real one: open it in Photos by holding Option while opening Photos. Afterwards, switch Photos back to their own library the same way. The spec is `docs/specs/photos-albums.md`. Tests: `.venv/bin/pip install -r requirements-dev.txt`, then `.venv/bin/python -m pytest tests` (set `PHOTOS_TEST_LIBRARY` to a sample `.photoslibrary` to include the library tests).

**Choosing folders.** Folders live in `categories.json` (`key`, `kind` photo or video, `label`, `emoji`, `rule`). Photos albums mode uses `categories-photos.json` (version 2: also `folder`, `dated`, `view`, `kind: "any"`, and a `best_of` block; see `docs/specs/photos-albums.md`). Its order is the priority order, and it has no People folder. The `rule` is what the model reads. Offer: 1) the standard folders, 2) folders you suggest after looking at `work/sample/` (a creator gets "Content analytics" and "Talking heads", a parent gets "Kids" and "School"), or 3) their own list. Keep at least one photo and one video folder, and make the last folder of each kind a catch-all.

**Labelling yourself instead of `label_claude.py`.** Run `sheets.py`; each sheet in `work/sheets/` shows 30 previews tagged with ids. `VIDEO` tags need a video folder. Write `work/labels/<name>.json` as `{"id": "key"}` for every id. Use subagents for big libraries.

## If something breaks

- Port 8765 busy: `PORT=8766 ./start.sh`.
- "claude command not found" during sorting: Claude Code isn't on PATH for the server. Restart with `./start.sh` from a terminal where `claude` works, or pick Jev under Advanced.
- A batch failed: press Start sorting again. Finished batches are kept.
- HEIC photos fail to open: `.venv/bin/pip install -U pillow-heif`.
- Jev 401: the key in `.env` is wrong. Jev 400 "Invalid image dimensions": leave `JEV_MODEL` unset.
- Labelling through an Azure Foundry (or other) deployment instead of their Claude plan: they put the settings in `.env` (never committed), for example `CLAUDE_CODE_USE_FOUNDRY=1`, `ANTHROPIC_FOUNDRY_RESOURCE=...`, `ANTHROPIC_FOUNDRY_API_KEY=...` and `CLAUDE_MODEL=<a model their deployment serves>`. Every `CLAUDE_CODE_*`, `ANTHROPIC_*` and `CLAUDE_MODEL` line is passed to the background `claude`. Effort is `--effort low` unless `.env` sets `SORTER_EFFORT` (low, medium, high, xhigh or max). That's paid per token: after a sample run, the log's "Claude usage" line gives the cost to scale up, and you ask before the full run. Let them type the key into `.env` themselves.
- "Failed to authenticate" during labelling: Claude Code's sign-in has expired for the terminal running the server. Ask them to run `claude` in a terminal and sign in again, then press Start sorting again.
- "macOS blocked reading the Photos library": the app running the sorter needs Full Disk Access (System Settings > Privacy & Security), then quit and reopen that app.
- Switching libraries: `apply_albums.py --apply` and `--undo-renames` open Photos on the scanned library by themselves (quitting it first if another library is open). If that times out ("Photos didn't open ..."), quit Photos, hold Option while opening it, and pick the library. To switch by hand, give them the commands: `osascript -e 'quit app "Photos"'`, then `open "<path to the .photoslibrary>"`.
- Which library: with no `--library`, `scan_photos.py` and `photos_report.py` use the one in `~/Pictures`, and ask which when there are several (the System Photo Library first, backups last and marked).
- "Photos changed since the plan was made": an album or folder appeared or disappeared after the plan. Press Start sorting again (or run `apply_albums.py`) to make a fresh plan.
- "The album ... was expected to be named ...": they renamed one of their albums after the plan. Make the plan again.
- "The folder ... is missing in Photos" or a folder listed as gone after a run: it was deleted or moved in Photos while the run went (the end-of-run tree says which). Run `photos_tree.py` to see where things are, ask them what they changed, then run `--apply` again: it remakes missing folders and continues.
