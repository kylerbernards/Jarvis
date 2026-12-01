import json
from urllib.parse import parse_qs, urlparse

import httpx
from fastapi.testclient import TestClient

from fakes import FakeCalendar, FakeMail
from ultron.agent import Brain
from ultron.config import Settings
from ultron.server import create_app
from ultron.services import Ultron
from ultron.spotify import NO_DEVICE, Spotify
from ultron.store import Store

TOKEN = "t" * 32


class FakeSpotifyApi:
    """Answers like Spotify's accounts and Web API, and records each call."""

    def __init__(self, devices=None, active=True):
        self.calls = []
        self.devices = devices if devices is not None else [
            {"id": "pc", "name": "KYLER-PC", "type": "Computer", "is_active": active, "volume_percent": 40},
            {"id": "ph", "name": "iPhone", "type": "Smartphone", "is_active": False, "volume_percent": 80},
        ]
        self.active = active

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, q = request.url.path, dict(request.url.params)
        body = json.loads(request.content) if request.content and request.headers.get("content-type", "").startswith("application/json") else None
        self.calls.append((request.method, path, q, body))
        if path == "/api/token":
            return httpx.Response(200, json={"access_token": "acc", "refresh_token": "ref", "expires_in": 3600})
        if path == "/v1/me/player/devices":
            return httpx.Response(200, json={"devices": self.devices})
        if path == "/v1/search":
            kind = q["type"]
            items = {"track": [{"name": "One More Time", "uri": "spotify:track:1", "artists": [{"name": "Daft Punk"}]}],
                     "artist": [{"name": "Daft Punk", "uri": "spotify:artist:9"}],
                     "playlist": [{"name": "Gym Hits", "uri": "spotify:playlist:pub", "owner": {"display_name": "x"}}],
                     "album": []}[kind]
            return httpx.Response(200, json={kind + "s": {"items": items}})
        if path == "/v1/me/playlists":
            return httpx.Response(200, json={"items": [{"name": "Gym", "uri": "spotify:playlist:mine", "items": {"total": 42}}]})
        if path == "/v1/me/player" and request.method == "GET":
            if not self.active:
                return httpx.Response(204)
            return httpx.Response(200, json={
                "is_playing": True, "progress_ms": 1000, "shuffle_state": False, "repeat_state": "off",
                "device": {"id": "pc", "name": "KYLER-PC", "volume_percent": 40},
                "item": {"name": "One More Time", "uri": "spotify:track:1", "duration_ms": 320000,
                         "artists": [{"name": "Daft Punk"}], "album": {"name": "Discovery", "images": [{"url": "u"}]}}})
        if path == "/v1/me/player/queue":
            return httpx.Response(200, json={"queue": [{"name": "Glass Harbor", "artists": [{"name": "Tide"}]}]})
        if path.startswith("/v1/me/player"):
            if not self.active and "device_id" not in q:
                return httpx.Response(404, json={"error": {"status": 404, "message": "x", "reason": "NO_ACTIVE_DEVICE"}})
            return httpx.Response(204)
        return httpx.Response(404, json={"error": {"status": 404}})


def make(api=None, linked=True):
    api = api or FakeSpotifyApi()
    settings = Settings(token=TOKEN, spotify_client_id="cid", spotify_client_secret="sec",
                        public_base_url="https://ultron.example")
    store = Store()
    sp = Spotify(settings, store, http=httpx.Client(transport=httpx.MockTransport(api)))
    if linked:
        store.set("spotify:refresh", "ref")
    return sp, api


def test_play_artist_and_track():
    sp, api = make()
    assert sp.control("play", "daft punk", "artist") == "Playing Daft Punk."
    assert api.calls[-1][1] == "/v1/me/player/play" and api.calls[-1][3] == {"context_uri": "spotify:artist:9"}
    assert sp.control("play", "one more time") == "Playing One More Time by Daft Punk."
    assert api.calls[-1][3] == {"uris": ["spotify:track:1"]}
    assert api.calls[0][1] == "/api/token"  # refreshed once, then reused
    assert sum(c[1] == "/api/token" for c in api.calls) == 1


def test_own_playlist_wins_over_search():
    sp, api = make()
    sp.control("play", "gym", "playlist")
    assert api.calls[-1][3] == {"context_uri": "spotify:playlist:mine"}


def test_controls_and_now_playing():
    sp, api = make()
    assert sp.control("pause") == "Paused."
    assert sp.control("next") == "Skipped."
    assert sp.control("volume", value=130) == "Volume 100%."
    assert sp.control("louder") == "Volume 50%."
    assert sp.control("queue", "one more time") == "Queued One More Time by Daft Punk."
    assert api.calls[-1][2]["uri"] == "spotify:track:1"
    assert "One More Time by Daft Punk on KYLER-PC" in sp.control("now_playing")


def test_wakes_a_device_when_none_is_active():
    sp, api = make(FakeSpotifyApi(active=False))
    assert sp.control("resume") == "Resumed."
    assert api.calls[-1][2]["device_id"] == "pc"  # prefers the computer
    assert sp.store.get("spotify:last_device") == "pc"


def test_no_devices_open():
    sp, _ = make(FakeSpotifyApi(devices=[], active=False))
    assert sp.control("pause") == NO_DEVICE


def test_not_linked_message():
    sp, _ = make(linked=False)
    assert "isn't linked" in sp.control("pause")


def test_connect_flow_through_server():
    api = FakeSpotifyApi()
    sp, _ = make(api, linked=False)
    settings = sp.settings
    svc = Ultron(settings, sp.store, mail=FakeMail(), calendar=FakeCalendar(),
                 weather_fn=lambda: [], news_fn=lambda: [], spotify=sp)
    app = create_app(settings, svc, Brain(svc))
    with TestClient(app) as c:
        assert c.get("/health").json()["spotify"] == {"keys": True, "linked": False}
        link = sp.connect_link()
        assert link.startswith("https://ultron.example/spotify/connect?link=")
        r = c.get(link.replace("https://ultron.example", ""), follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("https://accounts.spotify.com/authorize")
        q = parse_qs(urlparse(r.headers["location"]).query)
        assert q["redirect_uri"] == ["https://ultron.example/spotify/callback"]
        # a link works only once
        again = c.get(link.replace("https://ultron.example", ""), follow_redirects=False)
        assert again.status_code == 200 and "expired" in again.text
        done = c.get(f"/spotify/callback?code=abc&state={q['state'][0]}")
        assert "SPOTIFY LINKED" in done.text and sp.connected
        # the state can't be replayed
        assert "NOT LINKED" in c.get(f"/spotify/callback?code=abc&state={q['state'][0]}").text
        # wrong key is refused
        assert "the Ultron key." in c.post("/spotify/connect", data={"key": "nope"}).text
        assert c.get("/spotify/api/now").status_code == 401
        now = c.get("/spotify/api/now", headers={"Authorization": f"Bearer {TOKEN}"}).json()
        assert now["linked"] and now["title"] == "One More Time"
        nxt = c.get("/spotify/api/next", headers={"Authorization": f"Bearer {TOKEN}"}).json()
        assert nxt == {"next": "Glass Harbor by Tide"}
        pl = c.get("/spotify/api/playlists", headers={"Authorization": f"Bearer {TOKEN}"}).json()
        assert pl == {"linked": True, "playlists": [{"name": "Gym", "tracks": 42}]}
