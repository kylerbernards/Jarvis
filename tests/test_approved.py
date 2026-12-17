"""Things Kyler has approved. These tests fail if a later change undoes one of them by accident.

If Kyler asks for one of these to change, update the value AND this test in the same change,
and say so in the pull request. Never edit this file just to make a failing check pass.
"""

import configparser
import json
import re
from pathlib import Path

from clap import APPROVED_MIN_LEVEL, APPROVED_SENSITIVITY, ClapDetector

ROOT = Path(__file__).resolve().parents[1]
HUD = ROOT / "ultron" / "hud"
BLOCK = 0.02


def run(levels, d=None):
    d = d or ClapDetector()
    return [i for i, lvl in enumerate(levels) if d.feed(lvl, i * BLOCK)]


# ---- clap sensitivity (tuned with Kyler 2026-11-30: only a real double clap starts Ultron) ----

def test_clap_settings_are_the_approved_ones():
    assert APPROVED_SENSITIVITY == 12.0 and APPROVED_MIN_LEVEL == 0.06
    d = ClapDetector()
    assert d.sensitivity == 12.0 and d.min_level == 0.06


def test_example_config_matches_and_launcher_falls_back_to_approved():
    cfg = configparser.ConfigParser()
    cfg.read(ROOT / "launcher" / "launcher_config.example.ini")
    assert cfg.getfloat("ultron", "sensitivity") == 12.0
    assert cfg.getfloat("ultron", "min_level") == 0.06
    src = (ROOT / "launcher" / "ultron_launcher.py").read_text()
    assert 'fallback=APPROVED_SENSITIVITY' in src and 'fallback=APPROVED_MIN_LEVEL' in src


def test_talking_in_a_normal_room_does_not_start_ultron():
    # from Kyler's launcher log: background ~0.009, speech/typing bumps 0.05-0.25 that once fired it
    bg = [0.009] * 60
    bump = [0.1, 0.05]
    assert run(bg + bump + [0.009] * 20 + bump + bg) == []


def test_a_real_double_clap_still_starts_ultron():
    bg = [0.009] * 60
    clap = [0.72, 0.2]
    assert len(run(bg + clap + [0.009] * 15 + clap + bg)) == 1


# ---- start-up and interface look ----

def test_start_up_dial_stays_small():
    assert re.search(r"BOOT_SHRINK = 4\b", (HUD / "boot.html").read_text())


def test_real_interface_never_shows_a_white_pretend_desktop():
    app = (HUD / "app.html").read_text()
    assert ".desk { display: none !important; }" in app
    assert "html:not(.boot-live) body:not(.overlay) { background: #030305; }" in app


def test_smooth_hand_over_from_start_up_to_interface():
    # Kyler 2026-11-30: "once the loading zooms in there is just a white screen for like 4 seconds and it does a
    # whole shift to full screen". Fixed 2026-12-01 and checked with screen recordings: Edge opens hidden while
    # the dial plays and is shown at the white (~0.6 s of white, then a 1 s fade, no full-screen slide).
    boot = (HUD / "boot.html").read_text()
    assert "LIVE_HOLD = performance.now() / 1000 + 1.6" in boot  # plain ?live (fallback) is unchanged
    assert "fade = SKIP_BOOT ? 1.4 : 0.9" in boot
    assert 'const LIVE_WAIT = BOOT_QS.has("wait");' in boot and "document.hasFocus()" in boot
    assert "if (!revealed && !SKIP_BOOT) $(\"whiteout\")" in boot  # no dial flashing on the white
    assert "if (p >= 1 && onlineAt === null && !SKIP_BOOT) {" in boot  # the hidden page never starts on its own
    src = (ROOT / "launcher" / "ultron_launcher.py").read_text()
    assert 'f"?live&wait&fade=1.0&at={at}"' in src  # fades in when the dial reaches white, focus or not
    assert "si.wShowWindow = 0  # SW_HIDE" in src
    assert "time.sleep(0.3)  # the interface is white too, so swap while both are white" in src
    assert "\nSMOOTH_START_UP = True" in src  # Kyler's own start-up uses the smooth flow
    # no white blink as the dial appears: the dial shows once drawn, then Edge opens, see-through until shown
    assert 'extra=("--fade-in",), on_drawn=drawn)' in src and "drawn.wait(4)" in src
    assert "user32.SetLayeredWindowAttributes(hwnd, 0, 0, 2)" in src
    assert "at = int((ready_at + DIAL_SECONDS) * 1000)" in src
    overlay = (ROOT / "launcher" / "boot_overlay.py").read_text()
    assert "form.Location = Point(-32000, -32000)" in overlay and "form.Location = Point(0, 0)" in overlay


def test_start_up_dial_is_really_see_through():
    # pywebview's transparent window showed grey behind the dial on Windows; black is its see-through colour now
    overlay = (ROOT / "launcher" / "boot_overlay.py").read_text()
    assert "form.TransparencyKey = Color.Black" in overlay
    boot = (HUD / "boot.html").read_text()
    assert "html.see-through, html.see-through body { background: transparent !important; }" in boot
    assert "if (SEE_THROUGH_WINDOW) bloom.strength = 0;" in boot  # sharp, no red haze


def test_voice_only_no_typing_box():
    app = (HUD / "app.html").read_text()
    assert "always listening (no typing)" in app


# ---- microphone permission is remembered ----

def test_launcher_saves_mic_permission_for_ultron_only(tmp_path):
    import ultron_launcher as ul

    assert ul.remember_mic(str(tmp_path), "https://jarvis.example.app") is True
    prefs = json.loads((tmp_path / "Default" / "Preferences").read_text())
    mic = prefs["profile"]["content_settings"]["exceptions"]["media_stream_mic"]
    assert mic == {"https://jarvis.example.app:443,*": mic["https://jarvis.example.app:443,*"]}
    assert mic["https://jarvis.example.app:443,*"]["setting"] == 1
    assert ul.remember_mic(str(tmp_path), "https://jarvis.example.app") is False  # already saved


def test_launcher_keeps_other_edge_settings(tmp_path):
    import ultron_launcher as ul

    p = tmp_path / "Default" / "Preferences"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"browser": {"x": 1}, "profile": {"name": "Ultron"}}))
    ul.remember_mic(str(tmp_path), "https://jarvis.example.app")
    prefs = json.loads(p.read_text())
    assert prefs["browser"] == {"x": 1} and prefs["profile"]["name"] == "Ultron"


# ---- Ultron's voice ----

def test_voice_is_ultron_british_by_default():
    from ultron.config import Settings, load_settings
    assert Settings().elevenlabs_voice == "Ultron British"
    assert "Ultron British" in (ROOT / "ultron" / "config.py").read_text()
    assert callable(load_settings)


def test_interface_uses_ultrons_voice_first():
    app = (HUD / "app.html").read_text()
    assert 'fetch("/hud/api/speak"' in app


def test_old_too_sensitive_config_is_upgraded(tmp_path):
    import ultron_launcher as ul

    ini = tmp_path / "launcher_config.ini"
    ini.write_text("[ultron]\ntoken = secret\nsensitivity = 6.0\nwake_phrase = Ultron power on\n")
    assert ul.upgrade_config(ini) is True
    cfg = configparser.ConfigParser()
    cfg.read(ini)
    assert cfg.getfloat("ultron", "sensitivity") == 12.0 and cfg.getfloat("ultron", "min_level") == 0.06
    assert cfg.get("ultron", "token") == "secret" and cfg.get("ultron", "wake_phrase") == "Ultron power on"
    assert ul.upgrade_config(ini) is False  # only once


def test_a_deliberately_tuned_config_is_left_alone(tmp_path):
    import ultron_launcher as ul

    ini = tmp_path / "launcher_config.ini"
    ini.write_text("[ultron]\nsensitivity = 9\nmin_level = 0.03\n")
    assert ul.upgrade_config(ini) is False


def test_solid_start_up_dial():
    # Kyler 2026-12-01: the dial was too see-through; approved the solid dial (dark face) after 3 clean PC recordings
    launcher = (ROOT / "launcher" / "ultron_launcher.py").read_text()
    assert 'SOLID_DIAL = "?overlay&bootonly&solid&center"' in launcher
    assert "open_interface_smooth(cfg, edge, SOLID_DIAL)" in launcher
    for page in ("boot.html", "app.html"):
        html = (HUD / page).read_text()
        assert "if (SOLID_FACE) { face = new THREE.Mesh(new THREE.CircleGeometry(9.7, 120)" in html
        assert "step(.035, m), inFace)" in html  # solid only inside the face: no dark blob in the fly-in
        assert "camera.setViewOffset(innerWidth, innerHeight, -dx, -dy" in html  # dial exactly mid-screen (Kyler 2026-12-01: it sat high and left)


def test_start_up_waits_for_the_server_instead_of_playing_into_a_dead_page(monkeypatch):
    import sys
    sys.path.insert(0, "launcher")
    import ultron_launcher as ul
    calls = []

    class R:
        def __init__(self, code):
            self.status_code = code

    codes = iter([502, 502, 200])

    def fake_get(url, timeout):
        calls.append(url)
        code = next(codes)
        return R(code)

    monkeypatch.setattr(ul.httpx, "get", fake_get)
    cfg = {"server_url": "https://x.example/"}
    assert ul.wait_for_server(cfg, wait=5, pause=0) is True
    assert len(calls) == 3 and calls[0] == "https://x.example/health"
    monkeypatch.setattr(ul.httpx, "get", lambda url, timeout: R(502))
    assert ul.wait_for_server(cfg, wait=0, pause=0) is False


def test_a_muted_mic_is_noticed_once_and_again_after_it_comes_back():
    import sys
    sys.path.insert(0, "launcher")
    import ultron_launcher as ul
    w = ul.MicWatch()
    assert [w.update(0.00001) for _ in range(4)] == [False, True, False, False]  # warned once
    assert w.update(0.05) is False  # mic is back
    assert [w.update(0.00002) for _ in range(2)] == [False, True]  # muted again: warns again
    assert ul.MicWatch().update(0.0206) is False  # normal background never warns


def test_a_failed_start_up_never_leaves_ultron_running_invisibly():
    """2026-12-01: when the start-up gave up, its hidden Edge page kept listening and talking with no window."""
    src = open("launcher/ultron_launcher.py", encoding="utf-8").read()
    smooth = src.split("def open_interface_smooth")[1].split("SERVER_WAIT")[0]
    gone = smooth.split("if not hwnd:")[1].split("user32.keybd_event")[0]
    assert "kill_ultron_page()" in gone and "return False" in gone and "return True" not in gone
    helper = src.split("def kill_ultron_page")[1].split("_EDGE_PIDS")[0]
    assert "*UltronHUD*" in helper  # only Ultron's own Edge profile, never Kyler's normal browser
    assert "kill_ultron_page()" in src.split("def main")[1]  # and a leftover is cleaned up when the launcher starts


def test_start_up_loading_sound():
    # Kyler 2026-12-02 designed a short sound that plays while the start-up dial loads, with a tiny chime at 100.
    # It must stay quiet, never clip, start with the dial, stop when the dial hands over, and not touch the dial.
    import wave

    import numpy as np

    wav = ROOT / "launcher" / "startup_sound.wav"
    with wave.open(str(wav)) as w:
        assert w.getnchannels() == 1 and w.getsampwidth() == 2
        seconds = w.getnframes() / w.getframerate()
        data = np.frombuffer(w.readframes(w.getnframes()), np.int16) / 32768.0
    assert 7.0 <= seconds <= 8.0  # about 6.5 s of loading sound, then the chime
    assert np.max(np.abs(data)) <= 0.6  # quiet: peak at least 4 dB under full scale, so it can't clip
    assert np.max(np.abs(data[-int(0.05 * 22050):])) < 0.1  # ends quietly, no click
    launcher = (ROOT / "launcher" / "ultron_launcher.py").read_text()
    assert "START_UP_SOUND = True" in launcher  # on for real start-ups (3 clean recorded PC runs, 2026-12-01)
    assert "winsound.SND_PURGE" in launcher and "stop_start_up_sound()  # the sound ends with the dial's loading" in launcher
    launch = launcher.split("def launch()")[1].split("try:")[0]
    assert "drawn.wait(4)" in launch and "play_start_up_sound()" in launch  # starts only once the dial is on screen
    assert 'SOLID_DIAL = "?overlay&bootonly&solid&center"' in launcher  # the dial itself is unchanged


def test_launcher_never_speaks_on_its_own():
    """Kyler 2026-12-02: Ultron talked with no tab open. Only a clap or wake phrase the user made may be answered aloud."""
    src = open("launcher/ultron_launcher.py", encoding="utf-8").read()
    listen_part = src.split("def listen(")[1].split("def calibrate")[0]
    assert "speak(" not in listen_part and "speak," not in listen_part


def test_ctrl_space_space_starts_ultron():
    """Kyler 2026-12-10: Ctrl held + Space tapped twice starts Ultron like a double clap."""
    src = (ROOT / "launcher" / "ultron_launcher.py").read_text()
    assert "def hotkey_loop" in src and "0x20" in src and "0x11" in src and 'trigger("Ctrl+Space twice")' in src
    assert "threading.Thread(target=hotkey_loop" in src


def test_ctrl_shift_t_opens_the_fusion_ring():
    """Kyler 2026-12-16: Ctrl+Shift+T opens the Atlas fusion ring in Obsidian from anywhere, and gives up its old
    meaning (reopen a closed browser tab). It runs beside the clap launcher, never inside it."""
    src = (ROOT / "launcher" / "ring_hotkey.py").read_text()
    assert 'RING_URL = "obsidian://open?vault=Ultron&file=Atlas%20Trading%2FFusion%20Ring"' in src
    assert "RegisterHotKey(None, HOTKEY_ID, MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, VK_T)" in src and "VK_T = 0x54" in src
    assert "ring_hotkey" not in (ROOT / "launcher" / "ultron_launcher.py").read_text()
    assert "Ultron Ring Hotkey.lnk" in (ROOT / "launcher" / "install_windows.ps1").read_text()
