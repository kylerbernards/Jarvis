"""Ultron's start-up dial in a see-through, borderless window over the desktop.

Started by ultron_launcher.py with the start-up page's address. Prints READY when the window is up and
BOOTED when the dial has flown into its heart (the screen is white); the launcher then shows the
interface (already loaded, hidden) and closes this window.
"""

from __future__ import annotations

import sys
import threading

import webview

# The window's web view is white until the page has drawn, and that showed as a white flash over the whole
# screen as the start-up began (recording 2026-12-01). With --fade-in the window stays off the screen until then.
FADE_IN = "--fade-in" in sys.argv[2:]
DIAG = "diag" in sys.argv[1]


class Api:
    def booted(self) -> None:
        print("BOOTED", flush=True)

    def diag(self, info: str) -> None:  # test runs only (the page address has "diag"): where the dial really is
        print(f"DIAG page {info}", flush=True)


DONE: list[str] = []


def see_through(window, when: str) -> None:
    """pywebview's "transparent" window is never see-through on Windows: it shows light grey behind the page
    (screen recordings 2026-11-30). Making black the window's see-through colour fixes that (Kyler approved)."""
    if DONE:
        return
    try:
        from System import Action
        from System.Drawing import Color
        from webview.platforms.winforms import BrowserView

        form = BrowserView.instances[window.uid]

        def apply() -> None:
            form.BackColor = Color.Black
            form.TransparencyKey = Color.Black
            if FADE_IN:  # park it off the screen until the page has drawn
                from System.Drawing import Point
                form.Location = Point(-32000, -32000)

        if form.InvokeRequired:
            form.Invoke(Action(apply))
        else:
            apply()
        DONE.append(when)
        print(f"see-through: colour key set ({when})", flush=True)
    except Exception as exc:
        print(f"see-through setup failed at {when}: {exc!r}", flush=True)


SHOWN: list[str] = []


def show(window, why: str) -> None:
    """Makes the window visible once the page has drawn its first frames (or after a few seconds, regardless)."""
    if SHOWN or not FADE_IN:
        return
    SHOWN.append(why)
    try:
        from System import Action
        from webview.platforms.winforms import BrowserView

        form = BrowserView.instances[window.uid]

        def apply() -> None:
            from System.Drawing import Point
            form.Location = Point(0, 0)

        form.Invoke(Action(apply))
        print(f"see-through: window shown ({why})", flush=True)
        if DIAG:
            b, c = form.Bounds, form.ClientSize
            print(f"DIAG window at {b.X},{b.Y} size {b.Width}x{b.Height} client {c.Width}x{c.Height}", flush=True)
    except Exception as exc:
        print(f"showing the window failed: {exc!r}", flush=True)


def handler(window, name):
    def on_event() -> None:  # takes nothing, so pywebview passes nothing
        see_through(window, name)
        if name == "loaded":
            threading.Timer(0.1, show, (window, "page drawn")).start()
        elif name == "before_show":
            threading.Timer(4.0, show, (window, "timeout")).start()
    return on_event


def main() -> None:
    url = sys.argv[1]
    try:
        screen = webview.screens[0]
        width, height = screen.width, screen.height
    except Exception:
        width, height = 1920, 1080
    window = webview.create_window(
        "Ultron start-up", url, js_api=Api(), x=0, y=0, width=width, height=height,
        frameless=True, transparent=True, on_top=True, easy_drag=False, resizable=False,
        background_color="#000000")
    for name in ("before_show", "shown", "loaded"):
        event = getattr(window.events, name, None)
        if event is not None:
            event += handler(window, name)
    webview.start(lambda: print("READY", flush=True), private_mode=True)
    del window


if __name__ == "__main__":
    main()
