"""Contact sheets for Claude: a grid of previews, each tagged with a yellow number (V for a video).

Claude shrinks any image over about 1,500 px on its long side, and an image costs tokens by its size,
so a sheet stays near 1,200 px: smaller tiles put more items on a sheet for the same tokens.
"""
from __future__ import annotations

import os

from PIL import Image, ImageDraw, ImageFont

from common import THUMBS

# tiles across x down, and tile size in px: about 1,200 px square
SIZES = {"small": (8, 8, 150), "medium": (7, 7, 170), "large": (6, 5, 230)}

_font = None


def _tag_font():
    global _font
    if _font is None:
        for f in ("/System/Library/Fonts/Helvetica.ttc", "arial.ttf", "DejaVuSans.ttf"):
            try:
                _font = ImageFont.truetype(f, 16)
                break
            except OSError:
                pass
        _font = _font or ImageFont.load_default()
    return _font


def per_sheet(size: str) -> int:
    cols, rows, _ = SIZES[size]
    return cols * rows


def has_preview(rec) -> bool:
    return os.path.exists(os.path.join(THUMBS, f"{rec['id']}.jpg"))


def draw(recs: list[dict], path: str, size: str = "small", first: int = 1) -> None:
    """One sheet of up to per_sheet(size) items, numbered from `first`."""
    cols, rows, tile = SIZES[size]
    assert len(recs) <= cols * rows, f"{len(recs)} items don't fit a {size} sheet"
    im = Image.new("RGB", (cols * tile, (len(recs) + cols - 1) // cols * tile), "black")
    d = ImageDraw.Draw(im)
    for i, r in enumerate(recs):
        x, y = (i % cols) * tile, (i // cols) * tile
        im.paste(Image.open(os.path.join(THUMBS, f"{r['id']}.jpg")).convert("RGB").resize((tile - 4, tile - 4)), (x + 2, y + 2))
        tag = str(first + i) + (" V" if r.get("kind") == "video" else "")
        d.rectangle((x + 2, y + 2, x + 8 + 10 * len(tag), y + 22), fill="yellow")
        d.text((x + 5, y + 3), tag, fill="black", font=_tag_font())
    im.save(path, quality=80)
