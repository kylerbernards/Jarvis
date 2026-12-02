"""Kyler 2026-12-01: Ultron must understand close variations, not exact words. The real AI picks the action from
meaning; these phrase checks are only the fast backup. Run the page's real patterns in node with many wordings."""
import json, re, shutil, subprocess
from pathlib import Path
import pytest

HUD = Path(__file__).resolve().parents[1] / "ultron" / "hud"
APP, BRAIN = (HUD / "app.html").read_text(), (HUD / "brain.js").read_text()


def grab(src: str, name: str) -> str:
    m = re.search(rf"^\s*const {name} = .*?;(?=\s*(//.*)?$)", src, re.M)
    assert m, name
    return m.group(0)


def run(src: str, names: list[str], checks: dict[str, list[str]]) -> dict:
    code = "\n".join(grab(src, n) for n in names) + f"\nconst checks={json.dumps(checks)};const out={{}};" \
        "for(const [k,v] of Object.entries(checks)) out[k]=v.map(q=>[q,!!eval(k.split('/')[0]).test(q)]);console.log(JSON.stringify(out));"
    return json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)


node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")

GALAXY = ["pull up my galaxy", "open up my galaxy", "show me the galaxy", "bring up my brain", "let me see my notes graph",
          "take me to the galaxy", "fire up the galaxy", "galaxy", "show my stars", "open the constellations", "go to my brain view",
          "put up my black hole", "could you please show me my galaxy"]
NOT_GALAXY = ["what's the weather", "play some music", "close it"]
MUTE_YES = ["mute", "mute yourself", "be quiet", "go quiet", "shh", "hush", "pipe down", "stop listening", "go silent", "I need some quiet",
            "take a break", "ignore me for now", "shut up", "go to sleep"]
MUTE_NO = ["mute the volume", "mute my computer", "put the computer to sleep", "what's the weather", "mute spotify"]
NEW_YES = ["try the new conversation mode", "switch to the new conversation mode", "let's try the new talking mode",
           "turn on the new chat version", "use the newer conversation mode", "change to the new mode", "go to the new way of talking"]
OLD_YES = ["go back to the old mode", "switch back to the old conversation mode", "use the old mode", "take me back to the old version",
           "revert to the original mode", "switch to the classic mode"]


@node
def test_galaxy_opens_with_any_wording():
    r = run(BRAIN, ["OPEN"], {"OPEN": GALAXY + NOT_GALAXY})
    assert [q for q, ok in r["OPEN"] if not ok and q in GALAXY] == []
    assert [q for q, ok in r["OPEN"] if ok and q in NOT_GALAXY] == []


@node
def test_mute_and_unmute_loosely_but_never_hijack_the_pc_volume():
    r = run(APP, ["MUTE_PC", "MUTE_RE", "MUTE", "UNMUTE"], {"MUTE": MUTE_YES + MUTE_NO,
            "UNMUTE": ["unmute", "unmute yourself", "start listening", "you can listen now", "listen to me", "I'm back"]})
    assert [q for q, ok in r["MUTE"] if not ok and q in MUTE_YES] == []
    assert [q for q, ok in r["MUTE"] if ok and q in MUTE_NO] == []
    assert all(ok for _, ok in r["UNMUTE"])


@node
def test_mode_switch_with_any_wording():
    r = run(APP, ["TRY_NEW", "GO_OLD"], {"TRY_NEW": NEW_YES + OLD_YES, "GO_OLD": OLD_YES + NEW_YES})
    assert [q for q, ok in r["TRY_NEW"] if not ok and q in NEW_YES] == []
    assert [q for q, ok in r["GO_OLD"] if not ok and q in OLD_YES] == []


@node
def test_ai_chosen_panel_is_shown_for_natural_requests():
    qs = ["let me see my day", "what's on tomorrow", "can I see the forecast", "how's it looking outside", "pull the mail up",
          "am I free friday", "bring that up"]
    r = run(APP, ["SHOW_INTENT"], {"SHOW_INTENT": qs})
    assert all(ok for _, ok in r["SHOW_INTENT"])


def test_the_ai_is_told_to_understand_meaning_not_phrases():
    from ultron.agent import SCREEN_STYLE
    assert "never in fixed phrases" in SCREEN_STYLE and "Never ask them to rephrase" in SCREEN_STYLE
    assert "SHOW_INTENT.test(question) ||" in APP  # the phrase list is a backup; the AI's choice decides
