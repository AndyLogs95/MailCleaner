"""A program with a local page gets a window of its own: no tabs, no address bar, no black window, and it is known when it closes.
The same file in every program (master: Atelier/piese/app_window.py); standard library only, Windows. Without Edge or Chrome: a tab, as before."""
import ctypes
import os
import subprocess
import sys
import time
import webbrowser
from ctypes import wintypes
from pathlib import Path

CHILD = "APP_WINDOW_CHILD"
BROWSERS = (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe")


def folder(name):
    to = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / name
    to.mkdir(parents=True, exist_ok=True)
    return to


def browser():
    for rest in BROWSERS:
        for variable in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
            path = Path(os.environ.get(variable) or "?") / rest
            if path.is_file():
                return str(path)
    return None


def focus(title):
    """Brings the window that is already open to the front -> True when there is one."""
    if os.name != "nt":
        return False
    user = ctypes.WinDLL("user32")
    user.FindWindowW.restype, user.FindWindowW.argtypes = wintypes.HWND, (wintypes.LPCWSTR, wintypes.LPCWSTR)
    user.IsIconic.argtypes = user.SetForegroundWindow.argtypes = (wintypes.HWND,)
    user.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
    found = user.FindWindowW("Chrome_WidgetWin_1", title)  # the class of Edge and Chrome
    if not found:
        return False
    if user.IsIconic(found):
        user.ShowWindow(found, 9)
    user.SetForegroundWindow(found)
    return True


def show(name, url, size=(1440, 900), title=None):
    """Opens the window, or the one already open -> the process that lives as long as the window, None when that can not be known."""
    if focus(title or name):
        return None
    program = browser()
    if not program:
        webbrowser.open(url)
        return None
    # a profile of its own: only then the process ends together with the window
    return subprocess.Popen([program, "--app=" + url, "--user-data-dir=%s" % (folder(name) / "window"), "--window-size=%d,%d" % size, "--no-first-run",
                             "--no-default-browser-check", "--disable-sync", "--disable-background-mode", "--disable-extensions"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def wait(window, busy=lambda: False):
    """Until the window is closed and nothing is being worked on."""
    window.wait()
    while busy():
        time.sleep(1)


def without_console(name, seconds=6):
    """Call first after a double click: starts this program again without a black window. The programs it starts show none either.
    What it prints goes to <LOCALAPPDATA>/<name>/window.log; when it fails at once, the black window stays with the reason."""
    if os.name != "nt" or os.environ.get(CHILD):
        return
    log = folder(name) / "window.log"
    begin = log.stat().st_size if log.exists() else 0
    with open(log, "ab") as out:  # another copy may still be writing to it
        child = subprocess.Popen([sys.executable, *sys.orig_argv[1:]], env={**os.environ, CHILD: "1", "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}, stdin=subprocess.DEVNULL,
                                 stdout=out, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        code = child.wait(seconds)
    except subprocess.TimeoutExpired:
        code = 0
    if code:
        print(log.read_bytes()[begin:].decode("utf-8", "replace"))
    sys.exit(code)
