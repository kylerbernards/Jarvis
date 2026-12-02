"""PC control for Ultron: runs on Kyler's Windows PC inside the launcher.

It asks Ultron's server for the next command (GET /pc/next), does it, and posts the
answer back (POST /pc/result/<id>). The server decides what needs Kyler's approval;
this file enforces the hard limits again on its own, so nothing unsafe can get through
even if the server sent it:

- Only the actions listed in ACTIONS. There is no "run a command" action.
- Files and folders must be inside Kyler's user folder (C:\\Users\\kyler).
- Programs and scripts are never opened as files (open_app is for apps).
- Deleting only ever moves to the Recycle Bin; Ultron's own folders can't be moved or deleted.
- Closing an app asks it to close politely, so it can still ask to save work.

Started by the launcher with start(server_url, token). Test it on its own with:
    python pc_control.py --selftest      (looks only, changes nothing)
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus, urlsplit

LOG = logging.getLogger("ultron-launcher")

ACTIONS = {
    "open_app", "open_website", "volume", "volume_status", "louder", "quieter", "mute", "unmute",
    "find_files", "map_files", "open_file", "open_folder", "lock", "cancel_shutdown",
    "close_app", "move_file", "delete_file", "sleep", "restart", "shutdown",
}

# Never opened as a file: these run code. Apps are opened with open_app instead.
BLOCKED_EXTENSIONS = {
    ".exe", ".com", ".bat", ".cmd", ".ps1", ".psm1", ".psd1", ".ps1xml", ".vbs", ".vbe", ".js", ".jse",
    ".wsf", ".wsh", ".msi", ".msp", ".mst", ".scr", ".pif", ".lnk", ".url", ".hta", ".cpl", ".reg",
    ".jar", ".py", ".pyw", ".pyc", ".appref-ms", ".msc", ".application", ".gadget", ".inf", ".scf",
    ".sys", ".dll", ".settingcontent-ms", ".appx", ".msix", ".appinstaller", ".library-ms", ".sh",
}

# Processes Ultron must never close (they are Ultron itself or Windows).
PROTECTED_PROCESSES = {"explorer", "python", "pythonw", "powershell", "pwsh", "conhost", "dwm",
                       "winlogon", "csrss", "lsass", "svchost", "taskmgr", "systemsettings"}

SEARCH_FOLDERS = ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos")
SKIP_DIRS = {"appdata", "node_modules", ".git", ".venv", "__pycache__", "$recycle.bin"}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Refused(Exception):
    """A command that breaks one of the hard limits."""


def _norm(text: str) -> str:
    return " ".join("".join(c if c.isalnum() else " " for c in text.lower()).split())


def best_match(query: str, names: list[str]) -> str | None:
    """Pick the name that best fits what Kyler said ("spotify" -> "Spotify")."""
    q = _norm(query)
    if not q:
        return None
    scored = []
    for name in names:
        n = _norm(name)
        if not n:
            continue
        if n == q:
            score = 100
        elif n.startswith(q):
            score = 80
        elif q in n:
            score = 60
        elif all(w in n.split() for w in q.split()):
            score = 50
        elif all(w in n for w in q.split()):
            score = 40
        else:
            continue
        scored.append((score, -len(n), name))
    return max(scored)[2] if scored else None


class PC:
    """Does the actual work. Windows calls are kept in small methods so tests can swap them."""

    def __init__(self, home: Path | None = None):
        self.home = (home or Path.home()).resolve()
        self._apps: list[dict] = []
        self._apps_at = 0.0

    # ---- safety -----------------------------------------------------------------

    def path(self, raw: str, must_exist: bool = True) -> Path:
        raw = (raw or "").strip().strip('"')
        if not raw:
            raise Refused("No file or folder was given.")
        p = Path(os.path.expandvars(os.path.expanduser(raw)))
        if not p.is_absolute():
            p = self.home / p
        p = p.resolve()
        if p != self.home and self.home not in p.parents:
            raise Refused("I can only use files inside your user folder.")
        if must_exist and not p.exists():
            raise Refused(f"I couldn't find {p}.")
        return p

    def protected(self, p: Path) -> bool:
        """Folders that must never be moved or deleted."""
        if p == self.home or p.parent == self.home:
            return True  # the user folder itself and Desktop, Documents, Downloads...
        for inside in (self.home / "AppData", self.home / "Documents" / "Ultron"):
            if p == inside or inside in p.parents:
                return True
        # top folders inside OneDrive (OneDrive\Documents, OneDrive\Desktop...)
        return p.parent.parent == self.home and p.parent.name.lower().startswith("onedrive")

    # ---- dispatch -----------------------------------------------------------------

    def run(self, action: str, args: dict) -> str:
        if action not in ACTIONS:
            raise Refused(f"{action!r} isn't something I'm allowed to do on the PC.")
        target = str(args.get("target") or "")
        value = int(args.get("value") or 0)
        return getattr(self, "do_" + action)(target=target, value=value,
                                             destination=str(args.get("destination") or ""))

    # ---- apps -----------------------------------------------------------------------

    def list_apps(self) -> list[dict]:
        """Start-menu apps (desktop and Store apps) as [{Name, AppID}], cached for 10 minutes."""
        if self._apps and time.time() - self._apps_at < 600:
            return self._apps
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"],
            capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW).stdout
        data = json.loads(out or "[]")
        self._apps = data if isinstance(data, list) else [data]
        self._apps_at = time.time()
        return self._apps

    def do_open_app(self, target: str, **_) -> str:
        apps = self.list_apps()
        name = best_match(target, [a["Name"] for a in apps])
        if not name:
            raise Refused(f"I couldn't find an app called {target!r} on the PC.")
        app_id = next(a["AppID"] for a in apps if a["Name"] == name)
        self.launch_app(app_id)
        return f"Opened {name}."

    def launch_app(self, app_id: str) -> None:
        subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + app_id], creationflags=NO_WINDOW)

    def windows(self) -> list[dict]:
        """Running apps that have a window: [{Name, Id, MainWindowTitle, Description}]."""
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-Process | Where-Object { $_.MainWindowHandle -ne 0 } | "
             "Select-Object Name, Id, MainWindowTitle, Description | ConvertTo-Json -Compress"],
            capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW).stdout
        data = json.loads(out or "[]")
        return data if isinstance(data, list) else [data]

    def do_close_app(self, target: str, **_) -> str:
        procs = [p for p in self.windows()
                 if str(p.get("Name", "")).lower() not in PROTECTED_PROCESSES
                 and "ultron" not in str(p.get("MainWindowTitle", "")).lower()]
        labels = {}
        for p in procs:
            for label in (p.get("Description"), p.get("Name"), p.get("MainWindowTitle")):
                if label:
                    labels.setdefault(str(label), []).append(p)
        found = best_match(target, list(labels))
        if not found:
            raise Refused(f"{target!r} doesn't seem to be open.")
        for pid in dict.fromkeys(int(p["Id"]) for p in labels[found]):
            self.close_window(pid)
        return f"Asked {found} to close. If it has unsaved work, it will ask you first."

    def close_window(self, pid: int) -> None:
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        f"(Get-Process -Id {int(pid)}).CloseMainWindow() | Out-Null"],
                       timeout=15, creationflags=NO_WINDOW)

    # ---- websites -------------------------------------------------------------------

    def do_open_website(self, target: str, **_) -> str:
        t = target.strip()
        if not t:
            raise Refused("No website was given.")
        if " " in t or "." not in t:
            url = "https://www.google.com/search?q=" + quote_plus(t)
        else:
            url = t if "://" in t else "https://" + t
        if urlsplit(url).scheme not in ("http", "https"):
            raise Refused("I only open http and https websites.")
        webbrowser.open(url)
        return f"Opened {url}."

    # ---- volume ---------------------------------------------------------------------

    def do_volume(self, value: int, **_) -> str:
        level = max(0, min(100, value))
        self.set_volume(level / 100)
        return f"Volume set to {level}%." + (" The PC is still muted." if self.get_mute() else "")

    def do_volume_status(self, **_) -> str:
        return f"Volume is {round(self.get_volume() * 100)}%" + (", muted." if self.get_mute() else ", not muted.")

    def do_louder(self, value: int, **_) -> str:
        return self.do_volume(round(self.get_volume() * 100) + (value or 10))

    def do_quieter(self, value: int, **_) -> str:
        return self.do_volume(round(self.get_volume() * 100) - (value or 10))

    def do_mute(self, **_) -> str:
        self.set_mute(True)
        return "Muted."

    def do_unmute(self, **_) -> str:
        self.set_mute(False)
        return f"Unmuted. Volume is {round(self.get_volume() * 100)}%."

    def get_volume(self) -> float:
        return _endpoint_volume("get")

    def set_volume(self, scalar: float) -> None:
        _endpoint_volume("set", scalar)

    def get_mute(self) -> bool:
        return _endpoint_volume("get_mute") > 0.5

    def set_mute(self, mute: bool) -> None:
        _endpoint_volume("mute", 1.0 if mute else 0.0)

    # ---- files ----------------------------------------------------------------------

    def search_roots(self) -> list[Path]:
        roots = [self.home / f for f in SEARCH_FOLDERS]
        roots += [p for p in self.home.glob("OneDrive*") if p.is_dir()]
        return [r for r in roots if r.is_dir()]

    def do_find_files(self, target: str, value: int = 0, **_) -> str:
        words = _norm(target).split()
        if not words:
            raise Refused("Tell me some words from the file name.")
        found: list[tuple[float, Path]] = []
        seen: set[Path] = set()
        start, checked = time.time(), 0
        for root in self.search_roots():
            for folder, dirs, files in os.walk(root):
                dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in SKIP_DIRS]
                for name in files + dirs:
                    checked += 1
                    n = _norm(Path(name).stem if name in files else name)
                    if all(w in n for w in words):
                        p = Path(folder) / name
                        if p not in seen:
                            seen.add(p)
                            try:
                                found.append((p.stat().st_mtime, p))
                            except OSError:
                                pass
                if time.time() - start > 8 or checked > 300_000:
                    break
        if not found:
            return f"No files matching {target!r} in Desktop, Documents, Downloads, Pictures, Music, Videos or OneDrive."
        found.sort(reverse=True)
        limit = value if 0 < value <= 25 else 8
        lines = [f"{p} (changed {datetime.fromtimestamp(t):%b %d %Y})" for t, p in found[:limit]]
        more = f" Showing the newest {limit} of {len(found)}." if len(found) > limit else ""
        return "Found:\n" + "\n".join(lines) + more

    def do_map_files(self, value: int = 0, **_) -> str:
        """Names only (never contents) of folders and files in Desktop, Documents and Downloads,
        two levels deep, for Ultron's brain view. JSON: {"folders": [{"name", "items": [...]}], "count"}."""
        limit = value if 0 < value <= 1000 else 300
        count, out = 0, []

        def visible(p: Path) -> bool:
            return not p.name.startswith(".") and p.name.lower() not in SKIP_DIRS and p.name.lower() != "desktop.ini"

        def children(folder: Path) -> list[Path]:
            try:
                return sorted((p for p in folder.iterdir() if visible(p)), key=lambda p: (not p.is_dir(), p.name.lower()))
            except OSError:
                return []

        roots = []  # Windows may keep Desktop or Documents in OneDrive instead of the user folder
        for top in ("Desktop", "Documents", "Downloads"):
            if (self.home / top).is_dir():
                roots.append((top, self.home / top))
            for drive in sorted(p for p in self.home.glob("OneDrive*") if p.is_dir()):
                if (drive / top).is_dir():
                    roots.append((f"{top} ({drive.name})", drive / top))
        for top, root in roots:
            items = []
            for child in children(root):
                if count >= limit:
                    break
                count += 1
                entry = {"name": child.name, "dir": child.is_dir()}
                if entry["dir"]:
                    inner = []
                    for grand in children(child):
                        if count >= limit:
                            break
                        count += 1
                        inner.append({"name": grand.name, "dir": grand.is_dir()})
                    entry["items"] = inner
                items.append(entry)
            out.append({"name": top, "items": items})
        return json.dumps({"folders": out, "count": count, "capped": count >= limit}, ensure_ascii=False)

    def do_open_file(self, target: str, **_) -> str:
        p = self.path(target)
        if p.is_dir():
            return self.do_open_folder(str(p))
        if p.suffix.lower() in BLOCKED_EXTENSIONS:
            raise Refused(f"{p.name} is a program or script, and I never run those. Ask me to open the app instead.")
        self.start_file(p)
        return f"Opened {p.name}."

    def do_open_folder(self, target: str, **_) -> str:
        p = self.path(target)
        if p.is_dir():
            self.start_file(p)
            return f"Opened the {p.name} folder."
        subprocess.Popen(f'explorer.exe /select,"{p}"')
        return f"Showing {p.name} in its folder."

    def start_file(self, p: Path) -> None:
        os.startfile(str(p))  # type: ignore[attr-defined]  # Windows only

    def do_move_file(self, target: str, destination: str, **_) -> str:
        src = self.path(target)
        dest_dir = self.path(destination)
        if self.protected(src):
            raise Refused(f"{src.name} is a protected folder, so I won't move it.")
        if not dest_dir.is_dir():
            raise Refused(f"{dest_dir} isn't a folder.")
        dest = dest_dir / src.name
        if dest.exists():
            raise Refused(f"There's already a {src.name} in {dest_dir.name}, so I didn't move it.")
        shutil.move(str(src), str(dest))
        return f"Moved {src.name} to {dest_dir}."

    def do_delete_file(self, target: str, **_) -> str:
        p = self.path(target)
        if self.protected(p):
            raise Refused(f"{p.name} is a protected folder, so I won't delete it.")
        self.recycle(p)
        if p.exists():
            raise Refused(f"Windows didn't move {p.name} to the Recycle Bin.")
        return f"Moved {p.name} to the Recycle Bin. You can restore it from there."

    def recycle(self, p: Path) -> None:
        import ctypes
        from ctypes import wintypes

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                        ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL),
                        ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]

        FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 0x4, 0x10, 0x40, 0x400
        op = SHFILEOPSTRUCTW(None, FO_DELETE, str(p) + "\0", None,
                             FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI, False, None, None)
        code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        if code:
            raise Refused(f"Windows couldn't recycle {p.name} (error {code}).")

    # ---- screen and power -----------------------------------------------------------

    def do_lock(self, **_) -> str:
        import ctypes

        ctypes.windll.user32.LockWorkStation()
        return "Locked the PC."

    def do_sleep(self, **_) -> str:
        subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"], creationflags=NO_WINDOW)
        return "Putting the PC to sleep."

    def do_restart(self, **_) -> str:
        self.power(["/r", "/t", "30"])
        return "Restarting the PC in 30 seconds. Say \"cancel the shutdown\" to stop it."

    def do_shutdown(self, **_) -> str:
        self.power(["/s", "/t", "30"])
        return "Shutting down the PC in 30 seconds. Say \"cancel the shutdown\" to stop it."

    def do_cancel_shutdown(self, **_) -> str:
        self.power(["/a"])
        return "Cancelled the shutdown."

    def power(self, flags: list[str]) -> None:
        subprocess.run(["shutdown.exe", *flags], timeout=15, creationflags=NO_WINDOW)


def _endpoint_volume(op: str, value: float = 0.0) -> float:
    """Windows master volume through the Core Audio COM API, with plain ctypes (no extra installs)."""
    import ctypes
    from ctypes import POINTER, byref, c_float, c_void_p, HRESULT, WINFUNCTYPE
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16), ("Data3", ctypes.c_uint16),
                    ("Data4", ctypes.c_ubyte * 8)]

    ole32 = ctypes.windll.ole32

    def guid(text: str) -> GUID:
        g = GUID()
        ole32.CLSIDFromString(ctypes.c_wchar_p(text), byref(g))
        return g

    def call(obj: c_void_p, index: int, *types_and_args):
        types, args = types_and_args[0::2], types_and_args[1::2]
        vtbl = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
        return WINFUNCTYPE(HRESULT, c_void_p, *types)(vtbl[index])(obj, *args)

    def release(obj: c_void_p) -> None:
        if obj:
            vtbl = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
            WINFUNCTYPE(ctypes.c_ulong, c_void_p)(vtbl[2])(obj)

    ole32.CoInitialize(None)
    enum, dev, vol = c_void_p(), c_void_p(), c_void_p()
    try:
        clsid = guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
        iid_enum = guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        iid_vol = guid("{5CDF2C82-841E-4546-9722-0CF74078229A}")
        hr = ole32.CoCreateInstance(byref(clsid), None, 0x17, byref(iid_enum), byref(enum))
        if hr:
            raise OSError(f"audio device list unavailable ({hr})")
        call(enum, 4, ctypes.c_int, 0, ctypes.c_int, 1, POINTER(c_void_p), byref(dev))  # default speakers
        call(dev, 3, POINTER(GUID), byref(iid_vol), wintypes.DWORD, 0x17, c_void_p, None,
             POINTER(c_void_p), byref(vol))
        if op == "set":
            call(vol, 7, c_float, c_float(value), c_void_p, None)  # SetMasterVolumeLevelScalar
            return value
        if op == "mute":
            call(vol, 14, wintypes.BOOL, int(value > 0.5), c_void_p, None)  # SetMute
            return value
        if op == "get_mute":
            muted = wintypes.BOOL()
            call(vol, 15, POINTER(wintypes.BOOL), byref(muted))  # GetMute
            return 1.0 if muted.value else 0.0
        level = c_float()
        call(vol, 9, POINTER(c_float), byref(level))  # GetMasterVolumeLevelScalar
        return level.value
    finally:
        release(vol)
        release(dev)
        release(enum)
        ole32.CoUninitialize()


# ---- talking to Ultron's server --------------------------------------------------------

def handle(pc: PC, command: dict) -> tuple[bool, str]:
    try:
        return True, pc.run(command["action"], command.get("args") or {})
    except Refused as exc:
        return False, str(exc)
    except Exception as exc:  # report, never crash the launcher
        LOG.exception("PC command failed: %s", command)
        return False, f"{type(exc).__name__}: {exc}"


def poll_forever(server_url: str, token: str, pc: PC | None = None, stop: threading.Event | None = None) -> None:
    import httpx

    pc = pc or PC()
    stop = stop or threading.Event()
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one poll every 20 s would flood launcher.log
    base = server_url.rstrip("/")
    headers = {"Authorization": f"Bearer {token}"}
    delay = 2.0
    with httpx.Client(timeout=40, headers=headers) as client:
        while not stop.is_set():
            try:
                r = client.get(base + "/pc/next", params={"wait": 20})
                r.raise_for_status()
                command = r.json().get("command")
                delay = 2.0
                if not command:
                    continue
                ok, result = handle(pc, command)
                LOG.info("PC %s %s -> %s", command["action"], command.get("args", {}).get("target", ""),
                         result[:120])
                client.post(f"{base}/pc/result/{command['id']}", json={"ok": ok, "result": result})
            except Exception as exc:  # server down, no internet, PC waking up
                LOG.info("PC control waiting for the server: %s", exc)
                stop.wait(delay)
                delay = min(delay * 2, 60)


def start(server_url: str, token: str) -> threading.Thread:
    """Start PC control in the background (called once by the launcher)."""
    t = threading.Thread(target=poll_forever, args=(server_url, token), name="pc-control", daemon=True)
    t.start()
    return t


def selftest() -> int:
    """Look-only check on the PC: changes nothing, opens nothing."""
    pc, ok = PC(), True
    for label, fn in (
        ("apps", lambda: f"{len(pc.list_apps())} apps found"),
        ("volume", pc.do_volume_status),
        ("windows", lambda: f"{len(pc.windows())} open windows"),
        ("files", lambda: " | ".join(pc.do_find_files("ultron").splitlines()[:3])),
        ("safety", lambda: _expect_refused(pc)),
    ):
        try:
            print(f"OK   {label}: {fn()}")
        except Exception as exc:
            ok = False
            print(f"FAIL {label}: {type(exc).__name__}: {exc}")
    return 0 if ok else 1


def _expect_refused(pc: PC) -> str:
    for action, args in (("open_file", {"target": "C:\\Windows\\System32\\cmd.exe"}),
                         ("delete_file", {"target": str(pc.home / "Documents")}),
                         ("run_command", {"target": "dir"})):
        try:
            pc.run(action, args)
        except Refused:
            continue
        raise AssertionError(f"{action} was not refused")
    return "unsafe commands are refused"


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    print(__doc__)
