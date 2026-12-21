"""Shared paths and helpers. Everything the tool writes lives inside this repo:
  dashboard/data/   inventory, thumbnails, labels (what the dashboard reads)
  work/             contact sheets and raw labels (scratch)
Your original photos are only ever read, never changed.
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "dashboard", "data")
THUMBS = os.path.join(DATA, "thumbs")
WORK = os.path.join(ROOT, "work")
LABELS = os.path.join(WORK, "labels")      # Claude writes one JSON per batch here
JEV_OUT = os.path.join(WORK, "jev.json")   # Jev labels (optional)
CATEGORIES = os.path.join(ROOT, "categories.json")                   # folder mode
CATEGORIES_PHOTOS = os.path.join(ROOT, "categories-photos.json")     # Photos albums mode: no People folder

IMG = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
VID = {".mov", ".mp4", ".m4v", ".3gp", ".avi", ".mkv", ".webm"}


class InsidePhotosLibrary(Exception):
    """Raised before any write that would land inside a Photos library package."""


def assert_outside_photos_library(path):
    """This tool never writes into a .photoslibrary: Photos (and iCloud) own everything in there."""
    parts = os.path.realpath(os.path.expanduser(path)).split(os.sep)
    if any(p.lower().endswith(".photoslibrary") for p in parts):
        raise InsidePhotosLibrary(f"Refusing to write inside a Photos library: {path}")


def load(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path) as f:
        return json.load(f)


def save(path, obj):
    assert_outside_photos_library(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f, indent=1)


def append_line(path, obj):
    """Append one JSON object as a line (an append-only log)."""
    assert_outside_photos_library(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(obj) + "\n")


def resolve_labels(recs, cats, claude, jev, overrides):
    """One folder key per file id.

    claude: {id: key} from work/labels/*.json (Claude batches, and Photos' own rules in Photos mode)
    jev: {id: {"key", "confidence"}}; Jev wins when it is >= 70% confident, otherwise Claude
    overrides: {id: key}, moves made by hand in the dashboard; they win
    A missing or wrong-kind label goes to the last folder of the file's kind (the catch-all).
    Returns (labels, missing, fixed): how many had no label, and how many had a wrong-kind one.
    """
    labels, fixed, missing = {}, 0, 0
    for r in recs:
        k = str(r["id"])
        j = jev.get(k, {})
        pick = j.get("key") if j.get("confidence", 0) >= 0.7 or k not in claude else claude.get(k)
        pick = pick or claude.get(k)
        if pick is None:
            missing += 1
        if pick not in cats or cats[pick]["kind"] != r["kind"]:  # photos only in photo folders, videos in video folders
            fallback = [c for c in cats.values() if c["kind"] == r["kind"]][-1]["key"]
            fixed += pick is not None
            pick = fallback
        labels[k] = pick
    for k, v in overrides.items():
        if k in labels and v in cats:
            labels[k] = v
    return labels, missing, fixed


def library_mode():
    """"photos" when the current library is a Photos library (scan_photos.py ran), else "folder"."""
    return load(os.path.join(DATA, "source.json"), {}).get("mode") or "folder"


def categories_file(mode=None):
    """Each mode has its own folder list. Photos mode leaves people to Photos' People view, so its list
    files photos of people by what's happening instead."""
    mode = mode or library_mode()
    if mode not in ("folder", "photos"):
        raise ValueError(f'Unknown mode {mode!r}: expected "folder" or "photos"')
    return CATEGORIES_PHOTOS if mode == "photos" else CATEGORIES


def categories(mode=None):
    path = categories_file(mode)
    cats = load(path)
    if cats is None:
        raise FileNotFoundError(f"Missing folder list: {path}")
    keys = [c["key"] for c in cats]
    assert len(keys) == len(set(keys)), f"{os.path.basename(path)} has duplicate keys"
    for kind in ("photo", "video"):
        assert any(c["kind"] == kind for c in cats), f"{os.path.basename(path)} needs at least one {kind} folder"
    return cats
