from datetime import date

import pytest

from fakes import FakeCalendar, FakeMail
from ultron.config import Settings
from ultron.services import NotConfigured, Ultron, format_brief_plain
from ultron.store import Store


def make(**kw):
    mail, cal = FakeMail(), FakeCalendar()
    svc = Ultron(Settings(), Store(), mail=mail, calendar=cal,
                 weather_fn=lambda: [{"temperature": 45, "unit": "F", "summary": "Light Rain"}],
                 news_fn=lambda: [{"title": "Headline one"}], **kw)
    return svc, mail, cal


def test_send_email_needs_approval():
    svc, mail, _ = make()
    msg = svc.send_email("sam@example.com", "Re: Dinner", "Yes!")
    assert mail.sent == [] and "approval" in msg.lower()
    aid = svc.store.pending_approvals()[0]["id"]
    assert svc.execute_approval(aid).startswith("Done")
    assert mail.sent == [("sam@example.com", "Re: Dinner", "Yes!")]
    assert "already approved" in svc.execute_approval(aid)


def test_deny_and_delete_paths():
    svc, mail, cal = make()
    svc.trash_email("101")
    svc.delete_event("e1", "Standup")
    a, b = svc.store.pending_approvals()
    assert svc.deny_approval(a["id"]).startswith("Cancelled")
    svc.execute_approval(b["id"])
    assert mail.trashed == [] and cal.deleted == ["e1"]


def test_low_risk_runs_immediately():
    svc, mail, _ = make()
    svc.file_email("101", "Archive")
    svc.draft_email("a@b.c", "s", "b")
    assert mail.moved == [("101", "Archive")] and mail.drafts == [("a@b.c", "s")]
    assert "Added 'Hold' on Tuesday, December 1, 9:00 to 10:00 AM" in svc.add_event("Hold", "2026-12-01T09:00", "2026-12-01T10:00")


def test_bad_date_is_explained():
    svc, _, _ = make()
    with pytest.raises(ValueError, match="ISO"):
        svc.add_event("x", "tomorrow at 3", "2026-12-01T10:00")


def test_not_configured():
    svc = Ultron(Settings(), Store(), weather_fn=lambda: [], news_fn=lambda: [])
    with pytest.raises(NotConfigured):
        svc.list_email()
    data = svc.brief_data(date(2026, 11, 30))
    assert data["events"] is None and data["errors"] == []


def test_brief_plain():
    svc, _, _ = make()
    svc.send_email("x@y.z", "s", "b")
    text = format_brief_plain(svc.brief_data(date(2026, 11, 30)))
    assert "Monday, November 30" in text and "45°F" in text and "Standup" in text
    assert "Pay rent" not in text  # Kyler doesn't use Apple Reminders
    assert "Dinner Friday?" in text and "await your approval" in text


# ---- calendar control (Kyler, 2026-12-01) ---------------------------------------

from datetime import timedelta  # noqa: E402


def test_add_event_is_real_with_default_hour_and_alert():
    svc, _, cal = make()
    msg = svc.add_event("MATH 241 study session", "2026-12-03T19:00")
    a = cal.added[-1]
    assert a["tentative"] is False and a["alert_minutes"] == 15
    assert a["end"] - a["start"] == timedelta(hours=1)
    assert "Thursday, December 3, 7:00 to 8:00 PM" in msg and "15 minutes before" in msg
    assert svc.store.pending_approvals() == []


def test_add_all_day_repeating_and_text_me():
    svc, _, cal = make()
    svc.add_event("Finals week", "2026-12-07", "2026-12-11")
    a = cal.added[-1]
    assert a["start"] == date(2026, 12, 7) and a["end"] == date(2026, 12, 12)
    msg = svc.add_event("Gym", "2026-12-07T18:00", repeat="FREQ=WEEKLY;BYDAY=MO,WE")
    assert cal.added[-1]["repeat"] == "FREQ=WEEKLY;BYDAY=MO,WE" and "repeating" in msg
    msg = svc.add_event("Call mom", "2026-12-01T17:00", alert_minutes=0, text_me=True)
    assert cal.added[-1]["text_me"] and "text you" in msg and "at the start" in msg


def test_change_own_event_runs_now():
    svc, _, cal = make()
    cal.events_list.append({"uid": "s@ultron", "title": "Study", "start": "2026-12-03T19:00:00-08:00",
                            "end": "2026-12-03T20:00:00-08:00", "all_day": False, "made_by_ultron": True})
    msg = svc.change_event("s@ultron", start="2026-12-03T20:00")
    assert msg.startswith("Done") and svc.store.pending_approvals() == []
    uid, ch = cal.updated[-1]
    assert uid == "s@ultron" and ch["shift"] == timedelta(hours=1) and ch["duration"] is None
    svc.change_event("s@ultron", end="2026-12-03T21:00")
    assert cal.updated[-1][1]["duration"] == timedelta(hours=2)


def test_change_kylers_event_asks_first():
    svc, _, cal = make()
    msg = svc.change_event("e2", start="2026-11-30T11:15", title="Dentist (moved)")
    assert cal.updated == [] and "approval" in msg.lower()
    [a] = svc.store.pending_approvals()
    assert "Dentist" in a["summary"]
    assert svc.execute_approval(a["id"]).startswith("Done")
    uid, ch = cal.updated[-1]
    assert uid == "e2" and ch["shift"] == timedelta(hours=2) and ch["title"] == "Dentist (moved)"


def test_delete_always_asks_even_for_own_events():
    svc, _, cal = make()
    svc.add_event("Hold", "2026-12-01T09:00")
    msg = svc.delete_event("new@ultron")
    assert cal.deleted == [] and "approval" in msg.lower() and "Hold" in msg


def test_calendar_events_for_brain():
    svc, _, _ = make()
    [e, _] = svc.calendar_events()
    assert set(e) == {"uid", "title", "start", "end", "calendar", "location", "made_by_ultron"}
    assert e["made_by_ultron"] is False


def test_calendar_self_test_against_fake_icloud():
    from ultron.icloud.calendar import ICloudCalendar, edit_event_ics, parse_components

    store: dict = {}

    class Obj:
        def __init__(self, uid): self.uid = uid
        @property
        def data(self): return store[self.uid]
        @data.setter
        def data(self, v): store[self.uid] = v
        def save(self): pass
        def delete(self): store.pop(self.uid)

    class Cal:
        def get_display_name(self): return "Calendar"
        def get_supported_components(self): return ["VEVENT"]
        def save_event(self, ics): store[parse_components(ics, "VEVENT")[0]["uid"]] = ics
        def search(self, **kw): return [type("O", (), {"data": v})() for v in store.values()]
        def event_by_uid(self, uid):
            if uid not in store:
                raise LookupError(uid)
            return Obj(uid)

    cal = Cal()

    class Client:
        def principal(self):
            return type("P", (), {"calendars": lambda self: [cal]})()

    icloud = ICloudCalendar("u", "p", client_factory=Client)
    svc = Ultron(Settings(), Store(), mail=FakeMail(), calendar=icloud, weather_fn=lambda: [], news_fn=lambda: [])
    assert svc.calendar_self_test() == "ok" and store == {}
    assert icloud.default_calendar_name() == "Calendar"


def test_calendar_request_self_test():
    """The spoken-style request check: event lands Thursday 7 PM, 1 hour, 15-min alert, then is removed."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from ultron.agent import calendar_agent_self_test
    from ultron.icloud.calendar import ICloudCalendar, parse_components

    store: dict = {}

    class Obj:
        def __init__(self, uid): self.uid = uid
        data = property(lambda self: store[self.uid])
        def delete(self): store.pop(self.uid)

    class Cal:
        def get_display_name(self): return "Calendar"
        def get_supported_components(self): return ["VEVENT"]
        def save_event(self, ics): store[parse_components(ics, "VEVENT")[0]["uid"]] = ics
        def search(self, **kw): return [type("O", (), {"data": v})() for v in list(store.values())]
        def event_by_uid(self, uid):
            if uid not in store:
                raise LookupError(uid)
            return Obj(uid)

    cal = Cal()

    class Client:
        def principal(self):
            return type("P", (), {"calendars": lambda self: [cal]})()

    svc = Ultron(Settings(), Store(), mail=FakeMail(), calendar=ICloudCalendar("u", "p", client_factory=Client),
                 weather_fn=lambda: [], news_fn=lambda: [])
    tz = ZoneInfo("America/Los_Angeles")
    svc.now = lambda: datetime(2026, 12, 1, 22, 30, tzinfo=tz)

    class FakeBrain:
        client = object()
        def __init__(self, svc, when): self.svc, self.when = svc, when
        def chat(self, text, channel="app"):
            assert channel == "selftest"
            self.svc.add_event("MATH 241 study session", self.when)

    assert calendar_agent_self_test(FakeBrain(svc, "2026-12-03T19:00")) == "ok" and store == {}
    assert "wrong time" in calendar_agent_self_test(FakeBrain(svc, "2026-12-03T07:00")) and store == {}
