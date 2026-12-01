"""Obsidian notes: the vault on Ultron's server and the WebDAV sync Obsidian uses."""

import base64
import json

from fastapi.testclient import TestClient

from fakes import FakeCalendar, FakeMail
from ultron.agent import Brain
from ultron.config import Settings
from ultron.notes import Notes, dav_password
from ultron.server import create_app
from ultron.services import Ultron
from ultron.store import Store

TOKEN = "t" * 32


def make(tmp_path):
    settings = Settings(token=TOKEN, data_dir=tmp_path)
    svc = Ultron(settings, Store(), mail=FakeMail(), calendar=FakeCalendar(), weather_fn=lambda: [], news_fn=lambda: [])
    return settings, svc


def test_write_read_search_and_append(tmp_path):
    _, svc = make(tmp_path)
    assert "Saved School/MATH 241/Week 9.md" in svc.notes_action("create", "School/MATH 241/Week 9", "# Week 9\nChain rule")
    assert "already exists" in svc.notes_action("create", "School/MATH 241/Week 9", "again")
    svc.notes_action("append", "School/MATH 241/Week 9", "Product rule")
    read = svc.notes_action("read", "week 9")  # loose name finds it
    assert "Chain rule\nProduct rule" in json.loads(read)["text"]
    assert "Week 9" in svc.notes_action("search", query="product rule")
    assert (tmp_path / "obsidian" / "Ultron" / "School" / "MATH 241" / "Week 9.md").exists()


def test_paths_cannot_escape_the_vault(tmp_path):
    _, svc = make(tmp_path)
    for bad in ("../secrets", "../../ultron.db", ".obsidian/plugins/x", "a/../../b"):
        assert "isn't allowed" in svc.notes_action("create", bad, "x")
    assert not (tmp_path / "secrets.md").exists()


def test_delete_needs_approval_and_goes_to_trash(tmp_path):
    _, svc = make(tmp_path)
    svc.notes_action("create", "Old idea", "x")
    reply = svc.notes_action("delete", "Old idea")
    assert "approval" in reply.lower()
    vault = tmp_path / "obsidian" / "Ultron"
    assert (vault / "Old idea.md").exists()
    aid = svc.store.pending_approvals()[0]["id"]
    assert svc.execute_approval(aid).startswith("Done")
    assert not (vault / "Old idea.md").exists() and (vault / ".trash" / "Old idea.md").exists()


def test_memory_note_and_about_me_reach_the_brain(tmp_path):
    _, svc = make(tmp_path)
    svc.notes.ensure()
    svc.remember("food", "Kyler loves Thai food")
    memory = (tmp_path / "obsidian" / "Ultron" / "Ultron" / "Memory.md").read_text()
    assert "## Food" in memory and "- Kyler loves Thai food" in memory
    (tmp_path / "obsidian" / "Ultron" / "About me.md").write_text("# About me\n\nI work out at 6 AM.\n")
    prompt = Brain(svc).system_prompt()
    assert "I work out at 6 AM." in prompt


def test_empty_about_me_template_is_not_sent(tmp_path):
    _, svc = make(tmp_path)
    svc.notes.ensure()
    assert svc.notes.about_me() == ""
    assert "About me" not in Brain(svc).system_prompt()


def test_brain_and_connector_have_notes_tools(tmp_path):
    _, svc = make(tmp_path)
    assert "notes" in {t.name for t in Brain(svc).tools}


def test_webdav_sync_for_obsidian(tmp_path):
    settings, svc = make(tmp_path)
    pw = dav_password(settings)
    assert len(pw) == 32 and pw == dav_password(settings)  # stable, derived from the token
    auth = {"Authorization": "Basic " + base64.b64encode(f"kyler:{pw}".encode()).decode()}
    app = create_app(settings, svc, Brain(svc))
    with TestClient(app) as c:
        assert c.request("PROPFIND", "/dav/Ultron/", headers={"Depth": "1"}).status_code == 401
        bad = {"Authorization": "Basic " + base64.b64encode(b"kyler:wrong").decode()}
        assert c.request("PROPFIND", "/dav/Ultron/", headers={"Depth": "1", **bad}).status_code == 401
        r = c.request("PROPFIND", "/dav/Ultron/", headers={"Depth": "1", **auth})
        assert r.status_code == 207 and "/dav/Ultron/About%20me.md" in r.text
        assert c.request("MKCOL", "/dav/Ultron/Phone/", headers=auth).status_code == 201
        assert c.put("/dav/Ultron/Phone/Idea.md", content=b"# From my phone\n", headers=auth).status_code == 201
        assert c.get("/health").json()["obsidian"]["ready"] is True
        assert "From my phone" in svc.notes_action("read", "Idea")
        svc.notes_action("append", "Idea", "Ultron added this")
        assert "Ultron added this" in c.get("/dav/Ultron/Phone/Idea.md", headers=auth).text


def test_ultron_db_is_not_reachable_over_webdav(tmp_path):
    settings, svc = make(tmp_path)
    (tmp_path / "ultron.db").write_text("secret")
    pw = dav_password(settings)
    auth = {"Authorization": "Basic " + base64.b64encode(f"kyler:{pw}".encode()).decode()}
    with TestClient(create_app(settings, svc, Brain(svc))) as c:
        assert c.get("/dav/../ultron.db", headers=auth).status_code in (400, 404)
        assert c.get("/dav/%2e%2e/ultron.db", headers=auth).status_code in (400, 404)


def test_notes_status_counts(tmp_path):
    settings, _ = make(tmp_path)
    n = Notes(settings)
    n.ensure()
    assert n.status() == {"ready": True, "notes": 1}
