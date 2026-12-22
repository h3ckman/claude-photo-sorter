# Claude photo sorter

Point Claude at your camera roll. It looks at every photo and video, sorts them into folders, finds your duplicates, and you watch it happen on a live dashboard on your own laptop.

![The dashboard sorting a camera roll](docs/preview.gif)

<sub>The demo above uses drawn placeholder images, not real photos.</sub>

- **Sorts photos and videos** into folders like Selfies, Food, Travel, Screenshots, Talking heads and Screen recordings. Use the standard folders or make your own.
- **Finds duplicates**: identical copies, burst shots and re-saved screenshots go to a `_Review` folder, with a list of which copy was kept.
- **Never touches your originals.** It only reads them and makes sorted copies. On a Mac the copies take no extra space.
- **Runs on your computer.** Your photos are not uploaded anywhere.

## Start here (no coding needed)

You need a Mac and a Claude plan. Windows and Linux work too, with a few less conveniences.

**1. Install Claude Code** from [claude.com/claude-code](https://claude.com/claude-code). Then open the **Terminal** app (press `⌘ Space`, type *Terminal*, press Enter), type `claude` and press Enter.

**2. Paste this to Claude:**

```
Set up and open https://github.com/kairothq/claude-photo-sorter
```

Claude downloads it, sets it up and opens the dashboard in your browser.

**3. In the dashboard:**

1. **Choose folder**: pick the folder with your photos (a Google Photos or Apple Photos export, or any folder).
2. Pick where the sorted copies should go. The default is right next to your photos.
3. Press **Start sorting**.

It shows how long it usually takes, then sorts on its own while you watch every photo fly into its folder. About 4 minutes for 1,000 photos.

<details>
<summary>Don't have your photos on your computer yet?</summary>

- **Google Photos:** go to [takeout.google.com](https://takeout.google.com), select only Google Photos, download, and unzip everything into one folder.
- **iPhone or Apple Photos:** in Photos on your Mac, select all, then File > Export > Export Unmodified Originals, into a new folder.
</details>

## Sort your Photos library into albums (Mac)

Don't want to export? The sorter can read your Photos library in place and put everything into **albums**, which iCloud Photos syncs to your iPhone and other devices.

- **Your photos aren't changed, moved, exported or downloaded.** The sorter reads a temporary copy of the library's database and the small previews Photos keeps on your Mac.
- **A layout that answers "when was that?"** Albums sit at the top level of Photos, in folders:
  - **Trips:** one per trip, dated: `2024-10 Disney World`.
  - **Everyday:** one per year: `2024 Everyday`.
  - **Celebrations, Life events, Kids & school, Sports, Outings, Home, Family:** albums like Birthdays, Christmas, Graduations, Beach days or Projects & repairs, each spanning all years.
  - **Best of:** a yearly album of your favorites: `2024 Best of`.
  - **At the top level:** Funny & memes, and Ideas & wish lists.

  Videos go in the same albums as photos. The layout is `categories-photos.json`, and you can edit it.
- **No copies of what Photos already does.** People & Pets, Selfies, Screenshots, Screen Recordings, Documents and Receipts, and Memories stay Photos' own job: those items get no album.
- **Photos' knowledge helps, for free.** Photos' own analysis sorts the obvious items (holidays it can see, birthdays, games and shows you went to) without Claude. For the rest, Claude gets Photos' captions, labels, trips, holidays and places as hints.
- **Your own albums can join in.** Claude suggests which of your albums match the layout, for example `Disney 2019` becomes `2019-10 Disney World`. New photos for that album go into it. Photos can't move albums by script, so you drag those into their folders yourself, from a short checklist. Shared albums are never touched.
- **You check everything before anything happens.** Nothing in Photos changes until you press **Create albums in Photos**. It only creates folders and albums, adds photos and renames the albums you approved. It never removes, moves or deletes anything.
- **To undo,** `apply_albums.py --undo-renames` puts your album names back. The dashboard lists every folder and album the sorter made, so you can delete them in Photos. The albums go, your photos stay.

Set up once with `./setup.sh --photos`. Then give the app you run it from (Terminal, or Claude) **Full Disk Access** in System Settings > Privacy & Security. In the dashboard, press **Use my Photos library**. Hidden photos, shared-album photos and anything without a preview on your Mac are left out and counted.

## Using it again

The dashboard lives at **http://127.0.0.1:8765** while it's running. To open it again later, either:

- double-click **Open Photo Sorter.command** in the `claude-photo-sorter` folder (it's in your home folder), or
- tell Claude "open my photo sorter".

Press **New sort** to sort a different folder, or send the copies somewhere else.

## The dashboard

| | |
|---|---|
| **Sort with Claude** | Before sorting: asks for anything missing, then starts. After sorting: replays the animation (good for screen recording). Add `?d=20` to the address for a slower take. |
| **New sort** | Pick a new photos folder and a new place for the copies. |
| **Advanced** (in the setup card) | See the folders that will be made, remove any, or press **+** to add your own. Choose Claude or Jev. Try 200 photos first. |
| **Click a folder** | Browse everything in it. Click a photo to see it full size, flip with the arrow keys, and **Move to** another folder if it's wrong. |
| **Edit folders** | Rename folders and describe what goes in each. |
| **Open sorted folder** | Opens the result in Finder. |
| ☀ / ☾ | Light or dark. |

Want a look without your own photos? Run `./start.sh --demo`.

## How it works

1. **Scan**: makes a small preview of every file and a fingerprint to spot copies. Your originals are only read.
2. **Duplicates**: compares fingerprints, plus a pixel check for screenshots so similar app screens aren't mistaken for copies.
3. **Labels**: runs Claude Code in the background (`claude -p`), four at a time, each looking at about 90 previews and picking a folder for each. This uses your Claude plan and needs no API key.
4. **Folders**: copies each file into its folder, and duplicates into `_Review/duplicates`. Writes `sorted.csv` and `duplicates.csv`.

### Claude or Jev?

| | Claude (default) | Jev (Advanced, optional) |
|---|---|---|
| What | Claude Code reads contact sheets of 30 previews | [TypeSafe's](https://typesafe.ai) Jev 1.14 image model, one question per file |
| Cost | Included in your Claude plan | Billed per file, about 980 tokens each. Shows an estimate and asks first |
| Speed | About a minute per 1,000 files | About 75 seconds per 1,000 files |
| Setup | Nothing | Put `JEV_KEY=your-key` in a `.env` file in this folder |

## Privacy

- The dashboard only listens on `127.0.0.1`, so nothing else on your network can reach it.
- Previews, labels and the file list stay in `dashboard/data/` and `work/`, which are never committed.
- With Claude, the small previews are read by Claude Code the same way as anything else you share with it. With Jev, a 280px preview of each file goes to TypeSafe's API. Originals never leave your computer.

## Running it by hand

```bash
./setup.sh          # once: Python packages into .venv/
./start.sh          # opens http://127.0.0.1:8765
```

**Labelling through Azure Foundry or another deployment** instead of your Claude plan: put its settings in a `.env` file in this folder (it's never committed), for example `CLAUDE_CODE_USE_FOUNDRY=1`, `ANTHROPIC_FOUNDRY_RESOURCE=your-resource`, `ANTHROPIC_FOUNDRY_API_KEY=your-key` and `CLAUDE_MODEL=a-model-your-deployment-serves`. That's billed per token. After each run the log shows a "Claude usage" line, so try a sample first. Claude labels at low effort by default; set `SORTER_EFFORT=medium` (or `high`) in `.env` for more careful, slower and costlier labels.

Every step is also a script in `scripts/` (`scan.py`, `dupes.py`, `label_claude.py`, `label_jev.py`, `apply.py`, and for Photos albums `photos_report.py`, `scan_photos.py`, `propose_albums.py`, `label_extras.py`, `discover.py`, `apply_albums.py`, and `photos_tree.py` to see where folders and albums sit in Photos right now). Coding agents read `AGENTS.md` for the full playbook (`CLAUDE.md` just points Claude Code to it). `docs/agent-permissions.md` says which commands an agent may run by itself and how to allow them in Claude Code or another tool. Needs Python 3.9+ (3.10+ for Photos albums), and ffmpeg for video previews (`brew install ffmpeg`).

Tests: `.venv/bin/pip install -r requirements-dev.txt`, then `.venv/bin/python -m pytest tests`.

## License

MIT
