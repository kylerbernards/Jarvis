"""Ultron's long-term memory, conversation history, approvals queue and audit log.

Everything lives in one SQLite file so it is easy to back up.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS facts (
  id INTEGER PRIMARY KEY,
  topic TEXT NOT NULL,
  fact TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY,
  channel TEXT NOT NULL,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals (
  id TEXT PRIMARY KEY,
  action TEXT NOT NULL,
  payload TEXT NOT NULL,
  summary TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  created_at TEXT NOT NULL,
  decided_at TEXT,
  result TEXT
);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY,
  at TEXT NOT NULL,
  actor TEXT NOT NULL,
  action TEXT NOT NULL,
  detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kv (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str | Path = ":memory:"):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)
        self._db.commit()

    def _exec(self, sql: str, args: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._db.execute(sql, args)
            self._db.commit()
            return cur

    def _all(self, sql: str, args: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args).fetchall()]

    # ---- facts (long-term memory) -------------------------------------------

    def remember(self, topic: str, fact: str) -> int:
        cur = self._exec(
            "INSERT INTO facts (topic, fact, created_at) VALUES (?, ?, ?)",
            (topic.strip().lower(), fact.strip(), _now()),
        )
        self.audit("ultron", "remember", f"{topic}: {fact}")
        return int(cur.lastrowid)

    def recall(self, query: str = "", limit: int = 50) -> list[dict]:
        if not query:
            return self._all("SELECT * FROM facts ORDER BY id DESC LIMIT ?", (limit,))
        like = f"%{query.lower()}%"
        return self._all(
            "SELECT * FROM facts WHERE lower(topic) LIKE ? OR lower(fact) LIKE ? ORDER BY id DESC LIMIT ?",
            (like, like, limit),
        )

    def forget(self, fact_id: int) -> bool:
        cur = self._exec("DELETE FROM facts WHERE id = ?", (fact_id,))
        self.audit("ultron", "forget", str(fact_id))
        return cur.rowcount > 0

    def all_facts_text(self, limit: int = 200) -> str:
        rows = self._all("SELECT topic, fact FROM facts ORDER BY topic, id LIMIT ?", (limit,))
        return "\n".join(f"- [{r['topic']}] {r['fact']}" for r in rows)

    # ---- conversation history -----------------------------------------------

    def add_message(self, channel: str, role: str, content: str) -> None:
        self._exec(
            "INSERT INTO messages (channel, role, content, created_at) VALUES (?, ?, ?, ?)",
            (channel, role, content, _now()),
        )

    def history(self, channel: str, limit: int = 20) -> list[dict]:
        rows = self._all(
            "SELECT role, content FROM messages WHERE channel = ? ORDER BY id DESC LIMIT ?",
            (channel, limit),
        )
        rows.reverse()
        # The API needs the conversation to start with a user turn.
        while rows and rows[0]["role"] != "user":
            rows.pop(0)
        return rows

    # ---- approvals ------------------------------------------------------------

    def request_approval(self, action: str, payload: dict[str, Any], summary: str) -> str:
        approval_id = f"{secrets.randbelow(9000) + 1000}"
        while self.get_approval(approval_id):
            approval_id = f"{secrets.randbelow(9000) + 1000}"
        self._exec(
            "INSERT INTO approvals (id, action, payload, summary, created_at) VALUES (?, ?, ?, ?, ?)",
            (approval_id, action, json.dumps(payload), summary, _now()),
        )
        self.audit("ultron", "approval_requested", f"#{approval_id} {action}: {summary}")
        return approval_id

    def get_approval(self, approval_id: str) -> dict | None:
        rows = self._all("SELECT * FROM approvals WHERE id = ?", (approval_id,))
        if not rows:
            return None
        row = rows[0]
        row["payload"] = json.loads(row["payload"])
        return row

    def pending_approvals(self) -> list[dict]:
        rows = self._all("SELECT * FROM approvals WHERE status = 'pending' ORDER BY created_at")
        for r in rows:
            r["payload"] = json.loads(r["payload"])
        return rows

    def decide(self, approval_id: str, status: str, result: str = "") -> None:
        assert status in {"approved", "denied", "failed"}
        self._exec(
            "UPDATE approvals SET status = ?, decided_at = ?, result = ? WHERE id = ?",
            (status, _now(), result, approval_id),
        )
        self.audit("kyler" if status != "failed" else "ultron", f"approval_{status}", f"#{approval_id} {result}")

    # ---- audit log & key/value ------------------------------------------------

    def audit(self, actor: str, action: str, detail: str) -> None:
        self._exec(
            "INSERT INTO audit (at, actor, action, detail) VALUES (?, ?, ?, ?)",
            (_now(), actor, action, detail[:2000]),
        )

    def recent_audit(self, limit: int = 50) -> list[dict]:
        return self._all("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))

    def get(self, key: str, default: str = "") -> str:
        rows = self._all("SELECT value FROM kv WHERE key = ?", (key,))
        return rows[0]["value"] if rows else default

    def set(self, key: str, value: str) -> None:
        self._exec("INSERT INTO kv (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))
