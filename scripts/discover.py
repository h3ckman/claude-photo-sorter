"""Ask Claude what kinds of things show up in a sample of the library, cheaply, before deciding albums.

  python scripts/discover.py hobbies                        # a topic saved in discover-topics.json
  python scripts/discover.py --ask "places we eat out"      # anything else, once
  python scripts/discover.py --ask "..." --from everyday,ideas --sample 500 --name eating-out
  python scripts/discover.py hobbies --sample 3000 --skip-seen --name hobbies-2   # a bigger pass on fresh items
  add --dry-run to make the sheets and show the prompt without calling Claude

A topic has "ask" (what to look for), optional "skip" (groups turned down), optional "known" ({album: what goes in it}: Claude counts the
tiles that fit each and looks for what they miss) and optional "from" (album keys the sample leans on;
80% of it comes from those, 20% from everything else). Command-line flags override the topic.

Changes nothing in Photos and no labels. Built to use as few tokens as possible: one Claude call,
64 small tiles to a sheet, no Photos hints. Writes work/discovery/<name>/sheet_NN.jpg, sample.json
(tile number -> item) and work/discovery/<name>.json (what Claude found).
"""
import argparse, glob, json, os, random, re, shutil, subprocess, sys, time

sys.path.insert(0, os.path.dirname(__file__))
import contact_sheets
from common import DATA, LABELS, ROOT, WORK, categories, claude_effort, claude_env, load, record_usage, save, setting

TOPICS = os.path.join(ROOT, "discover-topics.json")
SIZE = "small"  # 8 x 8 tiles of 150 px: a 1200 px sheet, about 2,000 tokens
LEANING = 0.8

ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
ap.add_argument("topic", nargs="?", help="a topic name from discover-topics.json")
ap.add_argument("--ask", help="what to look for, in plain words")
ap.add_argument("--from", dest="pool", help="comma-separated album keys the sample leans on")
ap.add_argument("--sample", type=int, default=1000, help="how many items Claude sees (default 1000)")
ap.add_argument("--name", help="name for the output files (default: the topic, or 'adhoc')")
ap.add_argument("--skip-seen", action="store_true", help="leave out items earlier passes (any work/discovery/*/sample.json) showed")
ap.add_argument("--dry-run", action="store_true", help="make the sheets and print the prompt; no Claude call")
args = ap.parse_args()

topic = {}
if args.topic:
    topics = (load(TOPICS, {}) or {}).get("topics", {})
    if args.topic not in topics:
        sys.exit(f'No topic "{args.topic}" in discover-topics.json. Saved topics: {", ".join(topics) or "none"}.')
    topic = topics[args.topic]
ask = args.ask or topic.get("ask")
if not ask:
    sys.exit('Say what to look for: a saved topic (discover.py hobbies) or --ask "...".')
known = topic.get("known") or {}
skip = topic.get("skip") or []  # groups already looked at and turned down
pool_keys = set(args.pool.split(",")) if args.pool else set(topic.get("from") or [])
name = re.sub(r"[^a-z0-9-]+", "-", (args.name or args.topic or "adhoc").lower()).strip("-")
out = os.path.join(WORK, "discovery", name)

inv = load(os.path.join(DATA, "inventory.json"))
labels = {}
for f in glob.glob(os.path.join(LABELS, "*.json")):
    labels.update(load(f, {}))
if not inv:
    sys.exit("Scan the library first.")
if pool_keys and not labels:
    sys.exit("--from needs labels; label the library first, or leave --from out.")
seen = set()
if args.skip_seen:
    for f in glob.glob(os.path.join(WORK, "discovery", "*", "sample.json")):
        seen |= {v["uuid"] for v in load(f, {}).values()}
have = [r for r in inv if contact_sheets.has_preview(r) and r.get("uuid") not in seen]
rng = random.Random(7)
pool = [r for r in have if labels.get(str(r["id"])) in pool_keys]
rest = [r for r in have if labels.get(str(r["id"])) not in pool_keys]
n_pool = min(len(pool), int(args.sample * LEANING)) if pool_keys else 0
sample = rng.sample(pool, n_pool) + rng.sample(rest, min(len(rest), args.sample - n_pool))
rng.shuffle(sample)

shutil.rmtree(out, ignore_errors=True)
os.makedirs(out)
per, sheets = contact_sheets.per_sheet(SIZE), []
for s0 in range(0, len(sample), per):
    sheets.append(os.path.join(out, f"sheet_{s0 // per:02d}.jpg"))
    contact_sheets.draw(sample[s0:s0 + per], sheets[-1], SIZE, first=s0 + 1)
save(os.path.join(out, "sample.json"), {str(i + 1): {"id": r["id"], "uuid": r.get("uuid"), "album_key": labels.get(str(r["id"]))}
                                        for i, r in enumerate(sample)})

prompt = (
    "You help sort one person's photo library. Look at these contact sheets with the Read tool "
    "(each tile has a yellow number; V means a video):\n" + "\n".join(sheets) + "\n\n"
    f"Look for: {ask}.\n\n"
    + (("Albums planned for this so far:\n" + "\n".join(f"- {k}: {v}" for k, v in known.items()) + "\n\n") if known else "")
    + (("Already looked at and turned down, so leave these out: " + "; ".join(skip) + ".\n\n") if skip else "")
    + f"Albums that already exist for other things: {'; '.join(c['label'] for c in categories())}.\n\n"
    + ("Find groups the planned albums do not cover" if known else "Find the distinct groups") +
    " that show up in at least 3 tiles" + (", and count the tiles that fit each planned album" if known else "") +
    ". Reply with only JSON, no other text:\n"
    '{"new": [{"name": "short album name", "what": "one line on what goes in it", "count": N, "examples": [up to 5 tile numbers]}]'
    + (', "planned": {"album name": N}}' if known else "}")
)
print(f"Sample: {len(sample)} items on {len(sheets)} sheets in {out}")
if args.dry_run:
    print(prompt)
    sys.exit(0)

claude = shutil.which("claude")
if not claude:
    sys.exit("The `claude` command was not found.")
model, effort, t0 = setting("CLAUDE_MODEL", "sonnet"), claude_effort(), time.time()
r = subprocess.run([claude, "-p", prompt, "--model", model, "--effort", effort, "--tools", "Read", "--allowedTools", "Read",
                    "--disable-slash-commands", "--strict-mcp-config", "--setting-sources", "project",
                    "--no-session-persistence", "--output-format", "json"],
                   cwd=WORK, capture_output=True, text=True, timeout=1800, env=claude_env())
try:
    res = json.loads(r.stdout)
except ValueError:
    sys.exit(f"Claude gave no usable answer: {(r.stdout or r.stderr)[:300]}")
u = res.get("usage") or {}
used = sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"))
cost = res.get("total_cost_usd", 0) or 0
record_usage("discover", model, effort, 1, len(sample), used, cost, time.time() - t0)
text = str(res.get("result", ""))
m = re.search(r"\{.*\}", text, re.S)
try:
    found = json.loads(m.group(0)) if m else None
except ValueError:
    found = None
if not isinstance(found, dict):
    sys.exit(f"Claude's answer wasn't the JSON asked for: {text[:300]}")
save(os.path.join(WORK, "discovery", f"{name}.json"), {"version": 1, "ask": ask, "sample": len(sample), **found})
print(f"Claude usage: {used:,} tokens (Claude Code's own estimate: ${cost:.2f}), model {model}, effort {effort}")
if found.get("planned"):
    print("Planned albums, tiles that fit:")
    for k, v in found["planned"].items():
        print(f"  {k}: {v}")
print("Found:" if not known else "Not covered yet:")
for h in found.get("new") or []:
    print(f"  {h.get('name')} ({h.get('count')}): {h.get('what')}  e.g. tiles {h.get('examples')}")
