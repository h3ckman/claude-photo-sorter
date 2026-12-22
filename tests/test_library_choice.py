"""Picking the library to scan, and opening Photos on the planned library, without touching Photos."""
import subprocess

import pytest

import photos_app
import photos_library
from photos_library import LibraryNotFound, choose_library


@pytest.fixture
def pictures(tmp_path, monkeypatch):
    def make(*names, system=None):
        for n in names:
            (tmp_path / n).mkdir()
        monkeypatch.setattr(photos_library, "system_library_path",
                            lambda: str(tmp_path / system) if system else (_ for _ in ()).throw(LibraryNotFound("none")))
        return str(tmp_path)
    return make


def test_a_given_library_wins(pictures):
    assert choose_library("/x/Other.photoslibrary", pictures("A.photoslibrary", "B.photoslibrary")) == "/x/Other.photoslibrary"


def test_the_only_library_is_used(pictures):
    folder = pictures("Photos Library.photoslibrary", "notes.txt", system="Photos Library.photoslibrary")
    assert choose_library(None, folder).endswith("Photos Library.photoslibrary")


def test_several_ask_with_the_system_library_first_and_backups_last(pictures):
    folder = pictures("Photos Library backup 2026.photoslibrary", "Photos Library.photoslibrary", "Old.photoslibrary",
                      system="Photos Library.photoslibrary")
    shown, answers = [], iter(["9", "x", "3"])
    picked = choose_library(None, folder, ask=lambda _: next(answers), interactive=True, say=shown.append)
    assert picked.endswith("Photos Library backup 2026.photoslibrary")
    assert shown[1].startswith("  1. Photos Library.photoslibrary") and "iCloud" in shown[1]
    assert shown[2] == "  2. Old.photoslibrary"
    assert shown[3].startswith("  3. Photos Library backup 2026.photoslibrary") and "backup" in shown[3]
    assert sum("number from 1 to 3" in line for line in shown) == 2


def test_nobody_at_the_keyboard_gets_the_system_library(pictures):
    folder = pictures("A.photoslibrary", "Photos Library.photoslibrary", system="Photos Library.photoslibrary")
    assert choose_library(None, folder, interactive=False).endswith("Photos Library.photoslibrary")


def test_several_and_no_system_library_without_a_keyboard_is_refused(pictures):
    with pytest.raises(LibraryNotFound, match="--library"):
        choose_library(None, pictures("A.photoslibrary", "B.photoslibrary"), interactive=False)


class FakeMac:
    """pgrep / osascript / open, as Photos would answer them."""

    def __init__(self, running, library, drop_first_open=False):
        self.running, self.library, self.drop, self.calls = running, library, drop_first_open, []

    def __call__(self, args):
        self.calls.append(args[0] if args[0] != "osascript" else ("quit" if "quit" in args[-1] else "count"))
        ok = lambda out="": subprocess.CompletedProcess(args, 0, out, "")
        if args[0] == "pgrep":
            return subprocess.CompletedProcess(args, 0 if self.running else 1, "", "")
        if args[0] == "osascript" and "quit" in args[-1]:
            self.running = False
            return ok()
        if args[0] == "osascript":
            return ok("45486") if self.running else subprocess.CompletedProcess(args, 1, "", "not running")
        if args[0] == "open":
            if self.drop:
                self.drop = False
                return ok()
            self.running, self.library = True, args[1]
            return ok()
        raise AssertionError(args)


def opened(tmp_path, monkeypatch, mac):
    lib = tmp_path / "Mine.photoslibrary"
    lib.mkdir()
    monkeypatch.setattr(photos_app, "last_opened_library_path", lambda: mac.library)
    clock = iter(range(0, 10_000, 5))
    photos_app.ensure_open(str(lib), wait=120, say=lambda _: None, run=mac, sleep=lambda _: None, clock=lambda: next(clock))
    return str(lib)


def test_already_open_on_it_does_nothing(tmp_path, monkeypatch):
    mac = FakeMac(True, str(tmp_path / "Mine.photoslibrary"))
    opened(tmp_path, monkeypatch, mac)
    assert "quit" not in mac.calls and "open" not in mac.calls


def test_another_library_open_is_quit_and_reopened_on_this_one(tmp_path, monkeypatch):
    mac = FakeMac(True, "/elsewhere/Other.photoslibrary")
    lib = opened(tmp_path, monkeypatch, mac)
    assert mac.calls.index("quit") < mac.calls.index("open") and mac.library == lib


def test_an_open_photos_dropped_is_sent_again(tmp_path, monkeypatch):
    mac = FakeMac(False, None, drop_first_open=True)
    lib = opened(tmp_path, monkeypatch, mac)
    assert mac.calls.count("open") == 2 and mac.library == lib


def test_gives_up_with_a_plain_message(tmp_path, monkeypatch):
    class Stuck(FakeMac):
        def __call__(self, args):
            if args[0] == "open":
                self.calls.append("open")
                return subprocess.CompletedProcess(args, 0, "", "")
            return super().__call__(args)
    with pytest.raises(photos_app.PhotosDidNotOpen, match="Option"):
        opened(tmp_path, monkeypatch, Stuck(False, None))
