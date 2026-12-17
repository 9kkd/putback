#!/usr/bin/env python3
"""Make a fake desktop next to the project (files, folders, launchers, games, apps) and open it in the window,
in a stand-in desktop that shows it the way the desktop would. Never touches the real desktop. Windows only.

  python tests/demo_desktop.py
"""
import os, sys
from ctypes import c_int, c_wchar_p
from pathlib import Path

HOME = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOME / "scripts"))
import app, desktop  # noqa: E402

# Fake programs (empty files) and the shortcuts on the fake desktop that lead to them, with their arguments.
PROGRAMS = {
    "Steam/steam.exe": [("Steam", "")],
    "Epic Games/Launcher/Portal/Binaries/Win64/EpicGamesLauncher.exe": [("Epic Games Launcher", "")],
    "Riot Games/Riot Client/RiotClientServices.exe": [("Riot Client", ""), ("Neon Drift", "--launch-product=neon_drift --launch-patchline=live")],
    "Battle.net/Battle.net Launcher.exe": [("Battle.net", "")],
    "Games/Moss Valley/MossValley.exe": [("Moss Valley", "")],
    "Steam/steamapps/common/Iron Harbor/IronHarbor.exe": [("Iron Harbor", "")],
    "Chat/Chat.exe": [("Chat", "")],
    "Music Player/MusicPlayer.exe": [("Music Player", "")],
    "Photo Studio/PhotoStudio.exe": [("Photo Studio", "")],
    "Code Editor/CodeEditor.exe": [("Code Editor", "")],
}
GAME_FILES = ["Games/Moss Valley/UnityPlayer.dll"]
LINKS = {"Star Racers": "steam://rungameid/480", "Sky Forge": "com.epicgames.launcher://apps/skyforge?action=launch&silent=true",
         "Video site": "https://example.com/"}
FILES = ["Homework.docx", "Budget 2026.xlsx", "notes.txt", "IMG_2231.jpg", "IMG_2232.jpg", "Resume.pdf",
         "Screenshot 2026-12-01.png", "song.mp3", "PlayerSetup.exe"]
FOLDERS = ["Trip photos", "School"]


def shortcut(path, target, args=""):
    """A Windows shortcut (.lnk), made the way Windows makes them."""
    set_path, set_args, save = desktop._method(20, c_wchar_p), desktop._method(11, c_wchar_p), desktop._method(6, c_wchar_p, c_int)
    with desktop.Shell() as shell:
        link = shell.new("ShellLink", "IShellLinkW", 0x1)
        set_path(link, str(target))
        set_args(link, args)
        save(shell.ask(link, "IPersistFile"), str(path), 1)


def make(desk):
    """desk must not exist yet. Its fake programs go in a folder beside it, so they are not on the fake desktop."""
    programs = desk.with_name(desk.name + " (programs)")
    desk.mkdir()
    for rel in [*PROGRAMS, *GAME_FILES]:
        (programs / rel).parent.mkdir(parents=True, exist_ok=True)
        (programs / rel).write_bytes(b"")
    for rel, links in PROGRAMS.items():
        for name, args in links:
            shortcut(desk / f"{name}.lnk", programs / rel, args)
    for name, url in LINKS.items():
        (desk / f"{name}.url").write_text(f"[InternetShortcut]\nURL={url}\n", encoding="utf-8")
    for name in FILES:
        (desk / name).write_text(f"fake {name}", encoding="utf-8")
    for name in FOLDERS:
        (desk / name).mkdir()
    return desk


def main():
    if os.name != "nt":
        print("The stand-in desktop needs Windows.", file=sys.stderr)
        return 2
    n = 1
    while (HOME / f"Fake desktop {n}").exists():
        n += 1
    return app.main(["--try-desktop", str(make(HOME / f"Fake desktop {n}"))])


if __name__ == "__main__":
    sys.exit(main())
