import json, os
from types import SimpleNamespace

import jsonschema
import pytest

from photos_rules import Signals, active_rules, decide, hints, photos_view, rule_labels

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOC = json.load(open(os.path.join(ROOT, "categories-photos.json")))
PHOTOS_LIST = DOC["categories"]


@pytest.mark.parametrize("signals,key", [
    (Signals("video", screen_recording=True), "vscreen"),
    (Signals("photo", document_types=("Receipts",)), "docs"),
    (Signals("photo", id_document_types=("Passport",)), "docs"),
    (Signals("photo", document_types=("Illustration",)), None),             # maybe kids' artwork: Claude decides
    (Signals("photo", selfie=True), "selfies"),
    (Signals("photo", pets=("Biscuit",)), "pets"),
    (Signals("video", pets=("Biscuit",)), "pets"),                          # pets take videos too
    (Signals("photo", selfie=True, document_types=("Receipts",)), "docs"),  # the earlier folder in the list wins
    (Signals("photo", selfie=True, activities=("Birthday",)), "birthdays"), # a selfie at a birthday is the birthday
    (Signals("video", activities=("Celebration",), holidays=("Christmas Day",)), "christmas"),
    (Signals("photo", holidays=("Christmas Day",)), None),                  # the date alone isn't enough
    (Signals("photo", activities=("Holiday",), holidays=("Independence Day",)), "july4"),
    (Signals("photo", activities=("Celebration",), holidays=("Mother's Day",)), "parents_day"),
    (Signals("photo", activities=("Celebration",), holidays=("Labor Day",)), "cookouts"),
    (Signals("photo", activities=("Celebration",), holidays=("Carnival",)), None),  # other holidays: Claude
    (Signals("photo", events=("Baseball & Softball", "Angels at Reds")), "baseball_games"),
    (Signals("photo", events=("American Football",)), "football_games"),
    (Signals("photo", events=("Ed Sheeran Concert",)), "shows"),
    (Signals("photo", events=("Arts & Museums Events",)), "museums"),
    (Signals("photo", screenshot=True), None),                              # screenshots go to Claude
    (Signals("photo"), None),
    (Signals("video", selfie=True), None),                                  # the selfie rule never sorts videos
])
def test_rules(signals, key):
    d = decide(signals, active_rules(PHOTOS_LIST))
    assert (d.key if d else None) == key


def test_a_rule_switches_off_when_its_folder_is_removed():
    cats = [c for c in PHOTOS_LIST if c["key"] != "selfies"]
    assert decide(Signals("photo", selfie=True), active_rules(cats)) is None


def test_a_rule_follows_its_folders_kind():
    cats = [dict(c, kind="photo") if c["key"] == "pets" else c for c in PHOTOS_LIST]
    assert decide(Signals("photo", pets=("Biscuit",)), active_rules(cats)).key == "pets"
    assert decide(Signals("video", pets=("Biscuit",)), active_rules(cats)) is None
    cats = [dict(c, kind="video") if c["key"] == "selfies" else c for c in PHOTOS_LIST]
    assert decide(Signals("photo", selfie=True), active_rules(cats)) is None


def test_rules_follow_the_list_order():
    cats = sorted(PHOTOS_LIST, key=lambda c: c["key"] != "selfies")  # selfies moved to the top
    assert decide(Signals("photo", selfie=True, activities=("Birthday",)), active_rules(cats)).key == "selfies"


def test_rule_labels_only_touch_photos_records():
    recs = [{"id": 0, "kind": "photo", "photos": {"selfie": True}},
            {"id": 1, "kind": "photo", "photos": {}},
            {"id": 2, "kind": "photo"}]  # folder mode record
    assert rule_labels(recs, PHOTOS_LIST) == {"0": "selfies"}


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
    views = {c["key"]: photos_view(c) for c in PHOTOS_LIST if photos_view(c)}
    assert views == {"vscreen": "Screen Recordings", "docs": "Documents", "screenshots": "Screenshots",
                     "selfies": "Selfies", "pets": "People & Pets"}
    assert photos_view({"key": "kids", "kind": "photo"}) is None  # folders you add are always albums


def test_layout_file_matches_its_schema():
    jsonschema.validate(DOC, json.load(open(os.path.join(ROOT, "schemas", "categories-photos.v3.schema.json"))))


def test_older_layout_files_still_read(tmp_path, monkeypatch):
    import common
    v2 = dict(DOC, version=2)
    v2.pop("extras")
    v2["best_of"] = {k: v for k, v in v2["best_of"].items() if k != "year_folders"}
    jsonschema.validate(v2, json.load(open(os.path.join(ROOT, "schemas", "categories-photos.v2.schema.json"))))
    path = tmp_path / "categories-photos.json"
    path.write_text(json.dumps(v2))
    monkeypatch.setattr(common, "categories_file", lambda mode=None: str(path))
    doc = common.categories_doc("photos")
    assert doc["version"] == 3 and doc["extras"] == [] and doc["categories"] == v2["categories"]


def test_extras_are_never_main_albums():
    """Extras live in their own list, so main labelling, catch-alls and folding never see them."""
    main = {c["key"] for c in PHOTOS_LIST}
    extra = {e["key"] for e in DOC["extras"]}
    assert extra and not main & extra
    assert all(e["folder"].count("/") <= 1 for e in DOC["extras"])


def test_layout_has_no_people_or_saved_folder():
    keys = {c["key"] for c in PHOTOS_LIST}
    assert "people" not in keys                       # who's in a photo is Photos' People view
    assert not any(c.get("folder") == "Saved" for c in PHOTOS_LIST)
    assert {c["key"] for c in PHOTOS_LIST if not c.get("folder") and not c.get("view")} == {"memes", "ideas"}


def test_layout_catch_all_is_a_dated_album_for_photos_and_videos():
    """The last folder catches unlabelled items, so it must be an album that takes both kinds."""
    last = PHOTOS_LIST[-1]
    assert last["kind"] == "any" and last.get("dated") == "year" and photos_view(last) is None


def test_trips_come_from_photos_and_rank_below_events():
    keys = [c["key"] for c in PHOTOS_LIST]
    trips = next(c for c in PHOTOS_LIST if c.get("dated") == "trip")
    assert trips["from_photos"]
    assert keys.index("birthdays") < keys.index("trips") < keys.index("beach_days")


def test_every_folder_with_small_albums_has_one_other():
    others = [c["folder"] for c in PHOTOS_LIST if c.get("other")]
    assert len(others) == len(set(others)) and {"Celebrations", "Sports"} <= set(others)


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
    assert common.categories("folder") == json.load(open(common.CATEGORIES))  # version 1, a plain list
