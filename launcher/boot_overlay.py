"""Ultron's start-up dial in a see-through, borderless window over the desktop.

Started by ultron_launcher.py with the start-up page's address. Prints READY when the window is up and
BOOTED when the dial has flown into its heart (the screen is white); the launcher then shows the
interface (already loaded, hidden) and closes this window.
"""

from __future__ import annotations

import sys

import webview


class Api:
    def booted(self) -> None:
        print("BOOTED", flush=True)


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

        if form.InvokeRequired:
            form.Invoke(Action(apply))
        else:
            apply()
        DONE.append(when)
        print(f"see-through: colour key set ({when})", flush=True)
    except Exception as exc:
        print(f"see-through setup failed at {when}: {exc!r}", flush=True)


def handler(window, name):
    def on_event() -> None:  # takes nothing, so pywebview passes nothing
        see_through(window, name)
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
