"""Print where every folder and album sits in the Photos app right now. Reads only; changes nothing.

  python scripts/photos_tree.py            # folders, and how many albums each holds
  python scripts/photos_tree.py --albums   # also every album's name

Asks the Photos app itself (AppleScript "get" only), so it shows the library Photos has open, as it
is this minute: handy to see where something landed, or what changed during a run. Needs Photos
open, and an app that may control Photos (Terminal, or the Claude app's terminal). Claude's own
sandbox can't send Apple Events, so Claude asks the person to run this.
"""
import argparse
import subprocess
import sys

TREE = r'''
on walk(theContainer, indent, withAlbums)
    set out to ""
    tell application "Photos"
        repeat with f in (every folder of theContainer)
            set out to out & indent & "[" & (name of f) & "]  " & (count of albums of f) & " albums" & linefeed
            if withAlbums then
                repeat with a in (every album of f)
                    set out to out & indent & "    " & (name of a) & linefeed
                end repeat
            end if
            set out to out & my walk(f, indent & "    ", withAlbums)
        end repeat
    end tell
    return out
end walk

on run argv
    set withAlbums to (item 1 of argv) is "yes"
    set topNames to {}
    tell application "Photos"
        repeat with a in (every album)
            try
                set p to id of parent of a  -- some macOS versions list every album here; keep those with no folder
            on error
                set end of topNames to (name of a)
            end try
        end repeat
    end tell
    set top to "Top level: " & (count of topNames) & " albums" & linefeed
    if withAlbums then
        repeat with n in topNames
            set top to top & "    " & n & linefeed
        end repeat
    end if
    return top & my walk(application "Photos", "", withAlbums)
end run
'''


def ask(with_albums: bool = False) -> str:
    """The tree as Photos shows it now. Raises RuntimeError when Photos doesn't answer."""
    r = subprocess.run(["osascript", "-", "yes" if with_albums else "no"], input=TREE, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"Photos didn't answer: {r.stderr.strip()}. Open Photos first.")
    return r.stdout.rstrip()


def folder_paths(text: str) -> set[str]:
    """{"Top", "Top/Sub", ...} from the tree text (folders only)."""
    paths, stack = set(), []
    for line in text.splitlines():
        stripped = line.lstrip(" ")
        if not stripped.startswith("["):
            continue
        depth = (len(line) - len(stripped)) // 4
        name = stripped[1:stripped.index("]  ")]
        stack = stack[:depth] + [name]
        paths.add("/".join(stack))
    return paths


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--albums", action="store_true", help="also list every album's name")
    args = ap.parse_args()
    try:
        print(ask(args.albums))
    except RuntimeError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
