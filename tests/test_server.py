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
        assert r.status_code == 200 and "Good morning, Kyler" in r.json()["text"]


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
        assert c.post("/mcp/wrong-token/", json=init, headers=headers).status_code == 404
        r = c.post(f"/mcp/{TOKEN}", json=init, headers=headers, follow_redirects=False)
        assert r.status_code == 200, r.text
