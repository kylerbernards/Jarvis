"""The Atlas trading "fusion ring": an interactive 3D dashboard shown inside Obsidian.

Kyler approved the design on 2026-12-16. The page is public and holds no data. Its numbers are read
live from the Daily notes the Atlas trading system writes into the vault, so it is always current.
Read-only: nothing here trades, and nothing here changes the Atlas notes.

  GET /atlas        the page (no data in it)
  GET /atlas/data   the trades, parsed from "Atlas Trading/Daily/*.md"   [dashboard key or token]

Atlas rewrites Dashboard.md every day, so the page lives in its own note ("Atlas Trading/Fusion
Ring.md"), which Ultron writes once at start-up. The note carries a read-only key that only opens
/atlas/data; it is derived from ULTRON_TOKEN, so the real token never goes into the vault.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import FileResponse

from .config import Settings
from .notes import Notes

PAGE = Path(__file__).parent / "hud" / "atlas.html"
DAILY_DIR = "Atlas Trading/Daily"
RULES_NOTE = "Atlas Trading/Rules.md"
VIEW_NOTE = "Atlas Trading/Fusion Ring.md"
DAY_FILE = re.compile(r"^\d{4}-\d{2}-\d{2}\.md$")
NO_CACHE = {"Cache-Control": "no-cache"}


def atlas_key(settings: Settings) -> str:
    """Read-only key for the dashboard data. Not the Ultron token, and useless anywhere else."""
    if not settings.token:
        return ""
    return hmac.new(settings.token.encode(), b"ultron-atlas-dashboard", hashlib.sha256).hexdigest()[:32]


def _number(cell: str) -> float | None:
    """'26,217.75' -> 26217.75 and '**−$239.92 FACT**' -> -239.92 (Atlas writes a real minus sign)."""
    s = cell.replace("\u2212", "-").replace("\u2013", "-")
    m = re.search(r"([+-]?)\s*\$?\s*([\d,]+(?:\.\d+)?)", s)
    if not m:
        return None
    value = float(m.group(2).replace(",", ""))
    return -value if m.group(1) == "-" else value


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _table(text: str, first_header: str) -> tuple[list[str], list[list[str]]]:
    """The markdown table whose first header cell is `first_header`: (headers, rows)."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.lstrip().startswith("|") and _cells(line)[0].lower() == first_header.lower():
            rows = []
            for row in lines[i + 2:]:
                if not row.lstrip().startswith("|"):
                    break
                rows.append(_cells(row))
            return [h.lower() for h in _cells(line)], rows
    return [], []


def parse_daily(text: str) -> dict | None:
    """One Daily note -> {d, w, mv, kill, story, t: [[in, out, side, entry, exit, pnl, type, why]]}.
    None when the note has no date or no trades."""
    m = re.search(r"^date:\s*(\d{4}-\d{2}-\d{2})\s*$", text, re.M)
    if not m:
        return None
    day = m.group(1)
    kill = bool(re.search(r"^kill_hit:\s*(yes|true)\s*$", text, re.M | re.I))
    story: list[str] = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("> [!tip]"):
            for nxt in lines[i + 1:]:
                if not nxt.startswith(">"):
                    break
                story.append(nxt[1:].strip())
            break
    plain = " ".join(s for s in story if s)
    move = re.search(r"about [\d,]+ points (?:higher|lower)", plain)
    headers, rows = _table(text, "#")

    def col(*names: str) -> int:
        for name in names:
            for i, h in enumerate(headers):
                if h == name or (name.endswith("*") and h.startswith(name[:-1])):
                    return i
        return -1

    idx = [col("entry pt"), col("exit pt"), col("side"), col("entry"), col("exit"), col("p&l*"), col("fade*"),
           col("exit reason")]
    trades = []
    for row in rows:
        if not row or not row[0].isdigit() or min(idx[:6]) < 0 or max(idx) >= len(row):
            continue
        entry, exit_, pnl = _number(row[idx[3]]), _number(row[idx[4]]), _number(row[idx[5]])
        if entry is None or exit_ is None or pnl is None:
            continue
        trades.append([row[idx[0]], row[idx[1]], row[idx[2]], entry, exit_, pnl,
                       row[idx[6]].lower() if idx[6] >= 0 else "", row[idx[7]] if idx[7] >= 0 else ""])
    if not trades:
        return None
    return {"d": day, "w": date.fromisoformat(day).strftime("%a"), "mv": move.group(0) if move else "",
            "kill": 1 if kill else 0, "story": plain, "t": trades}


def parse_rules(text: str) -> dict:
    """The "Rule | Setting" table of Rules.md, plus the "in force as of" line."""
    _, rows = _table(text, "Rule")
    asof = re.search(r"in force as of ([^.(]+)", text)
    clean = lambda s: s.replace("**", "").strip()
    return {"asof": clean(asof.group(1)) if asof else "", "rows": [[clean(r[0]), clean(r[1])] for r in rows if len(r) >= 2]}


def dashboard_data(notes: Notes) -> dict:
    """Every trading day in the vault, oldest first, plus the live rules."""
    days = []
    folder = notes.root.joinpath(*DAILY_DIR.split("/"))
    if folder.is_dir():
        for path in sorted(folder.iterdir()):
            if DAY_FILE.match(path.name):
                day = parse_daily(path.read_text(encoding="utf-8", errors="replace"))
                if day:
                    days.append(day)
    rules_path = notes.root.joinpath(*RULES_NOTE.split("/"))
    rules = parse_rules(rules_path.read_text(encoding="utf-8", errors="replace")) if rules_path.is_file() else {"asof": "", "rows": []}
    return {"days": days, "rules": rules}


def public_base(settings: Settings) -> str:
    domain = os.environ.get("RAILWAY_PUBLIC_DOMAIN", "").strip()
    return settings.public_base_url or (f"https://{domain}" if domain else "")


def view_note_text(base: str, key: str) -> str:
    link = f"{base}/atlas#k={key}"
    return (
        "---\ntitle: Atlas Fusion Ring\ntags:\n  - atlas/dashboard\n---\n\n"
        f'<iframe src="{link}" style="width:100%;height:82vh;border:0;border-radius:8px;background:#000" '
        'allow="fullscreen"></iframe>\n\n'
        f"[Open full screen]({link}) · [[Dashboard]] · [[Rules]]\n\n"
        "Live from the Daily notes, so it updates itself. Made by Ultron; Atlas does not rewrite this note.\n"
    )


def ensure_view_note(notes: Notes, settings: Settings) -> bool:
    """Write the Obsidian note that shows the page (only when missing or out of date)."""
    base, key = public_base(settings), atlas_key(settings)
    if not base or not key:
        return False
    path = notes.root.joinpath(*VIEW_NOTE.split("/"))
    text = view_note_text(base, key)
    if path.is_file() and path.read_text(encoding="utf-8", errors="replace") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return True


def build_atlas_router(notes: Notes, settings: Settings) -> APIRouter:
    router = APIRouter()

    @router.get("/atlas", include_in_schema=False)
    def page() -> FileResponse:
        return FileResponse(PAGE, media_type="text/html", headers=NO_CACHE)

    @router.get("/atlas/data")
    def data(x_atlas_key: str = Header(default=""), authorization: str = Header(default="")) -> dict:
        supplied = x_atlas_key.strip() or authorization.removeprefix("Bearer ").strip()
        key = atlas_key(settings)
        ok = bool(supplied) and bool(key) and (hmac.compare_digest(supplied, key) or hmac.compare_digest(supplied, settings.token))
        if not ok:
            raise HTTPException(status_code=401, detail="Bad key")
        return dashboard_data(notes)

    return router
