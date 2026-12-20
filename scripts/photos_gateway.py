"""Write side of the Photos albums mode: the only module that changes anything in Photos.

It does exactly these things, through Photos' own scripting (photoscript), and nothing else:
  1. find or create one top-level folder (for example "Photo Sorter")
  2. find or create an album inside that folder
  3. add existing library items to such an album
It never removes items from an album, deletes albums, folders or photos, imports, edits metadata
or downloads from iCloud. tests/test_photos_gateway.py reads this file and fails if it calls
anything outside that list.

Photos' scripting always works on the library Photos last opened, so apply_albums.py checks that
it is the planned library before calling add().
"""
from __future__ import annotations

from typing import Protocol

from photos_library import PhotoUUID, last_opened_library_path

BATCH = 10  # items per add call, as osxphotos does
PHOTO_ID_SUFFIX = "/L0/001"  # Photos' scripting id for a media item is "<uuid>/L0/001"


class PhotosGateway(Protocol):
    def last_opened_library(self) -> str | None: ...
    def photo_exists(self, uuid: PhotoUUID) -> bool: ...
    def folder_exists(self, folder: str) -> bool: ...
    def ensure_folder(self, folder: str) -> None: ...
    def album_members(self, folder: str, album: str) -> set[PhotoUUID]: ...
    def add(self, folder: str, album: str, uuids: list[PhotoUUID]) -> int: ...


def _to_uuid(media_id: str) -> PhotoUUID:
    return PhotoUUID(media_id.split("/", 1)[0])


class PhotoScriptGateway:
    """The real gateway. Creating it starts Photos if it isn't running and waits until it is ready."""

    def __init__(self):
        import photoscript
        from osxphotos.photosalbum import get_unicode_variants
        from photoscript.script_loader import run_script
        self._run = run_script
        self._variants = get_unicode_variants  # "é" can be stored two ways; match either, never make a twin
        self._library = photoscript.PhotosLibrary()
        self._albums = {}

    def last_opened_library(self) -> str | None:
        return last_opened_library_path()

    def photo_exists(self, uuid: PhotoUUID) -> bool:
        return bool(self._run("photoExists", uuid + PHOTO_ID_SUFFIX))

    def _folder(self, name: str):
        for variant in self._variants(name):
            folder = self._library.folder(variant, top_level=True)
            if folder is not None:
                return folder
        return None

    def folder_exists(self, folder: str) -> bool:
        return self._folder(folder) is not None

    def ensure_folder(self, folder: str) -> None:
        if self._folder(folder) is None:
            self._library.create_folder(folder)

    def _album(self, folder: str, album: str, create: bool):
        if (folder, album) in self._albums:
            return self._albums[(folder, album)]
        parent = self._folder(folder)
        if parent is None:
            raise RuntimeError(f'The folder "{folder}" is missing in Photos.')
        found = None
        for variant in self._variants(album):
            found = parent.album(variant)
            if found is not None:
                break
        if found is None and create:
            found = parent.create_album(album)
        if found is not None:
            self._albums[(folder, album)] = found
        return found

    def album_members(self, folder: str, album: str) -> set[PhotoUUID]:
        found = self._album(folder, album, create=False)
        if found is None:
            return set()
        return {_to_uuid(i) for i in self._run("albumPhotes", found.id)}

    def add(self, folder: str, album: str, uuids: list[PhotoUUID]) -> int:
        if not uuids:
            return 0
        if len(uuids) > BATCH:
            raise ValueError(f"add() takes at most {BATCH} items at a time, got {len(uuids)}")
        target = self._album(folder, album, create=True)
        added = self._run("albumAdd", target.id, [u + PHOTO_ID_SUFFIX for u in uuids])
        return len(added)
