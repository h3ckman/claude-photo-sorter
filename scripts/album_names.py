"""Short, dated names for albums and folders in Photos.

Photos gives an album only a name (its scripting has no date field), so the date goes in the name.
Rules:
  - The date comes first, so sorting by name puts albums in date order: "2024 Summer", "2024-07 Italy".
  - Only as much date as the album needs: a year for things that happen once a year (holidays,
    seasons, a person's year), a year and month for things that can happen several times a year
    (trips, events).
  - Winter crosses New Year, so it gets both years: "2024-25 Winter" holds Dec 2024 to Feb 2025.
  - Categories ("Selfies", "Food & drinks") are not dated: they span the whole library.
  - Names stay under MAX_LEN characters; the subject is shortened, never the date.
Dates are the photo's own local date (when and where it was taken), not when it was imported.
"""
from __future__ import annotations

import datetime

MAX_LEN = 32
FOLDERS = {"people": "People", "trips": "Trips", "holidays": "Holidays", "events": "Events", "seasons": "Seasons"}


def shorten(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:max(1, limit - 1)].rstrip(" ,&-") + "…"


def _name(date_part: str, subject: str) -> str:
    return f"{date_part} {shorten(subject, MAX_LEN - len(date_part) - 1)}"


def year(d: datetime.date) -> str:
    return f"{d.year}"


def year_month(d: datetime.date) -> str:
    return f"{d.year}-{d.month:02d}"


def season_name(season: str, d: datetime.date) -> str:
    """'2024 Summer'; winter is named for both years it spans: '2024-25 Winter'."""
    season = season.strip().title()
    if season == "Winter":
        start = d.year if d.month >= 7 else d.year - 1  # Dec belongs with the next Jan and Feb
        return _name(f"{start}-{(start + 1) % 100:02d}", season)
    return _name(year(d), season)


def holiday_name(holiday: str, d: datetime.date) -> str:
    """'2025 Christmas'. New Year's photos from Jan 1 go with the year they start."""
    return _name(year(d), holiday)


def event_name(event: str, d: datetime.date) -> str:
    """'2024-05 Birthday': events repeat within a year, so they get the month."""
    return _name(year_month(d), event)


def trip_name(place: str, start: datetime.date) -> str:
    """'2024-07 Italy', dated by the month the trip started."""
    return _name(year_month(start), place or "Trip")


def people_subject(names: list[str]) -> str:
    """One person: as tagged in Photos. Two or three: first names joined with '&'. More: 'Katie, Suzy +3'."""
    names = sorted(dict.fromkeys(n.strip() for n in names if n.strip()))
    if not names:
        raise ValueError("people_subject needs at least one name")
    if len(names) == 1:
        return names[0]
    first = [n.split()[0] for n in names]
    if len(first) <= 3:
        return " & ".join(first)
    return f"{first[0]}, {first[1]} +{len(first) - 2}"


def people_year_name(names: list[str], d: datetime.date) -> str:
    """'2024 Katie & Suzy': one album per year, so you can watch kids grow up."""
    return _name(year(d), people_subject(names))
