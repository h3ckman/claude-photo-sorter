"""Reads a real (sample) Photos library. Needs macOS, osxphotos (./setup.sh --photos) and a normal Terminal.

Set PHOTOS_TEST_LIBRARY to a sample .photoslibrary, for example the macOS 26 one in osxphotos' own
tests (tests/Test-26.1.photoslibrary in a clone of https://github.com/RhetTbull/osxphotos).
The tests read a copy of it; the original is never opened.
"""
import os, subprocess

import pytest

SOURCE = os.environ.get("PHOTOS_TEST_LIBRARY")
pytestmark = pytest.mark.skipif(not SOURCE or not os.path.isdir(SOURCE), reason="PHOTOS_TEST_LIBRARY not set")


@pytest.fixture(scope="module")
def library(tmp_path_factory):
    dest = tmp_path_factory.mktemp("lib") / os.path.basename(SOURCE.rstrip("/"))
    subprocess.run(["cp", "-c", "-R", SOURCE, str(dest)], check=True)  # an instant copy on APFS
    return str(dest)


@pytest.fixture(scope="module")
def facts(library):
    from photos_library import items, open_library
    with open_library(library) as db:
        return list(items(db))


def test_reads_every_item_with_a_preview(facts):
    assert facts
    for f in facts:
        assert f.uuid and f.filename and f.kind in ("photo", "video")
        assert f.preview is None or os.path.isfile(f.preview)


def test_hidden_items_are_skipped_not_dropped(facts):
    from photos_library import Skip
    hidden = [f for f in facts if f.skip is Skip.HIDDEN]
    kept = [f for f in facts if f.skip is None]
    assert kept and all(f.preview for f in kept)
    assert len(hidden) + len(kept) + sum(f.skip in (Skip.SHARED, Skip.NO_PREVIEW) for f in facts) == len(facts)


def test_reading_changes_nothing_in_the_library(library):
    from photos_library import items, open_library

    def snapshot():
        out = {}
        for d, _, files in os.walk(library):
            for name in files:
                p = os.path.join(d, name)
                out[p] = (os.path.getsize(p), os.path.getmtime(p))
        return out

    before = snapshot()
    with open_library(library) as db:
        assert not db.db_path.startswith(library)  # osxphotos reads the temporary copy
        assert db.library_path == os.path.realpath(library)  # previews still come from the library
        list(items(db))
        snap = os.path.dirname(os.path.dirname(db.db_path))
    assert snapshot() == before
    assert not os.path.exists(snap)  # the copy is gone afterwards


def test_rejects_things_that_are_not_libraries(tmp_path):
    from photos_library import LibraryNotFound, open_library
    with pytest.raises(LibraryNotFound):
        with open_library(str(tmp_path)):
            pass
