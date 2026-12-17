#!/usr/bin/env python3
"""putback: tidy a folder by moving things, never deleting, and put it all back on request.

Standard library only. This file contains no call that deletes a file, removes a folder,
overwrites a file, or copies and then drops the original. tests/test_putback.py checks that.

  putback.py scan  FOLDER [--depth N] [--duplicates]     what is in here (JSON)
  putback.py check PLAN                                  validate a plan, print it and its code
  putback.py apply PLAN --ok CODE                        carry out exactly the plan that was shown
  putback.py undo  FOLDER [--all]                        put everything back
  putback.py history FOLDER                              past tidy-ups
"""
import argparse, ctypes, errno, hashlib, json, os, re, stat, sys, time, unicodedata
from pathlib import Path

STORE = ".putback"
JUNK = {".ds_store", "thumbs.db", "desktop.ini", ".localized"}
PROJECT = {".git", ".hg", ".svn", "package.json", "pyproject.toml", "cargo.toml", "go.mod",
           "pom.xml", "build.gradle", ".obsidian", "node_modules", ".venv"}
BUNDLES = (".app", ".photoslibrary", ".musiclibrary", ".tvlibrary", ".imovielibrary", ".fcpbundle",
           ".xcodeproj", ".xcworkspace", ".bundle", ".framework", ".lrlibrary", ".lrdata", ".logicx", ".band")
BUSY = (".crdownload", ".part", ".partial", ".download", ".icloud", ".tmp", ".lock")
# These files usually point at their neighbours by path, so moving them alone can break them.
LINKED = {".sldasm", ".slddrw", ".iam", ".asm", ".blend", ".prproj", ".aep", ".drp", ".indd", ".als",
          ".flp", ".rpp", ".html", ".htm", ".xcf", ".tex", ".qgz", ".lrcat"}
RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}

CASE = " (names that differ only in upper or lower case are one and the same on most computers)"


class Stop(Exception):
    """A problem to show to the person. Nothing further is done."""


def key(p):
    """Compare names the way forgiving file systems do (Mac, Windows), so clashes are caught everywhere."""
    return unicodedata.normalize("NFC", str(p).replace("\\", "/")).casefold()


def open_root(folder):
    root = Path(os.path.expanduser(str(folder)))
    if not root.is_dir():
        raise Stop(f"Not a folder: {root}")
    root = root.resolve()
    home = Path.home().resolve()
    if root == Path(root.anchor) or root == home or root in home.parents:
        raise Stop(f"Too broad: {root}. Choose one folder inside it, such as Downloads or Desktop.")
    top = root.parts[1].casefold() if len(root.parts) > 1 else ""
    if top in {"system", "library", "applications", "bin", "sbin", "etc", "usr", "boot", "dev", "proc", "sys",
               "windows", "program files", "program files (x86)", "programdata"}:
        raise Stop(f"System folder: {root}. putback only works on personal folders.")
    if STORE in root.parts:
        raise Stop("That is putback's own record folder.")
    why = locked(root)
    if why:
        raise Stop(f"{root} looks like {why}. Moving things inside it could break it.")
    return root


def locked(path):
    """Why a folder must stay as it is, or None."""
    if path.name.casefold().endswith(BUNDLES):
        return "an app or library package"
    if path.name.casefold() in {"node_modules", ".venv", ".git"}:
        return "part of a software project"
    try:
        if {n.casefold() for n in os.listdir(path)} & PROJECT:
            return "a software project"
    except OSError:
        return "a folder that cannot be read"
    return None


def note_for(path, st):
    """Why one entry should not be moved, or None."""
    name = path.name.casefold()
    if stat.S_ISLNK(st.st_mode):
        return "a shortcut (symlink)"
    if not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)):
        return "not an ordinary file"
    if name.startswith("."):
        return "hidden"
    if name in JUNK or name.startswith("~$") or name.endswith(BUSY):
        return "in use, unfinished or a system file"
    if stat.S_ISDIR(st.st_mode):
        return locked(path)
    return None


# How Windows marks a file whose content is only in the cloud (OneDrive and the like): offline,
# recall on open, recall on data access. Reading such a file makes it download.
CLOUD_FLAGS = 0x1000 | 0x40000 | 0x400000


def cloud_only(st):
    if getattr(st, "st_file_attributes", 0) & CLOUD_FLAGS:
        return True
    return st.st_size > 0 and getattr(st, "st_blocks", 1) == 0


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def walk_files(root):
    """Every file under root (links are listed, never followed), without putback's own records."""
    out, todo = [], [root]
    while todo:
        folder = todo.pop()
        with os.scandir(folder) as it:
            for e in it:
                if folder == root and e.name == STORE:
                    continue
                if e.is_dir(follow_symlinks=False):
                    todo.append(Path(e.path))
                else:
                    out.append(Path(e.path).relative_to(root).as_posix())
    return out


# ---------------------------------------------------------------- scan

def scan(folder, depth=1, duplicates=False):
    root = open_root(folder)
    items, left = [], []

    def visit(d, level):
        for e in sorted(os.scandir(d), key=lambda e: e.name.casefold()):
            p = Path(e.path)
            if e.name == STORE:
                continue
            st = e.stat(follow_symlinks=False)
            rel = p.relative_to(root).as_posix()
            why = note_for(p, st)
            if why:
                left.append({"path": rel, "why": why})
                continue
            row = {"path": rel, "kind": "folder" if e.is_dir(follow_symlinks=False) else "file",
                   "modified": time.strftime("%Y-%m-%d", time.localtime(st.st_mtime))}
            if row["kind"] == "file":
                row["bytes"] = st.st_size
                if p.suffix.casefold() in LINKED:
                    row["linked"] = True
                if cloud_only(st):
                    row["cloud_only"] = True
            else:
                row["files_inside"] = len(walk_files(p))
            items.append(row)
            if row["kind"] == "folder" and level < depth:
                visit(p, level + 1)

    visit(root, 1)
    out = {"root": str(root), "items": items, "leave_alone": left}
    if duplicates:
        by_size = {}
        for r in items:
            if r["kind"] == "file" and r["bytes"] and not r.get("cloud_only"):
                by_size.setdefault(r["bytes"], []).append(r["path"])
        groups = {}
        for paths in by_size.values():
            if len(paths) > 1:
                for p in paths:
                    groups.setdefault(sha(root / p), []).append(p)
        out["identical_files"] = [g for g in groups.values() if len(g) > 1]
    return out


# ---------------------------------------------------------------- check

def clean_rel(value, field):
    if not isinstance(value, str) or not value.strip():
        raise Stop(f'Every move needs a "{field}".')
    v = value.replace("\\", "/") if os.name == "nt" else value
    parts = v.split("/")
    if v.startswith("/") or re.match(r"^[A-Za-z]:", v) or any(p in ("", ".", "..") for p in parts) or "\0" in v:
        raise Stop(f"Path must stay inside the folder: {value!r}")
    if key(parts[0]) == STORE:
        raise Stop("putback's own records cannot be moved.")
    return v


def bad_name(name):
    return (re.search(r'[<>:"|?*\\\x00-\x1f]', name) or name != name.strip() or name.endswith(".")
            or name.split(".")[0].casefold() in RESERVED or len(name.encode()) > 240)


def load_plan(plan_path):
    try:
        if isinstance(plan_path, dict):  # the app hands over the plan itself
            plan = plan_path
        else:
            with open(plan_path, encoding="utf-8") as f:
                plan = json.load(f)
        moves = [(clean_rel(m["from"], "from"), clean_rel(m["to"], "to"), str(m.get("why", ""))) for m in plan["moves"]]
        root = plan["root"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise Stop(f"Cannot read the plan ({type(e).__name__}: {e}).")
    if not moves:
        raise Stop("The plan has no moves.")
    return open_root(root), moves


def check(plan_path):
    """Return (root, moves, new_folders, code). Raises Stop listing every problem."""
    root, moves = load_plan(plan_path)
    problems, seen_from, seen_to, new = [], {}, {}, []
    sources = {key(f) for f, _, _ in moves}
    digest = hashlib.sha256(str(root).encode())
    dev = os.stat(root).st_dev

    for src, dst, _ in moves:
        s, d = root / src, root / dst
        say = lambda msg: problems.append(f"{src} -> {dst}: {msg}")
        if key(src) in seen_from:
            say(f"same item as {seen_from[key(src)]}{CASE if seen_from[key(src)] != src else ''}")
        seen_from.setdefault(key(src), src)
        if key(dst) in seen_to:
            say(f"same destination as {seen_to[key(dst)]}")
        seen_to[key(dst)] = src
        if not os.path.lexists(s):
            say("source not found")
            continue
        st = os.lstat(s)
        why = note_for(s, st)
        for up in list(s.relative_to(root).parents)[:-1]:
            if (root / up).is_symlink():
                why = why or "reached through a shortcut"
            elif locked(root / up):
                why = why or f"inside {locked(root / up)}"
            if key(up.as_posix()) in sources:
                say("its folder is being moved too; move one or the other")
        if why:
            say(f"must stay where it is ({why})")
        if st.st_dev != dev:
            say("is on another disk")
        if key(src) == key(dst):
            say(f"old and new name are the same{CASE if src != dst else ''}")
        elif os.path.lexists(d):
            say("something is already there; nothing is ever overwritten")
        if stat.S_ISREG(st.st_mode) and s.suffix.casefold() != d.suffix.casefold():
            say("would change the file type ending")
        if s.name != d.name and bad_name(d.name):
            say("that new name does not work on every computer")
        for up in reversed(list(Path(dst).parents)[:-1]):
            full, k = root / up, key(up.as_posix())
            if k in sources:
                say("goes into a folder that is being moved")
            if os.path.lexists(full):
                if full.is_symlink() or not full.is_dir():
                    say(f"{up} is not an ordinary folder")
                elif locked(full):
                    say(f"{up} is {locked(full)}")
                elif os.stat(full).st_dev != dev:
                    say(f"{up} is on another disk")
            else:
                if bad_name(up.name):
                    say(f"folder name {up.name!r} does not work on every computer")
                same = [n for n in new if key(n) == k]
                if same and same[0] != up.as_posix():
                    say(f"{up} and {same[0]} differ only in upper or lower case")
                elif not same:
                    new.append(up.as_posix())
        digest.update(json.dumps([src, dst, st.st_size, st.st_mtime_ns]).encode())
    for n in new:
        if key(n) in seen_to:
            problems.append(f"{n}: planned as a folder and as a moved item")
    if problems:
        raise Stop("The plan was not accepted:\n  " + "\n  ".join(dict.fromkeys(problems)))
    return root, moves, new, digest.hexdigest()[:8]


def show(root, moves, new, code):
    groups = {}
    for src, dst, why in moves:
        groups.setdefault(Path(dst).parent.as_posix(), []).append((src, dst, why))
    print(f"Plan for {root}\n{len(moves)} moves, {len(new)} new folders, 0 deletions\n")
    for folder, rows in sorted(groups.items()):
        print(f"{'(top level)' if folder == '.' else folder + '/'}")
        for src, dst, why in rows:
            new_name = f"  (renamed to {Path(dst).name})" if Path(src).name != Path(dst).name else ""
            print(f"    {src}{new_name}{'  - ' + why if why else ''}")
    print(f"\nCode: {code}")


# ---------------------------------------------------------------- moving

def rename_new(src, dst):
    """Rename, refusing if dst exists. Never falls back to copying."""
    if os.name == "nt":
        return os.rename(src, dst)
    a, b = os.fsencode(str(src)), os.fsencode(str(dst))
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        if sys.platform == "darwin":
            rc = libc.renamex_np(a, b, 4)
        else:
            rc = libc.renameat2(-100, a, -100, b, 1)
        if rc == 0:
            return
        err = ctypes.get_errno()
        if err not in (errno.ENOSYS, errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM):
            raise OSError(err, os.strerror(err), str(src), None, str(dst))
    except (AttributeError, TypeError):
        pass
    if os.path.lexists(dst):
        raise FileExistsError(errno.EEXIST, "already exists", str(dst))
    os.rename(src, dst)


class Journal:
    def __init__(self, path):
        self.f = open(path, "a", encoding="utf-8")

    def add(self, **row):
        self.f.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.f.flush()
        os.fsync(self.f.fileno())

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.f.close()


def read_journal(path):
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass  # a half-written last line after a power cut; the step before it is complete
    return rows


def sessions(root):
    store = root / STORE
    if store.is_symlink():
        raise Stop(f"{store} is a shortcut; refusing to use it.")
    return sorted(store.glob("*.jsonl")) if store.is_dir() else []


def finished(rows):
    return any(r["step"] == "undone" for r in rows)


def relocate(path, moves):
    for src, dst in moves:
        if path == src:
            return dst
        if path.startswith(src + "/"):
            return dst + path[len(src):]
    return path


def apply(plan_path, ok, progress=lambda *_: None):
    root, moves, new, code = check(plan_path)
    if ok != code:
        raise Stop("This is not the plan that was shown, or a file changed since. Run check again and show the new plan.")
    before = walk_files(root)
    past = sessions(root)
    os.makedirs(root / STORE, exist_ok=True)
    num = int(past[-1].name.split("-")[0]) + 1 if past else 1
    path = root / STORE / f"{num:04d}-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    with Journal(path) as log:
        log.add(step="start", version=1, moves=len(moves), files=len(before), when=time.strftime("%Y-%m-%d %H:%M"))
        done, failed = [], None
        try:
            for n in new:
                log.add(step="folder", path=n)
                os.mkdir(root / n)
            for src, dst, _ in moves:
                log.add(step="move", src=src, dst=dst)
                rename_new(root / src, root / dst)
                done.append((src, dst))
                progress(len(done), len(moves), src, dst)
        except OSError as e:
            failed = e
        lost = [p for p in before if not os.path.lexists(root / relocate(p, done))]
        log.add(step="end", moved=len(done), unaccounted=len(lost))
    print(f"Moved {len(done)} of {len(moves)}. Files before: {len(before)}. Accounted for after: {len(before) - len(lost)}. Deleted: 0.")
    if lost:
        print("Not where expected (changed by another program meanwhile?):\n  " + "\n  ".join(lost[:20]))
    if failed:
        raise Stop(f"Stopped early: {failed}. The moves already made can be put back with undo.")
    if lost:
        return 1
    print(f"To put everything back: undo {root}")
    return 0


# ---------------------------------------------------------------- undo

def undo_one(root, path, progress=lambda *_: None):
    with Journal(path) as log:
        return put_back(root, path, log, progress)


def put_back(root, path, log, progress):
    rows = read_journal(path)
    returned = {r["dst"] for r in rows if r["step"] == "returned"}
    moves = [(r["src"], r["dst"]) for r in rows if r["step"] == "move" and r["dst"] not in returned]
    back, stuck = 0, []
    for src, dst in reversed(moves):
        s, d = root / src, root / dst
        here, there = os.path.lexists(s), os.path.lexists(d)
        if here and not there:
            continue  # this move never happened, or was already put back by hand
        if not there:
            stuck.append(f"{dst}: no longer there (moved or removed after the tidy-up); it belonged at {src}")
        elif here:
            stuck.append(f"{dst}: left in place, because something else is now at {src}")
        else:
            try:
                missing = []
                up = s.parent
                while not up.exists():
                    missing.append(up)
                    up = up.parent
                for m in reversed(missing):
                    os.mkdir(m)
                if root not in (s.parent.resolve(), *s.parent.resolve().parents):
                    raise OSError("its old folder now points outside")
                rename_new(d, s)
                log.add(step="returned", dst=dst)
                back += 1
                progress(back, len(moves), dst, src)
            except OSError as e:
                stuck.append(f"{dst}: {e}")
    # Folders putback made and that are empty again are set aside in its record folder, not removed.
    for i, r in enumerate(reversed([r for r in rows if r["step"] == "folder"])):
        f = root / r["path"]
        if f.is_dir() and not f.is_symlink() and all(n.casefold() in JUNK for n in os.listdir(f)):
            aside = root / STORE / "empty" / path.stem
            os.makedirs(aside, exist_ok=True)
            try:
                rename_new(f, aside / f"{time.time_ns()}-{i}-{f.name}")
            except OSError:
                pass
    if not stuck:
        log.add(step="undone", when=time.strftime("%Y-%m-%d %H:%M"))
    return back, stuck


def undo(folder, everything=False, progress=lambda *_: None):
    root = open_root(folder)
    todo = [p for p in reversed(sessions(root)) if not finished(read_journal(p))]
    if not todo:
        print("Nothing to put back.")
        return 0
    for p in todo if everything else todo[:1]:
        back, stuck = undo_one(root, p, progress)
        print(f"Put back {back} items from tidy-up {p.stem.split('-')[0]}. Deleted: 0.")
        if stuck:
            print("Needs a decision:\n  " + "\n  ".join(stuck))
            return 1
    return 0


def history(folder):
    root = open_root(folder)
    for p in sessions(root):
        rows = read_journal(p)
        n = sum(r["step"] == "move" for r in rows)
        print(f"{p.stem.split('-')[0]}  {rows[0].get('when', '?') if rows else '?'}  {n} moves  {'put back' if finished(rows) else 'in place'}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="putback", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("scan"); p.add_argument("folder"); p.add_argument("--depth", type=int, default=1); p.add_argument("--duplicates", action="store_true")
    p = sub.add_parser("check"); p.add_argument("plan")
    p = sub.add_parser("apply"); p.add_argument("plan"); p.add_argument("--ok", required=True)
    p = sub.add_parser("undo"); p.add_argument("folder"); p.add_argument("--all", action="store_true")
    p = sub.add_parser("history"); p.add_argument("folder")
    a = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        if a.cmd == "scan":
            print(json.dumps(scan(a.folder, a.depth, a.duplicates), ensure_ascii=False, indent=1)); return 0
        if a.cmd == "check":
            show(*check(a.plan)); return 0
        if a.cmd == "apply":
            return apply(a.plan, a.ok)
        if a.cmd == "undo":
            return undo(a.folder, a.all)
        return history(a.folder)
    except (Stop, OSError) as e:
        print(f"putback: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
