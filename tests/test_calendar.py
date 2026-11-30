from datetime import date, datetime
from zoneinfo import ZoneInfo

from ultron.icloud.calendar import ICloudCalendar, build_event_ics, build_todo_ics, due_today, parse_components

TZ = ZoneInfo("America/Los_Angeles")


def test_event_roundtrip():
    ics = build_event_ics("Lunch", datetime(2026, 12, 1, 12, tzinfo=TZ), datetime(2026, 12, 1, 13, tzinfo=TZ), "notes", "Cafe")
    [ev] = parse_components(ics, "VEVENT")
    assert ev["title"] == "Lunch" and ev["location"] == "Cafe" and ev["status"] == "TENTATIVE"
    assert ev["start"].startswith("2026-12-01T12:00") and not ev["all_day"]


def test_todo_roundtrip():
    [td] = parse_components(build_todo_ics("Call mom", datetime(2026, 12, 1, 9, tzinfo=TZ)), "VTODO")
    assert td["title"] == "Call mom" and not td["completed"] and td["due"].startswith("2026-12-01")


def test_due_today():
    items = [
        {"title": "a", "due": "2026-11-29T10:00", "completed": False},
        {"title": "b", "due": "2026-11-30", "completed": False},
        {"title": "c", "due": "2026-12-02", "completed": False},
        {"title": "d", "due": "", "completed": False},
        {"title": "e", "due": "2026-11-30", "completed": True},
    ]
    assert [r["title"] for r in due_today(items, date(2026, 11, 30))] == ["a", "b"]


class Obj:
    def __init__(self, data):
        self.data = data


class FakeCal:
    def __init__(self, name, comps, objs):
        self.name, self.comps, self.objs, self.saved = name, comps, objs, []

    def get_display_name(self): return self.name
    def get_supported_components(self): return self.comps
    def search(self, **kw): return self.objs
    def todos(self, include_completed=False): return self.objs
    def save_event(self, ics): self.saved.append(ics)
    def save_todo(self, ics): self.saved.append(ics)


def test_client_lists_and_adds():
    ev = Obj(build_event_ics("Gym", datetime(2026, 11, 30, 7, tzinfo=TZ), datetime(2026, 11, 30, 8, tzinfo=TZ)))
    td = Obj(build_todo_ics("Milk"))
    home = FakeCal("Home", ["VEVENT"], [ev])
    rem = FakeCal("Reminders", ["VTODO"], [td])

    class Principal:
        def calendars(self): return [home, rem]

    class Client:
        def principal(self): return Principal()

    cal = ICloudCalendar("u", "p", client_factory=Client)
    assert cal.events_for_day(date(2026, 11, 30))[0]["calendar"] == "Home"
    assert cal.reminders()[0]["list"] == "Reminders"
    cal.add_event("Hold", datetime(2026, 12, 1, 9), datetime(2026, 12, 1, 10))
    assert "SUMMARY:Hold" in home.saved[0]
    cal.add_reminder("Bread")
    assert "SUMMARY:Bread" in rem.saved[0]
