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
OVERRIDES = os.path.join(WORK, "overrides.json")  # moves made by hand in the dashboard
CATEGORIES = os.path.join(ROOT, "categories.json")                   # folder mode
CATEGORIES_PHOTOS = os.path.join(ROOT, "categories-photos.json")     # Photos albums mode: no People folder

IMG = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
VID = {".mov", ".mp4", ".m4v", ".3gp", ".avi", ".mkv", ".webm"}


ENV_FILE = os.path.join(ROOT, ".env")  # private settings and keys; never committed
CLAUDE_SETTINGS = ("CLAUDE_CODE_", "ANTHROPIC_", "CLAUDE_MODEL")  # .env lines passed on to the background `claude`


def clear_labels():
    """Labels, contact sheets and hand moves name items by their inventory id; a new inventory gives
    ids to different items, so they no longer match and go."""
    import shutil
    for f in (os.path.join(DATA, "labels.json"), os.path.join(DATA, "dupes.json"), JEV_OUT, OVERRIDES):
        if os.path.exists(f):
            os.remove(f)
    for d in (LABELS, os.path.join(WORK, "sheets"), os.path.join(WORK, "extras")):
        shutil.rmtree(d, ignore_errors=True)


def dotenv(path=ENV_FILE):
    """KEY=value lines from .env, values unquoted. Blank lines and # comments are skipped."""
    out = {}
    if os.path.exists(path):
        for line in open(path):
            k, sep, v = line.strip().partition("=")
            k = k.strip().removeprefix("export ").strip()
            if sep and k and not k.startswith("#"):
                out[k] = v.strip().strip('"').strip("'")
    return out


def setting(name, default=None):
    """A setting from the environment, else from .env, else the default."""
    return os.environ.get(name) or dotenv().get(name) or default


EFFORTS = ("low", "medium", "high", "xhigh", "max")  # Claude Code's --effort levels


def claude_effort():
    """How hard the background `claude` thinks: SORTER_EFFORT in the environment or .env, else low
    (not CLAUDE_EFFORT: the Claude app sets that for its own sessions, and it would leak in).
    Picking a folder for a photo is a quick visual call, and low keeps a big library cheap and fast."""
    level = setting("SORTER_EFFORT", "low")
    if level not in EFFORTS:
        raise ValueError(f"SORTER_EFFORT must be one of {', '.join(EFFORTS)}; it is {level!r}")
    return level


def claude_env():
    """The environment for the background `claude` calls: this one, plus any Claude settings in .env
    (for example CLAUDE_CODE_USE_FOUNDRY=1 and ANTHROPIC_FOUNDRY_API_KEY=... to use an Azure Foundry
    deployment instead of your Claude plan). .env wins, so the settings don't depend on how the server
    was started. CLAUDE_CODE_EFFORT_LEVEL is left out: it would override the --effort the sorter passes,
    so SORTER_EFFORT is the one place to set it."""
    extra = {k: v for k, v in dotenv().items() if k.startswith(CLAUDE_SETTINGS)}
    env = os.environ | extra
    env.pop("CLAUDE_CODE_EFFORT_LEVEL", None)
    return env


USAGE_LOG = os.path.join(WORK, "claude-usage.jsonl")  # schemas/claude-usage.v1.schema.json


def record_usage(script, model, effort, calls, files, tokens, cost_usd, seconds):
    """One line per run of Claude, so a sample run's numbers survive the log being replaced."""
    import datetime
    append_line(USAGE_LOG, {"version": 1, "at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                            "script": script, "model": model, "effort": effort, "calls": calls, "files": files,
                            "tokens": tokens, "cost_usd": round(cost_usd, 4), "seconds": round(seconds)})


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


def fits(category, kind):
    """A photo fits photo and "any" folders, a video fits video and "any" folders."""
    return category["kind"] in (kind, "any")


def resolve_labels(recs, cats, claude, jev, overrides):
    """One folder key per file id.

    claude: {id: key} from work/labels/*.json (Claude batches, and Photos' own rules in Photos mode)
    jev: {id: {"key", "confidence"}}; Jev wins when it is >= 70% confident, otherwise Claude
    overrides: {id: key}, moves made by hand in the dashboard; they win
    A missing or wrong-kind label goes to the last folder that fits the file's kind (the catch-all).
    Folders decided from Photos' own data only (from_photos) are never a label or a catch-all.
    Returns (labels, missing, fixed): how many had no label, and how many had a wrong-kind one.
    """
    labels, fixed, missing = {}, 0, 0
    pickable = {k: c for k, c in cats.items() if not c.get("from_photos")}
    for r in recs:
        k = str(r["id"])
        j = jev.get(k, {})
        pick = j.get("key") if j.get("confidence", 0) >= 0.7 or k not in claude else claude.get(k)
        pick = pick or claude.get(k)
        if pick is None:
            missing += 1
        if pick not in pickable or not fits(pickable[pick], r["kind"]):  # photos only in photo folders, videos in video folders
            fallback = [key for key, c in pickable.items() if fits(c, r["kind"])][-1]
            fixed += pick is not None
            pick = fallback
        labels[k] = pick
    for k, v in overrides.items():
        if k in labels and v in pickable:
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


def categories_doc(mode=None):
    """The whole folder-list file as a version 3 document: {"version": 3, "categories": [...], "extras": [...], ...}.
    Version 1 (folder mode, and Photos mode before the layout) is a plain list, and version 2 has no extras;
    both are read as version 3."""
    path = categories_file(mode)
    doc = load(path)
    if doc is None:
        raise FileNotFoundError(f"Missing folder list: {path}")
    if isinstance(doc, list):
        doc = {"version": 2, "categories": doc}
    if doc.get("version") not in (2, 3):
        raise ValueError(f"{os.path.basename(path)} has version {doc.get('version')!r}; this sorter reads versions 1 to 3")
    doc = {"extras": []} | doc | {"version": 3}
    cats = doc["categories"]
    keys = [c["key"] for c in cats + doc["extras"]]
    assert len(keys) == len(set(keys)), f"{os.path.basename(path)} has duplicate keys"
    for kind in ("photo", "video"):
        assert any(fits(c, kind) and not c.get("from_photos") for c in cats), \
            f"{os.path.basename(path)} needs at least one folder that takes {kind}s"
    return doc


def categories(mode=None):
    return categories_doc(mode)["categories"]


def save_categories(mode, cats):
    """Write a new folder list, keeping the file's own shape (a list in version 1, a document from version 2 on)."""
    path = categories_file(mode)
    doc = load(path)
    save(path, dict(doc, categories=cats) if isinstance(doc, dict) else cats)
