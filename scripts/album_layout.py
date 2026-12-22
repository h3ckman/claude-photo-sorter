"""The album layout in Photos mode: names, trips, Best of and small-album folding. Pure functions.

Photos gives an album only a name (its scripting has no date field), so dated albums start with the
date and a name sort is a date sort: "2024-10 Disney World", "2024 Everyday", "2024 Best of".
Names stay under 32 characters; the place or label is shortened, never the date.
Dates are the item's own local date (when it was taken), not when it was imported.
"""
from __future__ import annotations

import collections
import datetime
import re
import unicodedata
from dataclasses import dataclass

MAX_LEN = 31
TRIP_GAP = datetime.timedelta(days=2)   # a longer gap between trip items starts a new trip
MIN_TRIP = 10                           # smaller trips go to that year's Everyday album
MIN_ALBUM = 25                          # on a full scan, smaller albums fold into their folder's Other album
NO_DATE = "No date"


def shorten(text: str, limit: int) -> str:
    """Cut to `limit` characters at a word boundary when there is one. No ellipsis: names stay plain."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if " " in cut[limit // 2:]:
        cut = cut[:cut.rindex(" ")]
    return cut.rstrip(" ,&-")


def local_date(taken: int | None) -> datetime.date | None:
    return datetime.datetime.fromtimestamp(taken).date() if taken is not None else None


def year_name(year: int | None, label: str) -> str:
    """'2024 Everyday'. Items without a date get 'Everyday, no date'."""
    if year is None:
        return shorten(f"{label}, {NO_DATE.lower()}", MAX_LEN)
    return f"{year} {shorten(label, MAX_LEN - 5)}"


def trip_name(place: str, start: datetime.date) -> str:
    """'2024-10 Disney World', dated by the month the trip started."""
    return f"{start.year}-{start.month:02d} {shorten(place or 'Trip', MAX_LEN - 8)}"


@dataclass(frozen=True)
class TripItem:
    uuid: str
    taken: int          # unix seconds
    place: str          # Photos' moment title, "" when it has none


@dataclass(frozen=True)
class Trip:
    id: str
    name: str
    start: int
    end: int
    place: str
    count: int

    def asdict(self) -> dict:
        return {"id": self.id, "name": self.name, "start": self.start, "end": self.end, "place": self.place, "count": self.count}


def group_trips(items: list[TripItem]) -> tuple[list[Trip], dict[str, str]]:
    """Photos marks items that are part of a trip but not which trip. Group them by time: a gap of
    more than TRIP_GAP starts a new trip. Each trip is named after its most common place.
    Returns the trips (oldest first) and {uuid: trip id}."""
    groups: list[list[TripItem]] = []
    for it in sorted(items, key=lambda i: (i.taken, i.uuid)):
        if groups and it.taken - groups[-1][-1].taken <= TRIP_GAP.total_seconds():
            groups[-1].append(it)
        else:
            groups.append([it])
    trips, member, used = [], {}, collections.Counter()
    for n, g in enumerate(groups, 1):
        places = collections.Counter(i.place for i in g if i.place)
        place = places.most_common(1)[0][0] if places else "Trip"
        name = trip_name(place, local_date(g[0].taken))
        used[name] += 1
        if used[name] > 1:  # two trips to the same place in the same month
            name = trip_name(f"{shorten(place, MAX_LEN - 11)} {used[name]}", local_date(g[0].taken))
        trip = Trip(f"t{n}", name, g[0].taken, g[-1].taken, place, len(g))
        trips.append(trip)
        member.update({i.uuid: trip.id for i in g})
    return trips, member


def best_of(recs: list[dict], eligible: set[str], per_year: int, most: int, per_day: int) -> dict[int, list[str]]:
    """{year: [uuid, ...]} for the yearly Best of albums.

    recs: inventory records ({"uuid", "taken", "photos": {"favorite", "score"}}), only those whose
    category may be picked (`eligible` ids). Every favorite comes first, best score first, up to `most`.
    Under `per_year`, the highest-scored other items fill it up, at most `per_day` from one day.
    """
    by_year: dict[int, list[dict]] = collections.defaultdict(list)
    for r in recs:
        if str(r["id"]) in eligible and r.get("taken") is not None:
            by_year[local_date(r["taken"]).year].append(r)
    out = {}
    for year, rs in sorted(by_year.items()):
        def score(r):
            return r.get("photos", {}).get("score") or 0.0
        favs = sorted((r for r in rs if r.get("photos", {}).get("favorite")), key=score, reverse=True)[:most]
        picks = [r["uuid"] for r in favs]
        days = collections.Counter()
        for r in sorted((r for r in rs if not r.get("photos", {}).get("favorite")), key=score, reverse=True):
            if len(picks) >= per_year:
                break
            day = local_date(r["taken"])
            if score(r) > 0 and days[day] < per_day:
                days[day] += 1
                picks.append(r["uuid"])
        if picks:
            out[year] = picks
    return out


def title_key(title: str) -> str:
    """What makes two spellings of a game title the same: case, spaces and punctuation don't count."""
    return re.sub(r"[^0-9a-z]+", "", unicodedata.normalize("NFKD", title).casefold())


def title_albums(titles: dict[str, str], aliases: dict[str, str], least: int, other: str) -> dict[str, list[str]]:
    """{album name: [uuid, ...]} for items with a title (video games).

    titles: {uuid: title as Claude read it}; aliases: {any spelling: the name to use} (work/game-titles.json).
    Spellings that differ only in case, spaces or punctuation are one title, named by its most common
    spelling. Titles with fewer than `least` items share the `other` album."""
    by_alias = {title_key(k): v for k, v in aliases.items()}
    groups: dict[str, list[str]] = {}
    spellings: dict[str, collections.Counter] = {}
    for uuid, raw in titles.items():
        raw = " ".join(str(raw).split())
        if not raw:
            continue
        name = by_alias.get(title_key(raw), raw)
        k = title_key(name)
        if not k:
            continue
        groups.setdefault(k, []).append(uuid)
        spellings.setdefault(k, collections.Counter())[name] += 1
    out: dict[str, list[str]] = {}
    for k, uuids in groups.items():
        name = shorten(spellings[k].most_common(1)[0][0].replace("/", "-"), MAX_LEN) if len(uuids) >= least else other
        out.setdefault(name, []).extend(uuids)
    return out
