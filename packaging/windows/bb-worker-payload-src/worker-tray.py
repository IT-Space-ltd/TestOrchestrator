#!/usr/bin/env pythonw
"""Arktos Cryosphere Buildbot worker — system-tray controller.

Launched at user logon via a Startup-folder shortcut (the worker task
itself runs as SYSTEM at boot — a tray icon can only live in an
interactive session). Right-click menu: Start / Stop / Quit, plus a
live status line. Control goes through schtasks — the same interface
the installer uses, no extra service or listener.
"""
import ctypes
import os
from ctypes import wintypes
from pathlib import Path
import subprocess
import threading
import time

import pystray
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
TASK = "ArktosCryosphereBuildbotWorker"
TITLE = "Arktos Cryosphere Buildbot Worker"
POLL_SECONDS = 2
WORKER_PROCESS_NAME = "buildbot-worker.exe"
WORKER_LAUNCHER = HERE / "python-embed" / "Scripts" / WORKER_PROCESS_NAME
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TH32CS_SNAPPROCESS = 0x00000002

_GREEN = (34, 139, 34, 255)
_RED = (178, 34, 34, 255)
_OUTLINE = (255, 255, 255, 255)


class ProcessEntry32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def _schtasks(*args):
    return subprocess.run(
        ["schtasks", *args], capture_output=True, text=True,
        stdin=subprocess.DEVNULL,
        timeout=30, creationflags=getattr(
            subprocess, "CREATE_NO_WINDOW", 0))


def _norm_image_path(value) -> str:
    return str(value or "").replace("/", "\\").rstrip("\\").lower()


def _kernel32():
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.argtypes = [
        wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD)]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CreateToolhelp32Snapshot.argtypes = [
        wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(ProcessEntry32W)]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(ProcessEntry32W)]
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    return kernel32


def _windows_process_image(kernel32, pid: int) -> str:
    """Best-effort Win32 image path — a filtered interactive token can
    still enumerate process names, but opening another user's process
    may be denied. Empty means unavailable, not a negative match."""
    try:
        process = kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not process:
            return ""
        try:
            size = wintypes.DWORD(4096)
            buf = ctypes.create_unicode_buffer(size.value)
            if kernel32.QueryFullProcessImageNameW(
                    process, 0, buf, ctypes.byref(size)):
                return buf.value
        finally:
            kernel32.CloseHandle(process)
    except Exception:
        return ""
    return ""


def _snapshot_process_rows(kernel32, snapshot):
    rows = []
    entry = ProcessEntry32W()
    entry.dwSize = ctypes.sizeof(entry)
    more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
    while more:
        row = {
            "pid": int(entry.th32ProcessID),
            "name": entry.szExeFile,
            "image": "",
        }
        if row["name"].lower() == WORKER_PROCESS_NAME:
            row["image"] = _windows_process_image(kernel32, row["pid"])
        rows.append(row)
        more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    return rows


def _windows_processes():
    """System-wide process inventory through Toolhelp. Unlike the
    Scheduled Task object, process names are visible from the normal
    interactive logon session even when the worker itself runs as
    SYSTEM in session 0. None means the inventory itself failed."""
    if os.name != "nt":
        return None
    try:
        kernel32 = _kernel32()
        snapshot = kernel32.CreateToolhelp32Snapshot(
            TH32CS_SNAPPROCESS, 0)
        invalid = ctypes.c_void_p(-1).value
        if not snapshot or snapshot == invalid:
            return None
        try:
            return _snapshot_process_rows(kernel32, snapshot)
        finally:
            kernel32.CloseHandle(snapshot)
    except Exception:
        return None


def _has_worker_process(processes) -> bool:
    """True only for this installation's launcher. If opening the
    SYSTEM process for its full image path is denied, the distinctive
    launcher filename is still positive evidence; an accessible path
    elsewhere is not."""
    expected = _norm_image_path(WORKER_LAUNCHER)
    for process in processes:
        if str(process.get("name", "")).lower() != WORKER_PROCESS_NAME:
            continue
        image = _norm_image_path(process.get("image", ""))
        if not image or image == expected:
            return True
    return False


def _worker_process_state():
    processes = _windows_processes()
    if processes is None:
        return None
    return _has_worker_process(processes)


def is_running() -> bool:
    return _state() == "running"


def _state() -> str:
    """'running' | 'stopped' | 'unknown' — unknown means the status
    check itself failed (mapped to red + a saying tooltip, never a
    crash and never green). Process evidence is primary because the
    tray is an unelevated interactive process while the task object can
    be ACL-inaccessible to its filtered token; schtasks remains the
    compatibility fallback when the process inventory itself cannot be
    read."""
    process_state = _worker_process_state()
    if process_state is not None:
        return "running" if process_state else "stopped"
    try:
        r = _schtasks("/Query", "/TN", TASK, "/FO", "LIST")
        if r.returncode != 0:
            return "unknown"
        return "running" if " Running" in r.stdout else "stopped"
    except Exception:
        return "unknown"


def _dot_icon(base: Image.Image, running: bool) -> Image.Image:
    """Base icon + a small status dot at the bottom-right corner —
    roughly a quarter of the icon width, thin white outline so it
    stays visible on light and dark taskbars."""
    img = base.convert("RGBA").copy()
    w, h = img.size
    d = max(4, w // 4)
    x0, y0, x1, y1 = w - d, h - d, w - 1, h - 1
    draw = ImageDraw.Draw(img)
    ring = max(1, w // 48)
    draw.ellipse([x0 - ring, y0 - ring, x1 + ring, y1 + ring],
                 fill=_OUTLINE)
    draw.ellipse([x0, y0, x1, y1], fill=(_GREEN if running else _RED))
    return img


def _start(icon=None, item=None):
    _schtasks("/Run", "/TN", TASK)
    icon.update_menu() if icon else None


def _stop(icon=None, item=None):
    _schtasks("/End", "/TN", TASK)
    icon.update_menu() if icon else None


_STATE = {"current": "unknown"}


def _status_text(icon=None, item=None):
    s = _STATE["current"]
    if s == "running":
        return "Worker: Running"
    if s == "stopped":
        return "Worker: Not running"
    return "Worker: Not running — status check failed"


def _configure(icon=None, item=None):
    # console window running the interactive reconfigure prompts —
    # os.startfile, not cmd/start: a windowless pythonw + CREATE_NO_
    # WINDOW cannot allocate the console ('Not enough memory
    # resources are available to process this command')
    os.startfile(str(HERE / "reconfigure-worker.cmd"))


def _noop(*_):
    pass


def _quit(icon, item=None):
    icon.stop()


def _refresh_loop(icon, base: Image.Image) -> None:
    """Cheap background poll — worker-state check every POLL_SECONDS on
    a daemon thread, icon/title/menu update only on a state change, so
    the tray event loop never blocks. On success and on failure the
    dot and text follow _state() (unknown -> red + saying tooltip).

    W17: the watcher starts BEFORE icon.run() — for a while
    ``icon.visible`` is False simply because the event loop has not
    come up yet. Treating that as a stop signal exits the thread
    immediately and the dot freezes in whatever state the launcher
    first drew (red while the worker is Running). ``visible`` only
    becomes a stop signal once it has been True: before that the loop
    keeps polling, and if the run never happens the daemon thread
    dies with the process anyway."""
    became_visible = False
    while True:
        if icon.visible:
            became_visible = True
        elif became_visible:
            return
        st = _state()
        if st != _STATE["current"]:
            _STATE["current"] = st
            icon.icon = _dot_icon(base, st == "running")
            icon.title = _title_for(st)
            try:
                icon.update_menu()
            except Exception:
                pass
        time.sleep(POLL_SECONDS)


def _title_for(state: str) -> str:
    if state == "running":
        return f"{TITLE} — Running"
    if state == "stopped":
        return f"{TITLE} — Not running"
    return f"{TITLE} — Not running (status check failed)"


def _start_watcher(icon, base: Image.Image) -> None:
    threading.Thread(target=_refresh_loop, args=(icon, base),
                     daemon=True, name="tray-status").start()


def main() -> None:
    try:
        image = Image.open(HERE / "it.ico")
    except Exception:
        image = Image.new("RGB", (64, 64), (30, 90, 160))
    menu = pystray.Menu(
        pystray.MenuItem(_status_text, _noop),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Start", _start),
        pystray.MenuItem("Stop", _stop),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Configure…", _configure),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit", _quit),
    )
    _STATE["current"] = _state()
    base = image
    icon = pystray.Icon("to-bb-worker",
                        _dot_icon(base, _STATE["current"] == "running"),
                        TITLE, menu)
    icon.title = _title_for(_STATE["current"])
    _start_watcher(icon, base)
    icon.run()


if __name__ == "__main__":
    main()
