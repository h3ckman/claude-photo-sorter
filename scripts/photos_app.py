"""Make sure the Photos app is open on a given library, before anything talks to it.

Photos' scripting always works on the library Photos has open, so the scripts that use it
(apply_albums.py, the test probe) call ensure_open() first. If Photos is closed it is opened on
that library; if it has another library open it is quit and reopened on this one. It then waits
until Photos answers. Opening a library changes nothing in it; nothing here edits Photos.
"""
from __future__ import annotations

import os
import subprocess
import time

from photos_library import last_opened_library_path, same_library


class PhotosDidNotOpen(Exception):
    """Photos didn't come up on the library in time."""


def _run(args) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True)


def running() -> bool:
    return _run(["pgrep", "-x", "Photos"]).returncode == 0


def answering(run=_run) -> bool:
    """Photos has a library loaded and answers its scripting."""
    r = run(["osascript", "-e", 'tell application "Photos" to count of media items'])
    return r.returncode == 0 and r.stdout.strip().isdigit()


def ensure_open(library: str, wait: int = 600, say=print, run=_run, sleep=time.sleep, clock=time.time) -> None:
    """Photos open on `library` and answering, or PhotosDidNotOpen after `wait` seconds."""
    if not os.path.isdir(library):
        raise PhotosDidNotOpen(f"There is no Photos library at {library}.")
    on_it = lambda: same_library(last_opened_library_path(), library)
    up = lambda: run(["pgrep", "-x", "Photos"]).returncode == 0
    if up() and on_it() and answering(run):
        return
    if up():
        say(f"Quitting Photos to open {os.path.basename(library)}...")
        run(["osascript", "-e", 'quit app "Photos"'])
        for _ in range(60):
            if not up():
                break
            sleep(1)
        sleep(3)  # an `open` sent while Photos is still shutting down is dropped
    say(f"Opening {os.path.basename(library)} in Photos (a big library takes a few minutes)...")
    end, opened, last_note = clock() + wait, 0, clock()
    while clock() < end:
        if not up() and opened < 4:  # first try, or the last one was dropped
            run(["open", library])
            opened += 1
        sleep(5)
        if up() and on_it() and answering(run):
            return
        if clock() - last_note >= 60:
            say("  still waiting for Photos...")
            last_note = clock()
    raise PhotosDidNotOpen(f"Photos didn't open {library} within {wait // 60} minutes. Quit Photos, hold Option while "
                           "opening it, choose that library, wait until your photos show, then run this again.")
