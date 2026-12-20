"""Step 1 of labelling in Photos mode: let Photos' own analysis decide what it already knows, for free.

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
    """One short line of what Photos knows about an item (PhotoFacts), shown to Claude next to its sheet."""
    parts = []
    if f.caption:
        parts.append(f'caption "{f.caption}"')
    if f.labels:
        parts.append("labels: " + ", ".join(f.labels[:max_labels]))
    if f.screenshot:
        parts.append("screenshot")
    if f.persons:
        parts.append(f"{len(f.persons)} known person(s)")
    return "; ".join(parts)
