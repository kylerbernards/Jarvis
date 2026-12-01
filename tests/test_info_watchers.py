from ultron.info import parse_forecast, parse_rss
from ultron.watchers import find_conflicts


def test_parse_forecast():
    data = {"properties": {"periods": [{"name": "Today", "temperature": 48, "temperatureUnit": "F",
            "shortForecast": "Rain", "detailedForecast": "Rain likely.", "probabilityOfPrecipitation": {"value": 80}}]}}
    [p] = parse_forecast(data)
    assert p["temperature"] == 48 and p["rain_chance"] == 80


def test_parse_rss():
    xml = "<rss><channel><item><title>A</title><link>u</link></item><item><title>B</title></item></channel></rss>"
    assert [h["title"] for h in parse_rss(xml)] == ["A", "B"]


def test_find_conflicts():
    evs = [
        {"uid": "1", "title": "A", "start": "2026-11-30T09:00", "end": "2026-11-30T10:00"},
        {"uid": "2", "title": "B", "start": "2026-11-30T09:30", "end": "2026-11-30T11:00"},
        {"uid": "3", "title": "C", "start": "2026-11-30T11:00", "end": "2026-11-30T12:00"},
        {"uid": "4", "title": "All day", "start": "2026-11-30", "end": "2026-12-01", "all_day": True},
    ]
    assert [(a["uid"], b["uid"]) for a, b in find_conflicts(evs)] == [("1", "2")]


def test_reminders_text_once_when_due():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from fakes import FakeCalendar, FakeMail
    from ultron.agent import Brain
    from ultron.config import Settings
    from ultron.services import Ultron
    from ultron.store import Store
    from ultron.watchers import reminder_alerts

    cal = FakeCalendar()
    cal.events_list = [
        {"uid": "r1@ultron", "title": "Call mom", "start": "2026-12-01T17:00:00-08:00", "text_me": True},
        {"uid": "r2@ultron", "title": "Later", "start": "2026-12-01T20:00:00-08:00", "text_me": True},
        {"uid": "r3@ultron", "title": "Ancient", "start": "2026-11-01T09:00:00-08:00", "text_me": True},
        {"uid": "x", "title": "Normal event", "start": "2026-12-01T08:00:00-08:00"},
        {"uid": "r5@ultron", "title": "Pay rent", "start": "2026-12-01T09:00:00-08:00", "text_me": True},
    ]
    svc = Ultron(Settings(token="t" * 32), Store(), mail=FakeMail(), calendar=cal,
                 weather_fn=lambda: [], news_fn=lambda: [])
    brain = Brain(svc)
    tz = ZoneInfo("America/Los_Angeles")
    at_5pm = datetime(2026, 12, 1, 17, 1, tzinfo=tz)
    assert reminder_alerts(brain, at_5pm) == ["Reminder: Call mom", "Reminder: Pay rent"]
    assert reminder_alerts(brain, at_5pm) == []
    assert reminder_alerts(brain, datetime(2026, 12, 1, 20, 0, tzinfo=tz)) == ["Reminder: Later"]
