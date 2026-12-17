import ast, contextlib, errno, hashlib, io, json, os, random, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import putback as pb

def tree(root):
    """Every path with its content hash; putback's record folder left out."""
    out = {}
    for d, dirs, files in os.walk(root):
        if Path(d) == Path(root) and pb.STORE in dirs: dirs.remove(pb.STORE)
        for n in dirs: out[os.path.relpath(os.path.join(d, n), root)] = "dir"
        for n in files:
            p = Path(d, n); out[os.path.relpath(p, root)] = "link" if p.is_symlink() else hashlib.sha256(p.read_bytes()).hexdigest()
    return out

class T(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.addCleanup(self.t.cleanup)
        self.base = Path(self.t.name).resolve(); self.root = self.base / "Desk"; self.root.mkdir()
    def put(self, rel, text=None):
        p = self.root / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(rel if text is None else text, encoding="utf-8"); return p
    def plan(self, *moves, root=None):
        p = self.base / "plan.json"
        p.write_text(json.dumps({"root": str(root or self.root), "moves": [{"from": a, "to": b} for a, b in moves]}), encoding="utf-8"); return str(p)
    def run_(self, *args):
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e): rc = pb.main(list(args))
        return rc, o.getvalue(), e.getvalue()
    def go(self, *moves):
        p = self.plan(*moves); return self.run_("apply", p, "--ok", pb.check(p)[3])
    def refuse(self, word, *moves, **k):
        before = tree(self.root); rc, _, err = self.run_("check", self.plan(*moves, **k))
        self.assertEqual(rc, 2); self.assertIn(word, err); self.assertEqual(before, tree(self.root))

    def test_source_has_no_destructive_calls(self):
        code = ast.parse((HERE.parent / "scripts/putback.py").read_text(encoding="utf-8"))
        banned = {"remove", "unlink", "rmdir", "removedirs", "rmtree", "replace_file", "truncate", "system", "popen", "copy", "copy2", "copyfile", "move", "write_text", "write_bytes"}
        for n in ast.walk(code):
            if isinstance(n, (ast.Import, ast.ImportFrom)):
                names = {a.name for a in n.names} | {getattr(n, "module", "")}
                self.assertFalse(names & {"shutil", "subprocess", "send2trash"})
            if isinstance(n, ast.Attribute):
                self.assertNotIn(n.attr, banned)
                if n.attr == "replace": self.assertFalse(isinstance(n.value, ast.Name) and n.value.id == "os")
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "open" and len(n.args) > 1:
                self.assertIn(n.args[1].value, ("rb", "a"))

    def test_round_trip(self):
        self.put("a.pdf"); self.put("صورة العائلة.jpg"); self.put("old/b.txt"); before = tree(self.root)
        rc, out, err = self.go(("a.pdf", "Docs/2026/a.pdf"), ("صورة العائلة.jpg", "Photos/صورة العائلة.jpg"), ("old", "Archive/old"))
        self.assertEqual((rc, err), (0, "")); self.assertIn("Accounted for after: 3", out)
        self.assertTrue((self.root / "Archive/old/b.txt").exists())
        self.assertEqual(self.run_("undo", str(self.root))[0], 0); self.assertEqual(before, tree(self.root))
        self.assertIn("Nothing to put back", self.run_("undo", str(self.root))[1])

    def test_refusals(self):
        self.put("a.txt"); self.put("b.txt"); self.put("c.jpg"); self.put("repo/package.json"); self.put("repo/x.js"); self.put("d/in.txt")
        self.refuse("already there", ("a.txt", "b.txt"))
        self.refuse("same destination", ("a.txt", "Z/n.txt"), ("b.txt", "z/N.txt"))
        self.refuse("inside the folder", ("a.txt", "../a.txt"))
        self.refuse("inside the folder", ("a.txt", "/tmp/a.txt"))
        self.refuse("file type", ("c.jpg", "c.png"))
        self.refuse("software project", ("repo", "Code/repo"))
        self.refuse("software project", ("repo/x.js", "x.js"))
        self.refuse("software project", ("a.txt", "repo/a.txt"))
        self.refuse("not found", ("nope", "x/nope"))
        self.refuse("being moved", ("a.txt", "d/a.txt"), ("d", "e/d"))
        self.refuse("one or the other", ("d", "e/d"), ("d/in.txt", "in.txt"))
        self.refuse("every computer", ("a.txt", "aux/a.txt"))
        self.refuse("own records", ("a.txt", ".putback/a.txt"))
        self.refuse("not an ordinary folder", ("a.txt", "b.txt/a.txt"))
        self.refuse("Too broad", ("a.txt", "x/a.txt"), root=Path.home())
        self.refuse("Too broad", ("a.txt", "x/a.txt"), root="/")

    @unittest.skipIf(os.name == "nt", "symlinks need rights on Windows")
    def test_symlinks_cannot_lead_outside(self):
        out = self.base / "outside"; out.mkdir(); (out / "s.txt").write_text("s", encoding="utf-8"); self.put("a.txt"); (self.root / "ln").symlink_to(out)
        self.refuse("not an ordinary folder", ("a.txt", "ln/a.txt")); self.refuse("shortcut", ("ln/s.txt", "s.txt")); self.refuse("shortcut", ("ln", "x/ln"))

    def test_code_must_match_and_files_unchanged(self):
        self.put("a.txt"); p = self.plan(("a.txt", "x/a.txt")); code = pb.check(p)[3]
        self.assertEqual(self.run_("apply", p, "--ok", "00000000")[0], 2)
        self.put("a.txt", "edited and longer"); self.assertEqual(self.run_("apply", p, "--ok", code)[0], 2); self.assertTrue((self.root / "a.txt").exists())

    def test_stops_midway_then_undo(self):
        for n in "abcd": self.put(n + ".txt")
        before, real, calls = tree(self.root), pb.rename_new, []
        def flaky(a, b):
            calls.append(1)
            if len(calls) == 3: raise OSError(errno.EIO, "disk error")
            real(a, b)
        with mock.patch.object(pb, "rename_new", flaky): rc, out, err = self.go(*[(n + ".txt", "x/" + n + ".txt") for n in "abcd"])
        self.assertEqual(rc, 2); self.assertIn("Moved 2 of 4", out); self.assertIn("undo", err)
        self.assertEqual(self.run_("undo", str(self.root))[0], 0); self.assertEqual(before, tree(self.root))

    def test_killed_after_move_with_torn_journal(self):
        self.put("a.txt"); before = tree(self.root); self.go(("a.txt", "x/a.txt"))
        j = pb.sessions(self.root)[0]; lines = j.read_text(encoding="utf-8").splitlines(); j.write_text("\n".join(lines[:3]) + '\n{"step": "mo', encoding="utf-8")
        self.assertEqual(self.run_("undo", str(self.root))[0], 0); self.assertEqual(before, tree(self.root))

    def test_undo_never_overwrites_and_can_be_retried(self):
        self.put("a.txt", "old"); self.put("b.txt"); self.go(("a.txt", "x/a.txt"), ("b.txt", "x/b.txt")); self.put("a.txt", "new one")
        rc, out, _ = self.run_("undo", str(self.root)); self.assertEqual(rc, 1); self.assertIn("something else is now at a.txt", out)
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "new one"); self.assertEqual((self.root / "x/a.txt").read_text(encoding="utf-8"), "old"); self.assertTrue((self.root / "b.txt").exists())
        os.rename(self.root / "a.txt", self.root / "a new.txt"); self.assertEqual(self.run_("undo", str(self.root))[0], 0); self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "old")

    def test_undo_keeps_edits_and_new_files(self):
        self.put("a.txt"); self.go(("a.txt", "x/a.txt")); self.put("x/a.txt", "edited later"); self.put("x/mine.txt", "added later")
        self.assertEqual(self.run_("undo", str(self.root))[0], 0)
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "edited later"); self.assertEqual((self.root / "x/mine.txt").read_text(encoding="utf-8"), "added later")

    def test_two_sessions_undo_all(self):
        self.put("a.txt"); self.put("b.txt"); before = tree(self.root); self.go(("a.txt", "x/a.txt")); self.go(("x/a.txt", "y/a.txt"), ("b.txt", "x/b.txt"))
        self.assertEqual(self.run_("undo", str(self.root), "--all")[0], 0); self.assertEqual(before, tree(self.root))
        self.assertEqual(self.run_("history", str(self.root))[1].count("put back"), 2)

    def test_rename_refuses_existing_with_and_without_kernel_help(self):
        a, b = self.put("a"), self.put("b")
        with self.assertRaises(OSError): pb.rename_new(a, b)
        with mock.patch.object(pb.ctypes, "CDLL", side_effect=AttributeError):
            with self.assertRaises(OSError): pb.rename_new(a, b)
            pb.rename_new(a, self.root / "c")
        self.assertEqual(b.read_text(encoding="utf-8"), "b")

    def test_scan(self):
        self.put("a.jpg", "same"); self.put("a (1).jpg", "same"); self.put("part.sldasm"); self.put("film.mp4.part"); self.put(".hidden"); self.put("repo/go.mod")
        rc, out, _ = self.run_("scan", str(self.root), "--duplicates"); d = json.loads(out); self.assertEqual(rc, 0)
        self.assertEqual(d["identical_files"], [["a (1).jpg", "a.jpg"]]); self.assertEqual({x["path"] for x in d["leave_alone"]}, {"film.mp4.part", ".hidden", "repo"})
        self.assertTrue(next(x for x in d["items"] if x["path"] == "part.sldasm")["linked"])

    def test_cloud_only_files_are_never_read(self):
        """OneDrive, iCloud and Dropbox can keep a file only online; reading it makes it download."""
        st = lambda **k: type("St", (), {"st_size": 5, **k})()
        self.assertTrue(pb.cloud_only(st(st_file_attributes=0x400000))); self.assertTrue(pb.cloud_only(st(st_blocks=0)))
        self.assertFalse(pb.cloud_only(st(st_file_attributes=0x20, st_blocks=8)))
        if os.name != "nt": return
        import ctypes
        self.put("a.jpg", "same"); far = self.put("b.jpg", "same")
        self.assertTrue(ctypes.windll.kernel32.SetFileAttributesW(str(far), 0x1000))  # what Windows shows as "offline"
        d = pb.scan(self.root, duplicates=True); self.assertEqual(d["identical_files"], [])
        self.assertTrue(next(x for x in d["items"] if x["path"] == "b.jpg")["cloud_only"])

    def test_random_plans_always_come_back(self):
        rnd = random.Random(7)
        for n in range(60): self.put("/".join(rnd.choice("pqrs") * 2 for _ in range(rnd.randint(0, 3))) + f"/f{n}.txt".lstrip("/") if rnd.random() < .6 else f"f{n}.txt")
        before, ran = tree(self.root), 0
        for i in range(150):
            paths = [p for p in tree(self.root)]
            moves = [(p, f"{rnd.choice(['A','B','A/B','C/D'])}/{i}-{j}{Path(p).suffix}") for j, p in enumerate(rnd.sample(paths, min(len(paths), rnd.randint(1, 6))))]
            p = self.plan(*moves)
            try: code = pb.check(p)[3]
            except pb.Stop: continue
            self.assertEqual(self.run_("apply", p, "--ok", code)[0], 0); ran += 1
            self.assertEqual(sorted(v for v in tree(self.root).values() if v != "dir"), sorted(v for v in before.values() if v != "dir"))
        self.assertGreater(ran, 30); self.assertEqual(self.run_("undo", str(self.root), "--all")[0], 0); self.assertEqual(before, tree(self.root))

    def test_photos_and_photos(self):
        """The mix-up behind a real loss: 'Photos' and 'photos' taken for two folders on a disk where they are one."""
        self.put("Photos/a.jpg")
        self.refuse("upper or lower case", ("Photos/a.jpg", "photos/a.jpg"))
        self.refuse("upper or lower case", ("Photos", "photos"))
        self.refuse("same item", ("Photos", "Pictures/A"), ("photos", "Pictures/B"))

if __name__ == "__main__": unittest.main()
