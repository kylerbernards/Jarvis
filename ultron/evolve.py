"""Ultron writes its own new abilities: it drafts the code and opens a pull request. It never merges.

Kyler reviews and merges (or ignores) every change, so nothing Ultron writes goes live on its own.
"""

from __future__ import annotations

import base64
import json
import re
from typing import Any

import httpx

API = "https://api.github.com"
ALLOWED = re.compile(r"^(ultron|tests)/[\w/\-]+\.(py|html|js|css|json)$")
# Ultron may not touch its own safety rails, deployment, approved-settings tests or this file.
BLOCKED = ("tests/test_approved.py", "ultron/evolve.py", "ultron/config.py")
MAX_FILES, MAX_BYTES = 6, 60_000


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "ability"


def check_paths(files: list[dict]) -> str:
    """Empty string if every file is one Ultron may change, else why not."""
    if not files or len(files) > MAX_FILES:
        return f"Needs 1 to {MAX_FILES} files."
    for f in files:
        path, body = str(f.get("path", "")), str(f.get("content", ""))
        if not ALLOWED.match(path) or ".." in path or path in BLOCKED:
            return f"I may not change {path}."
        if len(body) > MAX_BYTES:
            return f"{path} is too big."
    return ""


class Evolver:
    def __init__(self, settings, client, transport: httpx.BaseTransport | None = None):
        self.s, self.client = settings, client
        self.http = httpx.Client(
            base_url=API, timeout=30, transport=transport,
            headers={"Authorization": f"Bearer {settings.github_token}", "Accept": "application/vnd.github+json"},
        )
        self.repo = settings.github_repo

    def _get(self, path: str, **params: Any) -> Any:
        r = self.http.get(f"/repos/{self.repo}/{path}", params=params)
        r.raise_for_status()
        return r.json()

    def _file(self, path: str) -> str:
        data = self._get(f"contents/{path}", ref="main")
        return base64.b64decode(data["content"]).decode("utf-8", "replace")

    def _ask(self, prompt: str) -> dict:
        msg = self.client.messages.create(
            model=self.s.model, max_tokens=16000, messages=[{"role": "user", "content": prompt}],
        )
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        m = re.search(r"\{.*\}", text, re.S)
        return json.loads(m.group(0)) if m else {}

    def build(self, idea: str, reason: str = "") -> str:
        if not self.s.github_token:
            return "I can't write my own code yet: GITHUB_TOKEN isn't set."
        tree = self._get("git/trees/main", recursive="1")["tree"]
        paths = [t["path"] for t in tree if t["type"] == "blob" and ALLOWED.match(t["path"])]
        pick = self._ask(
            "You are extending Ultron, a Python personal assistant. Ability wanted: " + idea
            + "\nFiles in the repo:\n" + "\n".join(paths)
            + '\nReply with JSON only: {"read": [up to 5 paths most relevant to add this]}'
        ).get("read", [])[:5]
        src = "\n\n".join(f"=== {p} ===\n{self._file(p)}" for p in pick if p in paths)
        plan = self._ask(
            "Add this ability to Ultron (small, safe, with tests; follow the existing style; never touch "
            "approval, safety or secret handling; new tools go in ultron/agent.py make_tools):\n"
            + idea + "\nWhy: " + reason + "\n\nCurrent code:\n" + src
            + '\n\nReply with JSON only: {"title": "...", "summary": "plain words for a non-coder", "files": '
            '[{"path": "...", "content": "FULL new file content"}]}'
        )
        files, bad = plan.get("files", []), ""
        bad = check_paths(files)
        if bad:
            return f"I drafted something but it wasn't allowed: {bad}"
        branch = f"ultron/{slug(plan.get('title', idea))}"
        base = self._get("git/ref/heads/main")["object"]["sha"]
        self.http.post(f"/repos/{self.repo}/git/refs", json={"ref": f"refs/heads/{branch}", "sha": base}).raise_for_status()
        for f in files:
            existing = self.http.get(f"/repos/{self.repo}/contents/{f['path']}", params={"ref": branch})
            body = {"message": f"Ultron: {plan.get('title', idea)}", "branch": branch,
                    "content": base64.b64encode(f["content"].encode()).decode()}
            if existing.status_code == 200:
                body["sha"] = existing.json()["sha"]
            self.http.put(f"/repos/{self.repo}/contents/{f['path']}", json=body).raise_for_status()
        pr = self.http.post(f"/repos/{self.repo}/pulls", json={
            "title": plan.get("title", idea)[:80], "head": branch, "base": "main",
            "body": f"Written by Ultron itself. Needs Kyler's review; never auto-merged.\n\nWanted: {idea}\n\n{plan.get('summary', '')}",
        })
        pr.raise_for_status()
        return pr.json()["html_url"]
