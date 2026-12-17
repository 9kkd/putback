#!/usr/bin/env python3
"""putback for desktop icons: put them in groups, files first, then game launchers, then games, then other apps.

Windows only, standard library only. It moves, renames and changes no file: it changes only where icons sit,
after writing down where each one was, so one step puts every icon back. tests/test_desktop.py checks the source.

  desktop.py plan              the groups it would make (JSON)
  desktop.py arrange [PLAN]    arrange the icons; PLAN is the JSON from plan, perhaps with icons moved between groups
  desktop.py undo              put every icon back where it was before

To try it on fake files, StandIn shows a folder in a window of its own, the way the desktop shows its icons
(app.py --try-desktop FOLDER, or tests/demo_desktop.py).
"""
import argparse, collections, ctypes, json, ntpath, os, queue, random, re, struct, sys, threading, time, zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import putback as pb  # noqa: E402

FILES, LAUNCHERS, GAMES, APPS = GROUPS = ("Files and folders", "Launchers", "Games", "Apps")

# Game stores and launchers, by the file name of their program.
LAUNCHER = {"steam.exe": "Steam", "epicgameslauncher.exe": "Epic Games", "riotclientservices.exe": "Riot Client",
            "battle.net.exe": "Battle.net", "battle.net launcher.exe": "Battle.net", "eadesktop.exe": "the EA app",
            "ealauncher.exe": "the EA app", "origin.exe": "Origin", "ubisoftconnect.exe": "Ubisoft Connect",
            "upc.exe": "Ubisoft Connect", "uplay.exe": "Ubisoft Connect", "galaxyclient.exe": "GOG Galaxy",
            "amazon games.exe": "Amazon Games", "amazongames.exe": "Amazon Games", "itch.exe": "itch",
            "heroic.exe": "Heroic", "playnite.desktopapp.exe": "Playnite", "playnite.fullscreenapp.exe": "Playnite"}
# The same, by the name on the icon, for shortcuts that cannot be read.
LAUNCHER_NAMES = {"steam", "epic games launcher", "riot client", "battle.net", "ea", "ea app", "origin", "ubisoft connect",
                  "gog galaxy", "rockstar games launcher", "xbox", "amazon games", "itch", "playnite", "heroic games launcher"}
# A launcher's shortcut with one of these starts a game, not the launcher.
GAME_ARGS = re.compile(r"--launch-product|-applaunch|rungameid|/gameid|--exec=\W*launch|-launchtitle", re.I)
GAME_URL = re.compile(r"(steam://(rungameid|run|launch)/|com\.epicgames\.launcher://apps/|uplay://launch/|origin2?://(game/)?launch|"
                      r"link2ea://launchgame/|battlenet://|goggalaxy://opengameview/|heroic://launch|itch://(games|caves)/|"
                      r"amazon-games://play/|riotclient://)", re.I)
LAUNCHER_URL = re.compile(r"(steam|com\.epicgames\.launcher|uplay|origin2?|link2ea|battlenet|goggalaxy|heroic|itch|amazon-games)://", re.I)
# Folders games are installed in, and files that come with games.
GAME_DIRS = {"steamapps", "epic games", "riot games", "gog games", "origin games", "ea games", "rockstar games", "xboxgames",
             "ubisoft game launcher", "games"}
GAME_FILES = ("steam_api.dll", "steam_api64.dll", "unityplayer.dll", "gameassembly.dll", "eossdk-win64-shipping.dll",
              "bink2w64.dll", "binkw64.dll", "fmod.dll", "fmodstudio.dll")
PROGRAMS = (".exe", ".bat", ".cmd", ".com", ".msc", ".ps1", ".vbs", ".appref-ms")


# ---------------------------------------------------------------- which group (no Windows needed, so tested everywhere)

def launcher(program):
    p = program.casefold().replace("/", "\\")
    exe = ntpath.basename(p)
    if exe in LAUNCHER:
        return LAUNCHER[exe]
    if exe in ("launcher.exe", "launcherpatcher.exe") and "\\rockstar games\\launcher\\" in p:
        return "Rockstar Games"
    return None


def looks_like_game(program, exists=os.path.exists):
    parts = program.casefold().replace("/", "\\").split("\\")
    if GAME_DIRS & set(parts[:-1]) or parts[-1].endswith("-shipping.exe"):
        return True
    folder = ntpath.dirname(program)
    return bool(folder) and any(exists(ntpath.join(folder, f)) for f in GAME_FILES)


def sort_into(icon, exists=os.path.exists):
    """The group an icon belongs in, and why. A guess from what it is and where a shortcut leads: the person can change it."""
    ext = ntpath.splitext(icon["key"])[1].casefold()
    name = icon.get("name", "").casefold()
    target, args, url, app = (icon.get(k, "") for k in ("target", "args", "url", "app"))
    if icon.get("system"):
        return FILES, "part of Windows"
    if icon.get("folder"):
        return FILES, "a folder"
    if ext == ".url":
        if GAME_URL.match(url):
            return GAMES, "opens a game in its launcher"
        if LAUNCHER_URL.match(url):
            return LAUNCHERS, "opens a game launcher"
        return FILES, "a link to a website" if url.casefold().startswith(("http:", "https:")) else "a link"
    if ext == ".lnk" and not target:
        if app.casefold().startswith(("microsoft.gamingapp", "microsoft.xboxapp")) or name in LAUNCHER_NAMES:
            return LAUNCHERS, "a game launcher"
        return APPS, "an app" if app else ("a shortcut that could not be read" if icon.get("unread") else "a shortcut")
    if ext == ".lnk" and not target.casefold().endswith(PROGRAMS):
        return FILES, "a shortcut to a file or folder"
    program = target if ext == ".lnk" else icon["key"]
    if ext == ".lnk" or ext in PROGRAMS:
        who = launcher(program)
        if who:
            return (GAMES, f"starts a game through {who}") if GAME_ARGS.search(args) else (LAUNCHERS, "a game launcher")
        if looks_like_game(program, exists):
            return GAMES, "a game"
        if ext == ".exe" and re.search(r"setup|install", name):
            return FILES, "an installer"
        return APPS, "a program"
    return FILES, "a file"


def natural(text):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", text.casefold())]


def rank(icon):
    """The order within a group: Windows' own icons, then folders, then the rest by name."""
    return not icon.get("system"), not icon.get("folder"), natural(icon.get("name") or icon["key"])


def make_plan(icons, exists=os.path.exists):
    groups = {g: [] for g in GROUPS}
    for n, i in enumerate(sorted(icons, key=rank)):  # n: its place in any group, so a moved icon is shown where it will go
        group, why = sort_into(i, exists)
        groups[group].append({"key": i["key"], "name": i.get("name") or ntpath.basename(i["key"]), "why": why, "order": n})
    return [{"name": g, "icons": rows} for g, rows in groups.items()]


def grid(icons, area, step):
    """Where the grid of cells starts: the offset most icons share, so arranged icons line up with Windows' own grid."""
    left, top = area[:2]
    dx, dy = max(1, step[0]), max(1, step[1])
    common = lambda values: min(collections.Counter(values).most_common(), key=lambda kv: (-kv[1], kv[0]))[0] if values else 0
    return common([(i["x"] - left) % dx for i in icons]), common([(i["y"] - top) % dy for i in icons])


def layout(groups, area, step, offset=(0, 0)):
    """Where each icon goes, as Windows fills a desktop: down a column, then the next one to the right.
    The groups follow one another with no gap between them."""
    dx, dy = max(1, step[0]), max(1, step[1])
    left, top, bottom = area[0] + offset[0], area[1] + offset[1], area[3]
    rows = max(1, (bottom - top) // dy)
    keys = [k for g in groups for k in g]
    return {k: (left + n // rows * dx, top + n % rows * dy) for n, k in enumerate(keys)}


# ---------------------------------------------------------------- the record of where icons were

def store():
    base = os.environ.get("PUTBACK_HOME") or os.path.join(os.environ.get("LOCALAPPDATA") or str(Path.home()), "putback")
    return Path(base) / "desktop"


def records(view_id):
    d = store()
    rows = [(p, pb.read_journal(p)) for p in sorted(d.glob("*.jsonl"))] if d.is_dir() else []
    return [(p, r) for p, r in rows if r and r[0].get("view") == view_id]


def waiting(view_id):
    """Arrangements not put back yet, oldest first."""
    return [(p, r) for p, r in records(view_id) if not pb.finished(r)]


def write_down(view_id, flags, icons):
    """The places of all icons, on disk and flushed, before any icon is moved."""
    d = store()
    os.makedirs(d, exist_ok=True)
    past = sorted(d.glob("*.jsonl"))
    num = int(past[-1].name.split("-")[0]) + 1 if past else 1
    path = d / f"{num:04d}-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    with pb.Journal(path) as log:
        log.add(step="start", version=1, view=view_id, flags=flags, when=time.strftime("%Y-%m-%d %H:%M"),
                icons=[[i["key"], i["x"], i["y"]] for i in icons])
    return path


# ---------------------------------------------------------------- Windows: the shell's own view of the icons

AUTO, GRID = 0x1, 0x4  # the view's "auto arrange icons" and "align icons to grid"

if os.name == "nt":
    from ctypes import POINTER, byref, c_int, c_long, c_uint, c_ulong, c_void_p, c_wchar_p, wintypes as W

    class GUID(ctypes.Structure):
        _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]

    class VARIANT(ctypes.Structure):  # only the parts used here: a number, or nothing
        _fields_ = [("vt", ctypes.c_ushort), ("r", ctypes.c_ushort * 3), ("value", ctypes.c_longlong)] + (
            [("more", c_void_p)] if ctypes.sizeof(c_void_p) == 8 else [])

    class POINT(ctypes.Structure):
        _fields_ = [("x", c_long), ("y", c_long)]

    class SIZE(ctypes.Structure):
        _fields_ = [("cx", c_long), ("cy", c_long)]

    class STRRET(ctypes.Structure):
        class U(ctypes.Union):
            _fields_ = [("p", c_void_p), ("offset", c_uint), ("text", ctypes.c_char * 260)]
        _fields_ = [("type", c_uint), ("u", U)]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("width", c_long), ("height", c_long), ("planes", ctypes.c_uint16),
                    ("bits", ctypes.c_uint16), ("compression", ctypes.c_uint32), ("image", ctypes.c_uint32),
                    ("xppm", c_long), ("yppm", c_long), ("used", ctypes.c_uint32), ("important", ctypes.c_uint32)]

    class BITMAP(ctypes.Structure):
        _fields_ = [("type", c_long), ("width", c_long), ("height", c_long), ("stride", c_long),
                    ("planes", ctypes.c_uint16), ("bits", ctypes.c_uint16), ("data", c_void_p)]

    def _api(dll, name, res, *args):
        f = getattr(ctypes.WinDLL(dll), name)
        f.restype, f.argtypes = res, args
        return f

    HR = ctypes.HRESULT  # a failing call raises OSError
    CoInitializeEx = _api("ole32", "CoInitializeEx", c_long, c_void_p, W.DWORD)
    CoUninitialize = _api("ole32", "CoUninitialize", None)
    CoCreateInstance = _api("ole32", "CoCreateInstance", HR, POINTER(GUID), c_void_p, W.DWORD, POINTER(GUID), POINTER(c_void_p))
    CoTaskMemFree = _api("ole32", "CoTaskMemFree", None, c_void_p)
    CLSIDFromString = _api("ole32", "CLSIDFromString", HR, c_wchar_p, POINTER(GUID))
    SHGetPathFromIDListW = _api("shell32", "SHGetPathFromIDListW", W.BOOL, c_void_p, c_wchar_p)
    SHGetNameFromIDList = _api("shell32", "SHGetNameFromIDList", HR, c_void_p, c_int, POINTER(c_void_p))
    SHGetKnownFolderPath = _api("shell32", "SHGetKnownFolderPath", HR, POINTER(GUID), W.DWORD, W.HANDLE, POINTER(c_void_p))
    SHCreateItemFromParsingName = _api("shell32", "SHCreateItemFromParsingName", HR, c_wchar_p, c_void_p, POINTER(GUID), POINTER(c_void_p))
    StrRetToBufW = _api("shlwapi", "StrRetToBufW", HR, POINTER(STRRET), c_void_p, c_wchar_p, c_uint)
    GetClientRect = _api("user32", "GetClientRect", W.BOOL, W.HWND, POINTER(W.RECT))
    MapWindowPoints = _api("user32", "MapWindowPoints", c_int, W.HWND, W.HWND, POINTER(W.RECT), c_uint)
    SystemParametersInfoW = _api("user32", "SystemParametersInfoW", W.BOOL, c_uint, c_uint, c_void_p, c_uint)
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, W.HWND, c_uint, W.WPARAM, W.LPARAM)

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [("style", c_uint), ("proc", WNDPROC), ("extra", c_int), ("more", c_int), ("instance", W.HINSTANCE),
                    ("icon", W.HICON), ("cursor", W.HANDLE), ("brush", W.HBRUSH), ("menu", W.LPCWSTR), ("name", W.LPCWSTR)]

    class FOLDERSETTINGS(ctypes.Structure):
        _fields_ = [("mode", c_uint), ("flags", c_uint)]

    RegisterClassW = _api("user32", "RegisterClassW", W.ATOM, POINTER(WNDCLASSW))
    CreateWindowExW = _api("user32", "CreateWindowExW", W.HWND, W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, c_int, c_int, c_int,
                           c_int, W.HWND, W.HMENU, W.HINSTANCE, c_void_p)
    DefWindowProcW = _api("user32", "DefWindowProcW", LRESULT, W.HWND, c_uint, W.WPARAM, W.LPARAM)
    GetMessageW = _api("user32", "GetMessageW", W.BOOL, POINTER(W.MSG), W.HWND, c_uint, c_uint)
    TranslateMessage = _api("user32", "TranslateMessage", W.BOOL, POINTER(W.MSG))
    DispatchMessageW = _api("user32", "DispatchMessageW", LRESULT, POINTER(W.MSG))
    PostMessageW = _api("user32", "PostMessageW", W.BOOL, W.HWND, c_uint, W.WPARAM, W.LPARAM)
    PostQuitMessage = _api("user32", "PostQuitMessage", None, c_int)
    ShowWindow = _api("user32", "ShowWindow", W.BOOL, W.HWND, c_int)
    LoadCursorW = _api("user32", "LoadCursorW", W.HANDLE, W.HINSTANCE, c_void_p)
    ILCreateFromPathW = _api("shell32", "ILCreateFromPathW", c_void_p, W.LPCWSTR)
    ILFree = _api("shell32", "ILFree", None, c_void_p)
    GetDC = _api("user32", "GetDC", W.HDC, W.HWND)
    ReleaseDC = _api("user32", "ReleaseDC", c_int, W.HWND, W.HDC)
    GetObjectW = _api("gdi32", "GetObjectW", c_int, W.HANDLE, c_int, c_void_p)
    GetDIBits = _api("gdi32", "GetDIBits", c_int, W.HDC, W.HBITMAP, c_uint, c_uint, c_void_p, c_void_p, c_uint)
    DeleteObject = _api("gdi32", "DeleteObject", W.BOOL, W.HANDLE)
    try:  # Windows 10 1607 and later; without it the numbers are scaled for a program that knows nothing of DPI
        SetThreadDpiAwarenessContext = _api("user32", "SetThreadDpiAwarenessContext", c_void_p, c_void_p)
    except AttributeError:
        SetThreadDpiAwarenessContext = None

    def _method(index, *args, res=HR):
        proto = ctypes.WINFUNCTYPE(res, c_void_p, *args)
        return lambda obj, *a: proto(ctypes.cast(obj, POINTER(POINTER(c_void_p)))[0][index])(obj, *a)

    QueryInterface, Release = _method(0, POINTER(GUID), POINTER(c_void_p)), _method(2, res=c_ulong)
    FindWindowSW = _method(15, POINTER(VARIANT), POINTER(VARIANT), c_int, POINTER(c_long), c_int, POINTER(c_void_p))
    QueryService = _method(3, POINTER(GUID), POINTER(GUID), POINTER(c_void_p))
    QueryActiveShellView = _method(15, POINTER(c_void_p))
    GetWindow = _method(3, POINTER(W.HWND))
    GetFolder, Items = _method(5, POINTER(GUID), POINTER(c_void_p)), _method(8, c_uint, POINTER(GUID), POINTER(c_void_p))
    GetItemPosition, GetSpacing = _method(11, c_void_p, POINTER(POINT)), _method(12, POINTER(POINT))
    SelectAndPositionItems = _method(16, c_uint, POINTER(c_void_p), POINTER(POINT), W.DWORD)
    SetCurrentFolderFlags, GetCurrentFolderFlags = _method(24, W.DWORD, W.DWORD), _method(25, POINTER(W.DWORD))
    Next = _method(3, c_ulong, POINTER(c_void_p), POINTER(c_ulong))
    GetDisplayNameOf = _method(11, c_void_p, W.DWORD, POINTER(STRRET))
    Browser_Initialize = _method(3, W.HWND, POINTER(W.RECT), POINTER(FOLDERSETTINGS))
    Browser_SetRect, Browser_SetOptions = _method(5, c_void_p, W.RECT), _method(11, c_uint)
    Browser_BrowseToIDList, Browser_GetCurrentView = _method(13, c_void_p, c_uint), _method(17, POINTER(GUID), POINTER(c_void_p))
    Link_GetPath, Link_GetIDList = _method(3, c_wchar_p, c_int, c_void_p, W.DWORD), _method(4, POINTER(c_void_p))
    Link_GetArguments, PersistFile_Load = _method(10, c_wchar_p, c_int), _method(5, c_wchar_p, W.DWORD)
    Link_SetDescription, Link_SetWorkingDirectory = _method(7, c_wchar_p), _method(9, c_wchar_p)
    Link_SetArguments, Link_SetIconLocation, Link_SetPath = _method(11, c_wchar_p), _method(17, c_wchar_p, c_int), _method(20, c_wchar_p)
    PersistFile_Save = _method(6, c_wchar_p, W.BOOL)
    GetImage = _method(3, SIZE, c_int, POINTER(W.HBITMAP))

    IIDS = {k: v for k, v in (
        ("ShellWindows", "{9BA05972-F6A8-11CF-A442-00A0C90A8F39}"), ("IShellWindows", "{85CB6900-4D95-11CF-960C-0080C7F4EE85}"),
        ("IServiceProvider", "{6D5140C1-7436-11CE-8034-00AA006009FA}"), ("TopLevelBrowser", "{4C96BE40-915C-11CF-99D3-00AA004AE837}"),
        ("IShellBrowser", "{000214E2-0000-0000-C000-000000000046}"), ("IFolderView2", "{1AF3A467-214F-4298-908E-06B03E0B39F9}"),
        ("IShellFolder", "{000214E6-0000-0000-C000-000000000046}"), ("IEnumIDList", "{000214F2-0000-0000-C000-000000000046}"),
        ("IShellView", "{000214E3-0000-0000-C000-000000000046}"), ("ShellLink", "{00021401-0000-0000-C000-000000000046}"),
        ("IShellLinkW", "{000214F9-0000-0000-C000-000000000046}"), ("IPersistFile", "{0000010B-0000-0000-C000-000000000046}"),
        ("IShellItemImageFactory", "{BCC18B79-BA16-442F-80C4-8A59C30C463B}"),
        ("ExplorerBrowser", "{71F96385-DDD6-48D3-A0C1-AE06E8B055FB}"), ("IExplorerBrowser", "{DFD3B6B5-C10C-4BE9-85F6-A66969F402F6}"),
        ("DesktopFolder", "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}"))}

    def iid(name):
        g = GUID()
        CLSIDFromString(IIDS[name], byref(g))
        return g


class Shell:
    """The Windows shell for one piece of work. Everything it hands out is let go at the end, newest first."""

    def __enter__(self):
        if os.name != "nt":
            raise pb.Stop("Arranging desktop icons works on Windows only.")
        self.started = CoInitializeEx(None, 2) in (0, 1)  # apartment-threaded, as the shell expects
        self.held, self.memory = [], []
        self.dpi = SetThreadDpiAwarenessContext(c_void_p(-4)) if SetThreadDpiAwarenessContext else None  # per-monitor v2
        return self

    def __exit__(self, *_):
        for p in reversed(self.held):
            Release(p)
        for m in self.memory:
            CoTaskMemFree(m)
        if self.dpi:
            SetThreadDpiAwarenessContext(self.dpi)
        if self.started:
            CoUninitialize()

    def keep(self, p):
        if p.value:
            self.held.append(p)
        return p

    def new(self, cls, face, where=0x1 | 0x4):  # in this program or another one
        p = c_void_p()
        CoCreateInstance(byref(iid(cls)), None, where, byref(iid(face)), byref(p))
        return self.keep(p)

    def ask(self, obj, face):
        p = c_void_p()
        QueryInterface(obj, byref(iid(face)), byref(p))
        return self.keep(p)

    def view_of(self, browser_window):
        sp, browser, view = self.ask(browser_window, "IServiceProvider"), c_void_p(), c_void_p()
        QueryService(sp, byref(iid("TopLevelBrowser")), byref(iid("IShellBrowser")), byref(browser))
        QueryActiveShellView(self.keep(browser), byref(view))
        return self.keep(view)

    def desktop(self):
        windows, found, hwnd = self.new("ShellWindows", "IShellWindows"), c_void_p(), c_long()
        place, root = VARIANT(vt=3, value=0), VARIANT()  # the desktop's folder (CSIDL_DESKTOP); the desktop window
        FindWindowSW(windows, byref(place), byref(root), 8, byref(hwnd), 1, byref(found))
        if not found.value:
            raise pb.Stop("Could not find the desktop. Is Explorer running?")
        return self.view_of(self.keep(found))

    def text(self, raw):
        if not raw.value:
            return ""
        self.memory.append(raw.value)
        return ctypes.wstring_at(raw.value)

    def shortcut(self, path):
        """Where a .lnk leads: a program and its arguments, or an app's name for apps from the Microsoft Store."""
        link = self.new("ShellLink", "IShellLinkW", 0x1)
        PersistFile_Load(self.ask(link, "IPersistFile"), path, 0)
        buf, args, pidl, name = ctypes.create_unicode_buffer(32768), ctypes.create_unicode_buffer(32768), c_void_p(), c_void_p()
        Link_GetPath(link, buf, 32768, None, 0)
        Link_GetArguments(link, args, 32768)
        out = {"target": buf.value, "args": args.value}
        if not buf.value and Link_GetIDList(link, byref(pidl)) == 0 and pidl.value:
            self.memory.append(pidl.value)
            with_app = SHGetNameFromIDList(pidl, -2147319808, byref(name)) == 0 and self.text(name)  # desktop parsing name
            if with_app and "\\" in with_app:
                out["app"] = with_app.split("\\")[-1]  # "...\Microsoft.GamingApp_8wekyb3d8bbwe!Microsoft.Xbox.App"
        return out

    def picture(self, key, size=48):
        """The icon Windows shows for an item, as PNG. Icons only: a picture's preview would make a cloud file download."""
        item, bitmap = c_void_p(), W.HBITMAP()
        SHCreateItemFromParsingName(key, None, byref(iid("IShellItemImageFactory")), byref(item))
        self.keep(item)
        for again in range(40):  # with many asked at once, Windows may answer "not ready yet" (E_PENDING): ask again
            try:
                GetImage(item, SIZE(size, size), 0x4, byref(bitmap))
                break
            except OSError as e:
                if e.winerror != -2147483638 or again == 39:
                    raise
                time.sleep(0.05)
        try:
            info = BITMAP()
            GetObjectW(bitmap, ctypes.sizeof(info), byref(info))
            w, h = info.width, abs(info.height)
            head, pixels, dc = BITMAPINFOHEADER(40, w, -h, 1, 32, 0), ctypes.create_string_buffer(w * h * 4), GetDC(None)
            try:
                GetDIBits(dc, bitmap, 0, h, pixels, byref(head), 0)
            finally:
                ReleaseDC(None, dc)
        finally:
            DeleteObject(bitmap)
        return png(w, h, pixels.raw)


def png(w, h, bgra):
    """A PNG from Windows' pixels: blue-green-red-alpha, colours already multiplied by alpha."""
    px = bytearray(bgra)
    if not any(px[3::4]):  # an old icon without transparency
        px[3::4] = b"\xff" * (w * h)
    for i in range(0, len(px), 4):
        b, g, r, a = px[i:i + 4]
        px[i:i + 3] = (bytes((r, g, b)) if a in (0, 255) else bytes((min(255, r * 255 // a), min(255, g * 255 // a), min(255, b * 255 // a))))
    raw = b"".join(b"\0" + bytes(px[y * w * 4:(y + 1) * w * 4]) for y in range(h))
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def link_url(path):
    with open(path, "rb") as f:
        data = f.read(1 << 16)
    text = data.decode("utf-16") if data.startswith(b"\xff\xfe") else data.decode("utf-8", "replace")
    m = re.search(r"^URL=(.*)$", text, re.M | re.I)
    return m.group(1).strip() if m else ""


class View:
    """The icons of the desktop, or of a stand-in for it, and the places they sit in."""

    def __init__(self, shell, stand_in=None):
        self.shell, self.stand_in = shell, stand_in
        if stand_in:
            view = c_void_p()
            Browser_GetCurrentView(stand_in.browser, byref(iid("IShellView")), byref(view))
            shell.keep(view)
        else:
            view = shell.desktop()
        self.id = stand_in.id if stand_in else "desktop"
        self.fv, self.hwnd = shell.ask(view, "IFolderView2"), W.HWND()
        GetWindow(view, byref(self.hwnd))
        self.sf = c_void_p()
        GetFolder(self.fv, byref(iid("IShellFolder")), byref(self.sf))
        shell.keep(self.sf)

    def name(self, pidl, how):
        out, buf = STRRET(), ctypes.create_unicode_buffer(32768)
        GetDisplayNameOf(self.sf, pidl, how, byref(out))
        StrRetToBufW(byref(out), pidl, buf, 32768)
        return buf.value

    def icons(self, details=True):
        enum, out = c_void_p(), []
        Items(self.fv, 2, byref(iid("IEnumIDList")), byref(enum))  # every item in the view
        self.shell.keep(enum)
        while True:
            pidl, got = c_void_p(), c_ulong()
            if Next(enum, 1, byref(pidl), byref(got)) != 0 or not got.value:
                break
            self.shell.memory.append(pidl.value)
            at = POINT()
            GetItemPosition(self.fv, pidl, byref(at))
            key = self.name(pidl, 0x8000)  # the full path, or ::{...} for Windows' own icons
            icon = {"pidl": pidl.value, "key": key, "name": self.name(pidl, 0), "x": at.x, "y": at.y}
            if details:
                icon.update(self.details(key))
            out.append(icon)
        return out

    def details(self, key):
        if not re.match(r"[a-zA-Z]:\\|\\\\", key):
            return {"system": True}
        try:
            st = os.stat(key)
        except OSError:
            return {}
        if os.path.isdir(key):
            return {"folder": True}
        ext = ntpath.splitext(key)[1].casefold()
        if ext not in (".lnk", ".url"):
            return {}
        if pb.cloud_only(st):  # only in the cloud: reading it would download it
            return {"unread": True}
        try:
            return self.shell.shortcut(key) if ext == ".lnk" else {"url": link_url(key)}
        except OSError:
            return {"unread": True}

    def step(self):
        at = POINT()
        GetSpacing(self.fv, byref(at))
        return at.x, at.y

    def flags(self):
        f = W.DWORD()
        GetCurrentFolderFlags(self.fv, byref(f))
        return f.value

    def set_flags(self, mask, value):
        SetCurrentFolderFlags(self.fv, mask, value)

    def area(self):
        """Where icons may go, in the view's own numbers: the main screen without the taskbar, or the window."""
        r = W.RECT()
        if self.stand_in is None:
            SystemParametersInfoW(0x30, 0, byref(r), 0)  # SPI_GETWORKAREA
            MapWindowPoints(None, self.hwnd, byref(r), 2)
        else:
            GetClientRect(self.hwnd, byref(r))
        return r.left, r.top, r.right, r.bottom

    def place(self, spots):
        """spots: [(pidl, (x, y))], all set in one step."""
        n = len(spots)
        if n:
            SelectAndPositionItems(self.fv, n, (c_void_p * n)(*(p for p, _ in spots)),
                                   (POINT * n)(*(POINT(*xy) for _, xy in spots)), 0x80)  # SVSI_POSITIONITEM


class StandIn:
    """A window that shows a folder the way the desktop shows its icons, free to be placed anywhere, so putback can be
    tried on fake files without touching the real desktop. Everything it does happens on its own window's thread."""

    def __init__(self, folder, title="Stand-in desktop (putback)", messy=True, at=None):
        if os.name != "nt":
            raise pb.Stop("The stand-in desktop needs Windows.")
        self.folder, self.id, self.jobs = os.path.abspath(folder), "try:" + os.path.normcase(os.path.abspath(folder)), queue.SimpleQueue()
        self.browser, self.hwnd, self.failed, ready = None, None, None, threading.Event()
        if at is None and os.environ.get("PUTBACK_TRY_AT"):  # "x,y": where to open it, say on a screen of its own
            at = tuple(int(n) for n in os.environ["PUTBACK_TRY_AT"].split(","))
        self.thread = threading.Thread(target=self._run, args=(title, ready, at or (120, 80)), daemon=True)
        self.thread.start()
        if not ready.wait(30) or self.failed:
            raise pb.Stop(f"Could not open the stand-in desktop: {self.failed or 'no answer'}")
        for _ in range(50):  # the folder is read in the background: wait until its icons have stopped coming
            try:
                n = self.run(lambda: len(self._view_icons()))
            except OSError:
                n = 0
            if n and n == getattr(self, "_last", None):
                break
            self._last = n
            time.sleep(0.15)
        if messy:  # a desktop is rarely in order: scatter the icons over the grid, as a person's desktop would be
            self.run(self._scatter)

    def _run(self, title, ready, at):
        CoInitializeEx(None, 2)
        if SetThreadDpiAwarenessContext:  # so the place given is in real pixels
            SetThreadDpiAwarenessContext(c_void_p(-4))
        try:
            self.proc = WNDPROC(self._message)  # kept here: Windows calls it for as long as the window lives
            kind = f"putbackStandIn{id(self)}"  # a class of its own: a class's window code is fixed when it is made
            RegisterClassW(byref(WNDCLASSW(0, self.proc, 0, 0, None, None, LoadCursorW(None, c_void_p(32512)), c_void_p(6), None, kind)))
            self.hwnd = CreateWindowExW(0, kind, title, 0x00CF0000, at[0], at[1], 1000, 680, None, None, None, None)
            if not self.hwnd:
                raise ctypes.WinError()
            ShowWindow(self.hwnd, 4)  # shown without taking the keyboard from what the person is doing
            self.shell = Shell().__enter__()  # held for the window's life
            browser = self.shell.new("ExplorerBrowser", "IExplorerBrowser", 0x1)
            Browser_SetOptions(browser, 0x40 | 0x80)  # no border; remember nothing about this folder
            r = W.RECT()
            GetClientRect(self.hwnd, byref(r))
            Browser_Initialize(browser, self.hwnd, byref(r), byref(FOLDERSETTINGS(1, 0x20 | GRID)))  # icons, as on a desktop
            pidl = ILCreateFromPathW(self.folder)
            if not pidl:
                raise pb.Stop(f"{self.folder} is not a folder")
            try:
                Browser_BrowseToIDList(browser, pidl, 0)
            finally:
                ILFree(pidl)
            self.browser = browser
        except (OSError, pb.Stop) as e:
            self.failed = e
        ready.set()
        msg = W.MSG()
        while not self.failed and GetMessageW(byref(msg), None, 0, 0) > 0:
            TranslateMessage(byref(msg))
            DispatchMessageW(byref(msg))

    def _message(self, hwnd, msg, wp, lp):
        try:
            if msg == 0x8001:  # work handed over by run()
                while not self.jobs.empty():
                    work, done, box = self.jobs.get()
                    try:
                        box.append(work())
                    except BaseException as e:  # handed back to the thread that asked
                        box.append(e)
                    done.set()
                return 0
            if msg == 0x0005 and self.browser:  # the window changed size: so does the view
                Browser_SetRect(self.browser, None, W.RECT(0, 0, lp & 0xFFFF, (lp >> 16) & 0xFFFF))
            if msg == 0x0002:  # closed
                self.hwnd = None
                PostQuitMessage(0)
        except OSError:
            pass
        return DefWindowProcW(hwnd, msg, wp, lp)

    def close(self):
        """Close the window, and wait until its thread has let go of the folder."""
        if self.hwnd:
            PostMessageW(self.hwnd, 0x0010, 0, 0)
        self.thread.join(10)

    def run(self, work):
        """Do work on the window's thread, where its view lives, and hand back the result."""
        done, box = threading.Event(), []
        self.jobs.put((work, done, box))
        if not (self.hwnd and PostMessageW(self.hwnd, 0x8001, 0, 0)):
            raise pb.Stop("The stand-in desktop was closed.")
        if not done.wait(60):
            raise pb.Stop("The stand-in desktop did not answer.")
        if isinstance(box[0], BaseException):
            raise box[0]
        return box[0]

    def _view_icons(self):
        with Shell() as shell:
            return View(shell, self).icons(details=False)

    def _scatter(self):
        with Shell() as shell:
            view = View(shell, self)
            icons, (left, top, right, bottom), (dx, dy) = view.icons(details=False), view.area(), view.step()
            ox, oy = grid(icons, view.area(), (dx, dy))
            cells = [(left + ox + c * dx, top + oy + r * dy) for c in range((right - left - ox) // dx) for r in range((bottom - top - oy) // dy)]
            random.Random(7).shuffle(cells)
            view.set_flags(AUTO, 0)
            view.place([(i["pidl"], xy) for i, xy in zip(icons, cells)])


def _with_view(where, work):
    """work(view) for the desktop, or on the stand-in's own thread."""
    def go():
        with Shell() as shell:
            return work(View(shell, where))
    return where.run(go) if where else go()


# ---------------------------------------------------------------- the three steps

def plan(where=None):
    def work(view):
        icons = view.icons()
        return {"view": view.id, "auto": bool(view.flags() & AUTO), "groups": make_plan(icons), "waiting": bool(waiting(view.id))}
    return _with_view(where, work)


def arrange(groups=None, where=None):
    """Put the icons in the groups given (lists of keys, in order), or in the suggested ones. Returns how many were placed."""
    def work(view):
        icons = view.icons()
        if not icons:
            return 0
        by_key = {i["key"]: i for i in icons}
        suggested = make_plan(icons)
        chosen = [[k for k in g if k in by_key] for g in groups] if groups else [[r["key"] for r in g["icons"]] for g in suggested]
        while len(chosen) < len(GROUPS):
            chosen.append([])
        seen = {k for g in chosen for k in g}
        if len(seen) != sum(map(len, chosen)):
            raise pb.Stop("An icon is in two groups.")
        for n, g in enumerate(suggested):  # icons that came after the plan was shown join their suggested group
            chosen[n] += [r["key"] for r in g["icons"] if r["key"] not in seen]
        chosen = [sorted(g, key=lambda k: rank(by_key[k])) for g in chosen]
        flags, area, step = view.flags(), view.area(), view.step()
        spots = layout(chosen, area, step, grid(icons, area, step))
        record = write_down(view.id, flags, icons)
        view.set_flags(AUTO, 0)  # with auto arrange on, Windows would put them back in its own order
        view.place([(by_key[k]["pidl"], xy) for k, xy in spots.items()])
        with pb.Journal(record) as log:
            log.add(step="arranged", icons=len(spots))
        return len(spots)
    return _with_view(where, work)


def undo(where=None):
    """Every icon back where it was before the first arrangement not yet put back. Returns how many were placed."""
    def work(view):
        pending = waiting(view.id)
        if not pending:
            return 0
        before = pending[0][1][0]
        now = {i["key"]: i for i in view.icons(details=False)}
        spots = [(now[k]["pidl"], (x, y)) for k, x, y in before["icons"] if k in now]
        view.set_flags(AUTO, 0)
        view.place(spots)
        view.set_flags(AUTO | GRID, before["flags"] & (AUTO | GRID))
        for path, _ in pending:
            with pb.Journal(path) as log:
                log.add(step="undone", icons=len(spots))
        return len(spots)
    return _with_view(where, work)


def picture(key):
    with Shell() as shell:
        return shell.picture(key)


# ---------------------------------------------------------------- a shortcut to the window, on the desktop

SHORTCUT = "putback.lnk"


def desktop_folder():
    """The folder the desktop shows: the person's own, wherever OneDrive or a setting has moved it."""
    with Shell() as shell:
        raw = c_void_p()
        SHGetKnownFolderPath(byref(iid("DesktopFolder")), 0, None, byref(raw))
        shell.memory.append(raw.value)
        return ctypes.wstring_at(raw.value)


def program():
    """What starts this window: putback.exe itself, or Python without a console window and app.py."""
    if getattr(sys, "frozen", False):
        return sys.executable, "", os.path.dirname(sys.executable), sys.executable
    here = os.path.dirname(os.path.abspath(__file__))
    quiet = re.sub(r"python(\.exe)?$", r"pythonw\1", sys.executable, flags=re.I)
    quiet = quiet if os.path.isfile(quiet) else sys.executable
    icon = os.path.join(os.path.dirname(here), "packaging", "putback.ico")
    return quiet, f'"{os.path.join(here, "app.py")}"', os.path.dirname(here), icon if os.path.isfile(icon) else quiet


def add_shortcut(folder=None):
    """A shortcut to this window, on the desktop or in folder. Never over a file already there: then it returns
    (path, False) and changes nothing."""
    path = os.path.join(folder or desktop_folder(), SHORTCUT)
    target, args, start_in, icon = program()
    try:  # the name is taken first, so that nothing that is there can be written over
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
    except FileExistsError:
        return path, False
    with Shell() as shell:
        link = shell.new("ShellLink", "IShellLinkW", 0x1)
        Link_SetPath(link, target)
        Link_SetArguments(link, args)
        Link_SetWorkingDirectory(link, start_in)
        Link_SetIconLocation(link, icon, 0)
        Link_SetDescription(link, "putback: tidy folders by moving only, with undo")
        PersistFile_Save(shell.ask(link, "IPersistFile"), path, True)
    return path, True


def main(argv=None):
    ap = argparse.ArgumentParser(prog="putback desktop", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=("plan", "arrange", "undo"))
    ap.add_argument("plan", nargs="?", help="for arrange: a plan from the plan step, perhaps with icons moved between groups")
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        if a.step == "plan":
            print(json.dumps(plan(), ensure_ascii=False, indent=1))
        elif a.step == "arrange":
            groups = None
            if a.plan:
                with open(a.plan, "rb") as f:
                    groups = [[r["key"] for r in g["icons"]] for g in json.loads(f.read())["groups"]]
            print(f"Arranged {arrange(groups)} icons. No file moved. To put them back: undo")
        else:
            print(f"Put {undo()} icons back where they were.")
    except (pb.Stop, OSError) as e:
        print(f"putback: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
