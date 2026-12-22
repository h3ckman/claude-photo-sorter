"""The dashboard app.  python scripts/server.py   ->  http://127.0.0.1:8765

Serves dashboard/ plus a small local API so the page can do everything itself:
pick folders, peek at a folder, run the whole sort (scan, duplicates, Claude labels,
build folders) with live progress, edit folders, browse photos at full size, move a
photo to another folder, and open folders in Finder.
Listens on 127.0.0.1 only: nothing is reachable from other computers.
"""
import glob, hashlib, importlib.util, io, json, mimetypes, os, random, re, shutil, subprocess, sys, threading, time, urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(__file__))
from common import DATA, IMG, JEV_OUT, LABELS, ROOT, VID, WORK, categories, setting, categories_file, fits, library_mode, load, save, save_categories

PORT = int(os.environ.get("PORT", 8765))
DASH = os.path.join(ROOT, "dashboard")
PEEK = os.path.join(DASH, "peek")
OVERRIDES = os.path.join(WORK, "overrides.json")
SCRIPTS = os.path.join(ROOT, "scripts")
PLAN = os.path.join(WORK, "album-plan.json")  # Photos mode: what apply_albums.py will add
PY = sys.executable
job = {"step": None, "running": False, "log": [], "code": None, "phase": None, "phases": [], "done": 0, "total": 0,
       "started": None, "phase_started": None, "timings": {}, "mode": None}


def has_jev_key():
    return bool(setting("JEV_KEY") or setting("TYPESAFE_API_KEY"))


def photos_available():
    """Photos mode needs a Mac and osxphotos (./setup.sh --photos)."""
    return sys.platform == "darwin" and importlib.util.find_spec("osxphotos") is not None


def plan_summary():
    plan = load(PLAN)
    if not plan:
        return None
    if plan.get("version") == 1:  # every album in one folder, nothing renamed
        plan = dict(plan, folders=[{"name": plan["folder"], "status": "new"}], renames=[], drags=[], merged=[], trial=False,
                    albums=[dict(a, folder=plan["folder"], status="new") for a in plan["albums"]])
    return {"library": plan["library"], "skipped": plan["skipped"], "trial": plan["trial"],
            "decided_by": plan["decided_by"], "left_to_photos": plan.get("left_to_photos", []),
            "folders": plan["folders"], "renames": plan["renames"], "drags": plan["drags"], "merged": plan["merged"],
            "albums": [{"key": a["key"], "name": a["name"], "folder": a["folder"], "status": a["status"], "count": len(a["uuids"])}
                       for a in plan["albums"]]}


def state():
    inv = load(os.path.join(DATA, "inventory.json"), [])
    src = load(os.path.join(DATA, "source.json"), {})
    claude_files = glob.glob(os.path.join(LABELS, "*.json"))
    photos_mode = src.get("mode") == "photos"
    return {
        # while a sort runs, the mode it was started in (source.json changes only once its scan ends)
        "mode": job["mode"] if job["running"] and job["step"] == "sort" else "photos" if photos_mode else "folder",
        "photos_available": photos_available(),
        "plan": plan_summary() if photos_mode else None,
        "albums": src.get("albums"),  # Photos mode: set once albums were created
        "category_lists": {"folder": categories("folder"), "photos": categories("photos")},  # one per mode
        "source": src.get("source"), "limit": src.get("limit"), "sorted": src.get("sorted"),
        "files": len(inv), "bytes": sum(r["bytes"] for r in inv),
        "steps": {
            "scan": bool(inv),
            "dupes": os.path.exists(os.path.join(DATA, "dupes.json")),
            "label": bool(claude_files) or os.path.exists(JEV_OUT),
            "jev_labels": os.path.exists(JEV_OUT),
            "apply": (os.path.exists(PLAN) if photos_mode else bool(src.get("sorted")))
                     and os.path.exists(os.path.join(DATA, "labels.json")),
        },
        "jev_key": has_jev_key(),
        "claude_cli": bool(shutil.which("claude")),
        "overrides": len(load(OVERRIDES, {})),
        "job": {k: job[k] for k in ("step", "running", "code", "phase", "phases", "done", "total", "started", "phase_started", "timings")}
               | {"log": job["log"][-40:], "now": time.time()},
        "platform": sys.platform,
    }


def live_labels():
    """Labels written so far (Claude batches + confident Jev answers), for the live animation."""
    out = {}
    for f in sorted(glob.glob(os.path.join(LABELS, "*.json"))):
        out.update({str(k): v for k, v in load(f, {}).items()})
    for k, v in load(JEV_OUT, {}).items():
        if "key" in v and (v.get("confidence", 0) >= 0.7 or k not in out):
            out[k] = v["key"]
    return out


def clear_library():
    """A new folder (or sample size) means the old labels no longer match."""
    for f in (os.path.join(DATA, "labels.json"), os.path.join(DATA, "dupes.json"), JEV_OUT, OVERRIDES):
        if os.path.exists(f):
            os.remove(f)
    for d in (LABELS, os.path.join(WORK, "sheets")):
        shutil.rmtree(d, ignore_errors=True)


def categories_fingerprint(mode):
    return hashlib.sha1(open(categories_file(mode), "rb").read()).hexdigest()[:12]


def stream(cmd):
    """Run one script, keep its output for the log, and read PROGRESS lines."""
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=ROOT)
    for line in p.stdout:
        line = line.rstrip()
        m = re.match(r"PROGRESS (\d+) (\d+)", line)
        if m:
            job["done"], job["total"] = int(m.group(1)), int(m.group(2))
        else:
            job["log"].append(line)
    return p.wait()


def start_job(step, phases, body, mode=None):
    if job["running"]:
        raise RuntimeError("Something is already running. Wait for it to finish.")
    now = time.time()
    job.update(step=step, running=True, log=[f"$ {step}"], code=None, phase=None, phases=phases, done=0, total=0,
               started=now, phase_started=now, timings={}, mode=mode)
    threading.Thread(target=body, daemon=True).start()


def run_phase(name, cmd):
    job.update(phase=name, done=0, total=0, phase_started=time.time())
    code = stream([PY, "-u"] + cmd)
    job["timings"][name] = round(time.time() - job["phase_started"], 1)
    return code


def sort_all(args):
    source = (args.get("source") or "").strip().rstrip("/")
    dest = (args.get("dest") or "").strip()
    limit = int(args.get("limit") or 0)
    labeler = args.get("labeler") or "claude"
    photos = args.get("mode") == "photos"
    mode = "photos" if photos else "folder"
    if photos and not photos_available():
        raise ValueError("Sorting into Photos albums needs ./setup.sh --photos first.")
    if photos and not (source.endswith(".photoslibrary") and os.path.isdir(os.path.expanduser(source))):
        raise ValueError("Choose your Photos library first.")
    if not source or not os.path.isdir(os.path.expanduser(source)):
        raise ValueError("Choose the folder with your photos first.")
    if not photos and source.rstrip("/").endswith(".photoslibrary"):
        raise ValueError("That's a Photos library. Use \"Use my Photos library\" or \"or another library\" to sort it into albums.")
    if labeler == "claude" and not shutil.which("claude"):
        raise ValueError("Claude Code is not installed, so it can't label the photos. Install it, or use Jev under Advanced.")
    if labeler == "jev" and not has_jev_key():
        raise ValueError("Add JEV_KEY=your-key to a .env file in this folder to use Jev.")
    src = load(os.path.join(DATA, "source.json"), {})
    have = os.path.exists(os.path.join(DATA, "inventory.json"))
    need_scan = not have or src.get("source") != os.path.expanduser(source) or int(src.get("limit") or 0) != limit
    need_scan = need_scan or (src.get("mode") or "folder") != mode  # each mode's scan records different things
    need_scan = need_scan or (photos and not os.path.exists(os.path.join(WORK, "existing-albums.json")))  # scanned before albums were read
    # Photos mode: Photos finds its own duplicates, and the last step is a dry-run plan, not a copy
    phases = (["scan"] if need_scan else []) + (["label", "yours", "plan"] if photos else ["dupes", "label", "apply"])
    scan = [os.path.join(SCRIPTS, "scan_photos.py"), "--library", source] if photos else [os.path.join(SCRIPTS, "scan.py"), source]

    def body():
        def fail(code):
            job.update(running=False, code=code)
        if need_scan:
            clear_library()
            if run_phase("scan", scan + (["--limit", str(limit)] if limit else [])):
                return fail(1)
        if not photos and run_phase("dupes", [os.path.join(SCRIPTS, "dupes.py")]):
            return fail(1)
        marker = os.path.join(LABELS, ".categories")
        if load(marker) != categories_fingerprint(mode):  # folders changed since the last labels
            shutil.rmtree(LABELS, ignore_errors=True)
            shutil.rmtree(os.path.join(WORK, "sheets"), ignore_errors=True)  # Photos' rules may sort different files now
            if os.path.exists(JEV_OUT):
                os.remove(JEV_OUT)
        os.makedirs(LABELS, exist_ok=True)
        save(marker, categories_fingerprint(mode))
        script = "label_jev.py" if labeler == "jev" else "label_claude.py"
        if run_phase("label", [os.path.join(SCRIPTS, script)]):
            total = len(load(os.path.join(DATA, "inventory.json"), []))
            if not total or len(live_labels()) < 0.95 * total:
                return fail(1)
            job["log"].append(f"A few files could not be labelled; they go to the catch-all folders.")
        if photos and run_phase("yours", [os.path.join(SCRIPTS, "propose_albums.py")]):  # one Claude call, changes nothing
            return fail(1)
        if photos:
            if run_phase("plan", [os.path.join(SCRIPTS, "apply_albums.py")]):  # dry run: changes nothing in Photos
                return fail(1)
        elif run_phase("apply", [os.path.join(SCRIPTS, "apply.py"), dest]):
            return fail(1)
        job.update(running=False, code=0, phase="done")
    start_job("sort", phases, body, mode)


def create_albums():
    """The one step that changes Photos: adds the planned items to albums (apply_albums.py --apply)."""
    if load(os.path.join(DATA, "source.json"), {}).get("mode") != "photos" or not os.path.exists(PLAN):
        raise ValueError("Sort your Photos library first, then create the albums.")

    def body():
        code = run_phase("albums", [os.path.join(SCRIPTS, "apply_albums.py"), "--apply"])
        job.update(running=False, code=code, phase="done" if code == 0 else "albums")
    start_job("albums", ["albums"], body)


def peek_photos(library):
    """Count a Photos library (read-only, from a snapshot) and make a few tiny previews."""
    cmd = [PY, os.path.join(SCRIPTS, "photos_report.py"), "--peek", "--json"] + (["--library", library] if library else [])
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    if r.returncode != 0:
        raise ValueError((r.stderr.strip().splitlines() or ["Could not read the Photos library."])[-1])
    rep = json.loads(r.stdout)
    n = rep["counts"]
    return {"source": rep["library"], "photos": n.get("sortable_photo", 0), "videos": n.get("sortable_video", 0),
            "bytes": n.get("bytes", 0), "previews": rep["previews"], "skipped": {k[5:]: v for k, v in n.items() if k.startswith("skip_")},
            "sorted_by_photos": sum(rep["sorted_by_photos"].values()), "for_claude": n.get("for_claude", 0),
            "claude_calls": rep["claude_calls"]}


def run_single(step, args):
    cmds = {
        "scan": ["scan.py", args.get("source", "")] + (["--limit", str(args["limit"])] if args.get("limit") else []),
        "dupes": ["dupes.py"], "estimate": ["label_jev.py", "--estimate"], "jev": ["label_jev.py"],
        "claude": ["label_claude.py"], "apply": ["apply.py", args.get("dest", "")],
    }
    if step not in cmds:
        raise ValueError("unknown step")

    def body():
        if step == "scan":
            clear_library()
        code = run_phase(step, [os.path.join(SCRIPTS, cmds[step][0])] + cmds[step][1:])
        job.update(running=False, code=code, phase="done" if code == 0 else step)
    start_job(step, [step], body)


def peek(source):
    """Count what is in a folder and make a few tiny previews, right after it is picked."""
    source = os.path.expanduser(source.strip().rstrip("/"))
    if not os.path.isdir(source):
        raise ValueError("That folder does not exist.")
    photos, videos, size, pics = 0, 0, 0, []
    for dp, dirs, fs in os.walk(source):
        dirs[:] = [d for d in dirs if not d.startswith(".") and not d.endswith(" (sorted)")]
        for f in fs:
            ext = os.path.splitext(f)[1].lower()
            if f.startswith("._"):
                continue
            if ext in IMG:
                photos += 1
                if ext in (".jpg", ".jpeg", ".png", ".heic", ".webp"):
                    pics.append(os.path.join(dp, f))
            elif ext in VID:
                videos += 1
            else:
                continue
            try:
                size += os.path.getsize(os.path.join(dp, f))
            except OSError:
                pass
    shutil.rmtree(PEEK, ignore_errors=True)
    os.makedirs(PEEK)
    from PIL import Image, ImageOps
    try:
        from pillow_heif import register_heif_opener
        register_heif_opener()
    except ImportError:
        pass
    out, stamp = [], int(time.time())
    for i, p in enumerate(random.Random(3).sample(pics, min(60, len(pics)))):
        try:
            with Image.open(p) as im:
                im.draft("RGB", (160, 160))
                im = ImageOps.exif_transpose(im).convert("RGB")
                s = min(im.size)
                im = im.crop(((im.width - s) // 2, (im.height - s) // 2, (im.width + s) // 2, (im.height + s) // 2)).resize((64, 64))
                im.save(os.path.join(PEEK, f"{i}.jpg"), quality=70)
                out.append(f"peek/{i}.jpg?{stamp}")
        except Exception:
            pass
    return {"source": source, "photos": photos, "videos": videos, "bytes": size, "previews": out,
            "suggested_dest": source + " (sorted)"}


def open_path(path, reveal=False):
    if sys.platform == "darwin":
        subprocess.run(["open", "-R", path] if reveal else ["open", path])
    elif sys.platform.startswith("win"):
        subprocess.run(["explorer", "/select," + path] if reveal else ["explorer", path])
    else:
        subprocess.run(["xdg-open", os.path.dirname(path) if reveal else path])


def pick_folder(prompt):
    """Native macOS folder picker, shown in front of the browser."""
    if sys.platform != "darwin":
        return None
    prompt = prompt.replace('"', "'")[:120]
    script = ('tell application (path to frontmost application as text)\n'
              f'  POSIX path of (choose folder with prompt "{prompt}")\n'
              'end tell')
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    return r.stdout.strip().rstrip("/") or None


def pick_library():
    """Native macOS picker for a Photos library. A .photoslibrary is a package (a folder macOS shows as one
    file), so a folder picker grays it out; a file picker limited to Photos libraries can choose it."""
    if sys.platform != "darwin":
        return None
    script = ('tell application (path to frontmost application as text)\n'
              '  POSIX path of (choose file of type {"com.apple.photos.library"} '
              'with prompt "Choose a Photos library" default location (path to pictures folder))\n'
              'end tell')
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    return r.stdout.strip().rstrip("/") or None


class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=DASH, **k)

    def log_message(self, *a):
        pass

    def send_json(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def end_headers(self):
        if self.path.startswith(("/data/", "/peek/")) or self.path.endswith((".js", ".css", ".html")) or self.path == "/":
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/api/state":
            return self.send_json(state())
        if u.path == "/api/labels":
            return self.send_json(live_labels())
        m = re.match(r"^/api/file/(\d+)$", u.path)
        if m:
            return self.send_original(int(m.group(1)))
        return super().do_GET()

    def send_original(self, i):
        inv = load(os.path.join(DATA, "inventory.json"), [])
        rec = next((r for r in inv if r["id"] == i), None)
        if not rec or not os.path.exists(rec["path"]):
            return self.send_error(404)
        path = rec["path"]
        if rec["ext"] in (".heic", ".heif", ".tif", ".tiff", ".bmp"):  # browsers can't show these: convert
            from PIL import Image, ImageOps
            try:
                from pillow_heif import register_heif_opener
                register_heif_opener()
            except ImportError:
                pass
            im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
            im.thumbnail((2400, 2400))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=88)
            b = buf.getvalue()
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            return self.wfile.write(b)
        size = os.path.getsize(path)
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        if rec["ext"] == ".mov":
            ctype = "video/mp4"  # most iPhone .mov files play fine as mp4
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                start = int(m.group(1) or 0)
                end = min(int(m.group(2)) if m.group(2) else size - 1, size - 1)
        self.send_response(206 if rng else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if rng:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            try:
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def do_POST(self):
        if self.headers.get("Origin") not in (None, f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"):
            return self.send_json({"error": "forbidden"}, 403)  # only this page may call the API
        n = int(self.headers.get("Content-Length", 0) or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        p = urllib.parse.urlparse(self.path).path
        try:
            if p == "/api/sort":
                sort_all(body)
            elif p == "/api/run":
                run_single(body.get("step"), body)
            elif p == "/api/peek":
                return self.send_json(peek(body.get("source", "")))
            elif p == "/api/peek_photos":
                return self.send_json(peek_photos((body.get("library") or "").strip() or None))
            elif p == "/api/albums":
                create_albums()
            elif p == "/api/categories":
                cats = body["categories"]
                keys = [c["key"] for c in cats]
                if len(keys) != len(set(keys)) or not all(c.get("label") and c.get("kind") in ("photo", "video", "any") for c in cats):
                    raise ValueError("Every folder needs a name.")
                if not all(any(fits(c, kind) and not c.get("from_photos") for c in cats) for kind in ("photo", "video")):
                    raise ValueError("Keep at least one folder for photos and one for videos.")
                mode = body.get("mode") or "folder"
                save_categories(mode, cats)
                if mode == library_mode():
                    save(os.path.join(DATA, "categories.json"), cats)
            elif p == "/api/move":
                src = load(os.path.join(DATA, "source.json"), {})
                if src.get("mode") == "photos" and src.get("albums"):
                    raise ValueError("That photo is already in its album. Change it in Photos.")
                ov = load(OVERRIDES, {})
                ov[str(body["id"])] = body["key"]
                save(OVERRIDES, ov)
                labels = load(os.path.join(DATA, "labels.json"), {})
                labels[str(body["id"])] = body["key"]
                save(os.path.join(DATA, "labels.json"), labels)
                if src.get("mode") == "photos":  # refresh the album plan (a dry run: changes nothing in Photos)
                    r = subprocess.run([PY, os.path.join(SCRIPTS, "apply_albums.py")], capture_output=True, text=True, cwd=ROOT)
                    if r.returncode:
                        raise ValueError((r.stderr.strip().splitlines() or ["Could not update the album plan."])[-1])
            elif p == "/api/open":
                src = load(os.path.join(DATA, "source.json"), {})
                if src.get("mode") == "photos":
                    subprocess.run(["open", "-a", "Photos"])
                elif body.get("id") is not None:
                    rec = next(r for r in load(os.path.join(DATA, "inventory.json")) if r["id"] == int(body["id"]))
                    open_path(rec["path"], reveal=True)
                elif src.get("sorted"):
                    folder = body.get("folder")
                    path = os.path.join(src["sorted"], folder) if folder else src["sorted"]
                    open_path(path if os.path.isdir(path) else src["sorted"])
                else:
                    raise ValueError("Sort first, then the folders can be opened.")
            elif p == "/api/pick":
                if body.get("kind") == "library":
                    return self.send_json({"path": pick_library()})
                return self.send_json({"path": pick_folder(body.get("prompt") or "Choose the folder with your photos")})
            else:
                return self.send_json({"error": "not found"}, 404)
        except Exception as e:
            return self.send_json({"error": str(e)}, 400)
        return self.send_json(state())


if __name__ == "__main__":
    os.makedirs(DATA, exist_ok=True)
    print(f"Photo sorter running at http://127.0.0.1:{PORT}  (Ctrl+C to stop)", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
