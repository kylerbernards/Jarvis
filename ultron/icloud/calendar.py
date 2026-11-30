"""iCloud Calendar and Reminders over CalDAV.

Apple Reminders are stored as CalDAV to-dos (VTODO) in iCloud, so the same
connection covers both. Uses an app-specific password.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Iterable
from zoneinfo import ZoneInfo

from icalendar import Calendar as ICal
from icalendar import Event as IEvent
from icalendar import Todo as ITodo

CALDAV_URL = "https://caldav.icloud.com/"


def _iso(value: Any) -> str:
    if value is None:
        return ""
    v = getattr(value, "dt", value)
    return v.isoformat() if isinstance(v, (date, datetime)) else str(v)


def parse_components(ics: str, kind: str) -> list[dict]:
    """Pull VEVENT or VTODO components out of an iCalendar string."""
    out = []
    cal = ICal.from_ical(ics)
    for comp in cal.walk(kind):
        item = {
            "uid": str(comp.get("UID", "")),
            "title": str(comp.get("SUMMARY", "(untitled)")),
            "notes": str(comp.get("DESCRIPTION", "") or ""),
        }
        if kind == "VEVENT":
            start = comp.get("DTSTART")
            item.update(
                start=_iso(start),
                end=_iso(comp.get("DTEND")),
                all_day=bool(start) and not isinstance(start.dt, datetime),
                location=str(comp.get("LOCATION", "") or ""),
                status=str(comp.get("STATUS", "") or ""),
            )
        else:
            item.update(
                due=_iso(comp.get("DUE")),
                completed=str(comp.get("STATUS", "")).upper() == "COMPLETED",
                priority=int(comp.get("PRIORITY", 0) or 0),
            )
        out.append(item)
    return out


def build_event_ics(
    title: str,
    start: datetime,
    end: datetime,
    notes: str = "",
    location: str = "",
    tentative: bool = True,
) -> str:
    cal = ICal()
    cal.add("prodid", "-//Ultron//EN")
    cal.add("version", "2.0")
    ev = IEvent()
    ev.add("uid", f"{uuid.uuid4()}@ultron")
    ev.add("dtstamp", datetime.now(timezone.utc))
    ev.add("dtstart", start)
    ev.add("dtend", end)
    ev.add("summary", title)
    if notes:
        ev.add("description", notes)
    if location:
        ev.add("location", location)
    ev.add("status", "TENTATIVE" if tentative else "CONFIRMED")
    cal.add_component(ev)
    return cal.to_ical().decode()


def build_todo_ics(title: str, due: datetime | None = None, notes: str = "") -> str:
    cal = ICal()
    cal.add("prodid", "-//Ultron//EN")
    cal.add("version", "2.0")
    td = ITodo()
    td.add("uid", f"{uuid.uuid4()}@ultron")
    td.add("dtstamp", datetime.now(timezone.utc))
    td.add("summary", title)
    td.add("status", "NEEDS-ACTION")
    if due:
        td.add("due", due)
    if notes:
        td.add("description", notes)
    cal.add_component(td)
    return cal.to_ical().decode()


def _sort_key(item: dict) -> str:
    return item.get("start") or item.get("due") or "9999"


class ICloudCalendar:
    def __init__(
        self,
        username: str,
        app_password: str,
        tz: str = "America/Los_Angeles",
        client_factory: Callable[[], Any] | None = None,
    ):
        self.tz = ZoneInfo(tz)
        if client_factory is None:
            import caldav

            client_factory = lambda: caldav.DAVClient(  # noqa: E731
                url=CALDAV_URL, username=username, password=app_password, timeout=30
            )
        self._client_factory = client_factory

    def _calendars(self) -> list[Any]:
        return self._client_factory().principal().calendars()

    def _by_component(self, comp: str) -> list[Any]:
        found = []
        for cal in self._calendars():
            try:
                supported = [str(c).upper() for c in cal.get_supported_components()]
            except Exception:
                supported = ["VEVENT"]
            if comp in supported:
                found.append(cal)
        return found

    def _find(self, name: str | None, comp: str) -> Any:
        cals = self._by_component(comp)
        if not cals:
            raise ValueError(f"No iCloud calendars support {comp}")
        if name:
            for c in cals:
                if (c.get_display_name() or "").lower() == name.lower():
                    return c
            raise ValueError(f"No calendar named {name!r}")
        return cals[0]

    def calendar_names(self) -> list[str]:
        return [c.get_display_name() or "" for c in self._by_component("VEVENT")]

    def reminder_lists(self) -> list[str]:
        return [c.get_display_name() or "" for c in self._by_component("VTODO")]

    # ---- events ----------------------------------------------------------

    def events(self, start: datetime, end: datetime) -> list[dict]:
        out: list[dict] = []
        for cal in self._by_component("VEVENT"):
            name = cal.get_display_name() or ""
            for obj in cal.search(event=True, start=start, end=end, expand=True):
                for item in parse_components(obj.data, "VEVENT"):
                    item["calendar"] = name
                    out.append(item)
        return sorted(out, key=_sort_key)

    def events_for_day(self, day: date | None = None) -> list[dict]:
        day = day or datetime.now(self.tz).date()
        start = datetime.combine(day, datetime.min.time(), self.tz)
        return self.events(start, start + timedelta(days=1))

    def add_event(
        self,
        title: str,
        start: datetime,
        end: datetime,
        notes: str = "",
        location: str = "",
        calendar: str | None = None,
        tentative: bool = True,
    ) -> str:
        if start.tzinfo is None:
            start = start.replace(tzinfo=self.tz)
        if end.tzinfo is None:
            end = end.replace(tzinfo=self.tz)
        if end <= start:
            raise ValueError("Event end must be after start")
        ics = build_event_ics(title, start, end, notes, location, tentative)
        self._find(calendar, "VEVENT").save_event(ics)
        return parse_components(ics, "VEVENT")[0]["uid"]

    def delete_event(self, uid: str) -> None:
        for cal in self._by_component("VEVENT"):
            try:
                cal.event_by_uid(uid).delete()
                return
            except Exception:
                continue
        raise ValueError(f"No event with id {uid}")

    # ---- reminders ---------------------------------------------------------

    def reminders(self, include_completed: bool = False) -> list[dict]:
        out: list[dict] = []
        for cal in self._by_component("VTODO"):
            name = cal.get_display_name() or ""
            for obj in cal.todos(include_completed=include_completed):
                for item in parse_components(obj.data, "VTODO"):
                    item["list"] = name
                    out.append(item)
        return sorted(out, key=_sort_key)

    def add_reminder(self, title: str, due: datetime | None = None, notes: str = "", list_name: str | None = None) -> str:
        if due and due.tzinfo is None:
            due = due.replace(tzinfo=self.tz)
        ics = build_todo_ics(title, due, notes)
        self._find(list_name, "VTODO").save_todo(ics)
        return parse_components(ics, "VTODO")[0]["uid"]

    def complete_reminder(self, uid: str) -> None:
        for cal in self._by_component("VTODO"):
            try:
                cal.todo_by_uid(uid).complete()
                return
            except Exception:
                continue
        raise ValueError(f"No reminder with id {uid}")

    def delete_reminder(self, uid: str) -> None:
        for cal in self._by_component("VTODO"):
            try:
                cal.todo_by_uid(uid).delete()
                return
            except Exception:
                continue
        raise ValueError(f"No reminder with id {uid}")


def due_today(reminders: Iterable[dict], today: date) -> list[dict]:
    """Reminders that are overdue or due today (undated ones are left out)."""
    out = []
    for r in reminders:
        if r.get("completed") or not r.get("due"):
            continue
        if r["due"][:10] <= today.isoformat():
            out.append(r)
    return out
