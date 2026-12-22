"""label_extras.py with a fake Claude: answers are parsed strictly, resumed, and compared fairly."""
import json, os

import jsonschema
import pytest
from PIL import Image

import contact_sheets
import label_extras
from label_extras import agreement, make_calls, parse, run_all

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEYS = {"printing_3d", "making", "cosplay", "games"}
EXTRAS = [{"key": k, "rule": k} for k in sorted(KEYS)]


def test_parse_reads_only_tiles_with_extras_and_titles():
    ids = ["7", "8", "9"]
    got = parse('Sure: {"_count": 3, "1": ["printing_3d", "making", "making"], "3": ["games:Halo Infinite", "nope"], "9": ["cosplay"]}',
                ids, KEYS)
    assert got == {"7": {"extras": ["printing_3d", "making"], "game": None},
                   "8": {"extras": [], "game": None},
                   "9": {"extras": ["games"], "game": "Halo Infinite"}}


def test_parse_refuses_an_answer_that_skipped_tiles_or_isnt_json():
    assert parse('{"_count": 2, "1": ["cosplay"]}', ["1", "2", "3"], KEYS) is None
    assert parse("I couldn't read the images", ["1"], KEYS) is None


def test_an_unreadable_title_leaves_the_game_unnamed():
    assert parse('{"_count": 1, "1": ["games:?"]}', ["5"], KEYS) == {"5": {"extras": ["games"], "game": None}}


@pytest.fixture
def thumbs(tmp_path, monkeypatch):
    monkeypatch.setattr(contact_sheets, "THUMBS", str(tmp_path / "thumbs"))
    os.makedirs(tmp_path / "thumbs")
    recs = []
    for i in range(70):
        Image.new("RGB", (20, 20), "gray").save(tmp_path / "thumbs" / f"{i}.jpg")
        recs.append({"id": i, "kind": "video" if i % 9 == 0 else "photo"})
    return recs


def test_calls_number_tiles_from_one_and_resume(thumbs, tmp_path, monkeypatch):
    monkeypatch.setattr(label_extras, "WORKERS", 1)
    calls = make_calls(thumbs, "small", 1, str(tmp_path / "sheets"))
    assert [len(c[1]) for c in calls] == [64, 6]
    asked = []

    def fake(text):
        asked.append(text)
        n = len(calls[0][1]) if "sheet_00000" in text else len(calls[1][1])
        return json.dumps({"_count": n, "2": ["cosplay"]}), 0.5, 100

    answer = lambda n: str(tmp_path / f"call_{n}.json")
    found, cost, used, made, failed, items = run_all(calls, EXTRAS, answer, ask=fake, progress=lambda _: None)
    assert (cost, used, made, failed, items) == (1.0, 200, 2, [], 70)
    assert found["1"] == {"extras": ["cosplay"], "game": None} and found["65"]["extras"] == ["cosplay"]
    again = run_all(calls, EXTRAS, answer, ask=fake, progress=lambda _: None)
    assert len(asked) == 2 and again[3] == 0 and again[0] == found  # resumed from the saved answers


def test_a_call_that_never_answers_well_is_reported_not_guessed(thumbs, tmp_path, monkeypatch):
    monkeypatch.setattr(label_extras, "WORKERS", 1)
    monkeypatch.setattr(label_extras.time, "sleep", lambda _: None)
    calls = make_calls(thumbs[:5], "small", 1, str(tmp_path / "sheets"))
    found, *_, failed, _ = run_all(calls, EXTRAS, ask=lambda t: ("no", 0.1, 1), progress=lambda _: None)
    assert found == {} and len(failed) == 1


def test_agreement_counts_missed_extras_and_titles():
    ref = {"1": {"extras": ["games"], "game": "Halo"}, "2": {"extras": ["cosplay"], "game": None}, "3": {"extras": [], "game": None}}
    other = {"1": {"extras": ["games"], "game": "Halo 3"}, "2": {"extras": [], "game": None}, "3": {"extras": [], "game": None}}
    same, missed, titles = agreement(other, ref)
    assert (round(same, 2), missed, titles) == (0.67, 1, 1)


def test_example_matches_schema():
    schema = json.load(open(os.path.join(ROOT, "schemas", "extras.v1.schema.json")))
    jsonschema.validate(json.load(open(os.path.join(ROOT, "schemas", "examples", "extras.v1.json"))), schema)


def test_titles_are_parsed_and_question_marks_mean_unknown():
    assert label_extras.parse_titles('{"_count": 3, "1": "Balatro", "2": "?", "3": "  Mario   Kart 8 "}', ["4", "5", "6"]) == \
        {"4": "Balatro", "5": None, "6": "Mario Kart 8"}
    assert label_extras.parse_titles('{"_count": 2, "1": "Balatro"}', ["4", "5", "6"]) is None


def test_the_title_pass_looks_only_at_games_once_with_large_tiles(thumbs, tmp_path, monkeypatch):
    monkeypatch.setattr(label_extras, "WORKERS", 1)
    monkeypatch.setattr(label_extras, "TITLES", str(tmp_path / "titles"))
    monkeypatch.setattr(label_extras, "TITLE_SHEETS", 1)
    found = {str(r["id"]): {"extras": ["games"] if r["id"] < 35 else [], "game": None} for r in thumbs}
    asked = []

    def fake(text):
        asked.append(text)
        tiles = 30 if "sheet_00000" in text else 5  # 35 games: one large sheet of 30, then 5 (one sheet a call here)
        return json.dumps({"_count": tiles, **{str(i): f"Game {i}" for i in range(1, tiles + 1)}}), 0.2, 10

    made, cost, used, failed, items = label_extras.title_pass(thumbs, found, ask=fake, progress=lambda _: None)
    assert (made, failed, items) == (2, [], 35) and all("Each tile on these contact sheets" in t for t in asked)
    titles = label_extras.titles_read()
    assert len(titles) == 35 and titles["0"] == "Game 1"
    assert label_extras.title_pass(thumbs, found, ask=fake, progress=lambda _: None)[0] == 0  # nothing left to ask
