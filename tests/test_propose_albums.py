import json, os

import jsonschema

from propose_albums import adoptable, prompt, validate

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CATS = adoptable(json.load(open(os.path.join(ROOT, "categories-photos.json")))["categories"])
ALBUMS = [{"uuid": f"{i:08X}-0000-4000-8000-000000000000", "title": t, "folder": [], "count": 5, "start": None, "end": None,
           "members": []} for i, t in enumerate(["Disney 2019", "Xmas", "Christmas pics", "Emma's 5th", "Wallpapers"])]


def test_only_valid_adoptions_survive():
    raw = [{"i": 0, "action": "adopt", "key": "trips", "new_name": "2019-10 Disney World", "reason": "trip"},
           {"i": 1, "action": "adopt", "key": "christmas", "new_name": "Christmas"},
           {"i": 2, "action": "adopt", "key": "christmas", "new_name": "Christmas"},  # second one for the same album
           {"i": 3, "action": "adopt", "key": "birthdays", "new_name": "Emma's 5th birthday"},  # not the layout name
           {"i": 4, "action": "adopt", "key": "everyday", "new_name": "2024 Everyday"}]  # yearly albums can't be adopted
    proposals, bad = validate(raw, ALBUMS, CATS)
    assert [(p["action"], p.get("new_name")) for p in proposals] == [
        ("adopt", "2019-10 Disney World"), ("adopt", "Christmas"), ("keep", None), ("keep", None), ("keep", None)]
    assert len(bad) == 3 and "must be named 'Birthdays'" in bad[1]
    doc = {"version": 1, "created": "2026-12-20T00:00:00+00:00", "library": "x.photoslibrary", "proposals": proposals}
    jsonschema.validate(doc, json.load(open(os.path.join(ROOT, "schemas", "album-renames.v1.schema.json"))))


def test_missing_answers_mean_keep():
    proposals, bad = validate([], ALBUMS, CATS)
    assert {p["action"] for p in proposals} == {"keep"} and bad == []


def test_views_and_yearly_albums_are_not_offered():
    assert not {"selfies", "docs", "everyday", "pets"} & set(CATS)
    text = prompt(ALBUMS[:1], CATS, [{"id": "t3", "name": "2019-10 Disney World", "place": "Disney World",
                                     "start": 1570000000, "end": 1570300000}])
    assert '- t3: ' in text and '"Disney World"' in text and '"Disney 2019"' in text
    assert "Never swap their words for Photos' place name" in text


def test_trip_answers_keep_your_words_and_name_a_real_trip_once():
    raw = [{"i": 0, "action": "adopt", "key": "trips", "new_name": "2019-10 Disney", "trip": "t3"},
           {"i": 1, "action": "adopt", "key": "trips", "new_name": "2019-10 Xmas trip", "trip": "t3"},  # trip already taken
           {"i": 2, "action": "adopt", "key": "trips", "new_name": "2019-12 Christmas pics", "trip": "t99"}]  # no such trip
    proposals, bad = validate(raw, ALBUMS, CATS, {"t3"})
    assert [(p["action"], p.get("new_name"), p.get("trip")) for p in proposals[:3]] == [
        ("adopt", "2019-10 Disney", "t3"), ("keep", None, None), ("keep", None, None)]
    assert [b.split(": ", 1)[1] for b in bad] == ["trip t3 already went to another of your albums", "no trip 't99'"]


def test_long_names_are_refused_with_the_reason():
    raw = [{"i": 0, "action": "adopt", "key": "trips", "new_name": "2011-03 Spring Break - Disney & Universal"}]
    proposals, bad = validate(raw, ALBUMS, CATS)
    assert proposals[0]["action"] == "keep" and bad == ['"Disney 2019" as "2011-03 Spring Break - Disney & Universal": '
                                                        'name must be 1 to 31 characters (41)']
