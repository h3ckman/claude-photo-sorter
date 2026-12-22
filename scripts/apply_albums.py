"""Step 4 in Photos mode: put the sorted items into albums in Photos.

  python scripts/apply_albums.py                  # dry run: writes work/album-plan.json, changes nothing
  python scripts/apply_albums.py --apply          # makes the folders and albums, adds items, renames your adopted albums
  python scripts/apply_albums.py --undo-renames   # renames your adopted albums back, from the journal

Albums are lists: adding a photo to one changes nothing about the photo. This script never removes,
deletes or moves anything. Before changing anything it checks that Photos has the planned library
open, that sampled items exist in it, and that Photos still matches the plan (every "new" folder and
album is new or ours, every "existing" album is still there). Everything is logged to
work/album-journal.jsonl. The layout is categories-photos.json; docs/specs/photos-albums.md explains it.
"""
from __future__ import annotations

import argparse, datetime, glob, json, os, random, sys
from enum import Enum

sys.path.insert(0, os.path.dirname(__file__))
from album_layout import MIN_ALBUM, MIN_TRIP, best_of, local_date, title_albums, year_name
from common import DATA, JEV_OUT, LABELS, WORK, append_line, categories_doc, load, resolve_labels, save
from photos_gateway import BATCH, PhotosGateway, PhotosNotOpen
from photos_library import PhotoUUID, same_library
from photos_rules import photos_view

PLAN = os.path.join(WORK, "album-plan.json")
JOURNAL = os.path.join(WORK, "album-journal.jsonl")
OVERRIDES = os.path.join(WORK, "overrides.json")
RENAMES = os.path.join(WORK, "album-renames.json")
EXISTING = os.path.join(WORK, "existing-albums.json")
RULES_FILE = os.path.join(LABELS, "photos_rules.json")
EXTRAS = os.path.join(WORK, "extras", "answers")  # label_extras.py: {id: {"extras": [key, ...], "game": title or null}} per call
EXTRA_TITLES = os.path.join(WORK, "extras", "titles")  # label_extras.py's second look at games: {id: title or null}
TITLES = os.path.join(WORK, "game-titles.json")  # {"version": 1, "aliases": {spelling: name}}; you edit it
SAMPLE = 20
BEST_OF = "best_of"


class Mode(Enum):
    DRY_RUN = "dry_run"
    APPLY = "apply"
    UNDO_RENAMES = "undo_renames"


class ApplyRefused(Exception):
    """A safety check failed; nothing was changed in Photos."""


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def _year(rec) -> int | None:
    d = local_date(rec.get("taken"))
    return d.year if d else None


def target(rec, label: str, cats: list[dict], trips: dict[str, dict]) -> tuple[str, str] | None:
    """(category key, album name) for one item, or None when one of Photos' own views holds it.

    The folder list is the priority order: an item on a Photos trip goes to the trip's album when its
    label comes after the trips entry; a label before it (a birthday, a document) wins over the trip.
    """
    rank = {c["key"]: n for n, c in enumerate(cats)}
    by_key = {c["key"]: c for c in cats}
    trip_cat = next((c for c in cats if c.get("dated") == "trip"), None)
    trip = trips.get(rec.get("trip"))
    if trip_cat and trip and trip["count"] >= MIN_TRIP and rank[label] > rank[trip_cat["key"]]:
        return trip_cat["key"], trip["name"]
    c = by_key[label]
    if photos_view(c):
        return None
    if c.get("dated") == "year":
        return c["key"], year_name(_year(rec), c["label"])
    if c.get("dated") == "trip":  # never a label (from_photos); here only by a move made by hand
        everyday = next(x for x in reversed(cats) if x.get("dated") == "year")
        return everyday["key"], year_name(_year(rec), everyday["label"])
    return c["key"], c["label"]


def new_album(key, name, folder):
    return {"key": key, "name": name, "folder": folder, "status": "new", "uuids": []}


def fold_small(albums: dict, cats: list[dict]) -> list[dict]:
    """New albums under MIN_ALBUM items fold into their folder's `other` album. Dated albums never fold.
    Returns what was folded."""
    by_key = {c["key"]: c for c in cats}
    other = {c["folder"]: c for c in cats if c.get("other") and c.get("folder")}
    merged = []
    for (key, name), a in list(albums.items()):
        c = by_key.get(key)
        into = other.get(c.get("folder")) if c else None
        if not into or into["key"] == key or c.get("dated") or a["status"] == "existing" or len(a["uuids"]) >= MIN_ALBUM:
            continue
        dest = albums.setdefault((into["key"], into["label"]), new_album(into["key"], into["label"], into.get("folder")))
        dest["uuids"] += a["uuids"]
        merged.append({"from": name, "into": into["label"], "count": len(a["uuids"])})
        del albums[(key, name)]
    return merged


def adoptions(proposals, mine, by_key):
    """Your albums that join the layout: ({layout album name: your album}, {item uuids in them}, renames, drags)."""
    adopted, members, renames, drags = {}, set(), [], []
    for p in proposals:
        a, c = mine.get(p["album_uuid"]), by_key.get(p.get("key"))
        if p["action"] != "adopt" or not a or not c or p["new_name"] in adopted:
            continue
        adopted[p["new_name"]] = a
        members |= set(a["members"])
        if a["title"] != p["new_name"]:
            renames.append({"album_uuid": a["uuid"], "old_name": a["title"], "new_name": p["new_name"]})
        want = c.get("folder")
        if want and a["folder"] != [want]:
            drags.append({"album_uuid": a["uuid"], "name": p["new_name"], "from": a["folder"], "to": want})
    return adopted, members, renames, drags


def load_extras() -> dict[str, dict]:
    """label_extras.py's answers, {id: {"extras": [...], "game": title or None}}, with the title pass's titles
    (the second, large-tile look at games) winning over the first guess."""
    found = {}
    for f in sorted(glob.glob(os.path.join(EXTRAS, "*.json"))):
        found.update({str(k): v for k, v in load(f).items()})
    for f in sorted(glob.glob(os.path.join(EXTRA_TITLES, "*.json"))):
        for k, title in load(f).items():
            if str(k) in found:
                found[str(k)] = dict(found[str(k)], game=title)
    return found


def extra_albums(recs, extras_doc: list[dict], found: dict[str, dict], aliases: dict[str, str]) -> list[dict]:
    """Extra albums (hobbies, games...): every item with that extra goes in, whatever its main album.
    found: {inventory id: {"extras": [key, ...], "game": title or None}} from label_extras.py."""
    out = []
    for e in extras_doc:
        have = [r["uuid"] for r in recs if e["key"] in (found.get(str(r["id"])) or {}).get("extras", [])]
        if e.get("by") == "title":
            titles = {r["uuid"]: (found.get(str(r["id"])) or {}).get("game") or "" for r in recs
                      if e["key"] in (found.get(str(r["id"])) or {}).get("extras", [])}
            for name, uuids in sorted(title_albums(titles, aliases, e["min"], e["other_label"]).items()):
                out.append(dict(new_album(e["key"], name, e["folder"]), uuids=uuids, extra=True))
            untitled = [u for u in have if not " ".join(str(titles.get(u) or "").split())]
            if untitled:  # a game Claude couldn't name
                other = next((a for a in out if a["key"] == e["key"] and a["name"] == e["other_label"]), None)
                if other is None:
                    other = dict(new_album(e["key"], e["other_label"], e["folder"]), uuids=[], extra=True)
                    out.append(other)
                other["uuids"] += untitled
        elif have:
            out.append(dict(new_album(e["key"], e["label"], e["folder"]), uuids=have, extra=True))
    return out


def build_plan(recs, doc, labels, library, skipped, by_photos, overrides, missing, trips, existing, proposals, trial,
               extras_found=None, aliases=None, made_before=None):
    """The album plan (schemas/album-plan.v3.schema.json) from resolved labels.

    existing: work/existing-albums.json (or None); proposals: work/album-renames.json's proposals.
    Items already in an adopted album get no second album; new items for that album go into it.
    An album of yours with the same name at the same spot is used rather than twinned.
    extras_found, aliases: label_extras.py's answers and work/game-titles.json's aliases.
    made_before: {(folder, name): album uuid} the tool made earlier (journal); those no longer planned are
    listed in `retire`, for you to delete by hand if you want (--apply says which are still in Photos).
    """
    cats = doc["categories"]
    by_key = {c["key"]: c for c in cats}
    mine = {a["uuid"]: a for a in (existing or {}).get("albums", [])}
    adopted, in_adopted, renames, drags = adoptions(proposals, mine, by_key)
    for p in proposals:  # a trip that is one of your albums takes your album's name, so it isn't twinned
        if p["action"] == "adopt" and p.get("trip") in trips and adopted.get(p["new_name"]) is mine.get(p["album_uuid"]):
            trips = trips | {p["trip"]: trips[p["trip"]] | {"name": p["new_name"]}}

    albums: dict[tuple[str, str], dict] = {}
    left = {c["key"]: {"key": c["key"], "view": photos_view(c), "count": 0} for c in cats if photos_view(c)}
    decided = {"photos": 0, "claude": 0, "catch_all": missing, "by_hand": 0, "in_your_albums": 0}
    for r in recs:
        k = str(r["id"])
        if k in overrides:
            decided["by_hand"] += 1
        elif by_photos.get(k) == labels[k]:
            decided["photos"] += 1
        if r["uuid"] in in_adopted:
            decided["in_your_albums"] += 1
            continue
        t = target(r, labels[k], cats, trips)
        if t is None:
            left[labels[k]]["count"] += 1
            continue
        key, name = t
        if (key, name) not in albums:
            albums[(key, name)] = new_album(key, name, by_key[key].get("folder"))
            if name in adopted:
                albums[(key, name)].update(status="existing", album_uuid=adopted[name]["uuid"])
        albums[(key, name)]["uuids"].append(r["uuid"])
    decided["claude"] = len(recs) - decided["photos"] - decided["by_hand"] - missing
    merged = [] if trial else fold_small(albums, cats)

    cfg = doc.get("best_of")
    if cfg:
        eligible = {str(r["id"]) for r in recs if by_key[labels[str(r["id"])]].get("best_of", True)}
        for year, uuids in best_of(recs, eligible, cfg["per_year"], cfg["max"], cfg["per_day"]).items():
            name = year_name(year, cfg["label"])
            folder = f'{cfg["folder"]}/{year if year is not None else "No date"}' if cfg.get("year_folders") else cfg["folder"]
            albums[(BEST_OF, name)] = dict(new_album(BEST_OF, name, folder), uuids=uuids)
    for a in extra_albums(recs, doc.get("extras", []), extras_found or {}, aliases or {}):
        albums[(a["key"], a["name"])] = a

    for a in albums.values():
        if a["status"] == "new":
            spot = a["folder"].split("/") if a["folder"] else []
            same = next((m for m in mine.values() if m["title"] == a["name"] and m["folder"] == spot), None)
            if same:
                a.update(status="existing", album_uuid=same["uuid"])
    have_folders = {tuple(f) for f in (existing or {}).get("folders", [])}
    paths = {a["folder"] for a in albums.values() if a["folder"]} | {d["to"] for d in drags}
    folders = sorted(paths | {p.split("/")[0] for p in paths})  # a top folder sorts before its subfolders
    planned = {(a["folder"], a["name"]) for a in albums.values() if a["uuids"]}
    retire = [{"folder": f, "name": n, "album_uuid": u} for (f, n), u in sorted((made_before or {}).items(), key=lambda x: (x[0][0] or "", x[0][1]))
              if (f, n) not in planned and u]  # apply lists those still in Photos
    return {"version": 3, "created": now(), "library": library, "trial": trial,
            "folders": [{"name": f, "status": "existing" if tuple(f.split("/")) in have_folders else "new"} for f in folders],
            "albums": sorted(albums.values(), key=lambda a: (a["folder"] or "", a["name"])),
            "renames": renames, "drags": drags, "merged": merged, "retire": retire,
            "skipped": skipped, "decided_by": decided, "left_to_photos": list(left.values())}


# ---------- applying the plan ----------

def journal_entry(plan, event, **extra):
    return {"version": 2, "time": now(), "event": event, "library": plan["library"]} | extra


def read_journal(path: str) -> list[dict]:
    return [json.loads(line) for line in open(path)] if os.path.exists(path) else []


def ours(journal: list[dict], library: str) -> tuple[set[str], dict[tuple[str | None, str], str]]:
    """Folders and albums this tool created in this library: ({folder}, {(folder, album name): album uuid}).
    Version 1 lines record their one folder; their albums have no uuid, so they're found by name."""
    folders, albums = set(), {}
    for e in journal:
        if not same_library(e.get("library"), library):
            continue
        if e.get("event") == "folder_created":
            folders.add(e["folder"])
        elif e.get("event") == "album_created":
            albums[(e["folder"], e["album"])] = e["album_uuid"]
    return folders, albums


class AlbumMisplaced(Exception):
    """Photos made an album or folder somewhere other than the folder it was asked for."""


def check(plan, gw: PhotosGateway, journal: list[dict], progress=print):
    """Every safety check that must pass before the first change. Raises ApplyRefused."""
    progress("Checking that Photos has the planned library open...")
    open_now = gw.last_opened_library()
    if not same_library(open_now, plan["library"]):
        raise ApplyRefused(f"Photos has another library open ({open_now or 'unknown'}). Quit Photos, hold Option while "
                           f"opening it, choose {plan['library']}, then try again.")
    every = [u for a in plan["albums"] for u in a["uuids"]]
    sample = random.Random(0).sample(every, min(SAMPLE, len(every)))
    progress(f"Checking that {len(sample)} sample items are in it...")
    missing = [u for u in sample if not gw.photo_exists(PhotoUUID(u))]
    if missing:
        raise ApplyRefused(f"{len(missing)} of {len(sample)} checked items are not in the library Photos has open "
                           f"(for example {missing[0]}). Nothing was changed.")
    our_folders, our_albums = ours(journal, plan["library"])
    stale = "Photos changed since the plan was made: {}. Make the plan again (press Start sorting, or run apply_albums.py)."
    progress(f'Checking {len(plan["folders"])} folders and {sum(1 for a in plan["albums"] if a["uuids"])} albums '
             "against what Photos has now (slow on a big library)...")
    for f in plan["folders"]:
        if f["status"] == "new" and gw.folder_exists(f["name"]) and f["name"] not in our_folders:
            raise ApplyRefused(stale.format(f'a folder named "{f["name"]}" now exists'))
    for a in plan["albums"]:
        if not a["uuids"]:
            continue
        if a["status"] == "existing":
            if not gw.album_exists(a["album_uuid"]):
                raise ApplyRefused(stale.format(f'your album "{a["name"]}" is gone'))
        elif gw.find_album(a["folder"], a["name"]) not in (None, our_albums.get((a["folder"], a["name"]))):
            raise ApplyRefused(stale.format(f'an album named "{a["name"]}" now exists' + (f' in "{a["folder"]}"' if a["folder"] else "")))
    for r in plan["renames"]:
        if not gw.album_exists(r["album_uuid"]):
            raise ApplyRefused(stale.format(f'your album "{r["old_name"]}" is gone'))


def apply(plan, gw: PhotosGateway, journal_path: str = JOURNAL, progress=print) -> int:
    """Makes every planned folder and album, adds every planned item that isn't in its album yet, then
    renames the adopted albums. Returns how many items were added."""
    if plan.get("version") != 3:
        raise ApplyRefused("This plan was made by an older version of the sorter. Make the plan again.")
    journal = read_journal(journal_path)
    check(plan, gw, journal, progress)
    append_line(journal_path, journal_entry(plan, "started"))
    todo, done = [], 0  # (album uuid, album name, item uuid)
    try:
        for f in plan["folders"]:
            if not gw.folder_exists(f["name"]):
                append_line(journal_path, journal_entry(plan, "folder_created", folder=f["name"]))  # first: a crash still leaves the record
                gw.ensure_folder(f["name"])
                if not gw.folder_in_place(f["name"]):
                    top, sub = f["name"].split("/")
                    raise AlbumMisplaced(f'Photos made the folder "{sub}" outside the folder "{top}" (probably at the top '
                                         "level of your albums). Delete that one empty folder in Photos, and tell Claude; "
                                         "nothing else was changed after it.")
        for a in plan["albums"]:
            if not a["uuids"]:
                continue
            album = a.get("album_uuid") if a["status"] == "existing" else gw.find_album(a["folder"], a["name"])
            if album is None:
                album = gw.create_album(a["folder"], a["name"])
                append_line(journal_path, journal_entry(plan, "album_created", folder=a["folder"], album=a["name"], album_uuid=album))
                if a["folder"] and not gw.album_in_folder(album, a["folder"]):
                    raise AlbumMisplaced(f'Photos made the album "{a["name"]}" outside the folder "{a["folder"]}" '
                                         "(probably at the top level of your albums). Delete that one album in Photos "
                                         "(its photos stay), and tell Claude; nothing else was changed after it.")
            have = gw.album_members(album)
            todo += [(album, a["name"], u) for u in a["uuids"] if u not in have]
        total = len(todo)
        for album in dict.fromkeys(x[0] for x in todo):
            name = next(n for x, n, _ in todo if x == album)
            uuids = [u for x, _, u in todo if x == album]
            for i in range(0, len(uuids), BATCH):
                chunk = uuids[i:i + BATCH]
                added = gw.add(album, [PhotoUUID(u) for u in chunk])
                append_line(journal_path, journal_entry(plan, "added", album=name, album_uuid=album, uuids=chunk, added=added))
                done += len(chunk)
                progress(f"PROGRESS {done} {total}")
        for r in plan["renames"]:
            if gw.album_name(r["album_uuid"]) == r["new_name"]:
                continue  # done on an earlier run
            gw.rename_album(r["album_uuid"], r["old_name"], r["new_name"])
            append_line(journal_path, journal_entry(plan, "renamed", album_uuid=r["album_uuid"], old_name=r["old_name"], new_name=r["new_name"]))
    except Exception as e:  # record what went wrong, then stop; no retries
        append_line(journal_path, journal_entry(plan, "error", message=f"{type(e).__name__}: {e}"[:500]))
        raise
    append_line(journal_path, journal_entry(plan, "finished", added=done))
    return done


def undo_renames(library: str, gw: PhotosGateway, journal_path: str = JOURNAL) -> list[str]:
    """Renames every album this tool renamed back to its old name, if it still has the name the tool
    gave it. Returns what it did, one line each."""
    if not same_library(gw.last_opened_library(), library):
        raise ApplyRefused(f"Photos has another library open. Open {library}, then try again.")
    done, seen = [], set()
    for e in reversed(read_journal(journal_path)):
        if e.get("event") not in ("renamed", "rename_undone") or not same_library(e.get("library"), library) or e["album_uuid"] in seen:
            continue
        seen.add(e["album_uuid"])
        if e["event"] == "rename_undone":
            continue  # its latest rename was already undone
        if not gw.album_exists(e["album_uuid"]):
            done.append(f'"{e["new_name"]}" is gone; nothing to rename')
            continue
        now_name = gw.album_name(e["album_uuid"])
        if now_name != e["new_name"]:
            done.append(f'"{now_name}" was renamed since; left alone (it was "{e["old_name"]}")')
            continue
        gw.rename_album(e["album_uuid"], e["new_name"], e["old_name"])
        append_line(journal_path, {"version": 2, "time": now(), "event": "rename_undone", "library": library,
                                   "album_uuid": e["album_uuid"], "old_name": e["new_name"], "new_name": e["old_name"]})
        done.append(f'"{e["new_name"]}" -> "{e["old_name"]}"')
    return done or ["Nothing to undo."]


def created_by_us(journal_path: str, library: str) -> list[str]:
    """What to delete by hand to undo the albums: every folder and album this tool created."""
    folders, albums = ours(read_journal(journal_path), library)
    return sorted(folders) + sorted(f"{f}/{a}" if f else a for f, a in albums)


def tree_now() -> str | None:
    """The folder tree Photos shows now (photos_tree.py), or None when Photos doesn't answer (said, not hidden)."""
    from photos_tree import ask
    try:
        return ask()
    except RuntimeError as e:
        print(f"(Couldn't read the folder tree: {e})", flush=True)
        return None


def tree_changes(before: str | None, after: str | None, plan) -> list[str]:
    """Plain lines on folders that vanished while the run went, and planned folders Photos doesn't show."""
    from photos_tree import folder_paths
    if before is None or after is None:
        return []
    was, now_ = folder_paths(before), folder_paths(after)
    lines = [f'  "{f}" was in Photos when the run started and is gone now (deleted or moved in Photos during the run?)'
             for f in sorted(was - now_)]
    lines += [f'  "{f["name"]}" is planned but Photos does not show it' for f in plan["folders"]
              if f["name"] not in now_ and f["name"] not in was]
    return lines


def report_tree(before: str | None, plan) -> None:
    """After a run: what changed in the folder tree while it ran, and where everything sits now."""
    after = tree_now()
    changed = tree_changes(before, after, plan)
    if changed:
        print("Folders that changed while this ran:\n" + "\n".join(changed))
    if after:
        print("Folders in Photos now (python scripts/photos_tree.py --albums shows album names too):\n" + after)


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--apply", action="store_true", help="make the changes in Photos (default: dry run)")
    g.add_argument("--undo-renames", action="store_true", help="rename your adopted albums back")
    args = ap.parse_args()
    mode = Mode.APPLY if args.apply else Mode.UNDO_RENAMES if args.undo_renames else Mode.DRY_RUN

    src = load(os.path.join(DATA, "photos-source.json"))
    recs = load(os.path.join(DATA, "inventory.json"), [])
    if not src or not recs or any(r.get("origin") != "photos" for r in recs):
        sys.exit("Scan a Photos library first: python scripts/scan_photos.py")

    if mode is Mode.UNDO_RENAMES:
        from photos_app import PhotosDidNotOpen, ensure_open
        from photos_gateway import PhotoScriptGateway
        try:
            ensure_open(src["library"], say=lambda line: print(line, flush=True))
            for line in undo_renames(src["library"], PhotoScriptGateway()):
                print(line)
        except (ApplyRefused, PhotosNotOpen, PhotosDidNotOpen) as e:
            sys.exit(f"Stopped before changing anything: {e}")
        return

    doc = categories_doc("photos")
    cats = {c["key"]: c for c in doc["categories"]}
    claude = {}
    for f in sorted(glob.glob(os.path.join(LABELS, "*.json"))):
        claude.update({str(k): v for k, v in load(f).items()})
    jev = load(JEV_OUT, {})
    if not claude and not jev:
        sys.exit("No labels yet. Label the items first: python scripts/label_claude.py")
    overrides = load(OVERRIDES, {})
    labels, missing, fixed = resolve_labels(recs, cats, claude, jev, overrides)
    save(os.path.join(DATA, "labels.json"), labels)
    existing = load(EXISTING)
    if existing and not same_library(existing["library"], src["library"]):
        existing = None
    renames = load(RENAMES, {})
    if renames and not same_library(renames.get("library"), src["library"]):
        renames = {}
    trips = {t["id"]: t for t in src.get("trips", [])}
    extras_found = load_extras()
    _, made_before = ours(read_journal(JOURNAL), src["library"])
    plan = build_plan(recs, doc, labels, src["library"], src["skipped"], load(RULES_FILE, {}), overrides, missing,
                      trips, existing, renames.get("proposals", []), trial=src["scanned"] < src["items"],
                      extras_found=extras_found, aliases=(load(TITLES, {}) or {}).get("aliases", {}), made_before=made_before)
    save(PLAN, plan)

    print(f'Plan for {plan["library"]}' + (" (dry run, nothing changed)" if mode is Mode.DRY_RUN else "")
          + (" (a sample: small albums are not folded)" if plan["trial"] else ""))
    for a in plan["albums"]:
        where = f'{a["folder"]}/{a["name"]}' if a["folder"] else a["name"]
        print(f"  {where:44} {len(a['uuids']):>6}  {'yours' if a['status'] == 'existing' else 'new'}" + ("  extra" if a.get("extra") else ""))
    for m in plan["merged"]:
        print(f'  ({m["from"]}: {m["count"]} items, folded into {m["into"]})')
    if plan["renames"]:
        print(f"Rename {len(plan['renames'])} of your albums:")
        for r in plan["renames"]:
            print(f'  "{r["old_name"]}" -> "{r["new_name"]}"')
    if plan["drags"]:
        print("Then drag these into their folders in Photos (Photos can't move albums for us):")
        for d in plan["drags"]:
            print(f'  "{d["name"]}" -> {d["to"]}')
    if doc.get("extras") and not extras_found:
        print("No extra albums yet (hobbies, games): run label_extras.py first to add them.")
    if plan["retire"]:
        print("Made by an earlier run and no longer in the layout (once the new albums exist, you can delete these by hand; their photos stay):")
        for r in plan["retire"]:
            print(f'  {r["folder"] + "/" if r["folder"] else ""}{r["name"]}')
    shown = [x for x in plan["left_to_photos"] if x["count"]]
    if shown:
        print("Already in Photos' own views, so no album: " + ", ".join(f"{x['view']} {x['count']}" for x in shown))
    d, s = plan["decided_by"], plan["skipped"]
    print(f"Sorted by Photos: {d['photos']}, by Claude: {d['claude']}, by hand: {d['by_hand']}, "
          f"no label (catch-all): {d['catch_all']}, already in your albums: {d['in_your_albums']}"
          + (f", {fixed} wrong-kind labels fixed" if fixed else ""))
    print(f"Left out: {s['hidden']} hidden, {s['shared']} shared, {s['no_preview']} without a preview on this Mac")
    if mode is Mode.DRY_RUN:
        print("Run again with --apply to make these changes in Photos.")
        return

    from photos_app import PhotosDidNotOpen, ensure_open
    from photos_gateway import PhotoScriptGateway
    print("Checking that Photos is open on this library...", flush=True)
    try:
        ensure_open(plan["library"], say=lambda line: print(line, flush=True))  # checked again in apply()
    except PhotosDidNotOpen as e:
        sys.exit(f"Stopped before changing anything: {e}")
    before = tree_now()  # to tell afterwards what changed in Photos while this ran
    try:
        gw = PhotoScriptGateway()
        added = apply(plan, gw, progress=lambda line: print(line, flush=True))
    except (ApplyRefused, PhotosNotOpen) as e:
        sys.exit(f"Stopped before changing anything: {e}")
    except AlbumMisplaced as e:  # already in the journal
        report_tree(before, plan)
        sys.exit(f"Stopped: {e}")
    except Exception as e:  # already in the journal; say it plainly and stop (items added so far stay added)
        report_tree(before, plan)
        sys.exit(f"Stopped: {type(e).__name__}: {e}. Items added so far stay in their albums; "
                 "run again to continue where it stopped.")
    src_info = load(os.path.join(DATA, "source.json"), {})
    src_info["albums"] = {"applied": now(), "created": created_by_us(JOURNAL, plan["library"])}
    save(os.path.join(DATA, "source.json"), src_info)
    last_run = read_journal(JOURNAL)
    last_run = last_run[max(i for i, e in enumerate(last_run) if e.get("event") == "started"):]
    renamed = sum(1 for e in last_run if e.get("event") == "renamed")
    kept = len(plan["renames"]) - renamed
    print(f"Done: added {added} items to albums in Photos, renamed {renamed} of your albums"
          + (f" ({kept} already had their new names)." if kept else "."))
    if plan["drags"]:
        print("Now drag these albums into their folders in Photos: "
              + "; ".join(f'"{d["name"]}" into {d["to"]}' for d in plan["drags"]))
    report_tree(before, plan)
    left = [r for r in plan["retire"] if gw.album_exists(r["album_uuid"])]
    if left:
        print("No longer in the layout; delete these by hand in Photos if you like (their photos stay): "
              + "; ".join(f'{r["folder"] + "/" if r["folder"] else ""}{r["name"]}' for r in left))


if __name__ == "__main__":
    main()
