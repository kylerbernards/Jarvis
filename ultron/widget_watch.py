"""Watchdog for Kyler's Atlas iPhone widget: when new trading numbers land, refresh the widget.

Atlas writes its results into the Dashboard note. Every 15 seconds this looks at the confirmed (FACT)
columns of that note's table. When they change, it starts the Claude scheduled task that updates
the widget. No AI runs here, and it never trades or changes a note.

Off unless both WIDGET_FIRE_URL and WIDGET_FIRE_TOKEN are set on the server. They come from the
task's API trigger on claude.ai. The token is a secret: it belongs only in the server's variables.
"""

from __future__ import annotations

import hashlib
import json
import re

import httpx

from .atlas import DASH_NOTE, _table
from .config import Settings
from .notes import Notes
from .store import Store

CHECK_INTERVAL_SECONDS = 15  # it only reads one small local file
MAX_TRIES = 3  # per set of numbers, so a wrong token doesn't get retried forever
FIRE_HOST = "https://api.anthropic.com/"  # the token is never sent anywhere else
API_VERSION = "2026-10-21"


def fingerprint(text: str) -> str:
    """A hash of the live-days table without its estimate and replay columns; "" when there is no table."""
    headers, rows = _table(text, "Day")
    keep = [i for i, h in enumerate(headers) if not re.search(r"\best\b|replay", h)]
    facts = [[row[i] for i in keep if i < len(row)] for row in rows]
    return hashlib.sha256(json.dumps(facts).encode()).hexdigest() if facts else ""


def fire(settings: Settings) -> None:
    """Start the widget's scheduled task. Raises when Claude doesn't accept the call."""
    response = httpx.post(
        settings.widget_fire_url,
        headers={"Authorization": f"Bearer {settings.widget_fire_token}", "anthropic-version": API_VERSION},
        json={},
        timeout=30,
    )
    response.raise_for_status()


def check(settings: Settings, store: Store, notes: Notes) -> bool:
    """One look at the note. True when it started a widget update.

    New numbers must look the same on two checks in a row, so a half-synced note never counts.
    The first check after setup also starts an update, which shows that the link works.
    """
    if not settings.widget_watch_configured:
        return False
    path = notes.root / DASH_NOTE
    if not path.is_file():
        return False
    now = fingerprint(path.read_text(encoding="utf-8", errors="replace"))
    if not now or now == store.get("widget.sent"):
        return False
    if now != store.get("widget.pending"):
        store.set("widget.pending", now)
        store.set("widget.tries", "0")
        return False
    tries = int(store.get("widget.tries", "0"))
    if tries >= MAX_TRIES:
        return False
    store.set("widget.tries", str(tries + 1))
    if not settings.widget_fire_url.startswith(FIRE_HOST):
        raise ValueError(f"WIDGET_FIRE_URL must start with {FIRE_HOST}")
    fire(settings)
    store.set("widget.sent", now)
    store.audit("ultron", "widget_update", "New Atlas numbers: started the widget update.")
    return True
