"""Which way of asking Photos for "a new album inside a folder" actually lands inside the folder?

Photos 11 (macOS 26) put every album apply_albums.py asked for inside a folder at the top level instead.
This tries four AppleScript phrasings, then the sorter's own path layer by layer, on the repo's TEST library only, and prints where each album landed.
It switches Photos to work/Photo Sorter Test.photoslibrary itself (quits Photos and opens that library), and refuses
to go on unless Photos then has a library inside this repo's work/ folder open. It ends by printing the two commands that
switch Photos back to your own library.

Run it in Terminal.app or the Claude app's terminal (either may control Photos):
    .venv/bin/python tests/manual/probe_album_folders.py
It leaves a folder "Sorter probe" with albums "Probe A".."Probe G" in the test library (each made once; H adds one photo to Probe G; I runs the sorter's apply step on 3 "Probe apply" folders; L makes a subfolder with an album in it).
"""
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from applescript import AppleScript  # noqa: E402  (py-applescript, installed with photoscript)

from photos_library import last_opened_library_path  # noqa: E402

WORK = os.path.realpath(os.path.join(ROOT, "work"))
TEST_LIBRARY = os.path.join(WORK, "Photo Sorter Test.photoslibrary")
YOURS = os.path.expanduser("~/Pictures/Photos Library.photoslibrary")
VARIANTS = {
    "A": 'make new album named "Probe A" at theFolder',  # what photoscript (and so the sorter) does
    "B": 'tell theFolder to make new album named "Probe B"',
    "C": 'make new album at theFolder with properties {name:"Probe C"}',
    "D": 'make new album named "Probe D" at end of albums of theFolder',
}


def run(body: str):
    return AppleScript(f'tell application "Photos"\n{body}\nend tell').run()


def photos_running() -> bool:
    return subprocess.run(["pgrep", "-x", "Photos"], capture_output=True).returncode == 0


def open_test_library(wait=240):
    """Quit Photos and open the test library, unless Photos already has it open; then wait until it answers."""
    library = last_opened_library_path()
    if photos_running() and library and os.path.realpath(library) == os.path.realpath(TEST_LIBRARY):
        return
    if not os.path.isdir(TEST_LIBRARY):
        sys.exit(f"No test library at {TEST_LIBRARY}.")
    print("Switching Photos to the test library...", flush=True)
    subprocess.run(["osascript", "-e", 'quit app "Photos"'], check=False)
    for _ in range(60):
        if not photos_running():
            break
        time.sleep(1)
    time.sleep(3)  # an `open` sent while Photos is still shutting down is dropped
    end, opened = time.time() + wait, 0
    while time.time() < end:
        if not photos_running() and opened < 4:  # first try, or the last one was dropped
            subprocess.run(["open", TEST_LIBRARY], check=True)
            opened += 1
            print("  opening it in Photos..." if opened == 1 else "  Photos didn't start; asking again...", flush=True)
        time.sleep(5)
        library = last_opened_library_path()
        if photos_running() and library and os.path.realpath(library) == os.path.realpath(TEST_LIBRARY):
            try:
                if run("return count of media items"):
                    return
            except Exception:
                pass  # still loading
    sys.exit("Photos didn't open the test library. Quit Photos, hold Option while opening it, pick the test library, and run this again.")


def main():
    open_test_library()
    library = last_opened_library_path()
    if not library or not os.path.realpath(library).startswith(WORK + os.sep):
        sys.exit(f"Refusing: Photos last opened {library}. Open the test library in {WORK} first "
                 "(quit Photos, hold Option while opening it).")
    if not AppleScript('return application "Photos" is running').run():
        sys.exit("Open Photos first (on the test library), wait until the photos show, then run this again.")
    print(f"Test library: {library}")
    folder_id = run('''
        if not (exists folder "Sorter probe") then make new folder named "Sorter probe"
        return id of folder "Sorter probe"''')
    folder = f'folder id "{folder_id}"'
    for key, make in VARIANTS.items():
        if f"Probe {key}" in (run(f'return name of every album of {folder}') or []):
            print(f"{key}: already tried on an earlier run")
            continue
        try:
            album_id = run(f"set theFolder to {folder}\nset theAlbum to ({make})\nreturn id of theAlbum")
        except Exception as e:
            print(f"{key}: error: {e}")
            continue
        try:
            parent = run(f'return name of parent of album id "{album_id}"')
        except Exception:
            parent = None
        inside = run(f'return name of every album of {folder}')
        print(f"{key}: parent folder = {parent or 'none (top level)'}; listed inside 'Sorter probe' = "
              f"{f'Probe {key}' in (inside or [])}   [{make}]")

    # The sorter's own path, one layer at a time: photoscript's handler, photoscript's objects, our gateway.
    import photoscript
    from photoscript.script_loader import run_script
    from photos_gateway import PhotoScriptGateway
    idstring = run_script("photosLibraryGetFolderIDStringForName", "Sorter probe", True)
    print(f"photoscript finds the folder as: {idstring}")
    tries = {
        "E": lambda: run_script("photosLibraryCreateAlbumAtFolder", "Probe E", idstring),
        "F": lambda: photoscript.PhotosLibrary().folder("Sorter probe", top_level=True).create_album("Probe F").id,
        "G": lambda: PhotoScriptGateway().create_album("Sorter probe", "Probe G") + "/L0/040",
    }
    for key, make in tries.items():
        if f"Probe {key}" in (run(f'return name of every album of {folder}') or []):
            print(f"{key}: already tried on an earlier run")
            continue
        try:
            album_id = make()
        except Exception as e:
            print(f"{key}: error: {e}")
            continue
        try:
            parent = run(f'return name of parent of album id "{album_id}"')
        except Exception:
            parent = None
        inside = run(f'return name of every album of {folder}')
        print(f"{key}: parent folder = {parent or 'none (top level)'}; listed inside 'Sorter probe' = "
              f"{f'Probe {key}' in (inside or [])}   [{['photoscript handler', 'photoscript objects', 'our gateway'][ord(key) - 69]}]")

    # Does adding a photo move the album? The sorter adds items right after making the albums.
    from photos_library import PhotoUUID
    gw = PhotoScriptGateway()
    album = gw.find_album("Sorter probe", "Probe G") or gw.find_album(None, "Probe G")
    photo = str(run("return id of media item 1")).split("/", 1)[0]
    print(f"H: before adding, Probe G is inside 'Sorter probe' = {gw.album_in_folder(album, 'Sorter probe')}")
    gw.add(album, [PhotoUUID(photo)])
    print(f"H: after adding 1 photo, Probe G is inside 'Sorter probe' = {gw.album_in_folder(album, 'Sorter probe')}")

    # J: a folder made moments before, in this same run (every probe above used an older folder).
    def where(album_uuid):
        try:
            return run(f'return name of parent of album id "{album_uuid}/L0/040"') or "top level"
        except Exception:
            return "top level"

    def fresh_folder_by_applescript(name):
        run(f'make new folder named "{name}"')

    def album_by_applescript(folder, name):
        fid = run(f'return id of folder "{folder}"')
        return str(run(f'set theFolder to folder id "{fid}"\nreturn id of (make new album named "{name}" at theFolder)')).split("/", 1)[0]

    js = {
        "J1": ("gateway folder, gateway album", ["Probe J1"], gw.ensure_folder, lambda f, n: gw.create_album(f, n)),
        "J2": ("two gateway folders, album in the first", ["Probe J2a", "Probe J2b"], gw.ensure_folder, lambda f, n: gw.create_album(f, n)),
        "J3": ("AppleScript folder, gateway album", ["Probe J3"], fresh_folder_by_applescript, lambda f, n: gw.create_album(f, n)),
        "J4": ("gateway folder, AppleScript album", ["Probe J4"], gw.ensure_folder, album_by_applescript),
    }
    for key, (what, folders, make_folder, make_album) in js.items():
        if gw.folder_exists(folders[0]):
            print(f"{key}: already tried on an earlier run")
            continue
        try:
            for f in folders:
                make_folder(f)
            album = make_album(folders[0], f"{key} album")
            print(f"{key}: album landed in: {where(album)}; inside '{folders[0]}' = {gw.album_in_folder(album, folders[0])}   [{what}]")
        except Exception as e:
            print(f"{key}: error: {type(e).__name__}: {e}")

    # I: the sorter's whole apply step on a tiny plan (3 folders, 2 albums each, 1 photo each).
    i1a = gw.find_album(None, "Probe I1a")
    if i1a:
        print(f"I: Probe I1a from the earlier run sits in: {where(i1a)}")
    from apply_albums import apply

    def run_apply(step, prefix, album_prefix):
        if gw.folder_exists(f"{prefix} 1"):
            print(f"{step}: already tried on an earlier run")
            return
        photos = [str(x).split("/", 1)[0] for x in run("return id of media items 1 thru 6")]
        names = [(f"{prefix} {f}", f"{album_prefix}{f}{a}") for f in (1, 2, 3) for a in "ab"]
        plan = {"version": 3, "created": "2026-12-21T00:00:00+00:00", "library": library, "trial": True,
                "folders": [{"name": f"{prefix} {f}", "status": "new"} for f in (1, 2, 3)],
                "albums": [{"key": n, "name": n, "folder": f, "status": "new", "uuids": [u]} for (f, n), u in zip(names, photos)],
                "renames": [], "drags": [], "merged": [], "retire": [], "left_to_photos": [], "skipped": {}, "decided_by": {}}
        try:
            apply(plan, gw, os.path.join(WORK, "probe-journal.jsonl"), progress=lambda line: None)
        except Exception as e:
            print(f"{step}: apply stopped: {type(e).__name__}: {e}")
        for f, n in names:
            a = gw.find_album(f, n) or gw.find_album(None, n)
            print(f"{step}: {n}: inside '{f}' = {gw.album_in_folder(a, f) if a else 'not found'}")

    run_apply("I", "Probe apply", "Probe I")

    # K: after the fix. The gateway on a fresh folder, then the whole apply step on 3 fresh folders.
    if gw.folder_exists("Probe K"):
        print("K: already tried on an earlier run")
    else:
        gw.ensure_folder("Probe K")
        album = gw.create_album("Probe K", "K album")
        print(f"K: album landed in: {where(album)}; inside 'Probe K' = {gw.album_in_folder(album, 'Probe K')}   [fixed gateway]")
    run_apply("K", "Probe fixed", "Probe K")

    # L: a folder one level inside a fresh folder, and an album inside that (Best of/2024, Hobbies/Video games).
    # ("Probe L" is left from the first try, before subfolders were reached through their parent.)
    if gw.folder_exists("Probe L2"):
        print("L: already tried on an earlier run")
    else:
        gw.ensure_folder("Probe L2")
        gw.ensure_folder("Probe L2/Sub")
        print(f"L: subfolder 'Probe L2/Sub' inside 'Probe L2' = {gw.folder_in_place('Probe L2/Sub')}")
        album = gw.create_album("Probe L2/Sub", "L album")
        print(f"L: album inside 'Probe L2/Sub' = {gw.album_in_folder(album, 'Probe L2/Sub')}")
        print(f"L: album found again by path = {gw.find_album('Probe L2/Sub', 'L album') == album}")

    # M: the sorter's apply step with fresh subfolders, as the hobby layout makes them (Hobbies/Video games, Best of/2024).
    if gw.folder_exists("Probe M"):
        print("M: already tried on an earlier run")
        return
    photos = [str(x).split("/", 1)[0] for x in run("return id of media items 1 thru 3")]
    plan = {"version": 3, "created": "2026-12-22T00:00:00+00:00", "library": library, "trial": True,
            "folders": [{"name": n, "status": "new"} for n in ("Probe M", "Probe M/Games", "Probe M/2024")],
            "albums": [{"key": "games", "name": "M game", "folder": "Probe M/Games", "status": "new", "extra": True, "uuids": photos[:2]},
                       {"key": "best_of", "name": "M best", "folder": "Probe M/2024", "status": "new", "uuids": photos[1:]},
                       {"key": "making", "name": "M hobby", "folder": "Probe M", "status": "new", "extra": True, "uuids": photos[:1]}],
            "renames": [], "drags": [], "merged": [], "retire": [], "left_to_photos": [], "skipped": {}, "decided_by": {}}
    try:
        apply(plan, gw, os.path.join(WORK, "probe-journal.jsonl"), progress=lambda line: None)
    except Exception as e:
        print(f"M: apply stopped: {type(e).__name__}: {e}")
    for f in ("Probe M/Games", "Probe M/2024"):
        print(f"M: folder '{f}' in place = {gw.folder_in_place(f)}")
    for a in plan["albums"]:
        found = gw.find_album(a["folder"], a["name"])
        print(f"M: {a['name']}: inside '{a['folder']}' = {gw.album_in_folder(found, a['folder']) if found else 'not found'}, "
              f"items {len(gw.album_members(found)) if found else 0} of {len(a['uuids'])}")

if __name__ == "__main__":
    try:
        main()
    finally:
        print("\nTo switch Photos back to your own library:")
        print("""  osascript -e 'quit app "Photos"'""")
        print(f'  open "{YOURS}"')
