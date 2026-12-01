"""Ultron launcher for Windows.

Runs quietly in the background from login (the Claude app doesn't need to be open).
Two things start Ultron: a double clap, or saying "Ultron power on". Then it:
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


def interface_command(cfg: configparser.SectionProxy, edge: str, query: str = "",
                      fullscreen: bool = True) -> list[str]:
    """Edge in app mode, full screen, with its own profile so the voice can start without a click."""
    url = hud_url(cfg, query)
    profile = hud_profile()
    size = ["--start-fullscreen"] if fullscreen else ["--window-position=0,0", "--window-size=%d,%d" % screen_size()]
    return [edge, f"--app={url}", *size, f"--user-data-dir={profile}",
            "--autoplay-policy=no-user-gesture-required", "--no-first-run", "--no-default-browser-check"]


def screen_size() -> tuple[int, int]:
    """The main screen in real pixels."""
    if sys.platform != "win32":
        return 1920, 1080
    import ctypes

    user32 = ctypes.windll.user32
    try:
        user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        pass
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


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
                          script: str = "boot_overlay.py") -> subprocess.Popen | None:
    """Plays the start-up dial in a see-through window over the desktop (boot_overlay.py).
    Returns the still-open overlay once the dial has flown in (screen white), or None if it couldn't run."""
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    exe = str(pythonw if pythonw.exists() else sys.executable)
    try:
        proc = subprocess.Popen([exe, str(HERE / script), hud_url(cfg, "?overlay&bootonly")],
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


def open_interface_test(cfg: configparser.SectionProxy, edge: str) -> None:
    """TEST (Claude's test copy, never Kyler's own start-up): open Edge hidden while the dial plays, so it is
    already full screen and loaded when the dial reaches white; then just show it. No wait on white, no
    slide into full screen, and Edge's "exit full screen" message runs out while it is hidden."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    state: dict = {"hwnd": None, "booted": False, "done": threading.Event()}

    def title(hwnd) -> str:
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, buf, 256)
        return buf.value

    def describe(when: str) -> None:
        r = wintypes.RECT()
        rows = []
        for hwnd in _edge_windows():
            if user32.IsWindowVisible(hwnd) or title(hwnd).startswith("Ultron"):
                user32.GetWindowRect(hwnd, ctypes.byref(r))
                rows.append(f"{hwnd} '{title(hwnd)[:30]}' vis={bool(user32.IsWindowVisible(hwnd))} "
                            f"{r.left},{r.top},{r.right},{r.bottom}")
        fg = user32.GetForegroundWindow()
        LOG.info("Test windows %s: front=%s '%s' | %s", when, fg, title(fg)[:30], " ; ".join(rows))

    for hwnd in _edge_windows():  # a hidden interface left over from an earlier test
        if title(hwnd).startswith("Ultron"):
            user32.PostMessageW(hwnd, 0x0010, 0, 0)
            LOG.info("Test: closed a leftover interface window")
            time.sleep(1.0)

    def launch() -> None:
      try:
        before = _edge_windows()
        si = subprocess.STARTUPINFO()
        si.dwFlags |= 1  # STARTF_USESHOWWINDOW
        si.wShowWindow = 0  # SW_HIDE
        subprocess.Popen(interface_command(cfg, edge, "?live&wait&fade=1.0"), startupinfo=si)
        t0 = time.monotonic()
        while not state["booted"] and time.monotonic() - t0 < 20:
            for hwnd in _edge_windows() - before:
                if user32.IsWindowVisible(hwnd):
                    user32.ShowWindow(hwnd, 0)
                    LOG.info("Test: hid a new Edge window %.2f s after opening it", time.monotonic() - t0)
                buf = ctypes.create_unicode_buffer(256)
                user32.GetWindowTextW(hwnd, buf, 256)
                if buf.value.startswith("Ultron") and not state["hwnd"]:
                    state["hwnd"] = hwnd
                    LOG.info("Test: found the hidden interface window (%s)", buf.value)
            time.sleep(0.002)
      finally:
        state["done"].set()

    LOG.info("Test copy of the start-up")
    overlay = play_start_up_overlay(cfg, on_ready=launch, script="boot_overlay_test.py")
    state["booted"] = True
    state["done"].wait(2)  # stop hiding Edge's windows before showing the interface
    describe("at the end of the dial")
    hwnd = state["hwnd"]
    if not hwnd:
        LOG.warning("Test: the hidden interface window wasn't found")
        bring_to_front()
    else:
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
        user32.ShowWindow(hwnd, 5)  # SW_SHOW
        user32.BringWindowToTop(hwnd)
        ok = bool(user32.SetForegroundWindow(hwnd))
        LOG.info("Test: showed the interface (%s)", "in front" if ok else "could not bring it to the front")
    if overlay:
        time.sleep(0.3)
        overlay.kill()
        LOG.info("Closed the start-up window")
    if hwnd:  # the interface only starts once it has the keyboard focus, so make sure it gets it
        for _ in range(20):
            if user32.GetForegroundWindow() == hwnd:
                break
            user32.keybd_event(0x12, 0, 0, 0)
            user32.keybd_event(0x12, 0, 2, 0)
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            time.sleep(0.05)
        LOG.info("Test: interface has the focus: %s", user32.GetForegroundWindow() == hwnd)
    time.sleep(1.0)
    describe("1 s later")


def open_interface(cfg: configparser.SectionProxy) -> None:
    if TEST_MODE.exists() and sys.platform == "win32":  # only for Claude's recorded test start-ups
        TEST_MODE.unlink()
        edge = find_edge()
        if edge and not ultron_window_open():
            open_interface_test(cfg, edge)
            return
    if ultron_window_open():  # Edge keeps running after its window closes, so look for the window itself
        LOG.info("Ultron is already open; bringing it to the front")
        bring_to_front(wait=2)
        return
    edge = find_edge()
    if edge:
        try:
            if remember_mic(hud_profile(), cfg["server_url"]):
                LOG.info("Edge will now remember the microphone for Ultron")
        except Exception as exc:
            LOG.warning("Couldn't save the microphone permission: %s", exc)
        overlay = play_start_up_overlay(cfg) if cfg.getboolean("see_through_start_up", fallback=True) else None
        LOG.info("Opening the interface in Edge")
        subprocess.Popen(interface_command(cfg, edge, "?live" if overlay else ""))
        bring_to_front()
        if overlay:
            time.sleep(1.0)  # the interface holds white for 1.6 s, so swap windows while both are white
            overlay.kill()
            LOG.info("Closed the start-up window")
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


TEST_FILE = HERE / "test_start.txt"
TEST_MODE = HERE / "test_mode.txt"  # with test_start.txt: use Claude's test copy of the start-up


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

    def on_audio(indata, frames, time_info, status) -> None:
        level = float(np.sqrt(np.mean(np.square(indata[:, 0]))))
        now = time.monotonic()
        loudest["level"] = max(loudest["level"], level)
        if now - loudest["since"] >= 30:  # a heartbeat in launcher.log, for tuning
            LOG.info("Mic: background %.5f, loudest %.5f in the last 30 s", detector.background(), loudest["level"])
            loudest.update(level=0.0, since=now)
        hit = detector.feed(level, now)
        if detector.last_note:
            LOG.info("Clap check: %s", detector.last_note)
            detector.last_note = ""
        if hit:
            trigger("double clap")

    if cfg.getboolean("wake_phrase_on", fallback=True) and sys.platform == "win32":
        threading.Thread(target=wake_phrase_loop, args=(cfg, trigger), daemon=True).start()
    if sys.platform == "win32":
        threading.Thread(target=test_file_loop, args=(trigger,), daemon=True).start()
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
    try:
        listen(cfg)
    except Exception:
        LOG.exception("Launcher stopped")
        raise


if __name__ == "__main__":
    main()

if __name__ == "ultron_launcher_fresh" and TEST_MODE.exists():
    LOG.info("Test: loaded the start-up code from disk")
