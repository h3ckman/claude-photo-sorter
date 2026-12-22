"""The guards that keep the tool's hands off the Photos library."""
import ast, glob, os

import pytest

from common import InsidePhotosLibrary, append_line, assert_outside_photos_library, save

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATEWAY = os.path.join(ROOT, "scripts", "photos_gateway.py")

# Everything photos_gateway.py may call. Adding a name here means a review of what it does in Photos.
ALLOWED_CALLS = {"PhotosLibrary", "folder", "create_folder", "album", "create_album",  # photoscript: find/create
                 "_run", "_variants", "_folder", "_folders", "_ids", "album_name", "split",               # our own helpers
                 "call"}  # runs OWN_SCRIPT only; see test_the_own_script_only_makes_an_album_or_folder_and_reads_a_parent
# photoscript AppleScript handlers: check, list, add, rename (only after checking the current name), where is it
ALLOWED_HANDLERS = {"photoExists", "albumExists", "albumName", "albumPhotes", "albumAdd", "albumSetName",
                    "albumParent", "photosLibraryIsRunning"}  # the last two only read


@pytest.mark.parametrize("path", [
    "/Users/you/Pictures/Photos Library.photoslibrary/database/x.json",
    "/Volumes/Disk/Old.PHOTOSLIBRARY/resources/x",
    "~/Pictures/Photos Library.photoslibrary/new.json",
])
def test_refuses_paths_inside_a_library(path):
    with pytest.raises(InsidePhotosLibrary):
        assert_outside_photos_library(path)


def test_save_and_append_refuse_library_paths(tmp_path):
    lib = tmp_path / "Test.photoslibrary"
    lib.mkdir()
    with pytest.raises(InsidePhotosLibrary):
        save(str(lib / "x.json"), {})
    with pytest.raises(InsidePhotosLibrary):
        append_line(str(lib / "x.jsonl"), {})
    assert list(lib.iterdir()) == []
    save(str(tmp_path / "ok.json"), {"a": 1})  # everywhere else works


def test_refuses_a_link_that_leads_into_a_library(tmp_path):
    lib = tmp_path / "Test.photoslibrary"
    lib.mkdir()
    (tmp_path / "innocent").symlink_to(lib)
    with pytest.raises(InsidePhotosLibrary):
        save(str(tmp_path / "innocent" / "x.json"), {})


def test_gateway_calls_only_find_create_add_and_rename():
    tree = ast.parse(open(GATEWAY).read())
    called = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert called <= ALLOWED_CALLS, f"photos_gateway.py calls something new: {called - ALLOWED_CALLS}"
    handlers = {n.args[0].value for n in ast.walk(tree)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "_run"
                and n.args and isinstance(n.args[0], ast.Constant)}
    runs = sum(1 for n in ast.walk(tree)
               if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "_run")
    assert handlers <= ALLOWED_HANDLERS and len(handlers) == runs, "every _run() must name an allowed handler"


def test_the_own_script_only_makes_an_album_or_folder_and_reads_a_parent():
    """The gateway's own script makes an album or a folder inside a folder, reads a folder's parent, and nothing else."""
    from photos_gateway import OWN_SCRIPT
    tree = ast.parse(open(GATEWAY).read())
    calls = {n.args[0].value for n in ast.walk(tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "call"}
    assert calls == {"makeAlbumInFolder", "makeFolderInFolder", "folderParentID"}
    assert OWN_SCRIPT.count("make new") == 2
    assert "make new album named albumName at target" in OWN_SCRIPT
    assert "make new folder named folderName at target" in OWN_SCRIPT
    for verb in ("delete", "remove", "move", "import", "set name", "duplicate", "add"):
        assert verb not in OWN_SCRIPT.lower()


def test_only_the_gateway_imports_photos_writers():
    for path in glob.glob(os.path.join(ROOT, "scripts", "*.py")):
        if path == GATEWAY:
            continue
        tree = ast.parse(open(path).read())
        mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        mods |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        bad = {m for m in mods if m.split(".")[0] == "photoscript" or m == "osxphotos.photosalbum"}
        assert not bad, f"{os.path.basename(path)} imports {bad}; only photos_gateway.py may"


def test_rename_checks_the_current_name_first():
    """albumSetName is called in one place only, right after the name check."""
    src = open(GATEWAY).read()
    assert src.count('"albumSetName"') == 1
    body = src[src.index("def rename_album"):]
    assert body.index("current != old") < body.index('"albumSetName"')


def test_the_tree_script_only_reads():
    """photos_tree.py asks Photos where things are; its AppleScript has no verb that changes anything."""
    from photos_tree import TREE
    words = TREE.lower()
    for verb in ("make ", "delete", "remove", "move", "import", "add ", "duplicate", "set name", "set the name", "quit", "open "):
        assert verb not in words, verb
