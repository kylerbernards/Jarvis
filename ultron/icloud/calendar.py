"""iCloud Calendar (and the unused Reminders) over CalDAV.

Kyler doesn't use Apple Reminders (2026-12-01), so Ultron puts everything on the
calendar; the VTODO helpers stay only for old code paths. Uses an app-specific password.

Events Ultron creates get a UID ending in "@ultron", which is how Ultron tells its
own events (free to change) from Kyler's (ask first).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Iterable
from zoneinfo import ZoneInfo

from icalendar import Alarm as IAlarm
from icalendar import Calendar as ICal
from icalendar import Event as IEvent
from icalendar import Todo as ITodo
from icalendar import vRecur

CALDAV_URL = "https://caldav.icloud.com/"
ULTRON_UID_SUFFIX = "@ultron"
TEXT_ME_PROP = "X-ULTRON-TEXT-ME"
MAIN_CALENDAR_NAMES = ("calendar", "home", "personal")  # Ultron also texts Kyler on Telegram at the start time


def made_by_ultron(uid: str) -> bool:
    return str(uid).endswith(ULTRON_UID_SUFFIX)


def parse_repeat(repeat: str) -> vRecur | None:
    """An iCalendar RRULE like 'FREQ=WEEKLY;BYDAY=MO,WE' (optional 'RRULE:' prefix)."""
    repeat = (repeat or "").strip()
    if not repeat:
        return None
    if repeat.upper().startswith("RRULE:"):
        repeat = repeat[6:]
    try:
        rule = vRecur.from_ical(repeat)
    except Exception as exc:
        raise ValueError(f"Repeat must be an RRULE like FREQ=WEEKLY;BYDAY=MO,WE, got {repeat!r}") from exc
    if "FREQ" not in rule:
        raise ValueError(f"Repeat needs FREQ, e.g. FREQ=WEEKLY;BYDAY=TH, got {repeat!r}")
    return rule


def _iso(value: Any) -> str:
    if value is None:
        return ""
    v = getattr(value, "dt", value)
    return v.isoformat() if isinstance(v, (date, datetime)) else str(v)


def _alert_minutes(comp: Any) -> int | None:
    """Minutes before the start of the event's first alert (None if it has none)."""
    for alarm in comp.walk("VALARM"):
        trig = alarm.get("TRIGGER")
        delta = getattr(trig, "dt", None)
        if isinstance(delta, timedelta):
            return int(-delta.total_seconds() // 60)
    return None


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
                made_by_ultron=made_by_ultron(item["uid"]),
                repeats=bool(comp.get("RRULE") or comp.get("RECURRENCE-ID")),
                text_me=str(comp.get(TEXT_ME_PROP, "") or "") == "1",
                alert_minutes=_alert_minutes(comp),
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
    tentative: bool = False,
    repeat: str = "",
    alert_minutes: int | None = None,
    text_me: bool = False,
) -> str:
    """One event. start/end are datetimes, or dates for an all-day event."""
    cal = ICal()
    cal.add("prodid", "-//Ultron//EN")
    cal.add("version", "2.0")
    ev = IEvent()
    ev.add("uid", f"{uuid.uuid4()}{ULTRON_UID_SUFFIX}")
    ev.add("dtstamp", datetime.now(timezone.utc))
    ev.add("dtstart", start)
    ev.add("dtend", end)
    ev.add("summary", title)
    if notes:
        ev.add("description", notes)
    if location:
        ev.add("location", location)
    ev.add("status", "TENTATIVE" if tentative else "CONFIRMED")
    rule = parse_repeat(repeat)
    if rule is not None:
        ev.add("rrule", rule)
    if text_me:
        ev.add(TEXT_ME_PROP, "1")
    if alert_minutes is not None and alert_minutes >= 0:
        alarm = IAlarm()
        alarm.add("action", "DISPLAY")
        alarm.add("description", title)
        alarm.add("trigger", timedelta(minutes=-alert_minutes))
        ev.add_component(alarm)
    cal.add_component(ev)
    return cal.to_ical().decode()


def _shift(value: date | datetime, by: timedelta) -> date | datetime:
    return value + by


def edit_event_ics(
    ics: str,
    title: str | None = None,
    notes: str | None = None,
    location: str | None = None,
    shift: timedelta | None = None,
    duration: timedelta | None = None,
) -> str:
    """Change an event in place. A move shifts the whole event (and a whole series,
    so every repeat moves the same way); duration sets a new length."""
    cal = ICal.from_ical(ics)
    masters = [c for c in cal.walk("VEVENT") if not c.get("RECURRENCE-ID")]
    if not masters:
        raise ValueError("No event found to change")
    for ev in cal.walk("VEVENT"):
        is_master = ev in masters
        if title is not None:
            ev["SUMMARY"] = title
        if notes is not None:
            ev.pop("DESCRIPTION", None)
            if notes:
                ev.add("description", notes)
        if location is not None:
            ev.pop("LOCATION", None)
            if location:
                ev.add("location", location)
        start = ev.get("DTSTART").dt
        if ev.get("DTEND") is not None:
            length = ev.get("DTEND").dt - start
        elif ev.get("DURATION") is not None:
            length = ev.get("DURATION").dt
        else:
            length = timedelta(days=1) if not isinstance(start, datetime) else timedelta(0)
        if shift:
            start = _shift(start, shift)
            ev.pop("DTSTART")
            ev.add("dtstart", start)
            if not is_master and ev.get("RECURRENCE-ID") is not None:
                rid = ev.get("RECURRENCE-ID").dt
                ev.pop("RECURRENCE-ID")
                ev.add("recurrence-id", _shift(rid, shift))
        if duration is not None and is_master:
            length = duration
        if shift or duration is not None:
            ev.pop("DURATION", None)
            ev.pop("DTEND", None)
            ev.add("dtend", start + length)
        for alarm in ev.walk("VALARM"):
            if title is not None and alarm.get("DESCRIPTION") is not None:
                alarm["DESCRIPTION"] = title
        ev.pop("DTSTAMP", None)
        ev.add("dtstamp", datetime.now(timezone.utc))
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
        # Kyler's main calendar: iCloud names it "Calendar" or "Home" by default.
        for preferred in MAIN_CALENDAR_NAMES:
            for c in cals:
                if (c.get_display_name() or "").strip().lower() == preferred:
                    return c
        return cals[0]

    def default_calendar_name(self) -> str:
        return self._find(None, "VEVENT").get_display_name() or ""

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
        start: date | datetime,
        end: date | datetime,
        notes: str = "",
        location: str = "",
        calendar: str | None = None,
        tentative: bool = False,
        repeat: str = "",
        alert_minutes: int | None = None,
        text_me: bool = False,
    ) -> str:
        if isinstance(start, datetime) and start.tzinfo is None:
            start = start.replace(tzinfo=self.tz)
        if isinstance(end, datetime) and end.tzinfo is None:
            end = end.replace(tzinfo=self.tz)
        if end <= start:
            raise ValueError("Event end must be after start")
        ics = build_event_ics(title, start, end, notes, location, tentative, repeat, alert_minutes, text_me)
        self._find(calendar, "VEVENT").save_event(ics)
        return parse_components(ics, "VEVENT")[0]["uid"]

    def _locate(self, uid: str) -> tuple[Any, Any]:
        for cal in self._by_component("VEVENT"):
            try:
                obj = cal.event_by_uid(uid)
            except Exception:
                continue
            if obj is not None:
                return cal, obj
        raise ValueError(f"No event with id {uid}")

    def get_event(self, uid: str) -> dict:
        """The stored event (for a repeating one, the first occurrence and its rule)."""
        cal, obj = self._locate(uid)
        items = [i for i in parse_components(obj.data, "VEVENT")]
        if not items:
            raise ValueError(f"No event with id {uid}")
        item = items[0]
        item["calendar"] = cal.get_display_name() or ""
        return item

    def update_event(
        self,
        uid: str,
        title: str | None = None,
        notes: str | None = None,
        location: str | None = None,
        shift: timedelta | None = None,
        duration: timedelta | None = None,
    ) -> None:
        _, obj = self._locate(uid)
        obj.data = edit_event_ics(obj.data, title, notes, location, shift, duration)
        obj.save()

    def delete_event(self, uid: str) -> None:
        _, obj = self._locate(uid)
        obj.delete()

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
