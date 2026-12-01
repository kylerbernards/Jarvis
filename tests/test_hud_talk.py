"""The interface's talking rules (Kyler 2026-12-01). Plain checks on the page source; the full flow was run in a
real browser (panels stay up, close by voice, move, echo ignored)."""

from pathlib import Path

APP = (Path(__file__).resolve().parents[1] / "ultron" / "hud" / "app.html").read_text()


def test_ultron_ignores_its_own_voice():
    # it looped reading "today" and "tomorrow" from the calendar because the mic heard it
    assert "if (isEcho(t))" in APP and "noteSaid(text);" in APP
    assert APP.count("noteSaid(text);") == 2  # both Ultron's own voice and the built-in fallback voice


def test_new_talking_is_tried_on_the_test_copy_first():
    assert 'const TALK2 = new URLSearchParams(location.search).has("talk2") ||' in APP
    assert "return TALK2 ? answerNew(question) : answerClassic(question);" in APP
    assert 'localStorage.getItem(TALK2_KEY) === "1"' in APP  # or by voice: "try the new conversation mode"
    assert 'fetch("/chat/stream"' in APP


def test_panels_stay_up_and_can_be_moved():
    new = APP[APP.index("async function answerNew"):]
    new = new[:new.index("\n}\n")]
    assert "clearPanels(); await wait" not in new  # asking something new doesn't wipe the screen
    assert "function closePanel(key)" in APP and "moveByVoice(question.trim())" in new
    assert 'const MOVES_KEY = "ultron.panelMoves.v1";' in APP
    assert "translate .55s cubic-bezier(.2,.8,.2,1)" in APP  # glides, no jumps


def test_big_view_can_be_dragged_too():
    # Kyler 2026-12-01: "if something is in the big view it cant be dragged"
    assert 'window.__panelMoves.attach(w, ".ph");' in APP and ".talk2 #big > .pw { translate:" in APP


def test_weekly_schedule_is_the_week_view_not_the_two_day_panel():
    # Kyler 2026-12-01: asking for the weekly schedule kept popping up "a little two day thing"
    assert r"\bweekly\b" in APP and "week('?s)?" in APP
    assert 'if (a.panel === "calendar" && BIG.week.test.test(question)) return;' in APP


def test_the_ai_only_opens_what_kyler_asked_for():
    assert "if (!asked) return;" in APP
    from ultron.agent import SCREEN_STYLE
    assert "never add extra panels" in SCREEN_STYLE


def test_echo_tail_and_record_line_never_spoken():
    assert "performance.now() - lastSpeaking < 1500" in APP  # ignore the mic briefly after Ultron stops talking
    assert "record of tools actually run" in APP[APP.index("function speakPiece"):][:300]  # stripped before speech


def test_strip_record():
    from ultron.agent import strip_record
    assert strip_record("Hi there.\n\n[Ultron's record of tools actually run for this reply: none]") == "Hi there."
    assert strip_record("Hi. [Ultron's record of tools actually run for this reply: a {\"b\": 1") == "Hi."


def test_kyler_can_interrupt_ultron_without_ultron_interrupting_itself():
    # Kyler 2026-12-01: "if i start speaking ultron stops, like i can interrupt him"
    assert "function stopTalking()" in APP and 'barge("louder voice")' in APP and 'barge("heard words")' in APP
    # Ultron's own voice must not trigger it: learn the echo level first, need much louder + sustained + Kyler's voiceprint
    assert "const learning = now - spokeSince < 400;" in APP and "e > echoLvl * (vp && an ? 8 : 12)" in APP
    assert "if (loudAt.length < 28) return;" in APP and "vdist(pr, vp, vp.scale) > vp.thr * 1.3" in APP
    # the echo fix is still there and Kyler's words right after an interruption aren't dropped as a tail
    assert "function isEcho(t)" in APP and "performance.now() - bargedAt > 15000 && performance.now() - lastSpeaking < 1500" in APP
    assert "if (!TALK2 || !speaking || muted || enrolling)" in APP  # only in the new mode, never while muted or learning his voice
