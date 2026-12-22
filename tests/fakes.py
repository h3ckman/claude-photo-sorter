"""A stand-in for Photos, for testing apply_albums.py without touching any library."""
import uuid as uuidlib

from photos_gateway import BATCH, NameChanged


class FakeGateway:
    """folders: {folder name}; albums: {album uuid: {"name", "folder" (None: top level), "items": set}}."""

    def __init__(self, library, photos, folders=(), albums=None, fail_on_add=None, misplace=False, misplace_folders=False):
        self.library = library
        self.photos = set(photos)
        self.folders = set(folders)
        self.albums = {u: dict(a, items=set(a.get("items", ()))) for u, a in (albums or {}).items()}
        self.fail_on_add = fail_on_add  # raise on this add call (1-based)
        self.misplace = misplace  # make albums at the top level whatever folder is asked, as Photos 11 did
        self.misplace_folders = misplace_folders  # make "Top/Sub" at the top level instead
        self.stray = set()  # subfolders made in the wrong place
        self.calls = []

    def last_opened_library(self):
        return self.library

    def photo_exists(self, uuid):
        self.calls.append(("photo_exists", uuid))
        return uuid in self.photos

    def folder_exists(self, folder):
        return folder in self.folders

    def ensure_folder(self, folder):
        assert folder.count("/") <= 1, folder
        assert "/" not in folder or folder.split("/")[0] in self.folders, f"no parent for {folder}"
        self.calls.append(("ensure_folder", folder))
        self.folders.add(folder)
        if "/" in folder and self.misplace_folders:
            self.stray.add(folder)

    def folder_in_place(self, folder):
        return folder in self.folders and folder not in self.stray

    def find_album(self, folder, name):
        return next((u for u, a in self.albums.items() if a["folder"] == folder and a["name"] == name), None)

    def create_album(self, folder, name):
        assert folder is None or folder in self.folders, f"no folder {folder}"
        u = str(uuidlib.uuid4()).upper()
        self.calls.append(("create_album", folder, name))
        self.albums[u] = {"name": name, "folder": None if self.misplace else folder, "items": set()}
        return u

    def album_in_folder(self, album, folder):
        return self.albums[album]["folder"] == folder

    def album_exists(self, album):
        return album in self.albums

    def album_name(self, album):
        return self.albums[album]["name"]

    def album_members(self, album):
        return set(self.albums[album]["items"])

    def add(self, album, uuids):
        assert 0 < len(uuids) <= BATCH
        adds = sum(1 for c in self.calls if c[0] == "add") + 1
        self.calls.append(("add", album, tuple(uuids)))
        if adds == self.fail_on_add:
            raise RuntimeError("Photos stopped answering")
        unknown = [u for u in uuids if u not in self.photos]
        if unknown:
            raise RuntimeError(f"Can't get media item id {unknown[0]}")
        self.albums[album]["items"].update(uuids)
        return len(uuids)

    def rename_album(self, album, old, new):
        if self.albums[album]["name"] != old:
            raise NameChanged(old)
        self.calls.append(("rename_album", album, old, new))
        self.albums[album]["name"] = new

    def writes(self):
        return [c for c in self.calls if c[0] in ("ensure_folder", "create_album", "add", "rename_album")]

    def named(self, folder, name):
        u = self.find_album(folder, name)
        return self.albums[u]["items"] if u else None
