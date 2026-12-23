"""The Atlas widget watchdog: new FACT numbers start one widget update, nothing else does."""

import httpx
import pytest

from ultron import widget_watch
from ultron.atlas import DASH_NOTE
from ultron.config import Settings
from ultron.notes import Notes
from ultron.store import Store

URL = "https://api.anthropic.com/v1/claude_code/routines/trig_test/fire"
HEAD = "# Dashboard\n\n| Day | P&L FACT | Replay EST | Live \u2212 replay | Wins |\n|---|---|---|---|---|\n"
DAY1 = "| [[2027-01-05]] | +$10.00 | +$12.00 | \u2212$2.00 | 1 |\n"
DAY2 = "| [[2027-01-06]] | \u2212$5.00 | +$1.00 | \u2212$6.00 | 0 |\n"


@pytest.fixture
def world(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path, widget_fire_url=URL, widget_fire_token="secret-token")
    store, notes, calls = Store(settings.db_path), Notes(settings), []
    status = {"code": 200}

    def post(url, **kw):
        calls.append((url, kw["headers"]))
        return httpx.Response(status["code"], request=httpx.Request("POST", url))

    monkeypatch.setattr(widget_watch.httpx, "post", post)

    def write(text):
        path = notes.root / DASH_NOTE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    return settings, store, notes, calls, status, write


def test_new_numbers_start_one_update(world):
    settings, store, notes, calls, _, write = world
    look = lambda: widget_watch.check(settings, store, notes)
    assert look() is False  # no note yet
    write(HEAD + DAY1)
    assert [look(), look(), look()] == [False, True, False]
    assert calls[0][0] == URL and calls[0][1]["Authorization"] == "Bearer secret-token"
    write(HEAD + DAY1 + "\nNew paragraph.\n")
    write((HEAD + DAY1).replace("+$12.00", "+$99.00").replace("\u2212$2.00", "\u2212$89.00"))  # only estimates changed
    assert [look(), look()] == [False, False]
    write(HEAD + DAY1 + DAY2)
    assert [look(), look(), look()] == [False, True, False]
    assert len(calls) == 2


def test_half_synced_note_does_not_count(world):
    settings, store, notes, calls, _, write = world
    write(HEAD + DAY1)
    widget_watch.check(settings, store, notes)
    write(HEAD + DAY1 + DAY2)
    assert widget_watch.check(settings, store, notes) is False
    write("# Dashboard\n")
    assert widget_watch.check(settings, store, notes) is False
    assert calls == []


def test_failures_stop_after_a_few_tries_and_new_numbers_try_again(world):
    settings, store, notes, calls, status, write = world
    status["code"] = 401
    write(HEAD + DAY1)
    widget_watch.check(settings, store, notes)
    for _ in range(widget_watch.MAX_TRIES):
        with pytest.raises(httpx.HTTPStatusError) as err:
            widget_watch.check(settings, store, notes)
        assert "secret-token" not in str(err.value)
    assert widget_watch.check(settings, store, notes) is False
    status["code"] = 200
    write(HEAD + DAY1 + DAY2)
    widget_watch.check(settings, store, notes)
    assert widget_watch.check(settings, store, notes) is True


def test_off_without_settings_and_token_only_goes_to_claude(world):
    settings, store, notes, calls, _, write = world
    write(HEAD + DAY1)
    assert widget_watch.check(Settings(data_dir=settings.data_dir), store, notes) is False
    settings.widget_fire_url = "https://example.com/fire"
    widget_watch.check(settings, store, notes)
    with pytest.raises(ValueError):
        widget_watch.check(settings, store, notes)
    assert calls == []
