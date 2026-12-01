"""Ultron's start-up dial in a see-through, borderless window over the desktop.

Started by ultron_launcher.py with the start-up page's address. Prints READY when the window is up and
BOOTED when the dial has flown into its heart (the screen is white); the launcher then opens the
interface on top and closes this window.
"""

from __future__ import annotations

import sys

import webview


class Api:
    def booted(self) -> None:
        print("BOOTED", flush=True)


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
    webview.start(lambda: print("READY", flush=True), private_mode=True)
    del window


if __name__ == "__main__":
    main()
