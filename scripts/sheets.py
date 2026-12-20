"""Contact sheets for Claude to look at.  python scripts/sheets.py [--sample]

Default: every file, 30 per sheet, each tagged with its id -> work/sheets/sheet_NN.jpg,
plus sheet_NN.json (the ids on that sheet, in order) for label_claude.py.
--sample: 3 sheets of random files -> work/sample/, used to suggest folders that fit the library.
Videos are tagged "VIDEO 12s", PNGs and Photos' screenshots "PNG" (usually screenshots).
Photos mode: items Photos' own analysis already sorted (photos_rules.py) get no sheet, and
sheet_NN.txt lists what Photos knows about the rest ("<id>: caption ...; labels: ...").
"""
import os, random, shutil, sys

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(__file__))
from common import DATA, THUMBS, WORK, categories, load, save
from photos_rules import rule_labels

sample = "--sample" in sys.argv
recs = load(os.path.join(DATA, "inventory.json"))
out = os.path.join(WORK, "sample" if sample else "sheets")
if os.path.isdir(out):
    shutil.rmtree(out)
os.makedirs(out)
if sample:
    recs = random.Random(1).sample(recs, min(90, len(recs)))
else:
    decided = rule_labels(recs, categories())  # empty in folder mode
    recs = [r for r in recs if str(r["id"]) not in decided]

font = None
for f in ("/System/Library/Fonts/Helvetica.ttc", "arial.ttf", "DejaVuSans.ttf"):
    try:
        font = ImageFont.truetype(f, 22)
        break
    except OSError:
        pass
font = font or ImageFont.load_default()

C, N = 230, 30
for s in range(0, len(recs), N):
    chunk = recs[s:s + N]
    im = Image.new("RGB", (6 * C, 5 * C), "white")
    d = ImageDraw.Draw(im)
    for k, r in enumerate(chunk):
        x, y = (k % 6) * C, (k // 6) * C
        im.paste(Image.open(os.path.join(THUMBS, f"{r['id']}.jpg")).resize((C - 8, C - 8)), (x + 4, y + 4))
        tag = str(r["id"])
        if r["kind"] == "video":
            tag += f" VIDEO {r['duration']:.0f}s" if r.get("duration") else " VIDEO"
        elif r["ext"] == ".png" or r.get("photos", {}).get("screenshot"):
            tag += " PNG"
        d.rectangle((x + 4, y + 4, x + 14 + 13 * len(tag), y + 32), fill="black")
        d.text((x + 8, y + 6), tag, fill="yellow", font=font)
    im.save(os.path.join(out, f"sheet_{s // N:02d}.jpg"), quality=82)
    if not sample:
        save(os.path.join(out, f"sheet_{s // N:02d}.json"), [r["id"] for r in chunk])
        lines = [f"{r['id']}: {r['hints']}" for r in chunk if r.get("hints")]
        if lines:
            with open(os.path.join(out, f"sheet_{s // N:02d}.txt"), "w") as f:
                f.write("\n".join(lines) + "\n")
n = len(range(0, len(recs), N))
print(f"{n} sheets in {os.path.relpath(out)}")
