import datetime, json, os, uuid as uuidlib

import jsonschema
import pytest

from apply_albums import AlbumMisplaced, ApplyRefused, apply, build_plan, created_by_us, undo_renames
from fakes import FakeGateway
from photos_gateway import NameChanged

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = "/Users/you/Pictures/Photos Library.photoslibrary"
DOC = json.load(open(os.path.join(ROOT, "categories-photos.json")))
SKIPPED = {"hidden": 0, "shared": 0, "no_preview": 0}


def schema(name):
    return json.load(open(os.path.join(ROOT, "schemas", name)))


def uuids(n, start=0):
    return [str(uuidlib.UUID(int=i + 1)).upper() for i in range(start, start + n)]


def ts(y, m, d):
    return int(datetime.datetime(y, m, d, 12).timestamp())


def make_plan(n_birthdays=25, n_memes=3):
    ids = uuids(n_birthdays + n_memes)
    return {"version": 3, "created": "2026-12-20T00:00:00+00:00", "library": LIB, "trial": False,
            "folders": [{"name": "Celebrations", "status": "new"}],
            "albums": [{"key": "birthdays", "name": "Birthdays", "folder": "Celebrations", "status": "new", "uuids": ids[:n_birthdays]},
                       {"key": "memes", "name": "Funny & memes", "folder": None, "status": "new", "uuids": ids[n_birthdays:]},
                       {"key": "showers", "name": "Showers", "folder": "Life events", "status": "new", "uuids": []}],
            "renames": [], "drags": [], "merged": [], "retire": [], "left_to_photos": [],
            "skipped": SKIPPED, "decided_by": {"photos": 0, "claude": 28, "catch_all": 0, "by_hand": 0, "in_your_albums": 0}}


def every(plan):
    return [u for a in plan["albums"] for u in a["uuids"]]


@pytest.fixture
def journal(tmp_path):
    return str(tmp_path / "album-journal.jsonl")


def lines(path):
    return [json.loads(l) for l in open(path)] if os.path.exists(path) else []


def quiet(_):
    pass


# ---------- applying ----------

def test_makes_folders_and_albums_at_the_top_level_and_logs_it(journal):
    plan = make_plan()
    gw = FakeGateway(LIB, every(plan))
    assert apply(plan, gw, journal, progress=quiet) == 28
    assert gw.folders == {"Celebrations"}
    assert gw.named("Celebrations", "Birthdays") == set(plan["albums"][0]["uuids"])
    assert gw.named(None, "Funny & memes") == set(plan["albums"][1]["uuids"])  # top level, no folder
    assert gw.find_album("Life events", "Showers") is None                   # empty albums are not made
    assert [len(c[2]) for c in gw.calls if c[0] == "add"] == [10, 10, 5, 3]
    events = [e["event"] for e in lines(journal)]
    assert events == ["started", "folder_created", "album_created", "album_created", "added", "added", "added", "added", "finished"]
    s = schema("album-journal.v2.schema.json")
    for e in lines(journal):
        jsonschema.validate(e, s)
    assert created_by_us(journal, LIB) == ["Celebrations", "Celebrations/Birthdays", "Funny & memes"]


def test_stops_at_the_first_album_photos_puts_outside_its_folder(journal):
    plan = make_plan()
    gw = FakeGateway(LIB, every(plan), misplace=True)
    with pytest.raises(AlbumMisplaced, match='"Birthdays" outside the folder "Celebrations"'):
        apply(plan, gw, journal, progress=quiet)
    assert [c[0] for c in gw.writes()] == ["ensure_folder", "create_album"]  # one stray album, nothing added
    events = [e["event"] for e in lines(journal)]
    assert events == ["started", "folder_created", "album_created", "error"]  # the stray album is on record
    assert created_by_us(journal, LIB) == ["Celebrations", "Celebrations/Birthdays"]


def test_says_what_it_checks_before_the_first_change(journal):
    plan, said = make_plan(), []
    apply(plan, FakeGateway(LIB, every(plan)), journal, progress=said.append)
    checks = [line for line in said if line.startswith("Checking")]
    assert len(checks) == 3 and "2 albums" in checks[2] and said.index(checks[2]) < said.index(next(l for l in said if l.startswith("PROGRESS")))


def test_second_run_adds_nothing(journal):
    plan = make_plan()
    gw = FakeGateway(LIB, every(plan))
    apply(plan, gw, journal, progress=quiet)
    before = len(gw.writes())
    assert apply(plan, gw, journal, progress=quiet) == 0
    assert len(gw.writes()) == before


def test_resumes_after_an_error_without_repeating(journal):
    plan = make_plan()
    gw = FakeGateway(LIB, every(plan), fail_on_add=2)
    with pytest.raises(RuntimeError):
        apply(plan, gw, journal, progress=quiet)
    assert lines(journal)[-1]["event"] == "error"
    assert sum(1 for c in gw.calls if c[0] == "add") == 2  # stopped at the first error, no retries
    gw.fail_on_add = None
    assert apply(plan, gw, journal, progress=quiet) == 18  # 28 minus the first batch of 10
    assert len([c for c in gw.calls if c[0] == "create_album"]) == 2  # its own albums are found again, not twinned


def test_refuses_when_photos_has_another_library_open(journal):
    plan = make_plan()
    gw = FakeGateway("/Users/you/Pictures/Test.photoslibrary", every(plan))
    with pytest.raises(ApplyRefused, match="another library open"):
        apply(plan, gw, journal)
    assert gw.writes() == [] and lines(journal) == []


def test_refuses_when_sampled_items_are_missing(journal):
    plan = make_plan()
    gw = FakeGateway(LIB, every(plan)[5:])
    with pytest.raises(ApplyRefused, match="not in the library"):
        apply(plan, gw, journal)
    assert gw.writes() == [] and lines(journal) == []


def test_refuses_a_new_folder_that_appeared_since_the_plan(journal):
    plan = make_plan()
    gw = FakeGateway(LIB, every(plan), folders={"Celebrations"})
    with pytest.raises(ApplyRefused, match='folder named "Celebrations" now exists'):
        apply(plan, gw, journal)
    assert gw.writes() == []


def test_refuses_a_new_album_that_appeared_since_the_plan(journal):
    plan = make_plan()
    gw = FakeGateway(LIB, every(plan), albums={"A" * 8: {"name": "Funny & memes", "folder": None}})
    with pytest.raises(ApplyRefused, match='album named "Funny & memes" now exists'):
        apply(plan, gw, journal)
    assert gw.writes() == []


def test_adds_to_your_album_wherever_it_sits(journal):
    plan = make_plan()
    mine = uuids(1, start=900)[0]
    plan["albums"][0].update(status="existing", album_uuid=mine)
    plan["folders"][0]["status"] = "existing"
    gw = FakeGateway(LIB, every(plan), folders={"Celebrations"}, albums={mine: {"name": "Birthdays", "folder": None, "items": uuids(2)}})
    assert apply(plan, gw, journal, progress=quiet) == 26  # 2 were in it already
    assert gw.albums[mine]["items"] == set(plan["albums"][0]["uuids"])
    assert gw.find_album("Celebrations", "Birthdays") is None  # no twin made


def test_refuses_when_your_album_is_gone(journal):
    plan = make_plan()
    plan["albums"][0].update(status="existing", album_uuid=uuids(1, start=900)[0])
    gw = FakeGateway(LIB, every(plan))
    with pytest.raises(ApplyRefused, match='your album "Birthdays" is gone'):
        apply(plan, gw, journal)


def renaming_plan():
    plan = make_plan()
    mine = uuids(1, start=900)[0]
    plan["renames"] = [{"album_uuid": mine, "old_name": "Disney 2019", "new_name": "2019-10 Disney World"}]
    return plan, mine


def test_renames_after_adding_and_can_undo(journal):
    plan, mine = renaming_plan()
    gw = FakeGateway(LIB, every(plan), albums={mine: {"name": "Disney 2019", "folder": None}})
    apply(plan, gw, journal, progress=quiet)
    assert gw.album_name(mine) == "2019-10 Disney World"
    assert [e["event"] for e in lines(journal)][-2:] == ["renamed", "finished"]
    apply(plan, gw, journal, progress=quiet)  # a second run doesn't rename again
    assert sum(1 for c in gw.calls if c[0] == "rename_album") == 1
    assert undo_renames(LIB, gw, journal) == ['"2019-10 Disney World" -> "Disney 2019"']
    assert gw.album_name(mine) == "Disney 2019"
    assert undo_renames(LIB, gw, journal) == ["Nothing to undo."]
    for e in lines(journal):
        jsonschema.validate(e, schema("album-journal.v2.schema.json"))


def test_never_renames_an_album_you_renamed_since(journal):
    plan, mine = renaming_plan()
    gw = FakeGateway(LIB, every(plan), albums={mine: {"name": "Orlando!", "folder": None}})
    with pytest.raises(NameChanged):
        apply(plan, gw, journal, progress=quiet)
    assert gw.album_name(mine) == "Orlando!" and lines(journal)[-1]["event"] == "error"


def test_undo_leaves_an_album_you_renamed_since(journal):
    plan, mine = renaming_plan()
    gw = FakeGateway(LIB, every(plan), albums={mine: {"name": "Disney 2019", "folder": None}})
    apply(plan, gw, journal, progress=quiet)
    gw.albums[mine]["name"] = "Best trip ever"
    assert undo_renames(LIB, gw, journal) == ['"Best trip ever" was renamed since; left alone (it was "Disney 2019")']
    assert gw.album_name(mine) == "Best trip ever"


def test_refuses_an_old_plan(journal):
    plan = dict(make_plan(), version=1)
    with pytest.raises(ApplyRefused, match="older version"):
        apply(plan, FakeGateway(LIB, every(plan)), journal)


# ---------- planning ----------

def rec(i, when, kind="photo", trip=None, favorite=False, score=0.5):
    r = {"id": i, "kind": kind, "uuid": uuids(1, start=i)[0], "taken": when, "photos": {"favorite": favorite, "score": score}}
    if trip:
        r["trip"] = trip
    return r


TRIPS = {"t1": {"id": "t1", "name": "2024-10 Disney World", "start": ts(2024, 10, 1), "end": ts(2024, 10, 5),
                "place": "Disney World", "count": 300},
         "t2": {"id": "t2", "name": "2024-11 Dayton", "start": ts(2024, 11, 1), "end": ts(2024, 11, 1),
                "place": "Dayton", "count": 4}}


def plan_for(labelled, trial=True, existing=None, proposals=(), extras=None, aliases=None, made_before=None):
    recs = [r for r, _ in labelled]
    labels = {str(r["id"]): l for r, l in labelled}
    plan = build_plan(recs, DOC, labels, LIB, SKIPPED, {}, {}, 0, TRIPS, existing, list(proposals), trial,
                      extras_found=extras, aliases=aliases, made_before=made_before)
    jsonschema.validate(plan, schema("album-plan.v3.schema.json"))
    return plan


def albums(plan):
    return {(a["folder"], a["name"]): len(a["uuids"]) for a in plan["albums"] if a["key"] != "best_of"}


def test_priority_trips_and_dated_names():
    day = ts(2024, 10, 2)
    plan = plan_for([
        (rec(0, day, trip="t1"), "birthdays"),     # before trips in the list: stays a birthday
        (rec(1, day, trip="t1"), "beach_days"),    # after trips: goes to the trip
        (rec(2, day, trip="t1", kind="video"), "everyday"),
        (rec(3, day, trip="t2"), "beach_days"),    # a 4-item trip is too small for an album
        (rec(4, day), "everyday"),
        (rec(5, ts(2019, 3, 3)), "everyday"),
        (rec(6, day), "selfies"),                  # Photos' own view: no album
        (rec(7, day, trip="t1"), "selfies"),       # ...unless it's on a trip
        (rec(8, day), "memes"),
    ])
    assert albums(plan) == {("Celebrations", "Birthdays"): 1, ("Trips", "2024-10 Disney World"): 3,
                            ("Outings", "Beach days"): 1, ("Everyday", "2024 Everyday"): 1,
                            ("Everyday", "2019 Everyday"): 1, (None, "Funny & memes"): 1}
    assert {x["key"]: x["count"] for x in plan["left_to_photos"] if x["count"]} == {"selfies": 1}
    assert [f["name"] for f in plan["folders"] if not f["name"].startswith("Best of/")] == \
        ["Best of", "Celebrations", "Everyday", "Outings", "Trips"]


def test_small_albums_fold_into_other_on_a_full_scan_only():
    day = ts(2024, 7, 4)
    labelled = [(rec(i, day), "winter_sports") for i in range(3)] + [(rec(10 + i, day), "kids_teams") for i in range(30)]
    full, trial = plan_for(labelled, trial=False), plan_for(labelled, trial=True)
    assert albums(full) == {("Sports", "Other sports"): 3, ("Sports", "Kids' teams"): 30}
    assert full["merged"] == [{"from": "Winter sports", "into": "Other sports", "count": 3}]
    assert albums(trial) == {("Sports", "Winter sports"): 3, ("Sports", "Kids' teams"): 30} and trial["merged"] == []


def test_best_of_is_one_album_per_year_and_skips_memes():
    labelled = [(rec(0, ts(2024, 1, 1), favorite=True), "everyday"), (rec(1, ts(2024, 1, 2), favorite=True), "memes"),
                (rec(2, ts(2023, 1, 1), score=0.9), "beach_days")]
    plan = plan_for(labelled)
    best = {a["name"]: a["uuids"] for a in plan["albums"] if a["key"] == "best_of"}
    assert best == {"2023 Best of": [labelled[2][0]["uuid"]], "2024 Best of": [labelled[0][0]["uuid"]]}
    assert {a["name"]: a["folder"] for a in plan["albums"] if a["key"] == "best_of"} == \
        {"2023 Best of": "Best of/2023", "2024 Best of": "Best of/2024"}
    names = [f["name"] for f in plan["folders"]]
    assert names.index("Best of") < names.index("Best of/2023")  # a top folder is made before its subfolders


def test_adopted_albums_are_renamed_dragged_and_filled():
    mine, other = uuids(2, start=900)
    in_it = rec(0, ts(2024, 10, 2), trip="t1")
    new = rec(1, ts(2024, 10, 3), trip="t1")
    existing = {"version": 1, "library": LIB, "folders": [["Family"], ["Celebrations"]],
                "albums": [{"uuid": mine, "title": "Disney 24", "folder": ["Family"], "count": 1, "start": None, "end": None,
                            "members": [in_it["uuid"]]},
                           {"uuid": other, "title": "Birthdays", "folder": ["Celebrations"], "count": 0, "start": None,
                            "end": None, "members": []}]}
    proposals = [{"album_uuid": mine, "old_name": "Disney 24", "action": "adopt", "key": "trips", "new_name": "2024-10 Disney World"}]
    plan = plan_for([(in_it, "beach_days"), (new, "beach_days"), (rec(2, ts(2024, 1, 1)), "birthdays")],
                    existing=existing, proposals=proposals)
    trip = next(a for a in plan["albums"] if a["name"] == "2024-10 Disney World")
    assert trip["status"] == "existing" and trip["album_uuid"] == mine and trip["uuids"] == [new["uuid"]]
    assert plan["decided_by"]["in_your_albums"] == 1      # already in your album: no second album
    assert plan["renames"] == [{"album_uuid": mine, "old_name": "Disney 24", "new_name": "2024-10 Disney World"}]
    assert plan["drags"] == [{"album_uuid": mine, "name": "2024-10 Disney World", "from": ["Family"], "to": "Trips"}]
    bday = next(a for a in plan["albums"] if a["name"] == "Birthdays")
    assert bday["status"] == "existing" and bday["album_uuid"] == other  # same name, same spot: used, not twinned
    assert {f["name"]: f["status"] for f in plan["folders"]}["Celebrations"] == "existing"


def test_a_trip_that_is_your_album_takes_your_name():
    mine = uuids(1, start=900)[0]
    in_it, new = rec(0, ts(2024, 10, 2), trip="t1"), rec(1, ts(2024, 10, 3), trip="t1")
    existing = {"version": 1, "library": LIB, "folders": [],
                "albums": [{"uuid": mine, "title": "Mickey '24", "folder": [], "count": 1, "start": None, "end": None,
                            "members": [in_it["uuid"]]}]}
    proposals = [{"album_uuid": mine, "old_name": "Mickey '24", "action": "adopt", "key": "trips", "new_name": "2024-10 Mickey",
                  "trip": "t1"}]
    plan = plan_for([(in_it, "beach_days"), (new, "beach_days")], existing=existing, proposals=proposals)
    trips = [a for a in plan["albums"] if a["folder"] == "Trips"]
    assert [(a["name"], a["status"], a["uuids"]) for a in trips] == [("2024-10 Mickey", "existing", [new["uuid"]])]
    assert "2024-10 Disney World" not in {a["name"] for a in plan["albums"]}  # Photos' name isn't twinned beside yours


def test_kept_albums_are_left_alone():
    mine = uuids(1, start=900)[0]
    r = rec(0, ts(2024, 1, 1))
    existing = {"version": 1, "library": LIB, "folders": [],
                "albums": [{"uuid": mine, "title": "Wallpapers", "folder": [], "count": 1, "start": None, "end": None,
                            "members": [r["uuid"]]}]}
    plan = plan_for([(r, "everyday")], existing=existing,
                    proposals=[{"album_uuid": mine, "old_name": "Wallpapers", "action": "keep"}])
    assert plan["renames"] == plan["drags"] == [] and albums(plan) == {("Everyday", "2024 Everyday"): 1}


def test_examples_match_schemas():
    for example, name in (("album-plan.v3.json", "album-plan.v3.schema.json"),
                          ("album-plan.v2.json", "album-plan.v2.schema.json"),
                          ("album-renames.v1.json", "album-renames.v1.schema.json"),
                          ("existing-albums.v1.json", "existing-albums.v1.schema.json"),
                          ("album-plan.v1.json", "album-plan.v1.schema.json")):
        jsonschema.validate(json.load(open(os.path.join(ROOT, "schemas/examples", example))), schema(name))
    for jl, name in (("album-journal.v2.jsonl", "album-journal.v2.schema.json"), ("album-journal.v1.jsonl", "album-journal.v1.schema.json")):
        for line in open(os.path.join(ROOT, "schemas/examples", jl)):
            jsonschema.validate(json.loads(line), schema(name))


# ---------- extras (hobbies, games), subfolders, retire ----------

def test_extras_are_added_on_top_of_the_main_album():
    a, b, c = rec(0, ts(2024, 3, 1)), rec(1, ts(2024, 3, 2)), rec(2, ts(2024, 3, 3))
    plan = plan_for([(a, "projects"), (b, "halloween"), (c, "screenshots")],
                    extras={"0": {"extras": ["printing_3d", "making"], "game": None},
                            "1": {"extras": ["cosplay"], "game": None},
                            "2": {"extras": [], "game": None}})
    got = {(x["folder"], x["name"]): (x["uuids"], x.get("extra", False)) for x in plan["albums"] if x["key"] != "best_of"}
    assert got[("Home", "Projects & repairs")] == ([a["uuid"]], False)
    assert got[("Hobbies", "3D printing & design")] == ([a["uuid"]], True)
    assert got[("Hobbies", "Building & making")] == ([a["uuid"]], True)
    assert got[("Celebrations", "Halloween")] == ([b["uuid"]], False)
    assert got[("Hobbies", "Cosplay")] == ([b["uuid"]], True)
    assert "Hobbies" in [f["name"] for f in plan["folders"]]


def test_game_screenshots_get_an_album_per_title_and_small_titles_share_one():
    recs = [rec(i, ts(2024, 5, 1 + i % 20)) for i in range(14)]
    found = {str(i): {"extras": ["games"], "game": "Pokémon GO" if i < 10 else "pokemon go" if i < 11 else "Halo"} for i in range(13)}
    found["13"] = {"extras": ["games"], "game": None}  # a game Claude couldn't name
    plan = plan_for([(r, "screenshots") for r in recs], extras=found)
    games = {x["name"]: len(x["uuids"]) for x in plan["albums"] if x["key"] == "games"}
    assert games == {"Pokémon GO": 11, "Other games": 3}
    assert all(x["folder"] == "Hobbies/Video games" for x in plan["albums"] if x["key"] == "games")
    assert [f["name"] for f in plan["folders"] if f["name"].startswith("Hobbies")] == ["Hobbies", "Hobbies/Video games"]


def test_title_aliases_merge_spellings():
    recs = [rec(i, ts(2024, 5, 1)) for i in range(10)]
    found = {str(i): {"extras": ["games"], "game": "Zelda TOTK" if i % 2 else "Tears of the Kingdom"} for i in range(10)}
    plan = plan_for([(r, "screenshots") for r in recs], extras=found,
                    aliases={"Zelda TOTK": "Zelda: Tears of the Kingdom", "Tears of the Kingdom": "Zelda: Tears of the Kingdom"})
    assert {x["name"]: len(x["uuids"]) for x in plan["albums"] if x["key"] == "games"} == {"Zelda: Tears of the Kingdom": 10}


def test_albums_an_earlier_run_made_and_the_layout_dropped_are_listed_to_retire():
    r = rec(0, ts(2024, 1, 1), favorite=True)
    old_best, gone = uuids(2, start=700)
    existing = {"version": 1, "library": LIB, "folders": [["Best of"]],
                "albums": [{"uuid": old_best, "title": "2024 Best of", "folder": ["Best of"], "count": 1, "start": None,
                            "end": None, "members": [r["uuid"]]}]}
    plan = plan_for([(r, "everyday")], existing=existing,
                    made_before={("Best of", "2024 Best of"): old_best, ("Best of", "2019 Best of"): gone})
    assert plan["retire"] == [{"folder": "Best of", "name": "2019 Best of", "album_uuid": gone},
                              {"folder": "Best of", "name": "2024 Best of", "album_uuid": old_best}]
    new = next(a for a in plan["albums"] if a["key"] == "best_of")
    assert (new["folder"], new["status"]) == ("Best of/2024", "new")


def test_makes_subfolders_after_their_parent_and_albums_inside_them(journal):
    plan = make_plan()
    ids = every(plan)
    plan["folders"] = [{"name": "Hobbies", "status": "new"}, {"name": "Hobbies/Video games", "status": "new"},
                       {"name": "Celebrations", "status": "new"}]
    plan["albums"].append({"key": "games", "name": "Pokémon GO", "folder": "Hobbies/Video games", "status": "new",
                           "extra": True, "uuids": ids[:3]})
    gw = FakeGateway(LIB, ids)
    apply(plan, gw, journal, progress=quiet)
    assert gw.named("Hobbies/Video games", "Pokémon GO") == set(ids[:3])
    assert gw.named("Celebrations", "Birthdays") >= set(ids[:3])  # the same items stay in their main album
    made = [c[1] for c in gw.calls if c[0] == "ensure_folder"]
    assert made.index("Hobbies") < made.index("Hobbies/Video games")


def test_stops_at_a_subfolder_photos_puts_in_the_wrong_place(journal):
    plan = make_plan()
    plan["folders"] = [{"name": "Hobbies", "status": "new"}, {"name": "Hobbies/Video games", "status": "new"},
                       {"name": "Celebrations", "status": "new"}]
    gw = FakeGateway(LIB, every(plan), misplace_folders=True)
    with pytest.raises(AlbumMisplaced, match="Video games"):
        apply(plan, gw, journal, progress=quiet)
    assert [c for c in gw.writes() if c[0] != "ensure_folder"] == []
    assert [e["event"] for e in lines(journal)][-1] == "error"


def test_refuses_an_older_plan(journal):
    plan = dict(make_plan(), version=2)
    with pytest.raises(ApplyRefused, match="older version"):
        apply(plan, FakeGateway(LIB, every(plan)), journal, progress=quiet)


def test_the_title_pass_wins_over_the_first_guess(tmp_path, monkeypatch):
    import apply_albums
    extras, titles = tmp_path / "answers", tmp_path / "titles"
    extras.mkdir(); titles.mkdir()
    (extras / "call_0000.json").write_text(json.dumps({"1": {"extras": ["games"], "game": "Peglin"}, "2": {"extras": [], "game": None}}))
    (titles / "call_0000.json").write_text(json.dumps({"1": "Balatro"}))
    monkeypatch.setattr(apply_albums, "EXTRAS", str(extras))
    monkeypatch.setattr(apply_albums, "EXTRA_TITLES", str(titles))
    assert apply_albums.load_extras() == {"1": {"extras": ["games"], "game": "Balatro"}, "2": {"extras": [], "game": None}}


def test_reports_folders_that_vanished_during_a_run():
    from apply_albums import tree_changes
    before = "Top level: 2 albums\n[Trips]  51 albums\n[Vacations]  11 albums\n[Hobbies]  0 albums\n    [Video games]  0 albums"
    after = "Top level: 2 albums\n[Trips]  62 albums\n[Best of]  0 albums\n    [2024]  1 albums"
    plan = {"folders": [{"name": "Best of", "status": "new"}, {"name": "Best of/2024", "status": "new"},
                        {"name": "Hobbies", "status": "new"}, {"name": "Sports", "status": "new"}]}
    lines = tree_changes(before, after, plan)
    assert any('"Hobbies" was in Photos when the run started' in l for l in lines)
    assert any('"Hobbies/Video games" was in Photos' in l for l in lines)
    assert any('"Vacations" was in Photos' in l for l in lines)
    assert any('"Sports" is planned but Photos does not show it' in l for l in lines)
    assert not any("Best of" in l for l in lines)
    assert tree_changes(None, after, plan) == []
