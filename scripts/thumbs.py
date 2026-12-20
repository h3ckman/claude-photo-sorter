"""Previews for the dashboard and the contact sheets, shared by scan.py and scan_photos.py.

  dashboard/data/thumbs/<id>.jpg   256px square, what Claude looks at
  dashboard/data/mini/<id>.jpg      72px square, for the animation
"""
import os, shutil

from PIL import Image, ImageOps
import imagehash

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass

from common import DATA, THUMBS

MINI = os.path.join(DATA, "mini")  # 72px copies for the animation, so hundreds can move smoothly


def reset():
    for d in (THUMBS, MINI):
        if os.path.isdir(d):
            shutil.rmtree(d)
        os.makedirs(d)


def square(im, size=256):
    im = im.convert("RGB")
    s = min(im.size)
    left, top = (im.width - s) // 2, (im.height - s) // 2
    return im.crop((left, top, left + s, top + s)).resize((size, size))


def thumb_path(i):
    return os.path.join(THUMBS, f"{i}.jpg")


def from_image(i, path):
    """Writes both previews of an image file. Returns its (width, height)."""
    with Image.open(path) as im:
        size = im.size
        im.draft("RGB", (512, 512))
        square(ImageOps.exif_transpose(im)).save(thumb_path(i), quality=80)
    return size


def finish(i):
    """After thumbs/<id>.jpg exists: the 72px copy, and its perceptual hash (for look-alike duplicates)."""
    with Image.open(thumb_path(i)) as t:
        t.convert("RGB").resize((72, 72)).save(os.path.join(MINI, f"{i}.jpg"), quality=72)
        return str(imagehash.phash(t))


def placeholder(i, color):
    Image.new("RGB", (256, 256), color).save(thumb_path(i))
    Image.new("RGB", (72, 72), color).save(os.path.join(MINI, f"{i}.jpg"))
