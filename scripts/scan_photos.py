"""Step 1 in Photos mode: inventory a Photos library, read-only.

  python scripts/scan_photos.py                       # your System Photo Library (the one iCloud syncs)
  python scripts/scan_photos.py --library PATH        # a given .photoslibrary (default: the one in ~/Pictures; asks if there are several)
  python scripts/scan_photos.py --limit 200           # try a random sample first

Writes dashboard/data/inventory.json in the same shape as scan.py, using the previews Photos already
keeps on this Mac (nothing is downloaded from iCloud), plus what Photos' own analysis knows about
each item. Hidden items, shared items and items without a local preview are left out and counted.
Nothing in the library is changed.
"""
import argparse, atexit, collections, contextlib, os, random, sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(__file__))
import thumbs
from album_layout import TripItem, group_trips
from common import DATA, WORK, clear_labels, load, save
from photos_library import LibraryNotFound, Skip, captions_available, existing_albums, items, choose_library, open_library
from photos_rules import hints

ap = argparse.ArgumentParser()
ap.add_argument("--library", help="path to a .photoslibrary (default: the one in ~/Pictures, or a choice when there are several)")
ap.add_argument("--limit", type=int, default=0, help="only scan a random sample of N items")
args = ap.parse_args()

snapshot = contextlib.ExitStack()
atexit.register(snapshot.close)  # the temporary copy of the library's databases is deleted on exit
try:
    db = snapshot.enter_context(open_library(choose_library(args.library)))
except LibraryNotFound as e:
    sys.exit(str(e))

with_caption = captions_available(db)
print(f"Reading {db.library_path} ...", flush=True)
found, skipped = [], collections.Counter()
for f in items(db, with_caption):
    if f.skip:
        skipped[f.skip.value] += 1
    else:
        found.append(f)
total = len(found)
# Trips come from the whole library, so a sample scan still sees each trip whole
trips, trip_of = group_trips([TripItem(f.uuid, f.taken, f.place) for f in found if f.trip and f.taken is not None])
if args.limit and args.limit < len(found):
    found = random.Random(0).sample(found, args.limit)
found.sort(key=lambda f: (f.taken or 0, f.uuid))
if not found:
    sys.exit("No photos or videos with a preview on this Mac were found in that library.")
print(f"Scanning {len(found)} items...", flush=True)
thumbs.reset()


def record(i, f):
    rec = {
        "id": i, "path": f.preview, "name": f.filename, "ext": os.path.splitext(f.preview)[1].lower(),
        "kind": f.kind, "bytes": f.bytes, "w": f.width, "h": f.height, "taken": f.taken,
        "uuid": f.uuid, "origin": "photos", "icloud_only": f.icloud_only,
        "photos": {"selfie": f.selfie, "screenshot": f.screenshot, "screen_recording": f.screen_recording,
                   "pets": list(f.pets), "document_types": list(f.document_types),
                   "id_document_types": list(f.id_document_types), "labels": list(f.labels),
                   "caption": f.caption, "persons": len(f.persons), "holidays": list(f.holidays),
                   "events": list(f.events), "activities": list(f.activities), "favorite": f.favorite, "score": f.score},
        "hints": hints(f),
    }
    if f.uuid in trip_of:
        rec["trip"] = trip_of[f.uuid]
    try:
        thumbs.from_image(i, f.preview)
        rec["phash"] = thumbs.finish(i)
    except OSError as e:  # unreadable preview: keep the item, flag it, it goes to the catch-all folder
        rec["error"] = str(e)[:200]
        thumbs.placeholder(i, (230, 228, 222))
    return rec


with ThreadPoolExecutor(8) as ex:
    recs = []
    for n, r in enumerate(ex.map(lambda a: record(*a), enumerate(found)), 1):
        recs.append(r)
        if n % 20 == 0 or n == len(found):
            print(f"PROGRESS {n} {len(found)}", flush=True)

old = load(os.path.join(DATA, "inventory.json"), [])
if [(r["id"], r.get("uuid")) for r in old] != [(r["id"], r.get("uuid")) for r in recs]:
    clear_labels()  # ids now name other items: old labels and sheets would land on the wrong photos
    if old:
        print("This scan numbers the items differently, so earlier labels and sheets were cleared.", flush=True)
save(os.path.join(DATA, "inventory.json"), recs)
save(os.path.join(DATA, "source.json"), {"source": db.library_path, "limit": args.limit, "mode": "photos"})
save(os.path.join(DATA, "photos-source.json"), {
    "version": 1, "library": db.library_path, "items": total, "scanned": len(recs),
    "skipped": {s.value: skipped[s.value] for s in Skip}, "captions_available": with_caption,
    "trips": [t.asdict() for t in trips]})
mine = existing_albums(db)
save(os.path.join(WORK, "existing-albums.json"), mine)
bad = [r["name"] for r in recs if "error" in r]
print(f"Done: {len(recs)} items ({sum(r['kind'] == 'video' for r in recs)} videos) from {db.library_path}. "
      f"Left out: {skipped['hidden']} hidden, {skipped['shared']} shared, {skipped['no_preview']} without a preview on this Mac"
      + (f". {len(bad)} unreadable: {bad[:5]}" if bad else ""))
print(f"Photos' trips: {len(trips)}. Your albums: {len(mine['albums'])} in {len(mine['folders'])} folders.")
