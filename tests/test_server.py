from fastapi.testclient import TestClient

from fakes import FakeCalendar, FakeMail
from ultron.agent import Brain
from ultron.config import Settings
from ultron.server import create_app, handle_owner_text
from ultron.services import Ultron
from ultron.store import Store

TOKEN = "t" * 32


def build():
    settings = Settings(token=TOKEN)
    svc = Ultron(settings, Store(), mail=FakeMail(), calendar=FakeCalendar(),
                 weather_fn=lambda: [], news_fn=lambda: [])
    brain = Brain(svc)  # no API key: plain brief
    return create_app(settings, svc, brain), svc, brain


def test_auth_and_brief():
    app, _, _ = build()
    with TestClient(app) as c:
        assert c.get("/health").json()["ok"]
        assert c.post("/brief").status_code == 401
        r = c.post("/brief", headers={"Authorization": f"Bearer {TOKEN}"})
        assert r.status_code == 200 and ", Kyler. It's" in r.json()["text"]


def test_sms_disabled_without_twilio():
    app, _, _ = build()
    with TestClient(app) as c:
        assert c.post("/sms", data={"Body": "hi"}).status_code == 404


def test_text_approvals_skip_the_model():
    _, svc, brain = build()
    svc.send_email("a@b.c", "s", "b")
    aid = svc.store.pending_approvals()[0]["id"]
    assert handle_owner_text(brain, f"yes {aid}").startswith("Done")
    assert svc._mail.sent


def test_mcp_bridge_lists_tools():
    app, _, _ = build()
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    init = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}
    with TestClient(app) as c:
        r = c.post(f"/mcp/{TOKEN}/", json=init, headers=headers)
        assert r.status_code == 200, r.text
        r = c.post(f"/mcp/{TOKEN}/", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, headers=headers)
        assert r.status_code == 200, r.text
        assert "startup_brief" in r.text and "approve_action" in r.text
        assert c.post("/mcp/wrong-token/", json=init, headers=headers).status_code == 401
        r = c.post(f"/mcp/{TOKEN}", json=init, headers=headers, follow_redirects=False)
        assert r.status_code == 200, r.text


def test_oauth_connector_flow():
    import base64
    import hashlib
    from urllib.parse import parse_qs, urlparse

    app, _, _ = build()
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    init = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}
    with TestClient(app) as c:
        r = c.post("/mcp", json=init, headers=headers)
        assert r.status_code == 401 and "resource_metadata" in r.headers["www-authenticate"]
        assert c.get("/.well-known/oauth-protected-resource").json()["authorization_servers"]
        meta = c.get("/.well-known/oauth-authorization-server").json()
        assert meta["registration_endpoint"].endswith("/register")
        cb = "https://claude.ai/api/mcp/auth_callback"
        reg = c.post("/register", json={"redirect_uris": [cb], "client_name": "Claude"})
        assert reg.status_code == 201
        cid = reg.json()["client_id"]
        verifier = "v" * 50
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        q = {"response_type": "code", "client_id": cid, "redirect_uri": cb, "state": "s1",
             "code_challenge": challenge, "code_challenge_method": "S256"}
        assert c.get("/authorize", params=q).status_code == 200
        form = {k: v for k, v in q.items() if k != "response_type"}
        bad = c.post("/authorize", data={**form, "owner_key": "nope"}, follow_redirects=False)
        assert bad.status_code == 401
        ok = c.post("/authorize", data={**form, "owner_key": TOKEN}, follow_redirects=False)
        assert ok.status_code == 302
        loc = urlparse(ok.headers["location"])
        params = parse_qs(loc.query)
        assert params["state"] == ["s1"]
        code = params["code"][0]
        tok = c.post("/token", data={"grant_type": "authorization_code", "code": code, "client_id": cid,
                                     "redirect_uri": cb, "code_verifier": verifier})
        assert tok.status_code == 200, tok.text
        access = tok.json()["access_token"]
        # code can't be reused
        assert c.post("/token", data={"grant_type": "authorization_code", "code": code, "client_id": cid,
                                      "redirect_uri": cb, "code_verifier": verifier}).status_code == 400
        auth = {**headers, "Authorization": f"Bearer {access}"}
        assert c.post("/mcp", json=init, headers=auth).status_code == 200
        r = c.post("/mcp/", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, headers=auth)
        assert "startup_brief" in r.text
        ref = c.post("/token", data={"grant_type": "refresh_token", "refresh_token": tok.json()["refresh_token"],
                                     "client_id": cid})
        assert ref.status_code == 200 and ref.json()["access_token"] != access
        # sign-in survives a restart with a fresh database (same key)
        app2, _, _ = build()
        with TestClient(app2) as c2:
            assert c2.post("/mcp", json=init, headers=auth).status_code == 200
            assert c2.post("/token", data={"grant_type": "refresh_token",
                                           "refresh_token": tok.json()["refresh_token"]}).status_code == 200
        forged = access[:-2] + ("AA" if not access.endswith("AA") else "BB")
        assert c.post("/mcp", json=init, headers={**headers, "Authorization": f"Bearer {forged}"}).status_code == 401


def test_hud_page_and_panels():
    settings = Settings(token=TOKEN)
    hourly = [{"time": "2026-11-30T15:00:00-08:00", "temperature": 46, "unit": "F", "summary": "Light Rain", "rain_chance": 80, "wind": "8 mph"}]
    svc = Ultron(settings, Store(), mail=FakeMail(), calendar=FakeCalendar(), weather_fn=lambda: [],
                 news_fn=lambda: [], hourly_fn=lambda: hourly, week_weather_fn=lambda: [])
    app = create_app(settings, svc, Brain(svc))
    auth = {"Authorization": f"Bearer {TOKEN}"}
    with TestClient(app) as c:
        page = c.get("/hud")
        assert page.status_code == 200 and "<title>Ultron</title>" in page.text
        assert c.get("/hud/api/panels").status_code == 401
        p = c.get("/hud/api/panels", headers=auth).json()
        assert p["mail"][0]["from"] == "Sam" and p["hourly"] == hourly
        assert p["today"] is not None and p["reminders"][0]["title"] == "Pay rent"
        assert c.get("/hud/api/week", headers=auth).json()["events"] is not None
        m = c.get(f"/hud/api/mail/{p['mail'][0]['uid']}", headers=auth).json()
        assert m["from"] == "Sam" and "body" in m
        assert c.get("/hud/api/mail/nope", headers=auth).status_code == 404


def test_phone_numbers_match_in_any_format():
    from ultron.server import e164, same_phone

    assert same_phone("+15415550100", "(541) 555-0100")
    assert same_phone("+1 541-555-0100", "15415550100")
    assert not same_phone("+15415550199", "541-555-0100")
    assert not same_phone("", "")
    assert e164("541 555 0100") == "+15415550100"


def test_consent_page_is_public():
    app, _, _ = build()
    with TestClient(app) as c:
        r = c.get("/sms/consent")
        assert r.status_code == 200 and "STOP" in r.text
        assert "do not sell or share your SMS opt-in data" in c.get("/privacy").text
        assert "Message and data rates may apply" in c.get("/terms").text


def _sms_app(monkeypatch):
    import ultron.server as server

    sent = []
    monkeypatch.setattr(server, "send_sms", lambda settings, text: sent.append(text))
    settings = Settings(token=TOKEN, twilio_account_sid="AC1", twilio_auth_token="secret",
                        twilio_from_number="+18885550100", owner_phone="541-555-0100",
                        public_base_url="https://ultron.test")
    svc = Ultron(settings, Store(), mail=FakeMail(), calendar=FakeCalendar(),
                 weather_fn=lambda: [], news_fn=lambda: [])
    return create_app(settings, svc, Brain(svc)), svc, sent


def _signed(form):
    from twilio.request_validator import RequestValidator

    sig = RequestValidator("secret").compute_signature("https://ultron.test/sms", form)
    return {"X-Twilio-Signature": sig}


def test_owner_text_is_answered_by_a_follow_up_text(monkeypatch):
    app, svc, sent = _sms_app(monkeypatch)
    svc.send_email("a@b.c", "s", "b")
    aid = svc.store.pending_approvals()[0]["id"]
    form = {"From": "+15415550100", "Body": f"yes {aid}"}
    with TestClient(app) as c:
        r = c.post("/sms", data=form, headers=_signed(form))
        assert r.status_code == 200 and "<Message>" not in r.text
    assert sent and sent[0].startswith("Done")


def test_strangers_and_bad_signatures_are_ignored(monkeypatch):
    app, _, sent = _sms_app(monkeypatch)
    stranger = {"From": "+15415550199", "Body": "brief"}
    with TestClient(app) as c:
        assert c.post("/sms", data=stranger, headers=_signed(stranger)).status_code == 204
        owner = {"From": "+15415550100", "Body": "brief"}
        assert c.post("/sms", data=owner, headers={"X-Twilio-Signature": "nope"}).status_code == 403
        stop = {"From": "+15415550100", "Body": "STOP"}
        assert c.post("/sms", data=stop, headers=_signed(stop)).status_code == 200
        start = {"From": "+15415550100", "Body": "start"}
        assert "subscribed" in c.post("/sms", data=start, headers=_signed(start)).text
    assert sent == []


def test_twilio_setup_skips_without_keys():
    from ultron.server import point_twilio_at_ultron

    assert point_twilio_at_ultron(Settings(token=TOKEN)) == "skipped"
