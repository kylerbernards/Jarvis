"""Read a Grok bot report email into a trade (no AI needed, so every report is saved the same way).

Only reads text. Never places a trade. Reports it can't read return None and are left for the AI to file.
"""

import html
import re
from datetime import datetime

_ACTION = re.compile(
    r"\(no broker order\):\s*(?P<side>BUY|SELL|FLATTEN)\s*(?:(?P<size>\d+(?:\.\d+)?)\s+)?(?:(?P<asset>[A-Z][A-Z0-9!]*)\s+)?"
    r"@\s*(?P<price>[\d,]+(?:\.\d+)?)\s+at\s+(?P<h>\d{1,2}):?(?P<m>\d{2})?\s*(?P<ap>AM|PM)", re.I)
_BOT = re.compile(r"^\s*(?P<bot>[^:()]+?)\s*\(no broker order\)", re.I)
_VER = re.compile(r"\((?P<ver>V\d+)\b", re.I)
_PNL = re.compile(r"Closed-leg P&L:\s*(?P<leg>.*?)\s*=\s*(?P<pts>[-+]?[\d.]+)\s*pts,\s*(?P<usd>[-+]?)\$(?P<amt>\d[\d,]*(?:\.\d+)?)", re.I)
_REAL = re.compile(r"realized[^$]*?(?P<usd>[-+]?)\$(?P<amt>\d[\d,]*(?:\.\d+)?),\s*balance\s*\$(?P<bal>\d[\d,]*(?:\.\d+)?)", re.I)
_POS = re.compile(r"Current official position:\s*(?P<pos>[^\n.]*(?:\.\d+)?[^\n.]*)", re.I)
_SUBJ_ASSET = re.compile(r"\b([A-Z]{1,5})\d?!")


def parse_report(subject: str, body: str, date: str) -> dict | None:
    """Return one trade dict (ts, bot, asset, side, size, price, result, note) or None if it isn't a trade report."""
    text = html.unescape(body or "").replace("\r", "")
    m = _ACTION.search(text)
    if not m:
        return None
    flat = " ".join(text.split())
    bot = (_BOT.match(flat).group("bot").strip() if _BOT.match(flat) else "Grok bot")
    ver = _VER.search(flat)
    if ver:
        bot += f" ({ver.group('ver').upper()})"
    side = m.group("side").lower()
    asset = (m.group("asset") or "").upper().rstrip("!")
    if not asset or asset.isdigit():
        sa = _SUBJ_ASSET.search(html.unescape(subject or "")); asset = sa.group(1) if sa else ""
    hour = int(m.group("h")) % 12 + (12 if m.group("ap").upper() == "PM" else 0)
    minute = int(m.group("m") or 0)
    ts = ""
    try:
        d = datetime.fromisoformat(date)  # the email's own date carries the day and the PT offset
        ts = d.replace(hour=hour, minute=minute, second=0, microsecond=0).isoformat()
    except (TypeError, ValueError):
        pass
    result = ""
    p = _PNL.search(flat)
    if p:
        result = f"{p.group('pts')} pts, {p.group('usd') or ''}${p.group('amt')}"
        result = result.replace("--", "-")
        if p.group("usd") == "" and p.group("pts").startswith("-"):
            result = f"{p.group('pts')} pts, -${p.group('amt')}"
    notes = []
    flip = re.search(r"\((V\d+ [^)]*)\)", flat)
    if flip:
        notes.append(flip.group(1).strip(" ."))
    r = re.search(r"rng\s*([\d.]+)", flat)
    if r:
        notes.append(f"rng {r.group(1)}")
    pos = _POS.search(flat)
    if pos:
        notes.append("position: " + pos.group("pos").strip(" ."))
    rl = _REAL.search(flat)
    if rl:
        notes.append(f"trial realized {rl.group('usd')}${rl.group('amt')}, balance ${rl.group('bal')}")
    if "sim only" in flat.lower():
        notes.append("sim only, no broker order")
    return {"ts": ts, "bot": bot, "asset": asset, "side": side, "size": m.group("size") or "",
            "price": m.group("price").replace(",", ""), "result": result, "note": "; ".join(notes)}
