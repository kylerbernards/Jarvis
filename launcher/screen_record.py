"""Records the screen during a test start-up, so Claude can see exactly what Kyler sees
(see-through dial, white hand-over, Edge) without asking Kyler to film it.

Only runs when a start-up is triggered by the test file (test_start.txt). Frames are small PNGs in
launcher/recordings/<time>/, named by milliseconds since the trigger. Windows only, no extra installs.
"""

from __future__ import annotations

import struct
import threading
import time
import zlib
from pathlib import Path

import numpy as np


def _png(path: Path, rgb: np.ndarray) -> None:
    h, w, _ = rgb.shape
    raw = b"".join(b"\x00" + rgb[y].tobytes() for y in range(h))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def grab(shrink: int = 4) -> np.ndarray:
    """The whole primary screen (including see-through and always-on-top windows), shrunk."""
    import ctypes
    from ctypes import wintypes

    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    try:
        user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))  # real pixels, not scaled ones
    except Exception:
        pass
    w, h = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    ow, oh = max(1, w // shrink), max(1, h // shrink)
    screen = user32.GetDC(0)
    mem = gdi32.CreateCompatibleDC(screen)
    bmp = gdi32.CreateCompatibleBitmap(screen, ow, oh)
    old = gdi32.SelectObject(mem, bmp)
    try:
        gdi32.SetStretchBltMode(mem, 4)  # HALFTONE: smooth shrink
        gdi32.StretchBlt(mem, 0, 0, ow, oh, screen, 0, 0, w, h, 0x00CC0020 | 0x40000000)  # SRCCOPY|CAPTUREBLT

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                        ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                        ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                        ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]

        bi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), ow, -oh, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(ow * oh * 4)
        gdi32.GetDIBits(mem, bmp, 0, oh, buf, ctypes.byref(bi), 0)
    finally:
        gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(0, screen)
    bgra = np.frombuffer(buf.raw, dtype=np.uint8).reshape(oh, ow, 4)
    return np.ascontiguousarray(bgra[:, :, 2::-1])


def record(folder: Path, seconds: float = 26.0, every: float = 0.2, log=None) -> threading.Thread:
    """Starts recording in the background and returns the thread."""
    folder.mkdir(parents=True, exist_ok=True)

    def run() -> None:
        t0 = time.monotonic()
        n = 0
        while (now := time.monotonic() - t0) < seconds:
            try:
                _png(folder / f"f_{int(now * 1000):06d}.png", grab())
                n += 1
            except Exception as exc:  # never let recording break a start-up
                if log:
                    log.warning("Screen recording stopped: %s", exc)
                return
            time.sleep(max(0.0, every - (time.monotonic() - t0 - now)))
        if log:
            log.info("Recorded %d frames to %s", n, folder.name)

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t
