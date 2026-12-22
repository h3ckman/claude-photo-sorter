"""Photos mode: what Photos already knows, used as input to our categories, never copied as albums.

Photos has its own views that fill themselves: People & Pets, Selfies, Screenshots, Screen Recordings,
Documents, Trips, Memories and more. We don't rebuild any of them as albums. Photos' data is used only to
decide our categories: it sorts the obvious items for free (step 1, the rules below) and gives Claude hints
(caption, labels, trip, holidays, events, place) for the rest. Categories with a `view` in the folder list
are one of Photos' own views: their items get no album.

Pure functions, easy to test. Each rule targets one category key and is used only when that folder
exists in the folder list and takes the item's kind: rename or remove the folder and its rule switches
itself off. When several rules match, the folder that comes first in the folder list wins (the list is the
priority order). Everything the rules leave undecided goes to Claude. Rules run at label time from the
facts scan_photos.py saved in each inventory record, so they always follow the current folders.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Literal

Kind = Literal["photo", "video"]


@dataclass(frozen=True)
class Signals:
    """What Photos decided about one item, as far as the rules care."""
    kind: Kind
    selfie: bool = False
    screenshot: bool = False
    screen_recording: bool = False
    pets: tuple[str, ...] = ()
    document_types: tuple[str, ...] = ()
    id_document_types: tuple[str, ...] = ()
    holidays: tuple[str, ...] = ()
    events: tuple[str, ...] = ()
    activities: tuple[str, ...] = ()

    @classmethod
    def from_facts(cls, f) -> "Signals":
        return cls(f.kind, f.selfie, f.screenshot, f.screen_recording, f.pets, f.document_types, f.id_document_types,
                   f.holidays, f.events, f.activities)

    @classmethod
    def from_record(cls, rec: dict) -> "Signals":
        p = rec["photos"]
        return cls(rec["kind"], p.get("selfie", False), p.get("screenshot", False), p.get("screen_recording", False),
                   *(tuple(p.get(k, ())) for k in ("pets", "document_types", "id_document_types", "holidays", "events", "activities")))


def photos_view(category: dict) -> str | None:
    """The Photos view that already holds this category's items, or None if it needs an album."""
    return category.get("view")


def _has(values: tuple[str, ...], *words: str) -> bool:
    """Any value contains any of the words (case-insensitive)."""
    return any(w.lower() in v.lower() for v in values for w in words)


# Paper Photos files under Utilities. Drawings and handwriting alone may be kids' artwork, so Claude decides those.
ARTWORK_LIKE = ("illustration", "handwriting", "drawing")


def _document(s: Signals) -> bool:
    if s.id_document_types:
        return True
    return any(not _has((d,), *ARTWORK_LIKE) for d in s.document_types)


def _celebrating(s: Signals) -> bool:
    """A holiday date alone isn't enough: Photos must also see a celebration in the picture."""
    return _has(s.activities, "celebration", "holiday", "party")


def _holiday(*names: str) -> Callable[[Signals], bool]:
    return lambda s: _has(s.holidays, *names) and _celebrating(s)


@dataclass(frozen=True)
class Rule:
    name: str
    key: str            # category key in the folder list
    kind: Kind | Literal["any"]
    matches: Callable[[Signals], bool]


@dataclass(frozen=True)
class Decision:
    key: str
    rule: str


RULES: tuple[Rule, ...] = (
    Rule("screen_recording", "vscreen", "video", lambda s: s.screen_recording),
    Rule("document", "docs", "photo", _document),
    Rule("selfie", "selfies", "photo", lambda s: s.selfie),
    Rule("pet", "pets", "any", lambda s: bool(s.pets)),
    Rule("birthday", "birthdays", "any", lambda s: _has(s.activities, "birthday")),
    Rule("wedding", "weddings", "any", lambda s: _has(s.activities, "wedding")),
    Rule("anniversary", "anniversaries", "any", lambda s: _has(s.activities, "anniversary")),
    Rule("christmas", "christmas", "any", _holiday("christmas")),
    Rule("easter", "easter", "any", _holiday("easter")),
    Rule("halloween", "halloween", "any", _holiday("halloween")),
    Rule("thanksgiving", "thanksgiving", "any", _holiday("thanksgiving")),
    Rule("july4", "july4", "any", _holiday("independence day", "fourth of july")),
    Rule("newyear", "newyear", "any", _holiday("new year")),
    Rule("parents_day", "parents_day", "any", _holiday("mother's day", "father's day", "mother’s day", "father’s day")),
    Rule("cookout", "cookouts", "any", _holiday("memorial day", "labor day")),
    # Photos' events come from known public events at the place and time: games and shows you went to
    Rule("baseball_game", "baseball_games", "any", lambda s: _has(s.events, "baseball")),
    Rule("football_game", "football_games", "any", lambda s: _has(s.events, "american football", "football")),
    Rule("show", "shows", "any", lambda s: _has(s.events, "concert", "theater", "musical", "music")),
    Rule("museum", "museums", "any", lambda s: _has(s.events, "museum", "science events", "history events")),
)


def active_rules(categories: list[dict]) -> tuple[Rule, ...]:
    """The rules whose folder exists and takes their kind, in folder-list (priority) order.
    A rule for "any" kind aimed at a photo-only folder only sorts photos, and so on."""
    rank = {c["key"]: n for n, c in enumerate(categories)}
    kinds = {c["key"]: c["kind"] for c in categories}
    ok = []
    for r in RULES:
        cat = kinds.get(r.key)
        if cat is None:
            continue
        kind = r.kind if cat == "any" else cat if r.kind in ("any", cat) else None
        if kind:
            ok.append(Rule(r.name, r.key, kind, r.matches))
    return tuple(sorted(ok, key=lambda r: rank[r.key]))


def decide(s: Signals, rules: tuple[Rule, ...]) -> Decision | None:
    """The first matching rule in priority order, for this item's kind."""
    for r in rules:
        if r.kind in (s.kind, "any") and r.matches(s):
            return Decision(r.key, r.name)
    return None


def rule_labels(recs: list[dict], categories: list[dict]) -> dict[str, str]:
    """{id: key} for every Photos-mode record a rule decides. Folder-mode records have no "photos" facts."""
    rules = active_rules(categories)
    out = {}
    for r in recs:
        if "photos" in r:
            d = decide(Signals.from_record(r), rules)
            if d:
                out[str(r["id"])] = d.key
    return out


def hints(f, max_labels: int = 6) -> str:
    """One short line of what Photos knows about an item (PhotoFacts), shown to Claude next to its sheet.
    People are counted, never named."""
    parts = []
    if f.caption:
        parts.append(f'caption "{f.caption}"')
    if f.labels:
        parts.append("labels: " + ", ".join(f.labels[:max_labels]))
    if f.screenshot:
        parts.append("screenshot")
    if f.selfie:
        parts.append("selfie")
    if f.persons:
        parts.append(f"{len(f.persons)} known person(s)")
    if f.pets:
        parts.append("a known pet")
    if f.trip:
        parts.append("on a trip")
    for name, values in (("holiday", f.holidays), ("event", f.events), ("activity", f.activities)):
        if values:
            parts.append(f"{name}: " + ", ".join(values[:3]))
    if f.moment:
        place = f.moment.split("|")[0].strip()
        if place:
            parts.append(f"place: {place}")
    return "; ".join(parts)
