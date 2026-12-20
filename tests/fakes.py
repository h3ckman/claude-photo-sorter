"""A stand-in for Photos, for testing apply_albums.py without touching any library."""
from photos_gateway import BATCH


class FakeGateway:
    def __init__(self, library, photos, folders=None, fail_on_add=None):
        self.library = library
        self.photos = set(photos)
        self.folders = {f: {a: set(m) for a, m in albums.items()} for f, albums in (folders or {}).items()}
        self.fail_on_add = fail_on_add  # raise on this add call (1-based)
        self.calls = []

    def last_opened_library(self):
        return self.library

    def photo_exists(self, uuid):
        self.calls.append(("photo_exists", uuid))
        return uuid in self.photos

    def folder_exists(self, folder):
        return folder in self.folders

    def ensure_folder(self, folder):
        self.calls.append(("ensure_folder", folder))
        self.folders.setdefault(folder, {})

    def album_members(self, folder, album):
        return set(self.folders.get(folder, {}).get(album, set()))

    def add(self, folder, album, uuids):
        assert 0 < len(uuids) <= BATCH
        adds = sum(1 for c in self.calls if c[0] == "add") + 1
        self.calls.append(("add", folder, album, tuple(uuids)))
        if adds == self.fail_on_add:
            raise RuntimeError("Photos stopped answering")
        unknown = [u for u in uuids if u not in self.photos]
        if unknown:
            raise RuntimeError(f"Can't get media item id {unknown[0]}")
        self.folders[folder].setdefault(album, set()).update(uuids)
        return len(uuids)

    def writes(self):
        return [c for c in self.calls if c[0] in ("ensure_folder", "add")]
