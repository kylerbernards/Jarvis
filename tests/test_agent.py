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
    assert "Ultron" in first["system"] and any(t["name"] == "web_search" for t in first["tools"])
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
