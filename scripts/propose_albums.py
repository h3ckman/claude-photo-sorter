"""Photos mode: which of your own albums fit the layout, and what they'd be renamed to. Changes nothing.

  python scripts/propose_albums.py           # asks Claude once; keeps earlier answers for albums it already saw
  python scripts/propose_albums.py --fresh   # asks again about every album

Reads work/existing-albums.json (written by scan_photos.py) and writes work/album-renames.json
(schemas/album-renames.v1.schema.json), which you can edit by hand. Nothing is renamed here: the plan
lists the renames, and apply_albums.py --apply makes them after you've reviewed it.
  adopt: the album joins the layout under a new name; new items for that album go into it
  keep:  the album is left exactly as it is
Albums this tool created are never proposed.
"""
import argparse, datetime, json, os, re, shutil, subprocess, sys, time

sys.path.insert(0, os.path.dirname(__file__))
from album_layout import MAX_LEN
from apply_albums import EXISTING, JOURNAL, RENAMES, now, ours, read_journal
from common import DATA, WORK, categories_doc, claude_effort, claude_env, load, record_usage, save, setting
from photos_library import same_library

MODEL = setting("CLAUDE_MODEL", "sonnet")  # e.g. CLAUDE_MODEL=claude-sonnet-5 in .env for a Foundry deployment
EFFORT = claude_effort()  # SORTER_EFFORT in .env, default low
TRIP_NAME = re.compile(r"^\d{4}-\d{2} \S")


def day(t):
    return datetime.datetime.fromtimestamp(t).strftime("%Y-%m-%d") if t is not None else "?"


def adoptable(cats):
    """Layout albums one of yours can become: not one of Photos' own views, not the yearly Everyday."""
    return {c["key"]: c for c in cats if not c.get("view") and c.get("dated") != "year"}


def why_not(a: dict, c: dict | None, name: str, taken: set, trip_ids: set, trips_taken: set) -> str | None:
    """Why an "adopt" answer breaks the naming rules, or None when it's fine."""
    if c is None:
        return f"no layout album {a.get('key')!r}"
    if not name or len(name) > MAX_LEN:
        return f"name must be 1 to {MAX_LEN} characters ({len(name)})"
    if "/" in name:
        return "name has a /"
    if name in taken:
        return "another of your albums already took that name"
    if c.get("dated") == "trip":
        if not TRIP_NAME.match(name):
            return 'trip names start "YYYY-MM "'
        trip = a.get("trip")
        if trip is not None and trip not in trip_ids:
            return f"no trip {trip!r}"
        if trip is not None and trip in trips_taken:
            return f"trip {trip} already went to another of your albums"
    elif name != c["label"]:
        return f"must be named {c['label']!r}"
    return None


def validate(raw: list[dict], albums: list[dict], cats: dict[str, dict], trip_ids: set[str] = frozenset()) -> tuple[list[dict], list[str]]:
    """Claude's answers as proposals. An answer that breaks a rule becomes "keep", and why is returned.
    A trip answer may name the Photos trip it is (`trip`); each trip goes to at most one of your albums."""
    out, bad, taken, trips_taken = [], [], set(), set()
    answers = {a.get("i"): a for a in raw if isinstance(a, dict)}
    for i, album in enumerate(albums):
        a = answers.get(i, {})
        p = {"album_uuid": album["uuid"], "old_name": album["title"], "action": "keep"}
        key, name = a.get("key"), " ".join(str(a.get("new_name") or "").split())
        c = cats.get(key)
        trip = a.get("trip") if c is not None and c.get("dated") == "trip" else None
        why = why_not(a, c, name, taken, trip_ids, trips_taken) if a.get("action") == "adopt" else "keep"
        if why is None:
            p.update(action="adopt", key=key, new_name=name)
            taken.add(name)
            if trip is not None:
                p["trip"] = trip
                trips_taken.add(trip)
        elif why != "keep":
            bad.append(f'"{album["title"]}" as "{name}": {why}')
        if a.get("reason"):
            p["reason"] = str(a["reason"])[:200]
        out.append(p)
    return out, bad


def prompt(albums, cats, trips):
    layout = "\n".join(f"- {k}: " + (f'one album per trip, named "YYYY-MM Place", in folder {c["folder"]}' if c.get("dated") == "trip"
                                    else f'album "{c["label"]}"' + (f' in folder {c["folder"]}' if c.get("folder") else " at the top level"))
                       + f" ({c['rule']})" for k, c in cats.items())
    trip_list = "\n".join(f'- {t["id"]}: {day(t["start"])} to {day(t["end"])}, Photos calls the place "{t["place"] or "?"}"'
                          for t in trips) or "(none)"
    mine = "\n".join(f'{i}: "{a["title"]}" in {"/".join(a["folder"]) or "the top level"}, {a["count"]} items, '
                     f'{day(a["start"])} to {day(a["end"])}' for i, a in enumerate(albums))
    return (
        "You help organize a Photos library. It has a standard layout of albums, and the person's own albums.\n"
        "Layout albums, as key: where it lives (what goes in it):\n" + layout + "\n\n"
        "Trips Photos found, as id: dates, place:\n" + trip_list + "\n\n"
        "The person's own albums, as number: name, place, size, dates:\n" + mine + "\n\n"
        "For each of their albums decide:\n"
        '- "adopt": it is clearly the same thing as one layout album, so it should become that album. For a trip, '
        'new_name, at most 31 characters, is "YYYY-MM " (the album\'s first month) followed by the person\'s own '
        "words for the trip, taken from their album name: keep their place or event words, drop the year (like '19 or "
        "2019) and part numbers (like pt.2), and when it is still over 31 characters, drop the least telling words "
        '(like Spring Break, a state or a country). For example "Cape Cod, Massachusetts '
        '\'19" becomes "2019-06 Cape Cod" and "Tenth Anniversary \'15 - Lake Tahoe" becomes '
        '"2015-05 Lake Tahoe". Never swap their words for Photos\' place name. When the album\'s dates overlap a '
        'trip in the list, also give that trip\'s id as "trip" (each trip at most once). For any other layout album, '
        "new_name must be exactly that album's name, and only for an album that collects that kind of thing across "
        'years (a "Christmas" album, not one party). At most one of their albums per layout album.\n'
        '- "keep": anything else, including single events, people, projects, favorites and anything unclear. '
        "When unsure, keep.\n\n"
        'Reply with only a JSON array, one object per album: {"i": number, "action": "adopt" or "keep", '
        '"key": layout key (adopt only), "new_name": name (adopt only), "trip": trip id (trip adopt with overlapping '
        'dates only), "reason": a few words}. No other text.')


def ask_claude(text: str) -> list[dict]:
    claude = shutil.which("claude")
    if not claude:
        raise RuntimeError("the `claude` command was not found")
    t0 = time.time()
    r = subprocess.run([claude, "-p", text, "--model", MODEL, "--effort", EFFORT, "--tools", "", "--disable-slash-commands", "--strict-mcp-config", "--setting-sources", "project",
                        "--no-session-persistence", "--output-format", "json"],
                       cwd=WORK, capture_output=True, text=True, timeout=900, env=claude_env())
    try:
        res = json.loads(r.stdout)
        result = str(res.get("result", ""))
    except ValueError:
        raise RuntimeError(" ".join((r.stdout or r.stderr).split())[:200] or "no answer")
    if res.get("is_error"):
        raise RuntimeError(" ".join(result.split())[:200])
    u = res.get("usage") or {}
    used = sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"))
    record_usage("propose_albums", MODEL, EFFORT, 1, 0, used, res.get("total_cost_usd") or 0, time.time() - t0)
    print(f"Claude usage: {used:,} tokens (Claude Code's own estimate: ${res.get('total_cost_usd') or 0:.2f}), model {MODEL}, effort {EFFORT}", flush=True)
    m = re.search(r"\[.*\]", result, re.S)
    if not m:
        raise RuntimeError("the answer had no list in it: " + " ".join(result.split())[:200])
    return json.loads(m.group(0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fresh", action="store_true", help="ask again about every album")
    args = ap.parse_args()
    existing = load(EXISTING)
    src = load(os.path.join(DATA, "photos-source.json"))
    if not existing or not src or not same_library(existing["library"], src["library"]):
        sys.exit("Scan a Photos library first: python scripts/scan_photos.py")
    library = src["library"]
    _, made = ours(read_journal(JOURNAL), library)
    albums = [a for a in existing["albums"] if a["uuid"] not in set(made.values()) and a["title"]]
    before = load(RENAMES, {})
    known = {} if args.fresh or not same_library(before.get("library"), library) else \
        {p["album_uuid"]: p for p in before.get("proposals", [])}
    ask = [a for a in albums if a["uuid"] not in known]
    cats = adoptable(categories_doc("photos")["categories"])
    fresh, bad = [], []
    if ask:
        print(f"Asking Claude about {len(ask)} of your albums ({len(albums) - len(ask)} answered before)...", flush=True)
        try:
            fresh, bad = validate(ask_claude(prompt(ask, cats, src.get("trips", []))), ask, cats,
                                  {t["id"] for t in src.get("trips", [])})
        except (RuntimeError, ValueError, subprocess.TimeoutExpired) as e:
            sys.exit(f"Could not ask Claude about your albums: {e}. Press Start sorting again to retry.")
    proposals = [known[a["uuid"]] for a in albums if a["uuid"] in known] + fresh
    save(RENAMES, {"version": 1, "created": now(), "library": library, "proposals": proposals})
    adopt = [p for p in proposals if p["action"] == "adopt"]
    print(f"Your albums: {len(albums)}. Proposed to join the layout: {len(adopt)}; the rest stay as they are."
          + (f" {len(bad)} answers broke the naming rules, so those albums stay as they are:" if bad else ""))
    for b in bad:
        print(f"  {b}")
    for p in adopt:
        print(f'  "{p["old_name"]}" -> "{p["new_name"]}"')


if __name__ == "__main__":
    main()
