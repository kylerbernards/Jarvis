"""Ultron launcher for Windows.

Runs quietly in the background from login (the Claude app doesn't need to be open).
Three things start Ultron: a double clap, saying "Ultron power on", or Ctrl+Space then Space (hold Ctrl, tap Space twice). Then it:
  1. plays a short acknowledgement tone,
  2. opens Ultron's interface full screen (start-up, then the core that greets you and listens).
Optional (off by default): read the brief aloud with the Windows voice, open the Claude app.

Settings live in launcher_config.ini next to this file (see launcher_config.example.ini).
Run once with --calibrate to see your microphone's levels.
"""

from __future__ import annotations

import argparse
import configparser
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

import httpx
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from clap import APPROVED_MIN_LEVEL, APPROVED_SENSITIVITY, ClapDetector  # noqa: E402

HERE = Path(__file__).parent
LOG = logging.getLogger("ultron-launcher")
SAMPLE_RATE = 16_000
BLOCK = 320  # 20 ms


def upgrade_config(path: Path) -> bool:
    """Older installs saved the first, too-sensitive clap settings (sensitivity 6, no min_level).
    Bring those up to the settings Kyler approved, leaving every other line as it is."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return False
    lines = text.splitlines()
    keys = {ln.split("=", 1)[0].strip().lower(): i for i, ln in enumerate(lines) if "=" in ln and not ln.lstrip().startswith(("#", ";"))}
    changed = False
    if "sensitivity" in keys:
        try:
            old = float(lines[keys["sensitivity"]].split("=", 1)[1])
        except ValueError:
            old = 0.0
        if old < APPROVED_SENSITIVITY and "min_level" not in keys:
            lines[keys["sensitivity"]] = f"sensitivity = {APPROVED_SENSITIVITY}"
            changed = True
    if "min_level" not in keys:
        at = keys.get("sensitivity", len(lines) - 1) + 1
        lines[at:at] = ["# Quietest sound that can count as a clap (0..1). 0.06 ignores talking and typing.",
                        f"min_level = {APPROVED_MIN_LEVEL}"]
        changed = True
    if changed:
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return changed


def load_config() -> configparser.SectionProxy:
    cfg = configparser.ConfigParser()
    try:
        if upgrade_config(HERE / "launcher_config.ini"):
            LOG.info("Updated launcher_config.ini to the approved clap settings")
    except Exception as exc:
        LOG.warning("Couldn't update launcher_config.ini: %s", exc)
    cfg.read(HERE / "launcher_config.ini", encoding="utf-8-sig")  # tolerate the BOM PowerShell adds
    if "ultron" not in cfg:
        sys.exit("Missing launcher_config.ini. Copy launcher_config.example.ini and fill it in.")
    return cfg["ultron"]


def beep() -> None:
    try:
        import winsound

        winsound.Beep(660, 90)
        winsound.Beep(880, 120)
    except Exception:
        pass


def speak(text: str) -> None:
    """Read text aloud with the built-in Windows voice (a custom voice comes later)."""
    try:
        import pyttsx3

        engine = pyttsx3.init()
        engine.setProperty("rate", 175)
        engine.say(text)
        engine.runAndWait()
    except Exception as exc:
        LOG.warning("Could not speak: %s", exc)


def open_claude(target: str) -> None:
    candidates = [target] if target else []
    candidates += ["claude://", os.path.expandvars(r"%LOCALAPPDATA%\AnthropicClaude\claude.exe")]
    for c in candidates:
        try:
            if c.endswith(".exe"):
                if Path(c).exists():
                    subprocess.Popen([c])
                    return
            else:
                os.startfile(c)  # type: ignore[attr-defined]
                return
        except Exception:
            continue
    LOG.warning("Could not open the Claude app; set claude_app in launcher_config.ini")


def find_edge() -> str | None:
    for c in (
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
    ):
        if Path(c).exists():
            return c
    return shutil.which("msedge")


def hud_url(cfg: configparser.SectionProxy, query: str = "") -> str:
    """The key travels after '#', so it never leaves this PC; the page saves it and hides it."""
    return cfg["server_url"].rstrip("/") + "/hud" + query + "#key=" + quote(cfg["token"], safe="")


def hud_profile() -> str:
    return os.path.expandvars(r"%LOCALAPPDATA%\UltronHUD")


def remember_mic(profile: str, server_url: str) -> bool:
    """Tell Ultron's own Edge profile that Ultron's page may always use the microphone, so Edge
    stops asking every time it opens. Only Ultron's page, only in Ultron's own profile."""
    import json
    from urllib.parse import urlsplit

    parts = urlsplit(server_url)
    if not parts.hostname:
        return False
    port = parts.port or (443 if parts.scheme == "https" else 80)
    pattern = f"{parts.scheme}://{parts.hostname}:{port},*"
    prefs_path = Path(profile) / "Default" / "Preferences"
    try:
        prefs = json.loads(prefs_path.read_text(encoding="utf-8")) if prefs_path.exists() else {}
    except (OSError, ValueError):
        return False
    mic = (prefs.setdefault("profile", {}).setdefault("content_settings", {})
           .setdefault("exceptions", {}).setdefault("media_stream_mic", {}))
    if mic.get(pattern, {}).get("setting") == 1:
        return False
    # Chromium time: microseconds since 1601-01-01
    mic[pattern] = {"last_modified": str(int((time.time() + 11644473600) * 1_000_000)), "setting": 1}
    prefs_path.parent.mkdir(parents=True, exist_ok=True)
    prefs_path.write_text(json.dumps(prefs), encoding="utf-8")
    return True


def interface_command(cfg: configparser.SectionProxy, edge: str, query: str = "") -> list[str]:
    """Edge in app mode, full screen, with its own profile so the voice can start without a click."""
    url = hud_url(cfg, query)
    profile = hud_profile()
    return [edge, f"--app={url}", "--start-fullscreen", f"--user-data-dir={profile}",
            "--autoplay-policy=no-user-gesture-required", "--no-first-run", "--no-default-browser-check"]


def _is_ultron_window(hwnd, title: str = "Ultron") -> bool:
    """A real, on-screen Edge window showing Ultron (not a closed one Edge keeps hidden in the background)."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    if not user32.IsWindowVisible(hwnd):
        return False
    buf = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(hwnd, buf, 256)
    if not (buf.value == title or buf.value.startswith(title + " ")):
        return False
    cloaked = wintypes.DWORD(0)
    try:
        ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
    except Exception:
        pass
    if cloaked.value:
        return False
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        name = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        k32.QueryFullProcessImageNameW(h, 0, name, ctypes.byref(size))
        return name.value.lower().endswith("msedge.exe")
    finally:
        k32.CloseHandle(h)


def ultron_window_open() -> bool:
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        if _is_ultron_window(hwnd):
            found.append(hwnd)
            return False
        return True

    ctypes.windll.user32.EnumWindows(each, 0)
    return bool(found)


def bring_to_front(title: str = "Ultron", wait: float = 15.0) -> bool:
    """Windows won't let a background program steal focus, so find Ultron's window and pull it forward
    (a tap of the Alt key is the standard way to be allowed to)."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        if _is_ultron_window(hwnd, title):
            found.append(hwnd)
            return False
        return True

    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        found.clear()
        user32.EnumWindows(each, 0)
        if found:
            hwnd = found[0]
            user32.keybd_event(0x12, 0, 0, 0)  # Alt down
            user32.keybd_event(0x12, 0, 2, 0)  # Alt up
            user32.ShowWindow(hwnd, 9 if user32.IsIconic(hwnd) else 5)  # restore if minimised, else show
            user32.BringWindowToTop(hwnd)
            ok = bool(user32.SetForegroundWindow(hwnd))
            LOG.info("Brought Ultron to the front" if ok else "Could not bring Ultron to the front")
            return ok
        time.sleep(0.3)
    LOG.warning("Ultron's window didn't appear")
    return False


def play_start_up_overlay(cfg: configparser.SectionProxy, on_ready=None,
                          script: str = "boot_overlay.py", query: str = "?overlay&bootonly", extra: tuple[str, ...] = (),
                          on_drawn: threading.Event | None = None) -> subprocess.Popen | None:
    """Plays the start-up dial in a see-through window over the desktop (boot_overlay.py).
    Returns the still-open overlay once the dial has flown in (screen white), or None if it couldn't run."""
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    exe = str(pythonw if pythonw.exists() else sys.executable)
    try:
        proc = subprocess.Popen([exe, str(HERE / script), hud_url(cfg, query), *extra],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as exc:
        LOG.warning("See-through start-up unavailable: %s", exc)
        return None
    result: dict[str, bool] = {}

    def read() -> None:
        for line in proc.stdout:  # type: ignore[union-attr]
            line = line.strip()
            if line in ("READY", "BOOTED"):
                result[line] = True
                LOG.info("Start-up window: %s", line)
                if line == "READY" and on_ready:
                    threading.Thread(target=on_ready, daemon=True).start()
                if line == "BOOTED":
                    return
            elif line:
                LOG.warning("Start-up window: %s", line)
                if on_drawn is not None and line.startswith("see-through: window shown"):
                    on_drawn.set()

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    reader.join(timeout=40)
    if result.get("BOOTED"):
        return proc
    LOG.warning("See-through start-up didn't finish (%s, exit code %s); opening the interface with its own start-up",
                "it never appeared" if not result.get("READY") else "it closed early" if proc.poll() is not None else "timed out",
                proc.poll())
    proc.kill()
    return None


def kill_ultron_page() -> None:
    """Stops Ultron's own Edge (the one with the UltronHUD profile), never Kyler's normal Edge.
    A start-up that gave up left the interface running invisible: it still heard Kyler and talked (2026-12-01)."""
    if sys.platform != "win32":
        return
    cmd = ("Get-CimInstance Win32_Process -Filter \"name='msedge.exe'\" | "
           "Where-Object { $_.CommandLine -like '*UltronHUD*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }")
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", cmd], timeout=20,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        LOG.info("Stopped Ultron's leftover hidden page")
    except Exception as exc:
        LOG.warning("Couldn't stop Ultron's leftover page: %s", exc)


_EDGE_PIDS: dict[int, bool] = {}


def _edge_windows() -> set[int]:
    """Every top-level Edge window, shown or not (fast enough to run every few milliseconds)."""
    import ctypes
    from ctypes import wintypes

    user32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    found: set[int] = set()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        cls = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, cls, 64)
        if cls.value == "Chrome_WidgetWin_1":
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value not in _EDGE_PIDS:
                is_edge = False
                h = k32.OpenProcess(0x1000, False, pid.value)
                if h:
                    name = ctypes.create_unicode_buffer(1024)
                    size = wintypes.DWORD(1024)
                    k32.QueryFullProcessImageNameW(h, 0, name, ctypes.byref(size))
                    k32.CloseHandle(h)
                    is_edge = name.value.lower().endswith("msedge.exe")
                _EDGE_PIDS[pid.value] = is_edge
            if _EDGE_PIDS[pid.value]:
                found.add(hwnd)
        return True

    user32.EnumWindows(each, 0)
    return found


DIAL_SECONDS = 12.8  # start-up window READY -> dial reaches white is 12.3-12.5 s (launcher.log, 2026-11-30)
SMOOTH_START_UP = True  # Kyler's start-up: Edge opens hidden behind the dial (3 clean recorded runs in a row, 2026-12-01)


TEST_QUERY: list[str] = []  # extra page flags, only filled during a test start (test_mode.txt)

# The start-up loading sound (Kyler's design, 2026-12-02): about 6.5 s of sound while the dial loads, a tiny chime when it
# reaches 100, quiet (peak under -6 dB) and cut off when the dial hands over. Switched on after 3 clean recorded PC
# test starts (2026-12-01); the dial itself is untouched.
START_UP_SOUND = True
START_UP_SOUND_FILE = HERE / "startup_sound.wav"
SOUND_THIS_START = False


def play_start_up_sound() -> None:
    try:
        import winsound

        winsound.PlaySound(str(START_UP_SOUND_FILE), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        LOG.info("Start-up sound: playing")
    except Exception as exc:
        LOG.warning("Start-up sound unavailable: %s", exc)


def stop_start_up_sound() -> None:
    try:
        import winsound

        winsound.PlaySound(None, winsound.SND_PURGE)
    except Exception:
        pass


def open_interface_smooth(cfg: configparser.SectionProxy, edge: str, boot_query: str = "?overlay&bootonly") -> bool:
    """The see-through dial over the desktop, then the interface (approved by Kyler 2026-11-30).

    Edge is opened hidden as soon as the dial appears, so by the time the dial has flown into white the
    interface is already loaded and full screen; it is then just shown. That keeps the white to well under a
    second, and Edge's slide into full screen and its "exit full screen" message happen while it is hidden.
    The page (?live&wait) only starts its fade and greeting once it has the keyboard focus.
    Returns False if the start-up window couldn't run (then nothing has been opened yet)."""
    import ctypes

    user32 = ctypes.windll.user32
    state: dict = {"hwnd": None, "booted": False, "launched": False, "done": threading.Event()}

    def title(hwnd) -> str:  # InternalGetWindowText never waits on a busy Edge (GetWindowText can)
        buf = ctypes.create_unicode_buffer(256)
        user32.InternalGetWindowText(hwnd, buf, 256)
        return buf.value

    drawn = threading.Event()
    # Edge flashed a white window as the dial appeared when both opened at once, and its "exit full screen"
    # message showed for a frame (recordings 2026-12-01). So Edge opens once the dial is on screen, and every
    # new Edge window is see-through until it is shown.
    faded: set[int] = set()

    def launch() -> None:
        ready_at = time.time()
        drawn.wait(4)  # the dial is on screen
        if SOUND_THIS_START:
            play_start_up_sound()
        try:
            before = _edge_windows()
            si = subprocess.STARTUPINFO()
            si.dwFlags |= 1  # STARTF_USESHOWWINDOW
            si.wShowWindow = 0  # SW_HIDE
            at = int((ready_at + DIAL_SECONDS) * 1000)  # when the dial will reach white, on this PC's clock
            subprocess.Popen(interface_command(cfg, edge, f"?live&wait&fade=1.0&at={at}"), startupinfo=si)
            state["launched"] = True
            hidden: list[float] = []
            t0 = time.monotonic()
            while not state["booted"] and time.monotonic() - t0 < 40:
                for hwnd in _edge_windows() - before:  # keep Edge's new windows hidden until the dial is done
                    if hwnd not in faded:  # see-through from birth, so not even one frame shows
                        faded.add(hwnd)
                        user32.SetWindowLongW(hwnd, -20, user32.GetWindowLongW(hwnd, -20) | 0x80000)  # WS_EX_LAYERED
                        user32.SetLayeredWindowAttributes(hwnd, 0, 0, 2)  # LWA_ALPHA 0
                    if user32.IsWindowVisible(hwnd):
                        user32.ShowWindowAsync(hwnd, 0)  # never wait on a busy Edge, or its pop-ups slip through
                        hidden.append(round(time.monotonic() - t0, 2))
                    if not state["hwnd"] and title(hwnd).startswith("Ultron"):
                        state["hwnd"] = hwnd
                time.sleep(0.002)
            if hidden:
                LOG.info("Kept %d of Edge's windows hidden during the dial (first at %.2f s, last at %.2f s)",
                         len(hidden), hidden[0], hidden[-1])
        finally:
            state["done"].set()

    overlay = play_start_up_overlay(cfg, on_ready=launch, query=boot_query + "".join(TEST_QUERY), extra=("--fade-in",), on_drawn=drawn)
    state["booted"] = True
    if not state["launched"]:
        return False
    state["done"].wait(2)
    hwnd = state["hwnd"]
    if not hwnd:
        LOG.warning("The interface window wasn't found; stopping the hidden page and opening it normally")
        if overlay:
            overlay.kill()
        kill_ultron_page()  # otherwise it keeps listening and talking with no window
        time.sleep(1.0)
        return False
    user32.keybd_event(0x12, 0, 0, 0)  # Alt tap: lets us bring a window forward
    user32.keybd_event(0x12, 0, 2, 0)
    for h in faded:  # the dial is white over everything now, so make Edge solid again underneath it
        user32.SetLayeredWindowAttributes(h, 0, 255, 2)
        user32.SetWindowLongW(h, -20, user32.GetWindowLongW(h, -20) & ~0x80000)
    user32.ShowWindow(hwnd, 5)  # SW_SHOW
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    stop_start_up_sound()  # the sound ends with the dial's loading
    if overlay:
        time.sleep(0.3)  # the interface is white too, so swap while both are white
        overlay.kill()
        LOG.info("Closed the start-up window")
    for _ in range(20):  # the interface waits for the keyboard focus before it fades in
        if user32.GetForegroundWindow() == hwnd:
            break
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.05)
    LOG.info("Showed the interface (%s)", "in front" if user32.GetForegroundWindow() == hwnd else "NOT in front")
    return True


SERVER_WAIT = 60.0  # seconds to wait for the server (Railway restarts, Wi-Fi coming back) before giving up


def wait_for_server(cfg: configparser.SectionProxy, wait: float = SERVER_WAIT, pause: float = 2.0) -> bool:
    """True as soon as the server answers (anything below 500); retries until `wait` runs out.
    Stops the dial from playing into a dead page when the server restarts or the PC has no internet yet."""
    url = cfg["server_url"].rstrip("/") + "/health"
    end = time.monotonic() + wait
    while True:
        try:
            if httpx.get(url, timeout=4).status_code < 500:
                return True
        except Exception:
            pass
        if time.monotonic() >= end:
            return False
        time.sleep(pause)


class MicWatch:
    """Notices a muted or disconnected mic: dead silence (below DEAD_LEVEL) for DEAD_BEATS heartbeats in a row.
    update() returns True once per silence, so Ultron warns Kyler a single time, and again only after the mic came back."""
    DEAD_LEVEL = 0.0005
    DEAD_BEATS = 2  # 2 x 30 s

    def __init__(self) -> None:
        self.quiet = 0
        self.warned = False

    def update(self, loudest: float) -> bool:
        if loudest >= self.DEAD_LEVEL:
            self.quiet = 0
            self.warned = False
            return False
        self.quiet += 1
        if self.quiet >= self.DEAD_BEATS and not self.warned:
            self.warned = True
            return True
        return False


def open_interface(cfg: configparser.SectionProxy) -> None:
    if ultron_window_open():  # Edge keeps running after its window closes, so look for the window itself
        LOG.info("Ultron is already open; bringing it to the front")
        bring_to_front(wait=2)
        return
    if not wait_for_server(cfg):
        LOG.error("Ultron's server didn't answer for %.0f s; not opening the interface", SERVER_WAIT)
        speak("I can't reach my server right now. Check the internet and clap again.")
        return
    edge = find_edge()
    if edge and BRAIN_TEST.exists():  # Claude's recorded check of the brain view (Kyler OK'd 2026-12-01)
        BRAIN_TEST.unlink()
        record_brain_demo(cfg, edge)
        return
    if edge:
        try:
            if remember_mic(hud_profile(), cfg["server_url"]):
                LOG.info("Edge will now remember the microphone for Ultron")
        except Exception as exc:
            LOG.warning("Couldn't save the microphone permission: %s", exc)
        TEST_QUERY.clear()  # a test's flags never carry over to a real start-up
        test = TEST_MODE.exists()
        if test:
            TEST_MODE.unlink()
            TEST_QUERY.append("&diag")  # test copy only: report where the dial really is
        global SOUND_THIS_START
        SOUND_THIS_START = START_UP_SOUND or (test and START_UP_SOUND_FILE.exists())
        smooth = SMOOTH_START_UP or test
        if (smooth and cfg.getboolean("see_through_start_up", fallback=True) and sys.platform == "win32"
                and open_interface_smooth(cfg, edge, SOLID_DIAL)):
            return
        if cfg.getboolean("see_through_start_up", fallback=True) and not smooth:  # the start-up as it was before
            overlay = play_start_up_overlay(cfg, script="boot_overlay_old.py")
            if overlay:
                LOG.info("Opening the interface in Edge")
                subprocess.Popen(interface_command(cfg, edge, "?live"))
                bring_to_front()
                time.sleep(1.0)  # the interface holds white for 1.6 s, so swap windows while both are white
                overlay.kill()
                LOG.info("Closed the start-up window")
                return
        LOG.info("Opening the interface in Edge with its own start-up")
        subprocess.Popen(interface_command(cfg, edge))
        bring_to_front()
        return
    import webbrowser

    webbrowser.open(hud_url(cfg))


def fresh():
    """This file as it is on disk now, so updates to the start-up take effect without a restart."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("ultron_launcher_fresh", HERE / "ultron_launcher.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def close_ultron_windows() -> int:
    """Closes open Ultron windows (used before a test start-up, so each test starts from scratch)."""
    if sys.platform != "win32":
        return 0
    import ctypes
    from ctypes import wintypes

    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        if _is_ultron_window(hwnd):
            found.append(hwnd)
        return True

    ctypes.windll.user32.EnumWindows(each, 0)
    for hwnd in found:
        ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
    if found:
        time.sleep(1.5)
    return len(found)


def start_up(cfg: configparser.SectionProxy, busy: threading.Event) -> None:
    try:
        beep()
        if cfg.getboolean("open_interface", fallback=True):
            try:
                live = fresh()
            except Exception as exc:
                LOG.warning("Couldn't load the latest start-up code, using the running one: %s", exc)
                live = sys.modules[__name__]
            live.open_interface(cfg)
        if cfg.getboolean("open_claude", fallback=False):
            open_claude(cfg.get("claude_app", ""))
        if not cfg.getboolean("speak", fallback=False):
            return  # the interface greets you itself
        try:
            r = httpx.post(
                cfg["server_url"].rstrip("/") + "/brief",
                headers={"Authorization": f"Bearer {cfg['token']}"},
                timeout=90,
            )
            r.raise_for_status()
            text = r.json()["text"]
        except Exception as exc:
            LOG.error("Brief failed: %s", exc)
            text = "I'm awake, but I can't reach my server right now."
        print("\n" + text + "\n", flush=True)
        if cfg.getboolean("speak", fallback=True):
            speak(text)
    finally:
        time.sleep(cfg.getfloat("cooldown", fallback=8.0))  # one start per trigger, even if both fire
        busy.clear()


def is_wake(line: str) -> bool:
    return line.strip().upper().startswith("WAKE")


def wake_phrase_loop(cfg: configparser.SectionProxy, trigger) -> None:
    """Runs Windows' offline speech recognizer (wake_phrase.ps1) and triggers on "Ultron power on"."""
    script = HERE / "wake_phrase.ps1"
    phrase = cfg.get("wake_phrase", fallback="Ultron power on")
    confidence = cfg.get("wake_confidence", fallback="0.6")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    while True:
        try:
            proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
                 "-Phrase", phrase, "-MinConfidence", confidence],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, creationflags=flags)
            for line in proc.stdout:  # type: ignore[union-attr]
                if is_wake(line):
                    LOG.info("Heard the wake phrase (%s)", line.strip())
                    trigger("wake phrase")
                elif line.strip() == "READY":
                    LOG.info('Listening for "%s"', phrase)
                elif line.strip():
                    LOG.warning("Wake phrase: %s", line.strip())
        except Exception as exc:
            LOG.warning("Wake phrase listener stopped: %s", exc)
        time.sleep(5)  # restart it if it ever stops


BRAIN_TEST = HERE / "test_brain.txt"  # with test_start.txt: open the brain-view demo instead and record it


def record_brain_demo(cfg: configparser.SectionProxy, edge: str) -> None:
    """Opens the interface with the silent brain-view demo (?demo=brain) and keeps recording to the end.
    test_start.txt already records the first 26 s; this records the next 34 s, so only one recorder runs."""
    from screen_record import record

    subprocess.Popen(interface_command(cfg, edge, "?live&novid&demo=brain"))
    bring_to_front()
    folder = HERE / "recordings" / (time.strftime("%Y%m%d-%H%M%S") + "-brain-part2")

    def later() -> None:
        time.sleep(26.5)
        record(folder, seconds=34.0, log=LOG)

    threading.Thread(target=later, daemon=True).start()
    LOG.info("Opened the brain-view demo for a recorded check")


TEST_FILE = HERE / "test_start.txt"
# the more solid start-up dial: dark face, every line drawn (Kyler approved 2026-12-01 after 3 clean recordings)
SOLID_DIAL = "?overlay&bootonly&solid&center"
TEST_MODE = HERE / "test_mode.txt"  # with test_start.txt: Claude's recorded test of the new start-up


def test_file_loop(trigger) -> None:
    """Claude can start Ultron for a check by dropping test_start.txt into this folder; that start-up
    is also recorded (screen_record.py) so Claude can see it frame by frame."""
    while True:
        try:
            if TEST_FILE.exists():
                TEST_FILE.unlink()
                if close_ultron_windows():
                    LOG.info("Closed the open Ultron window for a fresh test")
                from screen_record import record

                record(HERE / "recordings" / time.strftime("%Y%m%d-%H%M%S"), log=LOG)
                trigger("test file")
        except Exception as exc:
            LOG.warning("Test start-up failed: %s", exc)
        time.sleep(0.5)


def hotkey_loop(trigger, window: float = 0.7) -> None:
    """Ctrl held + Space tapped twice within `window` seconds starts Ultron (Kyler 2026-12-10).
    Polls the key state, so it needs no extra install and works while any app has focus."""
    import ctypes

    down = ctypes.windll.user32.GetAsyncKeyState
    was_down, last = False, 0.0
    while True:
        time.sleep(0.015)
        space = bool(down(0x20) & 0x8000)
        if space and not was_down and down(0x11) & 0x8000:
            now = time.monotonic()
            if now - last < window:
                last = 0.0
                trigger("Ctrl+Space twice")
            else:
                last = now
        was_down = space


def start_pc_control(cfg: configparser.SectionProxy) -> bool:
    """Let Ultron open apps, change the volume, find files... on this PC (see pc_control.py)."""
    try:
        import pc_control

        pc_control.start(cfg["server_url"], cfg["token"])
        LOG.info("PC control on.")
        return True
    except Exception:  # never stop the clap launcher because of PC control
        LOG.exception("PC control couldn't start")
        return False


def listen(cfg: configparser.SectionProxy) -> None:
    import sounddevice as sd  # needs a microphone; imported here so the rest can be tested anywhere

    detector = ClapDetector(sensitivity=cfg.getfloat("sensitivity", fallback=APPROVED_SENSITIVITY),
                            min_level=cfg.getfloat("min_level", fallback=APPROVED_MIN_LEVEL),
                            max_clap_len=cfg.getfloat("max_clap_len", fallback=0.2),
                            max_mismatch=cfg.getfloat("max_mismatch", fallback=8.0))
    busy = threading.Event()
    lock = threading.Lock()

    def trigger(why: str) -> None:
        with lock:
            if busy.is_set():
                return
            busy.set()
        LOG.info("Starting Ultron (%s)", why)
        threading.Thread(target=start_up, args=(cfg, busy), daemon=True).start()

    loudest = {"level": 0.0, "since": time.monotonic()}
    mic_watch = MicWatch()

    def on_audio(indata, frames, time_info, status) -> None:
        level = float(np.sqrt(np.mean(np.square(indata[:, 0]))))
        now = time.monotonic()
        loudest["level"] = max(loudest["level"], level)
        if now - loudest["since"] >= 30:  # a heartbeat in launcher.log, for tuning
            LOG.info("Mic: background %.5f, loudest %.5f in the last 30 s", detector.background(), loudest["level"])
            if mic_watch.update(loudest["level"]):
                # log only: Ultron must never speak on its own (Kyler 2026-12-02: it "tried talking" with no tab open)
                LOG.warning("The microphone has been silent for a minute: muted or unplugged?")
            loudest.update(level=0.0, since=now)
        hit = detector.feed(level, now)
        if detector.last_note:
            LOG.info("Clap check: %s", detector.last_note)
            detector.last_note = ""
        if hit:
            trigger("double clap")

    if cfg.getboolean("wake_phrase_on", fallback=True) and sys.platform == "win32":
        threading.Thread(target=wake_phrase_loop, args=(cfg, trigger), daemon=True).start()
    if cfg.getboolean("hotkey_on", fallback=True) and sys.platform == "win32":
        threading.Thread(target=hotkey_loop, args=(trigger,), daemon=True).start()
    if sys.platform == "win32":
        threading.Thread(target=test_file_loop, args=(trigger,), daemon=True).start()
    if cfg.getboolean("pc_control_on", fallback=True) and sys.platform == "win32":
        start_pc_control(cfg)
    LOG.info("Listening for a double clap. Ctrl+C to stop.")
    with sd.InputStream(channels=1, samplerate=SAMPLE_RATE, blocksize=BLOCK, dtype="float32", callback=on_audio):
        while True:
            time.sleep(1)


def calibrate(seconds: int = 10) -> None:
    import sounddevice as sd

    print(f"Recording {seconds}s. Stay quiet for 5 seconds, then clap a few times.")
    audio = sd.rec(seconds * SAMPLE_RATE, samplerate=SAMPLE_RATE, channels=1, dtype="float32")
    sd.wait()
    blocks = audio[: len(audio) // BLOCK * BLOCK, 0].reshape(-1, BLOCK)
    levels = np.sqrt(np.mean(np.square(blocks), axis=1))
    quiet = float(np.median(levels[: len(levels) // 2]))
    peak = float(levels.max())
    print(f"Background level {quiet:.5f}, loudest clap {peak:.5f}, ratio {peak / max(quiet, 1e-5):.1f}x, "
          f"raw peak {float(np.abs(audio).max()):.4f}")
    print("Set sensitivity a bit below that ratio (default 12).")


def main() -> None:
    handlers: list[logging.Handler] = [logging.FileHandler(HERE / "launcher.log", encoding="utf-8")]
    if sys.stdout is not None:  # pythonw has no console
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", handlers=handlers)
    parser = argparse.ArgumentParser()
    parser.add_argument("--calibrate", action="store_true")
    parser.add_argument("--test", action="store_true", help="Run the startup once without clapping")
    args = parser.parse_args()
    if args.calibrate:
        calibrate()
        return
    try:
        cfg = load_config()
    except Exception:
        LOG.exception("Could not read launcher_config.ini")
        raise
    if args.test:
        busy = threading.Event()
        busy.set()
        start_up(cfg, busy)
        return
    if not ultron_window_open():
        kill_ultron_page()  # an invisible leftover Ultron page would keep listening and talking
    try:
        listen(cfg)
    except Exception:
        LOG.exception("Launcher stopped")
        raise


if __name__ == "__main__":
    main()
