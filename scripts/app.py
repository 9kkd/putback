#!/usr/bin/env python3
"""putback, the app: a window to review a tidy-up, approve it, watch it happen and undo it.

Standard library only. The window is a local page that only this computer can reach. Every change to
files goes through putback.py; this file has no call that moves, writes or deletes anything.

  app.py                  pick a folder in the window
  app.py FOLDER           start with that folder
  app.py --plan PLAN      review a plan that an assistant prepared, then wait and print what the person did
  app.py --try-desktop FOLDER   arrange icons in a stand-in desktop showing FOLDER, never the real desktop

On Windows it also puts the desktop's icons in groups, through desktop.py, which moves no file.
"""
import argparse, contextlib, io, json, os, re, secrets, subprocess, sys, threading, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import putback as pb  # noqa: E402
import desktop  # noqa: E402

KINDS = {
    "Photos": "jpg jpeg png heic heif webp gif tif tiff bmp raw cr2 cr3 nef arw dng",
    "Videos": "mp4 mov mkv avi webm m4v wmv",
    "Music": "mp3 wav m4a flac aac ogg wma",
    "PDFs": "pdf",
    "Documents": "doc docx txt rtf odt pages md",
    "Spreadsheets": "xls xlsx csv ods numbers",
    "Presentations": "ppt pptx odp key",
    "Books": "epub mobi azw3",
    "Archives": "zip rar 7z tar gz tgz",
    "Installers": "exe msi dmg pkg deb rpm appimage apk",
}
KIND = {ext: name for name, exts in KINDS.items() for ext in exts.split()}
PICTURES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
DUPES = "Duplicates to review"


# ---------------------------------------------------------------- a plan without an assistant

def suggest(found):
    """Sort loose files by kind. Anything unclear stays where it is, with the reason."""
    root, left, moves = Path(found["root"]), list(found["leave_alone"]), []
    names = {pb.key(n): n for n in os.listdir(root)}
    spare = {p: min(g, key=lambda q: (len(q), q)) for g in found.get("identical_files", []) for p in g}
    taken = set()

    def folder_for(kind):
        have = names.get(pb.key(kind))
        if have is None:
            return kind
        d = root / have
        return have if d.is_dir() and not d.is_symlink() and not pb.locked(d) else f"{kind} (sorted)"

    for row in found["items"]:
        path = row["path"]
        if row["kind"] == "folder":
            left.append({"path": path, "why": "already a folder"})
            continue
        ext = Path(path).suffix.casefold().lstrip(".")
        kind, why = KIND.get(ext), ""
        if spare.get(path, path) != path:
            kind, why = DUPES, f"identical to {spare[path]}"
        elif kind == "Photos" and path.casefold().startswith(("screenshot", "screen shot")):
            kind = "Screenshots"
        if row.get("linked"):
            left.append({"path": path, "why": "may depend on the files next to it"})
            continue
        if not kind:
            left.append({"path": path, "why": "not sure where it belongs"})
            continue
        folder, p, n = folder_for(kind), Path(path), 2
        name = p.name
        while pb.key(f"{folder}/{name}") in taken or os.path.lexists(root / folder / name):
            name, n = f"{p.stem} ({n}){p.suffix}", n + 1
        taken.add(pb.key(f"{folder}/{name}"))
        moves.append({"from": path, "to": f"{folder}/{name}", "why": why})
    return moves, left


def usual_folders():
    home, out = Path.home(), []
    cloud = [Path(v) for v in (os.environ.get("OneDrive"),) if v]
    for name in ("Downloads", "Desktop", "Documents", "Pictures"):
        for base in [*cloud, home]:
            d = base / name
            if d.is_dir():
                out.append(d)
                break
    return out


# ---------------------------------------------------------------- what the window shows

BUSY = ("looking", "moving", "returning", "desk-looking", "arranging", "desk-returning")


class Job:
    """One thing at a time: look, move or put back. The window asks for news a few times a second."""

    def __init__(self):
        self.lock = threading.Lock()
        self.phase, self.error, self.result = "home", "", ""
        self.root, self.moves, self.left, self.stats, self.cloud, self.by = None, [], [], {}, set(), "rules"
        self.done, self.total, self.events, self.run, self.undoable = 0, 0, [], 0, False
        self.report = "Closed without moving anything."
        self.where, self.desk, self.icons = None, None, {}  # a stand-in desktop or the real one; its plan; icons shown

    def start(self, phase, work, *args):
        with self.lock:
            if self.phase in BUSY:
                raise pb.Stop("Still busy with the last step.")
            before = self.phase
            self.phase, self.error, self.result = phase, "", ""
            self.done, self.total, self.events, self.run = 0, 0, [], self.run + 1

        files = phase in ("looking", "moving", "returning")  # not the desktop's icons, which have no "stopped" screen
        back = before if before in ("plan", "desk") else "home"

        def go():
            try:
                after = work(*args)
            except (pb.Stop, OSError) as e:
                self.error = str(e)
                # if some files did move, the next screen has to offer undo
                after = "stopped" if self.done and files else back
            except Exception as e:  # never leave the window waiting
                self.error, after = f"Unexpected problem: {type(e).__name__}: {e}", "stopped" if files else back
            self.phase = after
        threading.Thread(target=go, daemon=True).start()

    def step(self, done, total, src, dst):
        self.done, self.total = done, total
        self.events.append([src, dst])

    def set_plan(self, root, moves, left, by):
        self.root, self.moves, self.left, self.by = Path(root), moves, left, by
        self.stats, self.cloud = {}, set()
        for m in moves:
            with contextlib.suppress(OSError):
                st = os.lstat(self.root / m["from"])
                self.stats[m["from"]] = (st.st_size, st.st_mtime_ns)
                if pb.cloud_only(st):  # no thumbnail: reading it would download it
                    self.cloud.add(m["from"])

    def look(self, folder):
        found = pb.scan(folder, duplicates=True)
        self.set_plan(found["root"], *suggest(found), "rules")
        return "plan"

    def load(self, plan_path):
        root, moves = pb.load_plan(plan_path)
        pb.check(plan_path)
        self.set_plan(root, [{"from": a, "to": b, "why": w} for a, b, w in moves], [], "assistant")
        self.phase = "plan"

    def move(self, chosen):
        known = {(m["from"], m["to"]) for m in self.moves}
        if not chosen or any((m["from"], m["to"]) not in known for m in chosen):
            raise pb.Stop("That is not part of the plan on screen.")
        for m in chosen:
            st = os.lstat(self.root / m["from"])
            if self.stats.get(m["from"]) != (st.st_size, st.st_mtime_ns):
                raise pb.Stop(f"{m['from']} changed after the plan was made. Go back and look again.")
        plan = {"root": str(self.root), "moves": chosen}
        self.total = len(chosen)
        code = pb.check(plan)[3]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = pb.apply(plan, code, self.step)
        self.result = self.report = out.getvalue().splitlines()[0]
        if rc:
            self.error = "Some files are not where they were expected. Another program may have moved them."
        return "stopped" if rc else "moved"

    def put_back(self, folder):
        self.root = pb.open_root(folder)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = pb.undo(folder, progress=self.step)
        lines = out.getvalue().splitlines()
        self.result, self.report = lines[0], self.report + " Then: " + lines[0]
        if rc:
            self.error = "\n".join(x.strip() for x in lines[2:])
            return "stopped"
        return "returned"

    # the desktop's icons: only where they sit changes, never a file
    def desk_look(self):
        self.desk, self.icons = desktop.plan(self.where), {}
        return "desk"

    def desk_arrange(self, groups):
        shown = {i["key"] for g in self.desk["groups"] for i in g["icons"]} if self.desk else set()
        if not shown or any(k not in shown for g in groups for k in g):
            raise pb.Stop("That is not the plan on screen.")
        self.done = desktop.arrange(groups, self.where)
        self.result = self.report = f"Arranged {self.done} icons. No file moved."
        return "arranged"

    def desk_undo(self):
        self.done = desktop.undo(self.where)
        self.result = f"Put {self.done} icons back where they were."
        self.report += " Then: " + self.result
        return "desk-returned"

    def desk_name(self):
        return f"Stand-in desktop: {os.path.basename(self.where.folder)}" if self.where else "Desktop"

    def view(self, since, run):
        """What the window asks for every moment. Kept small: the plan itself is fetched once, from plan()."""
        since = since if run == self.run else 0
        desk = self.phase.startswith("desk") or self.phase in ("arranging", "arranged")
        return {"phase": self.phase, "error": self.error, "result": self.result, "done": self.done, "total": self.total,
                "run": self.run, "from": since, "events": self.events[since:since + 500],
                "root": self.desk_name() if desk else str(self.root or ""), "name": self.root.name if self.root else ""}

    def plan(self):
        return {"by": self.by, "left": self.left, "moves": [
            {**m, "bytes": self.stats.get(m["from"], (0,))[0],
             "picture": Path(m["from"]).suffix.casefold() in PICTURES and m["from"] not in self.cloud}
            for m in self.moves]}

    def home(self):
        rows = []
        for d in usual_folders():
            try:
                loose = sum(e.is_file(follow_symlinks=False) and not e.name.startswith(".") and e.name.casefold() not in pb.JUNK
                            for e in os.scandir(d))
                again = any(not pb.finished(pb.read_journal(p)) for p in pb.sessions(d))
                rows.append({"path": str(d), "name": d.name, "loose": loose, "undo": again})
            except (OSError, pb.Stop):
                pass
        icons = {"can": os.name == "nt", "undo": False, "add": False}
        if icons["can"]:
            with contextlib.suppress(OSError):
                icons["undo"] = bool(desktop.waiting(self.where.id if self.where else "desktop"))
            with contextlib.suppress(OSError, pb.Stop):  # offer a shortcut to this window while there is none
                icons["add"] = not os.path.exists(os.path.join(self.shortcut_folder(), desktop.SHORTCUT))
        return {"folders": rows, "desktop": icons}

    def shortcut_folder(self):
        return self.where.folder if self.where else desktop.desktop_folder()


def pick_folder():
    """Run in a process of its own (app.py --choose-folder): show the system's folder chooser, print the choice."""
    import tkinter
    from tkinter import filedialog
    r = tkinter.Tk()
    r.withdraw()
    r.attributes("-topmost", 1)
    choice = filedialog.askdirectory(title="Choose a folder to tidy", mustexist=True)
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8")
        print(choice)


def choose_folder():
    exe, quiet = sys.executable, 0
    if os.name == "nt":  # pythonw has no output to read, and python alone would flash a console
        exe, quiet = re.sub(r"pythonw(\.exe)?$", r"python\1", exe, flags=re.I), subprocess.CREATE_NO_WINDOW
    # As one program (putback.exe) it starts itself again; otherwise Python runs this file.
    cmd = [exe] if getattr(sys, "frozen", False) else [exe, str(Path(__file__).resolve())]
    try:
        r = subprocess.run([*cmd, "--choose-folder"], capture_output=True, text=True, encoding="utf-8", creationflags=quiet)
        return r.stdout.strip() if r.returncode == 0 else None
    except OSError:
        return None


def show_folder(path):
    if os.name == "nt":
        os.startfile(path)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


# ---------------------------------------------------------------- the local page

# Spelled out, because Windows can have other programs' idea of these in its registry.
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".svg": "image/svg+xml", ".woff2": "font/woff2", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
         ".webp": "image/webp", ".gif": "image/gif", ".bmp": "image/bmp"}


QUIET = 150  # seconds; a window in the background still calls about once a minute


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, job):
        super().__init__(("127.0.0.1", 0), Handler)
        self.job, self.token, self.seen, self.closing = job, secrets.token_urlsafe(24), time.time(), None
        # Calls are counted, not timed: on Windows the clock can give two calls the same time.
        self.calls, self.calls_at_close = 0, 0
        self.hosts = {f"127.0.0.1:{self.server_port}"}
        self.url = f"http://127.0.0.1:{self.server_port}/#{self.token}"

    def heard(self):
        self.seen, self.calls = time.time(), self.calls + 1

    def watch(self):
        """Stop when the window is gone, but never in the middle of moving."""
        last = time.time()
        while True:
            time.sleep(1)
            if time.time() - last > 10:  # the computer was asleep: give the window time to call again
                self.seen = time.time()
            last = time.time()
            busy = self.job.phase in BUSY
            gone = self.closing and time.time() - self.closing > 4 and self.calls == self.calls_at_close
            if not busy and (gone or time.time() - self.seen > QUIET):
                return self.shutdown()


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "putback", ""

    def log_message(self, *_):
        pass

    def send(self, body, kind="application/json", status=200, cache="no-store"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        for k, v in {"Content-Type": kind, "Content-Length": str(len(body)), "Cache-Control": cache,
                     "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
                     "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
                                                "script-src 'self'; frame-ancestors 'none'"}.items():
            self.send_header(k, v)
        self.end_headers()
        with contextlib.suppress(ConnectionError):
            self.wfile.write(body)

    def allowed(self, query):
        """Other websites and other programs' pages must not be able to talk to this one."""
        origin = self.headers.get("Origin")
        given = self.headers.get("X-Putback") or query.get("t", [""])[0]
        return (self.headers.get("Host") in self.server.hosts
                and (origin is None or urlsplit(origin).netloc in self.server.hosts)
                and secrets.compare_digest(given.encode(), self.server.token.encode()))

    def do_GET(self):
        url = urlsplit(self.path)
        q, job = parse_qs(url.query), self.server.job
        files = {"/": "index.html", "/app.js": "app.js", "/app.css": "app.css", "/icon.svg": "icon.svg", "/display.woff2": "display.woff2"}
        if url.path in files and self.headers.get("Host") in self.server.hosts:
            f = HERE / "ui" / files[url.path]
            return self.send(f.read_bytes(), TYPES[f.suffix])
        if not self.allowed(q):
            return self.send({"error": "Not allowed."}, status=403)
        self.server.heard()
        if url.path == "/api/state":
            return self.send(job.view(int(q.get("since", ["0"])[0]), int(q.get("run", ["-1"])[0])))
        if url.path == "/api/plan":
            return self.send(job.plan())
        if url.path == "/api/home":
            return self.send(job.home())
        if url.path == "/api/desk/plan":
            return self.send(job.desk or {"groups": []})
        if url.path == "/api/desk/icon":  # only icons of the plan on screen
            key = q.get("k", [""])[0]
            if job.desk and any(key == i["key"] for g in job.desk["groups"] for i in g["icons"]):
                if key not in job.icons:
                    with contextlib.suppress(OSError, pb.Stop):
                        job.icons[key] = desktop.picture(key)
                if job.icons.get(key):
                    return self.send(job.icons[key], "image/png", cache="private, max-age=600")
        if url.path == "/api/picture":
            rel = q.get("p", [""])[0]
            f = job.root / rel if job.root and rel in job.stats and rel not in job.cloud else None
            if f and f.suffix.casefold() in PICTURES and not f.is_symlink() and f.is_file() and f.stat().st_size < 25 << 20:
                return self.send(f.read_bytes(), TYPES[f.suffix.casefold()], cache="private, max-age=600")
        self.send({"error": "Not found."}, status=404)

    def do_POST(self):
        url, job = urlsplit(self.path), self.server.job
        if not self.allowed(parse_qs(url.query)):
            return self.send({"error": "Not allowed."}, status=403)
        self.server.heard()
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if size > 64 << 20:
                raise ValueError
            body = json.loads(self.rfile.read(size) or b"{}")
            if url.path == "/api/look":
                job.start("looking", job.look, str(body["folder"]))
            elif url.path == "/api/move":
                job.start("moving", job.move, [{"from": str(m["from"]), "to": str(m["to"])} for m in body["moves"]])
            elif url.path == "/api/undo":
                job.start("returning", job.put_back, str(body["folder"]))
            elif url.path == "/api/desk/look":
                job.start("desk-looking", job.desk_look)
            elif url.path == "/api/desk/arrange":
                groups = [[str(k) for k in g] for g in body["groups"]]
                if len(groups) != len(desktop.GROUPS):
                    raise ValueError
                job.start("arranging", job.desk_arrange, groups)
            elif url.path == "/api/desk/undo":
                job.start("desk-returning", job.desk_undo)
            elif url.path == "/api/shortcut":
                try:
                    made = desktop.add_shortcut(job.shortcut_folder())[1]
                except OSError as e:
                    raise pb.Stop(f"Could not add the shortcut: {e.strerror or e}") from None
                where = "the stand-in desktop" if job.where else "your desktop"
                return self.send({"made": made, "text": f"putback is on {where}." if made else f"There is already a putback shortcut on {where}."})
            elif url.path == "/api/home":
                if job.phase not in BUSY:
                    job.phase, job.error = "home", ""
            elif url.path == "/api/choose":
                return self.send({"folder": choose_folder()})
            elif url.path == "/api/show":
                if job.root:
                    show_folder(job.root)
            elif url.path == "/api/close":
                self.server.closing, self.server.calls_at_close = time.time(), self.server.calls
            else:
                return self.send({"error": "Not found."}, status=404)
            self.send({"ok": True})
        except pb.Stop as e:
            self.send({"error": str(e)}, status=409)
        except (ValueError, KeyError, TypeError):
            self.send({"error": "Bad request."}, status=400)


def open_window(url):
    """An app-like window when a Chromium browser is there, an ordinary tab otherwise."""
    if os.name == "nt":
        bases = [os.environ.get(v) for v in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData")]
        tails = [r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe",
                 r"BraveSoftware\Brave-Browser\Application\brave.exe"]
        options = [os.path.join(b, t) for t in tails for b in bases if b]
    elif sys.platform == "darwin":
        options = [f"/Applications/{n}.app/Contents/MacOS/{n}" for n in ("Google Chrome", "Microsoft Edge", "Brave Browser")]
    else:
        options = []
    for exe in options:
        if os.path.isfile(exe):
            with contextlib.suppress(OSError):
                subprocess.Popen([exe, f"--app={url}", "--window-size=1080,800"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
    webbrowser.open(url)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="putback app", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", nargs="?")
    ap.add_argument("--plan")
    ap.add_argument("--no-window", action="store_true", help="print the address instead of opening it")
    ap.add_argument("--choose-folder", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--try-desktop", metavar="FOLDER", help="arrange icons in a stand-in desktop showing FOLDER, not the real one")
    a = ap.parse_args(argv)
    if a.choose_folder:
        pick_folder()
        return 0
    job = Job()
    try:
        if a.try_desktop:
            job.where = desktop.StandIn(a.try_desktop)
        if a.plan:
            job.load(a.plan)
        elif a.folder:
            pb.open_root(a.folder)
            job.start("looking", job.look, a.folder)
    except pb.Stop as e:
        print(f"putback: {e}", file=sys.stderr)
        return 2
    server = Server(job)
    threading.Thread(target=server.watch, daemon=True).start()
    if a.no_window:
        print(server.url, flush=True)
    else:
        open_window(server.url)
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()
    if sys.stdout:  # there is none when started without a console
        print(job.report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
