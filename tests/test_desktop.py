"""Arranging desktop icons: which group each icon goes in, where it goes, the record that puts it back, and, on
Windows, the real thing in a stand-in desktop of fake files (never the real desktop).
PUTBACK_TRY_AT=x,y opens the stand-in desktops there, say on a screen nobody is using."""
import ast, concurrent.futures, os, subprocess, sys, tempfile, time, unittest, unittest.mock, urllib.error, urllib.parse, urllib.request
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE))
import desktop as d
import putback as pb

FILES, LAUNCHERS, GAMES, APPS = d.GROUPS
P = "C:\\Program Files\\"
TINY = P + "Tiny Game\\tiny.exe"  # a game known only by the engine file beside it


def group(key, **more):
    beside = lambda p: p.casefold() == (P + "Tiny Game\\unityplayer.dll").casefold()
    return d.sort_into({"key": key, "name": Path(key.replace("\\", "/")).stem, **more}, exists=beside)[0]


class Groups(unittest.TestCase):
    def test_source_changes_no_file(self):
        banned = {"remove", "unlink", "rmdir", "removedirs", "rmtree", "rename", "renames", "truncate", "system", "popen",
                  "copy2", "copyfile", "copytree", "move", "write_text", "write_bytes"}
        windows = {"DeleteFileW", "MoveFileW", "MoveFileExW", "CopyFileW", "CopyFileExW", "ReplaceFileW", "RemoveDirectoryW", "SHFileOperationW"}
        for n in ast.walk(ast.parse((HERE.parent / "scripts/desktop.py").read_text(encoding="utf-8"))):
            if isinstance(n, (ast.Import, ast.ImportFrom)):
                self.assertFalse(({a.name for a in n.names} | {getattr(n, "module", "")}) & {"shutil", "subprocess"})
            if isinstance(n, ast.Attribute):
                self.assertNotIn(n.attr, banned)
                self.assertFalse(n.attr == "replace" and isinstance(n.value, ast.Name) and n.value.id == "os")
            if isinstance(n, ast.Constant):
                self.assertNotIn(n.value, windows)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "open":
                self.assertEqual([a.value for a in n.args[1:2]], ["rb"])

    def test_launchers_games_apps_files(self):
        lnk = lambda target, args="": group("C:\\Desk\\x.lnk", target=target, args=args)
        self.assertEqual(lnk(P + "Steam\\steam.exe"), LAUNCHERS)
        self.assertEqual(lnk(P + "Steam\\steam.exe", "-applaunch 570"), GAMES)
        self.assertEqual(lnk(P + "Riot Games\\Riot Client\\RiotClientServices.exe"), LAUNCHERS)
        self.assertEqual(lnk(P + "Riot Games\\Riot Client\\RiotClientServices.exe", "--launch-product=valorant"), GAMES)
        self.assertEqual(lnk(P + "Rockstar Games\\Launcher\\Launcher.exe"), LAUNCHERS)
        self.assertEqual(lnk(P + "Rockstar Games\\Some Game\\PlayGame.exe"), GAMES)
        self.assertEqual(lnk("D:\\SteamLibrary\\steamapps\\common\\Game\\game.exe"), GAMES)
        self.assertEqual(lnk("D:\\Games\\Moss\\Moss.exe"), GAMES)
        self.assertEqual(lnk(P + "Studio\\Thing\\Binaries\\Win64\\Thing-Win64-Shipping.exe"), GAMES)
        self.assertEqual(lnk(TINY), GAMES)
        self.assertEqual(lnk(P + "Chat\\Chat.exe"), APPS)
        self.assertEqual(lnk("C:\\Users\\me\\Documents\\Taxes.pdf"), FILES)
        self.assertEqual(lnk("C:\\Users\\me\\Documents"), FILES)
        url = lambda u: group("C:\\Desk\\x.url", url=u)
        self.assertEqual(url("steam://rungameid/480"), GAMES)
        self.assertEqual(url("com.epicgames.launcher://apps/fn?action=launch&silent=true"), GAMES)
        self.assertEqual(url("steam://open/games"), LAUNCHERS)
        self.assertEqual(url("https://example.com/"), FILES)
        self.assertEqual(group("C:\\Desk\\Xbox.lnk", app="Microsoft.GamingApp_8wekyb3d8bbwe!Microsoft.Xbox.App"), LAUNCHERS)
        self.assertEqual(group("C:\\Desk\\Mail.lnk", app="microsoft.windowscommunicationsapps!mail"), APPS)
        self.assertEqual(group("C:\\Desk\\Steam.lnk", unread=True), LAUNCHERS)  # cannot be read: known by its name
        self.assertEqual(group("C:\\Desk\\PlayerSetup.exe"), FILES)
        self.assertEqual(group("C:\\Desk\\Tool.exe"), APPS)
        self.assertEqual(group("::{645FF040-5081-101B-9F08-00AA002F954E}", system=True), FILES)
        self.assertEqual(group("C:\\Desk\\Trip", folder=True), FILES)
        self.assertEqual(group("C:\\Desk\\notes.txt"), FILES)

    def test_order_within_groups(self):
        icons = [{"key": f"C:\\D\\{n}", "name": n} for n in ("IMG_10.jpg", "IMG_9.jpg", "b.txt")]
        icons += [{"key": "C:\\D\\Zoo", "name": "Zoo", "folder": True}, {"key": "::{bin}", "name": "Recycle Bin", "system": True}]
        rows = d.make_plan(icons)[0]["icons"]
        self.assertEqual([r["name"] for r in rows], ["Recycle Bin", "Zoo", "b.txt", "IMG_9.jpg", "IMG_10.jpg"])
        self.assertEqual([r["order"] for r in rows], [0, 1, 2, 3, 4])

    def test_layout(self):
        area, step = (0, 0, 400, 302), (75, 100)  # columns of 3
        spots = d.layout([["a", "b", "c", "d"], ["e"], [], ["f"]], area, step, (13, 2))  # one after another, no gap
        self.assertEqual(spots, {"a": (13, 2), "b": (13, 102), "c": (13, 202), "d": (88, 2), "e": (88, 102), "f": (88, 202)})
        many = d.layout([list("abcdefg"), list("hijkl"), list("mn")], area, step)
        self.assertEqual((many["h"], many["n"]), ((150, 100), (300, 100)))
        icons = [{"x": 13 + 75 * c, "y": 2 + 100 * r} for c in range(3) for r in range(2)] + [{"x": 50, "y": 70}]
        self.assertEqual(d.grid(icons, area, step), (13, 2))

    def test_record_is_new_each_time_and_knows_when_it_is_done(self):
        with tempfile.TemporaryDirectory() as t, unittest.mock.patch.dict(os.environ, {"PUTBACK_HOME": t}):
            first = d.write_down("desktop", 5, [{"key": "C:\\a", "x": 1, "y": 2}])
            second = d.write_down("try:x", 0, [])
            self.assertEqual((first.name[:4], second.name[:4]), ("0001", "0002"))
            self.assertEqual([p for p, _ in d.waiting("desktop")], [first])
            self.assertEqual(pb.read_journal(first)[0]["icons"], [["C:\\a", 1, 2]])
            with pb.Journal(first) as log:
                log.add(step="undone")
            self.assertEqual(d.waiting("desktop"), [])

    def test_png(self):
        data = d.png(2, 1, bytes([255, 0, 0, 255, 0, 0, 0, 0]))  # one blue pixel, one clear one
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertIn(b"IHDR\x00\x00\x00\x02\x00\x00\x00\x01", data)


@unittest.skipUnless(os.name == "nt", "the desktop's icons are Windows only")
class StandIn(unittest.TestCase):
    """The real steps, in a stand-in desktop showing fake files and shortcuts."""

    def setUp(self):
        import demo_desktop
        self.t = tempfile.TemporaryDirectory(); self.addCleanup(self.t.cleanup)
        self.desk = demo_desktop.make(Path(self.t.name) / "Desk")
        patch = unittest.mock.patch.dict(os.environ, {"PUTBACK_HOME": str(Path(self.t.name) / "home")}); patch.start(); self.addCleanup(patch.stop)

    def open(self, **how):
        s = d.StandIn(self.desk, **how); self.addCleanup(s.close)
        return s

    def places(self, s):
        return {Path(i["key"]).stem: (i["x"], i["y"]) for i in s.run(s._view_icons)}

    def test_arrange_and_put_back(self):
        files = sorted(p.name for p in self.desk.iterdir())
        s = self.open()
        plan = d.plan(s)
        names = {g["name"]: [Path(i["key"]).stem for i in g["icons"]] for g in plan["groups"]}
        self.assertEqual(names[LAUNCHERS], ["Battle.net", "Epic Games Launcher", "Riot Client", "Steam"])
        self.assertEqual(names[GAMES], ["Iron Harbor", "Moss Valley", "Neon Drift", "Sky Forge", "Star Racers"])
        self.assertEqual(names[APPS], ["Chat", "Code Editor", "Music Player", "Photo Studio"])
        self.assertEqual(names[FILES][:2], ["School", "Trip photos"])
        self.assertIn("PlayerSetup", names[FILES])
        before = self.places(s)
        keys = [[i["key"] for i in g["icons"]] for g in plan["groups"]]
        player = next(k for k in keys[0] if Path(k).stem == "PlayerSetup")
        keys[0].remove(player); keys[3].insert(0, player)  # the person moved it to Apps; it takes its place by name
        self.assertEqual(d.arrange(keys, s), len(before))
        after = self.places(s)
        order = sorted(after, key=after.get)  # down each column, then the next one
        rest = [n for n in names[FILES] if n != "PlayerSetup"]
        self.assertEqual(order, rest + names[LAUNCHERS] + names[GAMES] + names[APPS] + ["PlayerSetup"])  # by name, no gaps
        step_y = min(b[1] - a[1] for a, b in zip(map(after.get, order), map(after.get, order[1:])) if a[0] == b[0])
        self.assertTrue(all(b[1] - a[1] == step_y or b[0] > a[0] for a, b in zip(map(after.get, order), map(after.get, order[1:]))))
        self.assertTrue(d.plan(s)["waiting"])
        self.assertEqual(d.undo(s), len(before))
        self.assertEqual(self.places(s), before)
        self.assertEqual(d.undo(s), 0)
        self.assertEqual(sorted(p.name for p in self.desk.iterdir()), files)  # not one file moved, added or taken away

    def test_auto_arrange_comes_back(self):
        s = self.open(messy=False)
        d._with_view(s, lambda v: v.set_flags(d.AUTO, d.AUTO))
        self.assertTrue(d.plan(s)["auto"])
        d.arrange(None, s)
        self.assertFalse(d.plan(s)["auto"])
        d.undo(s)
        self.assertTrue(d.plan(s)["auto"])

    def test_shortcut_to_the_window(self):
        path, made = d.add_shortcut(str(self.desk))
        self.assertTrue(made)
        self.assertEqual(Path(path), self.desk / "putback.lnk")
        with d.Shell() as shell:
            link = shell.shortcut(path)
        target, args = d.program()[:2]
        self.assertEqual((os.path.normcase(link["target"]), link["args"]), (os.path.normcase(target), args))
        self.assertTrue(os.path.isfile(link["target"]))
        made_first = Path(path).read_bytes()
        self.assertEqual(d.add_shortcut(str(self.desk)), (path, False))  # a second time: nothing is written over
        self.assertEqual(Path(path).read_bytes(), made_first)
        mine = Path(self.t.name) / "mine"; mine.mkdir(); (mine / "putback.lnk").write_bytes(b"a file of the person's own")
        self.assertFalse(d.add_shortcut(str(mine))[1])
        self.assertEqual((mine / "putback.lnk").read_bytes(), b"a file of the person's own")

    def test_through_the_window(self):
        import test_app
        p = subprocess.Popen([*test_app.APP, "--no-window", "--try-desktop", str(self.desk)], stdout=subprocess.PIPE, text=True,
                             encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        self.addCleanup(p.stdout.close); self.addCleanup(p.wait); self.addCleanup(test_app.stop, p)
        w = test_app.T("call"); w.base, w.token = p.stdout.readline().strip().split("/#")

        def raw(path):
            try:
                with urllib.request.urlopen(urllib.request.Request(w.base + path, None, {"X-Putback": w.token}), timeout=10) as a:
                    return a.status, a.read()
            except urllib.error.HTTPError as e:
                with e:
                    return e.code, b""

        self.assertTrue(w.call("/api/home")[1]["desktop"]["can"])
        w.call("/api/desk/look", {}); w.until("desk")
        groups = w.call("/api/desk/plan")[1]["groups"]
        every = [i["key"] for g in groups for i in g["icons"]]
        with concurrent.futures.ThreadPoolExecutor(len(every)) as pool:  # all at once, as the window asks for them
            icons = list(pool.map(lambda k: raw("/api/desk/icon?k=" + urllib.parse.quote(k)), every))
        self.assertEqual([(s, b[:4]) for s, b in icons], [(200, b"\x89PNG")] * len(every))
        self.assertEqual(raw("/api/desk/icon?k=" + urllib.parse.quote("C:\\Windows\\notepad.exe"))[0], 404)  # only icons on screen
        w.call("/api/desk/arrange", {"groups": [["C:\\not\\shown.lnk"], [], [], []]}); time.sleep(0.3)
        self.assertIn("not the plan on screen", w.until("desk")["error"])
        w.call("/api/desk/arrange", {"groups": [[i["key"] for i in g["icons"]] for g in groups]})
        done = w.until("arranged", "desk")
        self.assertEqual((done["phase"], done["done"]), ("arranged", sum(len(g["icons"]) for g in groups)))
        self.assertTrue(w.call("/api/home")[1]["desktop"]["undo"])
        w.call("/api/desk/undo", {}); self.assertEqual(w.until("desk-returned", "home")["phase"], "desk-returned")
        self.assertFalse(w.call("/api/home")[1]["desktop"]["undo"])
        self.assertTrue(w.call("/api/home")[1]["desktop"]["add"])  # in the stand-in, its folder is the desktop
        self.assertEqual(w.call("/api/shortcut", {})[1]["made"], True)
        self.assertTrue((self.desk / "putback.lnk").is_file())
        self.assertFalse(w.call("/api/home")[1]["desktop"]["add"])
        self.assertEqual(w.call("/api/shortcut", {})[1]["made"], False)


if __name__ == "__main__":
    unittest.main()
