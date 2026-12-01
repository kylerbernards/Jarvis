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
    boot = (HUD / "boot.html").read_text()
    # 2026-12-01 fix for "white background, not smooth": the start-up window stays on top until the
    # interface has really drawn (title turns "Ultron"), then a short white hold and a 1 s fade.
    assert 'document.title = "Loading Ultron"' in boot and 'document.title = "Ultron"' in boot
    assert "LIVE_HOLD = now + 0.7" in boot
    assert "fade = SKIP_BOOT ? 1.0 : 0.9" in boot
    src = (ROOT / "launcher" / "ultron_launcher.py").read_text()
    assert "bring_to_front(wait=25)" in src and "time.sleep(0.3)" in src
    assert '"--force-dark-mode"' in src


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
