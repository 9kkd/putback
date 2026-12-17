# putback

**Let AI tidy your files without risking them.** A Claude skill that only moves, never deletes, and puts everything back when you ask.

In February 2026, someone asked an AI agent to organize a desktop. It [reportedly deleted 15 years of family photos](https://incidentdatabase.ai/cite/1441/). putback is built so that tidying up cannot end that way.

```
You:    tidy my Downloads
Claude: 214 files into 6 folders, 0 deletions. Here is the plan. Go ahead?
You:    yes
Claude: Moved 214 of 214. Files before: 214. Accounted for after: 214.
You:    hmm, put it back
Claude: Put back 214 items.
```

[![Watch putback in 30 seconds](docs/video.jpg)](docs/putback.mp4)

30 seconds, with sound. The numbers in it come from a real test run with generated files.

## The app

![The putback window while it tidies a folder](docs/moving.png)

Pick a folder, read the plan, untick what should stay, and watch it happen. One button puts everything back.

- **Windows:** download [putback.exe](https://github.com/9kkd/putback/releases/latest/download/putback.exe) and double-click it. It needs no Python. It is not signed, so the first time Windows SmartScreen says it "protected your PC": choose **More info**, then **Run anyway**. With Python installed, you can instead double-click `Start on Windows.bat`.
- **Mac and Linux:** with Python 3.9 or newer, [download the code](https://github.com/9kkd/putback/archive/refs/heads/main.zip) and run `python3 scripts/app.py`.

On Windows, **Add putback to the desktop** on the start screen puts a shortcut to it on your desktop. It never replaces a file that is already there.

It works on its own, sorting by kind of file, or with Claude, which reads the names and groups files by what they are for. It opens in Edge, Chrome or Brave as its own window, or as a tab in any other browser. Nothing leaves your computer: the page is served to your own machine only, behind a one-time key.

It is light. On Windows 11, putback itself used about 20 MB of memory and almost no processor while waiting; its window, an Edge window, added about 150 MB. While files move, putback uses about half of one processor core, because each move is saved to disk before it happens. Pictures are shown small: a folder of 12-megapixel photos is not loaded at full size.

## Desktop icons (Windows)

The start screen also has **Put the desktop icons in order**. It lines up the icons on your desktop, down one column and on into the next, with no gaps: files and folders first, then game launchers (Steam, Epic, Riot, Battle.net, EA, Ubisoft and others), then games, then other apps. Only the icons change place. No file moves.

- **You see the plan first.** The group is a guess from where each shortcut leads, so you can move any icon to another group before anything changes.
- **One click puts them back.** Before it moves an icon, it writes down where every icon was and whether auto arrange was on. **Put the desktop icons back** returns each icon to its place, and turns auto arrange back on if it was on. It has to turn it off to arrange, or Windows would put the icons in its own order.
- **Tested on fake files, then on a real desktop.** On Windows 11, first in a stand-in: a window that shows a folder of fake files and shortcuts the way the desktop shows its icons. 25 icons were arranged and put back to the same pixel, and no file in the folder changed. Then on a real desktop with three screens: 65 icons arranged on the main screen, all 65 put back to the same pixel (two of them on another screen), and arranged again. One guess was wrong: Wallpaper Engine opens through Steam, so it was put with the games. Try it on fake files with `python tests/demo_desktop.py`.

## What makes it safe

- **No delete in the code.** The script has no call that deletes or overwrites a file. [A test](tests/test_putback.py) reads the source and fails if one appears.
- **You approve the exact plan.** Each plan has a code. If the plan or a file changes after you saw it, the code stops working.
- **Nothing is overwritten.** If a name is taken, it refuses.
- **It counts.** Every file is accounted for before and after.
- **It survives a crash.** Each move is written down before it happens, so undo works even if the computer dies halfway.
- **It knows what to leave alone:** software projects, photo libraries, apps, shortcuts, hidden and half-downloaded files.

## Tested

15,000 files moved and put back, byte for byte the same. Then again, with the process killed partway: 5,137 moved, all 5,137 put back, none lost. That was on Linux. On Windows 11, 3,000 files went through the same two trials with the same result, and the window's tests passed against `putback.exe` on a PATH without Python. All were generated files; run it yourself with `python3 tests/stress.py`.

## Install

**Claude Code**

```bash
git clone https://github.com/9kkd/putback ~/.claude/skills/putback
```

**Claude apps:** download [putback.zip](https://github.com/9kkd/putback/releases/latest/download/putback.zip) and upload it under Settings → Capabilities → Skills. To tidy a folder on your computer, Claude needs access to that folder.

Needs Python 3.9 or newer. No other dependencies.

## Use it from the command line

```bash
python3 scripts/putback.py scan ~/Downloads --duplicates
python3 scripts/putback.py check plan.json
python3 scripts/putback.py apply plan.json --ok CODE
python3 scripts/putback.py undo ~/Downloads
```

## Limits

- It is not a backup. Keep one.
- The script cannot delete, but the AI that runs it may have other tools. The skill tells it to use only this script; that is an instruction, not a lock.
- In a synced folder (iCloud, OneDrive, Dropbox), moves sync to your other devices. Files kept only online are never opened, so they are not downloaded: they get no preview and are not checked for duplicates.
- Undo needs the hidden `.putback` folder inside the folder you tidied.
- The desktop groups are a guess. A game started through a program putback does not know lands in Apps, and a program sold on Steam lands in Games, until you move it.

## Similar projects

This is not the first organizer with undo. [tidy-undo](https://github.com/epoko77-ai/tidy-undo) came earlier and shares the main ideas: never delete, approve the exact plan, recover after a crash. It also sorts by your own projects and renames papers, and it is made for macOS. putback is smaller: one file, no dependencies, written to run on Mac, Windows and Linux.

MIT license. Built and written with Claude. The heading font is Poppins, under the [SIL Open Font License](scripts/ui/display-font-license.txt).
