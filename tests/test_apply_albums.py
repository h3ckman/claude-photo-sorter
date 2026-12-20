import json, os, uuid as uuidlib

import jsonschema
import pytest

from apply_albums import ApplyRefused, apply, build_plan, folder_made_by_us
from fakes import FakeGateway

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = "/Users/you/Pictures/Photos Library.photoslibrary"
CATS = [
    {"key": "selfies", "kind": "photo", "label": "Selfies"},
    {"key": "food", "kind": "photo", "label": "Food & drinks"},
    {"key": "other", "kind": "photo", "label": "Other"},
    {"key": "vclips", "kind": "video", "label": "Everyday clips"},
]


def schema(name):
    return json.load(open(os.path.join(ROOT, "schemas", name)))


def uuids(n):
    return [str(uuidlib.UUID(int=i + 1)).upper() for i in range(n)]


def make_plan(n_food=25, n_selfies=3, folder="Photo Sorter"):
    ids = uuids(n_food + n_selfies)
    return {"version": 1, "created": "2026-12-20T00:00:00+00:00", "library": LIB, "folder": folder,
            "albums": [{"key": "food", "name": "Food & drinks", "kind": "photo", "uuids": ids[:n_food]},
                       {"key": "selfies", "name": "Selfies", "kind": "photo", "uuids": ids[n_food:]},
                       {"key": "vclips", "name": "Everyday clips", "kind": "video", "uuids": []}],
            "skipped": {"hidden": 0, "shared": 0, "no_preview": 0},
            "decided_by": {"photos": 0, "claude": n_food + n_selfies, "catch_all": 0, "by_hand": 0}}


def every(plan):
    return [u for a in plan["albums"] for u in a["uuids"]]


@pytest.fixture
def journal(tmp_path):
    return str(tmp_path / "album-journal.jsonl")


def lines(path):
    return [json.loads(l) for l in open(path)] if os.path.exists(path) else []


def test_adds_everything_in_batches_and_logs_it(journal):
    plan = make_plan()
    gw = FakeGateway(LIB, every(plan))
    assert apply(plan, gw, journal, progress=lambda _: None) == 28
    assert gw.folders["Photo Sorter"]["Food & drinks"] == set(plan["albums"][0]["uuids"])
    assert gw.folders["Photo Sorter"]["Selfies"] == set(plan["albums"][1]["uuids"])
    assert "Everyday clips" not in gw.folders["Photo Sorter"]  # empty albums are not made
    adds = [c for c in gw.calls if c[0] == "add"]
    assert [len(c[3]) for c in adds] == [10, 10, 5, 3]
    events = [e["event"] for e in lines(journal)]
    assert events == ["started", "folder_created", "added", "added", "added", "added", "finished"]
    s = schema("album-journal.v1.schema.json")
    for e in lines(journal):
        jsonschema.validate(e, s)


def test_second_run_adds_nothing(journal):
    plan = make_plan()
    gw = FakeGateway(LIB, every(plan))
    apply(plan, gw, journal, progress=lambda _: None)
    before = len(gw.writes())
    assert apply(plan, gw, journal, progress=lambda _: None) == 0
    assert len(gw.writes()) == before


def test_resumes_after_an_error_without_repeating(journal):
    plan = make_plan()
    gw = FakeGateway(LIB, every(plan), fail_on_add=2)
    with pytest.raises(RuntimeError):
        apply(plan, gw, journal, progress=lambda _: None)
    assert lines(journal)[-1]["event"] == "error"
    assert sum(1 for c in gw.calls if c[0] == "add") == 2  # stopped at the first error, no retries
    gw.fail_on_add = None
    assert apply(plan, gw, journal, progress=lambda _: None) == 18  # 28 minus the first batch of 10


def test_refuses_when_photos_has_another_library_open(journal):
    plan = make_plan()
    gw = FakeGateway("/Users/you/Pictures/Test.photoslibrary", every(plan))
    with pytest.raises(ApplyRefused, match="another library open"):
        apply(plan, gw, journal)
    assert gw.writes() == [] and lines(journal) == []


def test_refuses_when_sampled_items_are_missing(journal):
    plan = make_plan()
    gw = FakeGateway(LIB, every(plan)[5:])  # the open library lacks some planned items
    with pytest.raises(ApplyRefused, match="not in the library"):
        apply(plan, gw, journal)
    assert gw.writes() == [] and lines(journal) == []


def test_refuses_a_folder_it_did_not_make(journal):
    plan = make_plan()
    gw = FakeGateway(LIB, every(plan), folders={"Photo Sorter": {"Mine": set()}})
    with pytest.raises(ApplyRefused, match="no record of making it"):
        apply(plan, gw, journal)
    assert gw.writes() == []


def test_uses_a_folder_it_made_earlier(journal):
    plan = make_plan()
    gw = FakeGateway(LIB, every(plan))
    apply(plan, gw, journal, progress=lambda _: None)
    assert folder_made_by_us(lines(journal), LIB + "/", "Photo Sorter")
    plan["albums"][0]["uuids"] = plan["albums"][0]["uuids"][:5]
    assert apply(plan, gw, journal, progress=lambda _: None) == 0


def test_build_plan_matches_schema_and_counts():
    ids = uuids(5)
    recs = [{"id": i, "kind": "photo", "uuid": u} for i, u in enumerate(ids)]
    labels = {"0": "selfies", "1": "food", "2": "food", "3": "other", "4": "selfies"}
    plan = build_plan(recs, CATS, labels, LIB, "Photo Sorter", {"hidden": 1, "shared": 0, "no_preview": 2},
                      by_photos={"0": "selfies", "4": "food"}, overrides={"4": "selfies"}, missing=1)
    jsonschema.validate(plan, schema("album-plan.v1.schema.json"))
    # selfies are one of Photos' own views: counted, never made into an album
    assert {a["key"]: len(a["uuids"]) for a in plan["albums"]} == {"food": 2, "other": 1, "vclips": 0}
    assert plan["left_to_photos"] == [{"key": "selfies", "view": "Selfies", "count": 2}]
    assert plan["decided_by"] == {"photos": 1, "claude": 2, "catch_all": 1, "by_hand": 1}


def test_examples_match_schemas():
    jsonschema.validate(json.load(open(os.path.join(ROOT, "schemas/examples/album-plan.v1.json"))),
                        schema("album-plan.v1.schema.json"))
    s = schema("album-journal.v1.schema.json")
    for line in open(os.path.join(ROOT, "schemas/examples/album-journal.v1.jsonl")):
        jsonschema.validate(json.loads(line), s)
