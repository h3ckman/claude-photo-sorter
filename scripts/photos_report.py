"""Read-only look at a Photos library, before sorting it.  Changes nothing in the library;
saves the numbers to work/photos-report.json in this repo.

  python scripts/photos_report.py                      # your System Photo Library (the one iCloud syncs)
  python scripts/photos_report.py --library PATH       # another library

Prints what is in it, how much of it has a preview on this Mac, how many items Photos' own analysis
can sort by itself, and how many Claude calls the rest would take.
"""
import argparse, atexit, collections, contextlib, json, os, random, shutil, sys, time

sys.path.insert(0, os.path.dirname(__file__))
from common import ROOT, WORK, categories, save
from photos_library import LibraryNotFound, Skip, captions_available, items, open_library, system_library_path
from photos_rules import Signals, active_rules, decide

PER_CALL = 90  # files per Claude call, as label_claude.py does
PEEK = os.path.join(ROOT, "dashboard", "peek")

ap = argparse.ArgumentParser()
ap.add_argument("--library", help="path to a .photoslibrary (default: your System Photo Library)")
ap.add_argument("--json", action="store_true", help="print the numbers as JSON")
ap.add_argument("--peek", action="store_true",
                help="for the dashboard: skip captions (faster) and make a few tiny previews in dashboard/peek/")
args = ap.parse_args()

snapshot = contextlib.ExitStack()
atexit.register(snapshot.close)  # the temporary copy of the library's databases is deleted on exit
try:
    db = snapshot.enter_context(open_library(args.library or system_library_path()))
except LibraryNotFound as e:
    sys.exit(str(e))
with_caption = captions_available(db) and not args.peek
rules = active_rules(categories())
previews = []

n = collections.Counter()
by_rule = collections.Counter()
labels = collections.Counter()
for f in items(db, with_caption):
    n["all"] += 1
    n[f.kind] += 1
    n["icloud_only"] += f.icloud_only
    n["has_preview"] += f.preview is not None
    n["screenshot"] += f.screenshot
    n["with_caption"] += bool(f.caption)
    n["with_labels"] += bool(f.labels)
    labels.update(f.labels)
    if f.skip:
        n["skip_" + f.skip.value] += 1
        continue
    n["bytes"] += f.bytes
    n["sortable_" + f.kind] += 1
    previews.append(f.preview)
    d = decide(Signals.from_facts(f), rules)
    if d:
        by_rule[d.rule] += 1
    else:
        n["for_claude"] += 1
n["trash"] = len(db.photos(intrash=True))
calls = -(-n["for_claude"] // PER_CALL)

peeks = []
if args.peek:  # 60 random 64px squares for the dashboard's sphere, like server.peek() makes for folders
    from PIL import Image, ImageOps
    shutil.rmtree(PEEK, ignore_errors=True)
    os.makedirs(PEEK)
    stamp = int(time.time())
    for i, path in enumerate(random.Random(3).sample(previews, min(60, len(previews)))):
        with Image.open(path) as im:
            im.draft("RGB", (160, 160))
            ImageOps.fit(ImageOps.exif_transpose(im).convert("RGB"), (64, 64)).save(os.path.join(PEEK, f"{i}.jpg"), quality=70)
        peeks.append(f"peek/{i}.jpg?{stamp}")

out = {
    "previews": peeks,
    "library": db.library_path, "photos_version": db.photos_version, "captions_available": with_caption,
    "counts": dict(n), "sorted_by_photos": dict(by_rule), "claude_calls": calls,
    "top_labels": labels.most_common(40),
}
save(os.path.join(WORK, "photos-report.json"), out)  # inside this repo (work/ is never committed)
if args.json:
    print(json.dumps(out, indent=1))
    sys.exit(0)

pct = lambda k: f"{100 * n[k] / max(1, n['all']):.0f}%"
print(f"Library: {db.library_path}")
print(f"  {n['all']} items: {n['photo']} photos, {n['video']} videos  (+{n['trash']} in Recently Deleted, left out)")
print(f"  Full-size original only in iCloud: {n['icloud_only']} ({pct('icloud_only')})")
print(f"  Preview on this Mac: {n['has_preview']} ({pct('has_preview')})")
print(f"  Photos' labels: {n['with_labels']} ({pct('with_labels')}); captions: "
      + (f"{n['with_caption']} ({pct('with_caption')})" if with_caption else "not in this library"))
print(f"  Screenshots: {n['screenshot']}")
print("Left out:")
for s in Skip:
    print(f"  {s.value:12} {n['skip_' + s.value]}")
print("Sorted by Photos' own analysis (no Claude needed):")
for r in rules:
    print(f"  {r.name:18} -> {r.key:10} {by_rule[r.name]}")
print(f"Left for Claude: {n['for_claude']} items, about {calls} Claude calls of {PER_CALL}")
print("Most common Photos labels:", ", ".join(f"{k} ({v})" for k, v in labels.most_common(25)) or "none")
