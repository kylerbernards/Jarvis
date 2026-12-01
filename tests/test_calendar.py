from datetime import date, datetime
from zoneinfo import ZoneInfo

from ultron.icloud.calendar import ICloudCalendar, build_event_ics, build_todo_ics, due_today, parse_components

TZ = ZoneInfo("America/Los_Angeles")


def test_event_roundtrip():
    ics = build_event_ics("Lunch", datetime(2026, 12, 1, 12, tzinfo=TZ), datetime(2026, 12, 1, 13, tzinfo=TZ), "notes", "Cafe")
    [ev] = parse_components(ics, "VEVENT")
    assert ev["title"] == "Lunch" and ev["location"] == "Cafe" and ev["status"] == "CONFIRMED" and ev["made_by_ultron"]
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


def test_alarm_repeat_and_marker():
    from ultron.icloud.calendar import made_by_ultron
    ics = build_event_ics("Gym", datetime(2026, 12, 7, 18, tzinfo=TZ), datetime(2026, 12, 7, 19, tzinfo=TZ),
                          repeat="FREQ=WEEKLY;BYDAY=MO,WE", alert_minutes=15, text_me=True)
    assert "RRULE:FREQ=WEEKLY;BYDAY=MO,WE" in ics and "TRIGGER:-PT15M" in ics and "BEGIN:VALARM" in ics
    [ev] = parse_components(ics, "VEVENT")
    assert ev["repeats"] and ev["text_me"] and made_by_ultron(ev["uid"])
    assert not made_by_ultron("ABC-123")


def test_bad_repeat_is_explained():
    import pytest
    with pytest.raises(ValueError, match="FREQ"):
        build_event_ics("x", datetime(2026, 12, 7, 18, tzinfo=TZ), datetime(2026, 12, 7, 19, tzinfo=TZ), repeat="BYDAY=MO")


def test_all_day_event():
    ics = build_event_ics("Finals", date(2026, 12, 7), date(2026, 12, 12))
    [ev] = parse_components(ics, "VEVENT")
    assert ev["all_day"] and ev["start"] == "2026-12-07"


def test_edit_moves_series_and_keeps_length():
    from datetime import timedelta
    from ultron.icloud.calendar import edit_event_ics
    ics = build_event_ics("Gym", datetime(2026, 12, 7, 18, tzinfo=TZ), datetime(2026, 12, 7, 19, tzinfo=TZ),
                          repeat="FREQ=WEEKLY;BYDAY=MO", alert_minutes=15)
    out = edit_event_ics(ics, title="Lift", shift=timedelta(hours=1))
    [ev] = parse_components(out, "VEVENT")
    assert ev["title"] == "Lift" and ev["start"].startswith("2026-12-07T19:00") and ev["end"].startswith("2026-12-07T20:00")
    assert "RRULE:FREQ=WEEKLY;BYDAY=MO" in out and "TRIGGER:-PT15M" in out
    out = edit_event_ics(out, duration=timedelta(hours=2), location="Rec center")
    [ev] = parse_components(out, "VEVENT")
    assert ev["end"].startswith("2026-12-07T21:00") and ev["location"] == "Rec center"


def test_update_and_delete_through_client():
    from datetime import timedelta
    ics = build_event_ics("Study", datetime(2026, 12, 3, 19, tzinfo=TZ), datetime(2026, 12, 3, 20, tzinfo=TZ))
    uid = parse_components(ics, "VEVENT")[0]["uid"]

    class Stored:
        def __init__(self, data): self.data, self.saved, self.deleted = data, 0, False
        def save(self): self.saved += 1
        def delete(self): self.deleted = True

    stored = Stored(ics)

    class Cal(FakeCal):
        def event_by_uid(self, u):
            if u != uid:
                raise LookupError(u)
            return stored

    home = Cal("Home", ["VEVENT"], [])

    class Client:
        def principal(self):
            class P:
                def calendars(self): return [home]
            return P()

    cal = ICloudCalendar("u", "p", client_factory=Client)
    assert cal.get_event(uid)["calendar"] == "Home"
    cal.update_event(uid, shift=timedelta(days=1))
    assert stored.saved == 1 and cal.get_event(uid)["start"].startswith("2026-12-04T19:00")
    cal.delete_event(uid)
    assert stored.deleted
    import pytest
    with pytest.raises(ValueError):
        cal.get_event("nope")
