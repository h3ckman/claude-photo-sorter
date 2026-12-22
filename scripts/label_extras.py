"""Find extra albums (hobbies, video games...) for every item, on top of the main album it already has.

  python scripts/label_extras.py --calibrate              # about 300 items at three settings; prints cost and agreement
  python scripts/label_extras.py --size small --sheets 5  # the whole library at the setting you picked (resumes)
  python scripts/label_extras.py --restart ...            # throw away earlier answers and start over
  python scripts/label_extras.py ... --no-titles          # skip the second look at game titles

Main albums (work/labels/) are never touched, so no item moves to another main album. Claude sees
contact sheets and answers only for tiles that fit an extra; for a game it also reads the title.
Answers go to work/extras/answers/call_NNNN.json as {id: {"extras": [key, ...], "game": title or null}},
which apply_albums.py turns into albums. The extras are listed in categories-photos.json ("extras").
Small tiles find hobbies well but misread game titles, so every item marked as a game then gets a
second look with large tiles, for its title only: work/extras/titles/call_NNNN.json, {id: title or null},
which wins over the first answer. Changes nothing in Photos.
"""
from __future__ import annotations

import argparse, glob, json, os, random, re, shutil, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(__file__))
import contact_sheets
from common import DATA, LABELS, ROOT, WORK, categories_doc, claude_effort, claude_env, load, record_usage, save, setting

OUT = os.path.join(WORK, "extras")
ANSWERS = os.path.join(OUT, "answers")
TITLES = os.path.join(OUT, "titles")
TITLE_SIZE, TITLE_SHEETS = "large", 3  # big enough to read a game's title off the screen
SETTINGS = os.path.join(OUT, "settings.json")
WORKERS = int(os.environ.get("CLAUDE_WORKERS", 4))
CALIBRATE_ITEMS = 300
CALIBRATE_SETTINGS = [("small", 5), ("medium", 4), ("large", 3)]  # (tile size, sheets per call); the last is the reference
UNKNOWN_TITLE = "?"


def prompt(paths: list[str], extras: list[dict]) -> str:
    return (
        "You add extra albums to items in one person's photo library. Every item already has its main album; you only "
        "decide extras. Look at these contact sheets with the Read tool (each tile has a yellow number; V means a video):\n"
        + "\n".join(paths) + "\n\nExtra albums, as key: what goes in it\n"
        + "\n".join(f"- {e['key']}: {e['rule']}" for e in extras) + "\n\n"
        "Most tiles fit none. A tile can fit several: 3D-printed armor being painted fits printing_3d and making. "
        "For a video game write \"games:\" and the game's title as exactly as you can read it, or \"games:?\" when you "
        "can't tell which game.\n"
        "Reply with only JSON, no other text, listing only tiles that fit at least one extra: "
        '{"_count": how many tiles you looked at, "12": ["cosplay", "making"], "40": ["games:Halo Infinite"]}'
    )


def parse(text: str, ids: list[str], keys: set[str]) -> dict[str, dict] | None:
    """{id: {"extras": [...], "game": title or None}} for every id in the call, or None when the answer
    isn't usable (not JSON, or Claude didn't look at every tile)."""
    m = re.search(r"\{.*\}", text, re.S)
    try:
        got = json.loads(m.group(0)) if m else None
    except ValueError:
        return None
    if not isinstance(got, dict) or got.get("_count") != len(ids):
        return None
    out = {i: {"extras": [], "game": None} for i in ids}
    for tile, values in got.items():
        if tile == "_count" or not str(tile).isdigit() or not 1 <= int(tile) <= len(ids) or not isinstance(values, list):
            continue
        item = out[ids[int(tile) - 1]]
        for v in values:
            key, _, title = str(v).partition(":")
            key = key.strip()
            if key not in keys or key in item["extras"]:
                continue
            item["extras"].append(key)
            title = " ".join(title.split())
            if key == "games" and title and title != UNKNOWN_TITLE:
                item["game"] = title
    return out


def title_prompt(paths: list[str]) -> str:
    return (
        "Each tile on these contact sheets (read them with the Read tool; each tile has a yellow number, V means a video) "
        "shows a video game: a screenshot, a photo of a screen, or the game itself. For every tile, give the game's "
        "title as exactly as you can read or recognize it, or \"?\" when you can't tell which game.\n"
        + "\n".join(paths) + "\n\nReply with only JSON, no other text: "
        '{"_count": how many tiles you looked at, "1": "Animal Crossing: New Horizons", "2": "?"}'
    )


def parse_titles(text: str, ids: list[str]) -> dict[str, str | None] | None:
    """{id: title or None} for every id, or None when the answer isn't usable."""
    m = re.search(r"\{.*\}", text, re.S)
    try:
        got = json.loads(m.group(0)) if m else None
    except ValueError:
        return None
    if not isinstance(got, dict) or got.get("_count") != len(ids):
        return None
    out = {i: None for i in ids}
    for tile, title in got.items():
        if str(tile).isdigit() and 1 <= int(tile) <= len(ids) and isinstance(title, str):
            title = " ".join(title.split())
            out[ids[int(tile) - 1]] = title if title and title != UNKNOWN_TITLE else None
    return out


def ask_claude(text: str) -> tuple[str, float, int]:
    """Claude's answer, its cost and the tokens it used (one headless `claude -p` call)."""
    claude = shutil.which("claude")
    if not claude:
        sys.exit("The `claude` command was not found.")
    r = subprocess.run([claude, "-p", text, "--model", setting("CLAUDE_MODEL", "sonnet"), "--effort", claude_effort(),
                        "--tools", "Read", "--allowedTools", "Read", "--disable-slash-commands", "--strict-mcp-config",
                        "--setting-sources", "project", "--no-session-persistence", "--output-format", "json"],
                       cwd=WORK, capture_output=True, text=True, timeout=1800, env=claude_env())
    try:
        res = json.loads(r.stdout)
    except ValueError:
        return (r.stdout or r.stderr or ""), 0.0, 0
    u = res.get("usage") or {}
    used = sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"))
    return str(res.get("result", "")), res.get("total_cost_usd", 0) or 0, used


def make_calls(items: list[dict], size: str, sheets_per_call: int, sheet_dir: str) -> list[tuple[list[str], list[dict]]]:
    """Draws the sheets; returns one (sheet paths, items) per Claude call. Tiles are numbered 1..n within a call."""
    os.makedirs(sheet_dir, exist_ok=True)
    per, calls = contact_sheets.per_sheet(size), []
    step = per * sheets_per_call
    for c0 in range(0, len(items), step):
        chunk, paths = items[c0:c0 + step], []
        for s0 in range(0, len(chunk), per):
            path = os.path.join(sheet_dir, f"sheet_{(c0 + s0) // per:05d}.jpg")
            if not os.path.exists(path):
                contact_sheets.draw(chunk[s0:s0 + per], path, size, first=s0 + 1)
            paths.append(path)
        calls.append((paths, chunk))
    return calls


def run_call(paths, chunk, extras, ask=ask_claude, tries=3):
    """One call of the extras pass, or of the title pass when extras is None."""
    ids = [str(r["id"]) for r in chunk]
    if extras is None:
        text_for, read = title_prompt(paths), lambda text: parse_titles(text, ids)
    else:
        keys = {e["key"] for e in extras}
        text_for, read = prompt(paths, extras), lambda text: parse(text, ids, keys)
    spent, used, why = 0.0, 0, ""
    for attempt in range(tries):
        if attempt:
            time.sleep(8 * attempt)
        text, cost, tokens = ask(text_for)
        spent, used = spent + cost, used + tokens
        got = read(text)
        if got is not None:
            return got, spent, used
        why = " ".join(text.split())[:160] or "empty answer"
    raise RuntimeError(f"no usable answer after {tries} tries: {why}")


def run_all(calls, extras, answer_path=None, ask=ask_claude, progress=print):
    """Runs every call (WORKERS at a time). Returns ({id: answer}, cost, tokens, calls made, failures, items asked about)."""
    found, cost, used, made, failed, asked_items = {}, 0.0, 0, 0, [], 0

    def one(n, paths, chunk):
        path = answer_path(n) if answer_path else None
        if path and os.path.exists(path):
            return load(path), 0.0, 0, False
        got, c, t = run_call(paths, chunk, extras, ask)
        if path:
            save(path, got)
        return got, c, t, True

    with ThreadPoolExecutor(WORKERS) as ex:
        futs = [ex.submit(one, n, p, c) for n, (p, c) in enumerate(calls)]
        for done, f in enumerate(as_completed(futs), 1):
            try:
                got, c, t, asked = f.result()
                found.update(got)
                cost, used, made = cost + c, used + t, made + asked
                asked_items += len(got) if asked else 0
            except Exception as e:
                failed.append(str(e))
                progress(f"  a call failed: {e}")
            progress(f"PROGRESS {done} {len(calls)}")
    return found, cost, used, made, failed, asked_items


def title_pass(items, found, ask=ask_claude, progress=print):
    """A second look, with large tiles, at every item the extras pass marked as a game and that has no title
    answer yet. Returns (calls made, cost, tokens, failures, items asked about)."""
    os.makedirs(TITLES, exist_ok=True)
    done = set()
    for f in glob.glob(os.path.join(TITLES, "call_*.json")):
        done |= set(load(f, {}))
    games = [r for r in items if "games" in (found.get(str(r["id"])) or {}).get("extras", []) and str(r["id"]) not in done]
    if not games:
        return 0, 0.0, 0, [], 0
    sheets = os.path.join(TITLES, "sheets")
    shutil.rmtree(sheets, ignore_errors=True)  # these sheets hold different items each run
    calls = make_calls(games, TITLE_SIZE, TITLE_SHEETS, sheets)
    first = len(glob.glob(os.path.join(TITLES, "call_*.json")))
    progress(f"Reading the titles of {len(games)} game items with large tiles: {len(calls)} calls...")
    _, cost, used, made, failed, asked = run_all(calls, None, lambda n: os.path.join(TITLES, f"call_{first + n:04d}.json"),
                                                 ask=ask, progress=progress)
    return made, cost, used, failed, asked


def titles_read() -> dict[str, str | None]:
    """{id: title or None} from the title pass, which wins over the extras pass's title."""
    out = {}
    for f in sorted(glob.glob(os.path.join(TITLES, "call_*.json"))):
        out.update(load(f, {}))
    return out


def sample(items, n, pool_keys, labels, seed=11):
    """n items, 80% from the albums where extras hide (discover-topics.json's hobbies 'from'), 20% from the rest."""
    rng = random.Random(seed)
    pool = [r for r in items if labels.get(str(r["id"])) in pool_keys]
    rest = [r for r in items if labels.get(str(r["id"])) not in pool_keys]
    k = min(len(pool), int(n * 0.8))
    picked = rng.sample(pool, k) + rng.sample(rest, min(len(rest), n - k))
    rng.shuffle(picked)
    return picked


def agreement(a: dict, ref: dict) -> tuple[float, int, int]:
    """(share of items with the same extras as the reference, extras the reference found that this missed,
    game titles that differ)."""
    same = sum(1 for i in ref if sorted(a.get(i, {}).get("extras", [])) == sorted(ref[i]["extras"]))
    missed = sum(len(set(ref[i]["extras"]) - set(a.get(i, {}).get("extras", []))) for i in ref)
    titles = sum(1 for i in ref if ref[i]["game"] and (a.get(i) or {}).get("game") != ref[i]["game"])
    return same / max(len(ref), 1), missed, titles


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--calibrate", action="store_true", help=f"try {len(CALIBRATE_SETTINGS)} settings on {CALIBRATE_ITEMS} items")
    ap.add_argument("--size", choices=sorted(contact_sheets.SIZES), default="small", help="tile size (default small: 64 a sheet)")
    ap.add_argument("--sheets", type=int, default=5, help="sheets per Claude call (default 5)")
    ap.add_argument("--restart", action="store_true", help="throw away earlier answers")
    ap.add_argument("--no-titles", action="store_true", help="skip the second look at game titles (large tiles)")
    args = ap.parse_args()

    extras = categories_doc("photos").get("extras", [])
    if not extras:
        sys.exit('categories-photos.json has no "extras" to look for.')
    inv = load(os.path.join(DATA, "inventory.json"), [])
    items = [r for r in inv if contact_sheets.has_preview(r)]
    if not items:
        sys.exit("Scan the library first: python scripts/scan_photos.py")

    if args.calibrate:
        labels = {}
        for f in glob.glob(os.path.join(LABELS, "*.json")):
            labels.update(load(f, {}))
        topic = ((load(os.path.join(ROOT, "discover-topics.json"), {}) or {}).get("topics") or {}).get("hobbies") or {}
        picked = sample(items, CALIBRATE_ITEMS, set(topic.get("from") or []), labels)
        base = os.path.join(OUT, "calibrate")
        shutil.rmtree(base, ignore_errors=True)
        results = {}
        for size, spc in CALIBRATE_SETTINGS:
            name = f"{size} x {spc}"
            print(f"Trying {contact_sheets.per_sheet(size)} tiles a sheet, {spc} sheets a call ({name})...", flush=True)
            calls = make_calls(picked, size, spc, os.path.join(base, f"{size}-{spc}"))
            t0 = time.time()
            found, cost, used, made, failed, _ = run_all(calls, extras, progress=lambda line: None)
            record_usage("label_extras_calibrate", setting("CLAUDE_MODEL", "sonnet"), claude_effort(), made, len(picked), used, cost, time.time() - t0)
            results[name] = (found, cost, used, made, failed)
        ref_name = f"{CALIBRATE_SETTINGS[-1][0]} x {CALIBRATE_SETTINGS[-1][1]}"
        ref = results[ref_name][0]
        save(os.path.join(base, "results.json"), {"version": 1, "items": len(picked), "library_items": len(items),
                                                  "settings": {k: {"cost_usd": v[1], "tokens": v[2], "calls": v[3], "failed": len(v[4]),
                                                                   "answers": v[0]} for k, v in results.items()}})
        print(f"\n{len(picked)} items, the same for every setting. Agreement is with {ref_name} (the largest tiles).")
        print(f"{'setting':14} {'calls':>5} {'tokens':>9} {'cost':>7} {'whole library':>14} {'agree':>6} {'missed':>7} {'titles off':>10}")
        for name, (found, cost, used, made, failed) in results.items():
            same, missed, titles = agreement(found, ref)
            whole = cost / len(picked) * len(items)
            print(f"{name:14} {made:>5} {used:>9,} {'$%.2f' % cost:>7} {'~$%.0f' % whole:>14} {same:>6.0%} {missed:>7} {titles:>10}"
                  + (f"  ({len(failed)} failed)" if failed else ""))
        hits = sum(1 for v in ref.values() if v["extras"])
        print(f"\nThe reference found extras for {hits} of {len(picked)} items. Pick a setting, then run for example:\n"
              f"  python scripts/label_extras.py --size small --sheets 5")
        return

    want = {"version": 1, "size": args.size, "sheets": args.sheets, "extras": sorted(e["key"] for e in extras)}
    have = load(SETTINGS)
    if args.restart or (have and have != want):
        if have and have != want and not args.restart:
            sys.exit(f"Earlier answers were made with other settings ({have['size']} x {have['sheets']}, or other extras). "
                     "Run again with the same settings, or add --restart to start over.")
        for d in (ANSWERS, TITLES, os.path.join(OUT, "sheets")):
            shutil.rmtree(d, ignore_errors=True)
    os.makedirs(ANSWERS, exist_ok=True)
    save(SETTINGS, want)
    items.sort(key=lambda r: r["id"])
    calls = make_calls(items, args.size, args.sheets, os.path.join(OUT, "sheets"))
    print(f"Claude looks for {len(extras)} extra albums in {len(items)} items: {len(calls)} calls, "
          f"{contact_sheets.per_sheet(args.size)} tiles a sheet, {args.sheets} sheets a call ({WORKERS} at a time)...", flush=True)
    t0 = time.time()
    found, cost, used, made, failed, asked_items = run_all(calls, extras, lambda n: os.path.join(ANSWERS, f"call_{n:04d}.json"),
                                                           progress=lambda line: print(line, flush=True))
    if made:
        record_usage("label_extras", setting("CLAUDE_MODEL", "sonnet"), claude_effort(), made, asked_items, used, cost, time.time() - t0)
    with_extras = sum(1 for v in found.values() if v["extras"])
    print(f"Done in {time.time() - t0:.0f}s: {len(found)} items looked at, {with_extras} with extras"
          + (f", {len(failed)} calls failed (run again to retry them)" if failed else ""), flush=True)
    if used:
        print(f"Claude usage: {used:,} tokens in {made} calls (Claude Code's own estimate: ${cost:.2f})", flush=True)
    if failed or args.no_titles:
        sys.exit(1 if failed else 0)
    t1 = time.time()
    t_made, t_cost, t_used, t_failed, t_items = title_pass(items, found, progress=lambda line: print(line, flush=True))
    if t_made:
        record_usage("label_extras_titles", setting("CLAUDE_MODEL", "sonnet"), claude_effort(), t_made, t_items, t_used, t_cost, time.time() - t1)
        named = sum(1 for v in titles_read().values() if v)
        print(f"Titles: {named} of {len(titles_read())} game items named"
              + (f", {len(t_failed)} calls failed (run again to retry them)" if t_failed else "")
              + f". Claude usage: {t_used:,} tokens in {t_made} calls (Claude Code's own estimate: ${t_cost:.2f})")
    sys.exit(1 if t_failed else 0)


if __name__ == "__main__":
    main()
