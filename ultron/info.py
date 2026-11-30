"""Free outside information: weather (US National Weather Service) and headlines (RSS)."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import httpx

USER_AGENT = "ultron-personal-assistant"
NEWS_FEEDS = {
    "national": "https://feeds.npr.org/1001/rss.xml",
}


def parse_forecast(data: dict, periods: int = 2) -> list[dict]:
    out = []
    for p in data.get("properties", {}).get("periods", [])[:periods]:
        out.append(
            {
                "name": p.get("name", ""),
                "temperature": p.get("temperature"),
                "unit": p.get("temperatureUnit", "F"),
                "summary": p.get("shortForecast", ""),
                "detail": p.get("detailedForecast", ""),
                "rain_chance": (p.get("probabilityOfPrecipitation") or {}).get("value"),
            }
        )
    return out


def weather(lat: float, lon: float, periods: int = 2, client: httpx.Client | None = None) -> list[dict]:
    c = client or httpx.Client(timeout=15, headers={"User-Agent": USER_AGENT, "Accept": "application/geo+json"})
    point = c.get(f"https://api.weather.gov/points/{lat:.4f},{lon:.4f}")
    point.raise_for_status()
    forecast = c.get(point.json()["properties"]["forecast"])
    forecast.raise_for_status()
    return parse_forecast(forecast.json(), periods)


def parse_rss(xml_text: str, limit: int = 5) -> list[dict]:
    root = ET.fromstring(xml_text)
    out = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        if not title:
            continue
        out.append({"title": title, "link": (item.findtext("link") or "").strip()})
        if len(out) >= limit:
            break
    return out


def headlines(limit: int = 5, feed: str = "national", client: httpx.Client | None = None) -> list[dict]:
    c = client or httpx.Client(timeout=15, headers={"User-Agent": USER_AGENT}, follow_redirects=True)
    r = c.get(NEWS_FEEDS.get(feed, feed))
    r.raise_for_status()
    return parse_rss(r.text, limit)
