import datetime as dt

import pytest

from album_names import (MAX_LEN, event_name, holiday_name, people_subject, people_year_name, season_name,
                         shorten, trip_name)


@pytest.mark.parametrize("season,day,name", [
    ("Summer", dt.date(2024, 7, 4), "2024 Summer"),
    ("autumn", dt.date(2023, 10, 1), "2023 Autumn"),
    ("Winter", dt.date(2024, 12, 24), "2024-25 Winter"),
    ("Winter", dt.date(2025, 2, 1), "2024-25 Winter"),
    ("Winter", dt.date(2000, 1, 5), "1999-00 Winter"),
])
def test_seasons(season, day, name):
    assert season_name(season, day) == name


def test_holidays_events_trips():
    assert holiday_name("Christmas", dt.date(2025, 12, 25)) == "2025 Christmas"
    assert event_name("Birthday", dt.date(2024, 5, 9)) == "2024-05 Birthday"
    assert trip_name("Italy", dt.date(2024, 7, 28)) == "2024-07 Italy"
    assert trip_name("", dt.date(2024, 7, 28)) == "2024-07 Trip"


@pytest.mark.parametrize("names,subject", [
    (["Katie Smith"], "Katie Smith"),
    (["Suzy Smith", "Katie Smith"], "Katie & Suzy"),
    (["Katie", "Suzy", "Maria"], "Katie & Maria & Suzy"),
    (["Katie", "Suzy", "Maria", "Ben", "Ana"], "Ana, Ben +3"),
    (["Katie", "Katie", " "], "Katie"),
])
def test_people(names, subject):
    assert people_subject(names) == subject


def test_people_need_a_name():
    with pytest.raises(ValueError):
        people_subject([" "])


def test_names_stay_short_and_keep_the_date():
    long = people_year_name(["Alexandria Konstantinopoulou-Whitfield"], dt.date(2019, 3, 1))
    assert len(long) <= MAX_LEN and long.startswith("2019 ") and long.endswith("…")
    trip = trip_name("Santa Margherita Ligure, Liguria, Italy", dt.date(2024, 7, 1))
    assert len(trip) <= MAX_LEN and trip.startswith("2024-07 ")
    assert shorten("a  b", 10) == "a b"


def test_names_sort_in_date_order():
    names = [event_name("Birthday", dt.date(2024, 11, 2)), trip_name("Rome", dt.date(2023, 7, 1)),
             event_name("Concert", dt.date(2024, 2, 9))]
    assert sorted(names) == ["2023-07 Rome", "2024-02 Concert", "2024-11 Birthday"]
