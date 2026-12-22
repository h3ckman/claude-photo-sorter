"""Label every file with Claude Code running headless in the background.

  python scripts/label_claude.py            # all batches (resumes where it stopped)
  python scripts/label_claude.py --only 1   # just the first batch, to test

Uses the `claude` command you already have (your Claude plan, no API key).
Contact sheets of 30 previews are grouped 3 per batch (about 90 files) and up to 4
batches run at once. Each batch's answer is saved to work/labels/claude_NN.json,
so the dashboard can show progress and fly those photos into their folders.
"""
import glob, json, os, re, shutil, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(__file__))
from common import DATA, LABELS, WORK, categories, claude_effort, claude_env, load, record_usage, save, setting
from photos_rules import rule_labels

SHEETS_PER_BATCH = 3
WORKERS = int(os.environ.get("CLAUDE_WORKERS", 4))
MODEL = setting("CLAUDE_MODEL", "sonnet")  # e.g. CLAUDE_MODEL=claude-sonnet-5 in .env for a Foundry deployment
EFFORT = claude_effort()  # SORTER_EFFORT in .env, default low

claude = shutil.which("claude")
if not claude:
    sys.exit("The `claude` command was not found. Install Claude Code from claude.com/claude-code, "
             "or label with Jev under Advanced.")

sheet_dir = os.path.join(WORK, "sheets")
inv = load(os.path.join(DATA, "inventory.json"))
cats = categories()
os.makedirs(LABELS, exist_ok=True)
by_photos = rule_labels(inv, cats)  # Photos mode: what Photos' own analysis already sorted
if by_photos:
    save(os.path.join(LABELS, "photos_rules.json"), by_photos)
    print(f"Photos' own analysis sorted {len(by_photos)} items; Claude looks at the rest.", flush=True)
jpgs = glob.glob(os.path.join(sheet_dir, "sheet_*.jpg"))
on_sheets = {str(i) for j in jpgs if os.path.exists(j[:-4] + ".json") for i in load(j[:-4] + ".json")}
to_label = {str(r["id"]) for r in inv} - set(by_photos)
if not jpgs or any(not os.path.exists(j[:-4] + ".json") for j in jpgs) or on_sheets != to_label:  # none yet, older format, or for other items
    subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "sheets.py")], check=True)
sheets = sorted(glob.glob(os.path.join(sheet_dir, "sheet_*.jpg")))

TAKES = {"photo": "photos only", "video": "videos only", "any": "photos and videos"}
folders = "\n".join(f"- {c['key']} ({TAKES[c['kind']]}{', in ' + c['folder'] if c.get('folder') else ''}): {c['rule']}"
                    for c in cats if not c.get("from_photos"))  # trips come from Photos' own data
batches = [sheets[i:i + SHEETS_PER_BATCH] for i in range(0, len(sheets), SHEETS_PER_BATCH)]
if "--only" in sys.argv:
    batches = batches[:int(sys.argv[sys.argv.index("--only") + 1])]


def ids_in(batch):
    return [str(i) for sheet in batch for i in load(sheet[:-4] + ".json")]


def tokens(res):
    """Every token the call used, as Claude Code reports it (input, cache reads and writes, output)."""
    u = res.get("usage") or {}
    return sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"))


def run(n, batch):
    out = os.path.join(LABELS, f"claude_{n:02d}.json")
    want = ids_in(batch)
    if os.path.exists(out) and set(want) <= set(load(out, {})):
        return n, len(want), 0.0, 0, "cached"
    notes = [sheet[:-4] + ".txt" for sheet in batch if os.path.exists(sheet[:-4] + ".txt")]
    prompt = (
        "You sort a camera roll into folders. These are the folders, as key (what it takes): what goes in it\n"
        f"{folders}\n\n"
        "Use the Read tool to look at each of these contact sheet images:\n" + "\n".join(batch) + "\n\n"
        "Each sheet shows up to 30 square previews, each tagged in yellow with a number (its id). "
        "A tag with VIDEO is a video and must get a folder that takes videos. Every other tile is a photo and must get "
        "a folder that takes photos. PNG usually means a screenshot. Give every id you see exactly one folder key from "
        "the list. When more than one folder fits, pick the one listed first.\n\n"
        + (("Also read these notes from the Photos app about some of the ids (its own caption and labels). "
            "They are hints; trust what you see in the preview when they disagree:\n" + "\n".join(notes) + "\n\n")
           if notes else "")
        + "Reply with only a JSON object mapping id to folder key, like {\"12\": \"food\", \"13\": \"selfies\"}. No other text.")
    t0, why = time.time(), ""
    for attempt in range(4):  # Claude sometimes answers early (busy, rate limit): wait and ask again
        if attempt:
            time.sleep(8 * attempt)
        try:
            r = subprocess.run([claude, "-p", prompt, "--model", MODEL, "--effort", EFFORT, "--tools", "Read", "--allowedTools", "Read", "--disable-slash-commands", "--strict-mcp-config",
                                "--setting-sources", "project", "--no-session-persistence", "--output-format", "json"],
                               cwd=WORK, capture_output=True, text=True, timeout=900, env=claude_env())
        except subprocess.TimeoutExpired:
            why = "took longer than 15 minutes"
            continue
        try:
            res = json.loads(r.stdout)
        except ValueError:
            res = {"result": r.stdout or r.stderr}
        text = str(res.get("result", ""))
        m = re.search(r"\{[^{}]*\}", text, re.S)
        try:
            labels = {str(k): v for k, v in json.loads(m.group(0)).items() if str(k) in want} if m else {}
        except ValueError:
            labels = {}
        if len(labels) >= 0.9 * len(want):
            save(out, labels)
            return n, len(labels), res.get("total_cost_usd", 0) or 0, tokens(res), f"{time.time() - t0:.0f}s" + (f", try {attempt + 1}" if attempt else "")
        why = " ".join(text.split())[:160] or (r.stderr or "").strip()[:160] or "empty answer"
        with open(os.path.join(WORK, f"claude_failed_{n:02d}.txt"), "w") as f:  # keep the raw answer for debugging
            f.write(r.stdout or r.stderr or "")
        print(f"  batch {n + 1}: try {attempt + 1} gave no usable labels ({why}), retrying", flush=True)
    raise RuntimeError(f"batch {n + 1} failed after 4 tries: {why}")


print(f"Claude is labelling {len(inv)} files in {len(batches)} batches ({WORKERS} at a time, model {MODEL}, effort {EFFORT})...", flush=True)
t0, done, cost, used, failed = time.time(), 0, 0.0, 0, []
calls, called_files = 0, 0  # batches that really asked Claude (not already labelled)
with ThreadPoolExecutor(WORKERS) as ex:
    futs = [ex.submit(run, n, b) for n, b in enumerate(batches)]
    for f in as_completed(futs):
        try:
            n, k, c, t, how = f.result()
            done += 1
            cost += c
            used += t
            if how != "cached":
                calls, called_files = calls + 1, called_files + k
            print(f"PROGRESS {done} {len(batches)}", flush=True)
            print(f"  batch {done}/{len(batches)} done: {k} files ({how})", flush=True)
        except Exception as e:
            failed.append(str(e))
            print(f"  {e}", flush=True)

labelled = set()
for f in glob.glob(os.path.join(LABELS, "*.json")):
    labelled |= set(load(f, {}))
missing = len(inv) - len(labelled & {str(r["id"]) for r in inv})
print(f"Done in {time.time() - t0:.0f}s: {len(inv) - missing} labelled, {missing} missing"
      + (f", {len(failed)} batches failed (run again to retry)" if failed else ""), flush=True)
if used:  # so a sample run can tell what the whole library would use
    record_usage("label_claude", MODEL, EFFORT, calls, called_files, used, cost, time.time() - t0)
    print(f"Claude usage: {used:,} tokens in {calls} batches, {called_files} files (Claude Code's own estimate: ${cost:.2f}), model {MODEL}, effort {EFFORT}", flush=True)
sys.exit(1 if failed else 0)
