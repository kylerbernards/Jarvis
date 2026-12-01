"""Everything Ultron can do, in one place, with the approval rules built in.

Low-risk actions run immediately. Anything that sends, deletes or spends is
queued as an approval and only runs after Kyler says yes (see execute_approval).
Both the always-on agent and the Claude-app connector use this class, so the
rules are the same everywhere.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any, Callable
from zoneinfo import ZoneInfo

from . import info
from .config import Settings
from .icloud.calendar import ICloudCalendar
from .icloud.mail import ICloudMail
from .canvas import Canvas, CanvasError
from .notes import NoteError, Notes
from .pc import ALL_ACTIONS as PC_ACTIONS, RISKY_ACTIONS as PC_RISKY, PcControl, describe as pc_describe
from .spotify import Spotify
from .store import Store

log = logging.getLogger(__name__)

# Actions that always need Kyler's yes first.
# Changing an event Kyler made (not one Ultron made) also asks first.
RISKY_ACTIONS = {"send_email", "trash_email", "delete_event", "change_event", "delete_reminder"}


class NotConfigured(RuntimeError):
    pass


def parse_when(text: str, tz: ZoneInfo) -> datetime:
    """Parse an ISO-8601 date or datetime ('2026-12-01T15:00' or '2026-12-01')."""
    text = text.strip()
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"Use ISO format like 2026-12-01T15:00, got {text!r}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt


class Ultron:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        mail: ICloudMail | None = None,
        calendar: ICloudCalendar | None = None,
        weather_fn: Callable[[], list[dict]] | None = None,
        news_fn: Callable[[], list[dict]] | None = None,
        hourly_fn: Callable[[], list[dict]] | None = None,
        week_weather_fn: Callable[[], list[dict]] | None = None,
        spotify: Spotify | None = None,
        canvas: Canvas | None = None,
    ):
        self.settings = settings
        self.store = store
        self.tz = ZoneInfo(settings.timezone)
        if mail is None and settings.icloud_configured:
            mail = ICloudMail(settings.icloud_username, settings.icloud_app_password)
        if calendar is None and settings.icloud_configured:
            calendar = ICloudCalendar(settings.icloud_username, settings.icloud_app_password, settings.timezone)
        self.spotify = spotify or Spotify(settings, store)
        self.canvas = canvas or Canvas(settings)
        self.notes = Notes(settings)
        self.pc = PcControl(store)
        self._mail = mail
        self._calendar = calendar
        self._weather_fn = weather_fn or (lambda: info.weather(settings.lat, settings.lon, periods=4))
        self._news_fn = news_fn or (lambda: info.headlines(5))
        self._hourly_fn = hourly_fn or (lambda: info.weather_hourly(settings.lat, settings.lon, 8))
        self._week_weather_fn = week_weather_fn or (lambda: info.weather(settings.lat, settings.lon, periods=14))

    @property
    def mail(self) -> ICloudMail:
        if not self._mail:
            raise NotConfigured("iCloud isn't connected yet: set ICLOUD_USERNAME and ICLOUD_APP_PASSWORD.")
        return self._mail

    @property
    def calendar(self) -> ICloudCalendar:
        if not self._calendar:
            raise NotConfigured("iCloud isn't connected yet: set ICLOUD_USERNAME and ICLOUD_APP_PASSWORD.")
        return self._calendar

    def now(self) -> datetime:
        return datetime.now(self.tz)

    # ---- mail ------------------------------------------------------------------

    def list_email(self, unread_only: bool = True, limit: int = 10, folder: str = "INBOX") -> list[dict]:
        return self.mail.list_messages(folder, unread_only, min(limit, 50))

    def search_email(self, query: str, limit: int = 10, folder: str = "INBOX") -> list[dict]:
        return self.mail.search(query, folder, min(limit, 50))

    def read_email(self, uid: str, folder: str = "INBOX") -> dict:
        return self.mail.read_message(uid, folder)

    def mark_email_read(self, uid: str, folder: str = "INBOX") -> str:
        self.mail.mark_read(uid, folder)
        self.store.audit("ultron", "mark_read", f"{folder}/{uid}")
        return "Marked read."

    def file_email(self, uid: str, destination: str, folder: str = "INBOX") -> str:
        self.mail.move_message(uid, destination, folder)
        self.store.audit("ultron", "file_email", f"{folder}/{uid} -> {destination}")
        return f"Moved to {destination}."

    def draft_email(self, to: str, subject: str, body: str, cc: str = "") -> str:
        self.mail.save_draft(to, subject, body, cc)
        self.store.audit("ultron", "draft_email", f"to {to}: {subject}")
        return "Draft saved in your iCloud Drafts folder."

    def send_email(self, to: str, subject: str, body: str, cc: str = "") -> str:
        summary = f"Send email to {to}{' (cc ' + cc + ')' if cc else ''}: \"{subject}\""
        return self._ask("send_email", {"to": to, "subject": subject, "body": body, "cc": cc}, summary)

    def trash_email(self, uid: str, folder: str = "INBOX") -> str:
        msg = self.mail.read_message(uid, folder)
        summary = f"Delete email from {msg['from']}: \"{msg['subject']}\""
        return self._ask("trash_email", {"uid": uid, "folder": folder}, summary)

    # ---- calendar ----------------------------------------------------------------
    # Kyler doesn't use Apple Reminders: "remind me" requests become calendar events.

    def list_events(self, start: str = "", days: int = 1) -> list[dict]:
        begin = parse_when(start, self.tz) if start else datetime.combine(self.now().date(), datetime.min.time(), self.tz)
        return self.calendar.events(begin, begin + timedelta(days=max(1, min(days, 31))))

    def calendar_events(self, days_back: int = 7, days_ahead: int = 30) -> list[dict]:
        """Events around today, for the brain view: uid, title, start, end, calendar,
        location, made_by_ultron."""
        today = datetime.combine(self.now().date(), datetime.min.time(), self.tz)
        events = self.calendar.events(today - timedelta(days=max(0, days_back)), today + timedelta(days=max(1, days_ahead)))
        keys = ("uid", "title", "start", "end", "calendar", "location", "made_by_ultron")
        return [{k: e.get(k, False if k == "made_by_ultron" else "") for k in keys} for e in events]

    def _when_text(self, start: Any, end: Any = None) -> str:
        """'Thursday, December 3, 7:00 to 8:00 PM' in Kyler's time zone."""
        if isinstance(start, str):
            start = parse_when(start, self.tz) if len(start) > 10 else date.fromisoformat(start)
        if isinstance(end, str) and end:
            end = parse_when(end, self.tz) if len(end) > 10 else date.fromisoformat(end)
        if not isinstance(start, datetime):
            return f"{start:%A, %B} {start.day}, all day"
        start = start.astimezone(self.tz)
        day = f"{start:%A, %B} {start.day}"

        def clock(t: datetime) -> str:
            return f"{t.hour % 12 or 12}:{t:%M}"

        if isinstance(end, datetime):
            end = end.astimezone(self.tz)
            if end.date() == start.date():
                if (start.hour < 12) == (end.hour < 12):
                    return f"{day}, {clock(start)} to {clock(end)} {end:%p}"
                return f"{day}, {clock(start)} {start:%p} to {clock(end)} {end:%p}"
        return f"{day}, {clock(start)} {start:%p}"

    def add_event(
        self,
        title: str,
        start: str,
        end: str = "",
        notes: str = "",
        location: str = "",
        calendar: str = "",
        repeat: str = "",
        alert_minutes: int = 15,
        text_me: bool = False,
    ) -> str:
        """Add an event right away (Ultron's own, so it can change it freely later).
        A date with no time ('2026-12-03') makes an all-day event. No end = 1 hour."""
        start = start.strip()
        if len(start) == 10:
            begin: date | datetime = date.fromisoformat(start)
            finish: date | datetime = date.fromisoformat(end.strip()[:10]) + timedelta(days=1) if end.strip() else begin + timedelta(days=1)
        else:
            begin = parse_when(start, self.tz)
            finish = parse_when(end, self.tz) if end.strip() else begin + timedelta(hours=1)
        alert = alert_minutes if alert_minutes is not None and alert_minutes >= 0 else None
        uid = self.calendar.add_event(
            title, begin, finish, notes, location, calendar or None,
            tentative=False, repeat=repeat, alert_minutes=alert, text_me=text_me,
        )
        self.store.audit("ultron", "add_event", f"{title} {start}-{end} {repeat}".strip())
        shown_end = finish if isinstance(finish, datetime) else None
        msg = f"Added '{title}' on {self._when_text(begin, shown_end)}"
        if repeat:
            msg += f", repeating ({repeat})"
        if alert is not None:
            msg += ", with an alert " + ("at the start" if alert == 0 else f"{alert} minutes before")
        if text_me:
            msg += ", and I'll text you then"
        return msg + f". (id {uid})"

    def _event_changes(
        self, ev: dict, start: str, end: str, occurrence_start: str
    ) -> tuple[timedelta | None, timedelta | None]:
        """Turn a new start/end into a shift and a new length for the stored event.
        occurrence_start is the start of the occurrence Kyler means (repeating events)."""
        base = (occurrence_start or ev["start"]).strip()
        start, end = start.strip(), end.strip()
        all_day = bool(ev.get("all_day")) or len(base) == 10
        shift = duration = None
        if start:
            if all_day or len(start) == 10:
                shift = date.fromisoformat(start[:10]) - date.fromisoformat(base[:10])
            else:
                shift = parse_when(start, self.tz) - parse_when(base, self.tz)
        if end:
            ref = start or base
            if all_day:
                duration = date.fromisoformat(end[:10]) - date.fromisoformat(ref[:10]) + timedelta(days=1)
            else:
                duration = parse_when(end, self.tz) - parse_when(ref, self.tz)
            if duration <= timedelta(0):
                raise ValueError("Event end must be after start")
        return (shift or None), duration

    def change_event(
        self,
        uid: str,
        title: str = "",
        start: str = "",
        end: str = "",
        location: str = "",
        notes: str = "",
        occurrence_start: str = "",
    ) -> str:
        """Move, rename or change an event. Ultron's own events change right away;
        events Kyler made only change after Kyler approves. Moving a repeating event
        moves the whole series."""
        ev = self.calendar.get_event(uid)
        shift, duration = self._event_changes(ev, start, end, occurrence_start)
        changes = {
            "title": title or None,
            "location": location or None,
            "notes": notes or None,
            "shift": shift.total_seconds() if shift else None,
            "duration": duration.total_seconds() if duration is not None else None,
        }
        if not any(v is not None for v in changes.values()):
            return "Nothing to change: give a new title, start, end, location or notes."
        what = []
        if title:
            what.append(f"rename to '{title}'")
        if start:
            what.append(f"move to {self._when_text(start, end or None)}")
        elif end:
            what.append(f"end at {self._when_text(end)}")
        if location:
            what.append(f"location {location}")
        if notes:
            what.append("update notes")
        summary = f"Change '{ev['title']}' ({self._when_text(ev['start'], ev.get('end'))}): {', '.join(what)}"
        if ev.get("repeats"):
            summary += " (every repeat)"
        if not ev.get("made_by_ultron"):
            return self._ask("change_event", {"uid": uid, **changes}, summary)
        self._apply_change(uid, changes)
        self.store.audit("ultron", "change_event", summary)
        return f"Done: {summary}."

    def _apply_change(self, uid: str, changes: dict) -> None:
        self.calendar.update_event(
            uid,
            title=changes.get("title"),
            notes=changes.get("notes"),
            location=changes.get("location"),
            shift=timedelta(seconds=changes["shift"]) if changes.get("shift") else None,
            duration=timedelta(seconds=changes["duration"]) if changes.get("duration") is not None else None,
        )

    def delete_event(self, uid: str, title: str = "") -> str:
        try:
            ev = self.calendar.get_event(uid)
            label = f"'{ev['title']}' ({self._when_text(ev['start'], ev.get('end'))})"
            if ev.get("repeats"):
                label += ", every repeat"
        except Exception:
            label = title or uid
        return self._ask("delete_event", {"uid": uid}, f"Delete calendar event {label}")

    def calendar_self_test(self) -> str:
        """Prove writing works against the real iCloud calendar: add a test event, move
        and rename it, read it back the same way Kyler's own changes are read, then
        delete it. Returns "ok" or what failed. No alert, so the iPhone stays quiet."""
        cal = self.calendar
        day = self.now().date() + timedelta(days=2)
        start = datetime.combine(day, datetime.min.time(), self.tz).replace(hour=3)
        window = (start - timedelta(hours=1), start + timedelta(hours=4))
        uid = cal.add_event("Ultron calendar self-test", start, start + timedelta(minutes=15),
                            notes="Ultron is testing its calendar access; it deletes this itself.")
        step = "add"
        try:
            found = [e for e in cal.events(*window) if e["uid"] == uid]
            if not found:
                return "failed: added event not found"
            step = "move"
            cal.update_event(uid, title="Ultron calendar self-test (moved)", shift=timedelta(hours=1))
            found = [e for e in cal.events(*window) if e["uid"] == uid]
            if not found or not found[0]["title"].endswith("(moved)"):
                return "failed: change not seen"
            if parse_when(found[0]["start"], self.tz) != start + timedelta(hours=1):
                return f"failed: moved to {found[0]['start']}"
            step = "delete"
        finally:
            try:
                cal.delete_event(uid)
            except Exception as exc:
                return f"failed at {step}; cleanup failed: {exc}"
        if any(e["uid"] == uid for e in cal.events(*window)):
            return "failed: deleted event still there"
        return "ok"

    # ---- reminders (Kyler doesn't use them; kept only for old callers) ----------

    def list_reminders(self, include_completed: bool = False) -> list[dict]:
        return self.calendar.reminders(include_completed)

    def add_reminder(self, title: str, due: str = "", notes: str = "", list_name: str = "") -> str:
        uid = self.calendar.add_reminder(title, parse_when(due, self.tz) if due else None, notes, list_name or None)
        self.store.audit("ultron", "add_reminder", f"{title} due {due or 'none'}")
        return f"Reminder added: {title} (id {uid})."

    def complete_reminder(self, uid: str) -> str:
        self.calendar.complete_reminder(uid)
        self.store.audit("ultron", "complete_reminder", uid)
        return "Marked done."

    def delete_reminder(self, uid: str, title: str = "") -> str:
        return self._ask("delete_reminder", {"uid": uid}, f"Delete reminder {title or uid}")

    # ---- memory ------------------------------------------------------------------

    def remember(self, topic: str, fact: str, source: str = "conversation") -> str:
        fid = self.store.remember(topic, fact, source)
        self.sync_memory_note()
        return f"Noted (#{fid})."

    def correct_memory(self, fact_id: int, fact: str) -> str:
        if not self.store.update_fact(fact_id, fact, source="conversation"):
            return f"No memory #{fact_id}."
        self.sync_memory_note()
        return f"Memory #{fact_id} updated."

    def forget_memory(self, fact_id: int) -> str:
        """Only when Kyler asks Ultron to forget something (it's Ultron's own memory, not Kyler's files)."""
        if not self.store.forget(fact_id):
            return f"No memory #{fact_id}."
        self.sync_memory_note()
        return f"Forgotten (#{fact_id})."

    def sync_memory_note(self) -> None:
        """Keep the "Ultron/Memory" note in Kyler's Obsidian vault in step with saved facts."""
        if not self.notes.root.exists():  # vault not set up on this server
            return
        try:
            self.notes.write_memory_note(self.store.recall("", limit=1000))
        except OSError as exc:
            self.store.audit("ultron", "tool_error", f"memory note: {exc}")

    def recall(self, query: str = "") -> list[dict]:
        return self.store.recall(query)

    # ---- the brain view: everything Ultron knows, as one graph ---------------------------

    def brain_graph(self) -> dict:
        """Notes from the Obsidian vault plus Ultron's saved memories. More sources (Canvas,
        calendar, ...) plug in here one at a time; each fails on its own."""
        g = self.notes.graph() if self.notes.root.exists() else {"nodes": [], "links": []}
        ids = {n["id"] for n in g["nodes"]}
        try:
            facts = self.store.recall("", limit=400)
        except Exception:
            facts = []
        if facts:
            hub = "mem:"
            g["nodes"].append({"id": hub, "label": "Ultron's memory", "kind": "folder", "folder": ""})
            if "Ultron/Memory.md" in ids:
                g["links"].append({"source": hub, "target": "Ultron/Memory.md"})
            for topic in sorted({(f.get("topic") or "general").lower() for f in facts}):
                g["nodes"].append({"id": f"mem:{topic}", "label": f"{topic.capitalize()} memories", "kind": "folder", "folder": "Ultron's memory"})
                g["links"].append({"source": hub, "target": f"mem:{topic}"})
            for f in facts:
                fid, text = f"mem:{f.get('id')}", str(f.get("fact", ""))
                label = text if len(text) <= 42 else text[:40].rsplit(" ", 1)[0] + "…"
                how = " I noticed this from your accounts." if f.get("source") == "observed" else " You told me this."
                g["nodes"].append({"id": fid, "label": label, "kind": "memory", "folder": "Ultron's memory",
                                   "text": text + how, "source": f.get("source") or "conversation"})
                g["links"].append({"source": f"mem:{(f.get('topic') or 'general').lower()}", "target": fid})
        try:
            self._brain_canvas(g)
        except Exception:
            log.warning("Canvas left out of the brain view", exc_info=True)
        try:
            self._brain_calendar(g)
        except Exception:
            log.warning("Calendar left out of the brain view", exc_info=True)
        return g

    def _brain_calendar(self, g: dict) -> None:
        """The last week and next month of calendar events, read live from iCloud every time the
        brain opens (so Kyler's own edits show up). An event that names a class or a vault folder
        ("MATH 241 midterm") also links to it."""
        import re

        events = self.calendar_events(days_back=7, days_ahead=30)
        if not events:
            return
        squash = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
        targets = [(squash(n["label"]), n["id"]) for n in g["nodes"]
                   if (n["kind"] in ("folder", "course") or n.get("hub")) and not str(n["id"]).startswith(("mem:", "cal:"))
                   and len(squash(n["label"])) >= 4]
        hub = "cal:"
        g["nodes"].append({"id": hub, "label": "Calendar", "kind": "folder", "folder": ""})
        seen: set[str] = set()
        for e in sorted(events, key=lambda e: str(e.get("start") or ""))[:120]:
            eid = f"cal:{e.get('uid')}:{e.get('start')}"
            if eid in seen:
                continue
            seen.add(eid)
            try:
                when = self._when_text(e.get("start"), e.get("end"))
            except Exception:
                when = str(e.get("start") or "")
            text = when + "."
            if e.get("location"):
                text += f" At {e['location']}."
            if e.get("calendar"):
                text += f" On your {e['calendar']} calendar."
            if e.get("made_by_ultron"):
                text += " I added this one."
            title = e.get("title") or "Untitled event"
            g["nodes"].append({"id": eid, "label": title, "kind": "event", "folder": "Calendar",
                               "text": text, "start": str(e.get("start") or "")})
            g["links"].append({"source": hub, "target": eid})
            t = squash(title)
            for key, nid in targets:
                if key in t:
                    g["links"].append({"source": nid, "target": eid})
                    break

    def _brain_canvas(self, g: dict) -> None:
        """Canvas classes and their upcoming and missing work (read-only). A class joins the vault
        folder or hub note with the same name, so "show me MATH 241" brings both up together."""
        import re

        if not self.canvas.configured:
            return
        courses = self.canvas.courses()
        if not courses:
            return
        code_re = re.compile(r"\b([A-Z]{2,4})\s*(\d{3}[A-Z]?)\b")
        squash = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
        vault = {}
        for n in g["nodes"]:
            if n["kind"] == "folder" or n.get("hub"):
                vault.setdefault(squash(n["label"]), n)
        hub = "canvas:"
        g["nodes"].append({"id": hub, "label": "Canvas", "kind": "folder", "folder": ""})
        by_name = {}
        for c in courses:
            m = code_re.search(c.get("code") or "") or code_re.search(c.get("name") or "")
            short = f"{m.group(1)} {m.group(2)}" if m else (c.get("code") or c["name"])
            grade = ""
            if c.get("grade") or c.get("score") is not None:
                grade = " Current grade " + " ".join(str(x) for x in (
                    c.get("grade"), f"({c['score']:g}%)" if isinstance(c.get("score"), (int, float)) else None) if x) + "."
            about = f"{c['name']} on Canvas.{grade}"
            node = vault.get(squash(short))
            if node is not None:
                node["extra"] = about
            else:
                node = {"id": f"canvas:c:{c['id']}", "label": short, "kind": "course", "hub": True,
                        "folder": "Canvas", "text": about}
                g["nodes"].append(node)
            g["links"].append({"source": hub, "target": node["id"]})
            by_name[c["name"]] = node
        work = [(a, False) for a in self.canvas.upcoming(14)]
        try:
            work += [(a, True) for a in self.canvas.missing()]
        except Exception:
            log.warning("Canvas missing work left out of the brain view", exc_info=True)
        seen = {n["id"] for n in g["nodes"]}
        for a, missing in work:
            parent = by_name.get(a.get("course", ""))
            aid = f"canvas:a:{a.get('course', '')}:{a.get('title', '')}"
            if aid in seen:
                continue
            seen.add(aid)
            pts = a.get("points")
            text = (f"Missing. It was due {a.get('due_text') or 'earlier'}." if missing
                    else f"Due {a.get('due_text') or 'soon'}.")
            if isinstance(pts, (int, float)):
                text += f" Worth {pts:g} points."
            g["nodes"].append({"id": aid, "label": a.get("title") or "Untitled", "kind": "assignment",
                               "folder": parent["label"] if parent else "Canvas", "text": text,
                               "due": a.get("due"), "missing": missing})
            g["links"].append({"source": parent["id"] if parent else hub, "target": aid})

    # ---- Obsidian notes ------------------------------------------------------------

    def notes_action(self, action: str, note: str = "", text: str = "", query: str = "") -> str:
        """One entry point for Ultron's Obsidian vault (used by the brain and the Claude connector)."""
        import json

        n = self.notes
        try:
            if action == "list":
                return json.dumps(n.list(note), ensure_ascii=False)
            if action == "search":
                return json.dumps(n.search(query or note), ensure_ascii=False)
            if action == "read":
                return json.dumps(n.read(note), ensure_ascii=False)
            if action == "create":
                result = n.write(note, text)
            elif action == "replace":
                result = n.write(note, text, overwrite=True)
            elif action == "append":
                result = n.append(note, text)
            elif action == "delete":
                found = n.read(note)["note"]
                return self._ask("trash_note", {"note": found}, f"move note {found!r} to Obsidian's trash")
            else:
                return "Unknown action. Use list, search, read, create, append, replace or delete."
        except NoteError as exc:
            return str(exc)
        self.store.audit("ultron", "note_" + action, note[:200])
        return result + " It reaches Kyler's Obsidian on the next sync."

    # ---- PC control ------------------------------------------------------------------

    def pc_action(self, action: str, target: str = "", value: int = 0, destination: str = "") -> str:
        """Ask Kyler's PC to do something. Risky actions only queue an approval."""
        action = (action or "").strip().lower()
        if action == "status":
            return "The PC is connected." if self.pc.online() else "The PC isn't connected right now."
        if action not in PC_ACTIONS:
            return "Unknown PC action. Use: " + ", ".join(sorted(PC_ACTIONS | {"status"})) + "."
        args = {"target": target.strip(), "value": int(value or 0), "destination": destination.strip()}
        if action in PC_RISKY:
            return self._ask("pc_command", {"action": action, "args": args}, pc_describe(action, args))
        return self.pc.run(action, args)

    # ---- approvals -------------------------------------------------------------

    def _ask(self, action: str, payload: dict[str, Any], summary: str) -> str:
        approval_id = self.store.request_approval(action, payload, summary)
        return (
            f"Not done yet: this needs Kyler's approval. Approval #{approval_id}: {summary}. "
            f"Kyler approves by replying 'yes {approval_id}' or declines with 'no {approval_id}'."
        )

    def execute_approval(self, approval_id: str) -> str:
        """Run an approved action. Called only from code paths where Kyler said yes directly."""
        row = self.store.get_approval(approval_id)
        if not row:
            return f"No approval #{approval_id}."
        if row["status"] != "pending":
            return f"Approval #{approval_id} is already {row['status']}."
        p, action = row["payload"], row["action"]
        try:
            if action == "send_email":
                self.mail.send(p["to"], p["subject"], p["body"], p.get("cc", ""))
            elif action == "trash_email":
                self.mail.trash(p["uid"], p.get("folder", "INBOX"))
            elif action == "delete_event":
                self.calendar.delete_event(p["uid"])
            elif action == "change_event":
                self._apply_change(p["uid"], p)
            elif action == "delete_reminder":
                self.calendar.delete_reminder(p["uid"])
            elif action == "trash_note":
                self.notes.trash(p["note"])
            elif action == "pc_command":
                result = self.pc.run(p["action"], p["args"])
                if result.startswith(("The PC isn't", "The PC couldn't", "The PC didn't")):
                    raise RuntimeError(result)
                self.store.decide(approval_id, "approved", result)
                return f"Done: {row['summary']}. {result}"
            else:
                raise ValueError(f"Unknown action {action}")
        except Exception as exc:  # report, don't crash the server
            self.store.decide(approval_id, "failed", str(exc))
            return f"Approval #{approval_id} failed: {exc}"
        self.store.decide(approval_id, "approved", "done")
        return f"Done: {row['summary']}."

    def deny_approval(self, approval_id: str) -> str:
        row = self.store.get_approval(approval_id)
        if not row or row["status"] != "pending":
            return f"No pending approval #{approval_id}."
        self.store.decide(approval_id, "denied")
        return f"Cancelled: {row['summary']}."

    # ---- morning brief data -------------------------------------------------------

    def brief_data(self, today: date | None = None) -> dict:
        """Everything the startup brief needs. Each part fails on its own."""
        today = today or self.now().date()
        hour = self.now().hour
        part = "morning" if 4 <= hour < 12 else "afternoon" if hour < 17 else "evening"
        data: dict[str, Any] = {"date": f"{today:%A, %B} {today.day}", "greeting": f"Good {part}",
                                "city": self.settings.city, "errors": []}

        def attempt(key: str, fn: Callable[[], Any]) -> None:
            try:
                data[key] = fn()
            except NotConfigured:
                data[key] = None
            except Exception as exc:
                data[key] = None
                data["errors"].append(f"{key}: {exc}")

        attempt("events", lambda: self.calendar.events_for_day(today))
        attempt("unread_email", lambda: self.mail.list_messages("INBOX", True, 8))
        attempt("weather", self._weather_fn)
        attempt("headlines", self._news_fn)
        if self.canvas.configured:
            attempt("schoolwork", lambda: self.canvas.brief(today))
        else:
            data["schoolwork"] = None
        data["pending_approvals"] = [
            {"id": a["id"], "summary": a["summary"]} for a in self.store.pending_approvals()
        ]
        data["improvement_ideas"] = [
            {"id": i["id"], "idea": i["idea"]} for i in self.store.improvements("proposed")
        ]
        return data


def format_brief_plain(data: dict) -> str:
    """A no-AI fallback brief, used when the Claude API isn't set up yet."""
    lines = [f"{data.get('greeting', 'Good morning')}, Kyler. It's {data['date']}."]
    if data.get("weather"):
        w = data["weather"][0]
        lines.append(f"In {data['city']}: {w['temperature']}°{w['unit']}, {w['summary'].lower()}.")
    events = data.get("events")
    if events:
        lines.append(f"You have {len(events)} event{'s' if len(events) != 1 else ''} today:")
        for e in events[:8]:
            when = "all day" if e.get("all_day") else e["start"][11:16]
            lines.append(f"- {when} {e['title']}")
    elif events == []:
        lines.append("Your calendar is clear today.")
    if data.get("reminders"):
        lines.append("Reminders due: " + "; ".join(r["title"] for r in data["reminders"][:6]) + ".")
    if data.get("unread_email"):
        lines.append(f"{len(data['unread_email'])} unread emails, newest from:")
        for m in data["unread_email"][:5]:
            lines.append(f"- {m['from'].split('<')[0].strip()}: {m['subject']}")
    school = data.get("schoolwork") or {}
    if school.get("due_soon"):
        lines.append("Schoolwork due: " + "; ".join(f"{a['title']} ({a['course']}) {a['due_text']}" for a in school["due_soon"][:6]) + ".")
    if "access_expires_in_days" in school:
        lines.append(f"Canvas access runs out in {school['access_expires_in_days']} day(s); ask Claude to renew it.")
    if school.get("missing"):
        lines.append(f"{len(school['missing'])} assignment(s) are marked missing in Canvas.")
    if data.get("headlines"):
        lines.append("Headlines: " + " / ".join(h["title"] for h in data["headlines"][:3]) + ".")
    if data.get("pending_approvals"):
        lines.append(f"{len(data['pending_approvals'])} action(s) await your approval.")
    if data.get("improvement_ideas"):
        lines.append(f"I have {len(data['improvement_ideas'])} idea(s) for improving myself, when you have a moment.")
    return "\n".join(lines)
