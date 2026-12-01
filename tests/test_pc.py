"""PC control: the server queue, the approval rules, and the PC-side safety limits."""

import threading

import pytest
from fastapi.testclient import TestClient

import pc_control
from pc_control import PC, Refused, best_match, handle
from ultron.agent import Brain
from ultron.config import Settings
from ultron.pc import COMMAND_TTL, RISKY_ACTIONS, SAFE_ACTIONS, PcControl
from ultron.server import create_app
from ultron.services import Ultron
from ultron.store import Store

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.now += s


def make_svc():
    return Ultron(Settings(token=TOKEN), Store())


# ---- server side ---------------------------------------------------------------------

def test_offline_pc_is_reported_and_nothing_is_queued():
    svc = make_svc()
    assert "isn't connected" in svc.pc_action("open_app", "Spotify")
    assert svc.pc.next_command() is None


def test_safe_action_runs_through_the_queue():
    svc = make_svc()
    svc.pc.next_command()  # PC checks in

    def pc_side():
        for _ in range(100):
            cmd = svc.pc.next_command()
            if cmd:
                assert cmd["action"] == "open_app" and cmd["args"]["target"] == "Spotify"
                svc.pc.report(cmd["id"], True, "Opened Spotify.")
                return
            threading.Event().wait(0.05)

    t = threading.Thread(target=pc_side)
    t.start()
    assert svc.pc_action("open_app", "Spotify") == "Opened Spotify."
    t.join()


@pytest.mark.parametrize("action", sorted(RISKY_ACTIONS))
def test_risky_actions_only_queue_an_approval(action):
    svc = make_svc()
    svc.pc.next_command()
    reply = svc.pc_action(action, "C:\\Users\\kyler\\Documents\\x.txt", destination="C:\\Users\\kyler\\Desktop")
    assert "needs Kyler's approval" in reply
    assert svc.pc.next_command() is None  # nothing reached the PC
    assert svc.store.pending_approvals()[0]["action"] == "pc_command"


def test_approved_pc_command_runs_and_failure_is_recorded():
    svc = make_svc()
    svc.pc.next_command()
    svc.pc_action("shutdown")
    approval = svc.store.pending_approvals()[0]["id"]
    svc.pc.run = lambda action, args: "Shutting down the PC in 30 seconds."
    assert svc.execute_approval(approval).startswith("Done: shut down the PC")
    svc.pc_action("close_app", "Discord")
    second = svc.store.pending_approvals()[0]["id"]
    svc.pc.run = lambda action, args: "The PC isn't connected right now."
    assert "failed" in svc.execute_approval(second)


def test_unknown_actions_are_refused_by_the_server():
    svc = make_svc()
    svc.pc.next_command()
    assert svc.pc_action("run_command", "format c:").startswith("Unknown PC action")
    assert svc.pc.next_command() is None


def test_old_commands_expire_instead_of_running_late():
    clock = Clock()
    pc = PcControl(Store(), clock=clock, sleep=clock.sleep)
    pc.next_command()
    reply = pc.run("open_app", {"target": "Spotify"}, wait=5)
    assert "cancelled" in reply
    clock.now += COMMAND_TTL + 1
    cid = pc.enqueue("open_app", {"target": "Discord"})
    clock.now += COMMAND_TTL + 1
    assert pc.next_command() is None
    assert pc.get(cid)["status"] == "expired"


def test_pc_endpoints_need_the_token_and_work():
    svc = make_svc()
    app = create_app(Settings(token=TOKEN), svc, Brain(svc))
    with TestClient(app) as c:
        assert c.get("/pc/next").status_code == 401
        assert c.get("/pc/next", headers=AUTH).json() == {"command": None}
        assert c.get("/health").json()["pc"]["online"] is True
        cid = svc.pc.enqueue("mute", {"target": "", "value": 0, "destination": ""})
        cmd = c.get("/pc/next", headers=AUTH).json()["command"]
        assert cmd["id"] == cid and cmd["action"] == "mute"
        assert c.post(f"/pc/result/{cid}", headers=AUTH, json={"ok": True, "result": "Muted."}).json()["ok"]
        assert svc.pc.get(cid)["result"] == "Muted."
        assert not c.post(f"/pc/result/{cid}", headers=AUTH, json={"ok": True}).json()["ok"]  # only once


def test_brain_and_connector_have_the_pc_tool():
    svc = make_svc()
    assert "pc" in [t.name for t in Brain(svc).tools]


def test_server_and_pc_agree_on_the_actions():
    assert SAFE_ACTIONS | RISKY_ACTIONS == pc_control.ACTIONS


# ---- PC side (runs on Kyler's Windows PC; Windows calls are swapped out here) ---------

@pytest.fixture
def home(tmp_path):
    h = tmp_path / "kyler"
    for d in ("Desktop", "Documents/Ultron/launcher", "Documents/School", "Downloads", "AppData/Local",
              "OneDrive/Documents"):
        (h / d).mkdir(parents=True)
    (h / "Documents/School/WR 121 Essay Final.docx").write_text("essay")
    (h / "Downloads/wr121-notes.pdf").write_text("notes")
    (h / "Downloads/setup.exe").write_text("x")
    (h / "Documents/Ultron/launcher/ultron_launcher.py").write_text("x")
    return h


class FakePC(PC):
    def __init__(self, home):
        super().__init__(home)
        self.opened, self.launched, self.closed, self.recycled, self.volume, self.muted = [], [], [], [], 0.5, False

    def list_apps(self):
        return [{"Name": "Spotify", "AppID": "Spotify.exe"}, {"Name": "Discord", "AppID": "Discord"},
                {"Name": "Microsoft Word", "AppID": "Word"}, {"Name": "Spotify Uninstall", "AppID": "Uninst"}]

    def launch_app(self, app_id):
        self.launched.append(app_id)

    def windows(self):
        return [{"Name": "Discord", "Id": 11, "MainWindowTitle": "Discord", "Description": "Discord"},
                {"Name": "msedge", "Id": 12, "MainWindowTitle": "Ultron", "Description": "Microsoft Edge"},
                {"Name": "explorer", "Id": 13, "MainWindowTitle": "Downloads", "Description": "Windows Explorer"}]

    def close_window(self, pid):
        self.closed.append(pid)

    def start_file(self, p):
        self.opened.append(p)

    def recycle(self, p):
        self.recycled.append(p)
        p.unlink() if p.is_file() else None

    def get_volume(self):
        return self.volume

    def set_volume(self, v):
        self.volume = v

    def set_mute(self, m):
        self.muted = m

    def get_mute(self):
        return self.muted


def test_best_match_prefers_the_real_app():
    names = ["Spotify Uninstall", "Spotify", "Microsoft Word", "Visual Studio Code"]
    assert best_match("spotify", names) == "Spotify"
    assert best_match("word", names) == "Microsoft Word"
    assert best_match("vs code", names) is None or best_match("vs code", names) == "Visual Studio Code"
    assert best_match("photoshop", names) is None


def test_open_app_and_websites(home, monkeypatch):
    pc = FakePC(home)
    assert pc.run("open_app", {"target": "spotify"}) == "Opened Spotify."
    assert pc.launched == ["Spotify.exe"]
    with pytest.raises(Refused):
        pc.run("open_app", {"target": "photoshop"})
    opened = []
    monkeypatch.setattr(pc_control.webbrowser, "open", opened.append)
    pc.run("open_website", {"target": "canvas.uoregon.edu"})
    pc.run("open_website", {"target": "weather in eugene"})
    assert opened == ["https://canvas.uoregon.edu", "https://www.google.com/search?q=weather+in+eugene"]
    with pytest.raises(Refused):
        pc.run("open_website", {"target": "file:///C:/Windows/system32/cmd.exe"})


def test_volume_and_mute(home):
    pc = FakePC(home)
    assert pc.run("volume", {"value": 30}) == "Volume set to 30%."
    assert pc.run("louder", {}) == "Volume set to 40%."
    assert pc.run("quieter", {"value": 60}) == "Volume set to 0%."
    pc.run("mute", {})
    assert pc.muted
    assert pc.run("volume", {"value": 50}) == "Volume set to 50%. The PC is still muted."
    assert pc.muted  # setting the level never unmutes on its own
    assert pc.run("volume_status", {}) == "Volume is 50%, muted."
    pc.run("unmute", {})
    assert not pc.muted
    assert pc.run("volume_status", {}) == "Volume is 50%, not muted."


def test_find_and_open_files(home):
    pc = FakePC(home)
    found = pc.run("find_files", {"target": "wr 121"})
    assert "WR 121 Essay Final.docx" in found
    found2 = pc.run("find_files", {"target": "wr121"})
    assert "wr121-notes.pdf" in found2
    path = str(home / "Documents/School/WR 121 Essay Final.docx")
    assert pc.run("open_file", {"target": path}) == "Opened WR 121 Essay Final.docx."
    assert "folder" in pc.run("open_file", {"target": "Documents/School"})


def test_never_runs_programs_or_leaves_the_user_folder(home, tmp_path):
    pc = FakePC(home)
    outside = tmp_path / "secret.txt"
    outside.write_text("x")
    for action, args in (
        ("open_file", {"target": str(home / "Downloads/setup.exe")}),
        ("open_file", {"target": str(outside)}),
        ("open_file", {"target": str(home / "Documents/../../secret.txt")}),
        ("open_folder", {"target": str(tmp_path)}),
        ("run_command", {"target": "dir"}),
    ):
        with pytest.raises(Refused):
            pc.run(action, args)
    assert pc.opened == []


def test_delete_and_move_protect_important_folders(home):
    pc = FakePC(home)
    for target in ("Documents", "Desktop", "AppData/Local", "Documents/Ultron/launcher/ultron_launcher.py",
                   "OneDrive/Documents", str(home)):
        with pytest.raises(Refused):
            pc.run("delete_file", {"target": target})
        with pytest.raises(Refused):
            pc.run("move_file", {"target": target, "destination": "Desktop"})
    assert pc.recycled == []
    assert pc.run("delete_file", {"target": "Downloads/wr121-notes.pdf"}).startswith("Moved wr121-notes.pdf to the Recycle Bin")
    assert pc.run("move_file", {"target": "Documents/School/WR 121 Essay Final.docx", "destination": "Desktop"})
    assert (home / "Desktop/WR 121 Essay Final.docx").exists()


def test_close_app_never_closes_ultron_or_windows(home):
    pc = FakePC(home)
    assert "Discord" in pc.run("close_app", {"target": "discord"})
    assert pc.closed == [11]
    for target in ("edge", "ultron", "explorer"):
        with pytest.raises(Refused):
            pc.run("close_app", {"target": target})
    assert pc.closed == [11]


def test_handle_reports_errors_instead_of_crashing(home):
    pc = FakePC(home)
    ok, text = handle(pc, {"action": "open_file", "args": {"target": "nope.txt"}})
    assert not ok and "couldn't find" in text
    ok, text = handle(pc, {"action": "lock", "args": {}})  # no Windows here: fails safely
    assert not ok


def test_launcher_starts_pc_control_and_survives_failures(monkeypatch):
    import ultron_launcher

    started = []
    monkeypatch.setattr(pc_control, "start", lambda url, token: started.append((url, token)))
    cfg = {"server_url": "https://ultron.test", "token": TOKEN}
    assert ultron_launcher.start_pc_control(cfg)
    assert started == [("https://ultron.test", TOKEN)]

    def broken(url, token):
        raise RuntimeError("no network")

    monkeypatch.setattr(pc_control, "start", broken)
    assert ultron_launcher.start_pc_control(cfg) is False


def test_wrong_lessons_can_be_removed():
    svc = make_svc()
    lesson = svc.store.add_lesson("Always check before reporting a status")
    app = create_app(Settings(token=TOKEN), svc, Brain(svc))
    with TestClient(app) as c:
        assert c.post(f"/lessons/{lesson}/forget").status_code == 401
        assert c.post(f"/lessons/{lesson}/forget", headers=AUTH).json() == {"ok": True}
        assert c.post(f"/lessons/{lesson}/forget", headers=AUTH).json() == {"ok": False}
    assert svc.store.lessons() == []


def test_map_files_lists_names_only_two_levels_and_capped(home):
    import json

    (home / "Documents/School/WR 121").mkdir()
    (home / "Documents/School/WR 121/deep.txt").write_text("secret contents")
    (home / "Desktop/.hidden").write_text("x")
    pc = FakePC(home)
    data = json.loads(pc.run("map_files", {}))
    folders = {f["name"]: f["items"] for f in data["folders"]}
    assert set(folders) == {"Desktop", "Documents", "Downloads", "Documents (OneDrive)"}
    school = next(i for i in folders["Documents"] if i["name"] == "School")
    assert {"name": "WR 121", "dir": True} in school["items"]  # second level: names, no deeper
    text = json.dumps(data)
    assert "deep.txt" not in text and "secret contents" not in text and ".hidden" not in text
    assert "AppData" not in text
    capped = json.loads(pc.run("map_files", {"value": 2}))
    assert capped["count"] == 2 and capped["capped"]


def test_map_files_finds_a_desktop_kept_in_onedrive(tmp_path):
    import json

    h = tmp_path / "kyler"
    (h / "OneDrive/Desktop/Homework").mkdir(parents=True)
    (h / "Documents").mkdir()
    data = json.loads(FakePC(h).run("map_files", {}))
    folders = {f["name"]: f["items"] for f in data["folders"]}
    assert folders["Desktop (OneDrive)"] == [{"name": "Homework", "dir": True, "items": []}]
