# putback

A tool and Claude skill that tidies folders by moving files only. It never deletes, the person approves the exact
plan, and one command puts everything back.

## Map

- `scripts/putback.py` is the engine: scan, check, apply, undo, history. Standard library only.
- `scripts/app.py` is the window: a local server on 127.0.0.1 plus `scripts/ui/` (plain HTML, CSS, JS, no build step).
- `putback.pyw`, `Start on Windows.bat` start the window without a console.
- `SKILL.md` is what Claude follows when someone installs the skill. `README.md` is for people.
- `tests/`: `python -m unittest discover tests` and `python tests/stress.py 3000`.
  `tests/demo.py` (or `Try it with fake files.bat`) makes a messy folder of fake files and opens it in the window.
  `PUTBACK_APP=dist/putback.exe` runs the window tests against the built program.
- `.github/workflows/test.yml` runs the tests on Windows, Mac and Linux. `build.yml` makes the two downloads:
  `putback.exe` (PyInstaller, from `scripts/app.py`, never from `putback.pyw`: Windows imports a `.pyw` as module
  `putback`), tested against the window tests, and `putback.zip` (the skill). A `v*` tag puts both into a draft
  release with `packaging/release-notes.md`; only the owner publishes it. `packaging/putback.ico` is
  `scripts/ui/icon.svg` as an icon, `packaging/version.py` writes the name and version Windows shows for the exe.
- The window must stay light. The state it asks for every moment carries no plan, pictures are shrunk once to the
  size shown, and timers run only while something moves.

## Rules that must hold

1. No call in `scripts/` may delete, overwrite, or copy-and-drop a user's file. Two tests read the source and check it.
   Never loosen those tests to make a change pass.
2. Only `putback.py` changes files. The app goes through `check` and `apply`.
3. Every move is written to the journal, with fsync, before it happens. Undo must work after a kill at any point.
4. The app accepts only moves that were on screen, and refuses a file that changed since.
5. The local server checks Host, Origin and the key on every `/api` call. File names reach the page as text, never as HTML.
6. No dependencies at run time. Python 3.9 or newer. Open text files with `encoding="utf-8"`.
7. Run all tests before each commit. Claims in the README must match a run that really happened.

## Working on it

- All public text is English, plain and short. No hype, and the limits stay visible.
- This project is published under the GitHub name `9kkd` only. Do not put any real name, school, city, email or
  local path in files, commits or screenshots. Commit as `9kkd <367974489+9kkd@users.noreply.github.com>`.
- Never try the tool on the owner's real folders without asking. Make a folder of fake files.
- Publishing (creating the repository, pushing, releasing, posting) needs the owner's yes each time.

## Where it stands

Public at github.com/9kkd/putback. Works: engine, skill, window, `putback.exe`. Tested on Linux, and on Windows 11
with Python 3.12: all tests, the window in a real Edge window (start-up, folder chooser, closing), online-only files
marked as OneDrive marks them, and `putback.exe` with no Python on the PATH. On GitHub, `build` passed and `test`
passed on Windows and Linux; the Mac jobs never got a runner (GitHub capacity), so Mac is still untested. Tag
`v0.1.0` made a draft release with both downloads; the owner publishes it. The owner ran `putback.exe` on their own
Downloads and OneDrive folders: every move in the journals is accounted for. `docs/putback.mp4` is the launch video,
made smaller for the repository.

Next, in this order:

1. Arranging the desktop, the owner's idea. Start it when the owner says so. A button that orders the desktop icons
   in groups: files together, then launchers (Steam, Epic, Riot, Rockstar, EA and the like), then games, then other
   apps. It sets icon positions only and moves no file. It saves the old positions (and the auto-arrange setting)
   first, and one click puts them back. The plan is shown first and the person can move an icon to another group,
   because the grouping is a guess from each shortcut's target. Windows first. Try it in an Explorer window on a
   folder of fake files and shortcuts; touch the real desktop only after the owner says yes.
2. Mac tests running in CI, then a Mac app (`.app`).
3. Sorting photos by the date they were taken (EXIF), and finding near-identical photos. Suggest only, never decide.
