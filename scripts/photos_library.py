"""Read side of the Photos albums mode: the only module that opens a Photos library for reading.

It never opens the library's own databases. It copies them (database/ and Photos' caption database)
into a temporary snapshot, points osxphotos at the snapshot, and deletes the snapshot afterwards.
Even a read-only SQLite reader updates a database's "-shm" coordination file, and osxphotos opens
the caption database read-write, so reading the live files would not be strictly hands-off.
Preview images are read from the library in place, read-only. Nothing is downloaded from iCloud.

Importing osxphotos compiles Photos' AppleScript dictionary, so this needs a normal Terminal
(not a sandboxed shell) and macOS.
"""
from __future__ import annotations

import contextlib
import datetime
import os
import sys
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from enum import Enum
from typing import Iterator, Literal, NewType

from common import assert_outside_photos_library

PhotoUUID = NewType("PhotoUUID", str)
Kind = Literal["photo", "video"]
PREVIEW_EXTS = (".jpeg", ".jpg", ".heic", ".png")


class Skip(str, Enum):
    """Why an item is left out of the sort. Every skip is counted and shown, never silent."""
    HIDDEN = "hidden"            # in the Hidden album
    SHARED = "shared"            # shared-album or "Shared with You" item not saved to the library
    NO_PREVIEW = "no_preview"    # no preview on this Mac; we never download from iCloud


@dataclass(frozen=True)
class PhotoFacts:
    """Everything the sorter needs to know about one Photos item, as plain data."""
    uuid: PhotoUUID
    filename: str
    kind: Kind
    width: int
    height: int
    bytes: int                   # size of the original, wherever it is stored
    taken: int | None            # unix seconds
    preview: str | None          # largest local preview image, None if Photos has none on this Mac
    icloud_only: bool            # the full-size original is not on this Mac
    selfie: bool
    screenshot: bool
    screen_recording: bool
    pets: tuple[str, ...]
    document_types: tuple[str, ...]
    id_document_types: tuple[str, ...]
    labels: tuple[str, ...]
    caption: str
    persons: tuple[str, ...]     # named people (and named pets) Photos found in it
    skip: Skip | None
    # Photos' own organization, for albums beyond the folder categories (all default to empty)
    trip: bool = False           # part of a trip Photos detected
    holidays: tuple[str, ...] = ()
    events: tuple[str, ...] = ()       # e.g. "Concert", "Birthday"
    activities: tuple[str, ...] = ()
    seasons: tuple[str, ...] = ()
    moment: str | None = None    # Photos' moment (a time-and-place group): "<title>|<subtitle>", if titled
    favorite: bool = False       # hearted in Photos
    score: float | None = None   # Photos' overall quality score (higher is better), None if not analyzed

    @property
    def place(self) -> str:
        """The moment's title (a place, like "Cape Cod"), or ""."""
        return self.moment.split("|")[0].strip() if self.moment else ""


class LibraryNotFound(Exception):
    pass


def system_library_path() -> str:
    """The System Photo Library: the only library that syncs with iCloud Photos."""
    from osxphotos.utils import get_system_library_path
    path = get_system_library_path()
    if not path:
        raise LibraryNotFound("Could not find your System Photo Library. Open Photos once, then try again.")
    return path


PICTURES = os.path.expanduser("~/Pictures")


def libraries_in(folder: str = PICTURES) -> list[str]:
    """Every .photoslibrary directly in this folder, by name."""
    if not os.path.isdir(folder):
        return []
    return sorted(os.path.join(folder, n) for n in os.listdir(folder)
                  if n.lower().endswith(".photoslibrary") and os.path.isdir(os.path.join(folder, n)))


def choose_library(given: str | None = None, folder: str = PICTURES, ask=input, interactive=None, say=print) -> str:
    """The library to use: --library when given; else the only library in ~/Pictures; else ask which one
    (numbered, the System Photo Library first) when someone is at the keyboard; else the System Photo Library.
    A library whose name says "backup" is listed last and marked, so it isn't opened by mistake."""
    if given:
        return given
    found = libraries_in(folder)
    try:
        system = system_library_path()
    except LibraryNotFound:
        system = None
    if system and not any(same_library(system, f) for f in found):
        found.insert(0, system)
    if len(found) == 1:
        return found[0]
    if not found:
        if system:
            return system
        raise LibraryNotFound(f"No Photos library in {folder}. Pass one with --library PATH.")
    interactive = sys.stdin.isatty() if interactive is None else interactive
    if not interactive:
        if system:
            return system
        raise LibraryNotFound(f"There are {len(found)} Photos libraries in {folder}. Pass one with --library PATH.")
    found.sort(key=lambda f: (not (system and same_library(f, system)), "backup" in os.path.basename(f).lower(), f))
    say("Which Photos library?")
    for n, f in enumerate(found, 1):
        note = "  (your System Photo Library: the one iCloud syncs)" if system and same_library(f, system) else \
            "  (looks like a backup: best left unopened)" if "backup" in os.path.basename(f).lower() else ""
        say(f"  {n}. {os.path.basename(f)}{note}")
    while True:
        answer = ask(f"Type 1-{len(found)} and press Return: ").strip()
        if answer.isdigit() and 1 <= int(answer) <= len(found):
            return found[int(answer) - 1]
        say(f"Please type a number from 1 to {len(found)}.")


def last_opened_library_path() -> str | None:
    """The library Photos opens (and the one its scripting changes)."""
    from osxphotos.utils import get_last_library_path
    return get_last_library_path()


def same_library(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    return os.path.realpath(a.rstrip("/")) == os.path.realpath(b.rstrip("/"))


CAPTIONS_DIR = os.path.join("private", "com.apple.mediaanalysisd", "MediaAnalysis")


def _copy_tree(src: str, dst: str, top_level_files_only: bool = False):
    """Copy without writing to src. On APFS `cp -c` makes instant clones; elsewhere a normal copy."""
    assert_outside_photos_library(dst)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if top_level_files_only:
        os.makedirs(dst, exist_ok=True)
        for name in os.listdir(src):
            if os.path.isfile(os.path.join(src, name)):
                shutil.copy2(os.path.join(src, name), os.path.join(dst, name))
        return
    if subprocess.run(["cp", "-c", "-R", src, dst], capture_output=True).returncode != 0:
        shutil.rmtree(dst, ignore_errors=True)
        shutil.copytree(src, dst)


@contextlib.contextmanager
def open_library(path: str):
    """Yields an osxphotos.PhotosDB that reads a temporary snapshot of the library's databases.

    Raises LibraryNotFound with a plain message when the path is not a library or macOS blocks it.
    """
    import osxphotos
    path = os.path.realpath(os.path.expanduser(path)).rstrip("/")
    if not path.endswith(".photoslibrary") or not os.path.isdir(path):
        raise LibraryNotFound(f"Not a Photos library: {path}")
    try:  # macOS privacy protection shows up as "Operation not permitted" on the database itself
        with open(os.path.join(path, "database", "Photos.sqlite"), "rb") as f:
            f.read(16)
    except PermissionError as e:
        raise LibraryNotFound("macOS blocked reading the Photos library. Give the app that runs the sorter "
                              "(Terminal, or Claude) Full Disk Access in System Settings > Privacy & Security, "
                              "quit and reopen it, then try again.") from e
    with tempfile.TemporaryDirectory(prefix="photo-sorter-") as tmp:
        snap = os.path.join(tmp, "snapshot")  # deliberately not named .photoslibrary
        _copy_tree(os.path.join(path, "database"), os.path.join(snap, "database"))
        if os.path.isdir(os.path.join(path, CAPTIONS_DIR)):
            _copy_tree(os.path.join(path, CAPTIONS_DIR), os.path.join(snap, CAPTIONS_DIR), top_level_files_only=True)
        yield osxphotos.PhotosDB(dbfile=os.path.join(snap, "database", "Photos.sqlite"), library_path=path)


def _preview(p) -> str | None:
    for path in p.path_derivatives:  # largest first
        if path.lower().endswith(PREVIEW_EXTS) and os.path.isfile(path):
            return path
    return None


def _skip(p, preview: str | None) -> Skip | None:
    if p.hidden:
        return Skip.HIDDEN
    if p.shared or (p.syndicated and not p.saved_to_library):
        return Skip.SHARED
    if preview is None:
        return Skip.NO_PREVIEW
    return None


def captions_available(db) -> bool:
    """Photos keeps its generated captions in a separate analysis database that not every library has.
    osxphotos looks for it two levels up from the database it reads, which here is the snapshot."""
    root = os.path.dirname(os.path.dirname(db.db_path))
    return any(os.path.isfile(os.path.join(root, CAPTIONS_DIR, n)) for n in ("MediaAnalysis.sqlite", "mediaanalysis.db"))


def _moment(p) -> str | None:
    m = p.moment_info
    if m is None or not (m.title or m.subtitle):
        return None
    return f"{m.title or ''}|{m.subtitle or ''}"


def _taken(date) -> int | None:
    """Unix seconds, or None when Photos has no date: it stores that as the very start of 1970 (UTC)."""
    if not isinstance(date, datetime.datetime):
        return None
    t = int(date.timestamp())
    return None if t == 0 else t


def _score(p) -> float | None:
    s = p.score
    return float(s.overall) if s is not None and s.overall is not None else None


def facts(p, with_caption: bool) -> PhotoFacts:
    si = p.search_info
    preview = _preview(p)
    taken = p.date
    return PhotoFacts(
        uuid=PhotoUUID(p.uuid),
        filename=p.original_filename or p.filename,
        kind="video" if p.ismovie else "photo",
        width=int(p.width or 0),
        height=int(p.height or 0),
        bytes=int(p.original_filesize or 0),
        taken=_taken(taken),
        preview=preview,
        icloud_only=bool(p.ismissing),
        selfie=bool(p.selfie),
        screenshot=bool(p.screenshot),
        screen_recording=bool(p.screen_recording),
        pets=tuple(si.pets) if si else (),
        document_types=tuple(si.document_types) if si else (),
        id_document_types=tuple(si.id_document_types) if si else (),
        labels=tuple(si.labels) if si else (),
        caption=(p.ai_caption or "") if with_caption else "",
        persons=tuple(n for n in p.persons if n and n != "_UNKNOWN_"),
        skip=_skip(p, preview),
        trip=bool(si and si.trip),
        holidays=tuple(si.holidays) if si else (),
        events=tuple(dict.fromkeys(list(si.events) + list(si.event_types))) if si else (),
        activities=tuple(si.activities) if si else (),
        seasons=tuple(si.season) if si and isinstance(si.season, list) else ((si.season,) if si and si.season else ()),
        moment=_moment(p),
        favorite=bool(p.favorite),
        score=_score(p),
    )


def items(db, with_caption: bool | None = None) -> Iterator[PhotoFacts]:
    """Every photo and video in the library except Recently Deleted (osxphotos leaves those out)."""
    if with_caption is None:
        with_caption = captions_available(db)
    for p in db.photos():
        yield facts(p, with_caption)


def _folder_paths(folders, parent=()) -> Iterator[tuple[str, ...]]:
    for f in folders:
        path = parent + (f.title,)
        yield path
        yield from _folder_paths(f.subfolders, path)


def existing_albums(db) -> dict:
    """Your albums and folders (schemas/existing-albums.v1.schema.json). Shared and smart albums are left out:
    osxphotos' album_info lists only your own regular albums."""
    albums = []
    for a in db.album_info:
        dates = [int(p.date.timestamp()) for p in a.photos if isinstance(p.date, datetime.datetime)]
        albums.append({"uuid": a.uuid, "title": a.title or "", "folder": list(a.folder_names), "count": len(a.photos),
                       "start": min(dates, default=None), "end": max(dates, default=None),
                       "members": [p.uuid for p in a.photos]})
    return {"version": 1, "library": db.library_path, "folders": [list(p) for p in _folder_paths(db.folder_info)],
            "albums": albums}
