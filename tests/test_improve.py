import json

from fakes import FakeCalendar, FakeMail
from test_agent import fake_client, msg
from ultron.agent import Brain, make_tools
from ultron.config import Settings
from ultron.improve import parse_feedback, parse_reflection, reflect
from ultron.server import handle_owner_text
from ultron.services import Ultron
from ultron.store import Store


def svc():
    return Ultron(Settings(), Store(), mail=FakeMail(), calendar=FakeCalendar(), weather_fn=lambda: [], news_fn=lambda: [])


def test_parse_feedback():
    assert parse_feedback("bad: you missed my dentist appointment") == ("bad", "you missed my dentist appointment")
    assert parse_feedback("Good") == ("good", "")
    assert parse_feedback("👎") == ("bad", "")
    assert parse_feedback("good morning") is None
    assert parse_feedback("badminton tonight") is None


def test_parse_reflection_caps_and_ignores_junk():
    text = 'Sure: {"lessons": ["a", "b", "", 3, "c", "d", "e", "f"], "improvements": [{"idea": "x", "reason": "y"}, {"nope": 1}]}'
    lessons, ideas = parse_reflection(text)
    assert lessons == ["a", "b", "c", "d", "e"] and ideas == [{"idea": "x", "reason": "y"}]
    assert parse_reflection("not json") == ([], [])


def test_lessons_dedupe_and_reach_the_prompt():
    s = svc()
    s.store.add_lesson("Check both calendars before saying Kyler is free")
    s.store.add_lesson("check both calendars before saying kyler is free")
    assert len(s.store.lessons()) == 1
    assert "Check both calendars" in Brain(s).system_prompt()


def test_sms_bad_feedback_becomes_a_lesson():
    s = svc()
    brain = Brain(s)
    s.store.add_message("sms", "user", "am I free at 9?")
    s.store.add_message("sms", "assistant", "Yes, you're free.")
    reply = handle_owner_text(brain, "bad: I had standup at 9")
    assert "note" in reply.lower()
    [fb] = s.store.feedback_since("")
    assert fb["rating"] == "bad" and fb["context"] == "Yes, you're free."
    assert "standup at 9" in s.store.lessons_text()


def test_tool_errors_are_logged():
    s = svc()
    tools = {t.name: t for t in make_tools(s)}
    try:
        tools["read_email"].call({"uid": "999"})
    except Exception:
        pass
    assert any(a["action"] == "tool_error" for a in s.store.recent_audit())


def test_reflect_saves_lessons_and_ideas_but_changes_no_code():
    s = svc()
    s.store.audit("ultron", "tool_error", "list_events: timeout")
    s.store.add_feedback("bad", "too long", "a very long reply")
    reply = {"lessons": ["Keep SMS replies under 3 sentences"],
             "improvements": [{"idea": "Cache calendar lookups for 5 minutes", "reason": "timeouts"}]}
    client, sent = fake_client([msg([{"type": "text", "text": json.dumps(reply)}])])
    out = reflect(Brain(s, client=client))
    assert out["lessons"] == ["Keep SMS replies under 3 sentences"]
    assert s.store.improvements()[0]["idea"] == "Cache calendar lookups for 5 minutes"
    assert "too long" in sent[0]["messages"][0]["content"]
    # nothing new since: no second model call
    assert reflect(Brain(s, client=client)) == {"lessons": [], "improvements": []}


def test_message_my_phone_sends_to_linked_telegram(monkeypatch):
    import ultron.telegram as tg

    sent = []
    monkeypatch.setattr(tg, "call", lambda settings, method, **p: sent.append(p) or {})
    svc = Ultron(Settings(telegram_bot_token="x"), Store(), mail=FakeMail(), calendar=FakeCalendar(),
                 weather_fn=lambda: [], news_fn=lambda: [])
    tool = {t.name: t for t in make_tools(svc)}["message_my_phone"]
    assert tool.call({"text": "hi"}).startswith("Not sent")
    svc.store.set(tg.OWNER_KEY, "42")
    assert tool.call({"text": "Milk, eggs"}) == "Sent to Kyler's phone."
    assert sent == [{"chat_id": "42", "text": "Milk, eggs"}]
