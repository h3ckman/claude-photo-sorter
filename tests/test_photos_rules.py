import json, os
from types import SimpleNamespace

import pytest

from photos_rules import Signals, active_rules, decide, hints, photos_view, rule_labels

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STANDARD = json.load(open(os.path.join(ROOT, "categories.json")))


@pytest.mark.parametrize("signals,key", [
    (Signals("video", screen_recording=True), "vscreen"),
    (Signals("photo", document_types=("Receipts",)), "docs"),
    (Signals("photo", id_document_types=("Passport",)), "docs"),
    (Signals("photo", selfie=True), "selfies"),
    (Signals("photo", pets=("Biscuit",)), "pets"),
    (Signals("photo", selfie=True, document_types=("Handwriting",)), "docs"),  # first matching rule wins
    (Signals("photo", screenshot=True), None),                                # screenshots go to Claude
    (Signals("photo"), None),
    (Signals("video", selfie=True), None),                                    # photo rules never sort videos
])
def test_rules(signals, key):
    d = decide(signals, active_rules(STANDARD))
    assert (d.key if d else None) == key


def test_a_rule_switches_off_when_its_folder_is_removed():
    cats = [c for c in STANDARD if c["key"] != "selfies"]
    assert decide(Signals("photo", selfie=True), active_rules(cats)) is None


def test_a_rule_switches_off_when_its_folder_changes_kind():
    cats = [dict(c, kind="video") if c["key"] == "pets" else c for c in STANDARD]
    assert decide(Signals("photo", pets=("Biscuit",)), active_rules(cats)) is None


def test_rule_labels_only_touch_photos_records():
    recs = [{"id": 0, "kind": "photo", "photos": {"selfie": True}},
            {"id": 1, "kind": "photo", "photos": {}},
            {"id": 2, "kind": "photo"}]  # folder mode record
    assert rule_labels(recs, STANDARD) == {"0": "selfies"}


def facts(**kw):
    base = dict(caption="", labels=(), screenshot=False, selfie=False, persons=(), pets=(), trip=False,
                holidays=(), events=(), activities=(), moment=None)
    return SimpleNamespace(**(base | kw))


def test_hints_say_what_photos_knows_without_names():
    h = hints(facts(caption="A dog on a beach", labels=("Dog", "Beach", "Sky"), persons=("Sam", "Alex"),
                    pets=("Biscuit",), trip=True, holidays=("Christmas",), moment="Cornwall|St Ives"))
    assert h == ('caption "A dog on a beach"; labels: Dog, Beach, Sky; 2 known person(s); a known pet; '
                 "on a trip; holiday: Christmas; place: Cornwall")
    assert "Sam" not in h and "Biscuit" not in h


def test_no_hints_when_photos_knows_nothing():
    assert hints(facts()) == ""


def test_photos_own_views_are_never_albums():
    by_key = {c["key"]: c for c in STANDARD}
    assert {k for k, c in by_key.items() if photos_view(c)} == {"selfies", "people", "pets", "screenshots", "vscreen"}
    assert photos_view({"key": "selfies", "kind": "video"}) is None  # same key, other kind: ours
    assert photos_view({"key": "kids", "kind": "photo"}) is None     # folders you add are always albums


PHOTOS_LIST = json.load(open(os.path.join(ROOT, "categories-photos.json")))


def test_photos_mode_list_leaves_people_to_photos():
    keys = [c["key"] for c in PHOTOS_LIST]
    assert "people" not in keys                       # who's in a photo is Photos' People view
    assert {"celebrations", "sports"} <= set(keys)    # what's happening gets an album
    assert len(active_rules(PHOTOS_LIST)) == len(active_rules(STANDARD))  # every free rule still applies


def test_photos_mode_catch_alls_are_albums():
    """The last folder of each kind catches unlabelled items, so it must be an album, not a Photos view."""
    for kind in ("photo", "video"):
        last = [c for c in PHOTOS_LIST if c["kind"] == kind][-1]
        assert photos_view(last) is None, last["key"]


def test_each_mode_has_its_own_folder_list(tmp_path, monkeypatch):
    import common
    assert common.categories_file("folder") == common.CATEGORIES
    assert common.categories_file("photos") == common.CATEGORIES_PHOTOS
    with pytest.raises(ValueError, match="Unknown mode"):
        common.categories_file("albums")
    monkeypatch.setattr(common, "DATA", str(tmp_path))
    assert common.library_mode() == "folder"          # nothing scanned yet
    (tmp_path / "source.json").write_text(json.dumps({"source": "x.photoslibrary", "mode": "photos"}))
    assert [c["key"] for c in common.categories()] == [c["key"] for c in PHOTOS_LIST]
