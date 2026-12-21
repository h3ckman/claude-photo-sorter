"""Step 4 in Photos mode: put the sorted items into albums in Photos.

  python scripts/apply_albums.py                          # dry run: writes work/album-plan.json, changes nothing
  python scripts/apply_albums.py --apply                  # adds items to albums in the "Photo Sorter" folder
  python scripts/apply_albums.py --apply --folder "Name"  # another top-level folder

Albums are lists: adding a photo to one changes nothing about the photo, and deleting the folder in
Photos later removes only the albums. This script never removes or deletes anything. Before adding
anything it checks that Photos has the planned library open, that sampled items exist in it, and
that the folder is new or was made by this tool. Every batch is logged to work/album-journal.jsonl.
"""
from __future__ import annotations

import argparse, datetime, glob, json, os, random, sys
from enum import Enum

sys.path.insert(0, os.path.dirname(__file__))
from common import DATA, JEV_OUT, LABELS, WORK, append_line, categories, load, resolve_labels, save
from photos_gateway import BATCH, PhotosGateway
from photos_library import PhotoUUID, same_library
from photos_rules import photos_view

PLAN = os.path.join(WORK, "album-plan.json")
JOURNAL = os.path.join(WORK, "album-journal.jsonl")
OVERRIDES = os.path.join(WORK, "overrides.json")
RULES_FILE = os.path.join(LABELS, "photos_rules.json")
DEFAULT_FOLDER = "Photo Sorter"
SAMPLE = 20


class Mode(Enum):
    DRY_RUN = "dry_run"
    APPLY = "apply"


class ApplyRefused(Exception):
    """A safety check failed; nothing was changed in Photos."""


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def build_plan(recs, cats, labels, library, folder, skipped, by_photos, overrides, missing):
    """The album plan (schemas/album-plan.v1.schema.json) from resolved labels.

    Categories that Photos already shows in a view of its own (photos_rules.PHOTOS_VIEWS) get no album;
    their items are counted in left_to_photos instead.
    """
    albums = {c["key"]: {"key": c["key"], "name": c["label"], "kind": c["kind"], "uuids": []}
              for c in cats if not photos_view(c)}
    left = {c["key"]: {"key": c["key"], "view": photos_view(c), "count": 0} for c in cats if photos_view(c)}
    decided = {"photos": 0, "claude": 0, "catch_all": missing, "by_hand": 0}
    for r in recs:
        k = str(r["id"])
        key = labels[k]
        if key in left:
            left[key]["count"] += 1
        else:
            albums[key]["uuids"].append(r["uuid"])
        if k in overrides:
            decided["by_hand"] += 1
        elif by_photos.get(k) == key:
            decided["photos"] += 1
    decided["claude"] = len(recs) - decided["photos"] - decided["by_hand"] - missing
    return {"version": 1, "created": now(), "library": library, "folder": folder,
            "albums": list(albums.values()), "skipped": skipped, "decided_by": decided,
            "left_to_photos": list(left.values())}


def journal_entry(plan, event, **extra):
    return {"version": 1, "time": now(), "event": event, "library": plan["library"], "folder": plan["folder"]} | extra


def folder_made_by_us(journal: list[dict], library: str, folder: str) -> bool:
    return any(e.get("event") == "folder_created" and e.get("folder") == folder and same_library(e.get("library"), library)
               for e in journal)


def check(plan, gw: PhotosGateway, journal: list[dict]):
    """Every safety check that must pass before the first add. Raises ApplyRefused."""
    open_now = gw.last_opened_library()
    if not same_library(open_now, plan["library"]):
        raise ApplyRefused(f"Photos has another library open ({open_now or 'unknown'}). Quit Photos, hold Option while "
                           f"opening it, choose {plan['library']}, then try again.")
    every = [u for a in plan["albums"] for u in a["uuids"]]
    sample = random.Random(0).sample(every, min(SAMPLE, len(every)))
    missing = [u for u in sample if not gw.photo_exists(PhotoUUID(u))]
    if missing:
        raise ApplyRefused(f"{len(missing)} of {len(sample)} checked items are not in the library Photos has open "
                           f"(for example {missing[0]}). Nothing was changed.")
    if gw.folder_exists(plan["folder"]) and not folder_made_by_us(journal, plan["library"], plan["folder"]):
        raise ApplyRefused(f'A folder named "{plan["folder"]}" already exists in Photos and this tool has no record of '
                           f"making it. Rename that folder in Photos, or choose another name with --folder.")


def apply(plan, gw: PhotosGateway, journal_path: str = JOURNAL, progress=print) -> int:
    """Adds every planned item that isn't in its album yet. Returns how many were added."""
    journal = [json.loads(line) for line in open(journal_path)] if os.path.exists(journal_path) else []
    check(plan, gw, journal)
    append_line(journal_path, journal_entry(plan, "started"))
    if not gw.folder_exists(plan["folder"]):
        append_line(journal_path, journal_entry(plan, "folder_created"))  # written first: a crash mid-way still leaves the record
        gw.ensure_folder(plan["folder"])
    todo = []
    for a in plan["albums"]:
        if a["uuids"]:
            have = gw.album_members(plan["folder"], a["name"])
            todo += [(a["name"], u) for u in a["uuids"] if u not in have]
    total, done = len(todo), 0
    try:
        for name in dict.fromkeys(n for n, _ in todo):
            uuids = [u for n, u in todo if n == name]
            for i in range(0, len(uuids), BATCH):
                chunk = uuids[i:i + BATCH]
                added = gw.add(plan["folder"], name, [PhotoUUID(u) for u in chunk])
                append_line(journal_path, journal_entry(plan, "added", album=name, uuids=chunk, added=added))
                done += len(chunk)
                progress(f"PROGRESS {done} {total}")
    except Exception as e:  # record what went wrong, then stop; no retries
        append_line(journal_path, journal_entry(plan, "error", message=f"{type(e).__name__}: {e}"[:500]))
        raise
    append_line(journal_path, journal_entry(plan, "finished", added=done))
    return done


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="add the items to albums in Photos (default: dry run)")
    ap.add_argument("--folder", default=DEFAULT_FOLDER, help=f'top-level folder in Photos (default "{DEFAULT_FOLDER}")')
    args = ap.parse_args()
    mode = Mode.APPLY if args.apply else Mode.DRY_RUN

    src = load(os.path.join(DATA, "photos-source.json"))
    recs = load(os.path.join(DATA, "inventory.json"), [])
    if not src or not recs or any(r.get("origin") != "photos" for r in recs):
        sys.exit("Scan a Photos library first: python scripts/scan_photos.py")
    cats = {c["key"]: c for c in categories("photos")}
    claude = {}
    for f in sorted(glob.glob(os.path.join(LABELS, "*.json"))):
        claude.update({str(k): v for k, v in load(f).items()})
    jev = load(JEV_OUT, {})
    if not claude and not jev:
        sys.exit("No labels yet. Label the items first: python scripts/label_claude.py")
    overrides = load(OVERRIDES, {})
    labels, missing, fixed = resolve_labels(recs, cats, claude, jev, overrides)
    save(os.path.join(DATA, "labels.json"), labels)
    plan = build_plan(recs, list(cats.values()), labels, src["library"], args.folder, src["skipped"],
                      load(RULES_FILE, {}), overrides, missing)
    save(PLAN, plan)

    print(f'Plan for {plan["library"]} -> folder "{plan["folder"]}" in Photos'
          + (" (dry run, nothing changed)" if mode is Mode.DRY_RUN else ""))
    for a in plan["albums"]:
        print(f"  {a['name']:26} {len(a['uuids'])}")
    shown = [x for x in plan["left_to_photos"] if x["count"]]
    if shown:
        print("Already in Photos' own views, so no album: "
              + ", ".join(f"{x['view']} {x['count']}" for x in shown))
    d, s = plan["decided_by"], plan["skipped"]
    print(f"Sorted by Photos: {d['photos']}, by Claude: {d['claude']}, by hand: {d['by_hand']}, "
          f"no label (catch-all): {d['catch_all']}" + (f", {fixed} wrong-kind labels fixed" if fixed else ""))
    print(f"Left out: {s['hidden']} hidden, {s['shared']} shared, {s['no_preview']} without a preview on this Mac")
    if mode is Mode.DRY_RUN:
        print("Run again with --apply to add them to albums in Photos.")
        return

    from photos_gateway import PhotoScriptGateway
    from photos_library import last_opened_library_path
    open_now = last_opened_library_path()  # checked again in apply(); this first check runs before Photos is started
    if not same_library(open_now, plan["library"]):
        sys.exit(f"Stopped before changing anything: Photos is set to open another library ({open_now or 'unknown'}). "
                 f"Quit Photos, hold Option while opening it, choose {plan['library']}, then try again.")
    try:
        added = apply(plan, PhotoScriptGateway(), progress=lambda line: print(line, flush=True))
    except ApplyRefused as e:
        sys.exit(f"Stopped before changing anything: {e}")
    except Exception as e:  # already in the journal; say it plainly and stop (items added so far stay added)
        sys.exit(f"Stopped: {type(e).__name__}: {e}. Items added so far stay in their albums; "
                 "run again to continue where it stopped.")
    src_info = load(os.path.join(DATA, "source.json"), {})
    src_info["albums"] = {"folder": plan["folder"], "applied": now()}
    save(os.path.join(DATA, "source.json"), src_info)
    print(f'Done: added {added} items to albums in the "{plan["folder"]}" folder in Photos.')


if __name__ == "__main__":
    main()
