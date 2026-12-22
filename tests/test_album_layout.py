import datetime

import pytest

from album_layout import MAX_LEN, TripItem, best_of, group_trips, shorten, trip_name, year_name


def ts(y, m, d, h=12):
    return int(datetime.datetime(y, m, d, h).timestamp())


def test_names_start_with_the_date_and_stay_short():
    assert year_name(2024, "Everyday") == "2024 Everyday"
    assert year_name(None, "Everyday") == "Everyday, no date"
    assert trip_name("Disney World", datetime.date(2024, 10, 3)) == "2024-10 Disney World"
    long = trip_name("Acadia National Park and Bar Harbor, Maine", datetime.date(2023, 8, 1))
    assert len(long) <= MAX_LEN and long.startswith("2023-08 Acadia") and not long.endswith(("…", " ", ","))


@pytest.mark.parametrize("text,limit,out", [("Outer Banks", 20, "Outer Banks"),
                                            ("Walt Disney World Resort", 12, "Walt Disney"),
                                            ("Supercalifragilistic", 8, "Supercal")])
def test_shorten_cuts_at_words(text, limit, out):
    assert shorten(text, limit) == out


def test_trips_split_on_gaps_and_take_the_common_place():
    items = [TripItem("a", ts(2024, 10, 1), "Disney World"), TripItem("b", ts(2024, 10, 2), "Orlando"),
             TripItem("c", ts(2024, 10, 3), "Disney World"),
             TripItem("d", ts(2025, 7, 4), "Outer Banks"), TripItem("e", ts(2025, 7, 5), "")]
    trips, member = group_trips(items)
    assert [(t.name, t.count) for t in trips] == [("2024-10 Disney World", 3), ("2025-07 Outer Banks", 2)]
    assert member == {"a": "t1", "b": "t1", "c": "t1", "d": "t2", "e": "t2"}


def test_two_trips_to_one_place_in_one_month_get_numbered():
    items = [TripItem("a", ts(2024, 6, 1), "Cape Cod"), TripItem("b", ts(2024, 6, 20), "Cape Cod")]
    trips, _ = group_trips(items)
    assert [t.name for t in trips] == ["2024-06 Cape Cod", "2024-06 Cape Cod 2"]


def rec(i, when, favorite=False, score=0.5):
    return {"id": i, "uuid": f"U{i}", "taken": when, "photos": {"favorite": favorite, "score": score}}


def test_best_of_takes_favorites_first_then_fills_with_the_best():
    recs = [rec(0, ts(2024, 1, 1), favorite=True, score=0.1), rec(1, ts(2024, 1, 2), score=0.9),
            rec(2, ts(2024, 1, 2), score=0.8), rec(3, ts(2024, 1, 3), score=0.7), rec(4, ts(2024, 1, 4), score=0.95),
            rec(5, ts(2023, 5, 5), score=0.6)]
    eligible = {str(r["id"]) for r in recs} - {"4"}  # e.g. a meme: never picked
    picks = best_of(recs, eligible, per_year=3, most=100, per_day=1)
    assert picks == {2023: ["U5"], 2024: ["U0", "U1", "U3"]}  # one per day: U2 shares U1's day


def test_best_of_caps_favorites():
    recs = [rec(i, ts(2024, 2, 1 + i % 20), favorite=True, score=i / 100) for i in range(30)]
    picks = best_of(recs, {str(i) for i in range(30)}, per_year=5, most=10, per_day=3)
    assert picks[2024] == [f"U{i}" for i in range(29, 19, -1)]
