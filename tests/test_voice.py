import base64

import httpx
from fastapi.testclient import TestClient

from fakes import FakeCalendar, FakeMail
from ultron.agent import Brain
from ultron.config import Settings
from ultron.hud_routes import build_hud_router
from ultron.server import create_app
from ultron.services import Ultron
from ultron.store import Store
from ultron.voice import Voice, VoiceError, word_times

TOKEN = "t" * 32
VID = "AbCdEfGhIjKlMnOpQr12"


def fake_http(calls):
    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        assert req.headers["xi-api-key"] == "k"
        if req.url.path == "/v1/voices":
            return httpx.Response(200, json={"voices": [{"name": "Other", "voice_id": "x" * 20},
                                                        {"name": "Ultron British", "voice_id": VID}]})
        assert req.url.path == f"/v1/text-to-speech/{VID}/with-timestamps"
        text = req.read().decode()
        assert '"speed":0.9' in text.replace(' ', '') and "eleven_multilingual_v2" in text
        chars = list("Hi sir.")
        return httpx.Response(200, json={
            "audio_base64": base64.b64encode(b"mp3").decode(),
            "alignment": {"characters": chars, "character_start_times_seconds": [0, .1, .2, .3, .4, .5, .6],
                          "character_end_times_seconds": [.1] * 7}})
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_word_times():
    assert word_times(list("Hi  sir."), [0, .1, .2, .3, .4, .5, .6, .7]) == [{"end": 2, "t": 0}, {"end": 8, "t": .4}]


def test_speak_finds_voice_by_name_and_caches():
    calls = []
    v = Voice(Settings(elevenlabs_api_key="k", elevenlabs_speed=0.9), http=fake_http(calls))
    out = v.speak("Hi sir.")
    assert out["audio"] and out["words"] == [{"end": 2, "t": 0}, {"end": 7, "t": .3}]
    v.speak("Hi sir.")
    assert len(calls) == 2  # voice list once, speech once, then cached


def test_not_configured():
    v = Voice(Settings())
    assert not v.configured
    try:
        v.speak("hello")
        assert False
    except VoiceError:
        pass


def test_routes():
    settings = Settings(token=TOKEN, free_voice=False)
    svc = Ultron(settings, Store(), mail=FakeMail(), calendar=FakeCalendar(), weather_fn=lambda: [], news_fn=lambda: [])
    app = create_app(settings, svc, Brain(svc))
    h = {"Authorization": f"Bearer {TOKEN}"}
    with TestClient(app) as c:
        assert c.get("/hud/api/voice", headers=h).json()["enabled"] is False
        assert c.post("/hud/api/speak", json={"text": "hi"}, headers=h).status_code == 404
        assert c.post("/hud/api/speak", json={"text": "hi"}).status_code == 401
        assert c.get("/health").json()["voice"] is False


def test_check_reports_whether_the_voice_really_works():
    assert Voice(Settings()).check() is None  # no key: nothing to check
    good = Voice(Settings(elevenlabs_api_key="k", elevenlabs_speed=0.9), http=fake_http([]))
    assert good.check() is True and good.last_error == ""

    def refuse(req):
        return httpx.Response(401, json={"detail": {"message": "missing the permission voices_read"}})
    bad = Voice(Settings(elevenlabs_api_key="k"), http=httpx.Client(transport=httpx.MockTransport(refuse)))
    assert bad.check() is False and "voices_read" in bad.last_error


def test_free_voice_used_when_elevenlabs_fails(monkeypatch):
    import ultron.voice as vm

    async def fake_edge(text, name):
        assert name == "en-GB-RyanNeural"
        return {"audio": "bXAz", "words": [{"end": 2, "t": 0}]}
    monkeypatch.setattr(vm, "_edge", fake_edge)

    def refuse(req):
        return httpx.Response(401, json={"detail": {"message": "quota_exceeded"}})
    v = Voice(Settings(elevenlabs_api_key="k"), http=httpx.Client(transport=httpx.MockTransport(refuse)))
    assert v.speak_or_free("Hi")["audio"] == "bXAz"
    assert Voice(Settings()).speak_or_free("Hi")["audio"] == "bXAz"  # no key at all: still speaks
    off = Voice(Settings(free_voice=False))
    try:
        off.speak_or_free("Hi")
        assert False
    except VoiceError:
        pass


def test_voice_lab_page_and_unknown_clip():
    settings = Settings(token=TOKEN, free_voice=False)
    svc = Ultron(settings, Store(), mail=FakeMail(), calendar=FakeCalendar(), weather_fn=lambda: [], news_fn=lambda: [])
    with TestClient(create_app(settings, svc, Brain(svc))) as c:
        assert "voice-lab/ryan.mp3" in c.get("/voice-lab").text
        assert c.get("/voice-lab/nope.mp3").status_code == 404


def test_voice_lab_upload_needs_token_and_wav():
    settings = Settings(token=TOKEN, free_voice=False)
    svc = Ultron(settings, Store(), mail=FakeMail(), calendar=FakeCalendar(), weather_fn=lambda: [], news_fn=lambda: [])
    h = {"Authorization": f"Bearer {TOKEN}"}
    with TestClient(create_app(settings, svc, Brain(svc))) as c:
        assert c.post("/voice-lab/upload/a.wav", content=b"RIFFxx").status_code == 401
        assert c.post("/voice-lab/upload/a.wav", content=b"nope", headers=h).status_code == 400
        assert c.post("/voice-lab/upload/a.wav", content=b"RIFFxx", headers=h).status_code == 200
        assert "voice-lab/up/a.wav.wav" in c.get("/voice-lab").text or "voice-lab/up/a" in c.get("/voice-lab").text
        assert c.get("/voice-lab/up/a.wav.wav").content == b"RIFFxx"
