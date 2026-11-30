"""Ultron clap launcher for Windows.

Runs quietly in the background from login. Clap twice and it:
  1. plays a short acknowledgement tone,
  2. fetches the startup brief from Ultron's server and reads it aloud,
  3. opens the Claude desktop app so you can keep talking.

Settings live in launcher_config.ini next to this file (see launcher_config.example.ini).
Run once with --calibrate to see your microphone's levels.
"""

from __future__ import annotations

import argparse
import configparser
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import numpy as np
import sounddevice as sd

sys.path.insert(0, str(Path(__file__).parent))
from clap import ClapDetector  # noqa: E402

HERE = Path(__file__).parent
LOG = logging.getLogger("ultron-launcher")
SAMPLE_RATE = 16_000
BLOCK = 320  # 20 ms


def load_config() -> configparser.SectionProxy:
    cfg = configparser.ConfigParser()
    cfg.read(HERE / "launcher_config.ini", encoding="utf-8")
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


def start_up(cfg: configparser.SectionProxy, busy: threading.Event) -> None:
    try:
        beep()
        if cfg.getboolean("open_claude", fallback=True):
            open_claude(cfg.get("claude_app", ""))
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
        busy.clear()


def listen(cfg: configparser.SectionProxy) -> None:
    detector = ClapDetector(sensitivity=cfg.getfloat("sensitivity", fallback=6.0))
    busy = threading.Event()

    def on_audio(indata, frames, time_info, status) -> None:
        level = float(np.sqrt(np.mean(np.square(indata[:, 0]))))
        if detector.feed(level, time.monotonic()) and not busy.is_set():
            busy.set()
            LOG.info("Double clap heard")
            threading.Thread(target=start_up, args=(cfg, busy), daemon=True).start()

    LOG.info("Listening for a double clap. Ctrl+C to stop.")
    with sd.InputStream(channels=1, samplerate=SAMPLE_RATE, blocksize=BLOCK, dtype="float32", callback=on_audio):
        while True:
            time.sleep(1)


def calibrate(seconds: int = 10) -> None:
    print(f"Recording {seconds}s. Stay quiet for 5 seconds, then clap a few times.")
    audio = sd.rec(seconds * SAMPLE_RATE, samplerate=SAMPLE_RATE, channels=1, dtype="float32")
    sd.wait()
    blocks = audio[: len(audio) // BLOCK * BLOCK, 0].reshape(-1, BLOCK)
    levels = np.sqrt(np.mean(np.square(blocks), axis=1))
    quiet = float(np.median(levels[: len(levels) // 2]))
    peak = float(levels.max())
    print(f"Background level {quiet:.4f}, loudest clap {peak:.4f}, ratio {peak / max(quiet, 1e-4):.1f}x")
    print("Set sensitivity a bit below that ratio (default 6).")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    parser = argparse.ArgumentParser()
    parser.add_argument("--calibrate", action="store_true")
    parser.add_argument("--test", action="store_true", help="Run the startup once without clapping")
    args = parser.parse_args()
    if args.calibrate:
        calibrate()
        return
    cfg = load_config()
    if args.test:
        busy = threading.Event()
        busy.set()
        start_up(cfg, busy)
        return
    listen(cfg)


if __name__ == "__main__":
    main()
