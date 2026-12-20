"""Photos mode: what Photos already knows, used as input to our categories, never copied as albums.

Photos has its own views that fill themselves: People & Pets, Selfies, Screenshots, Screen Recordings,
Trips, Memories and more. We don't rebuild any of them as albums. Photos' data is used only to decide
our categories: it sorts the obvious items for free (step 1, the rules below) and gives Claude hints
(caption, labels, trip, holidays, events, place) for the rest. Items whose category is one of Photos'
own views get no album: PHOTOS_VIEWS says which.

Pure functions, easy to test. Each rule targets one category key and is used only when that folder
exists in categories.json with the right kind: rename or remove the folder and its rule switches
itself off. Everything the rules leave undecided goes to Claude. Rules run at label time from the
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

    @classmethod
    def from_facts(cls, f) -> "Signals":
        return cls(f.kind, f.selfie, f.screenshot, f.screen_recording, f.pets, f.document_types, f.id_document_types)

    @classmethod
    def from_record(cls, rec: dict) -> "Signals":
        p = rec["photos"]
        return cls(rec["kind"], p.get("selfie", False), p.get("screenshot", False), p.get("screen_recording", False),
                   tuple(p.get("pets", ())), tuple(p.get("document_types", ())), tuple(p.get("id_document_types", ())))


# Standard categories that Photos already shows in a view of its own: category key -> (kind, Photos' view).
# Items labelled with these get no album. A category you add yourself is always an album.
PHOTOS_VIEWS: dict[str, tuple[Kind, str]] = {
    "selfies": ("photo", "Selfies"),
    "people": ("photo", "People"),
    "pets": ("photo", "People & Pets"),
    "screenshots": ("photo", "Screenshots"),
    "vscreen": ("video", "Screen Recordings"),
}


def photos_view(category: dict) -> str | None:
    """The Photos view that already holds this category's items, or None if it needs an album."""
    kind, view = PHOTOS_VIEWS.get(category["key"], (None, None))
    return view if kind == category["kind"] else None


@dataclass(frozen=True)
class Rule:
    name: str
    key: str            # category key in categories.json
    kind: Kind
    matches: Callable[[Signals], bool]


@dataclass(frozen=True)
class Decision:
    key: str
    rule: str


# Checked in this order; the first match wins.
RULES: tuple[Rule, ...] = (
    Rule("screen_recording", "vscreen", "video", lambda s: s.screen_recording),
    Rule("document", "docs", "photo", lambda s: bool(s.document_types or s.id_document_types)),
    Rule("selfie", "selfies", "photo", lambda s: s.selfie),
    Rule("pet", "pets", "photo", lambda s: bool(s.pets)),
)


def active_rules(categories: list[dict]) -> tuple[Rule, ...]:
    kinds = {c["key"]: c["kind"] for c in categories}
    return tuple(r for r in RULES if kinds.get(r.key) == r.kind)


def decide(s: Signals, rules: tuple[Rule, ...]) -> Decision | None:
    for r in rules:
        if r.kind == s.kind and r.matches(s):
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
