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


# ---- "show me my brain" (approved mockup 2026-12-01) ----

def test_graph_links_folders_and_wikilinks(tmp_path):
    _, svc = make(tmp_path)
    svc.notes_action("create", "School/MATH 241/MATH 241", "Covers [[Chain rule]].")
    svc.notes_action("create", "School/MATH 241/Chain rule", "f(g(x))")
    g = svc.notes.graph()
    ids = {n["id"] for n in g["nodes"]}
    assert "School/MATH 241/" not in ids  # the folder note is the folder's single hub
    pairs = {(l["source"], l["target"]) for l in g["links"]}
    assert ("School/MATH 241/Chain rule.md", "School/MATH 241/MATH 241.md") in pairs
    assert ("School/", "School/MATH 241/MATH 241.md") in pairs


def test_new_notes_get_linked_to_related_notes(tmp_path):
    _, svc = make(tmp_path)
    svc.notes_action("create", "School/MATH 241/Derivatives", "Rates of change and slopes.")
    svc.notes_action("create", "School/MATH 241/Chain rule", "A rule for derivatives of nested functions.")
    text = json.loads(svc.notes_action("read", "Chain rule"))["text"]
    assert "Related: [[Derivatives]]" in text
    svc.notes_action("create", "Has links", "Already points at [[Derivatives]].")
    assert "Related:" not in json.loads(svc.notes_action("read", "Has links"))["text"]


def test_brain_graph_includes_memories_and_api(tmp_path):
    settings, svc = make(tmp_path)
    svc.notes.ensure()
    svc.remember("food", "Kyler loves Thai food")
    g = svc.brain_graph()
    labels = {n["label"] for n in g["nodes"]}
    assert {"Ultron's memory", "Food memories", "Kyler loves Thai food", "About me"} <= labels
    with TestClient(create_app(settings, svc, Brain(svc))) as c:
        assert c.get("/hud/api/brain").status_code == 401
        h = {"Authorization": f"Bearer {TOKEN}"}
        assert len(c.get("/hud/api/brain", headers=h).json()["nodes"]) == len(g["nodes"])
        assert c.get("/hud/api/brain/note", params={"path": "About me.md"}, headers=h).json()["note"] == "About me.md"
        assert c.get("/hud/api/brain/note", params={"path": "../ultron.db"}, headers=h).status_code == 404
        js = c.get("/hud/brain.js")
        assert js.status_code == 200 and "window.__brain" in js.text


def test_interface_hands_questions_to_the_brain_view():
    from pathlib import Path
    app = (Path(__file__).resolve().parents[1] / "ultron" / "hud" / "app.html").read_text()
    assert '<script src="/hud/brain.js" defer></script>' in app
    assert "if (window.__brain && await window.__brain.handle(question)) return;" in app
    assert "(bigOpen || window.__brainOpen) ? cornerR() : stageR()" in app


def test_brain_graph_links_canvas_classes_and_work_to_class_notes(tmp_path):
    import httpx
    from test_canvas import NOW, FakeCanvasApi

    from ultron.canvas import Canvas

    settings = Settings(token=TOKEN, data_dir=tmp_path, canvas_url="canvas.uoregon.edu", canvas_token="tok")
    cv = Canvas(settings, http=httpx.Client(transport=httpx.MockTransport(FakeCanvasApi())))
    cv.now = lambda: NOW
    svc = Ultron(settings, Store(), mail=FakeMail(), calendar=FakeCalendar(), canvas=cv,
                 weather_fn=lambda: [], news_fn=lambda: [])
    svc.notes_action("create", "School/WR 121/WR 121", "Writing class hub.")
    g = svc.brain_graph()
    by_id = {n["id"]: n for n in g["nodes"]}
    pairs = {(l["source"], l["target"]) for l in g["links"]}
    wr = by_id["School/WR 121/WR 121.md"]  # the class joins its existing hub note
    assert "WR 121 College Composition on Canvas" in wr["extra"] and "A (93.5%)" in wr["extra"]
    assert ("canvas:", wr["id"]) in pairs
    bi = next(n for n in g["nodes"] if n["label"] == "BI 211")  # no notes yet: its own class node
    assert bi["kind"] == "course" and ("canvas:", bi["id"]) in pairs
    essay = next(n for n in g["nodes"] if n["label"] == "Essay 2 draft")
    assert essay["kind"] == "assignment" and essay["text"].startswith("Due ") and "50 points" in essay["text"]
    assert (wr["id"], essay["id"]) in pairs
    lab = next(n for n in g["nodes"] if n["label"] == "Lab 3")
    assert lab["missing"] and (bi["id"], lab["id"]) in pairs
    assert "Reading response" not in {n["label"] for n in g["nodes"]}  # done work stays out


def test_brain_graph_without_canvas_or_when_canvas_fails(tmp_path):
    import httpx
    from test_canvas import FakeCanvasApi

    from ultron.canvas import Canvas

    _, svc = make(tmp_path)
    svc.notes.ensure()
    assert not any(n["id"].startswith("canvas:") for n in svc.brain_graph()["nodes"])
    settings = Settings(token=TOKEN, data_dir=tmp_path, canvas_url="canvas.uoregon.edu", canvas_token="old")
    cv = Canvas(settings, http=httpx.Client(transport=httpx.MockTransport(FakeCanvasApi(status=401))))
    svc = Ultron(settings, Store(), mail=FakeMail(), calendar=FakeCalendar(), canvas=cv,
                 weather_fn=lambda: [], news_fn=lambda: [])
    svc.notes.ensure()
    g = svc.brain_graph()  # an expired Canvas token never breaks the brain view
    assert g["nodes"] and not any(n["id"].startswith("canvas:") for n in g["nodes"])


def test_brain_demo_timings_can_be_read_back(tmp_path):
    settings, svc = make(tmp_path)
    h = {"Authorization": f"Bearer {TOKEN}"}
    with TestClient(create_app(settings, svc, Brain(svc))) as c:
        assert c.post("/hud/api/brain/perf", json={"frames": 9}).status_code == 401
        c.post("/hud/api/brain/perf", json={"frames": 1800, "median_ms": 16.7, "p95_ms": 17.1, "max_ms": 33, "janky": 0, "x": 1}, headers=h)
        run = c.get("/hud/api/brain/perf", headers=h).json()["runs"][0]
        assert run["median_ms"] == 16.7 and "x" not in run


def test_brain_graph_shows_calendar_events_fresh_each_time(tmp_path):
    _, svc = make(tmp_path)
    svc.notes_action("create", "School/MATH 241/MATH 241", "Class hub.")
    svc.calendar.events_list.append({"uid": "m1", "title": "MATH 241 midterm", "start": "2026-12-03T10:00:00-08:00",
                                     "end": "2026-12-03T11:00:00-08:00", "location": "Room 101", "calendar": "School"})
    g = svc.brain_graph()
    pairs = {(l["source"], l["target"]) for l in g["links"]}
    mid = next(n for n in g["nodes"] if n["label"] == "MATH 241 midterm")
    assert mid["kind"] == "event" and "Thursday, December 3, 10:00 to 11:00 AM" in mid["text"] and "Room 101" in mid["text"]
    assert ("cal:", mid["id"]) in pairs and ("School/MATH 241/MATH 241.md", mid["id"]) in pairs
    assert "Dentist" in {n["label"] for n in g["nodes"]}
    svc.calendar.events_list = [e for e in svc.calendar.events_list if e["title"] != "Dentist"]  # Kyler deletes it on the iPhone
    assert "Dentist" not in {n["label"] for n in svc.brain_graph()["nodes"]}


class StubSpotify:
    connected = configured = True

    def now_playing(self):
        return {"playing": True, "text": "One More Time by Daft Punk", "title": "One More Time", "device": "PC"}

    def my_playlists(self):
        return [{"name": "Gym Hits", "uri": "spotify:playlist:1", "tracks": 40}]

    def recently_played(self, limit=10):
        return ["One More Time by Daft Punk", "Aerodynamic by Daft Punk", "Hey Jude by The Beatles"]


def test_brain_graph_has_people_grok_music_and_telegram(tmp_path):
    settings = Settings(token=TOKEN, data_dir=tmp_path)
    mail = FakeMail([
        {"uid": "1", "from": "Sam Lee <sam@example.com>", "subject": "Dinner Friday?", "date": "2026-11-30T08:00:00",
         "snippet": "Are we still on?"},
        {"uid": "2", "from": "Sam Lee <sam@example.com>", "subject": "Re: notes", "date": "2026-11-29T08:00:00", "snippet": "x"},
        {"uid": "3", "from": "Deals <no-reply@shop.com>", "subject": "50% off", "date": "2026-11-29T08:00:00", "snippet": "x"},
        {"uid": "4", "from": "Grok <reports@x.ai>", "subject": "Your weekly market report", "date": "2026-11-28T08:00:00",
         "snippet": "Stocks rose this week."},
    ])
    svc = Ultron(settings, Store(), mail=mail, calendar=FakeCalendar(), spotify=StubSpotify(),
                 weather_fn=lambda: [], news_fn=lambda: [])
    svc.calendar.events_list.append({"uid": "d", "title": "Dinner with Sam", "start": "2026-12-04T19:00:00-08:00",
                                     "end": "2026-12-04T21:00:00-08:00"})
    svc.notes_action("create", "School/MATH 241/MATH 241", "Class hub.")
    svc.notes_action("create", "Personal/Gym routine", "Legs on Monday.")
    svc.store.add_message("telegram", "user", "what's due in MATH 241 this week?")
    svc.store.add_message("telegram", "assistant", "Homework 9 is due tomorrow.")
    g = svc.brain_graph()
    by_label = {n["label"]: n for n in g["nodes"]}
    pairs = {(l["source"], l["target"]) for l in g["links"]}
    sam = by_label["Sam Lee"]
    assert sam["kind"] == "contact" and sam["text"].startswith("2 recent emails") and "Dinner Friday?" in sam["text"]
    assert (sam["id"], by_label["Dinner with Sam"]["id"]) in pairs  # a contact links to events naming them
    assert "Deals" not in by_label  # no-reply senders aren't people
    report = by_label["Your weekly market report"]
    assert report["kind"] == "report" and "Stocks rose" in report["text"] and ("grok:", report["id"]) in pairs
    gym = by_label["Gym Hits"]
    assert ("sp:", gym["id"]) in pairs and (gym["id"], "Personal/Gym routine.md") in pairs
    assert "Now playing: One More Time" in by_label and "Aerodynamic" in by_label["Daft Punk"]["text"]
    chat = next(n for n in g["nodes"] if n["kind"] == "chat")
    assert "Homework 9 is due tomorrow." in chat["text"] and ("School/MATH 241/MATH 241.md", chat["id"]) in pairs


def test_a_slow_or_broken_source_never_breaks_the_brain(tmp_path, monkeypatch):
    import ultron.brain_sources as bs

    _, svc = make(tmp_path)
    svc.notes.ensure()

    def boom(*a, **k):
        raise RuntimeError("iCloud is down")

    svc.mail.list_messages = boom
    monkeypatch.setattr(svc, "calendar_events", lambda **k: __import__("time").sleep(0.5) or [])
    monkeypatch.setattr(bs, "FETCH_TIMEOUT", 0.1)
    g = svc.brain_graph()
    assert g["nodes"] and not any(n["kind"] in ("contact", "event") for n in g["nodes"])


def test_canvas_grades_are_their_own_nodes(tmp_path):
    import httpx
    from test_canvas import NOW, FakeCanvasApi

    from ultron.canvas import Canvas

    settings = Settings(token=TOKEN, data_dir=tmp_path, canvas_url="canvas.uoregon.edu", canvas_token="tok")
    cv = Canvas(settings, http=httpx.Client(transport=httpx.MockTransport(FakeCanvasApi())))
    cv.now = lambda: NOW
    svc = Ultron(settings, Store(), mail=FakeMail(), calendar=FakeCalendar(), canvas=cv,
                 weather_fn=lambda: [], news_fn=lambda: [])
    labels = {n["label"]: n for n in svc.brain_graph()["nodes"]}
    assert labels["WR 121 grade: A"]["kind"] == "grade" and "93.5%" in labels["WR 121 grade: A"]["text"]
    assert labels["Essay 1: 45/50"]["text"].endswith("45 out of 50.")


def test_brain_graph_maps_pc_files_by_name_only(tmp_path):
    import json as _json

    _, svc = make(tmp_path)
    svc.notes_action("create", "School/MATH 241/MATH 241", "Class hub.")
    calls = []

    class StubPc:
        def online(self):
            return True

        def run(self, action, args, wait=15):
            calls.append(action)
            return _json.dumps({"folders": [{"name": "Documents (OneDrive)", "items": [
                {"name": "MATH 241", "dir": True, "items": [{"name": "Midterm review.pdf", "dir": False}]},
                {"name": "Resume.docx", "dir": False}]}], "count": 4, "capped": False})

    svc.pc = StubPc()
    g = svc.brain_graph()
    by_id = {n["id"]: n for n in g["nodes"]}
    pairs = {(l["source"], l["target"]) for l in g["links"]}
    folder = by_id["pc:Documents (OneDrive)/MATH 241"]
    assert folder["kind"] == "pcfolder" and "Midterm review.pdf" in folder["text"]
    assert by_id["pc:Documents (OneDrive)/Resume.docx"]["kind"] == "file"
    assert ("School/MATH 241/MATH 241.md", folder["id"]) in pairs  # the class links to its PC folder
    svc.brain_graph()
    assert calls == ["map_files"]  # cached, so the PC isn't asked on every open

    class OfflinePc(StubPc):
        def run(self, action, args, wait=15):
            return "The PC isn't connected right now."

    _, svc2 = make(tmp_path / "b")
    svc2.pc = OfflinePc()
    assert not any(n["id"].startswith("pc:") for n in svc2.brain_graph()["nodes"])


def test_pc_files_skip_installers_and_cap_busy_folders(tmp_path):
    import json as _json

    _, svc = make(tmp_path)
    items = [{"name": f"file{i}.pdf", "dir": False} for i in range(60)] + [
        {"name": "Grok_Setup.exe", "dir": False}, {"name": "Projects", "dir": True}]

    class StubPc:
        def online(self):
            return True

        def run(self, action, args, wait=15):
            return _json.dumps({"folders": [{"name": "Downloads", "items": items}], "count": 62, "capped": False})

    svc.pc = StubPc()
    ids = {n["id"] for n in svc.brain_graph()["nodes"]}
    assert "pc:Downloads/Projects" in ids and "pc:Downloads/Grok_Setup.exe" not in ids
    assert sum(1 for i in ids if i.startswith("pc:Downloads/")) == 30  # folders first, then capped


def test_brain_graph_shows_what_ultron_learned(tmp_path):
    _, svc = make(tmp_path)
    svc.notes_action("create", "School/MATH 241/MATH 241", "Class hub.")
    svc.store.add_lesson("Kyler wants short answers about MATH 241 homework", source="feedback")
    g = svc.brain_graph()
    lesson = next(n for n in g["nodes"] if n["kind"] == "lesson")
    pairs = {(l["source"], l["target"]) for l in g["links"]}
    assert "from your feedback" in lesson["text"] and ("ls:", lesson["id"]) in pairs
    assert ("School/MATH 241/MATH 241.md", lesson["id"]) in pairs


def test_brain_graph_shows_weather_and_headlines(tmp_path):
    settings = Settings(token=TOKEN, data_dir=tmp_path)
    svc = Ultron(settings, Store(), mail=FakeMail(), calendar=FakeCalendar(),
                 weather_fn=lambda: [], news_fn=lambda: [{"title": "City council passes budget", "link": "x"}],
                 week_weather_fn=lambda: [{"name": "Thursday", "temperature": 48, "unit": "F", "summary": "Rain",
                                           "detail": "Rain likely, high near 48.", "rain_chance": 80}])
    svc.calendar.events_list.append({"uid": "m1", "title": "Midterm", "start": "2026-12-03T10:00:00-08:00",
                                     "end": "2026-12-03T11:00:00-08:00"})  # a Thursday
    g = svc.brain_graph()
    by = {n["id"]: n for n in g["nodes"]}
    pairs = {(l["source"], l["target"]) for l in g["links"]}
    assert by["wx:0"]["kind"] == "weather" and "Rain likely" in by["wx:0"]["text"] and ("wx:", "wx:0") in pairs
    ev = next(n for n in g["nodes"] if n["label"] == "Midterm")
    assert ("wx:0", ev["id"]) in pairs  # Thursday's weather links to Thursday's events
    wx = next(n for n in g["nodes"] if n["id"] == "wx:0")
    assert wx["day"] == "Thursday" and wx["temp"] == "48\u00b0F" and wx["sky"] == "Rain"  # the timeline places weather by day
    assert by["news:0"]["kind"] == "news" and ("news:", "news:0") in pairs


def test_galaxy_view_is_wired_in():
    """Kyler approved the galaxy (black hole, spinnable 3D) as the brain view: "pull up my galaxy" opens it,
    and the old brain phrases still do. If this fails, the change undid the approved galaxy."""
    from pathlib import Path
    js = (Path(__file__).resolve().parent.parent / "ultron" / "hud" / "brain.js").read_text(encoding="utf-8")
    assert "galaxy" in js.split("const OPEN =")[1].split("\n")[0] and "brain" in js.split("const OPEN =")[1].split("\n")[0]
    for needle in ("renderBH", "shootingStars", "Qs = Math.max(0.5", "window.__brain = {"):
        assert needle in js, needle


def test_brain_graph_has_trading_system_with_profit_and_loss(tmp_path):
    from ultron import brain_sources
    from ultron.store import Store

    class Svc:
        store = Store()
    Svc.store.add_trades([
        {"ts": "2026-12-01T09:00", "bot": "Alpha", "asset": "BTC", "side": "sell", "size": "0.05", "price": "91400", "result": "+$65"},
        {"ts": "2026-12-01T10:00", "bot": "Alpha", "asset": "ETH", "side": "sell", "size": "1", "price": "3000", "result": "-$20"}])
    g = {"nodes": [], "links": []}
    brain_sources._trading(Svc(), g, {})
    by = {n["id"]: n for n in g["nodes"]}
    assert by["trading:"]["label"] == "Trading" and by["trading:bot:alpha"]["folder"] == "Trading"
    assert sorted(n["pl"] for n in g["nodes"] if n["kind"] == "trade") == ["gain", "loss"]
    assert len(g["links"]) == 3
    empty = {"nodes": [], "links": []}
    Svc.store = Store()
    brain_sources._trading(Svc(), empty, {})
    assert empty["nodes"] == []


def test_galaxy_opens_with_any_natural_wording():
    import re, shutil, subprocess
    from pathlib import Path
    node = shutil.which("node")
    if not node:
        return
    js = (Path(__file__).resolve().parent.parent / "ultron" / "hud" / "brain.js").read_text(encoding="utf-8")
    line = js.split("const OPEN = ")[1].split("\n")[0].rstrip().rstrip(";")
    probe = "const OPEN=" + line + ";process.stdout.write(JSON.stringify(process.argv.slice(1).map(x=>OPEN.test(x))))"
    yes = ["Open up my galaxy", "open my galaxy", "pull up my galaxy", "show me the galaxy", "launch the galaxy",
           "galaxy", "my galaxy", "hey ultron open the galaxy", "fire up my galaxy", "go to my galaxy",
           "can you open up my galaxy for me", "show me my brain"]
    no = ["what is the weather", "close the galaxy", "play galaxy by queen on spotify", "start playing galaxy quest"]
    out = subprocess.run([node, "-e", probe, *yes, *no], capture_output=True, text=True, check=True).stdout
    import json
    assert json.loads(out) == [True] * len(yes) + [False] * len(no)


def test_ctrl_g_opens_the_galaxy_silently():
    """Kyler asked for a Ctrl+G shortcut (2026-12-01) for when he can't talk: opens quietly, again closes."""
    from pathlib import Path
    js = (Path(__file__).resolve().parent.parent / "ultron" / "hud" / "brain.js").read_text(encoding="utf-8")
    block = js.split("// Ctrl+G opens")[1].split("window.__brain = {")[0]
    assert '"g"' in block and "e.ctrlKey" in block and 'openBrain("show me my brain", true)' in block and "close(true)" in block


def test_ctrl_space_space_also_opens_the_galaxy():
    """Kyler asked (2026-12-10): Ctrl+Space twice toggles the galaxy like Ctrl+G, which must still work."""
    from pathlib import Path
    js = (Path(__file__).resolve().parent.parent / "ultron" / "hud" / "brain.js").read_text(encoding="utf-8")
    block = js.split("// Ctrl+Space, Space")[1].split("window.__brain = {")[0]
    assert '"Space"' in block and "e.ctrlKey" in block and 'openBrain("show me my brain", true)' in block and "close(true)" in block
    assert '"g"' in js


def test_trading_system_orbits_in_the_galaxy_script():
    """The Trading solar system keeps its planets and moons at fixed orbit distances while they move."""
    import shutil
    import subprocess
    from pathlib import Path

    import pytest

    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    src = (Path(__file__).parent.parent / "ultron" / "hud" / "brain.js").read_text(encoding="utf-8")
    code = src[src.index("  function tradingSystem()"):src.index("  function sprite(color)")]
    js = ("const hashf=(x)=>{let h=0;for(const c of String(x))h=(h*31+c.charCodeAt(0))%10000;return h/10000};"
          "let reduce=false,rmax=300,G;const proj=(x,y,z)=>({X:x,Y:y,d:z,k:1});" + code +
          "const sun={id:'trading:'},bot={id:'trading:bot:a'},m=[1,2,3].map(i=>({id:'trading:'+i}));"
          "G={byId:new Map([['trading:',sun]]),nodes:[sun,bot,...m],links:[{source:sun,target:bot},...m.map(x=>({source:bot,target:x}))]};"
          "tradingSystem();const d=(a,b)=>Math.hypot(a.X-b.X,a.Z-b.Z);const r0=[d(bot,sun),d(m[0],bot)];"
          "orbitTick(7000);const r1=[d(bot,sun),d(m[0],bot)];let rings=0;"
          "drawOrbits({beginPath(){rings++},moveTo(){},lineTo(){},stroke(){}},1);"
          "console.log(JSON.stringify({r0,r1,rings,sun:!!sun.sun,planet:!!bot.planet,moon:!!m[0].moon}));")
    import json
    out = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out["sun"] and out["planet"] and out["moon"] and out["rings"] == 4
    assert all(abs(a - b) < 1e-6 for a, b in zip(out["r0"], out["r1"]))


def test_galaxy_opens_fast_from_a_cached_graph_and_keeps_its_announcement_short(tmp_path):
    """2026-12-02: 'show me my galaxy' waited on every slow source each time, then read out stats nobody asked for."""
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "ultron"
    routes = (root / "hud_routes.py").read_text(encoding="utf-8")
    block = routes.split('@router.get("/hud/api/brain", ')[1].split("# ---- ")[0]
    assert "brain_cache" in block and "> 90" in block and "asyncio.create_task(refresh())" in block
    js = (root / "hud" / "brain.js").read_text(encoding="utf-8")
    assert 'say(notes ? "Here\'s your galaxy."' in js
    assert 'api("/hud/api/brain")' in (root / "hud" / "app.html").read_text(encoding="utf-8")


def test_second_galaxy_request_does_not_rebuild_the_graph(tmp_path):
    settings, svc = make(tmp_path)
    svc.notes.ensure()
    calls = []
    real = svc.brain_graph
    svc.brain_graph = lambda: (calls.append(1), real())[1]
    with TestClient(create_app(settings, svc, Brain(svc))) as c:
        h = {"Authorization": f"Bearer {TOKEN}"}
        a = c.get("/hud/api/brain", headers=h).json()
        b = c.get("/hud/api/brain", headers=h).json()
    assert a == b and len(calls) == 1


def test_opening_the_interface_warms_the_galaxy(tmp_path):
    import time
    settings, svc = make(tmp_path)
    svc.notes.ensure()
    calls = []
    real = svc.brain_graph
    svc.brain_graph = lambda: (calls.append(1), real())[1]
    with TestClient(create_app(settings, svc, Brain(svc))) as c:
        c.get("/hud")
        for _ in range(50):
            if calls:
                break
            time.sleep(0.1)
        time.sleep(0.3)
        h = {"Authorization": f"Bearer {TOKEN}"}
        c.get("/hud/api/brain", headers=h)
    assert len(calls) == 1  # built when the page loaded, then served from the cache
