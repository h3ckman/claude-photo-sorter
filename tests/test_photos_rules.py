import json, os
from types import SimpleNamespace

import pytest

from photos_rules import Signals, active_rules, decide, hints, rule_labels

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


def test_hints_say_what_photos_knows_without_names():
    f = SimpleNamespace(caption="A dog on a beach", labels=("Dog", "Beach", "Sky"), screenshot=False,
                        persons=("Sam", "Alex"))
    h = hints(f)
    assert h == 'caption "A dog on a beach"; labels: Dog, Beach, Sky; 2 known person(s)'
    assert "Sam" not in h
