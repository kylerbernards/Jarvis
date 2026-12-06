import base64
import json

import httpx

from ultron.config import Settings
from ultron.evolve import Evolver, check_paths, slug


def test_blocks_safety_files():
    assert check_paths([{"path": "tests/test_approved.py", "content": "x"}])
    assert check_paths([{"path": "ultron/evolve.py", "content": "x"}])
    assert check_paths([{"path": "../etc/x.py", "content": "x"}])
    assert check_paths([{"path": "Dockerfile", "content": "x"}])
    assert not check_paths([{"path": "ultron/jokes.py", "content": "x"}])
    assert slug("Tell Jokes!!") == "tell-jokes"


class FakeAI:
    def __init__(self, replies):
        self.replies, self.messages = replies, self
    def create(self, **kw):
        text = self.replies.pop(0)
        return type("M", (), {"content": [type("B", (), {"type": "text", "text": text})()]})()


def test_opens_pr_and_never_merges():
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, req.url.path))
        p = req.url.path
        if p.endswith("/git/trees/main"):
            return httpx.Response(200, json={"tree": [{"path": "ultron/agent.py", "type": "blob"}]})
        if "/contents/ultron/agent.py" in p and req.method == "GET":
            return httpx.Response(200, json={"content": base64.b64encode(b"code").decode(), "sha": "s"})
        if p.endswith("/git/ref/heads/main"):
            return httpx.Response(200, json={"object": {"sha": "abc"}})
        if "/contents/ultron/jokes.py" in p and req.method == "GET":
            return httpx.Response(404, json={})
        if p.endswith("/pulls"):
            return httpx.Response(201, json={"html_url": "https://github.com/x/y/pull/1"})
        return httpx.Response(201, json={})

    ai = FakeAI([json.dumps({"read": ["ultron/agent.py"]}),
                 json.dumps({"title": "Jokes", "summary": "tells jokes",
                             "files": [{"path": "ultron/jokes.py", "content": "x=1\n"}]})])
    ev = Evolver(Settings(github_token="t"), ai, transport=httpx.MockTransport(handler))
    assert ev.build("tell jokes") == "https://github.com/x/y/pull/1"
    assert not any(m == "PUT" and p.endswith("/merge") for m, p in calls)
    assert ("POST", "/repos/kylerbernards/jarvis/git/refs") in calls


def test_refuses_without_token():
    assert "GITHUB_TOKEN" in Evolver(Settings(), None).build("x")
