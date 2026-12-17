"""Ctrl+Shift+T opens the Atlas fusion ring in Obsidian, from any app (Kyler 2026-12-16).

It registers the keys with Windows as a system-wide hotkey, so they stop doing anything else
(in a browser they used to reopen a closed tab; Kyler chose to give that up).
It runs as its own small background process, started at login by install_windows.ps1, so it can
never get in the way of the clap launcher. Needs nothing installed beyond Python.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

RING_URL = "obsidian://open?vault=Ultron&file=Atlas%20Trading%2FFusion%20Ring"
MOD_SHIFT, MOD_CONTROL, MOD_NOREPEAT = 0x0004, 0x0002, 0x4000
VK_T = 0x54
WM_HOTKEY = 0x0312
HOTKEY_ID = 0x5254  # any number that is ours
LOG = logging.getLogger("ring_hotkey")


def open_ring() -> None:
    os.startfile(RING_URL)  # type: ignore[attr-defined]  # Windows only


def run() -> bool:
    """Blocks while the hotkey is ours. False when another program already holds Ctrl+Shift+T."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    if not user32.RegisterHotKey(None, HOTKEY_ID, MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, VK_T):
        LOG.warning("Ctrl+Shift+T is already taken by another program (or this helper is already running).")
        return False
    LOG.info("Ctrl+Shift+T now opens the fusion ring.")
    msg = wintypes.MSG()
    try:
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                try:
                    open_ring()
                    LOG.info("Opened the fusion ring.")
                except Exception:
                    LOG.exception("Couldn't open the fusion ring")
    finally:
        user32.UnregisterHotKey(None, HOTKEY_ID)
    return True


if __name__ == "__main__":
    logging.basicConfig(filename=str(Path(__file__).with_name("ring_hotkey.log")), level=logging.INFO,
                        format="%(asctime)s %(message)s")
    if sys.platform != "win32":
        sys.exit("Windows only.")
    run()
