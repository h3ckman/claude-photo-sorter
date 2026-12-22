"""Write side of the Photos albums mode: the only module that changes anything in Photos.

It does exactly these things, through Photos' own scripting (photoscript), and nothing else:
  1. find or create a top-level folder ("Trips"), or a folder one level inside one ("Best of/2024")
  2. find or create an album at the top level or inside such a folder
  3. list an album's items, and add existing library items to an album
  4. rename an album, only when its current name is the one expected
  5. check which folder an album or folder sits in, and whether Photos is open
It never removes items from an album, deletes or moves albums, folders or photos, imports, edits
metadata or downloads from iCloud. tests/test_safety.py reads this file and fails if it calls
anything outside that list.

Albums are named by Photos' album uuid (the one osxphotos reports), so an album keeps its identity
when you rename it or drag it into a folder. Photos' scripting always works on the library Photos
last opened, so apply_albums.py checks that it is the planned library before any change.
"""
from __future__ import annotations

from typing import Protocol

from photos_library import PhotoUUID, last_opened_library_path

BATCH = 10  # items per add call, as osxphotos does
PHOTO_ID_SUFFIX = "/L0/001"  # Photos' scripting id for a media item is "<uuid>/L0/001"
ALBUM_ID_SUFFIX = "/L0/040"  # ... and for an album "<uuid>/L0/040"

# Our own AppleScript: make an album or a folder inside a folder, and read a folder's parent.
# photoscript's way of making things in a folder (a script compiled at run time, inside a retry loop)
# puts them at the top level when the folder was made moments before, in Photos 11 (macOS 26); this
# plain form lands inside (tests/manual/probe_album_folders.py, steps J1-J4 and L).
# A folder inside a folder can only be reached through its parent (folder id SUB of folder id TOP).
# Names arrive as parameters, never pasted into the script text.
OWN_SCRIPT = """
on theFolder(topID, subID)
    tell application "Photos"
        if subID is "" then return folder id topID
        return folder id subID of folder id topID
    end tell
end theFolder

on makeAlbumInFolder(albumName, topID, subID)
    set target to theFolder(topID, subID)
    tell application "Photos" to return id of (make new album named albumName at target)
end makeAlbumInFolder

on makeFolderInFolder(folderName, topID)
    set target to theFolder(topID, "")
    tell application "Photos" to return id of (make new folder named folderName at target)
end makeFolderInFolder

on folderParentID(topID, subID)
    try
        set target to theFolder(topID, subID)
        tell application "Photos" to return id of parent of target
    on error
        return ""
    end try
end folderParentID
"""


class PhotosGateway(Protocol):
    def last_opened_library(self) -> str | None: ...
    def photo_exists(self, uuid: PhotoUUID) -> bool: ...
    def folder_exists(self, folder: str) -> bool: ...
    def ensure_folder(self, folder: str) -> None: ...
    def find_album(self, folder: str | None, name: str) -> str | None: ...
    def create_album(self, folder: str | None, name: str) -> str: ...
    def album_in_folder(self, album: str, folder: str) -> bool: ...
    def folder_in_place(self, folder: str) -> bool: ...
    def album_exists(self, album: str) -> bool: ...
    def album_name(self, album: str) -> str: ...
    def album_members(self, album: str) -> set[PhotoUUID]: ...
    def add(self, album: str, uuids: list[PhotoUUID]) -> int: ...
    def rename_album(self, album: str, old: str, new: str) -> None: ...


class NameChanged(Exception):
    """An album no longer has the name the plan expected, so it wasn't renamed."""


class PhotosNotOpen(Exception):
    """Photos isn't running. Started by a script, a big library can take longer to load than Photos'
    scripting waits, which ends in a confusing "User canceled (-128)"; so the person opens it first."""


def _to_uuid(media_id: str) -> str:
    return media_id.split("/", 1)[0]


class PhotoScriptGateway:
    """The real gateway. Photos must already be open (PhotosNotOpen otherwise)."""

    def __init__(self):
        import photoscript
        from osxphotos.photosalbum import get_unicode_variants
        from applescript import AppleScript
        from photoscript.script_loader import run_script
        self._run = run_script
        self._own = AppleScript(OWN_SCRIPT)
        self._variants = get_unicode_variants  # "é" can be stored two ways; match either, never make a twin
        if not self._run("photosLibraryIsRunning"):
            raise PhotosNotOpen("Photos isn't open. Open Photos, wait until your photos show, then run this again.")
        self._library = photoscript.PhotosLibrary()

    def last_opened_library(self) -> str | None:
        return last_opened_library_path()

    def photo_exists(self, uuid: PhotoUUID) -> bool:
        return bool(self._run("photoExists", uuid + PHOTO_ID_SUFFIX))

    def _folder(self, path: str):
        """The folder at "Top" or "Top/Sub" (one level down at most), or None."""
        found = self._folders(path)
        return found[-1] if found else None

    def _folders(self, path: str):
        """[top] or [top, sub] photoscript folders for "Top" or "Top/Sub", or None."""
        parts = path.split("/")
        if len(parts) > 2:
            raise ValueError(f'Folders go one level deep at most, not "{path}".')
        top = next((f for v in self._variants(parts[0]) if (f := self._library.folder(v, top_level=True)) is not None), None)
        if top is None or len(parts) == 1:
            return [top] if top is not None else None
        sub = next((f for v in self._variants(parts[1]) if (f := top.folder(v)) is not None), None)
        return [top, sub] if sub is not None else None

    def _ids(self, path: str) -> tuple[str, str]:
        """(top folder id, subfolder id or "") for our own script."""
        found = self._folders(path)
        if found is None:
            raise RuntimeError(f'The folder "{path}" is missing in Photos.')
        return found[0].id, (found[1].id if len(found) == 2 else "")

    def folder_exists(self, folder: str) -> bool:
        return self._folders(folder) is not None

    def ensure_folder(self, folder: str) -> None:
        """Makes the folder if it's missing. "Top/Sub" needs "Top" to exist already."""
        if self._folders(folder) is not None:
            return
        if "/" not in folder:
            self._library.create_folder(folder)
            return
        top, sub = folder.split("/")
        self._own.call("makeFolderInFolder", sub, self._ids(top)[0])

    def folder_in_place(self, folder: str) -> bool:
        """Whether "Top/Sub" sits inside "Top" (a top-level folder is always in place)."""
        found = self._folders(folder)
        if found is None or len(found) == 1:
            return found is not None
        parent = self._own.call("folderParentID", *self._ids(folder))
        return bool(parent) and _to_uuid(str(parent)) == found[0].uuid

    def find_album(self, folder: str | None, name: str) -> str | None:
        parent = self._folder(folder) if folder else None
        if folder and parent is None:
            return None
        for variant in self._variants(name):
            found = parent.album(variant) if parent else self._library.album(variant, top_level=True)
            if found is not None:
                return _to_uuid(found.id)
        return None

    def create_album(self, folder: str | None, name: str) -> str:
        parent = self._folder(folder) if folder else None
        if folder and parent is None:
            raise RuntimeError(f'The folder "{folder}" is missing in Photos (was it deleted or moved in Photos while this ran?). '
                               "Leave the Photos sidebar alone during a run; running again makes it anew.")
        if parent is None:
            return _to_uuid(self._library.create_album(name).id)
        return _to_uuid(str(self._own.call("makeAlbumInFolder", name, *self._ids(folder))))

    def album_in_folder(self, album: str, folder: str) -> bool:
        """Whether the album sits directly inside this folder ("Top" or "Top/Sub"). Photos 11 (macOS 26)
        was seen making albums at the top level when asked to make them inside a folder."""
        parent, home = self._run("albumParent", album + ALBUM_ID_SUFFIX), self._folder(folder)
        return bool(parent) and home is not None and _to_uuid(str(parent)) == home.uuid

    def album_exists(self, album: str) -> bool:
        return bool(self._run("albumExists", album + ALBUM_ID_SUFFIX))

    def album_name(self, album: str) -> str:
        return self._run("albumName", album + ALBUM_ID_SUFFIX) or ""

    def album_members(self, album: str) -> set[PhotoUUID]:
        return {PhotoUUID(_to_uuid(i)) for i in self._run("albumPhotes", album + ALBUM_ID_SUFFIX)}

    def add(self, album: str, uuids: list[PhotoUUID]) -> int:
        if not uuids:
            return 0
        if len(uuids) > BATCH:
            raise ValueError(f"add() takes at most {BATCH} items at a time, got {len(uuids)}")
        added = self._run("albumAdd", album + ALBUM_ID_SUFFIX, [u + PHOTO_ID_SUFFIX for u in uuids])
        return len(added)

    def rename_album(self, album: str, old: str, new: str) -> None:
        current = self.album_name(album)
        if current != old:
            raise NameChanged(f'The album "{current}" was expected to be named "{old}"; it was not renamed.')
        if self._run("albumSetName", album + ALBUM_ID_SUFFIX, new) != new:
            raise RuntimeError(f'Photos did not rename "{old}" to "{new}".')
