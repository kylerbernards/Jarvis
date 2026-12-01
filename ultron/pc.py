"""PC control: Ultron asks Kyler's Windows PC to do things.

The server never reaches into the PC. It keeps a small queue of commands; the PC
launcher (launcher/pc_control.py) asks for the next one, runs it and posts the result.

Safety rules (approved by Kyler 2026-12-01):
- Right away: open apps and websites, volume and mute, find files, open files or
  folders, lock the screen.
- Only after Kyler says yes: closing apps, moving or deleting files (Recycle Bin
  only), sleep, restart, shut down.
- Never: running commands or scripts, or anything outside Kyler's user folders.
  The PC side enforces this too, so a bad command from the server can't get through.
- A command the PC hasn't picked up within COMMAND_TTL seconds expires, so the PC
  never suddenly does something long after Kyler asked.
"""

from __future__ import annotations

import json
import secrets
import time
from datetime import datetime, timezone
from typing import Any, Callable

SAFE_ACTIONS = {
    "open_app", "open_website", "volume", "volume_status", "louder", "quieter", "mute", "unmute",
    "find_files", "map_files", "open_file", "open_folder", "lock", "cancel_shutdown",
}
RISKY_ACTIONS = {"close_app", "move_file", "delete_file", "sleep", "restart", "shutdown"}
ALL_ACTIONS = SAFE_ACTIONS | RISKY_ACTIONS

COMMAND_TTL = 60  # seconds a queued command stays valid
ONLINE_WINDOW = 45  # seconds since the PC last checked in to count as online
WAIT_FOR_RESULT = 15  # seconds the tool waits for the PC to answer

SCHEMA = """
CREATE TABLE IF NOT EXISTS pc_commands (
    id TEXT PRIMARY KEY,
    action TEXT NOT NULL,
    args TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',   -- queued, sent, done, failed, expired
    result TEXT NOT NULL DEFAULT '',
    created REAL NOT NULL,
    updated REAL NOT NULL
);
"""


def describe(action: str, args: dict[str, Any]) -> str:
    """Plain words for an approval card or text."""
    t, d = args.get("target", ""), args.get("destination", "")
    return {
        "close_app": f"close {t} on the PC",
        "move_file": f"move {t} to {d} on the PC",
        "delete_file": f"move {t} to the PC's Recycle Bin",
        "sleep": "put the PC to sleep",
        "restart": "restart the PC (30 second warning)",
        "shutdown": "shut down the PC (30 second warning)",
    }.get(action, f"{action} {t}".strip())


class PcControl:
    def __init__(self, store, clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep):
        self.store = store
        self.clock = clock
        self.sleep = sleep
        with store._lock:
            store._db.executescript(SCHEMA)
            store._db.commit()

    # ---- server side: queue -------------------------------------------------

    def _expire_old(self) -> None:
        self.store._exec(
            "UPDATE pc_commands SET status = 'expired', updated = ? WHERE status = 'queued' AND created < ?",
            (self.clock(), self.clock() - COMMAND_TTL),
        )

    def enqueue(self, action: str, args: dict[str, Any]) -> str:
        cid = secrets.token_hex(6)
        now = self.clock()
        self.store._exec(
            "INSERT INTO pc_commands (id, action, args, created, updated) VALUES (?, ?, ?, ?, ?)",
            (cid, action, json.dumps(args), now, now),
        )
        return cid

    def get(self, cid: str) -> dict | None:
        rows = self.store._all("SELECT * FROM pc_commands WHERE id = ?", (cid,))
        return rows[0] if rows else None

    def online(self) -> bool:
        seen = self.store.get("pc_last_seen", "")
        return bool(seen) and self.clock() - float(seen) < ONLINE_WINDOW

    def status(self) -> dict:
        seen = self.store.get("pc_last_seen", "")
        return {"online": self.online(),
                "last_seen": datetime.fromtimestamp(float(seen), timezone.utc).isoformat() if seen else ""}

    # ---- PC side: called by the launcher ------------------------------------

    def next_command(self) -> dict | None:
        """The oldest valid command for the PC, marked as sent. Also records that the PC is online."""
        self.store.set("pc_last_seen", str(self.clock()))
        self._expire_old()
        rows = self.store._all("SELECT * FROM pc_commands WHERE status = 'queued' ORDER BY created LIMIT 1")
        if not rows:
            return None
        row = rows[0]
        self.store._exec("UPDATE pc_commands SET status = 'sent', updated = ? WHERE id = ? AND status = 'queued'",
                         (self.clock(), row["id"]))
        return {"id": row["id"], "action": row["action"], "args": json.loads(row["args"])}

    def report(self, cid: str, ok: bool, result: str) -> bool:
        row = self.get(cid)
        if not row or row["status"] != "sent":
            return False
        self.store._exec("UPDATE pc_commands SET status = ?, result = ?, updated = ? WHERE id = ?",
                         ("done" if ok else "failed", result[:4000], self.clock(), cid))
        self.store.audit("pc", "pc_" + row["action"], f"{'ok' if ok else 'failed'}: {result[:200]}")
        return True

    # ---- run a command and wait for the answer ------------------------------

    def run(self, action: str, args: dict[str, Any], wait: float = WAIT_FOR_RESULT) -> str:
        if not self.online():
            return ("The PC isn't connected right now (it's off, asleep, or the Ultron launcher isn't running), "
                    "so I can't do that on it.")
        cid = self.enqueue(action, args)
        deadline = self.clock() + wait
        while self.clock() < deadline:
            row = self.get(cid)
            if row and row["status"] in ("done", "failed"):
                return row["result"] if row["status"] == "done" else f"The PC couldn't do it: {row['result']}"
            self.sleep(0.3)
        row = self.get(cid)
        if row and row["status"] == "queued":  # never picked up: cancel so it can't run late
            self.store._exec("UPDATE pc_commands SET status = 'expired', updated = ? WHERE id = ? AND status = 'queued'",
                             (self.clock(), cid))
            return "The PC didn't answer in time, so I cancelled that. It may be asleep."
        return "I sent that to the PC, but it hasn't confirmed yet."
