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
