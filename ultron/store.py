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
CREATE TABLE IF NOT EXISTS lessons (
  id INTEGER PRIMARY KEY,
  lesson TEXT NOT NULL,
  source TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS feedback (
  id INTEGER PRIMARY KEY,
  rating TEXT NOT NULL,
  comment TEXT NOT NULL,
  context TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS improvements (
  id INTEGER PRIMARY KEY,
  idea TEXT NOT NULL,
  reason TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'proposed',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trades (
  id INTEGER PRIMARY KEY,
  key TEXT NOT NULL UNIQUE,
  ts TEXT NOT NULL DEFAULT '',
  bot TEXT NOT NULL DEFAULT '',
  asset TEXT NOT NULL DEFAULT '',
  side TEXT NOT NULL DEFAULT '',
  size TEXT NOT NULL DEFAULT '',
  price TEXT NOT NULL DEFAULT '',
  result TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bot_report_log (
  key TEXT PRIMARY KEY,
  date TEXT NOT NULL DEFAULT '',
  subject TEXT NOT NULL DEFAULT '',
  text TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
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
        cols = {r[1] for r in self._db.execute("PRAGMA table_info(facts)")}
        if "source" not in cols:  # older databases: facts didn't record where they came from
            self._db.execute("ALTER TABLE facts ADD COLUMN source TEXT NOT NULL DEFAULT 'conversation'")
        if "updated_at" not in cols:
            self._db.execute("ALTER TABLE facts ADD COLUMN updated_at TEXT")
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

    def remember(self, topic: str, fact: str, source: str = "conversation") -> int:
        """Save a fact. Saving the same fact twice keeps the first copy."""
        topic, fact = (topic.strip().lower() or "general"), fact.strip()
        same = self._all("SELECT id FROM facts WHERE lower(fact) = ?", (fact.lower(),))
        if same:
            return int(same[0]["id"])
        cur = self._exec(
            "INSERT INTO facts (topic, fact, created_at, source) VALUES (?, ?, ?, ?)",
            (topic, fact, _now(), source),
        )
        self.audit("ultron", "remember", f"{topic}: {fact} ({source})")
        return int(cur.lastrowid)

    def update_fact(self, fact_id: int, fact: str, source: str = "") -> bool:
        """Replace a fact that changed or was wrong (keeps its id and topic)."""
        old = self._all("SELECT fact, source FROM facts WHERE id = ?", (fact_id,))
        fact = fact.strip()
        if not old or not fact:
            return False
        self._exec("UPDATE facts SET fact = ?, source = ?, updated_at = ? WHERE id = ?",
                   (fact, source or old[0]["source"], _now(), fact_id))
        self.audit("ultron", "memory_updated", f"#{fact_id}: {old[0]['fact']} -> {fact}")
        return True

    def recall(self, query: str = "", limit: int = 50) -> list[dict]:
        if not query:
            return self._all("SELECT * FROM facts ORDER BY id DESC LIMIT ?", (limit,))
        like = f"%{query.lower()}%"
        return self._all(
            "SELECT * FROM facts WHERE lower(topic) LIKE ? OR lower(fact) LIKE ? ORDER BY id DESC LIMIT ?",
            (like, like, limit),
        )

    def forget(self, fact_id: int) -> bool:
        old = self._all("SELECT fact FROM facts WHERE id = ?", (fact_id,))
        cur = self._exec("DELETE FROM facts WHERE id = ?", (fact_id,))
        self.audit("ultron", "forget", f"#{fact_id}: {old[0]['fact'] if old else ''}")
        return cur.rowcount > 0

    def all_facts_text(self, limit: int = 200) -> str:
        rows = self._all("SELECT id, topic, fact, source FROM facts ORDER BY topic, id LIMIT ?", (limit,))
        noticed = lambda r: " (noticed, not told)" if r["source"] == "observed" else ""
        return "\n".join(f"- #{r['id']} [{r['topic']}] {r['fact']}{noticed(r)}" for r in rows)

    # ---- conversation history -----------------------------------------------

    def add_message(self, channel: str, role: str, content: str) -> None:
        self._exec(
            "INSERT INTO messages (channel, role, content, created_at) VALUES (?, ?, ?, ?)",
            (channel, role, content, _now()),
        )

    def messages_after(self, after_id: int = 0, limit: int = 200) -> list[dict]:
        """Every conversation message after an id, oldest first (self-tests left out)."""
        return self._all(
            "SELECT id, channel, role, content, created_at FROM messages WHERE id > ? AND channel != 'selftest' "
            "ORDER BY id LIMIT ?",
            (after_id, limit),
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

    # ---- learning: lessons, feedback, improvement ideas --------------------------

    def add_lesson(self, lesson: str, source: str = "self") -> int | None:
        lesson = lesson.strip()
        if not lesson:
            return None
        existing = self._all("SELECT id FROM lessons WHERE lower(lesson) = ?", (lesson.lower(),))
        if existing:
            return int(existing[0]["id"])
        cur = self._exec(
            "INSERT INTO lessons (lesson, source, created_at) VALUES (?, ?, ?)", (lesson, source, _now())
        )
        self.audit("ultron", "lesson_learned", lesson)
        return int(cur.lastrowid)

    def forget_lesson(self, lesson_id: int) -> bool:
        rows = self._all("SELECT lesson FROM lessons WHERE id = ?", (lesson_id,))
        if not rows:
            return False
        self._exec("DELETE FROM lessons WHERE id = ?", (lesson_id,))
        self.audit("kyler", "lesson_forgotten", rows[0]["lesson"])
        return True

    def lessons(self, limit: int = 60) -> list[dict]:
        return self._all("SELECT * FROM lessons ORDER BY id DESC LIMIT ?", (limit,))

    def lessons_text(self, limit: int = 60) -> str:
        return "\n".join(f"- {r['lesson']}" for r in reversed(self.lessons(limit)))

    def add_feedback(self, rating: str, comment: str = "", context: str = "") -> int:
        assert rating in {"good", "bad"}
        cur = self._exec(
            "INSERT INTO feedback (rating, comment, context, created_at) VALUES (?, ?, ?, ?)",
            (rating, comment.strip(), context[:2000], _now()),
        )
        self.audit("kyler", f"feedback_{rating}", comment)
        return int(cur.lastrowid)

    def feedback_since(self, since: str = "") -> list[dict]:
        return self._all("SELECT * FROM feedback WHERE created_at > ? ORDER BY id", (since,))

    def propose_improvement(self, idea: str, reason: str) -> int:
        existing = self._all(
            "SELECT id FROM improvements WHERE lower(idea) = ? AND status = 'proposed'", (idea.strip().lower(),)
        )
        if existing:
            return int(existing[0]["id"])
        cur = self._exec(
            "INSERT INTO improvements (idea, reason, created_at) VALUES (?, ?, ?)", (idea.strip(), reason.strip(), _now())
        )
        self.audit("ultron", "improvement_proposed", idea)
        return int(cur.lastrowid)

    def improvements(self, status: str = "proposed") -> list[dict]:
        return self._all("SELECT * FROM improvements WHERE status = ? ORDER BY id", (status,))

    def set_improvement_status(self, improvement_id: int, status: str) -> bool:
        assert status in {"proposed", "accepted", "rejected", "done"}
        cur = self._exec("UPDATE improvements SET status = ? WHERE id = ?", (status, improvement_id))
        return cur.rowcount > 0

    def audit_since(self, since: str = "", actions: tuple[str, ...] = ()) -> list[dict]:
        if actions:
            marks = ",".join("?" * len(actions))
            return self._all(
                f"SELECT * FROM audit WHERE at > ? AND action IN ({marks}) ORDER BY id", (since, *actions)
            )
        return self._all("SELECT * FROM audit WHERE at > ? ORDER BY id", (since,))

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


    # ---- Grok bot trades (read-only history; Ultron never places trades) -----

    TRADE_FIELDS = ("ts", "bot", "asset", "side", "size", "price", "result", "note")

    def add_trades(self, trades: list[dict]) -> int:
        """Save trades from bot reports; the same trade seen twice is stored once. Returns how many were new."""
        added = 0
        for t in trades:
            row = {f: " ".join(str(t.get(f, "") or "").split())[:200] for f in self.TRADE_FIELDS}
            if not (row["asset"] or row["note"]):
                continue
            key = "|".join(row[f].lower() for f in ("ts", "bot", "asset", "side", "size", "price"))
            cur = self._exec(
                "INSERT OR IGNORE INTO trades (key, ts, bot, asset, side, size, price, result, note, created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (key, *(row[f] for f in self.TRADE_FIELDS), _now()))
            added += cur.rowcount
        return added

    def trades(self, bot: str = "", limit: int = 100) -> list[dict]:
        if bot:
            return self._all("SELECT * FROM trades WHERE lower(bot) LIKE ? ORDER BY ts DESC, id DESC LIMIT ?",
                             (f"%{bot.lower()}%", limit))
        return self._all("SELECT * FROM trades ORDER BY ts DESC, id DESC LIMIT ?", (limit,))

    def log_report(self, key: str, date: str, subject: str, text: str) -> None:
        """Keep the raw report text so nothing is lost even if a trade was misread."""
        self._exec("INSERT OR IGNORE INTO bot_report_log (key, date, subject, text, created_at) VALUES (?,?,?,?,?)",
                   (key, date, subject, text[:20000], _now()))
