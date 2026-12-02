import json

import anthropic
import httpx2 as httpx

from fakes import FakeCalendar, FakeMail
from ultron.agent import Brain
from ultron.config import Settings
from ultron.services import Ultron
from ultron.store import Store


def fake_client(replies):
    """An Anthropic client whose HTTP layer replays canned responses."""
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json=replies.pop(0))

    client = anthropic.Anthropic(
        api_key="test", http_client=anthropic.DefaultHttpxClient(transport=httpx.MockTransport(handler)), max_retries=0
    )
    return client, sent


def msg(content, stop="end_turn"):
    return {"id": "m", "type": "message", "role": "assistant", "model": "claude-opus-5-5", "content": content,
            "stop_reason": stop, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}


def test_chat_runs_tools_and_remembers_history():
    client, sent = fake_client([
        msg([{"type": "tool_use", "id": "tu1", "name": "request_send_email",
              "input": {"to": "sam@example.com", "subject": "Re: Dinner", "body": "Yes"}}], stop="tool_use"),
        msg([{"type": "text", "text": "Queued. Reply yes to send."}]),
    ])
    mail = FakeMail()
    svc = Ultron(Settings(), Store(), mail=mail, calendar=FakeCalendar(), weather_fn=lambda: [], news_fn=lambda: [])
    brain = Brain(svc, client=client)
    assert brain.chat("Tell Sam yes", channel="sms") == "Queued. Reply yes to send."
    assert mail.sent == [] and len(svc.store.pending_approvals()) == 1  # model can only queue
    first = sent[0]
    assert first["model"] == "claude-opus-5-5" and first["fallbacks"] == "default"
    system = "".join(b["text"] for b in first["system"])
    assert first["system"][0]["cache_control"] == {"type": "ephemeral"}  # fixed rules cached: faster, cheaper
    assert "Ultron" in system and "speaking out loud" not in system and any(t["name"] == "web_search" for t in first["tools"])
    tool_result = sent[1]["messages"][-1]["content"][0]
    assert tool_result["type"] == "tool_result" and "approval" in json.dumps(tool_result).lower()
    history = svc.store.history("sms")
    assert [h["role"] for h in history] == ["user", "assistant"]
    # the stored reply records which tools really ran, so Ultron never later denies doing them
    assert history[1]["content"].startswith("Queued. Reply yes to send.")
    assert "tools actually run for this reply: request_send_email" in history[1]["content"]
    assert "sam@example.com" in history[1]["content"]


def test_brief_uses_model_and_falls_back():
    client, _ = fake_client([msg([{"type": "text", "text": "Morning. Rain in Eugene."}])])
    svc = Ultron(Settings(), Store(), mail=FakeMail(), calendar=FakeCalendar(), weather_fn=lambda: [], news_fn=lambda: [])
    assert Brain(svc, client=client).brief() == "Morning. Rain in Eugene."
    client2, _ = fake_client([msg([], stop="refusal")])
    assert Brain(svc, client=client2).brief().startswith("Good ")


def sse(content, stop="end_turn"):
    """A streamed reply, the way the API sends it (server-sent events)."""
    ev = [("message_start", {"type": "message_start", "message": {**msg([], None), "stop_reason": None}})]
    for i, block in enumerate(content):
        if block["type"] == "text":
            ev.append(("content_block_start", {"type": "content_block_start", "index": i,
                                               "content_block": {"type": "text", "text": ""}}))
            for word in block["text"].split(" "):
                piece = word if word == block["text"].split(" ")[0] else " " + word
                ev.append(("content_block_delta", {"type": "content_block_delta", "index": i,
                                                   "delta": {"type": "text_delta", "text": piece}}))
        else:
            ev.append(("content_block_start", {"type": "content_block_start", "index": i,
                                               "content_block": {**block, "input": {}}}))
            ev.append(("content_block_delta", {"type": "content_block_delta", "index": i,
                                               "delta": {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}}))
        ev.append(("content_block_stop", {"type": "content_block_stop", "index": i}))
    ev.append(("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None},
                                 "usage": {"output_tokens": 1}}))
    ev.append(("message_stop", {"type": "message_stop"}))
    return "".join(f"event: {n}\ndata: {json.dumps(d)}\n\n" for n, d in ev)


def stream_client(replies):
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, content=replies.pop(0).encode(), headers={"content-type": "text/event-stream"})

    client = anthropic.Anthropic(
        api_key="test", http_client=anthropic.DefaultHttpxClient(transport=httpx.MockTransport(handler)), max_retries=0
    )
    return client, sent


def test_voice_reply_streams_and_can_put_panels_up():
    client, sent = stream_client([
        sse([{"type": "tool_use", "id": "tu1", "name": "screen", "input": {"action": "show", "panel": "calendar"}}],
            stop="tool_use"),
        sse([{"type": "text", "text": "You're free after three. Want me to block it off?"}]),
    ])
    svc = Ultron(Settings(), Store(), mail=FakeMail(), calendar=FakeCalendar(), weather_fn=lambda: [], news_fn=lambda: [])
    out = list(Brain(svc, client=client).chat_stream("am I free this afternoon", screen=["weather"]))
    texts = [o["text"] for o in out if "text" in o]
    assert len(texts) > 3  # arrives a few words at a time, not all at once
    assert "".join(texts) == "You're free after three. Want me to block it off?"
    assert {"screen": {"action": "show", "panel": "calendar"}} in out
    first = sent[0]
    system = "".join(b["text"] for b in first["system"])
    assert "speaking out loud" in system and "Your screen" in system and first["output_config"] == {"effort": "low"}
    assert "On your screen right now: weather" in json.dumps(first["messages"])
    assert any(t["name"] == "screen" for t in first["tools"])
    history = svc.store.history("hud")
    assert history[0]["content"] == "am I free this afternoon"
    assert history[1]["content"].startswith("You're free after three.") and "screen" in history[1]["content"]


def test_screen_tool_never_repeats_itself():
    from ultron.agent import screen_tool
    actions = []
    tool = screen_tool(actions)
    assert "stays up" in tool.call({"action": "show", "panel": "weather"})
    assert tool.call({"action": "show", "panel": "weather"}) == "Already done."  # no loop of re-showing
    assert "Unknown panel" in tool.call({"action": "show", "panel": "toaster"})
    assert actions == [{"action": "show", "panel": "weather"}]


def test_ultron_says_naturally_when_it_cant_do_something_yet():
    svc = Ultron(Settings(), Store(), mail=FakeMail(), calendar=FakeCalendar(), weather_fn=lambda: [], news_fn=lambda: [])
    prompt = Brain(svc).system_prompt()
    assert "I'll work on getting it added" in prompt and "propose_improvement" in prompt
    assert "You can talk about anything" in prompt


def test_typed_and_old_voice_replies_keep_their_style_until_kyler_switches():
    svc = Ultron(Settings(), Store(), mail=FakeMail(), calendar=FakeCalendar(), weather_fn=lambda: [], news_fn=lambda: [])
    assert "speaking out loud" not in Brain(svc).system_prompt()
    assert "Your screen" in Brain(svc).system_prompt(voice=True)


def test_voice_chat_self_test_checks_the_real_path():
    from ultron.agent import voice_chat_self_test
    client, _ = stream_client([
        sse([{"type": "tool_use", "id": "tu1", "name": "screen", "input": {"action": "show", "panel": "weather"}}],
            stop="tool_use"),
        sse([{"type": "text", "text": "Four. The weather's up for you."}]),
    ])
    svc = Ultron(Settings(), Store(), mail=FakeMail(), calendar=FakeCalendar(), weather_fn=lambda: [], news_fn=lambda: [])
    out = voice_chat_self_test(Brain(svc, client=client))
    assert out["result"] == "ok" and out["first_words_seconds"] is not None

    client, _ = stream_client([sse([{"type": "text", "text": "**Four**"}])])
    out = voice_chat_self_test(Brain(svc, client=client))
    assert out["result"].startswith("failed") and "weather" in out["result"] and "markdown" in out["result"]


def test_bot_reports_only_returns_grok_report_mail_newest_first():
    from tests.fakes import FakeMail
    from ultron.services import Ultron
    row = {"from": "bot", "to": "k", "unread": True, "snippet": "", "body": ""}
    from ultron.store import Store
    svc = Ultron.__new__(Ultron)
    svc.store = Store()
    svc._mail = FakeMail([
        {**row, "uid": "1", "subject": "Grok bot report", "date": "2026-11-30T08:00:00", "body": "old"},
        {**row, "uid": "2", "subject": "Grok bot report", "date": "2026-12-01T08:00:00", "body": "new"},
        {**row, "uid": "3", "subject": "Dinner", "date": "2026-12-02T08:00:00", "body": "x"}])
    out = svc.bot_reports(1)
    assert len(out) == 1 and out[0]["text"] == "new"


def test_trades_are_remembered_once_and_raw_report_kept():
    from tests.fakes import FakeMail
    from ultron.services import Ultron
    from ultron.store import Store
    svc = Ultron.__new__(Ultron)
    svc.store = Store()
    t = {"ts": "2026-12-01T09:00", "bot": "Alpha", "asset": "BTC", "side": "buy", "size": "0.1", "price": "90000"}
    assert svc.log_trades([t, dict(t), {"bot": "x"}]).startswith("Saved 1 new")
    assert svc.log_trades([t]).startswith("Saved 0 new")
    assert [r["asset"] for r in svc.trade_history("alp")] == ["BTC"]
    svc.store.log_report("Junk/1", "d", "Grok bot report", "text")
    svc.store.log_report("Junk/1", "d", "Grok bot report", "text")
    assert len(svc.store._all("SELECT * FROM bot_report_log")) == 1


def test_effort_scales_with_request():
    from ultron.agent import pick_effort
    assert pick_effort("what's the weather") == "low"
    assert pick_effort("help me plan my week around my exams and then draft emails to my professors") == "medium"
    assert pick_effort("word " * 70) == "high"
