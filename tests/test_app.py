import ast, json, os, subprocess, sys, tempfile, threading, time, unittest, unittest.mock, urllib.error, urllib.request
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import app
import putback as pb

# PUTBACK_APP=dist/putback.exe runs the window tests against the built program instead of scripts/app.py.
APP = [os.environ["PUTBACK_APP"]] if os.environ.get("PUTBACK_APP") else [sys.executable, str(HERE.parent / "scripts/app.py")]


def stop(p):
    """Stop the app. putback.exe is two processes (one unpacks, one runs), so on Windows stop the whole tree."""
    if os.name == "nt" and p.poll() is None:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
    p.kill()


class T(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.addCleanup(self.t.cleanup)
        self.root = Path(self.t.name).resolve() / "Desk"; self.root.mkdir()
        for n in ("a.jpg", "b.pdf", "c.xyz", "عائلة.png"):
            (self.root / n).write_text(n, encoding="utf-8")

    def window(self, *args):
        p = subprocess.Popen([*APP, "--no-window", *args], stdout=subprocess.PIPE,
                             text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        self.addCleanup(p.stdout.close); self.addCleanup(p.wait); self.addCleanup(stop, p)
        self.base, self.token = p.stdout.readline().strip().split("/#")
        return p

    def call(self, path, body=None, **headers):
        r = urllib.request.Request(self.base + path, None if body is None else json.dumps(body).encode(), {"X-Putback": self.token, **headers})
        try:
            with urllib.request.urlopen(r, timeout=10) as a:
                return a.status, json.loads(a.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def until(self, *phases):
        for _ in range(200):
            d = self.call("/api/state")[1]
            if d["phase"] in phases:
                return d
            time.sleep(0.05)
        self.fail(f"still {d['phase']}: {d['error']}")

    def plan(self):
        """Wait for the plan screen, then fetch the plan the way the window does: once, not with every update."""
        self.until("plan"); self.assertNotIn("plan", self.call("/api/state")[1])
        return self.call("/api/plan")[1]

    def files(self):
        return {p.relative_to(self.root).as_posix(): p.read_text(encoding="utf-8") for p in self.root.rglob("*") if p.is_file() and pb.STORE not in p.parts}

    def test_app_itself_never_touches_files(self):
        banned = {"remove", "unlink", "rmdir", "rmtree", "rename", "replace", "truncate", "write_text", "write_bytes", "mkdir", "makedirs", "system"}
        for n in ast.walk(ast.parse((HERE.parent / "scripts/app.py").read_text(encoding="utf-8"))):
            if isinstance(n, ast.Attribute):
                self.assertNotIn(n.attr, banned)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
                self.assertNotEqual(n.func.id, "open")

    def test_look_move_put_back(self):
        before = self.files(); self.window(str(self.root))
        plan = self.plan()
        self.assertEqual({m["to"] for m in plan["moves"]}, {"Photos/a.jpg", "PDFs/b.pdf", "Photos/عائلة.png"})
        self.assertEqual([x["path"] for x in plan["left"]], ["c.xyz"])
        chosen = [m for m in plan["moves"] if m["from"] != "b.pdf"]
        self.call("/api/move", {"moves": chosen}); d = self.until("moved", "stopped")
        self.assertEqual((d["phase"], d["done"], len(d["events"])), ("moved", 2, 2))
        later = self.call(f"/api/state?since=1&run={d['run']}")[1]  # each reply says where its moves start
        self.assertEqual((d["from"], later["from"], later["events"]), (0, 1, d["events"][1:]))
        self.assertIn("b.pdf", self.files()); self.assertIn("Photos/a.jpg", self.files())
        self.call("/api/undo", {"folder": str(self.root)}); self.assertEqual(self.until("returned", "stopped")["phase"], "returned")
        self.assertEqual(before, self.files())

    def test_only_the_window_may_ask(self):
        self.window(str(self.root)); self.until("plan"); good = self.token
        self.token = "wrong"; self.assertEqual(self.call("/api/state")[0], 403)
        self.token = "ü"; self.assertEqual(self.call("/api/state?t=%C3%BC", **{"X-Putback": ""})[0], 403)
        self.token = good
        self.assertEqual(self.call("/api/state", Origin="https://example.com")[0], 403)
        self.assertEqual(self.call("/api/state", Host="example.com")[0], 403)
        self.assertEqual(self.call("/api/picture?p=../../etc/passwd")[0], 404)
        self.assertEqual(self.call("/api/picture?p=b.pdf")[0], 404)

    def test_refuses_what_was_not_shown_or_has_changed(self):
        self.window(str(self.root)); moves = self.plan()["moves"]; before = self.files()
        self.call("/api/move", {"moves": [{"from": "c.xyz", "to": "x/c.xyz"}]}); time.sleep(0.3)
        d = self.until("plan"); self.assertIn("not part of the plan", d["error"]); self.assertEqual(before, self.files())
        (self.root / "a.jpg").write_text("edited since", encoding="utf-8")
        self.call("/api/move", {"moves": moves}); time.sleep(0.3)
        self.assertIn("changed after the plan", self.until("plan")["error"]); self.assertTrue((self.root / "a.jpg").exists())

    def test_assistant_plan_reports_back_and_closes(self):
        plan = Path(self.t.name) / "plan.json"
        plan.write_text(json.dumps({"root": str(self.root), "moves": [{"from": "b.pdf", "to": "Bills/b.pdf", "why": "bill"}]}), encoding="utf-8")
        p = self.window("--plan", str(plan)); d = self.plan(); self.assertEqual(d["by"], "assistant")
        self.call("/api/move", {"moves": d["moves"]}); self.until("moved"); self.call("/api/close", {})
        p.wait(timeout=20)  # it ends a few seconds after the window closes, not minutes later
        self.assertIn("Moved 1 of 1", p.stdout.read())

    @unittest.skipUnless(os.name == "nt", "the offline mark is a Windows file attribute")
    def test_no_thumbnails_of_cloud_only_pictures(self):
        import ctypes
        self.assertTrue(ctypes.windll.kernel32.SetFileAttributesW(str(self.root / "a.jpg"), 0x1000))
        self.window(str(self.root)); moves = {m["from"]: m for m in self.plan()["moves"]}
        self.assertFalse(moves["a.jpg"]["picture"]); self.assertTrue(moves["عائلة.png"]["picture"])
        self.assertEqual(self.call("/api/picture?p=a.jpg")[0], 404)

    def test_stops_when_the_window_vanishes(self):
        with unittest.mock.patch.object(app, "QUIET", 2):
            job = app.Job(); server = app.Server(job); self.addCleanup(server.server_close); start = time.time()
            threading.Thread(target=server.watch, daemon=True).start(); server.serve_forever()
            self.assertLess(time.time() - start, 8)

    def test_folder_chooser_starts_the_right_program(self):
        """From Python it runs app.py again; as one program (putback.exe) it runs itself, which has no Python beside it."""
        seen = []
        run = lambda cmd, **k: seen.append(cmd) or type("R", (), {"returncode": 0, "stdout": "C:/x\n"})()
        with unittest.mock.patch.object(app.subprocess, "run", run):
            self.assertEqual(app.choose_folder(), "C:/x")
            with unittest.mock.patch.object(sys, "frozen", True, create=True), unittest.mock.patch.object(sys, "executable", "putback.exe"):
                app.choose_folder()
        self.assertEqual(seen[0][1:], [str(HERE.parent / "scripts" / "app.py"), "--choose-folder"])
        self.assertEqual(seen[1], ["putback.exe", "--choose-folder"])

    def test_suggestions_avoid_clashes(self):
        (self.root / "photos").mkdir(); (self.root / "photos/a.jpg").write_text("other", encoding="utf-8"); (self.root / "a copy.jpg").write_text("a.jpg", encoding="utf-8")
        moves, left = app.suggest(pb.scan(self.root, duplicates=True)); to = {m["from"]: m["to"] for m in moves}
        self.assertEqual(to["a.jpg"], "photos/a (2).jpg"); self.assertEqual(to["a copy.jpg"], "Duplicates to review/a copy.jpg")
        pb.check({"root": str(self.root), "moves": moves})


if __name__ == "__main__":
    unittest.main()
